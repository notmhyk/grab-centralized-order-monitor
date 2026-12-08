import asyncio
import json
import logging
import re
import time
from datetime import datetime
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger("GrabMonitor1B.Routes")

router = APIRouter()

storage = None
event_bus = None
browser_manager = None
telemetry_collector = None

def init_router(s, eb, bm, tc):
    global storage, event_bus, browser_manager, telemetry_collector
    storage = s
    event_bus = eb
    browser_manager = bm
    telemetry_collector = tc

@router.get("/")
async def get_index():
    index_file = Path(__file__).resolve().parent.parent / "static" / "index.html"
    return FileResponse(
        index_file,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )

@router.get("/api/summary")
async def get_summary():
    stores = browser_manager.get_all_stores_summary() if browser_manager else []
    total_stores = len(stores)
    monitored_count = sum(1 for s in stores if s.get("monitoring_status") == "MONITORING" and s.get("login_status") == "AUTHENTICATED")
    login_required_count = sum(1 for s in stores if s.get("login_status") == "LOGIN_REQUIRED")
    error_count = sum(1 for s in stores if s.get("monitoring_status") in ("ERROR", "CLOSED", "DISCONNECTED") or s.get("login_status") == "DISCONNECTED")
    active_orders = storage.get_active_orders() if storage else []
    
    is_alive = browser_manager.is_stores_browser_alive() if browser_manager else False
    is_logged_in = ((browser_manager.is_manager_logged_in or monitored_count > 0) and is_alive) if browser_manager else False
    tabs_opened = ((browser_manager.tabs_opened or monitored_count > 0) and is_alive) if browser_manager else False
    return {
        "total_stores": total_stores,
        "monitored_stores": monitored_count,
        "stores_requiring_login": login_required_count,
        "stores_with_errors": error_count,
        "actual_detected_orders": len(active_orders),
        "is_manager_logged_in": is_logged_in,
        "tabs_opened": tabs_opened,
        "is_opening_tabs": browser_manager.is_opening_tabs if browser_manager else False
    }

@router.get("/api/stores")
async def get_stores():
    return browser_manager.get_all_stores_summary() if browser_manager else []

@router.post("/api/fix-viewport")
async def fix_viewport():
    if browser_manager:
        contexts = [browser_manager.dashboard_context, browser_manager.manager_context]
        for s in browser_manager.sessions.values():
            if s.context:
                contexts.append(s.context)
        for ctx in contexts:
            if ctx and not ctx.is_closed():
                for p in ctx.pages:
                    try:
                        # CDP is only available on Chromium; guarded safely for Firefox
                        if hasattr(ctx, "new_cdp_session"):
                            cdp = await ctx.new_cdp_session(p)
                            await cdp.send("Emulation.clearDeviceMetricsOverride")
                    except Exception:
                        pass
    return {"status": "ok"}

@router.post("/api/manager/open-login")
async def open_manager_login():
    if not browser_manager:
        raise HTTPException(status_code=500, detail="Browser manager not initialized")
    success = await browser_manager.bring_login_to_front()
    return {"status": "ok" if success else "failed", "focused": success}

@router.post("/api/windows/snap-side-by-side")
async def snap_side_by_side():
    if not browser_manager or not browser_manager.window_manager:
        raise HTTPException(status_code=500, detail="Window manager not initialized")
    success = browser_manager.window_manager.snap_side_by_side()
    return {"status": "ok" if success else "failed", "snapped": success}

@router.post("/api/manager/open-tabs")
async def open_all_tabs():
    global last_focus_request
    last_focus_request = "RESTORE_ALL"
    if not browser_manager:
        raise HTTPException(status_code=500, detail="Browser manager not initialized")
    result = await browser_manager.open_all_store_tabs()
    return result

