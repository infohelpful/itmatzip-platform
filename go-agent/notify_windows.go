//go:build windows

package main

import (
	"log"
	"os"
	"os/exec"
)

// Windows toast through PowerShell's registered app id: needs no app registration of our own and works
// on Windows 10/11 for the signed-in user (the tray runs in that session).
const toastScript = `[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
$t.Item(0).AppendChild($x.CreateTextNode($env:ITZ_TOAST_TITLE)) > $null
$t.Item(1).AppendChild($x.CreateTextNode($env:ITZ_TOAST_BODY)) > $null
$n = [Windows.UI.Notifications.ToastNotification]::new($x)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe').Show($n)`

// notifyEnabled is turned off by tests.
var notifyEnabled = true

func notifyUser(title, body string) {
	if !notifyEnabled || runningAsLocalSystem() {
		return
	}
	go func() {
		cmd := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", toastScript)
		cmd.Env = append(os.Environ(), "ITZ_TOAST_TITLE="+title, "ITZ_TOAST_BODY="+body)
		hideExec(cmd)
		if out, err := cmd.CombinedOutput(); err != nil {
			log.Printf("notify: toast failed: %v (%s)", err, string(out))
		}
	}()
}

// detachFromJob lets a child outlive the tray: the job object kills every child when the tray exits,
// and the MSI updater has to keep running (and record the result) while the installer stops the tray.
func detachFromJob(cmd *exec.Cmd) {
	hideExec(cmd)
	cmd.SysProcAttr.CreationFlags |= createBreakawayFromJob
}

const createBreakawayFromJob = 0x01000000
