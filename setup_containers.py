import json
import os
import sys
import re
import shutil
import zipfile
import urllib.parse
from pathlib import Path
import lz4.block

from config.settings import PROFILE_DIR, SERVER_PORT

DASHBOARD_URL = f"http://127.0.0.1:{SERVER_PORT}"
DEFAULT_LOGIN_REDIRECT = "https://merchant.grab.com/portal"
DEFAULT_LOGIN_URL = f"https://weblogin.grab.com/merchant/login?service_id=MEXUSERS&redirect={urllib.parse.quote(DEFAULT_LOGIN_REDIRECT, safe='')}"

COLORS = ["blue", "turquoise", "green", "yellow", "orange", "red", "pink", "purple"]
ICONS = ["cart", "food", "briefcase", "gift", "chill", "circle"]

def get_stores_file() -> Path:
    return Path(__file__).resolve().parent / "config" / "stores.json"

def load_stores() -> list:
    stores_file = get_stores_file()
    if stores_file.exists():
        try:
            with open(stores_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and len(data) > 0:
                    changed = False
                    for idx, s in enumerate(data, start=1):
                        cur_name = s.get("name", "")
                        if not cur_name:
                            expected = f"Store {idx:02d}"
                            if cur_name != expected:
                                s["name"] = expected
                                changed = True
                    if changed:
                        try:
                            with open(stores_file, "w", encoding="utf-8") as wf:
                                json.dump(data, wf, indent=2, ensure_ascii=False)
                        except Exception:
                            pass
                    return data
        except Exception as e:
            print(f"[!] Error loading stores.json: {e}")
    return []

def generate_stores_config(count: int, preserve_existing: bool = True, force_fresh: bool = False) -> list:
    """
    Generates or updates config/stores.json to contain exactly `count` store entries.
    In the Setup Edition, stores start unassigned ('Store 01', 'Store 02'...) until
    the operator logs in and the real name is auto-detected.
    """
    stores_file = get_stores_file()
    stores_file.parent.mkdir(parents=True, exist_ok=True)

    existing_stores = load_stores() if (preserve_existing and not force_fresh) else []
    new_stores = []

    for idx in range(1, count + 1):
        store_id = f"store_{idx:02d}"
        if idx <= len(existing_stores) and not force_fresh:
            s = dict(existing_stores[idx - 1])
            s["id"] = store_id
            cur_name = s.get("name", "")
            if not cur_name:
                s["name"] = f"Store {idx:02d}"
            if not s.get("merchant_url"):
                s["merchant_url"] = DEFAULT_LOGIN_REDIRECT
            new_stores.append(s)
        else:
            new_stores.append({
                "id": store_id,
                "grab_id": "",
                "name": f"Store {idx:02d}",
                "merchant_url": DEFAULT_LOGIN_REDIRECT,
                "email": ""
            })

    with open(stores_file, "w", encoding="utf-8") as f:
        json.dump(new_stores, f, indent=2, ensure_ascii=False)

    print(f"[*] Generated config/stores.json with {len(new_stores)} stores (Store 01 - Store {count:02d}).")
    return new_stores

def write_containers_json(stores: list, profile_dir: Path = PROFILE_DIR) -> dict:
    """Generates containers.json with isolated contexts and synchronizes to APPDATA profiles."""
    profile_dir.mkdir(parents=True, exist_ok=True)
    containers_file = profile_dir / "containers.json"
    identities = [
        {"icon": "fingerprint", "color": "blue", "public": True, "userContextId": 1, "l10nId": "user-context-personal"},
        {"icon": "briefcase", "color": "orange", "public": True, "userContextId": 2, "l10nId": "user-context-work"},
        {"icon": "dollar", "color": "green", "public": True, "userContextId": 3, "l10nId": "user-context-banking"},
        {"icon": "cart", "color": "pink", "public": True, "userContextId": 4, "l10nId": "user-context-shopping"},
        {"public": False, "icon": "", "color": "", "name": "userContextIdInternal.thumbnail", "accessKey": "", "userContextId": 5},
        {"userContextId": 4294967295, "public": False, "icon": "", "color": "", "name": "userContextIdInternal.webextStorageLocal", "accessKey": ""}
    ]

    for idx, s in enumerate(stores, start=1):
        num_m = re.search(r'\d+', s.get("id", ""))
        num = int(num_m.group(0)) if num_m else idx
        identities.append({
            "userContextId": 5 + num,
            "public": True,
            "icon": ICONS[(num - 1) % len(ICONS)],
            "color": COLORS[(num - 1) % len(COLORS)],
            "name": f"store_{num}",
            "accessKey": ""
        })

    max_cid = max([id_obj["userContextId"] for id_obj in identities if id_obj["userContextId"] != 4294967295], default=5 + len(stores))

    containers_data = {
        "version": 6,
        "lastUserContextId": max_cid,
        "identities": identities
    }

    try:
        with open(containers_file, "w", encoding="utf-8") as f:
            json.dump(containers_data, f, indent=2)
    except Exception as e:
        print(f"[!] Error writing containers.json to {containers_file}: {e}")

    # Synchronize containers.json into APPDATA profiles
    appdata = os.environ.get("APPDATA")
    if appdata:
        ff_profiles_base = Path(appdata) / "Mozilla" / "Firefox" / "Profiles"
        if ff_profiles_base.exists():
            for p_dir in ff_profiles_base.iterdir():
                if p_dir.is_dir():
                    try:
                        with open(p_dir / "containers.json", "w", encoding="utf-8") as f:
                            json.dump(containers_data, f, indent=2)
                    except Exception:
                        pass
    return containers_data

def append_stores_live(count: int) -> tuple:
    """
    Appends `count` stores to existing stores.json without touching or resetting existing stores.
    Returns (new_entries, full_stores_list).
    """
    stores_file = get_stores_file()
    existing = load_stores()
    
    max_num = 0
    for s in existing:
        m = re.search(r'\d+', s.get("id", ""))
        if m:
            val = int(m.group(0))
            if val > max_num:
                max_num = val
    if max_num == 0:
        max_num = len(existing)

    new_entries = []
    for i in range(1, count + 1):
        new_num = max_num + i
        sid = f"store_{new_num:02d}"
        entry = {
            "id": sid,
            "grab_id": "",
            "name": f"Store {new_num:02d}",
            "merchant_url": DEFAULT_LOGIN_REDIRECT,
            "email": ""
        }
        new_entries.append(entry)
        existing.append(entry)

    with open(stores_file, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2, ensure_ascii=False)

    write_containers_json(existing)
    print(f"[*] Appended {count} stores (now {len(existing)} stores total) without restarting.")
    return new_entries, existing

def remove_stores_live(count: int = None, store_ids: list = None) -> tuple:
    """
    Removes stores from stores.json without restarting.
    Can remove by count (from the end) or by specific store_ids.
    Returns (removed_store_ids, remaining_stores_list).
    """
    stores_file = get_stores_file()
    existing = load_stores()
    if not existing:
        return [], []

    to_remove_ids = []
    if store_ids:
        to_remove_ids = [sid for sid in store_ids if any(s.get("id") == sid for s in existing)]
    elif count and count > 0:
        actual_count = min(count, max(0, len(existing) - 1))
        if actual_count > 0:
            to_remove_ids = [s["id"] for s in existing[-actual_count:]]

    if not to_remove_ids:
        return [], existing

    remaining = [s for s in existing if s["id"] not in to_remove_ids]
    with open(stores_file, "w", encoding="utf-8") as f:
        json.dump(remaining, f, indent=2, ensure_ascii=False)

    write_containers_json(remaining)
    print(f"[*] Removed {len(to_remove_ids)} stores {to_remove_ids} (now {len(remaining)} stores total) without restarting.")
    return to_remove_ids, remaining

def ensure_firefox_unrestricted():
    """Ensure Firefox engine allows sideloaded extensions without signature blocks."""
    raw_candidates = [
        Path(__file__).resolve().parent / "chromium_engine" / "firefox-1555" / "firefox",
    ]
    eng_dir = Path(__file__).resolve().parent / "chromium_engine"
    if eng_dir.exists():
        for d in eng_dir.glob("firefox*"):
            if (d / "firefox").exists():
                raw_candidates.append(d / "firefox")
            if (d / "omni.ja").exists():
                raw_candidates.append(d)

    seen = set()
    firefox_candidates = []
    for c in raw_candidates:
        try:
            rc = c.resolve()
        except Exception:
            rc = c
        if rc not in seen:
            seen.add(rc)
            firefox_candidates.append(rc)

    for ff_dir in firefox_candidates:
        omni = ff_dir / "omni.ja"
        if not omni.exists():
            continue
        try:
            with open(omni, "rb") as f:
                data = f.read()
            target1 = b'  MOZ_REQUIRE_SIGNING: true,'
            repl1   = b' MOZ_REQUIRE_SIGNING: false,'
            target2 = b'  MOZ_ALLOW_ADDON_SIDELOAD: false,'
            repl2   = b'  MOZ_ALLOW_ADDON_SIDELOAD:  true,'
            if target1 in data or target2 in data:
                patched = data.replace(target1, repl1, 1).replace(target2, repl2, 1)
                with open(omni, "wb") as f:
                    f.write(patched)
                print(f"[*] Patched {omni} to enable sideloaded extensions.", flush=True)
        except Exception as e:
            print(f"[!] Note on omni patch: {e}", flush=True)

def package_and_deploy_extension():
    """Packages Grab Store Bridge extension and deploys to distribution and profile folders."""
    ensure_firefox_unrestricted()
    ext_src = Path(__file__).resolve().parent / "extension"
    if not ext_src.exists():
        return

    # Target A: Distribution XPI for Firefox Enterprise Policy
    dist_dir = Path(__file__).resolve().parent / "chromium_engine" / "firefox-1555" / "firefox" / "distribution"
    dist_dir.mkdir(parents=True, exist_ok=True)
    dist_xpi = dist_dir / "grab-store-bridge.xpi"

    with zipfile.ZipFile(dist_xpi, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in ext_src.rglob("*"):
            if f.is_file() and not f.name.endswith(".tmp") and not f.name.endswith(".bak") and f.name != "content_grab_prev.js":
                arcname = f.relative_to(ext_src)
                zf.write(f, arcname)
    print(f"[*] Packaged Grab Store Bridge extension into {dist_xpi}")

    # Policies.json to force-install the extension
    dist_policies = dist_dir / "policies.json"
    policies_data = {
        "policies": {
            "ExtensionSettings": {
                "grab-store-bridge@airkitchen.local": {
                    "installation_mode": "force_installed",
                    "install_url": dist_xpi.resolve().as_uri()
                }
            },
            "PasswordManagerEnabled": True
        }
    }
    with open(dist_policies, "w", encoding="utf-8") as pf:
        json.dump(policies_data, pf, indent=2)

    def safe_copy_file(s: Path, d: Path):
        try:
            shutil.copy2(s, d)
        except OSError:
            pass

    # Target B: Profile extensions directory
    ext_dest_dir = PROFILE_DIR / "extensions"
    ext_dest_dir.mkdir(parents=True, exist_ok=True)
    safe_copy_file(dist_xpi, ext_dest_dir / "grab-store-bridge@airkitchen.local.xpi")

    # Also deploy to distro extensions directories
    dist_ext_dir = dist_dir / "extensions"
    dist_ext_dir.mkdir(parents=True, exist_ok=True)
    safe_copy_file(dist_xpi, dist_ext_dir / "grab-store-bridge@airkitchen.local.xpi")

    browser_dist = dist_dir.parent / "browser" / "distribution"
    browser_dist.mkdir(parents=True, exist_ok=True)
    safe_copy_file(dist_policies, browser_dist / "policies.json")
    browser_ext = browser_dist / "extensions"
    browser_ext.mkdir(parents=True, exist_ok=True)
    safe_copy_file(dist_xpi, browser_ext / "grab-store-bridge@airkitchen.local.xpi")

    ext_dest = ext_dest_dir / "grab-store-bridge@airkitchen.local"
    if ext_dest.exists():
        shutil.rmtree(ext_dest)

    # Clean up any conflicting Windows Registry discovery to avoid duplicate addon entries
    try:
        import winreg
        key_path = r"Software\Mozilla\Firefox\Extensions"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, "grab-store-bridge@airkitchen.local")
    except Exception:
        pass

    # Register directly in profile extensions.json
    register_extension_in_profile(PROFILE_DIR, dist_xpi)

    # Clear startupCache in target profiles to force Firefox to rebuild WebExtension bytecode
    startup_cache = PROFILE_DIR / "startupCache"
    if startup_cache.exists():
        try:
            shutil.rmtree(startup_cache)
            print(f"[*] Cleared startupCache in {PROFILE_DIR} for clean WebExtension reload.")
        except Exception:
            pass

    # Target C: Synchronize to standard Firefox profiles in APPDATA
    appdata = os.environ.get("APPDATA")
    if appdata:
        ff_profiles_base = Path(appdata) / "Mozilla" / "Firefox" / "Profiles"
        if ff_profiles_base.exists():
            for p_dir in ff_profiles_base.iterdir():
                if p_dir.is_dir() and p_dir != PROFILE_DIR:
                    try:
                        p_ext_dir = p_dir / "extensions"
                        p_ext_dir.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(dist_xpi, p_ext_dir / "grab-store-bridge@airkitchen.local.xpi")
                        p_ext_dest = p_ext_dir / "grab-store-bridge@airkitchen.local"
                        if p_ext_dest.exists():
                            shutil.rmtree(p_ext_dest)
                        register_extension_in_profile(p_dir, dist_xpi)
                    except Exception:
                        pass
    clear_all_extension_caches()
    clean_stale_profile_storage()

def register_extension_in_profile(prof: Path, dist_xpi: Path):
    """Directly registers or updates grab-store-bridge as active in the profile extensions.json."""
    try:
        import uuid
        ext_json = prof / "extensions.json"
        data = {"schemaVersion": 37, "addons": []}
        if ext_json.exists():
            try:
                with open(ext_json, "r", encoding="utf-8") as rf:
                    loaded = json.load(rf)
                    if isinstance(loaded, dict) and "addons" in loaded:
                        data = loaded
            except Exception:
                pass

        ext_id = "grab-store-bridge@airkitchen.local"
        ext_version = "2.25"
        try:
            manifest_path = Path(__file__).resolve().parent / "extension" / "manifest.json"
            if manifest_path.exists():
                with open(manifest_path, "r", encoding="utf-8") as mf:
                    ext_version = json.load(mf).get("version", ext_version)
        except Exception:
            pass
        xpi_target = prof / "extensions" / f"{ext_id}.xpi"
        root_uri = f"jar:{xpi_target.resolve().as_uri()}!/"

        new_addons = []
        found = False
        for a in data.get("addons", []):
            if a.get("id") == ext_id:
                if not found:
                    a["version"] = ext_version
                    a["active"] = True
                    a["userDisabled"] = False
                    a["appDisabled"] = False
                    a["embedderDisabled"] = False
                    a["softDisabled"] = False
                    a["visible"] = True
                    a["rootURI"] = root_uri
                    a["location"] = "app-profile"
                    a["signedState"] = None
                    a["strictCompatibility"] = False
                    new_addons.append(a)
                    found = True
            else:
                new_addons.append(a)
        data["addons"] = new_addons

        if not found:
            entry = {
                "id": ext_id,
                "syncGUID": str(uuid.uuid4()),
                "version": ext_version,
                "type": "extension",
                "loader": None,
                "updateURL": None,
                "installOrigins": None,
                "manifestVersion": 2,
                "optionsURL": None,
                "optionsType": None,
                "optionsBrowserStyle": True,
                "aboutURL": None,
                "defaultLocale": {
                    "name": "Centralized Grab Store Bridge",
                    "description": "Bridges 35 isolated Grab Merchant container tabs to the Centralized Order Dashboard in 1 browser window.",
                    "creator": None,
                    "developers": None,
                    "translators": None,
                    "contributors": None
                },
                "visible": True,
                "active": True,
                "userDisabled": False,
                "appDisabled": False,
                "embedderDisabled": False,
                "applyBackgroundUpdates": 1,
                "skinnable": False,
                "sourceURI": None,
                "releaseNotesURI": None,
                "softDisabled": False,
                "foreignInstall": False,
                "strictCompatibility": False,
                "locales": [],
                "targetApplications": [
                    {"id": "toolkit@mozilla.org", "minVersion": None, "maxVersion": None}
                ],
                "targetPlatforms": [],
                "signedDate": None,
                "seen": True,
                "dependencies": [],
                "incognito": "spanning",
                "userPermissions": {
                    "permissions": ["contextualIdentities", "cookies", "tabs"],
                    "origins": [
                        "http://127.0.0.1:8767/*",
                        "http://localhost:8767/*",
                        "https://*.grab.com/*",
                        "https://weblogin.grab.com/*",
                        "https://accounts.grab.com/*",
                        "https://merchant.grab.com/*"
                    ],
                    "data_collection": []
                },
                "optionalPermissions": {"permissions": [], "origins": [], "data_collection": []},
                "requestedPermissions": {
                    "permissions": ["contextualIdentities", "cookies", "tabs"],
                    "origins": [
                        "http://127.0.0.1:8767/*",
                        "http://localhost:8767/*",
                        "https://*.grab.com/*",
                        "https://weblogin.grab.com/*",
                        "https://accounts.grab.com/*",
                        "https://merchant.grab.com/*"
                    ],
                    "data_collection": []
                },
                "icons": {},
                "iconURL": None,
                "blocklistAttentionDismissed": False,
                "blocklistState": 0,
                "blocklistURL": None,
                "startupData": None,
                "hidden": False,
                "installTelemetryInfo": None,
                "recommendationState": None,
                "rootURI": root_uri,
                "location": "app-profile"
            }
            data.setdefault("addons", []).append(entry)

        with open(ext_json, "w", encoding="utf-8") as wf:
            json.dump(data, wf, indent=2)

    except Exception as e:
        print(f"[!] Warning registering extension in {prof}: {e}")

def clear_all_extension_caches():
    """Purge Firefox startupCache and addonStartup.json.lz4 so Firefox reloads extension bytecode cleanly without hanging on large cache2 folders."""
    targets = [PROFILE_DIR]
    localappdata = os.environ.get("LOCALAPPDATA")

    if localappdata:
        targets.extend(list(Path(localappdata).glob("CentralizedOrderSystem_*/profiles/*")))

    seen = set()
    for prof in targets:
        try:
            prof = prof.resolve()
        except Exception:
            pass
        if prof in seen or not prof.is_dir():
            continue
        seen.add(prof)
        sc = prof / "startupCache"
        if sc.exists():
            try:
                shutil.rmtree(sc, ignore_errors=True)
            except Exception:
                pass
        as_lz4 = prof / "addonStartup.json.lz4"
        if as_lz4.exists():
            try:
                as_lz4.unlink()
            except Exception:
                pass
    print("[*] Cleared Firefox startup caches for clean WebExtension reload.", flush=True)

def clean_stale_profile_storage():
    """Purge only startupCache from Firefox profile (never delete cache2 which can contain thousands of files and hang startup)."""
    sc_dir = PROFILE_DIR / "startupCache"
    if sc_dir.exists():
        try:
            shutil.rmtree(sc_dir, ignore_errors=True)
        except Exception:
            pass

def ensure_profile_and_session(store_count: int = None, force: bool = False, force_login: bool = False, force_fresh: bool = False) -> bool:
    """
    Sets up Firefox containers profile, container identities, user preferences,
    and 2-window sessionstore.jsonlz4 for the specified store count.
    """
    clean_stale_profile_storage()
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    backups_dir = PROFILE_DIR / "sessionstore-backups"
    backups_dir.mkdir(parents=True, exist_ok=True)

    if store_count is not None and store_count > 0:
        stores = generate_stores_config(store_count, preserve_existing=(not force_fresh), force_fresh=force_fresh)
    else:
        stores = load_stores()
        if not stores:
            stores = generate_stores_config(5, preserve_existing=False, force_fresh=True)

    num_stores = len(stores)

    # 1. Generate containers.json with store_1 through store_N
    write_containers_json(stores)
    print(f"[*] Generated containers.json (store_1 - store_{num_stores}, version 6) in {PROFILE_DIR}")

    # 2. Generate user.js & prefs.js (Balanced RAM Optimization — smooth performance, no GC thrashing, 100% isolated containers)
    user_prefs = [
        'user_pref("browser.startup.page", 3);',
        'user_pref("browser.tabs.unloadOnLowMemory", false);',
        # Balanced Process Pooling: share 8 content processes across 25-35 container tabs (cuts ~1.5-2+ GB RAM without lag)
        # Containers still isolate cookies, localStorage, IndexedDB, and Grab sessions via OriginAttributes (userContextId)
        'user_pref("fission.webContentIsolationStrategy", 0);',
        'user_pref("dom.ipc.processCount", 8);',
        'user_pref("dom.ipc.processCount.webIsolated", 1);',
        'user_pref("dom.ipc.processPrelaunch.enabled", false);',
        'user_pref("fission.bfcacheInParent", false);',
        # Memory & Cache Optimization (capped 64 MB disk cache + Firefox's native incremental GC so shared processes never GC-thrash)
        'user_pref("browser.cache.disk.enable", true);',
        'user_pref("browser.cache.disk.capacity", 65536);',
        'user_pref("browser.cache.memory.enable", true);',
        'user_pref("browser.cache.memory.capacity", 32768);',
        'user_pref("browser.cache.offline.enable", false);',
        'user_pref("network.http.use-cache", true);',
        'user_pref("browser.sessionhistory.max_total_viewers", 0);',
        'user_pref("browser.sessionhistory.max_entries", 5);',
        'user_pref("image.mem.surfacecache.max_size_kb", 65536);',
        'user_pref("image.mem.discardable", true);',
        'user_pref("javascript.options.mem.gc_incremental", true);',
        'user_pref("browser.tabs.remote.warmup.enabled", false);',
        'user_pref("browser.tabs.animate", false);',
        'user_pref("toolkit.cosmeticAnimations.enabled", false);',
        # Disable unused Firefox background services (Telemetry, Pocket, SafeBrowsing, Sync, Prefetch)
        'user_pref("browser.safebrowsing.malware.enabled", false);',
        'user_pref("browser.safebrowsing.phishing.enabled", false);',
        'user_pref("browser.safebrowsing.downloads.enabled", false);',
        'user_pref("extensions.pocket.enabled", false);',
        'user_pref("identity.fxaccounts.enabled", false);',
        'user_pref("toolkit.telemetry.enabled", false);',
        'user_pref("toolkit.telemetry.unified", false);',
        'user_pref("datareporting.healthreport.uploadEnabled", false);',
        'user_pref("app.normandy.enabled", false);',
        'user_pref("browser.newtabpage.activity-stream.feeds.telemetry", false);',
        'user_pref("browser.newtabpage.activity-stream.telemetry", false);',
        'user_pref("browser.ping-centre.telemetry", false);',
        'user_pref("network.prefetch-next", false);',
        'user_pref("network.dns.disablePrefetch", true);',
        'user_pref("network.predictor.enabled", false);',
        # Keep all store tabs actively monitoring orders in background (NEVER sleep/throttle timers)
        'user_pref("browser.sessionstore.restore_on_demand", false);',
        'user_pref("browser.sessionstore.restore_hidden_tabs", true);',
        'user_pref("dom.timeout.enable_budget_timer_throttling", false);',
        'user_pref("dom.timeout.background_throttling_max_budget", -1);',
        'user_pref("dom.timeout.background_budget_regenerate_rate", 1000);',
        'user_pref("dom.min_background_timeout_value", 10);',
        'user_pref("network.http.max-persistent-connections-per-server", 64);',
        'user_pref("network.http.max-connections", 256);',
        'user_pref("privacy.userContext.enabled", true);',
        'user_pref("privacy.userContext.ui.enabled", true);',
        'user_pref("privacy.userContext.longPressBehavior", 2);',
        'user_pref("signon.rememberSignons", true);',
        'user_pref("signon.autofillForms", true);',
        'user_pref("signon.storeWhenAutocompleteOff", true);',
        'user_pref("browser.formfill.enable", true);',
        'user_pref("signon.showAutoCompleteFooter", true);',
        'user_pref("signon.showAutoCompleteOrigins", true);',
        'user_pref("signon.firefoxRelay.feature", "disabled");',
        'user_pref("signon.generation.enabled", false);',
        'user_pref("browser.tabs.warnOnClose", false);',
        'user_pref("browser.aboutwelcome.enabled", false);',
        'user_pref("browser.shell.checkDefaultBrowser", false);',
        'user_pref("browser.sessionstore.resume_session_once", true);',
        'user_pref("browser.sessionstore.resume_from_crash", true);',
        'user_pref("browser.sessionstore.max_resumed_crashes", -1);',
        'user_pref("browser.sessionstore.privacy_level", 0);',
        'user_pref("browser.sessionstore.interval", 60000);',
        'user_pref("xpinstall.signatures.required", false);',
        'user_pref("extensions.installDistroAddons", true);',
        'user_pref("security.fileuri.strict_origin_policy", false);',
        'user_pref("extensions.autoDisableScopes", 0);',
        'user_pref("extensions.enabledScopes", 15);',
        'user_pref("extensions.experiments.enabled", true);',
        'user_pref("extensions.webextensions.restrictedDomains", "");',
        'user_pref("media.autoplay.default", 0);',
        'user_pref("media.autoplay.blocking_policy", 0);',
        'user_pref("media.autoplay.allow-extension-background-pages", true);'
    ]

    user_js_file = PROFILE_DIR / "user.js"
    with open(user_js_file, "w", encoding="utf-8") as f:
        f.write("\n".join(user_prefs) + "\n")

    prefs_file = PROFILE_DIR / "prefs.js"
    existing_prefs = ""
    if prefs_file.exists():
        with open(prefs_file, "r", encoding="utf-8", errors="ignore") as f:
            existing_prefs = f.read()

    # Strip any previously written entries for managed prefs (plus legacy aggressive GC prefs that caused lag)
    managed_pref_keys = [
        "javascript.options.mem.high_water_mark",
        "javascript.options.mem.gc_high_frequency_heap_growth_max",
        "javascript.options.mem.gc_low_frequency_heap_growth",
    ]
    for p in user_prefs:
        if p.startswith('user_pref("'):
            managed_pref_keys.append(p.split('"')[1])

    lines = [
        line for line in existing_prefs.splitlines()
        if not any(f'"{k}"' in line for k in managed_pref_keys)
    ]
    lines.extend(user_prefs)
    with open(prefs_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    # 3. Package and deploy extension
    package_and_deploy_extension()

    # 4. Check existing session if preserving
    session_file = PROFILE_DIR / "sessionstore.jsonlz4"
    recovery_file = backups_dir / "recovery.jsonlz4"
    persistent_backup = PROFILE_DIR / "saved_sessions" / "active_stores_backup.jsonlz4"

    has_valid_session = False
    valid_source = None
    valid_data = None

    if not force and not force_login:
        for cand in [recovery_file, session_file, backups_dir / "recovery.baklz4", backups_dir / "previous.jsonlz4", persistent_backup]:
            if cand.exists() and cand.stat().st_size > 100:
                try:
                    with open(cand, "rb") as f:
                        f.seek(8)
                        size = int.from_bytes(f.read(4), "little")
                        data = json.loads(lz4.block.decompress(f.read(), uncompressed_size=size))
                        windows = data.get("windows", [])
                        for w in windows:
                            c_tabs = [t for t in w.get("tabs", []) if t.get("userContextId", 0) >= 6]
                            if len(c_tabs) >= max(1, num_stores // 2):
                                has_valid_session = True
                                valid_source = cand
                                valid_data = data
                                break
                        if has_valid_session:
                            break
                except Exception:
                    pass

    if not force and not force_login and has_valid_session and valid_data:
        print(f"[*] Preserving active store session from {valid_source.name} (active logins & cookies intact).")
        windows = valid_data.get("windows", [])
        has_dash_window = False
        for w in windows:
            for t in w.get("tabs", []):
                for e in t.get("entries", []):
                    u = (e.get("url") or "").lower()
                    if f"{SERVER_PORT}" in u or "dashboard" in u:
                        has_dash_window = True
                        break
                if has_dash_window:
                    break
            if has_dash_window:
                break

        if not has_dash_window:
            dash_tab = {
                "entries": [{"url": DASHBOARD_URL, "title": "Centralized Grab Order Viewer - Dashboard"}],
                "index": 1,
                "userContextId": 0
            }
            dash_win = {"tabs": [dash_tab], "selected": 1, "_closedTabs": []}
            windows.insert(0, dash_win)
            valid_data["windows"] = windows
            valid_data["selectedWindow"] = 1

        # Ensure all store tabs are muted by default so Grab sound does not double
        for w in windows:
            for t in w.get("tabs", []):
                if t.get("userContextId", 0) != 0:
                    t["muted"] = True

        raw_bytes = json.dumps(valid_data).encode("utf-8")
        compressed = lz4.block.compress(raw_bytes, store_size=False)
        moz_data = b"mozLz40\0" + len(raw_bytes).to_bytes(4, "little") + compressed

        persistent_backup.parent.mkdir(parents=True, exist_ok=True)
        for target in [session_file, recovery_file, backups_dir / "recovery.baklz4", backups_dir / "previous.jsonlz4", persistent_backup]:
            try:
                with open(target, "wb") as f:
                    f.write(moz_data)
            except Exception:
                pass
        print(f"[*] Preserved session verified with {len(windows)} windows (Window 1: Dashboard | Window 2: {num_stores} Store Tabs).")
        return True

    # 5. Generate fresh 2-window session (Window 1: Dashboard | Window 2: N Isolated Store Tabs)
    print(f"[*] Generating clean 2-window session (Window 1: Dashboard | Window 2: {num_stores} Isolated Store Tabs on Grab Merchant Login)...")

    dash_tab = {
        "entries": [
            {
                "url": DASHBOARD_URL,
                "title": "Centralized Grab Order Viewer - Dashboard"
            }
        ],
        "index": 1,
        "userContextId": 0
    }

    store_tabs = []
    for idx, s in enumerate(stores, start=1):
        target_url = s.get("merchant_url", DEFAULT_LOGIN_REDIRECT)
        if not target_url or force_login:
            target_url = DEFAULT_LOGIN_REDIRECT

        direct_login_url = f"https://weblogin.grab.com/merchant/login?service_id=MEXUSERS&redirect={urllib.parse.quote(target_url, safe='')}"

        clean_name = s.get('name', '').strip()
        if not clean_name :
            clean_name = f"Store {idx:02d}"
        store_title = clean_name
        store_tabs.append({
            "entries": [
                {
                    "url": direct_login_url,
                    "title": f"store_{idx} - {store_title}"
                }
            ],
            "index": 1,
            "userContextId": 5 + idx,
            "muted": True
        })

    session_obj = {
        "version": ["sessionrestore", 1],
        "windows": [
            {
                "tabs": [dash_tab],
                "selected": 1,
                "_closedTabs": []
            },
            {
                "tabs": store_tabs,
                "selected": 1,
                "_closedTabs": []
            }
        ],
        "selectedWindow": 2,
        "_closedWindows": []
    }

    raw_bytes = json.dumps(session_obj).encode("utf-8")
    compressed = lz4.block.compress(raw_bytes, store_size=False)
    moz_data = b"mozLz40\0" + len(raw_bytes).to_bytes(4, "little") + compressed

    persistent_backup.parent.mkdir(parents=True, exist_ok=True)
    for dest in [session_file, recovery_file, backups_dir / "recovery.baklz4", backups_dir / "previous.jsonlz4", persistent_backup]:
        with open(dest, "wb") as f:
            f.write(moz_data)

    print(f"[SUCCESS] Configured session with {num_stores} isolated container tabs (store_1 - store_{num_stores}) in Window 2!")
    return True

def cleanup_stale_app_processes():
    """Safely terminate any lingering Firefox or main.py processes belonging ONLY to this app folder."""
    try:
        import psutil
        app_root = str(Path(__file__).resolve().parent).lower()
        my_pid = os.getpid()
        killed = 0
        for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
            try:
                pid = proc.info.get("pid")
                if not pid or pid == my_pid:
                    continue
                name = (proc.info.get("name") or "").lower()
                exe = (proc.info.get("exe") or "").lower()
                cmdline = " ".join(proc.info.get("cmdline") or []).lower()

                is_app_firefox = ("firefox" in name) and (app_root in exe or "firefox_stores_profile" in cmdline)
                is_app_server = ("python" in name) and ("main.py" in cmdline) and (app_root in exe or app_root in cmdline)

                if is_app_firefox or is_app_server:
                    proc.terminate()
                    killed += 1
            except Exception:
                pass
        if killed > 0:
            import time
            time.sleep(1.0)
            for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
                try:
                    pid = proc.info.get("pid")
                    if not pid or pid == my_pid:
                        continue
                    name = (proc.info.get("name") or "").lower()
                    exe = (proc.info.get("exe") or "").lower()
                    cmdline = " ".join(proc.info.get("cmdline") or []).lower()
                    if (("firefox" in name) and (app_root in exe or "firefox_stores_profile" in cmdline)) or \
                       (("python" in name) and ("main.py" in cmdline) and (app_root in exe or app_root in cmdline)):
                        proc.kill()
                except Exception:
                    pass
            print(f"[*] Cleaned up {killed} lingering background process(es) from previous session.", flush=True)
    except Exception:
        pass

if __name__ == "__main__":
    cleanup_stale_app_processes()
    count_arg = None
    force_flag = "--force" in sys.argv
    force_login_flag = "--force-login" in sys.argv
    for arg in sys.argv[1:]:
        if arg.isdigit():
            count_arg = int(arg)
            break
    ensure_profile_and_session(store_count=count_arg, force=force_flag, force_login=force_login_flag)

