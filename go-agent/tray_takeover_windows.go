//go:build windows

package main

import (
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/exec"
	"strings"
	"time"
)

// replaceOlderTray ends a running tray that is older than this executable. After an update on a PC
// whose Windows Installer cannot run custom actions, nothing stops the old tray: it keeps the
// single-instance lock and keeps trying to start Python from the engine the update just removed, so
// the page waits on "starting AI service" forever and the new tray exits at once.
func replaceOlderTray(port int) bool {
	mine := readAgentVersion()
	running, reachable := runningTrayVersion(port)
	// Not answering: most likely a tray that is still starting (two autostart entries fire together
	// at sign-in). Leave it alone rather than kill it halfway.
	if !reachable || running == "" || !isRemoteVersionNewer(mine, running) {
		return false
	}
	log.Printf("tray: replacing running tray %s with %s", running, mine)
	self := os.Getpid()
	script := fmt.Sprintf(
		"$d=%s;Get-CimInstance Win32_Process -Filter \"Name='itmatzip-agent.exe'\"|?{$_.ProcessId -ne %d -and $_.ExecutablePath -and $_.ExecutablePath.StartsWith($d,[StringComparison]::OrdinalIgnoreCase)}|%%{Stop-Process -Id $_.ProcessId -Force -EA 0}",
		psQuote(strings.TrimRight(installRootPath, `\`)+`\`), self,
	)
	cmd := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script)
	hideExec(cmd)
	if out, err := cmd.CombinedOutput(); err != nil {
		log.Printf("tray: stop old tray failed: %v (%s)", err, string(out))
		return false
	}
	return true
}

// runningTrayVersion asks the running tray for its version, retrying briefly while it starts.
func runningTrayVersion(port int) (string, bool) {
	client := &http.Client{Timeout: 2 * time.Second}
	for i := 0; i < 5; i++ {
		resp, err := client.Get(fmt.Sprintf("http://127.0.0.1:%d/health", port))
		if err == nil {
			var body struct {
				AgentVersion string `json:"agent_version"`
			}
			_ = json.NewDecoder(resp.Body).Decode(&body)
			resp.Body.Close()
			return body.AgentVersion, true
		}
		time.Sleep(time.Second)
	}
	return "", false
}
