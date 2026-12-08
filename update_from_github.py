import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO_OWNER = "notmhyk"
REPO_NAME = "Centralized-Order-System-Setup"
REPO_BRANCH = "main"

APP_ROOT = Path(__file__).resolve().parent

# Branch-local files and large engines that MUST NEVER be overwritten or deleted during an update
PROTECTED_PATHS = {
    "config/stores.json",
    "config/store_selector.json",
    "github_token.txt",
    "pull.bat",  # Handled safely only if content actually differs (written atomically)
}

PROTECTED_TOP_DIRS = {
    "chromium_engine",
    "python_runtime",
    ".venv",
    "venv",
    "env",
    "sessions",
    "data",
    "logs",
    ".git",
    "__pycache__",
}


def load_github_token() -> str:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        return token
    token_file = APP_ROOT / "github_token.txt"
    if token_file.exists():
        try:
            return token_file.read_text(encoding="utf-8").strip()
        except Exception:
            pass
    return ""


def build_headers(token: str = "") -> dict:
    headers = {
        "User-Agent": "Centralized-Order-System-Updater/1.0",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def stop_running_app_processes():
    """Cleanly stop any running launcher, start.bat, Firefox, or main.py processes belonging ONLY to this folder."""
    try:
        import psutil
    except ImportError:
        return

    app_root_lower = str(APP_ROOT).lower()
    my_pid = os.getpid()
    protected_pids = {my_pid}
    try:
        ppid = os.getppid()
        if ppid:
            protected_pids.add(ppid)
        for parent in psutil.Process(my_pid).parents():
            protected_pids.add(parent.pid)
    except Exception:
        pass

    launcher_targets = []
    app_targets = []

    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            pid = proc.info.get("pid")
            if not pid or pid in protected_pids:
                continue
            name = (proc.info.get("name") or "").lower()
            exe = (proc.info.get("exe") or "").lower()
            cmdline = " ".join(proc.info.get("cmdline") or []).lower()

            # Stop hidden launcher.ps1 and start.bat cmd.exe FIRST so launcher.ps1
            # won't pop up an error window and start.bat won't hang on `pause` locking last-run.log.
            is_app_launcher = (
                ("powershell" in name or "pwsh" in name)
                and (app_root_lower in cmdline)
                and ("launcher.ps1" in cmdline)
            )
            is_app_start_bat = (
                ("cmd" in name)
                and (app_root_lower in cmdline)
                and ("start.bat" in cmdline)
            )
            is_app_firefox = ("firefox" in name) and (app_root_lower in exe or "firefox_stores_profile" in cmdline)
            is_app_server = ("python" in name) and ("main.py" in cmdline) and (app_root_lower in exe or app_root_lower in cmdline)

            if is_app_launcher or is_app_start_bat:
                launcher_targets.append(proc)
            elif is_app_firefox or is_app_server:
                app_targets.append(proc)
        except Exception:
            pass

    total_targets = len(launcher_targets) + len(app_targets)
    if total_targets == 0:
        return

    print(f"[*] Stopping {total_targets} running app process(es) before applying update...", flush=True)

    # Phase 1: Stop launcher.ps1 & start.bat wrappers first
    if launcher_targets:
        for proc in launcher_targets:
            try:
                proc.terminate()
            except Exception:
                pass
        time.sleep(0.6)
        for proc in launcher_targets:
            try:
                if proc.is_running():
                    proc.kill()
            except Exception:
                pass

    # Phase 2: Stop Firefox & main.py server
    if app_targets:
        for proc in app_targets:
            try:
                proc.terminate()
            except Exception:
                pass
        time.sleep(1.2)
        for proc in app_targets:
            try:
                if proc.is_running():
                    proc.kill()
            except Exception:
                pass
    time.sleep(0.5)


def get_ssl_context() -> ssl.SSLContext:
    """Build an SSL context using bundled Mozilla CA certs (certifi / pip._vendor.certifi) plus Windows system certs."""
    cafile = None
    try:
        import certifi
        cafile = certifi.where()
    except Exception:
        try:
            from pip._vendor import certifi as pip_certifi
            cafile = pip_certifi.where()
        except Exception:
            cafile = None

    if cafile and os.path.exists(cafile):
        ctx = ssl.create_default_context(cafile=cafile)
        try:
            ctx.load_default_certs()
        except Exception:
            pass
        return ctx
    return ssl.create_default_context()


def curl_download_bytes(url: str, token: str = "") -> bytes:
    """Fallback downloader using Windows native curl.exe (uses Windows SChannel TLS store)."""
    cmd = ["curl.exe", "-fsSL", "--ssl-no-revoke", "-H", "User-Agent: Centralized-Order-System-Updater/1.0"]
    if token:
        cmd.extend(["-H", f"Authorization: Bearer {token}"])
    cmd.append(url)
    res = subprocess.run(cmd, capture_output=True, timeout=90)
    if res.returncode != 0:
        err_msg = (res.stderr or b"").decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"curl failed (code {res.returncode}): {err_msg}")
    return res.stdout