@router.post("/api/setup/create-stores")
async def create_stores(payload: Dict[str, Any]):
    try:
        raw_count = payload.get("store_count", 30)
        try:
            store_count = int(raw_count)
        except (ValueError, TypeError):
            store_count = 30

        if store_count < 1 or store_count > 100:
            raise HTTPException(status_code=400, detail="Store count must be between 1 and 100")

        force_login = bool(payload.get("force_login", True))
        force_fresh = bool(payload.get("force_fresh", True))
        if not browser_manager:
            raise HTTPException(status_code=500, detail="Browser manager not initialized")

        result = await browser_manager.setup_and_launch_stores(
            store_count=store_count, 
            force_login=force_login,
            force_fresh=force_fresh
        )
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating stores: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}

@router.post("/api/setup/add-stores")
async def add_stores(payload: Dict[str, Any]):
    try:
        raw_count = payload.get("count", 1)
        try:
            count = int(raw_count)
        except (ValueError, TypeError):
            count = 1

        if count < 1 or count > 50:
            raise HTTPException(status_code=400, detail="Add store count must be between 1 and 50")

        if not browser_manager:
            raise HTTPException(status_code=500, detail="Browser manager not initialized")

        result = await browser_manager.add_stores_live(count=count)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error adding stores live: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}

@router.post("/api/setup/remove-stores")
async def remove_stores(payload: Dict[str, Any]):
    try:
        count = payload.get("count")
        if count is not None:
            try:
                count = int(count)
            except (ValueError, TypeError):
                count = None

        store_ids = payload.get("store_ids")
        if store_ids is not None and not isinstance(store_ids, list):
            store_ids = [str(store_ids)]

        if count is None and not store_ids:
            count = 1

        if not browser_manager:
            raise HTTPException(status_code=500, detail="Browser manager not initialized")

        result = await browser_manager.remove_stores_live(count=count, store_ids=store_ids)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error removing stores live: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}

@router.delete("/api/stores/{store_id}")
async def delete_single_store(store_id: str):
    try:
        if not browser_manager:
            raise HTTPException(status_code=500, detail="Browser manager not initialized")
        result = await browser_manager.remove_stores_live(store_ids=[store_id])
        return result
    except Exception as e:
        logger.error(f"Error deleting store {store_id}: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}

@router.post("/api/setup/auto-relogin")
@router.post("/api/stores/auto-relogin")
async def trigger_auto_relogin(payload: Dict[str, Any] = None):
    try:
        store_ids = payload.get("store_ids") if payload else None
        if not browser_manager:
            raise HTTPException(status_code=500, detail="Browser manager not initialized")
        result = browser_manager.trigger_auto_relogin(store_ids=store_ids)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error triggering auto re-login: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}

@router.post("/api/extension/log")
async def receive_extension_log(payload: Dict[str, Any]):
    msg = payload.get("message", "")
    level = payload.get("level", "info").lower()
    if level == "error":
        logger.error(f"[Extension] {msg}")
    elif level == "warning":
        logger.warning(f"[Extension] {msg}")
    else:
        logger.info(f"[Extension] {msg}")
    return {"status": "ok"}

