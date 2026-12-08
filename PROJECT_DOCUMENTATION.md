# Project Documentation: Centralized Order System (Setup Edition)

> **Purpose of this document:** Complete, code-verified technical documentation describing what was built, how the system works, its complexity, known limitations, maintenance needs, and effort estimates for fair project valuation.
>
> **Note on scope:** Everything in this document is derived directly from the files present in the project folder (`Centralized Order System Setup`). No features are assumed or invented; legacy/unused code paths and known gaps are documented transparently.

---

## 1. PROJECT OVERVIEW

### What the Project Is
**Centralized Order System (Setup Edition)** is a standalone, portable Windows desktop application built for **Air Kitchen / Kaburico Food Services** (a multi-brand cloud kitchen / virtual restaurant operator). It monitors **25–35+ separate GrabFood Merchant store accounts simultaneously** on a single Kitchen PC and consolidates all incoming food orders and store connection statuses into one real-time dashboard.

### Who It Is For
- **Kitchen staff / order dispatchers** operating a shared Kitchen PC who need immediate audio and visual alerts whenever any virtual brand receives a GrabFood order.
- **Branch managers / operations admins** who onboard new store branches, add/remove stores, log into individual Grab Merchant accounts, and deploy/update the system across multiple Kitchen PCs (without needing technical skills, Git, or admin privileges).

### The Problem It Solves
Grab Merchant Portal (`merchant.grab.com`) normally allows only **one logged-in merchant session per browser profile**, making it impractical for a cloud kitchen running 20–35+ virtual restaurant brands to monitor all stores at once:
- Opening 30 separate Chrome/Firefox profiles consumes excessive RAM and clutters the desktop.
- Operators miss incoming orders hidden in background tabs or lose track of which store logged out.
- Setting up Python, browsers, and updates on non-technical Kitchen PCs is error-prone.

This project solves those problems with a **2-Window, 1-Browser Isolated Container Architecture**:
- **Window 1 (Left, 38% width):** A real-time web dashboard (`http://127.0.0.1:8767`) showing live order tickets, store statuses, system telemetry, audio alarms, and store management controls.
- **Window 2 (Right, 62% width):** A single isolated Firefox window holding 25–35+ **Firefox Multi-Account Container tabs**, where each tab has completely separate cookies, localStorage, and Grab login sessions, all muted so only the Dashboard plays unified audio alerts.