def fetch_latest_commit_info(token: str) -> dict:
    url = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/commits/{REPO_BRANCH}"
    req = urllib.request.Request(url, headers=build_headers(token))
    try:
        with urllib.request.urlopen(req, context=get_ssl_context(), timeout=15) as resp:
            raw = resp.read()
    except Exception:
        try:
            raw = curl_download_bytes(url, token)
        except Exception:
            return {}
    try:
        data = json.loads(raw.decode("utf-8"))
        sha = (data.get("sha") or "")[:7]
        commit_obj = data.get("commit") or {}
        msg = (commit_obj.get("message") or "").splitlines()[0].strip()
        date = ((commit_obj.get("committer") or {}).get("date") or "")
        return {"sha": sha, "message": msg, "date": date}
    except Exception:
        return {}


def download_repo_zip(token: str) -> bytes:
    if token:
        url = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/zipball/{REPO_BRANCH}"
    else:
        url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/heads/{REPO_BRANCH}.zip"

    req = urllib.request.Request(url, headers=build_headers(token))
    try:
        with urllib.request.urlopen(req, context=get_ssl_context(), timeout=60) as resp:
            total_str = resp.headers.get("Content-Length")
            total = int(total_str) if (total_str and total_str.isdigit()) else 0
            chunks = []
            downloaded = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = min(100, int(downloaded * 100 / total))
                    bar_len = 30
                    filled = int(bar_len * pct / 100)
                    bar = "#" * filled + "-" * (bar_len - filled)
                    print(f"\r[*] Downloading update: [{bar}] {pct:3d}% ({downloaded // 1024} KB / {total // 1024} KB)", end="", flush=True)
                else:
                    print(f"\r[*] Downloading update: {downloaded // 1024} KB...", end="", flush=True)
            print("", flush=True)
            return b"".join(chunks)
    except urllib.error.HTTPError:
        raise
    except Exception as first_err:
        print(f"\n[*] Switching to Windows native HTTPS downloader ({first_err})...", flush=True)
        return curl_download_bytes(url, token)


def apply_zip_update(zip_bytes: bytes) -> tuple:
    updated_files = []
    skipped_unchanged = 0
    requirements_changed = False
    pending_pull_bat = None

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        members = zf.infolist()
        if not members:
            raise RuntimeError("Downloaded archive is empty.")

        # GitHub zip archives always wrap files in a single top-level folder (e.g. Repo-main/)
        root_prefix = members[0].filename.split("/")[0] + "/"

        for info in members:
            if info.is_dir():
                continue
            rel_posix = info.filename
            if rel_posix.startswith(root_prefix):
                rel_posix = rel_posix[len(root_prefix):]
            rel_posix = rel_posix.strip("/")
            if not rel_posix:
                continue

            top_part = rel_posix.split("/")[0]
            if top_part in PROTECTED_TOP_DIRS:
                continue

            if rel_posix.lower() in PROTECTED_PATHS and rel_posix.lower() != "pull.bat":
                continue

            new_data = zf.read(info.filename)
            dest = APP_ROOT / Path(rel_posix)

            if dest.exists():
                try:
                    if dest.read_bytes() == new_data:
                        skipped_unchanged += 1
                        continue
                except Exception:
                    pass

            if rel_posix.lower() == "pull.bat":
                pending_pull_bat = (dest, new_data)
                updated_files.append(rel_posix)
                continue

            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp_dest = dest.with_suffix(dest.suffix + ".upd_tmp")
            tmp_dest.write_bytes(new_data)
            os.replace(tmp_dest, dest)
            updated_files.append(rel_posix)

            if rel_posix.lower() == "requirements.txt":
                requirements_changed = True

    # Write updated pull.bat last (if it changed) so running batch execution is unaffected
    if pending_pull_bat is not None:
        dest, new_data = pending_pull_bat
        try:
            dest.write_bytes(new_data)
        except Exception:
            pass

    return updated_files, skipped_unchanged, requirements_changed


