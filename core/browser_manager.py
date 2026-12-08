import asyncio
import json
import logging
import os
import psutil
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional
from playwright.async_api import async_playwright, Browser, BrowserContext, Page, Playwright

from config.settings import (
    SERVER_PORT,
    PROFILE_DIR,
    DASHBOARD_PROFILE_DIR,
    SESSIONS_DIR,
    FIREFOX_USER_PREFS,
    FIREFOX_ARGS,
    TAB_OPEN_BATCH_SIZE,
    TAB_OPEN_STAGGER_SECONDS,
    MANAGER_LOGIN_URL,
    DASHBOARD_URL,
    HEALTH_CHECK_INTERVAL_SECONDS
)
from core.order_detector import OrderDetector

logger = logging.getLogger("GrabMonitor1B.BrowserManager")

class StoreTabSession:
    def __init__(self, store_config: dict, detector: OrderDetector):
        self.config = store_config
        self.store_id = store_config["id"]
        self.grab_id = store_config.get("grab_id", "")
        self.store_name = store_config["name"]
        self.merchant_url = store_config["merchant_url"]
        self.detector = detector
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self.is_opened = False
        self.session_file: Path = SESSIONS_DIR / f"{self.store_id}.json"
        self._last_saved_at: float = 0.0

    async def save_storage_state(self):
        """
        Saves the store's authentication cookies and local storage state
        to its own dedicated session file (e.g., sessions/store_01.json).
        Uses atomic file replacement to protect against corrupt files.
        """
        if self.context and not self.context.is_closed():
            try:
                self.session_file.parent.mkdir(parents=True, exist_ok=True)
                temp_file = self.session_file.with_suffix(".tmp")
                await self.context.storage_state(path=str(temp_file))
                if temp_file.exists():
                    temp_file.replace(self.session_file)
                    self._last_saved_at = time.time()
                    logger.debug(f"Saved session state for {self.store_id} -> {self.session_file.name}")
            except Exception as e:
                logger.debug(f"Note saving session for {self.store_id}: {e}")

