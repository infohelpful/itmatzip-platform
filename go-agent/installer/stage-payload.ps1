# Stage MSI payload: Go exe, Python venv (engine), python_worker scripts
param(
    [switch]$SkipEngine,
    [switch]$SkipAgent,
    [switch]$UseEmbeddable,
    [string]$ReuseEngineFrom = "",
    [string]$Python = "python",
    [string]$EmbeddableVersion = "3.12.10"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
. (Join-Path $PSScriptRoot "archive-compat.ps1")
$Root = Split-Path -Parent $PSScriptRoot
$Staging = Join-Path $Root "dist\staging"
$EngineDir = Join-Path $Staging "engine"
$WorkerSrc = Join-Path $Root "python_worker"
$WorkerDst = Join-Path $Staging "python_worker"
$AgentDst = Join-Path $Staging "agent"
$ModelsDir = Join-Path $Staging "models"
$ExePath = Join-Path $Root "itmatzip-agent.exe"
$CacheDir = Join-Path $Root "dist\cache"
$InstallerDir = Join-Path $Root "installer"
$EngineReq = Join-Path $InstallerDir "engine-requirements.txt"
$WorkerReq = Join-Path $WorkerSrc "requirements.txt"
$AgentReq = Join-Path $InstallerDir "agent-requirements.txt"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

function Install-EmbeddableEngine {
    param(
        [string]$TargetDir,
        [string]$Version,
        [string]$RequirementsFile
    )
    New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null
    $zipName = "python-$Version-embed-amd64.zip"
    $zipPath = Join-Path $CacheDir $zipName
    $url = "https://www.python.org/ftp/python/$Version/$zipName"

    if (-not (Test-Path $zipPath)) {
        Write-Step "Downloading embeddable Python $Version"
        Invoke-WebRequest -Uri $url -OutFile $zipPath
    }

    Write-Step "Extracting embeddable Python to $TargetDir"
    if (Test-Path $TargetDir) {
        Remove-Item -Recurse -Force $TargetDir
    }
    Expand-ArchiveCompat -Path $zipPath -DestinationPath $TargetDir

    $pthFiles = Get-ChildItem -Path $TargetDir -Filter "python*._pth"
    foreach ($pth in $pthFiles) {
        $content = Get-Content $pth.FullName | ForEach-Object {
            if ($_ -match '^#\s*import site') { 'import site' } else { $_ }
        }
        Set-Content -Path $pth.FullName -Value $content -Encoding ASCII
    }

    $enginePython = Join-Path $TargetDir "python.exe"
    $getPip = Join-Path $CacheDir "get-pip.py"
    if (-not (Test-Path $getPip)) {
        Write-Step "Downloading get-pip.py"
        Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $getPip
    }

    Write-Step "Bootstrapping pip in embeddable Python"
    $env:PYTHONNOUSERSITE = "1"
    & $enginePython $getPip --no-warn-script-location

    Write-Step "Installing engine requirements into embeddable Python"
    & $enginePython -m pip install -r $RequirementsFile
    Remove-Item Env:PYTHONNOUSERSITE -ErrorAction SilentlyContinue
}

function Resolve-BuildPython {
    param([string]$EmbeddableVersion)
    $candidates = @()
    if ($env:ITMATZIP_BUILD_PYTHON) {
        $candidates += $env:ITMATZIP_BUILD_PYTHON
    }
    $majorMinor = ($EmbeddableVersion -split '\.')[0..1] -join ''
    $candidates += @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python$majorMinor\python.exe"),
        (Join-Path $env:ProgramFiles "Python$majorMinor\python.exe")
    )
    foreach ($path in $candidates) {
        if ($path -and (Test-Path $path)) {
            return $path
        }
    }
    return $null
}