@router.post("/api/store-data")
async def report_store_data(payload: Dict[str, Any]):
    if browser_manager:
        browser_manager.record_extension_activity()

    store_id = payload.get("store_id")
    store_name = payload.get("store_name")
    status = payload.get("status")
    grab_id = payload.get("grab_id")
    merchant_url = payload.get("merchant_url") or payload.get("url")

    if not store_id and payload.get("store_number"):
        store_id = f"store_{int(payload['store_number']):02d}"
    elif store_id and not str(store_id).startswith("store_"):
        m = re.search(r'\d+', str(store_id))
        if m:
            store_id = f"store_{int(m.group(0)):02d}"

    if browser_manager and store_id in browser_manager.sessions:
        session = browser_manager.sessions[store_id]
        
        status_str = str(status).lower() if status else ""
        url_str = str(merchant_url or payload.get("url") or "").lower()
        
        is_auth_status = any(k in status_str for k in ["logged in", "online", "authenticated", "active"])
        is_login = not is_auth_status and (
            any(k in status_str for k in ["login", "sign in", "required", "disconnected", "closed", "unauth"])
            or any(k in url_str for k in ["weblogin.grab.com", "/login", "/signin", "/challenge"])
        )
        is_authenticated = is_auth_status and not is_login

        if "disconnected" in status_str:
            session.detector.login_status = "DISCONNECTED"
            session.detector.monitoring_status = "DISCONNECTED"
        elif "closed" in status_str:
            session.detector.login_status = "DISCONNECTED"
            session.detector.monitoring_status = "CLOSED"
        elif is_login:
            session.detector.login_status = "LOGIN_REQUIRED"
            session.detector.monitoring_status = "MONITORING"
        elif is_authenticated or "merchant.grab.com" in url_str:
            session.detector.login_status = "AUTHENTICATED"
            session.detector.monitoring_status = "MONITORING"
            browser_manager.is_manager_logged_in = True
            browser_manager.tabs_opened = True

        if session.detector.monitoring_status == "MONITORING" and storage:
            try:
                storage.dismiss_alerts_by_store(store_id)
            except Exception:
                pass

        # Update default store name on disk/session:
        # A) If AUTHENTICATED and valid real name detected: update session and persist to disk as default store.
        # B) If LOGGED OUT / LOGIN_REQUIRED: preserve the existing session.store_name! NEVER overwrite an existing name with a fallback.
        cand_name = (store_name or "").strip()
        lower_name = cand_name.lower()
        banned_name = any(b in lower_name for b in ["loading", "please wait", "portal", "merchant", "undefined", "null"])
        is_generic = lower_name.startswith("store_") or lower_name.startswith("store ") or not cand_name

        if is_authenticated and cand_name and len(cand_name) > 1 and not banned_name and not is_generic:
            session.store_name = cand_name
            session.detector.store_name = cand_name
            if hasattr(browser_manager, "update_store_info_on_disk"):
                browser_manager.update_store_info_on_disk(store_id, name=cand_name, grab_id=grab_id, merchant_url=merchant_url)
            elif hasattr(browser_manager, "update_store_name_on_disk"):
                browser_manager.update_store_name_on_disk(store_id, cand_name)
            if storage:
                updated_orders = storage.update_order_store_name(store_id, cand_name)
                for uo in updated_orders:
                    if event_bus:
                        await event_bus.broadcast("ORDER_UPDATED", uo)
        elif is_login:
            # When store is logged out / on login page:
            # Preserve existing session.store_name (e.g. "Everyday Ulam - Angeles")
            cur_name = session.store_name or ""
            cur_is_generic = not cur_name or cur_name.lower().startswith("store")
            if cur_is_generic and cand_name and not is_generic and not banned_name:
                session.store_name = cand_name
                session.detector.store_name = cand_name
        elif is_authenticated and (grab_id or merchant_url) and hasattr(browser_manager, "update_store_info_on_disk"):
            browser_manager.update_store_info_on_disk(store_id, name=None, grab_id=grab_id, merchant_url=merchant_url)

        session.detector.update_activity()
        if event_bus:
            await event_bus.broadcast("STORE_UPDATE", session.detector.get_summary())
    return {"status": "ok"}