class BrowserManager:
    def __init__(self, stores_config: List[dict], event_bus, window_manager):
        self.stores_config = stores_config
        self.event_bus = event_bus
        self.window_manager = window_manager
        
        self._playwright: Optional[Playwright] = None
        self.dashboard_context: Optional[BrowserContext] = None
        
        # ONE Playwright-managed Firefox browser process managing 35 isolated store contexts
        self.stores_browser: Optional[Browser] = None
        self.firefox_process: Optional[subprocess.Popen] = None
        
        # Preserved Manager Account workflow (its own isolated context & session)
        self.manager_context: Optional[BrowserContext] = None
        self.manager_session_file: Path = SESSIONS_DIR / "manager.json"
        self.login_page: Optional[Page] = None
        
        # Dashboard page (Browser 1)
        self.dashboard_page: Optional[Page] = None
        
        self.sessions: Dict[str, StoreTabSession] = {}
        self.is_manager_logged_in = False
        self.tabs_opened = False
        self.is_opening_tabs = False
        self._first_store_opened = False
        self._browser_lock = asyncio.Lock()
        
        self.selector_file = Path(__file__).resolve().parent.parent / "config" / "store_selector.json"
        self._store_selector = ""
        self._load_saved_selector()

        self._health_check_task: Optional[asyncio.Task] = None
        self._scanner_task: Optional[asyncio.Task] = None
        self._is_shutting_down = False
        self._is_setting_up_stores = False
        self._rr_poll_idx = 0
        self._rr_dom_idx = 0
        self._last_launch_time = time.time()
        self._last_auto_relaunch_time = 0.0
        self._last_extension_sync = 0.0
        self.pending_extension_actions: List[dict] = []

        for conf in self.stores_config:
            store_id = conf["id"]
            detector = OrderDetector(
                store_id=store_id,
                store_name=conf["name"],
                event_bus=self.event_bus,
                grab_id=conf.get("grab_id", ""),
                merchant_url=conf.get("merchant_url", "")
            )
            self.sessions[store_id] = StoreTabSession(conf, detector)

    @property
    def context(self) -> Optional[BrowserContext]:
        """Backward-compatibility property returning manager_context or first active store context."""
        if self.manager_context and not self.manager_context.is_closed():
            return self.manager_context
        for s in self.sessions.values():
            if s.context and not s.context.is_closed():
                return s.context
        return None

    @staticmethod
    def _get_valid_storage_state(path: Path) -> Optional[str]:
        """Validates that a saved storageState JSON file exists and contains readable data."""
        if path.exists() and path.stat().st_size > 10:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict) and ("cookies" in data or "origins" in data):
                        return str(path)
            except Exception as e:
                logger.warning(f"Session file {path.name} is invalid JSON ({e}), ignoring.")
        return None

    @staticmethod
    def get_firefox_exe() -> str:
        bundled = Path(__file__).resolve().parent.parent / "chromium_engine" / "firefox-1555" / "firefox" / "firefox.exe"
        if bundled.exists():
            return str(bundled)
        system_paths = [
            r"C:\Program Files\Mozilla Firefox\firefox.exe",
            r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe"
        ]
        for p in system_paths:
            if os.path.exists(p):
                return p
        return "firefox"

    def _sync_initial_states_from_session_profile(self, profile_dir: Path):
        """
        Inspects sessionstore.jsonlz4 / recovery.jsonlz4 to instantly hydrate store
        sessions with their current authenticated state and merchant URLs.
        """
        import lz4.block
        for name in ["sessionstore.jsonlz4", "sessionstore-backups/recovery.jsonlz4", "saved_sessions/active_35_stores_backup.jsonlz4"]:
            f = profile_dir / name
            if f.exists() and f.stat().st_size > 100:
                try:
                    with open(f, "rb") as fp:
                        fp.seek(8)
                        size = int.from_bytes(fp.read(4), "little")
                        data = json.loads(lz4.block.decompress(fp.read(), uncompressed_size=size))
                    
                    found_auth_count = 0
                    for w in data.get("windows", []):
                        for t in w.get("tabs", []):
                            ctx = t.get("userContextId", 0)
                            if ctx >= 6:
                                store_idx = ctx - 5
                                sid = f"store_{store_idx:02d}"
                                if sid in self.sessions:
                                    entries = t.get("entries", [])
                                    url = (entries[-1].get("url", "") if entries else "").lower()
                                    if "login" in url or "auth" in url or "signin" in url or "weblogin" in url:
                                        self.sessions[sid].detector.login_status = "LOGIN_REQUIRED"
                                        self.sessions[sid].detector.monitoring_status = "MONITORING"
                                        self.sessions[sid].detector.update_activity()
                                    elif ("merchant.grab.com" in url or "grab.com" in url) and ("order" in url or "portal" in url):
                                        self.sessions[sid].detector.login_status = "AUTHENTICATED"
                                        self.sessions[sid].detector.monitoring_status = "MONITORING"
                                        self.sessions[sid].detector.update_activity()
                                        found_auth_count += 1
                    if found_auth_count > 0:
                        self.is_manager_logged_in = True
                        self.tabs_opened = True
                        logger.info(f"Hydrated initial store statuses from {name}: {found_auth_count} stores authenticated.")
                        break
                except Exception as e:
                    logger.debug(f"Note reading initial session from {name}: {e}")

    async def initialize_and_launch(self):
        """
        Automatically launches on startup:
          - Window 1: Dedicated Dashboard on localhost:8767 (Left Window)
          - Window 2: ONE single browser window with isolated store tabs (Right Window)
        """
        logger.info("Initializing 2-Window Browser Architecture (Window 1: Dashboard | Window 2: Isolated Store Tabs)...")

        # 1. Ensure container profile and session exist
        try:
            from setup_containers import ensure_profile_and_session, PROFILE_DIR as CONTAINERS_PROFILE
            ensure_profile_and_session()
            self._sync_initial_states_from_session_profile(CONTAINERS_PROFILE)
        except Exception as e:
            logger.warning(f"Note ensuring container profile: {e}")
            CONTAINERS_PROFILE = PROFILE_DIR

        # 2. Launch Firefox process with dedicated store profile
        ff_exe = self.get_firefox_exe()
        logger.info(f"Launching Firefox ({ff_exe}) with profile: {CONTAINERS_PROFILE}")
        try:
            self.firefox_process = subprocess.Popen([
                ff_exe,
                "-profile", str(CONTAINERS_PROFILE)
            ])
            self.tabs_opened = True
            self._last_launch_time = time.time()
            logger.info("Firefox launched successfully with 2 windows (Dashboard + Store Tabs).")
        except Exception as e:
            logger.error(f"Failed to launch Firefox process: {e}")

        # Broadcast initial hydrated state to dashboard immediately
        try:
            await self._broadcast_all_stores_state()
        except Exception:
            pass

        # Start background health evaluator
        self._health_check_task = asyncio.create_task(self._continuous_health_loop())
        logger.info("Firefox 2-window launch sequence complete. Ready for operation.")

    async def setup_and_launch_stores(self, store_count: int, force_login: bool = True, force_fresh: bool = True) -> dict:
        """
        Dynamically generates N store profiles and isolated containers,
        restarts Firefox with Window 1 (Dashboard) and Window 2 (N Grab Login tabs),
        re-docks the windows side-by-side, and synchronizes the dashboard state.
        """
        self._is_setting_up_stores = True
        try:
          async with self._browser_lock:
            logger.info(f"Setting up {store_count} stores (force_login={force_login}, force_fresh={force_fresh})...")
            from setup_containers import ensure_profile_and_session, PROFILE_DIR as CONTAINERS_PROFILE

            # 1. Close/kill existing Firefox process cleanly
            if self.firefox_process:
                try:
                    self.firefox_process.terminate()
                except Exception:
                    pass
                self.firefox_process = None

            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/IM", "firefox.exe"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except Exception:
                pass

            await asyncio.sleep(1.0)

            # 2. Generate containers and fresh 2-window session
            ensure_profile_and_session(store_count=store_count, force=True, force_login=force_login, force_fresh=force_fresh)

            # 3. Reload store configurations
            stores_file = Path(__file__).resolve().parent.parent / "config" / "stores.json"
            if stores_file.exists():
                with open(stores_file, "r", encoding="utf-8") as f:
                    self.stores_config = json.load(f)

            # 4. Rebuild sessions & detectors
            self.sessions.clear()
            for conf in self.stores_config:
                store_id = conf["id"]
                detector = OrderDetector(
                    store_id=store_id,
                    store_name=conf["name"],
                    event_bus=self.event_bus,
                    grab_id=conf.get("grab_id", ""),
                    merchant_url=conf.get("merchant_url", "")
                )
                self.sessions[store_id] = StoreTabSession(conf, detector)

            # 5. Launch Firefox process with new session
            ff_exe = self.get_firefox_exe()
            logger.info(f"Launching Firefox ({ff_exe}) with {len(self.sessions)} stores profile: {CONTAINERS_PROFILE}")
            try:
                self.firefox_process = subprocess.Popen([
                    ff_exe,
                    "-profile", str(CONTAINERS_PROFILE)
                ])
                self.tabs_opened = True
                self._last_launch_time = time.time()
                self.is_manager_logged_in = False
                logger.info(f"Firefox relaunched with {len(self.sessions)} store tabs in Window 2.")
            except Exception as e:
                logger.error(f"Failed to relaunch Firefox process: {e}")

            # 6. Broadcast new stores list immediately
            await self._broadcast_all_stores_state()

            return {
                "status": "ok",
                "store_count": len(self.sessions),
                "message": f"Successfully configured and launched {len(self.sessions)} stores."
            }
        finally:
            self._is_setting_up_stores = False

    async def _auto_dock_loop(self):
        # Automatic side-by-side docking disabled per user request
        pass

    def queue_extension_action(self, action_data: dict):
        self.pending_extension_actions.append(action_data)

    def trigger_auto_relogin(self, store_ids: Optional[List[str]] = None) -> dict:
        """Queues an AUTO_RELOGIN_STORES action for the extension background worker."""
        action = {
            "action": "AUTO_RELOGIN_STORES",
            "store_ids": store_ids
        }
        self.queue_extension_action(action)
        logger.info(f"Queued AUTO_RELOGIN_STORES action for extension (store_ids={store_ids})")
        return {"status": "ok", "message": "Auto re-login queued"}

    def pop_pending_extension_action(self) -> Optional[dict]:
        if self.pending_extension_actions:
            return self.pending_extension_actions.pop(0)
        return None

    async def add_stores_live(self, count: int) -> dict:
        """
        Appends `count` new store profiles and tabs to the running system without restarting.
        Existing stores/profiles/tabs remain completely untouched and active.
        """
        async with self._browser_lock:
            from setup_containers import append_stores_live
            new_entries, full_stores = append_stores_live(count)
            self.stores_config = full_stores

            # Initialize detectors & sessions for newly added stores only
            for conf in new_entries:
                store_id = conf["id"]
                detector = OrderDetector(
                    store_id=store_id,
                    store_name=conf["name"],
                    event_bus=self.event_bus,
                    grab_id=conf.get("grab_id", ""),
                    merchant_url=conf.get("merchant_url", "")
                )
                detector.monitoring_status = "CONNECTING"
                detector.login_status = "LOGIN_REQUIRED"
                self.sessions[store_id] = StoreTabSession(conf, detector)

            # Queue action for Firefox extension to open tabs in running browser
            self.queue_extension_action({
                "action": "ADD_STORES",
                "count": count,
                "stores": new_entries
            })

            # Broadcast new stores list immediately to dashboard
            await self._broadcast_all_stores_state()

            logger.info(f"Added {count} stores live (Total: {len(self.sessions)}). Zero restart.")
            return {
                "status": "ok",
                "added_count": count,
                "total_stores": len(self.sessions),
                "added_stores": [s["id"] for s in new_entries],
                "message": f"Successfully added {count} store(s). Existing {len(self.sessions) - count} store(s) retained without restart."
            }

    async def remove_stores_live(self, count: Optional[int] = None, store_ids: Optional[List[str]] = None) -> dict:
        """
        Removes store profiles and tabs from the running system without restarting.
        The selected store tabs are closed, and remaining stores stay active.
        """
        async with self._browser_lock:
            from setup_containers import remove_stores_live
            removed_ids, remaining_stores = remove_stores_live(count=count, store_ids=store_ids)
            if not removed_ids:
                return {
                    "status": "error",
                    "message": "No stores found to remove or minimum 1 store required."
                }

            self.stores_config = remaining_stores

            # Remove sessions and storage alerts for removed stores
            storage = getattr(self.event_bus, "storage", None)
            for sid in removed_ids:
                if sid in self.sessions:
                    try:
                        self.sessions[sid].detector.monitoring_status = "CLOSED"
                    except Exception:
                        pass
                    del self.sessions[sid]
                if storage and hasattr(storage, "dismiss_alerts_by_store"):
                    try:
                        storage.dismiss_alerts_by_store(sid)
                    except Exception:
                        pass

            # Queue action for Firefox extension to close tabs in running browser
            self.queue_extension_action({
                "action": "REMOVE_STORES",
                "store_ids": removed_ids
            })

            # Broadcast new stores list immediately to dashboard
            await self._broadcast_all_stores_state()

            logger.info(f"Removed {len(removed_ids)} stores live: {removed_ids} (Remaining: {len(self.sessions)}). Zero restart.")
            return {
                "status": "ok",
                "removed_count": len(removed_ids),
                "total_stores": len(self.sessions),
                "removed_stores": removed_ids,
                "message": f"Successfully removed {len(removed_ids)} store(s). Remaining {len(self.sessions)} store(s) active without restart."
            }

    def record_extension_activity(self):
        """Records timestamp of active communication from the Firefox extension."""
        self._last_extension_sync = time.time()
        self.tabs_opened = True

    def is_setup_mode(self) -> bool:
        """
        Returns True if running in setup mode:
        either via settings (APP_ENV == 'setup') or when no stores are authenticated yet.
        """
        from config.settings import IS_SETUP_MODE
        if IS_SETUP_MODE:
            return True
        auth_count = sum(1 for s in self.sessions.values() if s.detector.login_status == "AUTHENTICATED")
        return auth_count == 0

    def is_stores_browser_alive(self) -> bool:
        """
        Returns True if the Stores browser is actively running or communicating.
        """
        now = time.time()
        # 1. Grace period on startup / restart (first 45 seconds)
        if (now - getattr(self, "_last_launch_time", 0)) < 45.0:
            return True

        # 2. Recent extension activity (heartbeat received within 35 seconds)
        if (now - getattr(self, "_last_extension_sync", 0)) < 35.0:
            return True

        # 3. Direct process handle check
        if self.firefox_process and self.firefox_process.poll() is None:
            return True

        # 4. Check if store browser window exists on desktop
        if self.window_manager and self.window_manager.find_browser_window() is not None:
            return True

        # 5. Check running firefox processes via psutil if tabs were previously opened
        if self.tabs_opened:
            try:
                for proc in psutil.process_iter(['name']):
                    if proc.info['name'] and 'firefox' in proc.info['name'].lower():
                        return True
            except Exception:
                pass

        return False

    async def ensure_stores_browser(self) -> Browser:
        """
        Ensures the ONE Playwright-managed Firefox browser process is running.
        If it was closed, exited, or not started, launches Firefox browser process,
        opens the Manager Login context and tab, and resets store session states cleanly.
        """
        async with self._browser_lock:
            if self.is_stores_browser_alive():
                # Ensure Manager Login tab exists in its context
                if not self.login_page or self.login_page.is_closed():
                    try:
                        if not self.manager_context or self.manager_context.is_closed():
                            manager_state = self._get_valid_storage_state(self.manager_session_file)
                            self.manager_context = await self.stores_browser.new_context(
                                storage_state=manager_state,
                                no_viewport=True
                            )
                        self.login_page = await self.manager_context.new_page()
                        self._attach_tab_lifecycle(self.login_page, is_login=True)
                        await self._setup_login_page(self.login_page)
                    except Exception as e:
                        logger.warning(f"Note creating login page on alive context: {e}")
                return self.stores_browser

            logger.info("Stores browser is not open. Launching Playwright-managed Firefox browser process...")

            if self.stores_browser:
                try:
                    await self.stores_browser.close()
                except Exception:
                    pass
                self.stores_browser = None

            if self._playwright is None:
                self._playwright = await async_playwright().start()

            if self.window_manager:
                self.window_manager.clear_stores_cache()

            # Launch ONE Playwright-managed Firefox browser process
            for attempt in range(3):
                try:
                    self.stores_browser = await self._playwright.firefox.launch(
                        headless=False,
                        firefox_user_prefs=FIREFOX_USER_PREFS,
                        args=FIREFOX_ARGS
                    )
                    break
                except Exception as e:
                    if attempt == 2:
                        logger.error(f"Failed to launch Playwright Firefox browser process: {e}")
                        raise
                    logger.warning(f"Stores browser launch attempt {attempt + 1}: {e}")
                    await asyncio.sleep(0.5)

            # Listen for browser disconnect / exit
            self.stores_browser.on("disconnected", lambda _: self._on_stores_browser_disconnected())

            # Reset tab states cleanly so operator can reopen without error reports
            self.tabs_opened = False
            self.is_opening_tabs = False
            self._first_store_opened = False
            for session in self.sessions.values():
                session.context = None
                session.page = None
                session.is_opened = False
                if session.detector.monitoring_status in ("ERROR", "CLOSED"):
                    session.detector.monitoring_status = "PENDING"
                session.detector.login_status = "PENDING"

            # Open Manager Login in its own isolated context (preserving workflow)
            manager_state = self._get_valid_storage_state(self.manager_session_file)
            try:
                self.manager_context = await self.stores_browser.new_context(
                    storage_state=manager_state,
                    no_viewport=True
                )
            except Exception as e:
                logger.warning(f"Failed to load manager session ({e}), launching fresh context")
                self.manager_context = await self.stores_browser.new_context(no_viewport=True)

            self.login_page = await self.manager_context.new_page()
            self._attach_tab_lifecycle(self.login_page, is_login=True)
            await self._setup_login_page(self.login_page)

            await self._broadcast_all_stores_state()
            return self.stores_browser

    async def _setup_login_page(self, page: Page):
        """Configures title tag and navigates to Manager Login URL."""
        try:
            await page.add_init_script("""
                (() => {
                    const tag = '[MANAGER]';
                    const applyTag = () => {
                        if (document.title && !document.title.includes(tag)) {
                            document.title = tag + ' ' + document.title;
                        }
                    };
                    applyTag();
                    document.addEventListener('DOMContentLoaded', applyTag);
                    const titleEl = document.querySelector('title');
                    if (titleEl) new MutationObserver(applyTag).observe(titleEl, { childList: true });
                })();
            """)
        except Exception:
            pass
        try:
            await page.goto(MANAGER_LOGIN_URL, wait_until="commit", timeout=30000)
            logger.info(f"Manager Login loaded in Stores Browser (Browser 2): {MANAGER_LOGIN_URL}")
            await page.bring_to_front()
        except Exception as e:
            logger.debug(f"Login tab load note: {e}")

    def _on_stores_browser_disconnected(self):
        """
        Called when the Firefox browser process exits or is closed by the operator.
        Reflects CLOSED states cleanly without crashing or spamming errors.
        """
        if self._is_shutting_down:
            return
        logger.warning("Stores browser process disconnected / closed by operator.")
        self.login_page = None
        self.manager_context = None
        self.stores_browser = None
        self.is_manager_logged_in = False
        self.tabs_opened = False
        self.is_opening_tabs = False
        self._first_store_opened = False

        for session in self.sessions.values():
            session.context = None
            session.page = None
            session.is_opened = False
            session.detector.monitoring_status = "CLOSED"
            session.detector.login_status = "DISCONNECTED"

        if self.window_manager:
            self.window_manager.clear_stores_cache()

        store_count = len(self.sessions)
        if not self.is_setup_mode():
            asyncio.create_task(self.event_bus.publish_system_alert(
                alert_type="STORES_BROWSER_CLOSED",
                message=f"Stores browser window was closed. Click 'Open All {store_count} Store Tabs' to reopen it.",
                severity="warning"
            ))
        asyncio.create_task(self._broadcast_all_stores_state())

    def _attach_tab_lifecycle(
        self,
        page: Page,
        is_dashboard: bool = False,
        is_login: bool = False,
        session: Optional[StoreTabSession] = None
    ):
        """
        Monitors tab lifecycle without blocking operator closes or minimizing windows:
        If the operator closes an individual store tab, reflects 'CLOSED' on the dashboard
        and allows reopening it via the 'Reopen' button.
        """
        def _on_close(_p):
            if self._is_shutting_down:
                return
            if not self.is_stores_browser_alive():
                return
            if is_dashboard:
                logger.warning("Dashboard tab closed.")
                self.dashboard_page = None
            elif is_login:
                logger.warning("Manager Login tab closed.")
                self.login_page = None
                self.is_manager_logged_in = False
                if self.manager_context and not self.manager_context.is_closed():
                    try:
                        asyncio.create_task(self.manager_context.close())
                    except Exception:
                        pass
                self.manager_context = None
                asyncio.create_task(self._broadcast_all_stores_state())
            elif session is not None:
                logger.warning(f"Store tab {session.store_id} ({session.store_name}) was closed by operator.")
                if session.context and not session.context.is_closed():
                    try:
                        asyncio.create_task(session.context.close())
                    except Exception:
                        pass
                session.context = None
                session.page = None
                session.is_opened = False
                session.detector.monitoring_status = "CLOSED"
                session.detector.login_status = "DISCONNECTED"
                session.detector.update_activity()
                asyncio.create_task(self.event_bus.publish_system_alert(
                    alert_type="STORE_TAB_CLOSED",
                    message=f"Store tab '{session.store_name}' ({session.store_id}) was closed. Click 'Reopen' on the dashboard to reopen it.",
                    severity="warning"
                ))
                asyncio.create_task(self._broadcast_all_stores_state())

        page.on("close", _on_close)

    async def check_manager_login(self) -> bool:
        """
        Evaluates the login tab to detect if manager authentication succeeded.
        Handles Grab's 'Unauthorized access' screens when session is already saved,
        and auto-clicks saved account cards or Continue buttons.
        """
        if not self.is_stores_browser_alive() or not self.login_page or self.login_page.is_closed():
            self.is_manager_logged_in = False
            return False

        try:
            url = self.login_page.url.lower()
            text = await self.login_page.evaluate("() => document.body ? (document.body.innerText || '').toLowerCase() : ''")
            has_password = await self.login_page.evaluate("() => !!document.querySelector('input[type=\"password\"]')")

            # 1. Check if on Grab's 'Unauthorized access' screen (occurs when user is ALREADY logged in and visits /login)
            if "unauthorized" in text and ("role is not authorized" in text or "back to home" in text):
                logger.info("Detected 'Unauthorized access' on login page (already authenticated). Redirecting to portal...")
                try:
                    clicked = await self.login_page.evaluate("""() => {
                        const btns = Array.from(document.querySelectorAll('button, a'));
                        for (const b of btns) {
                            const t = (b.innerText || b.textContent || '').trim().toLowerCase();
                            if (t === 'back to home' || t.includes('back to home')) {
                                b.click();
                                return true;
                            }
                        }
                        return false;
                    }""")
                    if not clicked:
                        await self.login_page.goto("https://merchant.grab.com/portal", wait_until="commit", timeout=15000)
                except Exception:
                    try:
                        await self.login_page.goto("https://merchant.grab.com/portal", wait_until="commit", timeout=15000)
                    except Exception:
                        pass
                self.is_manager_logged_in = True
                return True

            # 2. Check for saved accounts / Continue button to auto-sign in
            if any(login_kw in url for login_kw in ["login", "signin", "accounts.grab.com"]) or has_password:
                try:
                    action = await self.login_page.evaluate("""() => {
                        const isVisible = (el) => {
                            if (!el) return false;
                            const style = window.getComputedStyle(el);
                            return style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0' && (el.offsetWidth > 0 || el.offsetHeight > 0);
                        };

                        const accountSelectors = [
                            '[data-testid*="saved-account"]',
                            '[class*="saved-account"]',
                            '[class*="savedAccount"]',
                            '[class*="accountCard"]',
                            '[class*="account-card"]',
                            'div[role="button"][class*="account"]',
                            'div[class*="avatar"]',
                            'div[class*="Avatar"]',
                            'li[class*="account"]'
                        ];
                        for (const sel of accountSelectors) {
                            const el = document.querySelector(sel);
                            if (isVisible(el)) {
                                el.click();
                                return 'clicked_saved_account: ' + sel;
                            }
                        }

                        const allButtons = Array.from(document.querySelectorAll('button, [role="button"], a[role="button"], input[type="submit"]'));
                        for (const btn of allButtons) {
                            if (isVisible(btn) && !btn.disabled) {
                                const t = (btn.innerText || btn.textContent || btn.value || '').trim().toLowerCase();
                                if (t === 'continue' || t.startsWith('continue') || t === 'sign in' || t === 'log in' || t === 'lanjutkan') {
                                    btn.click();
                                    return 'clicked_' + t;
                                }
                            }
                        }
                        return null;
                    }""")
                    if action:
                        logger.info(f"Manager auto-login action: {action}")
                except Exception:
                    pass

            # 3. Check if user is authenticated (sidebar, navigation, header, or portal/order path)
            has_nav = await self.login_page.evaluate("""() => {
                return !!(
                    document.querySelector('header') ||
                    document.querySelector('nav') ||
                    document.querySelector('aside') ||
                    document.querySelector('[data-testid*="order"]') ||
                    document.querySelector('a[href*="/portal"]') ||
                    document.querySelector('a[href*="/order"]') ||
                    window.location.pathname.includes('/portal') ||
                    window.location.pathname.includes('/order')
                );
            }""")

            if has_nav and not has_password:
                self.is_manager_logged_in = True
            elif any(login_kw in url for login_kw in ["login", "signin", "accounts.grab.com"]) or has_password:
                self.is_manager_logged_in = False
            elif any(kw in url for kw in ["merchant.grab.com", "grab.com"]):
                self.is_manager_logged_in = True

            return self.is_manager_logged_in
        except Exception as e:
            logger.debug(f"Error checking manager login: {e}")
            return self.is_manager_logged_in

    def _is_app_firefox_running(self) -> bool:
        """
        Checks directly whether ANY Firefox process belonging to this app is currently alive.
        Does NOT rely on grace-period timers so full browser exits are detected immediately.
        """
        if self.firefox_process and self.firefox_process.poll() is None:
            return True
        app_root = str(Path(__file__).resolve().parent.parent).lower()
        try:
            for proc in psutil.process_iter(["name", "exe", "cmdline"]):
                name = (proc.info.get("name") or "").lower()
                if "firefox" not in name:
                    continue
                exe = (proc.info.get("exe") or "").lower()
                cmdline = " ".join(proc.info.get("cmdline") or []).lower()
                if app_root in exe or "firefox_stores_profile" in cmdline:
                    return True
        except Exception:
            pass
        return False

    async def _relaunch_firefox_browser(self, reason: str = "auto_reopen") -> bool:
        """
        Cleanly relaunches the Firefox 2-window session (Dashboard + Isolated Store Tabs)
        without spawning duplicate background health loops and while preserving all store logins/cookies.
        """
        if self._is_shutting_down or self._is_setting_up_stores:
            return False

        async with self._browser_lock:
            if self._is_shutting_down or self._is_setting_up_stores:
                return False
            if self._is_app_firefox_running():
                return True

            logger.info(f"Relaunching Firefox browser automatically (reason={reason})...")
            try:
                from setup_containers import ensure_profile_and_session, PROFILE_DIR as CONTAINERS_PROFILE
                ensure_profile_and_session()
                self._sync_initial_states_from_session_profile(CONTAINERS_PROFILE)
            except Exception as e:
                logger.warning(f"Note preparing profile for relaunch: {e}")
                CONTAINERS_PROFILE = PROFILE_DIR

            ff_exe = self.get_firefox_exe()
            try:
                self.firefox_process = subprocess.Popen([
                    ff_exe,
                    "-profile", str(CONTAINERS_PROFILE)
                ])
                now = time.time()
                self.tabs_opened = True
                self._last_launch_time = now
                self._last_auto_relaunch_time = now
                logger.info(f"Firefox relaunched cleanly ({ff_exe}) with preserved store sessions.")
            except Exception as e:
                logger.error(f"Failed to relaunch Firefox process: {e}")
                return False

            # Dismiss closed alerts so UI reflects clean recovery
            try:
                storage = getattr(self.event_bus, "storage", None)
                if storage:
                    storage.dismiss_alerts_by_type("STORES_BROWSER_CLOSED")
                    storage.dismiss_alerts_by_type("STORE_TAB_CLOSED")
            except Exception:
                pass

            try:
                await self._broadcast_all_stores_state()
            except Exception:
                pass
            return True

    async def open_all_store_tabs(self) -> dict:
        """
        Restores missing store tabs:
        1. If Firefox is not running, launches Firefox.
        2. Sets focus-request to RESTORE_ALL so extension opens only the missing tabs.
        3. Docks windows side-by-side.
        """
        if self.is_opening_tabs:
            return {"status": "in_progress", "message": "Store tabs are currently opening..."}

        self.is_opening_tabs = True
        try:
            # 1. If Firefox process is completely down, relaunch it
            if not self._is_app_firefox_running():
                logger.info("Stores browser process is not alive. Relaunching Firefox...")
                await self._relaunch_firefox_browser(reason="manual_open_tabs")
                return {"status": "success", "message": "Relaunched stores browser."}

            # 2. If Firefox is running, request extension to open/restore missing tabs
            try:
                from api.routes import set_focus_request
                set_focus_request("RESTORE_ALL")
            except Exception as e:
                logger.debug(f"Focus request notice: {e}")

            # 3. Dismiss closed alerts
            try:
                storage = getattr(self.event_bus, "storage", None)
                if storage:
                    storage.dismiss_alerts_by_type("STORES_BROWSER_CLOSED")
                    storage.dismiss_alerts_by_type("STORE_TAB_CLOSED")
            except Exception:
                pass

            return {"status": "success", "message": "Restoring missing store tabs..."}
        finally:
            self.is_opening_tabs = False
            await self._broadcast_all_stores_state()

    async def _open_single_store_tab(self, session: StoreTabSession):
        """
        Creates an independent, isolated Playwright BrowserContext for this store in Firefox.
        Loads existing sessions/{store_id}.json if present.
        Attaches the order detector, tags title with [store_id], navigates to store merchant_url.
        Hides background windows so only the active store is visible on the right.
        """
        try:
            if not self.is_stores_browser_alive() or not self.stores_browser:
                session.detector.monitoring_status = "CLOSED"
                return

            if session.page and not session.page.is_closed():
                return

            # 1. Load saved session if available for this specific store
            session_state = self._get_valid_storage_state(session.session_file)

            # 2. Create isolated BrowserContext for this store (strict isolation from other stores & manager)
            if not session.context or session.context.is_closed():
                try:
                    context = await self.stores_browser.new_context(
                        storage_state=session_state,
                        no_viewport=True
                    )
                except Exception as e:
                    logger.warning(f"Error loading storage state for {session.store_id} ({e}), creating fresh context")
                    context = await self.stores_browser.new_context(no_viewport=True)
                session.context = context
            else:
                context = session.context

            page = await context.new_page()
            session.page = page
            session.is_opened = True

            # Track tab lifecycle (reports CLOSED to dashboard when operator closes tab)
            self._attach_tab_lifecycle(page, session=session)

            # Tag document title with store_id
            await page.add_init_script(f"""
                (() => {{
                    const tag = '[{session.store_id}]';
                    const applyTag = () => {{
                        if (document.title && !document.title.includes(tag)) {{
                            document.title = tag + ' ' + document.title;
                        }}
                    }};
                    applyTag();
                    document.addEventListener('DOMContentLoaded', applyTag);
                    const titleEl = document.querySelector('title');
                    if (titleEl) new MutationObserver(applyTag).observe(titleEl, {{ childList: true }});
                }})();
            """)

            # Attach order detector (network response interceptor & DOM observer)
            await session.detector.attach_to_page(page)

            # Navigate to the store's exact preparing orders URL
            try:
                await page.goto(session.merchant_url, wait_until="commit", timeout=45000)
            except Exception as nav_e:
                logger.warning(f"Initial navigation for {session.store_id} completed: {nav_e}")

            # Re-evaluate page state & scan immediately for active orders
            state = await session.detector.evaluate_page_state(page)
            if state == "AUTHENTICATED":
                await session.save_storage_state()
            await session.detector.scan_dom_for_orders(page)

            # Hide background store windows to maintain a single clean docked Stores window on screen
            try:
                hwnd = self.window_manager.find_store_window(session.store_id)
                if hwnd:
                    if self._first_store_opened:
                        import win32gui, win32con
                        win32gui.ShowWindow(hwnd, win32con.SW_HIDE)
                    else:
                        self._first_store_opened = True
            except Exception:
                pass

            logger.info(f"Store context ready: {session.store_name} ({session.store_id}) -> {session.merchant_url} (Auth: {state})")
        except Exception as e:
            logger.error(f"Error opening context for store {session.store_id}: {e}")
            if not self.is_stores_browser_alive():
                session.detector.monitoring_status = "CLOSED"
                session.page = None
                session.context = None
            else:
                session.detector.monitoring_status = "ERROR"

    async def activate_store_tab(self, store_id: str) -> bool:
        """
        When operator clicks 'Switch' / 'Reopen' or an order ticket:
        1. Ensures stores browser is running.
        2. If store context/tab was closed, reopens it (restoring saved storage state) and re-attaches monitoring.
        3. Ensures the page is strictly loaded on this store's assigned Grab URL.
        4. Focuses this store's page and brings its window to the front, hiding other background store windows.
        """
        session = self.sessions.get(store_id)
        if not session:
            return False

        try:
            # 1. Ensure the Stores Browser process is running
            await self.ensure_stores_browser()

            # 2. If tab or context is closed or was exited by the operator, reopen it
            if not session.page or session.page.is_closed() or not session.context or session.context.is_closed():
                logger.info(f"Store context {store_id} ({session.store_name}) is closed. Reopening now...")
                await self._open_single_store_tab(session)
                await self._broadcast_all_stores_state()

            if not session.page or session.page.is_closed():
                return False

            # 3. Check if the page is currently on the store's assigned Grab preparing URL
            cur_url = (session.page.url or "").lower()
            not_on_preparing = (session.grab_id and session.grab_id.lower() not in cur_url) or not cur_url.endswith("/preparing")
            if not_on_preparing and not any(login_kw in cur_url for login_kw in ["accounts.grab.com", "login", "signin"]):
                logger.info(f"Store tab {store_id} ({session.store_name}) URL was on '{cur_url}'. Redirecting to assigned URL: {session.merchant_url}...")
                try:
                    await session.page.goto(session.merchant_url, wait_until="commit", timeout=15000)
                except Exception as nav_e:
                    logger.warning(f"Store redirect notice: {nav_e}")

            # 4. Bring page to front in Playwright
            await session.page.bring_to_front()
            try:
                await session.page.evaluate("() => { window.focus(); }")
            except Exception:
                pass

            # 5. Bring native Windows Store window to front and hide other store windows
            self.window_manager.bring_store_window_to_front(store_id)

            # 6. Reinforce activation and trigger immediate scan
            await asyncio.sleep(0.05)
            if session.page and not session.page.is_closed():
                await session.page.bring_to_front()
                asyncio.create_task(session.detector.scan_dom_for_orders(session.page))

            logger.info(f"Switched to store context: {session.store_name} ({store_id})")
            return True
        except Exception as e:
            logger.error(f"Failed to switch to/reopen store {store_id}: {e}")
            return False

    async def bring_dashboard_to_front(self) -> bool:
        if self.window_manager:
            return self.window_manager.bring_dashboard_window_to_front()
        return False

    async def bring_login_to_front(self) -> bool:
        if self.window_manager:
            return self.window_manager.bring_manager_window_to_front()
        return False

    def _load_saved_selector(self):
        if self.selector_file.exists():
            try:
                with open(self.selector_file, "r", encoding="utf-8") as f:
                    self._store_selector = json.load(f).get("selector", "")
            except Exception:
                pass

    def update_store_info_on_disk(self, store_id: str, name: Optional[str] = None, grab_id: Optional[str] = None, merchant_url: Optional[str] = None):
        try:
            session = self.sessions.get(store_id)
            clean_name = None
            if name and len(name.strip()) >= 2:
                cand = name.split("\n")[0].strip()
                lower = cand.lower()
                banned = ["loading", "order", "preparing", "portal", "merchant", "undefined", "null", "all store", "system", "dashboard"]
                if not any(b in lower for b in banned) and not lower.startswith("store_") and not lower.startswith("store "):
                    clean_name = cand
                    if session:
                        session.store_name = clean_name
                        session.detector.store_name = clean_name

            if grab_id and session and len(grab_id) > 4:
                session.grab_id = grab_id
                session.detector.grab_id = grab_id

            if merchant_url and session and "/order/" in merchant_url:
                session.merchant_url = merchant_url
                session.detector.merchant_url = merchant_url

            stores_file = Path(__file__).resolve().parent.parent / "config" / "stores.json"
            if stores_file.exists():
                with open(stores_file, "r", encoding="utf-8") as f:
                    stores_data = json.load(f)
                changed = False
                for s in stores_data:
                    if s["id"] == store_id:
                        if clean_name and s.get("name") != clean_name:
                            s["name"] = clean_name
                            changed = True
                        if grab_id and len(grab_id) > 4 and s.get("grab_id") != grab_id:
                            s["grab_id"] = grab_id
                            changed = True
                        if merchant_url and "/order/" in merchant_url and s.get("merchant_url") != merchant_url:
                            s["merchant_url"] = merchant_url
                            changed = True
                if changed:
                    with open(stores_file, "w", encoding="utf-8") as f:
                        json.dump(stores_data, f, indent=2, ensure_ascii=False)
                    logger.info(f"Verified & updated store {store_id} metadata in config/stores.json (name='{clean_name or (session.store_name if session else '')}', grab_id='{grab_id or ''}')")
        except Exception as e:
            logger.debug(f"Note updating store info on disk: {e}")

    def update_store_name_on_disk(self, store_id: str, new_name: str):
        self.update_store_info_on_disk(store_id, name=new_name)

    async def _continuous_health_loop(self):
        """
        Evaluates store browser health, handles process disconnects, auto-reopens exited browser,
        and broadcasts states.
        """
        while not self._is_shutting_down:
            try:
                await asyncio.sleep(HEALTH_CHECK_INTERVAL_SECONDS)

                if self._is_setting_up_stores or self.is_opening_tabs:
                    continue

                now = time.time()

                # Check if the entire Firefox browser process exited (e.g. operator closed all windows with X)
                if not self._is_app_firefox_running():
                    if self.tabs_opened:
                        self._on_stores_browser_disconnected()

                    # Automatically relaunch Firefox after brief startup/cooldown grace period
                    past_startup = (now - getattr(self, "_last_launch_time", 0)) >= 10.0
                    past_cooldown = (now - getattr(self, "_last_auto_relaunch_time", 0)) >= 12.0
                    if past_startup and past_cooldown and len(self.sessions) > 0:
                        logger.warning("Detected entire Firefox browser closed. Auto-reopening browser with all store tabs...")
                        await self._relaunch_firefox_browser(reason="browser_exited")
                    continue

                # Native window presence check: only if extension has not sent heartbeat recently
                time_since_last_sync = now - getattr(self, "_last_extension_sync", 0)
                if time_since_last_sync > 30.0 and self.window_manager:
                    stores_hwnd = self.window_manager.find_browser_window()
                    if stores_hwnd is None and self.tabs_opened:
                        active_count = sum(1 for s in self.sessions.values() if s.detector.monitoring_status == "MONITORING")
                        if active_count > 0:
                            logger.warning(f"Stores window closed by operator ({active_count} stores lost). Marking stores CLOSED and triggering auto-reopen...")
                            for s in self.sessions.values():
                                s.detector.monitoring_status = "CLOSED"
                                s.detector.login_status = "DISCONNECTED"
                                s.detector.update_activity()
                            self.tabs_opened = False
                            if not self.is_setup_mode():
                                store_count = len(self.sessions)
                                await self.event_bus.publish_system_alert(
                                    alert_type="STORES_BROWSER_CLOSED",
                                    message=f"Stores browser window was closed. Automatically reopening all {store_count} store tabs...",
                                    severity="warning"
                                )
                            # Request extension to restore the closed store window cleanly
                            try:
                                from api.routes import set_focus_request
                                set_focus_request("RESTORE_ALL")
                            except Exception:
                                pass
                            await self._broadcast_all_stores_state()
                            continue

                await self._broadcast_all_stores_state()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Health check iteration note: {e}")
            except Exception as e:
                logger.error(f"Health check error: {e}")

    async def _fast_order_scanner_loop(self):
        """
        Ultra-fast round-robin scanner:
        Orders are detected in 0ms by in-page hooks (xhr_hook & fetch_hook).
        This loop actively ensures every store is polled every ~8-9 seconds:
          1. Triggers 4 store tabs per second in round-robin.
          2. Runs gentle backup DOM scan on 2 tabs per second in round-robin.
        Fast, lightweight, and completely eliminates background tab delays.
        """
        while not self._is_shutting_down:
            try:
                await asyncio.sleep(1.0)
                if not self.is_stores_browser_alive():
                    continue
                active_tabs = [
                    s for s in self.sessions.values()
                    if s.page and not s.page.is_closed() and s.detector.login_status != "LOGIN_REQUIRED"
                ]
                if not active_tabs or self.is_opening_tabs:
                    continue

                # 1. Round-robin active API poll (4 tabs every 1s = all 35 stores polled every ~8.7s)
                batch_size = min(4, len(active_tabs))
                for _ in range(batch_size):
                    idx = self._rr_poll_idx % len(active_tabs)
                    self._rr_poll_idx += 1
                    poll_target = active_tabs[idx]
                    if poll_target.page and not poll_target.page.is_closed():
                        asyncio.create_task(self._trigger_tab_api_poll(poll_target))

                # 2. Gentle round-robin backup DOM scan (2 tabs every 1s)
                dom_batch_size = min(2, len(active_tabs))
                for _ in range(dom_batch_size):
                    d_idx = self._rr_dom_idx % len(active_tabs)
                    self._rr_dom_idx += 1
                    dom_target = active_tabs[d_idx]
                    if dom_target.page and not dom_target.page.is_closed():
                        asyncio.create_task(dom_target.detector.scan_dom_for_orders(dom_target.page))

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Fast scanner notice: {e}")
                await asyncio.sleep(1.0)

    async def _trigger_tab_api_poll(self, session: StoreTabSession):
        try:
            if session.page and not session.page.is_closed():
                await asyncio.wait_for(
                    session.page.evaluate(
                        "() => { if (typeof window.__grab_trigger_single_poll === 'function') window.__grab_trigger_single_poll(); }"
                    ),
                    timeout=1.5
                )
        except Exception:
            pass

    async def _broadcast_all_stores_state(self):
        all_states = [session.detector.get_summary() for session in self.sessions.values()]
        payload = {
            "is_manager_logged_in": self.is_manager_logged_in,
            "tabs_opened": self.tabs_opened,
            "is_opening_tabs": self.is_opening_tabs,
            "stores": all_states
        }
        await self.event_bus.broadcast("ALL_STORES_UPDATE", payload)

    def get_all_stores_summary(self) -> List[dict]:
        return [session.detector.get_summary() for session in self.sessions.values()]

    async def shutdown(self):
        self._is_shutting_down = True
        logger.info("Shutting down Browser Manager...")
        try:
            self.window_manager.stop_close_guard()
        except Exception:
            pass
        if self._health_check_task:
            self._health_check_task.cancel()
        if self._scanner_task:
            self._scanner_task.cancel()

        # Save all authenticated sessions before shutdown
        for session in self.sessions.values():
            if session.context and not session.context.is_closed() and session.detector.login_status == "AUTHENTICATED":
                try:
                    await session.save_storage_state()
                except Exception:
                    pass

        if self.manager_context and not self.manager_context.is_closed() and self.is_manager_logged_in:
            try:
                self.manager_session_file.parent.mkdir(parents=True, exist_ok=True)
                await self.manager_context.storage_state(path=str(self.manager_session_file))
            except Exception:
                pass

        if self.firefox_process and self.firefox_process.poll() is None:
            try:
                self.firefox_process.terminate()
            except Exception:
                pass

        if self.dashboard_context:
            try:
                await self.dashboard_context.close()
            except Exception:
                pass

        for session in self.sessions.values():
            if session.context and not session.context.is_closed():
                try:
                    await session.context.close()
                except Exception:
                    pass

        if self.manager_context and not self.manager_context.is_closed():
            try:
                await self.manager_context.close()
            except Exception:
                pass

        if self.stores_browser and self.stores_browser.is_connected():
            try:
                await self.stores_browser.close()
            except Exception:
                pass

        if self._playwright:
            try:
                await self._playwright.stop()
            except Exception:
                pass
        logger.info("Browser Manager shutdown complete.")
