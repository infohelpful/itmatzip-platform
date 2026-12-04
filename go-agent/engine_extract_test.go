package main

import (
	"archive/zip"
	"os"
	"path/filepath"
	"testing"
)

func writeTestEngineZip(t *testing.T, path string, files map[string]string) {
	t.Helper()
	f, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	w := zip.NewWriter(f)
	for name, body := range files {
		fw, err := w.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := fw.Write([]byte(body)); err != nil {
			t.Fatal(err)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	f.Close()
}

func TestPrepareBundledEngineUnpacksAndSwaps(t *testing.T) {
	notifyEnabled = false
	install := t.TempDir()
	target := filepath.Join(t.TempDir(), "engine")
	t.Setenv("ITMATZIP_ENGINE_DIR", target)
	oldInstall, oldEngine := installRootPath, engineRootPath
	t.Cleanup(func() { installRootPath, engineRootPath = oldInstall, oldEngine })
	installRootPath = install
	// A half-deleted legacy folder must not win over engine.zip.
	if err := os.MkdirAll(filepath.Join(install, "engine"), 0o755); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(install, "engine", "python.exe"), []byte("old"), 0o644)

	writeTestEngineZip(t, filepath.Join(install, engineZipName), map[string]string{
		"python.exe":                     "v1",
		"Lib/site-packages/pkg/a.py":     "a",
		"Lib/site-packages/pkg/sub/b.py": "b",
	})
	_ = os.WriteFile(filepath.Join(install, engineIDName), []byte("id-1"), 0o644)

	prepareBundledEngine()
	if engineRootPath != target {
		t.Fatalf("engineRootPath = %q, want %q", engineRootPath, target)
	}
	if got := readTrimmed(filepath.Join(target, "python.exe")); got != "v1" {
		t.Fatalf("python.exe = %q", got)
	}
	if got := readTrimmed(filepath.Join(target, "Lib", "site-packages", "pkg", "sub", "b.py")); got != "b" {
		t.Fatalf("b.py = %q", got)
	}

	// Same id: nothing is unpacked again.
	_ = os.WriteFile(filepath.Join(target, "python.exe"), []byte("kept"), 0o644)
	prepareBundledEngine()
	if got := readTrimmed(filepath.Join(target, "python.exe")); got != "kept" {
		t.Fatalf("same id re-unpacked: python.exe = %q", got)
	}

	// New id: replaced in place, same folder name.
	writeTestEngineZip(t, filepath.Join(install, engineZipName), map[string]string{"python.exe": "v2"})
	_ = os.WriteFile(filepath.Join(install, engineIDName), []byte("id-2"), 0o644)
	prepareBundledEngine()
	if engineRootPath != target || readTrimmed(filepath.Join(target, "python.exe")) != "v2" {
		t.Fatalf("not swapped: root %q python %q", engineRootPath, readTrimmed(filepath.Join(target, "python.exe")))
	}
	if _, err := os.Stat(filepath.Join(target, "Lib")); !os.IsNotExist(err) {
		t.Fatalf("old engine files left in the new folder")
	}
}

func TestUnzipEngineRejectsEscapingPaths(t *testing.T) {
	dir := t.TempDir()
	zipPath := filepath.Join(dir, "bad.zip")
	writeTestEngineZip(t, zipPath, map[string]string{"../evil.txt": "x"})
	if err := unzipEngine(zipPath, filepath.Join(dir, "out")); err == nil {
		t.Fatal("expected an error for a path outside the target folder")
	}
	if _, err := os.Stat(filepath.Join(dir, "evil.txt")); !os.IsNotExist(err) {
		t.Fatal("file written outside the target folder")
	}
}