function Build-DiffqVendorWheel {
    param(
        [string]$EngineDir,
        [string]$EmbeddableVersion
    )
    $vendorDir = Join-Path $EngineDir "vendor-wheels"
    New-Item -ItemType Directory -Force -Path $vendorDir | Out-Null
    $existing = Get-ChildItem $vendorDir -Filter "diffq-*-cp312*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $existing) {
        $existing = Get-ChildItem $vendorDir -Filter "diffq-*.whl" -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match 'cp312' } |
            Select-Object -First 1
    }
    if ($existing) {
        Write-Host "vendor diffq wheel already present: $($existing.Name)"
        return
    }

    # Prefer a prebuilt cp312 wheel — sdist needs MSVC (Python.h + C++ Build Tools).
    $prebuiltCandidates = @(
        (Join-Path $Root "dist\vocal-wheels-cp312\cpu\wheels"),
        (Join-Path $Root "dist\vocal-wheels-cp312\gpu\wheels"),
        (Join-Path $CacheDir "diffq-prebuilt"),
        (Join-Path $env:LOCALAPPDATA "ItMatZip\engine-runtime\vocal-remover\Lib\site-packages")
    )
    foreach ($dir in $prebuiltCandidates) {
        if (-not (Test-Path -LiteralPath $dir)) { continue }
        $hit = Get-ChildItem -LiteralPath $dir -Filter "diffq-*-cp312*.whl" -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($hit) {
            Write-Step "Copying prebuilt diffq wheel: $($hit.FullName)"
            Copy-Item -LiteralPath $hit.FullName -Destination (Join-Path $vendorDir $hit.Name) -Force
            return
        }
    }

    $buildPython = Resolve-BuildPython -EmbeddableVersion $EmbeddableVersion
    if (-not $buildPython) {
        throw (
            "Full Python $EmbeddableVersion is required to build the diffq cp312 wheel (embeddable Python has no Python.h)." + [char]10 +
            "  - Place a prebuilt diffq-*-cp312*.whl under go-agent\dist\vocal-wheels-cp312\cpu\wheels, or" + [char]10 +
            "  - Install Python $EmbeddableVersion + Visual C++ Build Tools and rebuild, or" + [char]10 +
            "  - Set env var ITMATZIP_BUILD_PYTHON to python.exe"
        )
    }

    $wheelZip = Join-Path $CacheDir "v1.0.4-wheel.zip"
    if (-not (Test-Path $wheelZip)) {
        Write-Step "Downloading v1.0.4 wheel.zip for diffq sdist"
        Invoke-WebRequest -Uri "https://github.com/infohelpful/library-hub/releases/download/VocalRemover-Lib/wheel.zip" -OutFile $wheelZip
    }
    $extractDir = Join-Path $CacheDir "wheel-zip-extract"
    if (-not (Test-Path (Join-Path $extractDir "diffq-0.2.4.tar.gz"))) {
        if (Test-Path $extractDir) { Remove-Item -Recurse -Force $extractDir }
        Expand-ArchiveCompat -Path $wheelZip -DestinationPath $extractDir -Force
    }
    # Prefer .whl inside the zip if present (newer hub assets)
    $diffqWhl = Get-ChildItem $extractDir -Recurse -Filter "diffq-*-cp312*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($diffqWhl) {
        Write-Step "Using diffq wheel from VocalRemover-Lib wheel.zip: $($diffqWhl.Name)"
        Copy-Item -LiteralPath $diffqWhl.FullName -Destination (Join-Path $vendorDir $diffqWhl.Name) -Force
        return
    }
    $diffqTar = Get-ChildItem $extractDir -Recurse -Filter "diffq-*.tar.gz" | Select-Object -First 1
    if (-not $diffqTar) {
        throw "diffq tar.gz not found inside v1.0.4 wheel.zip"
    }

    Write-Step "Building diffq vendor wheel with $buildPython (MSI runtime용 cp312 win_amd64)"
    $env:PYTHONNOUSERSITE = "1"
    & $buildPython -m pip wheel $diffqTar.FullName -w $vendorDir --no-deps
    Remove-Item Env:PYTHONNOUSERSITE -ErrorAction SilentlyContinue
    if (-not (Get-ChildItem $vendorDir -Filter "diffq-*-cp312*.whl" -ErrorAction SilentlyContinue)) {
        throw (
            "diffq vendor wheel build failed (usually missing Microsoft Visual C++ Build Tools)." + [char]10 +
            "  Fix: copy go-agent\dist\vocal-wheels-cp312\cpu\wheels\diffq-*-cp312*.whl into the staging engine\vendor-wheels, or install VS C++ Build Tools and retry."
        )
    }
}