### Overall Architecture
- **Frontend (Dashboard UI):** Single-page web app served by FastAPI (`static/index.html`, `static/css/style.css`, `static/js/app.js`), receiving real-time push updates over WebSocket (`/ws`) and issuing actions via REST API + `window.postMessage` bridge to the browser extension.
- **Browser Automation & Bridge Layer (Custom Firefox WebExtension v2.26):** Force-installed extension (`extension/background.js`, `extension/content_grab.js`, `extension/content_dashboard.js`, `extension/popup.html`, `extension/popup.js`) running inside a bundled Playwright Firefox binary (`chromium_engine/`). It manages isolated container tabs, intercepts Grab network/DOM order data, keeps background tabs awake, syncs active preparing orders, and auto-reopens accidentally closed tabs/windows.
- **Backend (Local Python Server):** FastAPI + Uvicorn HTTP/WebSocket server (`main.py`, `api/routes.py`, `core/*`) bound strictly to `127.0.0.1:8767`. Coordinates store state, order deduplication/validation, SQLite persistence, Win32 window docking/lifecycle control, host audio fallback, and system telemetry.
- **Database & Local Storage:** Local SQLite database (`orders_audit.db` in WAL mode under `%LOCALAPPDATA%\CentralizedOrderSystem_Setup\data\`), JSON config files (`config/stores.json`), and Firefox container profile storage (`%LOCALAPPDATA%\CentralizedOrderSystem_Setup\profiles\firefox_stores_profile\`).
- **Hosting / Deployment:** 100% **local desktop execution on Windows 10/11** (no cloud backend server). Portable folder deployment with bundled `python_runtime/` and `chromium_engine/`, plus a zero-Git HTTPS auto-updater (`pull.bat` + `update_from_github.py`) pulling updates from a public GitHub repository (`notmhyk/Centralized-Order-System-Setup`) and a hidden taskbar launcher (`launcher/`).

---

## 2. TECH STACK

### Languages, Frameworks, Libraries, and Tools
| Layer | Technologies Used |
| :--- | :--- |
| **Backend** | Python 3.12 (bundled portable standalone build), FastAPI (`>=0.115.0`), Uvicorn (`>=0.30.0`), Pydantic (`>=2.7.0`), WebSockets (`>=12.0`), SQLite3 (stdlib, WAL mode) |
| **Browser Engine & Profile Tooling** | Playwright (`>=1.45.0`, used to bundle/verify Firefox `firefox-1555`), `lz4` (`>=4.3.0`, reads/writes Mozilla `mozLz40` compressed `sessionstore.jsonlz4` files), Firefox Enterprise Policies (`policies.json`), binary `omni.ja` patching for unsigned extension sideloading |
| **Browser Extension** | Firefox WebExtension (Manifest V2, `contextualIdentities`, `cookies`, `tabs` APIs), vanilla JavaScript (ES6+), page-world script injection (`fetch`/`XHR` interception + `MutationObserver`) |
| **Frontend Dashboard** | Vanilla HTML5, CSS3, Vanilla JavaScript (no frontend build step or npm dependencies), HTML5 `<audio>` + Web Audio API unlock, inline SVG icons, native browser WebSocket |
| **Windows OS Integration** | `pywin32` (`>=306` — `win32gui`, `win32con`, `win32process`, `win32api`), `psutil` (`>=5.9.0`), `ctypes` (`kernel32` Job Objects & Console Ctrl Handler, `user32` Win32 hooks, `winmm.dll` MCI DirectShow audio playback) |
| **Deployment, Launcher & Scripting** | Windows Batch (`.bat`), PowerShell (`.ps1` + inline C# P/Invoke in `arrange_windows.ps1`), Windows native `curl.exe` & `tar.exe`, WScript.Shell `.lnk` shortcut automation, custom multi-resolution `.ico` (`launcher/app.ico`) |

### Third-Party Services, APIs, and Integrations
1. **Grab Merchant Portal (`https://merchant.grab.com`, `https://weblogin.grab.com`, `https://accounts.grab.com`):**
   - *Used for:* Live merchant order monitoring, authentication status detection, and real store name / Grab ID extraction via browser tabs (no official Grab Partner API — integrates through live browser DOM inspection and passive `fetch`/`XMLHttpRequest` response interception inside each store's isolated container tab).
2. **GitHub (`https://github.com/notmhyk/Centralized-Order-System-Setup`, GitHub REST API `api.github.com`, `raw.githubusercontent.com`):**
   - *Used for:* Over-the-air code updates on Kitchen PCs via `pull.bat` + `update_from_github.py` (supports public repos out of the box and optional private repo access via `github_token.txt` / `GITHUB_TOKEN`).
3. **Astral `python-build-standalone` GitHub Releases (`github.com/astral-sh/python-build-standalone`):**
   - *Used for:* One-time automatic download of a portable Python 3.12 runtime (~38 MB) in `bootstrap_env.ps1` if a clean PC does not have the bundled `python_runtime/` folder.
4. **PyPI (`pip`) & Playwright CDN:**
   - *Used for:* One-time dependency installation (`requirements.txt`) and Firefox browser binary download (`playwright install firefox`) only if missing on a fresh PC.

### Hosting / Deployment Setup & Recurring Costs
- **Hosting:** Runs entirely on the client's existing Windows PCs (Kitchen PCs). No cloud server, managed database, or paid domain is required.
- **Recurring infrastructure costs:** **\$0/month** under current setup (GitHub free tier for repository hosting; local SQLite and local execution).
- **Potential indirect / future costs:**
  - If moved to a **private GitHub repo**, a free Personal Access Token (`github_token.txt`) is supported without paid plans, though GitHub API unauthenticated rate limits apply (60 requests/hr per IP; authenticated 5,000/hr).
  - Ongoing maintenance cost is primarily **developer upkeep** if Grab updates its Merchant Portal UI/DOM/API structure (see Section 9).

---

## 3. COMPLETE FEATURE LIST

### A. End-User / Kitchen Operator Features
1. **Real-Time Incoming Order Ticket Board**
   - *What it does:* Displays verified active GrabFood orders (`GF-XXXX`) in real time with store name, store ID pill, order code, and detection timestamp. Prevents duplicates and filters out history/cancelled/subtotal false positives.
   - *How it is used:* Operators view new orders automatically on the Left Dashboard window, click **View Store Tab** to jump directly to that store's tab in Window 2, or click **Done** to manually clear a ticket.
   - *Implemented in:* `extension/content_grab.js`, `api/routes.py` (`/api/orders/report`, `/api/orders/{id}/resolve`), `core/event_bus.py`, `core/storage.py`, `static/js/app.js`, `static/index.html`.

2. **Automatic Removal of Completed / Picked-Up Orders (Self-Healing Debounced Sync)**
   - *What it does:* Periodically syncs the list of active order codes visible on each store's Grab "Preparing" tab. Once an order is absent for 3 consecutive scans across at least 6 seconds (and at least 10 seconds after initial detection), it is automatically cleared from the dashboard. Distinguishes manual `"Done"` clicks (suppressed for 2 hours) from `"auto"` resolutions (which can self-heal if the order reappears during a DOM flicker).
   - *How it is used:* Runs automatically in the background with zero operator effort.
   - *Implemented in:* `extension/content_grab.js` (`syncActiveOrders`, `scanForOrders`), `api/routes.py` (`/api/orders/sync-active`), `core/storage.py` (`resolve_absent_preparing_orders`, `order_exists`), `static/js/app.js`.

3. **Dual Audio Alert System (Order Ringtone + Store Outage Alarm)**
   - *What it does:*
     - Plays a 3-second Grab order ringtone (`Grab_Ringtone_3s.mp3`) immediately on every new order (with replay queueing if back-to-back orders arrive, plus a Windows `winmm.dll` MCI fallback if no dashboard WebSocket is connected).
     - Plays a continuous soft alarm loop (`store_alarm.mp3`) **only** when a store is logged out (`LOGIN_REQUIRED`) or a store tab/window is closed (`CLOSED`) — never for transient Grab UI error popups. Automatically ducks alarm volume (to 20%) while a new order ringtone plays.
     - Automatically mutes all store tabs in Window 2 so Grab's native sounds do not double-ring.
   - *How it is used:* Left-click **Sound: Active** in the Settings menu to test the ringtone; right-click to mute/unmute all audio.
   - *Implemented in:* `static/js/app.js`, `static/index.html`, `core/audio_player.py`, `core/event_bus.py`, `extension/content_grab.js` (`silencePageMedia`), `extension/background.js`, `setup_containers.py`.

4. **Multi-Store Status Table & One-Click Tab Switching / Reconnection**
   - *What it does:* Lists all configured stores with live status badges (`Active`, `Login Required`, `Closed`, `Disconnected`, `Connecting`), last activity timestamps, and action buttons (`View` / `Reconnect`). Automatically detects and saves real store names and Grab merchant IDs after login.
   - *How it is used:* Click **View** on any store row (or **View Store Tab** on an order ticket) to focus that exact container tab in Window 2. Click **Reconnect** to focus and force-reload a disconnected/logged-out tab.
   - *Implemented in:* `static/js/app.js`, `extension/content_dashboard.js`, `extension/background.js` (`switchToStoreTab`), `api/routes.py` (`/api/stores/{store_id}/focus`, `/api/store-data`, `/api/store-sync`), `core/browser_manager.py`.

5. **On-Page Floating Store Identity & Status Pill**
   - *What it does:* Injects a compact floating status badge onto every Grab Merchant tab showing the store's container number, detected store name, and live monitoring status so operators never confuse which tab belongs to which brand.
   - *How it is used:* Visible automatically inside each store tab in Window 2.
   - *Implemented in:* `extension/content_grab.js` (`createOnPagePill`, `updateOnPagePill`).

6. **Automatic Self-Recovery / Auto-Reopen of Closed Tabs & Windows**
   - *What it does:* If an operator accidentally closes a store tab, the entire Store Window, the Dashboard tab/window, or exits Firefox completely, the system automatically reopens the missing tab(s), restores the 2-window layout, or relaunches Firefox with all saved logins intact — while respecting intentional store removals and shutdowns.
   - *How it is used:* Fully automatic. Operators can also manually trigger **Open / Restore Store Tabs** from the Settings menu.
   - *Implemented in:* `extension/background.js` (`autoReopenMissingStores`, `autoReopenDashboard`, `scheduleAutoReopen`), `core/browser_manager.py` (`_continuous_health_loop`, `_relaunch_firefox_browser`).

7. **Side-by-Side Window Docking**
   - *What it does:* Positions the Dashboard window on the left 38% of the primary monitor work area and the Stores window on the right 62% (respecting the Windows taskbar).
   - *How it is used:* Click **Side-by-Side** inside the Dashboard Settings menu (or run `arrange_windows.ps1` standalone).
   - *Implemented in:* `core/window_manager.py` (`snap_side_by_side`), `api/routes.py` (`/api/windows/snap-side-by-side`), `arrange_windows.ps1`, `static/js/app.js`.

8. **Live System Telemetry & System Alerts Panel**
   - *What it does:* Displays real-time PC CPU %, RAM usage (used/total GB & %), and Firefox process count + RAM consumption in the dashboard header, updated every 2 seconds. Displays dismissible system alerts when windows/tabs close unexpectedly.
   - *How it is used:* Always visible in the header; alerts appear conditionally with per-alert **Dismiss** and **Dismiss All** controls.
   - *Implemented in:* `core/telemetry.py`, `main.py` (`telemetry_loop`), `core/storage.py`, `api/routes.py`, `static/js/app.js`.

9. **Taskbar-Pinned Hidden Launcher & Fast Dashboard Shut Down**
   - *What it does:* Launches the entire system from a custom Air Kitchen / Grab taskbar icon with no visible black console window (logging to `launcher/last-run.log` and popping up a visible `cmd /k` error window showing the last 60 log lines **only** on non-zero failure). Provides a **Shut Down** button inside the collapsible SVG gear Settings menu that closes both browser windows and stops the backend cleanly in under 0.2 seconds (exit code `0`).
   - *How it is used:* Click the taskbar icon to start; open the Settings gear icon → **Shut Down** → confirm to stop cleanly.
   - *Implemented in:* `launcher/launcher.ps1`, `launcher/create-shortcut.ps1`, `launcher/app.ico`, `static/index.html`, `static/js/app.js`, `api/routes.py` (`/api/system/shutdown`).

---

### B. Admin / Branch Setup & Maintenance Features
1. **Collapsible Settings Menu (Toolbar Organization)**
   - *What it does:* Groups all 7 management controls (`+ Add Stores`, `- Remove Stores`, `Setup Stores`, `Side-by-Side`, `Sound: Active`, `Shut Down`, `Open / Restore Store Tabs`) inside an expandable panel toggled by an inline SVG gear icon so kitchen operators have an uncluttered view of orders.
   - *Implemented in:* `static/index.html`, `static/js/app.js` (`toggleSettingsMenu`).

2. **Dynamic Bulk Store Setup / Reset (`Setup Stores`)**
   - *What it does:* Prompts for any number of stores (1–100) and whether to force Grab login URLs. Regenerates `config/stores.json`, Firefox `containers.json`, and a clean 2-window `sessionstore.jsonlz4`, then relaunches Firefox ready for per-store login.
   - *How it is used:* Settings gear → **Setup Stores** → enter store count → **Create & Launch Stores**.
   - *Implemented in:* `static/index.html`, `static/js/app.js`, `api/routes.py` (`/api/setup/create-stores`), `core/browser_manager.py` (`setup_and_launch_stores`), `setup_containers.py`.

3. **Zero-Restart Live Add Stores (`+ Add Stores`)**
   - *What it does:* Appends 1–50 new isolated store containers and opens their login tabs live in Window 2 without closing or affecting any currently logged-in stores.
   - *How it is used:* Settings gear → **+ Add Stores** → enter count → **+ Add Stores Now**.
   - *Implemented in:* `static/index.html`, `static/js/app.js`, `api/routes.py` (`/api/setup/add-stores`), `core/browser_manager.py` (`add_stores_live`), `setup_containers.py` (`append_stores_live`), `extension/background.js` (`addStoreTabs`).

4. **Zero-Restart Live Selective Store Removal (`- Remove Stores`)**
   - *What it does:* Toggles an inline removal mode on the store table where admins mark specific stores with `×` / `Undo`, confirm with **SAVED (N)**, and permanently close those tabs and remove them from `config/stores.json` & `containers.json` without restarting remaining stores (enforcing a minimum of 1 store).
   - *How it is used:* Settings gear → **- Remove Stores** → click `×` on target rows → click **SAVED** (or **Cancel**).
   - *Implemented in:* `static/js/app.js` (`toggleRemoveMode`, `toggleMarkForRemoval`, `saveRemoveStores`), `api/routes.py` (`/api/setup/remove-stores`, `DELETE /api/stores/{store_id}`), `core/browser_manager.py` (`remove_stores_live`), `setup_containers.py` (`remove_stores_live`), `extension/background.js` (`removeStoreTabs`).

5. **Grab Login Assistance & Auto-Relogin Helpers**
   - *What it does:* Provides saved username/password autofill assistance on Grab login screens and an API-triggered auto-relogin action (`POST /api/setup/auto-relogin`, `POST /api/stores/auto-relogin`) that clicks "Continue" / saved account cards when Grab redirects to login.
   - *Implemented in:* `extension/content_grab.js` (`attemptAutoRelogin`, `handlePasswordAutofillAndSuggestion`, `handleUsernameSuggestions`), `extension/background.js` (`autoReloginStores`), `api/routes.py`.

6. **Browser Toolbar Extension Popup (`Grab Store Bridge`)**
   - *What it does:* Small popup UI in the Firefox toolbar displaying active store count and shortcut buttons to open all store tabs or reopen the Dashboard.
   - *Implemented in:* `extension/popup.html`, `extension/popup.js`.

7. **One-Click Self-Bootstrapping Portable Installer (`start.bat` + `bootstrap_env.ps1`)**
   - *What it does:* Detects bundled portable Python, `.venv`, or system Python; if none exist, automatically downloads standalone Python 3.12 (~38 MB), installs `requirements.txt`, downloads Playwright Firefox, builds/deploys the extension & container profile, and launches the app with zero admin rights.
   - *Implemented in:* `start.bat`, `bootstrap_env.ps1`, `setup_containers.py`.

8. **Zero-Git GitHub Auto-Updater (`pull.bat` + `update_from_github.py`)**
   - *What it does:* Allows non-technical staff on Kitchen PCs (without Git installed) to double-click `pull.bat` to download the latest code archive from GitHub over HTTPS (with multi-layer SSL fallback: Python + `certifi`, Windows `curl.exe --ssl-no-revoke`, and PowerShell), safely stop running launcher/server/browser processes for this folder only, apply changed files atomically while preserving branch-local `config/stores.json`, engines, and Firefox logins/cookies, sync `requirements.txt` if changed, and rebuild the Firefox extension.
   - *Implemented in:* `pull.bat`, `update_from_github.py`.

---

## 4. FUNCTIONS AND LOGIC

### Backend REST & WebSocket Endpoints (`api/routes.py` — 28 HTTP Routes + 1 WebSocket)
| Method & Path | Handler | Purpose |
| :--- | :--- | :--- |
| `GET /` | `get_index` | Serves `static/index.html` with strict no-cache headers |
| `GET /api/summary` | `get_summary` | Returns aggregate counts (total, monitored, login-required, error stores, active orders, browser state) |
| `GET /api/stores` | `get_stores` | Returns live summary array for all configured stores |
| `POST /api/fix-viewport` | `fix_viewport` | Clears legacy Playwright viewport overrides (guarded safely for Firefox) |
| `POST /api/manager/open-login` | `open_manager_login` | Focuses manager login window (legacy path — see Section 8 note) |
| `POST /api/windows/snap-side-by-side` | `snap_side_by_side` | Docks Dashboard (38% left) and Stores (62% right) via Win32 |
| `POST /api/manager/open-tabs` | `open_all_tabs` | Relaunches Firefox if exited, or queues `RESTORE_ALL` for the extension |
| `POST /api/setup/create-stores` | `create_stores` | Regenerates 1–100 store containers/session and relaunches Firefox |
| `POST /api/setup/add-stores` | `add_stores` | Adds 1–50 store containers & tabs live without restart |
| `POST /api/setup/remove-stores` | `remove_stores` | Removes stores by `store_ids` or trailing `count` live without restart |
| `DELETE /api/stores/{store_id}` | `delete_single_store` | Deletes one specific store live |
| `POST /api/setup/auto-relogin` & `POST /api/stores/auto-relogin` | `trigger_auto_relogin` | Queues `AUTO_RELOGIN_STORES` extension action |
| `POST /api/extension/log` | `receive_extension_log` | Receives remote debug/warning/error logs from the browser extension |
| `POST /api/store-data` | `report_store_data` | Ingests per-store status, real store name, Grab ID, and URL from extension; persists metadata to `stores.json` and broadcasts `STORE_UPDATE` |
| `POST /api/store-sync` | `sync_stores_data` | Bulk-syncs all store tab statuses and open window/tab counts from extension audit |
| `POST /api/orders/report` | `report_order` | Validates (`GF-` regex, digit check, banned keyword filter, active store check, 5s throttle) and records incoming orders; broadcasts `NEW_ORDER_TICKET` |
| `POST /api/orders/sync-active` | `sync_active_orders` | Receives active preparing-tab order IDs for a store and triggers debounced auto-resolution |
| `POST /api/stores/{store_id}/focus` | `focus_store_tab` | Queues a tab-focus (and optional force-reload) command for the extension |
| `GET /api/stores/focus-request` | `get_focus_request` | Polled by `background.js` every ~600ms to pick up tab focus or add/remove/relogin actions |
| `GET /api/orders` | `get_orders` | Returns all unresolved active orders from SQLite |
| `POST /api/orders/{order_id}/acknowledge` | `acknowledge_order` | Marks an order acknowledged in SQLite and broadcasts `ORDER_ACKNOWLEDGED` |
| `POST /api/orders/{order_id}/resolve` | `resolve_order` | Manually marks an order resolved (`resolved_by='manual'`) and broadcasts `ORDER_RESOLVED` |
| `GET /api/alerts` | `get_alerts` | Returns up to 50 active undismissed system alerts |
| `POST /api/alerts/{alert_id}/dismiss` | `dismiss_alert` | Dismisses a single alert |
| `POST /api/alerts/dismiss-all` | `dismiss_all_alerts` | Dismisses all active alerts |
| `GET /api/telemetry` | `get_telemetry` | Returns CPU, RAM, and Firefox process count/RSS metrics |
| `POST /api/system/shutdown` | `shutdown_system` | Fast (<0.2s) shutdown: disables auto-reopen, kills this app's Firefox tree, exits with code `0` |
| `WS /ws` | `websocket_endpoint` | Pushes `INIT_STATE`, `STORE_UPDATE`, `ALL_STORES_UPDATE`, `NEW_ORDER_TICKET`, `ORDER_UPDATED`, `ORDER_ACKNOWLEDGED`, `ORDER_RESOLVED`, `SYSTEM_ALERT`, `TELEMETRY_UPDATE` |

### Key Scripts & Modules
- **`main.py`:** FastAPI application entrypoint, startup/shutdown `lifespan`, CORS & no-cache middleware, Windows asyncio disconnect silencer, `telemetry_loop`, and Uvicorn launcher.
- **`setup_containers.py`:** Manages `config/stores.json`, generates Firefox `containers.json` (mapping `store_1..N` to `userContextId = 6..N+5`), writes RAM-optimized `user.js`/`prefs.js` (8 shared content processes, 64 MB disk/image cache, disabled BFCache/Telemetry/SafeBrowsing, active background timers), binary-patches Firefox `omni.ja` (`MOZ_REQUIRE_SIGNING: false`, `MOZ_ALLOW_ADDON_SIDELOAD: true`), zips & force-installs `grab-store-bridge.xpi` via `policies.json` and `extensions.json`, generates/preserves `mozLz40` `sessionstore.jsonlz4` with 2 windows, and cleans up stale app processes.
- **`core/browser_manager.py`:** Manages in-memory `StoreTabSession` objects, hydrates initial auth state from `sessionstore.jsonlz4` on startup, launches/relaunches Firefox, persists detected store names/Grab IDs to `config/stores.json`, runs `_continuous_health_loop`, and coordinates live add/remove/setup operations. (Also retains legacy Playwright multi-context methods.)
- **`core/storage.py`:** SQLite persistence layer with WAL mode, automatic schema migration (`resolved_by`), order duplicate suppression (2-hour window for manual resolves), 3-miss / 6-second / 10-second-age debounced auto-resolution, and alert deduplication.
- **`core/event_bus.py`:** Manages active WebSocket clients, final server-side order validation & self-healing resurrection check, broadcast dispatch, and fallback host ringtone trigger.
- **`core/audio_player.py`:** Dedicated background STA thread calling Windows `winmm.dll` (`mciSendStringW`) to play `Grab_Ringtone_3s.mp3` cleanly without clipping when no dashboard client is open.
- **`core/window_manager.py`:** Win32 `pywin32` window finder, foreground focuser (`AttachThreadInput`), and 38%/62% side-by-side monitor docking. (Also contains disabled Win32 mouse/keyboard close-guard hook code.)
- **`core/browser_lifecycle.py`:** Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), Console Ctrl-Close handler, signal handlers, and a 1-second parent CMD watchdog thread to prevent orphaned Firefox processes when `start.bat` console is closed.
- **`core/telemetry.py`:** `psutil`-based CPU, host RAM, and browser process/RSS metrics collector.
- **`core/order_detector.py`:** Order ID normalizer and per-store detector state holder (`login_status`, `monitoring_status`, `last_activity`, `get_summary`); also retains legacy Playwright page injection/network/DOM scanning methods.
- **`extension/background.js` (1,690 lines):** Central extension coordinator inside Firefox — maps `cookieStoreId` (`firefox-container-6+`) to `store_01..N`, polls `/api/stores/focus-request`, opens/restores/switches/adds/removes container tabs, enforces single Store Window & single Dashboard Window, runs periodic tab audits, auto-reopens closed tabs/windows, and executes auto-relogin commands.
- **`extension/content_grab.js` (1,601 lines):** Injected at `document_start` on `*.grab.com` — injects page-world keep-alive & `fetch`/`XHR` order interceptor, spoofs `document.hidden = false` so Grab SPA stays active in background tabs, mutes page audio, extracts real store name & Grab ID, runs debounced `MutationObserver` + split-table / multi-line DOM parsing on the "Preparing" tab, guards against loading spinners & unparsed rows, reports verified orders to `/api/orders/report`, syncs active order sets to `/api/orders/sync-active`, and renders the floating store status pill.
- **`extension/content_dashboard.js`:** Lightweight bridge between Dashboard page `window.postMessage` events and `browser.runtime.sendMessage` in `background.js`.

### Background Jobs, Loops & Automation
- **Backend `telemetry_loop` (`main.py`):** Every `2.0s` — gathers CPU/RAM/Firefox metrics and broadcasts `TELEMETRY_UPDATE`.
- **Backend `_continuous_health_loop` (`core/browser_manager.py`):** Every `5.0s` — checks whether Firefox is running (auto-relaunching after 10s startup / 12s cooldown grace periods if exited), detects closed Store Window if extension heartbeats lapse >30s, and broadcasts full store snapshots.
- **Backend `ParentWatchdog` thread (`core/browser_lifecycle.py`):** Every `1.0s` — checks if parent CMD process exited; terminates browser processes if so.
- **Backend `GrabRingtoneWorker1B` thread (`core/audio_player.py`):** Event-driven STA thread for host MCI audio fallback.
- **Extension `pollFocusRequests` (`extension/background.js`):** Polls `GET /api/stores/focus-request` every ~600ms for tab switching, restore, add, remove, and relogin commands.
- **Extension `auditStoreTabs` & `scheduleAutoReopen` (`extension/background.js`):** Event-driven (`tabs.onRemoved`, `windows.onRemoved`, `tabs.onUpdated`) + periodic audit syncing tab presence to `/api/store-sync` and reopening closed store tabs or Dashboard window automatically.
- **Extension `content_grab.js` monitors:** Real-time `fetch`/`XHR` hooks + 250ms debounced `MutationObserver` + periodic status heartbeat & active-order sync (`POST /api/store-data`, `POST /api/orders/sync-active`).
- **Frontend WebSocket auto-reconnect (`static/js/app.js`):** Reconnects automatically every `2.0s` if dropped.

### End-to-End Business Logic & Data Flow
1. **Startup:** User clicks the taskbar shortcut → `launcher/launcher.ps1` cleans any stale hung `start.bat`/`launcher.ps1`, runs `start.bat` hidden with `< NUL` redirecting logs to `launcher/last-run.log` → `start.bat` verifies Python, dependencies, and Firefox → runs `setup_containers.py` (packages extension, writes `containers.json`, `user.js`, and 2-window `sessionstore.jsonlz4`) → starts `python main.py`.
2. **Browser Launch:** `main.py` starts FastAPI on `127.0.0.1:8767` and launches bundled Firefox against `%LOCALAPPDATA%\CentralizedOrderSystem_Setup\profiles\firefox_stores_profile`, opening Window 1 (Dashboard) and Window 2 (all isolated store container tabs).
3. **Order Detection Pipeline:**
   - A GrabFood order arrives in Store N's container tab → detected via intercepted Grab `fetch`/`XHR` JSON response **or** `MutationObserver` / DOM scan of the Preparing table (`content_grab.js`).
   - `content_grab.js` validates that the tab is on the Preparing view (not History/Past/Completed) and sends `POST /api/orders/report`.
   - `api/routes.py` validates format (`^GF-?(?:\d{1,6}[A-Z]?|[A-Z]?\d{1,6})$`), rejects banned keywords, verifies the store is `AUTHENTICATED` & `MONITORING`, and applies a 5-second in-memory throttle.
   - `EventBus.publish_verified_order()` checks SQLite (`Storage.order_exists`) to suppress duplicates (while allowing auto-resolved tickets to self-heal if still in DOM), inserts/updates `verified_orders`, and broadcasts `NEW_ORDER_TICKET` over WebSocket.
   - `static/js/app.js` prepends the ticket card and plays `Grab_Ringtone_3s.mp3`.
4. **Order Completion / Clearing Pipeline:**
   - Either the operator clicks **Done** (`POST /api/orders/{id}/resolve`, marking `resolved_by='manual'`), **or** `content_grab.js` sends active Preparing-tab IDs via `POST /api/orders/sync-active`.
   - `Storage.resolve_absent_preparing_orders()` tracks consecutive misses per `order_id` strictly within `store_id`; after 3 misses over ≥6s (and order age ≥10s), marks `resolved=1, resolved_by='auto'` and broadcasts `ORDER_RESOLVED` to remove the ticket from the dashboard.

---

## 5. DATA AND STORAGE

### Database Structure (`orders_audit.db` — SQLite 3, WAL Mode)
Located at `%LOCALAPPDATA%\CentralizedOrderSystem_Setup\data\orders_audit.db` (created automatically on first run):

1. **Table `verified_orders`**
   - `id` (`INTEGER PRIMARY KEY AUTOINCREMENT`)
   - `store_id` (`TEXT NOT NULL`) — e.g., `store_01`
   - `store_name` (`TEXT NOT NULL`) — e.g., `Al Dente's Pasta - Angeles`
   - `order_reference` (`TEXT NOT NULL`) — normalized short Grab ID (e.g., `GF-123`)
   - `order_status` (`TEXT DEFAULT 'incoming'`)
   - `detected_at` (`TEXT NOT NULL`) — ISO-8601 UTC timestamp
   - `acknowledged` (`INTEGER DEFAULT 0`) & `acknowledged_at` (`TEXT`)
   - `resolved` (`INTEGER DEFAULT 0`) & `resolved_at` (`TEXT`)
   - `resolved_by` (`TEXT DEFAULT 'manual'`) — `'manual'` vs `'auto'` (added via automatic `ALTER TABLE` migration)
   - `raw_data_summary` (`TEXT`) — detection source note
   - **Constraint:** `UNIQUE(store_id, order_reference)`
   - **Indexes:** `idx_orders_ack (acknowledged, resolved)`, `idx_orders_store (store_id)`

2. **Table `system_alerts`**
   - `id` (`INTEGER PRIMARY KEY AUTOINCREMENT`)
   - `store_id` (`TEXT`), `store_name` (`TEXT`)
   - `alert_type` (`TEXT NOT NULL`) — e.g., `STORES_BROWSER_CLOSED`, `STORE_TAB_CLOSED`
   - `message` (`TEXT NOT NULL`)
   - `severity` (`TEXT NOT NULL DEFAULT 'warning'`)
   - `created_at` (`TEXT NOT NULL`) — ISO-8601 UTC timestamp
   - `dismissed` (`INTEGER DEFAULT 0`)
   - **Index:** `idx_alerts_active (dismissed)`

### File Storage
- **Inside project folder:**
  - `config/stores.json` — Branch-specific store roster (currently 25 stores with `id`, `grab_id`, `name`, `merchant_url`, `email`). Protected from overwrite by `pull.bat`.
  - `config/stores_accounts.json` — Legacy/template 35-store account file.
  - `config/store_selector.json` — Legacy CSS selector config (4 lines).
  - `python_runtime/` & `chromium_engine/` — Bundled portable Python 3.12 and Playwright Firefox binaries (excluded from Git via `.gitignore` and protected during updates).
  - `sessions/` — Directory reserved for legacy Playwright `storage_state` JSON files.
  - `ringtone/` & `static/ringtone/` — MP3 alert sound assets (duplicated across both folders).
  - `launcher/last-run.log` — Captured stdout/stderr output from the latest hidden launch.
  - `.last_update.json` — Local record of the last pulled GitHub commit SHA, message, and timestamp.
  - `github_token.txt` (optional, gitignored) — Optional GitHub token if repository is made private.
- **Outside project folder (`%LOCALAPPDATA%\CentralizedOrderSystem_Setup\`):**
  - `profiles/firefox_stores_profile/` — Isolated Firefox profile storing `containers.json`, `cookies.sqlite` (all per-container Grab sessions), `sessionstore.jsonlz4`, `sessionstore-backups/recovery.jsonlz4`, `saved_sessions/active_stores_backup.jsonlz4`, `user.js`, `prefs.js`, and installed extension XPI.
  - `data/orders_audit.db` — SQLite audit database.

### Authentication & User Roles / Permissions
- **Application-level authentication / RBAC:** **None.** The dashboard and all API endpoints are local-only (`127.0.0.1:8767`) with no login screen, user accounts, or role separation inside the app itself. Anyone with physical access to the Kitchen PC can use both operator controls and admin controls (inside the collapsible Settings gear menu).
- **External service authentication:** Handled per store directly inside Grab's official login pages (`weblogin.grab.com` / `accounts.grab.com`), isolated per store via Firefox `userContextId` containers (`6` through `N+5`).

---

## 6. SECURITY AND RELIABILITY

### Implemented Security & Isolation Practices
- **Loopback-only binding:** Uvicorn binds to `127.0.0.1:8767` by default, preventing external LAN/internet machines from reaching the local API or dashboard.
- **Per-store session isolation:** Each Grab store runs in its own Firefox Multi-Account Container (`userContextId`), keeping cookies, tokens, and localStorage completely separated between brands.
- **Scoped process cleanup:** `setup_containers.py`, `update_from_github.py`, `launcher/launcher.ps1`, and `api/routes.py` filter processes strictly by this project's folder path or `firefox_stores_profile` so unrelated Firefox/Python apps on the PC are not terminated (note: one legacy exception exists in `setup_and_launch_stores` — see below).
- **Strict order input validation:** Multi-stage filtering in `content_grab.js`, `api/routes.py`, `event_bus.py`, and `storage.py` prevents malformed/non-digit strings and history pages from creating fake order tickets.
- **XSS escaping on dashboard:** `static/js/app.js` escapes store names, order references, and alert messages via `escapeHtml()` before rendering into HTML templates.
- **Atomic file updates:** `update_from_github.py` writes updated files via `.upd_tmp` + `os.replace` and protects branch-local `config/stores.json`, engines, and Firefox logins/cookies.

### Reliability Measures
- **Multi-layer self-recovery:** Extension auto-reopens closed store tabs, closed Store Window, and closed Dashboard Window; backend `_continuous_health_loop` auto-relaunches Firefox if the entire browser exits; WebSocket reconnects every 2 seconds; `max_resumed_crashes = -1` prevents Firefox crash-restore prompts.
- **RAM & stability tuning:** Shared pool of 8 Firefox content processes (`fission.webContentIsolationStrategy = 0`, `dom.ipc.processCount = 8`), capped 64 MB disk/image caches, disabled BFCache/Telemetry/SafeBrowsing, 250ms debounced DOM observers, and `startupCache`-only clearing (avoiding multi-minute `cache2` deletions).
- **Hidden launcher resilience:** `launcher/launcher.ps1` auto-cleans stale hung `start.bat` processes, passes `< NUL` to prevent `pause` hangs, falls back to timestamped logs if locked, and exits silently on duplicate clicks when port `8767` is already serving.
- **Multi-fallback SSL updater:** `pull.bat` + `update_from_github.py` falls back across `pip._vendor.certifi`, Windows native `curl.exe --ssl-no-revoke` (SChannel), and PowerShell TLS 1.2 to work reliably on Kitchen PCs with outdated root certificates.

### Known Security Gaps & Weaknesses
1. **Hardcoded plaintext default password in repository:** `config/stores_accounts.json` contains a plaintext `default_password` field committed to the repository (which is currently a **public** GitHub repo). This should be removed/rotated if it matches any real operational password.
2. **Permissive CORS (`allow_origins=["*"]` with `allow_credentials=True`):** In `main.py`, any website open in a browser on the same PC could issue cross-origin requests to `http://127.0.0.1:8767` (including `/api/system/shutdown`, `/api/setup/create-stores`, or `/api/orders/report`). Restricting origins to `127.0.0.1:8767`, `localhost:8767`, and `https://merchant.grab.com` (or adding a shared local token) would harden this.
3. **No local authentication or role lock on destructive admin actions:** Any kitchen staff member can open the Settings gear menu and trigger `Setup Stores` (which resets sessions) or `Remove Stores` (mitigated only by browser `confirm()` prompts).
4. **Disabled Firefox extension signing & sideload checks:** `setup_containers.py` binary-patches `omni.ja` (`MOZ_REQUIRE_SIGNING: false`, `MOZ_ALLOW_ADDON_SIDELOAD: true`) and writes `containers.json`/extension XPI into user `%APPDATA%\Mozilla\Firefox\Profiles\` in addition to the isolated profile. While intentional for unsigned internal extension deployment, modifying the host user's standard Firefox `%APPDATA%` profiles is an invasive side effect if the PC also runs personal Firefox.
5. **Unscoped `taskkill /IM firefox.exe` in `setup_and_launch_stores()`:** Line 257 of `core/browser_manager.py` runs `taskkill /F /T /IM firefox.exe` without filtering by PID/path, which would also close unrelated Firefox instances on the PC during a bulk `Setup Stores` reset.
6. **Public GitHub repository:** `pull.bat` pulls from a public repo (`notmhyk/Centralized-Order-System-Setup`), meaning source code and `config/stores.json` (store names and Grab merchant IDs) are publicly readable unless made private with `github_token.txt`.

---

## 7. PROJECT SIZE AND COMPLEXITY INDICATORS

### Codebase Metrics (Excluding Bundled Runtimes `python_runtime/`, `chromium_engine/`, `.git/`, `sessions/`)
- **Total custom source/config/doc files:** **37 text/code files** (+ 10 MP3 audio files, 1 custom `.ico`, 1 packaged `.xpi`, 1 `.gitignore`, 1 runtime log file = **51 files** in working tree).
- **Total lines of code & config:** **~12,845 lines** across 9 file types:

| Language / Type | Files | Approx. Lines | Notable Files |
| :--- | :---: | :---: | :--- |
| **Python** | 14 | 5,762 | `core/browser_manager.py` (1,315), `setup_containers.py` (867), `api/routes.py` (726), `core/order_detector.py` (708), `core/window_manager.py` (501), `core/storage.py` (423), `update_from_github.py` (408), `core/browser_lifecycle.py` (264), `main.py` (166), `core/audio_player.py` (123), `config/settings.py` (100), `core/event_bus.py` (83), `core/telemetry.py` (66), `setup_35_containers.py` (12) |
| **JavaScript** | 5 | 4,501 | `extension/background.js` (1,690), `extension/content_grab.js` (1,601), `static/js/app.js` (1,132), `extension/content_dashboard.js` (52), `extension/popup.js` (26) |
| **CSS** | 1 | 612 | `static/css/style.css` (612) |
| **PowerShell** | 4 | 521 | `bootstrap_env.ps1` (223), `launcher/launcher.ps1` (138), `arrange_windows.ps1` (99), `launcher/create-shortcut.ps1` (61) |
| **HTML** | 2 | 516 | `static/index.html` (431), `extension/popup.html` (85) |
| **JSON** | 4 | 488 | `config/stores_accounts.json` (252), `config/stores.json` (177), `extension/manifest.json` (55), `config/store_selector.json` (4) |
| **Windows Batch** | 3 | 308 | `start.bat` (206), `pull.bat` (97), `start_1browser.bat` (5) |
| **Markdown & Docs** | 4 | 137 | `INSTRUCTIONS.txt` (55), `launcher/README.md` (40), `README.md` (33), `requirements.txt` (9) |

- **Screens / UI Surfaces:** 1 main full-screen real-time Dashboard (`static/index.html`) with 2 active modal dialogs (`Setup Stores`, `+ Add Stores`) + 1 collapsible Settings panel + 1 inline table edit mode (`- Remove Stores`) + 1 Firefox toolbar extension popup (`extension/popup.html`) + injected floating on-page status pills inside every Grab store tab.
- **API Surface:** 28 HTTP REST endpoints + 1 real-time WebSocket endpoint (`/ws`).
- **Database Tables:** 2 SQLite tables (`verified_orders`, `system_alerts`) with 3 indexes.

### Complexity Breakdown
- **Simple:**
  - Dashboard HTML/CSS layout, telemetry bar, modal dialogs, alert dismissal, and extension toolbar popup.
  - Shortcut generator (`launcher/create-shortcut.ps1`) and static file serving.
- **Moderate:**
  - FastAPI backend + WebSocket event bus + SQLite storage with WAL mode, migrations, and deduplication.
  - Dual HTML5 audio engine (order ringtone queueing + outage alarm ducking) and Windows MCI `winmm.dll` fallback player.
  - Portable zero-install bootstrapper (`start.bat` + `bootstrap_env.ps1`) and zero-Git HTTPS updater (`pull.bat` + `update_from_github.py`) with Windows SChannel SSL fallback.
  - Hidden taskbar launcher (`launcher/launcher.ps1`) handling hung `pause` prevention, file-lock recovery, and stale-process cleanup.
- **Complex (High Engineering Difficulty):**
  - **Custom Firefox Container Architecture & Internals (`setup_containers.py`):** Programmatically generating Mozilla `containers.json`, compressing/decompressing binary `mozLz40` `sessionstore.jsonlz4` files, binary-patching `omni.ja` for unsigned sideloading, configuring Firefox Enterprise Policies, and tuning Fission/IPC/GC preferences to run 25–35 live SPA tabs smoothly without RAM exhaustion or GC thrashing.
  - **Grab Merchant Real-Time Order Scraping & Self-Healing Sync (`extension/content_grab.js` + `core/storage.py`):** Reverse-engineering Grab's React SPA (split-table headers, multi-line order IDs, dynamic loading spinners, background tab visibility throttling bypass, passive `fetch`/`XHR` hooking in page world, false-positive filtering against History/Past/Subtotals, and 3-miss/6s debounced auto-resolution with manual vs. auto resurrection logic).
  - **Bidirectional Tab/Window Lifecycle & Auto-Reopen (`extension/background.js` + `core/browser_manager.py`):** Coordinating 25–35 container tabs across exactly 2 windows (Dashboard + Stores), handling accidental single-tab closes, full-window closes, and full-browser exits without infinite reopen loops, while cleanly exempting live store removals and fast shutdowns.
  - **Native Windows OS Integration (`core/window_manager.py`, `core/browser_lifecycle.py`, `arrange_windows.ps1`):** Win32 `EnumWindows`, `AttachThreadInput`, monitor work-area docking, Windows Job Objects (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), Console Ctrl handlers, and parent-process watchdogs.

### Custom Work vs. Reusable / Template Parts
- **~95%+ fully custom code.** No boilerplate admin template, UI framework, or low-code scaffold is used; the FastAPI backend, vanilla JS dashboard, custom Firefox WebExtension, Mozilla `mozLz40` session builder, Win32 lifecycle/docking layer, portable bootstrapper, and zero-Git updater are all purpose-built for this multi-store Grab workflow.
- **Reusable / off-the-shelf components:** Standard Python packages (`fastapi`, `uvicorn`, `playwright`, `psutil`, `pywin32`, `lz4`), bundled Astral standalone Python 3.12, Playwright's prebuilt Firefox binary, and royalty-free/provided MP3 alert sounds.

---

## 8. STATUS AND LIMITATIONS

### What Is Fully Working
- 2-window isolated multi-store monitoring (tested up to 25–35 stores in 1 Firefox window with independent Grab logins).
- Real-time order detection, duplicate suppression, loud Grab ringtone playback, and automatic clearing of completed orders from the Preparing tab.
- Restricted warning alarm (sounds only for real logged-out or closed store states, not transient Grab popups).
- Automatic reopen of closed store tabs, closed Store Window, closed Dashboard tab/window, and exited Firefox browser.
- Live zero-restart `+ Add Stores` and `- Remove Stores`, plus bulk `Setup Stores` reset.
- Collapsible SVG gear Settings menu, Side-by-Side docking, and sub-second `Shut Down` button.
- Hidden taskbar-pinned launcher (`launcher/launcher.ps1`, custom Air Kitchen + Grab `launcher/app.ico`) with error-only log popup and stale-lock self-healing.
- Portable USB transfer (`start.bat` + `bootstrap_env.ps1`) and zero-Git HTTPS updates (`pull.bat` + `update_from_github.py`).

### Partially Done, Legacy, or Unused Code
- **Dual/legacy Playwright architecture in `core/browser_manager.py` & `core/order_detector.py`:** Roughly ~1,000+ lines of earlier Playwright-API multi-context code (`ensure_stores_browser`, `_open_single_store_tab`, `activate_store_tab`, `_fast_order_scanner_loop`, `OrderDetector.attach_to_page`) remain in the codebase alongside the active Firefox Container + WebExtension architecture. This inflates raw Python LOC slightly without being executed in the standard flow.
- **Unused HTML modal:** `#removeStoresModal` in `static/index.html` references `closeRemoveStoresModal()` and `submitRemoveStores()`, which were superseded by the inline table removal mode in `static/js/app.js`.
- **Disabled Win32 close guard:** `start_close_guard()` / `stop_close_guard()` in `core/window_manager.py` are no-op stubs (replaced by auto-reopen), though ~100 lines of Win32 mouse/keyboard hook implementation remain unused.
- **Outdated `README.md`:** Still references an older folder path (`Grab_Order_Viewer_Kitchen_PC - Copy/start.bat`) and describes the legacy Playwright `sessions/*.json` architecture instead of the current Setup Edition container architecture.

### Known Bugs, Fragilities, & Hardcoded Items
- **TODO/FIXME comments:** 0 found across the entire codebase.
- **Minor latent bugs observed in code:**
  1. `core/window_manager.py` line 377 calls `self.find_manager_window()`, which is not defined in `WindowManager` (only reachable via the unused `POST /api/manager/open-login` endpoint).
  2. `core/order_detector.py` lines 384–389 contain a stray duplicated closing block inside an unused inline JS init script string (only affects the legacy Playwright path, not active monitoring).
  3. `core/browser_lifecycle.py` is initialized in `main.py`, but `browser_manager.initialize_and_launch()` does not call `lifecycle_manager.register_process(self.firefox_process)`, so it relies on its fallback `firefox_stores_profile` command-line kill scan rather than the Windows Job Object.
  4. `core/browser_manager.py` line 257 uses `taskkill /F /T /IM firefox.exe` during bulk `Setup Stores` reset, which kills all Firefox processes on the PC rather than only this app's Firefox.
- **Hardcoded / branch-specific items:**
  - Port `8767` and `127.0.0.1` are hardcoded across `extension/manifest.json`, `extension/background.js`, `extension/content_grab.js`, `extension/popup.js`, `start.bat`, and `launcher/launcher.ps1`.
  - GitHub repo URL (`notmhyk/Centralized-Order-System-Setup`, branch `main`) is hardcoded in `pull.bat` and `update_from_github.py`.
  - Firefox binary path assumes `chromium_engine/firefox-1555/firefox/firefox.exe` in `BrowserManager.get_firefox_exe()` (falls back to system Firefox if Playwright updates the revision folder name).
  - `extension/popup.html` and `extension/popup.js` still hardcode the label `"35"` in UI copy even when fewer/more stores are configured.
  - `config/stores.json` currently contains 25 branch-specific Angeles store entries; `config/stores_accounts.json` contains a hardcoded `default_password` string.
  - Grab DOM selectors, URL patterns (`/order/<id>/preparing`, `weblogin.grab.com`), and `GF-` order ID regexes are tightly coupled to Grab Merchant Portal's current web UI.

---

## 9. MAINTENANCE AND SETUP NEEDS

### Requirements to Run & Deploy
- **OS:** Windows 10 (build 17063+, with native `curl.exe` & `tar.exe`) or Windows 11. (Not cross-platform — relies heavily on Win32 APIs, PowerShell, and `.bat` scripts.)
- **Hardware:** Recommended **8 GB–16 GB RAM** (to comfortably host 25–35 active Grab SPA tabs across 8 shared Firefox content processes) and stable internet connectivity.
- **Installation:** Copy the project folder to the target PC (with `python_runtime/` and `chromium_engine/` for instant offline startup, or without them for automatic online bootstrap on first run of `start.bat`). Run `launcher/create-shortcut.ps1` once to create and pin the taskbar icon.
- **Initial Branch Onboarding:** Open Settings → **Setup Stores** → enter branch store count → log into each Grab Merchant store tab once (sessions persist across restarts and updates).

### Estimated Ongoing Upkeep
- **Hosting / Infra upkeep:** Minimal to none (local Windows PCs, \$0 cloud hosting).
- **Primary maintenance driver — Grab Portal changes:** Because order detection relies on Grab Merchant Portal's web DOM and XHR/fetch payloads rather than an official public API, **Grab frontend redesigns or login flow changes** can break order parsing or store-name extraction and require targeted updates to `extension/content_grab.js` / `extension/background.js` (estimated **2–6 hours per breaking Grab UI change**, typically a few times per year).
- **Deploying updates to Kitchen PCs:** Very low friction — push changes to GitHub `main`, and branch staff double-click `pull.bat` (~30 seconds per PC).
- **Client / branch onboarding:** ~15–30 minutes per new Kitchen PC (copy folder, pin taskbar shortcut, run Setup Stores, sign into each brand's Grab account).
- **Periodic hygiene:** Occasionally check `launcher/last-run.log` if issues arise, rotate/remove hardcoded password in `config/stores_accounts.json`, and consider archiving old rows in `orders_audit.db` after many months of heavy volume.

---

## 10. PRICING-RELEVANT SUMMARY

### Estimated Development Effort (From Scratch)
> Accounting for ~12,845 lines of custom code across Python, JavaScript (dashboard + Manifest V2 Firefox extension), PowerShell, Batch, and Win32 integration — excluding ~1,000 lines of retained legacy Playwright code that represent architectural iteration/R&D rather than active scope.

| Estimate Tier | Hours | Reasoning |
| :--- | :---: | :--- |
| **Low (Experienced specialist, minimal iteration)** | **90 – 120 hrs** | Assumes prior deep expertise in Firefox container internals (`mozLz40`, `omni.ja`, WebExtension `contextualIdentities`), Grab SPA structure, FastAPI/WebSockets, and Win32 process/window APIs with no major dead ends. |
| **Expected (Realistic end-to-end build + real-world debugging)** | **140 – 190 hrs** | Reflects real-world complexity: reverse-engineering Grab's dynamic SPA & false-positive edge cases, solving Firefox RAM/GC performance across 30+ live tabs, building self-healing auto-reopen & debounced order resolution, Win32 lifecycle/docking, portable zero-install bootstrapper, zero-Git SSL-resilient updater, hidden taskbar launcher, and multi-PC field debugging. |
| **High (Includes architectural R&D, Playwright→Container pivot & QA)** | **200 – 260 hrs** | Accounts for the full iterative path visible in the codebase (initial Playwright multi-context architecture → pivot to Firefox Multi-Account Containers + custom WebExtension, Kitchen PC SSL/hang troubleshooting, live zero-restart add/remove, and production stabilization). |

### Skills Required
- **Browser Extension & Internals Engineering (Senior-level):** Firefox Manifest V2 WebExtensions, `contextualIdentities`, page-world script injection, `fetch`/`XHR` hooking, `MutationObserver`, Mozilla `mozLz40` sessionstore format, Enterprise Policies, Firefox memory/Fission tuning.
- **Backend Engineering (Mid–Senior):** Python, FastAPI, async WebSockets, SQLite WAL concurrency/migrations, state synchronization, race-condition handling.
- **Frontend Engineering (Mid-level):** Real-time WebSocket UI state management, HTML5 audio queueing/ducking, responsive compact operational UI, inline edit workflows.
- **Windows Systems & Desktop DevOps (Mid–Senior):** Win32 APIs (`pywin32`, `ctypes`, Job Objects, `winmm.dll` MCI), PowerShell & Batch scripting, portable Python/browser packaging, TLS/SChannel certificate troubleshooting, custom icon asset creation.
- **QA & Reverse-Engineering:** Live DOM/network inspection against a third-party SPA (Grab Merchant Portal) without official API documentation.

### Features Adding the Most Business Value & Technical Complexity
1. **Isolated 25–35+ Multi-Store Monitoring in 1 Window:** Replaces dozens of physical tablets/phones or separate PCs with a single Kitchen PC while keeping every brand's Grab login completely isolated and RAM-optimized.
2. **High-Accuracy, Zero-Duplicate Order Detection & Auto-Clearing:** Multi-layer validation (XHR/fetch + DOM + split-table parsing + History rejection + 3-miss/6s debounced auto-resolution + manual vs. auto resurrection) directly prevents missed orders and kitchen confusion.
3. **Resilient 24/7 Kitchen Operation (Auto-Reopen + Targeted Outage Alarm):** Eliminates silent failures by automatically reopening accidentally closed tabs/windows/browsers and sounding a continuous alarm only for true logout/closed outages.
4. **Zero-IT Deployment & Over-the-Air Updates (`start.bat`, `pull.bat`, `launcher/`):** Allows non-technical kitchen staff to copy-and-run on new PCs, launch from a single branded taskbar icon with hidden console, shut down cleanly in <0.2s, and pull remote updates without Git or developer intervention.
5. **Zero-Restart Live Store Scaling (`+ Add Stores` / `- Remove Stores`):** Lets managers expand or trim active brands during live kitchen hours without interrupting active order monitoring.
