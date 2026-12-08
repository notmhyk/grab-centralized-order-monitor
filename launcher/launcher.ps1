# Hidden launcher for start.bat
# Runs start.bat completely hidden, captures stdout+stderr to launcher/last-run.log,
# and opens a visible cmd /k window ONLY if start.bat exits with a non-zero exit code.

$LauncherDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $LauncherDir
$StartBat    = Join-Path $ProjectRoot "start.bat"
$LogFile     = Join-Path $LauncherDir "last-run.log"

if (-not (Test-Path -LiteralPath $StartBat)) {
    $missingCmd = '/k "echo [ERROR] Could not find start.bat at: {0} & echo."' -f $StartBat
    Start-Process -FilePath "cmd.exe" -ArgumentList $missingCmd -WorkingDirectory $ProjectRoot
    exit 1
}

function Test-AppServerListening {
    param([int]$Port = 8767)
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne(400, $false)
        if ($connected -and $client.Connected) {
            $client.EndConnect($iar)
            $client.Close()
            return $true
        }
        $client.Close()
    } catch {}
    return $false
}

function Get-ProjectProcesses {
    try {
        return Get-CimInstance Win32_Process -ErrorAction Stop
    } catch {
        try {
            return Get-WmiObject Win32_Process -ErrorAction Stop
        } catch {
            return @()
        }
    }
}

$rootLower       = $ProjectRoot.ToLowerInvariant()
$folderNameLower = (Split-Path -Leaf $ProjectRoot).ToLowerInvariant()
$allProcs        = @(Get-ProjectProcesses)

# Check if this app's server is already running & listening (e.g., accidental double-click on taskbar icon)
$mainPyRunning = $false
foreach ($p in $allProcs) {
    $pname = if ($p.Name) { $p.Name.ToLowerInvariant() } else { "" }
    $pcmd  = if ($p.CommandLine) { $p.CommandLine.ToLowerInvariant() } else { "" }
    if (($pname -like "*python*") -and ($pcmd.Contains("main.py")) -and ($pcmd.Contains($rootLower) -or $pcmd.Contains($folderNameLower))) {
        $mainPyRunning = $true
        break
    }
}

if ($mainPyRunning -and (Test-AppServerListening -Port 8767)) {
    exit 0
}

# Clean up any stale/hung hidden launcher.ps1 or start.bat cmd.exe from THIS project folder
# (e.g. a leftover hidden cmd.exe stuck on `pause` after an interrupted run or pull.bat,
# which would otherwise keep launcher/last-run.log exclusively locked!)
$staleLaunchers = @()
$staleStartBats = @()
foreach ($p in $allProcs) {
    if ($p.ProcessId -eq $PID) { continue }
    $pname = if ($p.Name) { $p.Name.ToLowerInvariant() } else { "" }
    $pcmd  = if ($p.CommandLine) { $p.CommandLine.ToLowerInvariant() } else { "" }
    $matchesFolder = $pcmd.Contains($rootLower) -or $pcmd.Contains($folderNameLower)
    if (-not $matchesFolder) { continue }

    if (($pname -like "*powershell*" -or $pname -like "*pwsh*") -and $pcmd.Contains("launcher.ps1")) {
        $staleLaunchers += $p.ProcessId
    } elseif (($pname -like "*cmd*") -and $pcmd.Contains("start.bat")) {
        $staleStartBats += $p.ProcessId
    }
}

# Kill stale launcher.ps1 wrappers first so they never pop up an error window when stale start.bat dies
foreach ($spid in $staleLaunchers) {
    try { Stop-Process -Id $spid -Force -ErrorAction SilentlyContinue } catch {}
}
foreach ($spid in $staleStartBats) {
    try { Stop-Process -Id $spid -Force -ErrorAction SilentlyContinue } catch {}
}

# Verify last-run.log is writable (wait briefly for OS file handle release; fall back if externally locked)
function Test-FileWritable {
    param([string]$Path)
    try {
        $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::Write, [System.IO.FileShare]::Read)
        $fs.Close()
        return $true
    } catch {
        return $false
    }
}

$ActiveLogFile = $LogFile
$writable = $false
for ($i = 0; $i -lt 10; $i++) {
    if (Test-FileWritable -Path $ActiveLogFile) {
        $writable = $true
        break
    }
    Start-Sleep -Milliseconds 200
}
if (-not $writable) {
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $ActiveLogFile = Join-Path $LauncherDir ("last-run-{0}.log" -f $stamp)
}

# Wrap the entire command in outer quotes so cmd.exe /c preserves inner quotes around paths with spaces.
# Redirect `< NUL` so any `pause` inside start.bat exits immediately instead of hanging hidden forever.
$cmdArgs = '/c "call "{0}" < NUL > "{1}" 2>&1"' -f $StartBat, $ActiveLogFile

$proc = Start-Process -FilePath "cmd.exe" `
    -ArgumentList $cmdArgs `
    -WorkingDirectory $ProjectRoot `
    -WindowStyle Hidden `
    -PassThru `
    -Wait

$exitCode = $proc.ExitCode

if ($exitCode -ne 0) {
    $escapedLog = $ActiveLogFile.Replace("'", "''")
    $tailCmd = "powershell -NoProfile -Command ""if (Test-Path -LiteralPath '{0}') {{ Get-Content -LiteralPath '{0}' -Tail 60 }} else {{ Write-Host '(Log file not found)' }}""" -f $escapedLog
    $errCmd = '/k "echo =================================================================== & echo  [ERROR] start.bat exited with code {0} & echo  Log: {1} & echo  Showing last 60 lines of log: & echo =================================================================== & echo. & {2} & echo. & echo =================================================================== & echo  [ERROR] start.bat exited with code {0} (full log: {1}) & echo =================================================================== & echo."' -f $exitCode, $ActiveLogFile, $tailCmd
    Start-Process -FilePath "cmd.exe" `
        -ArgumentList $errCmd `
        -WorkingDirectory $ProjectRoot
}

exit $exitCode