@router.post("/api/store-sync")
async def sync_stores_data(payload: Dict[str, Any]):
    stores_data = payload.get("stores", {})
    updated_stores = []
    if browser_manager:
        for sid, sinfo in stores_data.items():
            norm_id = sid
            if norm_id not in browser_manager.sessions:
                m = re.search(r'\d+', str(sid))
                if m:
                    norm_id = f"store_{int(m.group(0)):02d}"
            
            if norm_id in browser_manager.sessions:
                session = browser_manager.sessions[norm_id]
                status_str = str(sinfo.get("status", "")).lower()
                url_str = str(sinfo.get("url", "")).lower()
                
                is_auth_status = any(k in status_str for k in ["logged in", "online", "authenticated", "active"])
                is_login = not is_auth_status and (
                    any(k in status_str for k in ["login", "sign in", "required", "disconnected", "closed", "unauth"])
                    or any(k in url_str for k in ["weblogin.grab.com", "/login", "/signin", "/challenge"])
                )
                is_authenticated = is_auth_status and not is_login

                if "disconnected" in status_str:
                    session.detector.monitoring_status = "DISCONNECTED"
                    session.detector.login_status = "DISCONNECTED"
                elif "closed" in status_str:
                    session.detector.monitoring_status = "CLOSED"
                    session.detector.login_status = "DISCONNECTED"
                elif is_login:
                    session.detector.login_status = "LOGIN_REQUIRED"
                    session.detector.monitoring_status = "MONITORING"
                elif is_authenticated or "merchant.grab.com" in url_str:
                    session.detector.login_status = "AUTHENTICATED"
                    session.detector.monitoring_status = "MONITORING"
                    browser_manager.is_manager_logged_in = True
                    browser_manager.tabs_opened = True

                if session.detector.monitoring_status == "MONITORING" and storage:
                    try:
                        storage.dismiss_alerts_by_store(norm_id)
                    except Exception:
                        pass

                sname = (sinfo.get("store_name") or "").strip()
                slower = sname.lower()
                sbanned = any(b in slower for b in ["loading", "please wait", "portal", "merchant", "undefined", "null"])
                sgeneric = slower.startswith("store_") or slower.startswith("store ") or not sname

                if is_authenticated and sname and len(sname) > 1 and not sbanned and not sgeneric:
                    session.store_name = sname
                    session.detector.store_name = sname
                    if hasattr(browser_manager, "update_store_info_on_disk"):
                        browser_manager.update_store_info_on_disk(norm_id, name=sname)
                    elif hasattr(browser_manager, "update_store_name_on_disk"):
                        browser_manager.update_store_name_on_disk(norm_id, sname)
                    if storage:
                        storage.update_order_store_name(norm_id, sname)
                elif is_login:
                    cur_name = session.store_name or ""
                    cur_is_generic = not cur_name or cur_name.lower().startswith("store")
                    if cur_is_generic and sname and not sgeneric and not sbanned:
                        session.store_name = sname
                        session.detector.store_name = sname
                
                session.detector.update_activity()
                summary = session.detector.get_summary()
                updated_stores.append(summary)
        
        open_count = payload.get("open_count")
        window_open = payload.get("window_open")
        if open_count is not None:
            browser_manager.tabs_opened = (open_count > 0 and window_open is not False)
            if browser_manager.tabs_opened:
                browser_manager.record_extension_activity()
        
        # Broadcast full snapshot to keep dashboard completely synchronized
        if updated_stores:
            await browser_manager._broadcast_all_stores_state()
    return {"status": "ok", "updated_count": len(updated_stores)}

_recent_reported_orders: Dict[str, float] = {}

