param(
  [Parameter(Mandatory = $true)][string]$MsiPath,
  [string]$InstallRoot = "",
  [string]$ServiceName = "ItMatZipAgent",
  [string]$LogPath = "",
  [string]$TargetVersion = "",
  [string]$ResultPath = ""
)
$ErrorActionPreference = "Stop"

function Write-UpdateLog([string]$Message) {
  if ($LogPath) {
    "$(Get-Date -Format o) $Message" | Out-File -FilePath $LogPath -Append -Encoding utf8
  }
}

# msiexec /L*v rewrites its log file from the start, so it gets its own file; agent-update.log keeps
# this script's lines across updates.
$MsiLogPath = if ($LogPath) { Join-Path (Split-Path -Parent $LogPath) "msi-install.log" } else { "" }

# Read by the tray that starts next (the new version on success, the old one after a rollback), which
# shows the outcome as a Windows notification and on the page's update dialog.
function Write-UpdateResult([int]$Code, [string]$Message) {
  if (-not $ResultPath) { return }
  $ok = ($Code -eq 0 -or $Code -eq 3010)
  [ordered]@{
    target_version = $TargetVersion
    exit_code      = $Code
    ok             = $ok
    message        = $Message
    finished_at    = (Get-Date -Format o)
  } | ConvertTo-Json | Out-File -FilePath $ResultPath -Encoding utf8
}

function Get-ResultMessage([int]$Code) {
  switch ($Code) {
    0     { return "" }
    3010  { return "업데이트가 설치되었습니다. 완료하려면 Windows 를 다시 시작해 주세요." }
    1223  { return "관리자 권한 승인이 취소되었습니다. 다시 '즉시 업데이트'를 누르고 승인해 주세요." }
    1618  { return "다른 프로그램이 설치 중입니다. 그 설치가 끝난 뒤 다시 시도해 주세요." }
    default { return "설치 중 오류가 나서 이전 버전으로 되돌렸습니다 (코드 $Code). 기록: $MsiLogPath" }
  }
}

function Get-TrayExePath {
  param([string]$Root)
  if ($Root -and (Test-Path -LiteralPath $Root)) {
    $candidate = Join-Path $Root "itmatzip-agent.exe"
    if (Test-Path -LiteralPath $candidate) {
      return $candidate
    }
  }
  $fallback = Join-Path ${env:ProgramFiles} "itmatzip-agent\itmatzip-agent.exe"
  if (Test-Path -LiteralPath $fallback) {
    return $fallback
  }
  return $null
}

# Ends the running tray and its Python processes. The installer does this itself through a custom
# action, but on PCs where msiexec cannot start custom actions the old tray kept running after a
# successful update (holding the single-instance lock, so the new tray could not start).
function Stop-AgentProcesses {
  param([string]$Root)
  $dirs = @()
  $sep = [IO.Path]::DirectorySeparatorChar
  if ($Root) { $dirs += ($Root.TrimEnd($sep) + $sep) }
  $dirs += ((Join-Path $env:LOCALAPPDATA "ItMatZipAgent\engine") + $sep)
  for ($i = 0; $i -lt 20; $i++) {
    $procs = @(Get-CimInstance Win32_Process | Where-Object {
      $p = $_.ExecutablePath
      $p -and ($dirs | Where-Object { $p.StartsWith($_, [StringComparison]::OrdinalIgnoreCase) })
    })
    if ($procs.Count -eq 0) { return }
    $procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 300
  }
  Write-UpdateLog "some agent processes did not exit"
}

function Start-TrayAgent {
  param([string]$Root)
  $trayExe = Get-TrayExePath -Root $Root
  if (-not $trayExe) {
    Write-UpdateLog "tray restart skipped: itmatzip-agent.exe not found"
    return
  }
  try {
    Start-Process -FilePath $trayExe -ArgumentList "--tray" -WindowStyle Hidden | Out-Null
    Write-UpdateLog "tray restart launched: $trayExe --tray"
  } catch {
    Write-UpdateLog ("tray restart failed: " + $_.Exception.Message)
  }
}

function Invoke-MsiExecElevated {
  param([string[]]$Arguments)
  Write-UpdateLog ("msiexec elevated: " + ($Arguments -join " "))
  try {
    # Start-Process joins ArgumentList with spaces; quote paths before passing them.
    $quotedArguments = @($Arguments | ForEach-Object {
      if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    })
    $p = Start-Process -FilePath "msiexec.exe" -ArgumentList ($quotedArguments -join ' ') -Verb RunAs -Wait -PassThru
    if ($null -eq $p) {
      Write-UpdateLog "msiexec elevated: no process handle (UAC canceled?)"
      return 1223
    }
    return $p.ExitCode
  } catch {
    Write-UpdateLog ("msiexec elevation failed: " + $_.Exception.Message)
    return 1223
  }
}

Write-UpdateLog "MSI update starting: $MsiPath"
$exit = 1223
try {
  # Legacy Windows service (pre-tray installs). Tray-only installs ignore missing service.
  Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 1

  $started = Get-Date
  $exit = Invoke-MsiExecElevated -Arguments @("/i", $MsiPath, "/passive", "/norestart", "/L*v", $MsiLogPath)
  $seconds = [int]((Get-Date) - $started).TotalSeconds
  Write-UpdateResult -Code $exit -Message (Get-ResultMessage $exit)
  if ($exit -eq 3010) {
    Write-UpdateLog "msiexec completed in ${seconds}s; Windows restart required to finish replacing in-use files"
    Start-TrayAgent -Root $InstallRoot
    exit 3010
  }
  if ($exit -ne 0) {
    Write-UpdateLog "msiexec failed with exit code $exit after ${seconds}s (log: $MsiLogPath)"
    Start-TrayAgent -Root $InstallRoot
    exit $exit
  }
  Write-UpdateLog "msiexec completed in ${seconds}s"
  Stop-AgentProcesses -Root $InstallRoot

  Start-Sleep -Seconds 2
  try {
    Start-Service -Name $ServiceName -ErrorAction SilentlyContinue
  } catch {
    # tray-only layout: no Windows service
  }
  Start-TrayAgent -Root $InstallRoot
  Write-UpdateLog "MSI update completed"
} catch {
  Write-UpdateLog ("MSI update error: " + $_.Exception.Message)
  Write-UpdateResult -Code 1 -Message ("업데이트를 진행하지 못했습니다: " + $_.Exception.Message)
  Start-TrayAgent -Root $InstallRoot
  exit 1
}
