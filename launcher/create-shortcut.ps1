# Creates a Desktop shortcut "<ProjectName>.lnk" that runs launcher/launcher.ps1 hidden.
# Right-click the created shortcut -> Show more options -> Pin to taskbar.

$LauncherDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $LauncherDir
$ProjectName = Split-Path -Leaf $ProjectRoot
$LauncherPs1 = Join-Path $LauncherDir "launcher.ps1"

if (-not (Test-Path -LiteralPath $LauncherPs1)) {
    Write-Error "launcher.ps1 not found at: $LauncherPs1"
    exit 1
}

$DesktopPath  = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopPath "$ProjectName.lnk"

# Look for a project .ico file in launcher/, project root, or static/ (excluding bundled runtime folders)
$IconFile = $null
$IconSearchPaths = @(
    $LauncherDir,
    $ProjectRoot,
    (Join-Path $ProjectRoot "static")
)
foreach ($dir in $IconSearchPaths) {
    if (Test-Path -LiteralPath $dir) {
        $found = Get-ChildItem -LiteralPath $dir -Filter "*.ico" -File -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) {
            $IconFile = $found
            break
        }
    }
}

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath       = "powershell.exe"
$Shortcut.Arguments        = '-WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}"' -f $LauncherPs1
$Shortcut.WorkingDirectory = $ProjectRoot
$Shortcut.WindowStyle      = 7  # 7 = Minimized
$Shortcut.Description      = "Launch $ProjectName (hidden console)"

if ($IconFile) {
    $Shortcut.IconLocation = "$($IconFile.FullName),0"
    Write-Host "[OK] Using project icon: $($IconFile.FullName)"
} else {
    Write-Host "[INFO] No project .ico file found; using default icon."
    Write-Host "       To use a custom icon later, place any .ico file in '$LauncherDir' (or the project root)"
    Write-Host "       and re-run create-shortcut.ps1, OR right-click the shortcut -> Properties -> Change Icon."
}

$Shortcut.Save()

Write-Host ""
Write-Host "[OK] Desktop shortcut created: $ShortcutPath"
Write-Host "     Target    : $($Shortcut.TargetPath)"
Write-Host "     Arguments : $($Shortcut.Arguments)"
Write-Host "     Start in  : $($Shortcut.WorkingDirectory)"
Write-Host "     Window    : Minimized (7)"
Write-Host ""
Write-Host "To pin to taskbar (Windows 11):"
Write-Host "  Right-click '$ProjectName.lnk' on Desktop -> Show more options -> Pin to taskbar"
