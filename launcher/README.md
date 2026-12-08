# Hidden Taskbar Launcher

Runs `start.bat` completely hidden (no black `cmd.exe` console window), saves all stdout and stderr to `launcher/last-run.log`, and opens a visible `cmd /k` window **only** if `start.bat` exits with a non-zero exit code.

---

## 1. Create the Desktop Shortcut
Open PowerShell in the project root and run:

```powershell
powershell.exe -ExecutionPolicy Bypass -File ".\launcher\create-shortcut.ps1"
```

This creates **`Centralized Order System Setup.lnk`** on your Desktop.

---

## 2. Pin the Shortcut to the Taskbar
- **Windows 11:** Right-click **`Centralized Order System Setup.lnk`** on your Desktop → **Show more options** → **Pin to taskbar**.
- **Windows 10:** Right-click **`Centralized Order System Setup.lnk`** on your Desktop → **Pin to taskbar**.

*(Once pinned to the taskbar, you may delete the Desktop shortcut if you don't need it, though keeping it makes icon updates easier.)*

---

## 3. View the Log Live
While the program is running, open PowerShell and run:

```powershell
Get-Content ".\launcher\last-run.log" -Wait
```

Press `Ctrl+C` to stop watching the log (this does **not** stop the running app).

---

## 4. Changing the Icon (Optional)
No custom `.ico` file is currently in the project, so the shortcut uses the default PowerShell icon. To set a custom icon:
- **Option A:** Drop any `.ico` file (for example `launcher\app.ico`) into `launcher\` or the project root and re-run `create-shortcut.ps1`, then re-pin to the taskbar.
- **Option B:** Right-click the shortcut → **Properties** → **Shortcut** tab → **Change Icon...** → browse to your `.ico` file → **OK**.