def main() -> int:
    print("===================================================================", flush=True)
    print("    Centralized Order System - GitHub Auto-Updater (pull.bat)", flush=True)
    print("===================================================================", flush=True)
    print(f"[INFO] Repository : https://github.com/{REPO_OWNER}/{REPO_NAME} ({REPO_BRANCH})", flush=True)
    print(f"[INFO] App Folder : {APP_ROOT}", flush=True)
    print("", flush=True)

    token = load_github_token()

    # 1. Check latest commit metadata
    print("[*] Checking latest version on GitHub...", flush=True)
    commit = fetch_latest_commit_info(token)
    if commit.get("sha"):
        print(f"[OK] Latest GitHub version: [{commit['sha']}] {commit['message']}", flush=True)
        if commit.get("date"):
            print(f"     Updated at: {commit['date']}", flush=True)
    else:
        print("[*] Connecting to GitHub archive...", flush=True)

    # 2. Download archive BEFORE stopping running app (if offline, don't kill the running app!)
    try:
        zip_bytes = download_repo_zip(token)
    except urllib.error.HTTPError as e:
        print(f"\n[ERROR] GitHub returned HTTP {e.code}: {e.reason}", flush=True)
        if e.code in (401, 403, 404):
            print("[HINT] If the repository is Private, save a read-only GitHub token in 'github_token.txt' inside this folder.", flush=True)
        return 1
    except Exception as e:
        print(f"\n[ERROR] Failed to download update from GitHub: {e}", flush=True)
        print("[HINT] Please check your internet connection and try again.", flush=True)
        return 1

    # 3. Stop any running Firefox / server instances from this folder so files aren't locked
    stop_running_app_processes()

    # 4. Extract updated files safely (preserving stores.json, engines, and Firefox logins/cookies)
    print("[*] Applying updated files (branch stores.json, logins & engines preserved)...", flush=True)
    try:
        updated_files, skipped_unchanged, requirements_changed = apply_zip_update(zip_bytes)
    except Exception as e:
        print(f"[ERROR] Failed to apply update: {e}", flush=True)
        return 1

    if updated_files:
        print(f"[OK] Updated {len(updated_files)} file(s) ({skipped_unchanged} unchanged):", flush=True)
        for f in updated_files[:20]:
            print(f"     + {f}", flush=True)
        if len(updated_files) > 20:
            print(f"     ... and {len(updated_files) - 20} more file(s)", flush=True)
    else:
        print(f"[OK] Already up to date! ({skipped_unchanged} files verified, 0 changes needed).", flush=True)

    # 5. If requirements.txt changed, install any newly added dependencies automatically
    if requirements_changed:
        print("\n[*] requirements.txt updated - syncing Python packages...", flush=True)
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "-r", str(APP_ROOT / "requirements.txt")])

    # 6. Repackage extension & refresh container policies
    setup_script = APP_ROOT / "setup_containers.py"
    if setup_script.exists():
        print("\n[*] Rebuilding Firefox store bridge extension & container policies...", flush=True)
        res = subprocess.run([sys.executable, "-u", str(setup_script)])
        if res.returncode != 0:
            print("[WARNING] setup_containers.py reported an issue (will retry on start.bat).", flush=True)

    # Record installed version locally
    if commit.get("sha"):
        try:
            ver_info = {
                "sha": commit["sha"],
                "message": commit["message"],
                "date": commit["date"],
                "pulled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            (APP_ROOT / ".last_update.json").write_text(json.dumps(ver_info, indent=2), encoding="utf-8")
        except Exception:
            pass

    print("", flush=True)
    print("===================================================================", flush=True)
    if commit.get("sha"):
        print(f" [SUCCESS] Update complete! Version: {commit['message']} ({commit['sha']})", flush=True)
    else:
        print(" [SUCCESS] Update complete!", flush=True)
    print(" - Your branch stores (config/stores.json) and Grab logins are intact.", flush=True)
    print("===================================================================", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
