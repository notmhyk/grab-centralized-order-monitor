<#
.SYNOPSIS
    Automated environment bootstrapper for Centralized Order System.
    Ensures Python 3.12 runtime is present, verified, and ready.
#>

param(
    [string]$ProjectRoot = $PSScriptRoot,
    [switch]$ForceDownload = $false
)

$ErrorActionPreference = "Stop"

function Test-PythonExecutable([string]$exePath) {
    if (-not (Test-Path $exePath)) { return $false }
    try {
        $p = Start-Process -FilePath $exePath -ArgumentList '-c "import sys; exit(0)"' -NoNewWindow -Wait -PassThru
        return ($p.ExitCode -eq 0)
    } catch {
        return $false
    }
}

function Download-WithProgress {
    param(
        [string]$Url,
        [string]$DestinationPath,
        [string]$Description = "Downloading file"
    )

    # 1. Try curl.exe if available (standard in Win 10 17063+ and Win 11)
    $curl = Get-Command "curl.exe" -ErrorAction SilentlyContinue
    if ($curl) {
        Write-Host "$Description (using curl)..." -ForegroundColor Cyan
        try {
            & $curl.Source -# -fSL -o $DestinationPath $Url
            if ($LASTEXITCODE -eq 0 -and (Test-Path $DestinationPath)) {
                $fileItem = Get-Item $DestinationPath
                if ($fileItem.Length -gt 1000000) {
                    Write-Host "[OK] Download completed: $([math]::Round($fileItem.Length / 1MB, 1)) MB" -ForegroundColor Green
                    return $true
                }
            }
        } catch {
            Write-Host "[WARN] curl download attempt failed: $_" -ForegroundColor Yellow
        }
    }

    # 2. Fallback: .NET WebClient with live console progress indicator
    Write-Host "$Description (using WebClient)..." -ForegroundColor Cyan
    try {
        [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12 -bor [System.Net.SecurityProtocolType]::Tls13
    } catch {}

    $wc = New-Object System.Net.WebClient
    $sw = [System.Diagnostics.Stopwatch]::StartNew()

    $eventHandler = {
        param($sender, $e)
        $pct = $e.ProgressPercentage
        $receivedMB = [math]::Round($e.BytesReceived / 1MB, 1)
        $totalMB = [math]::Round($e.TotalBytesToReceive / 1MB, 1)
        $speedMBs = 0
        if ($sw.Elapsed.TotalSeconds -gt 0) {
            $speedMBs = [math]::Round(($e.BytesReceived / 1MB) / $sw.Elapsed.TotalSeconds, 1)
        }
        $barWidth = 30
        $filled = [math]::Floor(($pct / 100) * $barWidth)
        $bar = ("=" * $filled).PadRight($barWidth, " ")
        $msg = "`r  [$bar] $pct% ($receivedMB / $totalMB MB) $speedMBs MB/s   "
        [Console]::Write($msg)
    }

    $eventJob = Register-ObjectEvent -InputObject $wc -EventName DownloadProgressChanged -Action $eventHandler

    try {
        $task = $wc.DownloadFileTaskAsync($Url, $DestinationPath)
        while (-not $task.IsCompleted -and -not $task.IsFaulted) {
            Start-Sleep -Milliseconds 100
        }
        if ($task.IsFaulted) {
            throw $task.Exception
        }
        Write-Host ""
        $fileItem = Get-Item $DestinationPath
        Write-Host "[OK] Download completed: $([math]::Round($fileItem.Length / 1MB, 1)) MB" -ForegroundColor Green
        return $true
    } catch {
        Write-Host "`n[ERROR] Download failed: $_" -ForegroundColor Red
        return $false
    } finally {
        Unregister-Event -SourceIdentifier $eventJob.Name -ErrorAction SilentlyContinue
        Remove-Job -Job $eventJob -Force -ErrorAction SilentlyContinue
        $wc.Dispose()
    }
}

Write-Host "===================================================================" -ForegroundColor Cyan
Write-Host "   Centralized Order System - Environment Bootstrap" -ForegroundColor Cyan
Write-Host "===================================================================" -ForegroundColor Cyan

$runtimeDir = Join-Path $ProjectRoot "python_runtime"
$runtimePython = Join-Path $runtimeDir "python.exe"
$venvDir = Join-Path $ProjectRoot ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

# Priority 1: Check bundled portable Python runtime
if (-not $ForceDownload -and (Test-PythonExecutable $runtimePython)) {
    Write-Host "[INFO] Bundled Python runtime is ready at:" -ForegroundColor Green
    Write-Host "       $runtimePython" -ForegroundColor Gray
    exit 0
}

# Priority 2: Check existing .venv
if (-not $ForceDownload -and (Test-PythonExecutable $venvPython)) {
    Write-Host "[INFO] Local virtual environment (.venv) is ready at:" -ForegroundColor Green
    Write-Host "       $venvPython" -ForegroundColor Gray
    exit 0
}

# Priority 3: Check system Python installation (>= 3.10)
$sysPythonCmd = $null
if (-not $ForceDownload) {
    foreach ($candidate in @("python", "py -3", "python3")) {
        try {
            $parts = $candidate.Split(" ")
            $testCmd = Get-Command $parts[0] -ErrorAction SilentlyContinue
            if ($testCmd) {
                $verOutput = (& $parts[0] $parts[1..($parts.Length-1)] -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null)
                if ($verOutput) {
                    $v = [version]$verOutput.Trim()
                    if ($v.Major -eq 3 -and $v.Minor -ge 10 -and $v.Minor -le 13) {
                        $sysPythonCmd = $candidate
                        break
                    }
                }
            }
        } catch {}
    }
}

if ($sysPythonCmd) {
    Write-Host "[INFO] Found compatible system Python ($sysPythonCmd)." -ForegroundColor Yellow
    Write-Host "       Creating isolated local virtual environment (.venv)..." -ForegroundColor Yellow
    try {
        $parts = $sysPythonCmd.Split(" ")
        & $parts[0] $parts[1..($parts.Length-1)] -m venv $venvDir
        if (Test-PythonExecutable $venvPython) {
            Write-Host "[OK] Created isolated .venv successfully." -ForegroundColor Green
            exit 0
        }
    } catch {
        Write-Host "[WARN] Could not create .venv with system Python. Falling back to portable runtime." -ForegroundColor Yellow
    }
}

# Priority 4: Download standalone portable Python 3.12 (Astral standalone build)
Write-Host "===================================================================" -ForegroundColor Yellow
Write-Host " [SETUP REQUIRED] Python runtime not detected on this PC." -ForegroundColor Yellow
Write-Host " Centralized Order System will now download a self-contained" -ForegroundColor Yellow
Write-Host " portable Python 3.12 environment (Zero install / Zero admin needed)." -ForegroundColor Yellow
Write-Host "===================================================================" -ForegroundColor Yellow

$tarExe = Get-Command "tar.exe" -ErrorAction SilentlyContinue
if (-not $tarExe) {
    Write-Host "[ERROR] 'tar.exe' utility not found. Please install Windows Updates (Win 10 build 17063+ required)." -ForegroundColor Red
    exit 1
}

$downloadUrl = "https://github.com/astral-sh/python-build-standalone/releases/download/20241016/cpython-3.12.7+20241016-x86_64-pc-windows-msvc-install_only.tar.gz"
$archiveFile = Join-Path $ProjectRoot "python_standalone_setup.tar.gz"

$success = Download-WithProgress -Url $downloadUrl -DestinationPath $archiveFile -Description "Downloading Standalone Python 3.12 (~38 MB)"

if (-not $success -or -not (Test-Path $archiveFile)) {
    Write-Host "[ERROR] Failed to download standalone Python." -ForegroundColor Red
    Write-Host "Please check your internet connection and try running start.bat again." -ForegroundColor Yellow
    exit 1
}

Write-Host "Extracting portable Python runtime into '$runtimeDir'..." -ForegroundColor Cyan
$tempExtract = Join-Path $ProjectRoot "temp_py_extract"
if (Test-Path $tempExtract) {
    Remove-Item -Path $tempExtract -Recurse -Force -ErrorAction SilentlyContinue
}
New-Item -ItemType Directory -Path $tempExtract -Force | Out-Null

try {
    & $tarExe.Source -xzf $archiveFile -C $tempExtract
    $extractedRoot = Join-Path $tempExtract "python"
    if (-not (Test-Path "$extractedRoot\python.exe")) {
        throw "python.exe not found in extracted archive."
    }

    if (-not (Test-Path $runtimeDir)) {
        New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
    }
    Copy-Item -Path "$extractedRoot\*" -Destination $runtimeDir -Recurse -Force
    Write-Host "[OK] Python runtime extracted successfully." -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Extraction failed: $_" -ForegroundColor Red
    exit 1
} finally {
    Remove-Item -Path $tempExtract -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -Path $archiveFile -Force -ErrorAction SilentlyContinue
}

# Copy Windows C++ runtime DLLs to ensure complete isolation on clean Windows machines
try {
    $sys32 = "$env:SystemRoot\System32"
    if (Test-Path $sys32) {
        Get-ChildItem -Path $sys32 -Filter "msvcp140*.dll" -ErrorAction SilentlyContinue | Copy-Item -Destination $runtimeDir -Force -ErrorAction SilentlyContinue
        Get-ChildItem -Path $sys32 -Filter "vcruntime140*.dll" -ErrorAction SilentlyContinue | Copy-Item -Destination $runtimeDir -Force -ErrorAction SilentlyContinue
    }
} catch {}

if (Test-PythonExecutable $runtimePython) {
    Write-Host "[✓] Portable Python 3.12 runtime verified and ready!" -ForegroundColor Green
    exit 0
} else {
    Write-Host "[ERROR] Python was installed but failed execution test." -ForegroundColor Red
    exit 1
}