function Copy-AgentSource {
    param(
        [string]$RepoRoot,
        [string]$TargetDir
    )
    $agentSrc = Join-Path (Split-Path -Parent $RepoRoot) "agent"
    if (-not (Test-Path (Join-Path $agentSrc "main.py"))) {
        throw "agent source not found at $agentSrc"
    }

    Write-Step "Copying agent/ FastAPI source to $TargetDir"
    if (Test-Path $TargetDir) {
        Remove-Item -Recurse -Force $TargetDir
    }
    New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null

    $excludeDirs = @(
        "__pycache__", ".venv", ".venv-build", ".venv-build-312", "build", "build-312", "dist", "dist-312", ".git",
        "wheel-cache", "wheels", "wheels_gpu"
    )
    $excludeFiles = @("*.pyc", "*.pyo", "*.spec")

    robocopy $agentSrc $TargetDir /E /NFL /NDL /NJH /NJS /NC /NS /NP `
        /XD $excludeDirs `
        /XF *.spec | Out-Null
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy agent failed with exit code $LASTEXITCODE"
    }
    Assert-MotionGraphicCore -AgentDir $TargetDir
}

function Assert-MotionGraphicCore {
    # The motion-graphic tool runs "npm ci" on the user's PC, so a file missing here (e.g. a
    # git-ignored package-lock.json in a clean worktree) breaks its install. Fail the build instead.
    param([string]$AgentDir)
    $engineText = Get-Content -LiteralPath (Join-Path $AgentDir "engines\motion_graphic.py") -Raw
    $list = [regex]::Match($engineText, '(?s)_TEMPLATE_FILES\s*=\s*\((.*?)\)')
    $files = @([regex]::Matches($list.Groups[1].Value, '"([^"]+)"') | ForEach-Object { $_.Groups[1].Value })
    if ($files.Count -eq 0) { throw "_TEMPLATE_FILES not found in engines\motion_graphic.py" }
    $core = Join-Path $AgentDir "engines\motion_graphic_core"
    $missing = @(($files + @("catalog.json", "track.mjs")) | Where-Object { -not (Test-Path -LiteralPath (Join-Path $core $_)) })
    if ($missing.Count -gt 0) { throw "Motion graphic engine files missing from payload: $($missing -join ', ')" }
    Write-Host "  motion graphic engine files OK ($($files.Count + 2))"
}
Write-Step "Cleaning staging directory"
if (Test-Path $Staging) {
    Remove-Item -Recurse -Force $Staging
}
New-Item -ItemType Directory -Force -Path $Staging, $ModelsDir | Out-Null

if (-not (Test-Path $ExePath)) {
    Write-Step "Building itmatzip-agent.exe"
    Push-Location $Root
    go build -o itmatzip-agent.exe .
    Pop-Location
}
Copy-Item $ExePath (Join-Path $Staging "itmatzip-agent.exe")

Write-Step "Copying python_worker"
New-Item -ItemType Directory -Force -Path $WorkerDst | Out-Null
$workerFiles = @(
    "worker.py",
    "worker_grpc.py",
    "vocal_inference.py",
    "agent_pb2.py",
    "agent_pb2_grpc.py",
    "requirements.txt",
    "README.md"
)
foreach ($name in $workerFiles) {
    $src = Join-Path $WorkerSrc $name
    if (Test-Path $src) {
        Copy-Item $src (Join-Path $WorkerDst $name)
    }
}

if (-not (Test-Path (Join-Path $WorkerDst "agent_pb2.py"))) {
    Write-Step "Generating Python protobuf stubs"
    Push-Location $WorkerSrc
    & $Python generate_proto.py
    Pop-Location
    Copy-Item (Join-Path $WorkerSrc "agent_pb2.py") (Join-Path $WorkerDst "agent_pb2.py") -ErrorAction SilentlyContinue
    Copy-Item (Join-Path $WorkerSrc "agent_pb2_grpc.py") (Join-Path $WorkerDst "agent_pb2_grpc.py") -ErrorAction SilentlyContinue
}

