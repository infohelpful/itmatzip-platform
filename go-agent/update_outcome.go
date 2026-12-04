package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"sync/atomic"
)

// enginePreparing is true while the tray unpacks engine.zip; /health reports it so the page can say why
// AI features are not answering yet.
var enginePreparing atomic.Bool

// updateResult is written by apply-msi-update.ps1 when msiexec returns (success or failure). The script
// runs outside the tray's job object, so it survives the installer stopping the tray.
type updateResult struct {
	TargetVersion string `json:"target_version"`
	ExitCode      int    `json:"exit_code"`
	OK            bool   `json:"ok"`
	Message       string `json:"message,omitempty"`
	FinishedAt    string `json:"finished_at,omitempty"`
	Notified      bool   `json:"notified,omitempty"`
}

const (
	updateResultFile   = "last-update-result.json"
	lastRunVersionFile = "last-run-version"
)

func readUpdateResult(dir string) (*updateResult, error) {
	data, err := os.ReadFile(filepath.Join(dir, updateResultFile))
	if err != nil {
		return nil, err
	}
	// PowerShell 5.1 writes UTF-8 with a BOM.
	data = bytes.TrimPrefix(data, []byte{0xEF, 0xBB, 0xBF})
	var r updateResult
	if err := json.Unmarshal(data, &r); err != nil {
		return nil, err
	}
	return &r, nil
}

func writeUpdateResult(dir string, r *updateResult) {
	data, err := json.MarshalIndent(r, "", "  ")
	if err != nil {
		return
	}
	_ = os.WriteFile(filepath.Join(dir, updateResultFile), data, 0o644)
}

// notifyUpdateOutcome tells the user, once, how the last update ended: a Windows notification plus
// /health fields the update dialog on the page reads. Before this an update that failed and rolled
// back looked exactly like one that was still running.
func notifyUpdateOutcome() {
	u := globalUpdateManager
	if u == nil || u.updatesRoot == "" {
		return
	}
	_ = os.MkdirAll(u.updatesRoot, 0o755)
	current := u.localVersion

	prevPath := filepath.Join(u.updatesRoot, lastRunVersionFile)
	previous := readTrimmed(prevPath)
	if current != "" && current != "0.0.0" {
		_ = os.WriteFile(prevPath, []byte(current+"\n"), 0o644)
	}
	if previous != "" && current != previous && isRemoteVersionNewer(current, previous) {
		log.Printf("update: now running %s (was %s)", current, previous)
		u.setState(func(s *updateSnapshot) { s.UpdatedFrom = previous })
		notifyUser("ItMatZip Agent 업데이트 완료", fmt.Sprintf("%s → %s 로 업데이트했습니다.", previous, current))
	}

	r, err := readUpdateResult(u.updatesRoot)
	if err != nil || r == nil {
		return
	}
	u.setState(func(s *updateSnapshot) {
		copied := *r
		s.LastResult = &copied
	})
	// Failed, and this tray is still older than what it tried to install: the installer rolled back.
	failed := !r.OK && r.TargetVersion != "" && isRemoteVersionNewer(r.TargetVersion, current)
	if failed {
		// The background check must not reopen the same failing installer (and its UAC prompt) after
		// every start; the page's "update now" button still tries again.
		u.failedVersion = r.TargetVersion
	}
	if !failed || r.Notified {
		return
	}
	msg := r.Message
	if msg == "" {
		msg = msiUpdaterErrorMessage(r.ExitCode, filepath.Join(u.updatesRoot, "msi-install.log"))
	}
	msg = fmt.Sprintf("%s 업데이트에 실패해 %s 버전을 그대로 쓰고 있습니다. %s", r.TargetVersion, current, msg)
	u.setState(func(s *updateSnapshot) { s.LastError = msg })
	log.Printf("update: last attempt failed: %s", msg)
	notifyUser("ItMatZip Agent 업데이트 실패", msg)
	r.Notified = true
	writeUpdateResult(u.updatesRoot, r)
}
