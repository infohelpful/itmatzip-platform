package main

import (
	"archive/zip"
	"fmt"
	"io"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
)

// Since 1.7.56 the MSI ships the Python engine as one engine.zip (+ engine.id) instead of ~14,000
// files: Windows Installer spends minutes costing, copying and registering every file, so each update
// took 2-7 minutes. The tray unpacks the zip into the user's LocalAppData on first start and again
// only when engine.id changes. The folder name stays the same across engine versions because the MCP
// registration written into AI clients' configs points at its python.exe.

const (
	engineZipName    = "engine.zip"
	engineIDName     = "engine.id"
	engineMarkerName = ".engine-id"
)

// engineExtractDir is %LOCALAPPDATA%\ItMatZipAgent\engine: always writable by the signed-in user,
// unlike Program Files (read-only) or ProgramData (needs an installer permission step that fails on PCs
// whose Windows Installer cannot run custom actions).
func engineExtractDir() (string, error) {
	if custom := strings.TrimSpace(os.Getenv("ITMATZIP_ENGINE_DIR")); custom != "" {
		return custom, nil
	}
	base, err := os.UserCacheDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(base, "ItMatZipAgent", "engine"), nil
}

func readTrimmed(path string) string {
	data, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(data))
}

// prepareBundledEngine points engineRootPath at a ready engine, unpacking engine.zip when needed.
// Installs without engine.zip (<= 1.7.55, dev layouts) keep using their engine folder unchanged.
func prepareBundledEngine() {
	if installRootPath == "" {
		return
	}
	// engine.zip wins over a leftover engine folder: when 1.7.56 replaces an older install while its
	// Python still runs, Windows only deletes the old engine files at the next reboot, so that folder
	// can be half gone.
	zipPath := filepath.Join(installRootPath, engineZipName)
	if _, err := os.Stat(zipPath); err != nil {
		return
	}
	target, err := engineExtractDir()
	if err != nil {
		log.Printf("engine: cannot resolve LocalAppData: %v", err)
		return
	}
	id := readTrimmed(filepath.Join(installRootPath, engineIDName))
	if id != "" && readTrimmed(filepath.Join(target, engineMarkerName)) == id {
		if _, err := os.Stat(filepath.Join(target, "python.exe")); err == nil {
			engineRootPath = target
			cleanupOldEngineDirs(target)
			return
		}
	}

	started := time.Now()
	log.Printf("engine: unpacking %s -> %s (id %s)", zipPath, target, id)
	notifyUser("ItMatZip Agent", "AI 엔진을 준비하고 있습니다. 처음 한 번만 30초~1분 정도 걸립니다.")
	staging := target + ".new"
	_ = os.RemoveAll(staging)
	if err := unzipEngine(zipPath, staging); err != nil {
		log.Printf("engine: unpack failed: %v", err)
		_ = os.RemoveAll(staging)
		notifyUser("ItMatZip Agent", "AI 엔진을 준비하지 못했습니다. 디스크 공간을 확인한 뒤 에이전트를 다시 실행해 주세요.")
		return
	}
	if id != "" {
		_ = os.WriteFile(filepath.Join(staging, engineMarkerName), []byte(id+"\n"), 0o644)
	}
	if err := swapEngineDir(staging, target); err != nil {
		// Something (an AI client's MCP server) still holds the old engine open. This session runs
		// from the new copy; the swap is retried at the next start.
		log.Printf("engine: swap failed, running from %s this session: %v", staging, err)
		engineRootPath = staging
		return
	}
	engineRootPath = target
	log.Printf("engine: ready in %s", time.Since(started).Round(time.Millisecond))
	cleanupOldEngineDirs(target)
}

func swapEngineDir(staging, target string) error {
	if _, err := os.Stat(target); err == nil {
		old := fmt.Sprintf("%s.old-%d", target, time.Now().UnixNano())
		if err := os.Rename(target, old); err != nil {
			stopProcessesUnder(target)
			time.Sleep(time.Second)
			if err := os.Rename(target, old); err != nil {
				return err
			}
		}
	}
	return os.Rename(staging, target)
}

func cleanupOldEngineDirs(target string) {
	matches, _ := filepath.Glob(target + ".old-*")
	if len(matches) == 0 {
		return
	}
	go func() {
		for _, dir := range matches {
			if err := os.RemoveAll(dir); err != nil {
				log.Printf("engine: remove old copy %s: %v", dir, err)
			}
		}
	}()
}

// stopProcessesUnder ends processes started from dir (python.exe of an MCP server an AI client
// launched from the previous engine), so the folder can be replaced.
func stopProcessesUnder(dir string) {
	if runtime.GOOS != "windows" {
		return
	}
	script := fmt.Sprintf(
		"$d=%s;Get-CimInstance Win32_Process|?{$_.ExecutablePath -and $_.ExecutablePath.StartsWith($d,[StringComparison]::OrdinalIgnoreCase)}|%%{Stop-Process -Id $_.ProcessId -Force -EA 0}",
		psQuote(strings.TrimRight(dir, `\`)+`\`),
	)
	cmd := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script)
	hideExec(cmd)
	_ = cmd.Run()
}

// unzipEngine extracts with several workers: most of the time goes to creating ~14,000 small files.
func unzipEngine(zipPath, dest string) error {
	r, err := zip.OpenReader(zipPath)
	if err != nil {
		return err
	}
	defer r.Close()
	if err := os.MkdirAll(dest, 0o755); err != nil {
		return err
	}
	destClean := filepath.Clean(dest) + string(os.PathSeparator)
	resolve := func(name string) (string, error) {
		p := filepath.Join(dest, filepath.FromSlash(name))
		if !strings.HasPrefix(filepath.Clean(p)+string(os.PathSeparator), destClean) {
			return "", fmt.Errorf("unsafe path in engine.zip: %s", name)
		}
		return p, nil
	}
	// Directories first, so workers never race on MkdirAll of the same parent.
	dirs := map[string]bool{}
	for _, f := range r.File {
		p, err := resolve(f.Name)
		if err != nil {
			return err
		}
		if f.FileInfo().IsDir() {
			dirs[p] = true
		} else {
			dirs[filepath.Dir(p)] = true
		}
	}
	for d := range dirs {
		if err := os.MkdirAll(d, 0o755); err != nil {
			return err
		}
	}

	jobs := make(chan *zip.File)
	var (
		wg       sync.WaitGroup
		errOnce  sync.Once
		firstErr error
	)
	workers := runtime.NumCPU()
	if workers > 8 {
		workers = 8
	}
	if workers < 2 {
		workers = 2
	}
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			buf := make([]byte, 256*1024)
			for f := range jobs {
				if err := extractEngineZipFile(f, resolve, buf); err != nil {
					errOnce.Do(func() { firstErr = err })
				}
			}
		}()
	}
	for _, f := range r.File {
		if f.FileInfo().IsDir() {
			continue
		}
		jobs <- f
	}
	close(jobs)
	wg.Wait()
	return firstErr
}

func extractEngineZipFile(f *zip.File, resolve func(string) (string, error), buf []byte) error {
	p, err := resolve(f.Name)
	if err != nil {
		return err
	}
	src, err := f.Open()
	if err != nil {
		return err
	}
	defer src.Close()
	dst, err := os.OpenFile(p, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
	if err != nil {
		return err
	}
	if _, err := io.CopyBuffer(dst, src, buf); err != nil {
		dst.Close()
		return err
	}
	if err := dst.Close(); err != nil {
		return err
	}
	if !f.Modified.IsZero() {
		_ = os.Chtimes(p, f.Modified, f.Modified)
	}
	return nil
}
