import os
from pathlib import Path

# Environment & Base Paths (Setup Edition)
APP_ENV = os.environ.get("APP_ENV", "setup")
IS_SETUP_MODE = (APP_ENV.lower() == "setup")
IS_TESTING = False

# Ensure bundled Chromium engine is found if PLAYWRIGHT_BROWSERS_PATH is not set in environment
if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
    bundled_engine = Path(__file__).resolve().parent.parent / "chromium_engine"
    if bundled_engine.exists():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(bundled_engine)

LOCAL_APPDATA = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
APP_DATA_FOLDER_NAME = "CentralizedOrderSystem_Setup"
APP_DATA_DIR = Path(LOCAL_APPDATA) / APP_DATA_FOLDER_NAME
PROFILES_DIR = APP_DATA_DIR / "profiles"
PROFILE_DIR = PROFILES_DIR / "firefox_stores_profile"
DASHBOARD_PROFILE_DIR = PROFILES_DIR / "dashboard_profile"
DATA_DIR = APP_DATA_DIR / "data"
DB_PATH = DATA_DIR / "orders_audit.db"

# Session storage directory for isolated store contexts
SESSIONS_DIR = Path(__file__).resolve().parent.parent / "sessions"

# Ensure runtime directories exist
PROFILES_DIR.mkdir(parents=True, exist_ok=True)
PROFILE_DIR.mkdir(parents=True, exist_ok=True)
DASHBOARD_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

# Server Networking (Strictly Loopback on isolated port 8767)
SERVER_HOST = os.environ.get("SERVER_HOST", "127.0.0.1")
SERVER_PORT = int(os.environ.get("SERVER_PORT", "8767"))
DASHBOARD_URL = f"http://{SERVER_HOST}:{SERVER_PORT}"

# Tab Opening Concurrency & Controls
TAB_OPEN_BATCH_SIZE = 3          # Open 3 tabs at a time to prevent network/CPU saturation
TAB_OPEN_STAGGER_SECONDS = 1.0   # Pause between tab batches
HEALTH_CHECK_INTERVAL_SECONDS = 5.0
TELEMETRY_INTERVAL_SECONDS = 2.0

# Firefox Browser Preferences (Balanced RAM Optimization + isolated multi-session order monitoring)
FIREFOX_USER_PREFS = {
    "media.autoplay.default": 0,                     # Allow audio ringtone autoplay without gesture
    "dom.min_background_timeout_value": 10,          # Prevent excessive background timer throttling
    "dom.timeout.enable_budget_timer_throttling": False,
    "dom.timeout.background_throttling_max_budget": -1,
    "browser.tabs.unloadOnLowMemory": False,         # Prevent unloading/discarding inactive tabs
    "browser.sessionstore.restore_on_demand": False,
    "browser.sessionstore.restore_hidden_tabs": True,
    "browser.tabs.remote.warmup.enabled": False,     # Save RAM by disabling tab pre-warming
    "browser.sessionstore.interval": 60000,          # Avoid redundant session write overhead
    "fission.webContentIsolationStrategy": 0,        # Share content process pool (containers still isolate cookies/storage)
    "dom.ipc.processCount": 8,                       # Balanced pool of 8 content processes for 25-35 stores
    "dom.ipc.processCount.webIsolated": 1,
    "dom.ipc.processPrelaunch.enabled": False,
    "fission.bfcacheInParent": False,
    "browser.sessionhistory.max_total_viewers": 0,   # Disable BFCache DOM snapshots in RAM
    "browser.sessionhistory.max_entries": 5,
    "image.mem.surfacecache.max_size_kb": 65536,     # Cap decoded image surface cache at 64 MB
    "image.mem.discardable": True,
    "javascript.options.mem.gc_incremental": True,
    "network.http.max-persistent-connections-per-server": 64,
    "network.http.max-connections": 256,
    "dom.webnotifications.enabled": True,
}
FIREFOX_ARGS = [
    "-no-remote"
]

# Browser Chromium Flags (Retained for backward compatibility)
CHROMIUM_OPTIMIZATION_ARGS = [
    "--autoplay-policy=no-user-gesture-required",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling,TabFreeze,ProactiveTabFreezeAndDiscard",
    "--disable-breakpad",
    "--disable-client-side-phishing-detection",
    "--disable-component-update",
    "--disable-default-apps",
    "--disable-extensions",
    "--disable-hang-monitor",
    "--disable-ipc-flooding-protection",
    "--disable-popup-blocking",
    "--disable-prompt-on-repost",
    "--disable-sync",
    "--force-color-profile=srgb",
    "--metrics-recording-only",
    "--no-first-run",
    "--password-store=basic",
    "--use-mock-keychain",
]

# Grab Login & Signals
MANAGER_LOGIN_URL = "https://merchant.grab.com/portal"
DEFAULT_MERCHANT_URL = "https://merchant.grab.com/portal"