if ($SkipEngine) {
    Write-Warning "Skipping engine (--SkipEngine). MSI will ship without bundled Python."
    New-Item -ItemType Directory -Force -Path $EngineDir | Out-Null
    Set-Content -Path (Join-Path $EngineDir ".keep") -Value "engine not staged"
} elseif ($ReuseEngineFrom) {
    $engineSource = [IO.Path]::GetFullPath($ReuseEngineFrom)
    if (-not (Test-Path -LiteralPath (Join-Path $engineSource 'python.exe'))) {
        throw "Reusable Python 3.12 engine missing: $engineSource"
    }
    $engineVersion = (& (Join-Path $engineSource 'python.exe') -c 'import sys; print(sys.version_info.major, sys.version_info.minor)').Trim()
    if ($engineVersion -ne '3 12') { throw "Expected Python 3.12 engine, got $engineVersion" }
    Write-Step "Copying installed Python 3.12 engine from $engineSource"
    robocopy $engineSource $EngineDir /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copying reusable engine failed: $LASTEXITCODE" }
} elseif ($UseEmbeddable) {
    Install-EmbeddableEngine -TargetDir $EngineDir -Version $EmbeddableVersion -RequirementsFile $WorkerReq
    Build-DiffqVendorWheel -EngineDir $EngineDir -EmbeddableVersion $EmbeddableVersion
    $enginePython = Join-Path $EngineDir "python.exe"
    if (Test-Path $AgentReq) {
        Write-Step "Installing FastAPI sidecar requirements into embeddable engine"
        $env:PYTHONNOUSERSITE = "1"
        & $enginePython -m pip install -r $AgentReq
        Remove-Item Env:PYTHONNOUSERSITE -ErrorAction SilentlyContinue
    }
} else {
    Write-Step "Creating engine venv at $EngineDir"
    if (Test-Path $EngineDir) {
        Remove-Item -Recurse -Force $EngineDir
    }
    & $Python -m venv --copies $EngineDir
    $pip = Join-Path $EngineDir "Scripts\python.exe"
    Write-Step "Installing python_worker requirements into engine venv"
    & $pip -m pip install --upgrade pip wheel
    & $pip -m pip install -r $WorkerReq
    if (Test-Path $AgentReq) {
        Write-Step "Installing FastAPI sidecar requirements into engine venv"
        & $pip -m pip install -r $AgentReq
    }

    $cfg = Join-Path $EngineDir "pyvenv.cfg"
    if (Test-Path $cfg) {
        Write-Host "engine pyvenv.cfg home: $((Get-Content $cfg | Select-String '^home'))"
    }
}

function Copy-VCRuntime {
    # App-local VC++ 2015-2022 x64 runtime next to engine\python.exe. The embeddable zip only ships
    # vcruntime140*.dll; ctranslate2 / av / torch also need msvcp140*.dll, concrt140, vcomp140.
    # Clean Windows (fresh VM) has none of these in System32 -> "DLL load failed" on import.
    # Python 3.8+ resolves .pyd dependencies from the application (python.exe) directory.
    param([string]$TargetDir)
    $names = @(
        "vcruntime140.dll", "vcruntime140_1.dll", "vcruntime140_threads.dll",
        "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
        "msvcp140_codecvt_ids.dll", "concrt140.dll", "vcomp140.dll"
    )
    $sources = @()
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
    if (Test-Path $vswhere) {
        $vsPath = & $vswhere -latest -products * -property installationPath 2>$null | Select-Object -First 1
        if ($vsPath) {
            $redist = Get-ChildItem (Join-Path $vsPath "VC\Redist\MSVC") -Directory -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match '^\d' } | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
            if ($redist) {
                $sources += Get-ChildItem (Join-Path $redist.FullName "x64") -Directory -ErrorAction SilentlyContinue |
                    Where-Object { $_.Name -match '^Microsoft\.VC\d+\.(CRT|OpenMP)$' } | ForEach-Object { $_.FullName }
            }
        }
    }
    $sources += (Join-Path $env:SystemRoot "System32")
    $required = @("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "concrt140.dll", "vcomp140.dll")
    foreach ($name in $names) {
        $src = $sources | ForEach-Object { Join-Path $_ $name } | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if (-not $src) {
            if ($required -contains $name) { throw "VC++ runtime $name not found (install VS C++ Build Tools or vc_redist.x64 on the build PC)" }
            continue
        }
        Copy-Item -LiteralPath $src -Destination (Join-Path $TargetDir $name) -Force
        Write-Host "  VC++ runtime: $name <- $src"
    }
}

