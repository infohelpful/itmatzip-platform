//go:build !windows

package main

import "os/exec"

var notifyEnabled = true

func notifyUser(title, body string) {}

func detachFromJob(cmd *exec.Cmd) { hideExec(cmd) }