@router.post("/api/orders/report")
async def report_order(payload: Dict[str, Any]):
    try:
        store_id = payload.get("store_id")
        order_ref = payload.get("order_reference")
        if not store_id and payload.get("store_number"):
            store_id = f"store_{int(payload['store_number']):02d}"
        elif store_id and not str(store_id).startswith("store_"):
            m = re.search(r'\d+', str(store_id))
            if m:
                store_id = f"store_{int(m.group(0)):02d}"

        if not order_ref:
            return {"status": "ignored"}

        ref_str = str(order_ref).strip().upper()
        # Reject non-digit or purely alphabetical strings (food items, subtotals, etc.)
        if not re.search(r'\d', ref_str):
            logger.warning(f"Rejected non-digit order reference: '{order_ref}' for store {store_id}")
            return {"status": "rejected_non_digit"}

        # Must match Grab short order format: GF- followed by digits/alphanumeric with at least one digit
        if not re.match(r'^GF-?(?:\d{1,6}[A-Z]?|[A-Z]?\d{1,6})$', ref_str, re.IGNORECASE):
            logger.warning(f"Rejected malformed order reference format: '{order_ref}' for store {store_id}")
            return {"status": "rejected_malformed_ref"}

        # Reject known banned receipt keywords
        banned_ref = {"GF-SUBTOTAL", "GF-TOTAL", "GF-ITEMS", "GF-AMOUNT", "GF-PRICE", "GF-DISCOUNT", "GF-MOCK", "GF-TEST"}
        if ref_str in banned_ref:
            logger.warning(f"Rejected banned order reference keyword: '{order_ref}' for store {store_id}")
            return {"status": "rejected_banned_keyword"}

        # Reject non-preparing order candidates (history, completed, past, cancelled)
        raw_summary = str(payload.get("summary") or "").lower()
        if any(w in raw_summary for w in ["history", "completed", "past", "cancelled", "canceled", "net sales", "long order id"]):
            logger.warning(f"Rejected non-preparing order reference: '{order_ref}' for store {store_id} (summary: {raw_summary})")
            return {"status": "rejected_non_preparing"}

        # Reject if the store session is not in active MONITORING / AUTHENTICATED state
        if browser_manager and store_id in browser_manager.sessions:
            sess = browser_manager.sessions[store_id]
            if sess.detector.login_status != "AUTHENTICATED" or sess.detector.monitoring_status != "MONITORING":
                logger.warning(f"Rejected order reference '{order_ref}' for store {store_id} because store is not authenticated on preparing tab (login={sess.detector.login_status}, mon={sess.detector.monitoring_status})")
                return {"status": "rejected_store_not_monitoring"}

        if event_bus and store_id:
            now_ts = time.time()
            order_key = f"{store_id}:{ref_str}"
            last_seen = _recent_reported_orders.get(order_key, 0.0)
            if (now_ts - last_seen) < 5.0:
                return {"status": "exists_or_ignored"}
            _recent_reported_orders[order_key] = now_ts
            if len(_recent_reported_orders) > 100:
                stale = [k for k, ts in _recent_reported_orders.items() if now_ts - ts > 60.0]
                for k in stale:
                    del _recent_reported_orders[k]
            store_name = payload.get("store_name")
            is_invalid_name = (
                not store_name 
                or len(str(store_name).strip()) <= 2 
                or str(store_name).lower().startswith("store_") 
                or any(k in str(store_name).lower() for k in ["loading", "please wait", "portal", "merchant", "login"])
            )
            if is_invalid_name:
                if browser_manager and store_id in browser_manager.sessions:
                    s_name = browser_manager.sessions[store_id].store_name
                    if s_name and not any(k in s_name.lower() for k in ["loading", "store_"]):
                        store_name = s_name
                    else:
                        store_name = store_id
                else:
                    store_name = store_id

            record = await event_bus.publish_verified_order(
                store_id=store_id,
                store_name=store_name,
                order_reference=ref_str,
                order_status=payload.get("order_status", "incoming"),
                raw_summary=payload.get("summary", "Reported by Grab Store Bridge Extension"),
                source=payload.get("source", "")
            )
            if record:
                return {"status": "ok", "order": record}
            return {"status": "exists_or_ignored"}
        return {"status": "ignored"}
    except Exception as e:
        logger.error(f"Error handling report_order payload: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}

@router.post("/api/orders/sync-active")
async def sync_active_orders(payload: Dict[str, Any]):
    try:
        store_id = payload.get("store_id")
        store_name = payload.get("store_name")
        active_orders = payload.get("active_orders", [])
        if not store_id and payload.get("store_number"):
            store_id = f"store_{int(payload['store_number']):02d}"
        elif store_id and not str(store_id).startswith("store_"):
            m = re.search(r'\d+', str(store_id))
            if m:
                store_id = f"store_{int(m.group(0)):02d}"

        if not store_id or not storage or not event_bus:
            return {"status": "ignored"}

        # Auto-resolve orders confirmed absent from the store preparing tab across multiple consecutive scans
        resolved = storage.resolve_absent_preparing_orders(
            store_id=store_id,
            active_refs=active_orders,
            store_name=store_name,
            min_age_seconds=10.0,
            min_consecutive_misses=3,
            min_absent_seconds=6.0
        )
        for ro in resolved:
            logger.info(f"Auto-resolved finished order {ro['order_reference']} (ID: {ro['id']}) for store {store_id} ({ro['store_name']}) - absent from preparing tab")
            await event_bus.broadcast("ORDER_RESOLVED", {
                "order_id": ro["id"],
                "store_id": ro["store_id"],
                "store_name": ro["store_name"],
                "order_reference": ro["order_reference"]
            })

        return {"status": "ok", "auto_resolved_count": len(resolved)}
    except Exception as e:
        logger.error(f"Error handling sync_active_orders: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}

last_focus_request = None
last_focus_reload = False

def set_focus_request(store_id: str, force_reload: bool = False):
    global last_focus_request, last_focus_reload
    last_focus_request = store_id
    last_focus_reload = force_reload

@router.post("/api/stores/{store_id}/focus")
async def focus_store_tab(store_id: str, forceReload: bool = False):
    global last_focus_request, last_focus_reload
    last_focus_request = store_id
    last_focus_reload = forceReload
    return {"status": "ok", "store_id": store_id, "focused": True, "force_reload": forceReload}

@router.get("/api/stores/focus-request")
async def get_focus_request():
    global last_focus_request, last_focus_reload
    req = last_focus_request
    reload_flag = last_focus_reload
    last_focus_request = None
    last_focus_reload = False
    action_data = browser_manager.pop_pending_extension_action() if browser_manager else None
    return {"store_id": req, "force_reload": reload_flag, "action_data": action_data}

@router.get("/api/orders")
async def get_orders():
    return storage.get_active_orders() if storage else []

@router.post("/api/orders/{order_id}/acknowledge")
async def acknowledge_order(order_id: int):
    if not storage:
        raise HTTPException(status_code=500, detail="Storage not initialized")
    success = storage.acknowledge_order(order_id)
    if success:
        await event_bus.broadcast("ORDER_ACKNOWLEDGED", {"order_id": order_id})
    return {"status": "ok" if success else "failed", "order_id": order_id}

@router.post("/api/orders/{order_id}/resolve")
async def resolve_order(order_id: int):
    if not storage:
        raise HTTPException(status_code=500, detail="Storage not initialized")
    order = storage.get_order_by_id(order_id)
    success = storage.resolve_order(order_id)
    if success:
        await event_bus.broadcast("ORDER_RESOLVED", {
            "order_id": order_id,
            "store_id": order["store_id"] if order else None,
            "store_name": order["store_name"] if order else None,
            "order_reference": order["order_reference"] if order else None
        })
    return {"status": "ok" if success else "failed", "order_id": order_id}

@router.get("/api/alerts")
async def get_alerts():
    return storage.get_active_alerts() if storage else []

@router.post("/api/alerts/{alert_id}/dismiss")
async def dismiss_alert(alert_id: int):
    if not storage:
        raise HTTPException(status_code=500, detail="Storage not initialized")
    success = storage.dismiss_alert(alert_id)
    if success:
        await event_bus.broadcast("ALERT_DISMISSED", {"alert_id": alert_id})
    return {"status": "ok" if success else "failed", "alert_id": alert_id}

@router.post("/api/alerts/dismiss-all")
async def dismiss_all_alerts():
    if not storage:
        raise HTTPException(status_code=500, detail="Storage not initialized")
    count = storage.dismiss_all_alerts()
    if event_bus:
        await event_bus.broadcast("ALL_ALERTS_DISMISSED", {"count": count})
    return {"status": "ok", "dismissed_count": count}

@router.get("/api/telemetry")
async def get_telemetry():
    return telemetry_collector.get_system_metrics() if telemetry_collector else {}

@router.post("/api/system/shutdown")
async def shutdown_system():
    """
    Fast, clean shutdown of the entire Centralized Order System from the Dashboard:
    1. Immediately disables auto-reopen and stops background monitors.
    2. Terminates ONLY this app's Firefox process tree directly (fast single-pass scan, ~0.2s).
    3. Exits the Python server with code 0 (so hidden launcher.ps1 closes silently with no error popup).
    """
    logger.info("Fast shutdown requested from Dashboard Shut Down button.")
    if browser_manager:
        browser_manager._is_shutting_down = True
        try:
            if browser_manager.window_manager:
                browser_manager.window_manager.stop_close_guard()
        except Exception:
            pass
        if getattr(browser_manager, "_health_check_task", None):
            try:
                browser_manager._health_check_task.cancel()
            except Exception:
                pass
        if getattr(browser_manager, "_scanner_task", None):
            try:
                browser_manager._scanner_task.cancel()
            except Exception:
                pass

    async def _perform_fast_shutdown():
        import os
        import psutil
        from pathlib import Path

        # Tiny yield so HTTP 200 flushes back to the dashboard before closing Firefox
        await asyncio.sleep(0.05)
        app_root = str(Path(__file__).resolve().parent.parent).lower()

        ff_by_pid = {}

        # 1. Fast path: kill tracked Firefox parent + child tree directly (~15ms, skips full OS process scan!)
        if browser_manager and getattr(browser_manager, "firefox_process", None):
            try:
                root_pid = browser_manager.firefox_process.pid
                if root_pid and browser_manager.firefox_process.poll() is None:
                    root_proc = psutil.Process(root_pid)
                    ff_by_pid[root_proc.pid] = root_proc
                    for child in root_proc.children(recursive=True):
                        ff_by_pid[child.pid] = child
            except Exception:
                pass

        # 2. Fallback only if Firefox detached from its tracked PID: single name-first scan
        if not ff_by_pid:
            for proc in psutil.process_iter(["pid", "name"]):
                try:
                    pid = proc.info.get("pid")
                    if not pid or pid in ff_by_pid:
                        continue
                    name = (proc.info.get("name") or "").lower()
                    if "firefox" not in name:
                        continue
                    exe = (proc.exe() or "").lower()
                    cmdline = " ".join(proc.cmdline() or []).lower()
                    if app_root in exe or "firefox_stores_profile" in cmdline:
                        ff_by_pid[pid] = proc
                except Exception:
                    pass

        # 3. Terminate all matched app Firefox processes simultaneously (prevents auto-reopen race)
        ff_procs = list(ff_by_pid.values())
        for proc in ff_procs:
            try:
                proc.kill()
            except Exception:
                pass

        if ff_procs:
            try:
                psutil.wait_procs(ff_procs, timeout=0.6)
            except Exception:
                pass

        logger.info("Fast shutdown complete. Exiting with code 0.")
        os._exit(0)

    asyncio.create_task(_perform_fast_shutdown())
    return {"status": "ok", "message": "Shutting down Centralized Order System..."}

@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    if not event_bus:
        await websocket.close()
        return

    await event_bus.register_connection(websocket)
    try:
        is_alive = browser_manager.is_stores_browser_alive() if browser_manager else False
        init_state = {
            "stores": browser_manager.get_all_stores_summary() if browser_manager else [],
            "orders": storage.get_active_orders() if storage else [],
            "alerts": storage.get_active_alerts() if storage else [],
            "telemetry": telemetry_collector.get_system_metrics() if telemetry_collector else {},
            "is_manager_logged_in": (browser_manager.is_manager_logged_in and is_alive) if browser_manager else False,
            "tabs_opened": (browser_manager.tabs_opened and is_alive) if browser_manager else False,
            "is_opening_tabs": browser_manager.is_opening_tabs if browser_manager else False
        }
        await websocket.send_text(json.dumps({"type": "INIT_STATE", "data": init_state}))

        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                if msg.get("type") == "PING":
                    await websocket.send_text(json.dumps({"type": "PONG"}))
            except Exception:
                pass
    except WebSocketDisconnect:
        event_bus.unregister_connection(websocket)
    except Exception as e:
        logger.debug(f"WebSocket client loop ended: {e}")
        event_bus.unregister_connection(websocket)