if (-not $SkipEngine -and (Test-Path (Join-Path $EngineDir "python.exe"))) {
    Write-Step "Bundling VC++ runtime DLLs into engine"
    Copy-VCRuntime -TargetDir $EngineDir
}

if (-not $SkipAgent) {
    Copy-AgentSource -RepoRoot $Root -TargetDir $AgentDst
}

# local.itmatzip.com 인증서를 설치 파일에 포함 — 첫 실행 때 네트워크(노트북 Wi-Fi 연결 전)가 없어도
# HTTPS(19878)가 바로 열리게 한다. 이후 갱신은 에이전트가 서버에서 받아 덮어쓴다 (tls_local.go).
$TlsDst = Join-Path $Staging "tls"
New-Item -ItemType Directory -Force -Path $TlsDst | Out-Null
$certDst = Join-Path $TlsDst "local.itmatzip.com.json"
Write-Step "Bundling local.itmatzip.com certificate"
Invoke-WebRequest -Uri "https://tools.itmatzip.com/agent-cert/bundle.json" -OutFile $certDst -UseBasicParsing
$certJson = Get-Content $certDst -Raw | ConvertFrom-Json
if ($certJson.hostname -ne "local.itmatzip.com" -or -not $certJson.cert_pem -or -not $certJson.key_pem) {
    throw "Downloaded certificate bundle is invalid: $certDst"
}

