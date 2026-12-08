Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public class WinPositioner {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern bool EnumWindows(EnumWindowsProc enumProc, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

    [DllImport("user32.dll", CharSet = CharSet.Auto, SetLastError = true)]
    public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll")]
    public static extern bool MoveWindow(IntPtr hWnd, int X, int Y, int nWidth, int nHeight, bool bRepaint);

    [DllImport("user32.dll")]
    public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    public class WinItem {
        public IntPtr Handle;
        public string Title;
        public uint ProcessId;
    }

    public static List<WinItem> GetFirefoxTopWindows() {
        var results = new List<WinItem>();
        var pids = new HashSet<uint>();
        foreach (var p in System.Diagnostics.Process.GetProcessesByName("firefox")) {
            pids.Add((uint)p.Id);
        }

        EnumWindows((hWnd, lParam) => {
            if (!IsWindowVisible(hWnd)) return true;
            uint pid;
            GetWindowThreadProcessId(hWnd, out pid);
            if (pids.Contains(pid)) {
                var sb = new StringBuilder(512);
                GetWindowText(hWnd, sb, sb.Capacity);
                string title = sb.ToString().Trim();
                if (!string.IsNullOrEmpty(title)) {
                    results.Add(new WinItem { Handle = hWnd, Title = title, ProcessId = pid });
                }
            }
            return true;
        }, IntPtr.Zero);

        return results;
    }
}
"@

$screen = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$dashWidth = [Math]::Floor($screen.Width * 0.38)
$storesWidth = $screen.Width - $dashWidth
$height = $screen.Height
$top = $screen.Y
$left = $screen.X

# Allow windows a moment to render
Start-Sleep -Milliseconds 600

$windows = [WinPositioner]::GetFirefoxTopWindows()

if ($windows.Count -ge 2) {
    $dashWin = $windows | Where-Object { $_.Title -like "*Dashboard*" -or $_.Title -like "*8767*" -or $_.Title -like "*Centralized*" } | Select-Object -First 1
    $storesWin = $windows | Where-Object { $_.Handle -ne $dashWin.Handle } | Select-Object -First 1

    if (-not $dashWin -or -not $storesWin) {
        $dashWin = $windows[0]
        $storesWin = $windows[1]
    }

    # SW_RESTORE = 9
    [void][WinPositioner]::ShowWindow($dashWin.Handle, 9)
    [void][WinPositioner]::MoveWindow($dashWin.Handle, $left, $top, $dashWidth, $height, $true)

    [void][WinPositioner]::ShowWindow($storesWin.Handle, 9)
    [void][WinPositioner]::MoveWindow($storesWin.Handle, ($left + $dashWidth), $top, $storesWidth, $height, $true)
} elseif ($windows.Count -eq 1) {
    $w = $windows[0]
    $isDash = ($w.Title -like "*Dashboard*" -or $w.Title -like "*8767*" -or $w.Title -like "*Centralized*")
    [void][WinPositioner]::ShowWindow($w.Handle, 9)
    if ($isDash) {
        [void][WinPositioner]::MoveWindow($w.Handle, $left, $top, $dashWidth, $height, $true)
    } else {
        [void][WinPositioner]::MoveWindow($w.Handle, ($left + $dashWidth), $top, $storesWidth, $height, $true)
    }
}