function Copy-ToolsWebUI {
    param(
        [string]$PlatformRoot,
        [string]$TargetDir
    )
    $toolsSrc = Join-Path $PlatformRoot "web-ui\tools"
    if (-not (Test-Path (Join-Path $toolsSrc "image-enhancer\index.html"))) {
        throw "image-enhancer web UI not found at $toolsSrc"
    }
    Write-Step "Copying bundled tools web UI to $TargetDir"
    if (Test-Path $TargetDir) {
        Remove-Item -Recurse -Force $TargetDir
    }
    New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null

    robocopy (Join-Path $toolsSrc "image-enhancer") (Join-Path $TargetDir "image-enhancer") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy image-enhancer failed: $LASTEXITCODE" }

    if (Test-Path (Join-Path $toolsSrc "background-remover\index.html")) {
        robocopy (Join-Path $toolsSrc "background-remover") (Join-Path $TargetDir "background-remover") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy background-remover failed: $LASTEXITCODE" }
    }

    if (Test-Path (Join-Path $toolsSrc "magic-eraser\index.html")) {
        robocopy (Join-Path $toolsSrc "magic-eraser") (Join-Path $TargetDir "magic-eraser") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy magic-eraser failed: $LASTEXITCODE" }
    }

    if (Test-Path (Join-Path $toolsSrc "auto-subtitle\index.html")) {
        robocopy (Join-Path $toolsSrc "auto-subtitle") (Join-Path $TargetDir "auto-subtitle") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy auto-subtitle failed: $LASTEXITCODE" }
    }

    if (Test-Path (Join-Path $toolsSrc "voice-changer\index.html")) {
        robocopy (Join-Path $toolsSrc "voice-changer") (Join-Path $TargetDir "voice-changer") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy voice-changer failed: $LASTEXITCODE" }
    }

    if (Test-Path (Join-Path $toolsSrc "motion-graphic\index.html")) {
        robocopy (Join-Path $toolsSrc "motion-graphic") (Join-Path $TargetDir "motion-graphic") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy motion-graphic failed: $LASTEXITCODE" }
    }

    if (Test-Path (Join-Path $toolsSrc "watermark-remover\index.html")) {
        robocopy (Join-Path $toolsSrc "watermark-remover") (Join-Path $TargetDir "watermark-remover") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy watermark-remover failed: $LASTEXITCODE" }
    }

    if (Test-Path (Join-Path $toolsSrc "audio-join\index.html")) {
        robocopy (Join-Path $toolsSrc "audio-join") (Join-Path $TargetDir "audio-join") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy audio-join failed: $LASTEXITCODE" }
    }

    if (Test-Path (Join-Path $toolsSrc "assets")) {
        robocopy (Join-Path $toolsSrc "assets") (Join-Path $TargetDir "assets") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy assets failed: $LASTEXITCODE" }
    }
    if (Test-Path (Join-Path $toolsSrc "index.html")) {
        Copy-Item (Join-Path $toolsSrc "index.html") (Join-Path $TargetDir "index.html") -Force
    }

    robocopy (Join-Path $toolsSrc "common") (Join-Path $TargetDir "common") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy common failed: $LASTEXITCODE" }

    $silenceDir = Join-Path $toolsSrc "silence-remover"
    $mobileDst = Join-Path $TargetDir "silence-remover"
    New-Item -ItemType Directory -Force -Path $mobileDst | Out-Null
    foreach ($name in @("mobile-only.css", "mobile-only.js")) {
        $src = Join-Path $silenceDir $name
        if (Test-Path $src) {
            Copy-Item $src (Join-Path $mobileDst $name)
        }
    }
    foreach ($ico in @("favicon-16x16.ico", "favicon-32x32.ico")) {
        $src = Join-Path $toolsSrc $ico
        if (Test-Path $src) {
            Copy-Item $src (Join-Path $TargetDir $ico)
        }
    }
}

$PlatformRoot = Split-Path -Parent $Root
$ToolsWebDst = Join-Path $Staging "tools-web"
Copy-ToolsWebUI -PlatformRoot $PlatformRoot -TargetDir $ToolsWebDst

$previewScript = Join-Path $ToolsWebDst "image-enhancer\script.js"
if (-not (Test-Path $previewScript)) {
    throw "Bundled image-enhancer script missing: $previewScript"
}
if (-not (Select-String -Path $previewScript -Pattern "loadImageInto" -Quiet)) {
    throw "tools-web/image-enhancer/script.js is outdated (missing loadImageInto). Sync web-ui before MSI build."
}

$FfmpegVendorDir = Join-Path $Staging "vendor\ffmpeg\gpl-shared"
$existingFfmpeg = if ($ReuseEngineFrom) { Join-Path (Split-Path -Parent ([IO.Path]::GetFullPath($ReuseEngineFrom))) 'vendor\ffmpeg\gpl-shared' } else { '' }
if ($existingFfmpeg -and (Test-Path -LiteralPath (Join-Path $existingFfmpeg 'ffmpeg.exe'))) {
    $ffmpegVersion = & (Join-Path $existingFfmpeg 'ffmpeg.exe') -version | Select-Object -First 1
    if ($ffmpegVersion -notmatch 'n7\.1\.5-12-g1fdbca85aa') { throw "Installed FFmpeg is not the pinned build: $ffmpegVersion" }
    Write-Step "Copying pinned FFmpeg from $existingFfmpeg"
    robocopy $existingFfmpeg $FfmpegVendorDir /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copying FFmpeg failed: $LASTEXITCODE" }
} else {
    Write-Step "Staging bundled FFmpeg (gpl-shared, pinned) for MSI"
    & (Join-Path $Root "scripts\install-ffmpeg-vendor.ps1") -TargetDir $FfmpegVendorDir
}

Write-Step "Staging complete: $Staging"
Get-ChildItem $Staging | Format-Table Name, Length -AutoSize
