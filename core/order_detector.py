import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Optional, Dict, Any

logger = logging.getLogger("GrabMonitor1B.OrderDetector")

class OrderDetector:
    def __init__(self, store_id: str, store_name: str, event_bus, grab_id: str = "", merchant_url: str = ""):
        self.store_id = store_id
        if not store_name:
            num = re.search(r"\d+", store_id)
            store_name = f"Store {int(num.group(0)):02d}" if num else store_id
        self.store_name = store_name
        self.grab_id = grab_id
        self.merchant_url = merchant_url
        self.event_bus = event_bus

        self.login_status = "UNKNOWN"          # "AUTHENTICATED" | "LOGIN_REQUIRED" | "DISCONNECTED"
        self.monitoring_status = "INITIALIZING" # "MONITORING" | "PAUSED" | "ERROR" | "IDLE"
        self.last_activity = "Never"
        self._seen_order_ids = set()
        self._is_monitoring = False
        self._page = None

    def update_activity(self):
        self.last_activity = datetime.now().strftime("%H:%M:%S")

    async def _on_instant_order_from_js(self, raw_ref: Any, source: str = "instant_js"):
        try:
            # If the tab is currently on a history/past orders page, discard completely
            if self._page and not self._page.is_closed():
                p_url = (self._page.url or "").lower()
                if any(h in p_url for h in ["history", "/past", "tab=completed", "tab=history"]):
                    logger.debug(f"Ignored order signal '{raw_ref}' because tab {self.store_id} is on history page ({p_url})")
                    return

            normalized = self.normalize_short_order_id(raw_ref, self.grab_id)
            if not normalized:
                return
            if self.login_status not in ("AUTHENTICATED", "LOGIN_REQUIRED"):
                self.login_status = "AUTHENTICATED"
            if normalized not in self._seen_order_ids:
                self._seen_order_ids.add(normalized)
                self.update_activity()
                await self.event_bus.publish_verified_order(
                    store_id=self.store_id,
                    store_name=self.store_name,
                    order_reference=normalized,
                    order_status="incoming",
                    raw_summary=f"Instant JS signal ({source}) on {self.store_id}"
                )
        except Exception as e:
            logger.debug(f"Instant JS callback notice for {self.store_id}: {e}")

    def _on_websocket_created(self, ws):
        def _on_frame(payload):
            try:
                text = payload.decode("utf-8", errors="ignore") if isinstance(payload, bytes) else str(payload)
                if not text or len(text) < 4:
                    return
                lower = text.lower()
                if "gf" in lower or "order" in lower or "short" in lower or "booking" in lower:
                    asyncio.create_task(self._inspect_ws_frame(text))
            except Exception:
                pass

        ws.on("framereceived", _on_frame)

    async def _inspect_ws_frame(self, text: str):
        try:
            if text.startswith("{") or text.startswith("["):
                try:
                    data = json.loads(text)
                    await self._extract_and_process_orders_from_json(data)
                    self.update_activity()
                    return
                except Exception:
                    pass
            for m in re.finditer(r"\b(?:GF-?|#GF-?)\s*([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})\b", text, re.IGNORECASE):
                normalized = self.normalize_short_order_id(f"GF-{m.group(1).upper()}", self.grab_id)
                if normalized and normalized not in self._seen_order_ids:
                    self._seen_order_ids.add(normalized)
                    self.update_activity()
                    await self.event_bus.publish_verified_order(
                        store_id=self.store_id,
                        store_name=self.store_name,
                        order_reference=normalized,
                        order_status="incoming",
                        raw_summary=f"WebSocket real-time push on {self.store_id}"
                    )
        except Exception as e:
            logger.debug(f"WS frame inspection notice for {self.store_id}: {e}")

    async def attach_to_page(self, page):
        self._page = page
        self._is_monitoring = True
        self.monitoring_status = "MONITORING"
        self.update_activity()

        try:
            await page.expose_function("__grab_report_instant_order", self._on_instant_order_from_js)
        except Exception:
            pass

        # Listen for real-time WebSocket pushes
        page.on("websocket", self._on_websocket_created)

        try:
            await page.add_init_script("""
                (() => {
                    if (window.__grab_watcher_installed) return;
                    window.__grab_watcher_installed = true;
                    window.__grab_instant_orders = window.__grab_instant_orders || [];
                    const reportedSet = new Set();

                    // Detect if the user is currently on History / Past Orders tab
                    const isHistoryContext = () => {
                        try {
                            const href = (window.location.href || '').toLowerCase();
                            if (href.includes('history') || href.includes('/past') || href.includes('tab=completed') || href.includes('tab=history')) {
                                return true;
                            }
                            const title = (document.title || '').toLowerCase();
                            if (title.includes('history') || title.includes('past order')) {
                                return true;
                            }
                            const activeNav = document.querySelector('[class*="active" i], [aria-selected="true"]');
                            if (activeNav) {
                                const txt = (activeNav.textContent || '').toLowerCase();
                                if (txt.includes('history') || txt.includes('completed') || txt.includes('past')) {
                                    return true;
                                }
                            }
                        } catch (e) {}
                        return false;
                    };

                    // Allow Grab SPA to load orders in background tabs
                    try {
                        Object.defineProperty(document, 'hidden', { get: () => false, configurable: true });
                        Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true });
                    } catch (e) {}

                    const gfRegex = /\\b(?:GF-?|#GF-?)\\s*(\\d{1,6}[A-Za-z]?|[A-Za-z]?\\d{1,6})\\b/gi;
                    const banned = new Set([
                        'TAB', 'PAGE', 'NAV', 'HEADER', 'BUTTON', 'PREPARING', 'DISCOUNT',
                        'ORDERS', 'ORDER', 'READY', 'PORTAL', 'STORE', 'TABLE', 'MENU',
                        'CANCEL', 'CANCELLED', 'HISTORY', 'DELIVERY', 'PICKUP', 'DINE',
                        'SUMMARY', 'INCOMING', 'MOCK', 'TEST', 'FAKE'
                    ]);

                    const reportOrder = (code, source) => {
                        if (isHistoryContext()) return;
                        const clean = String(code || '').toUpperCase().trim();
                        if (!clean || banned.has(clean)) return;
                        if (!/^\\d{1,6}[A-Z]?$/.test(clean) && !/^[A-Z]?\\d{1,6}$/.test(clean)) return;
                        const full = 'GF-' + clean;
                        if (!window.__grab_instant_orders.includes(full)) {
                            window.__grab_instant_orders.push(full);
                        }
                        if (!reportedSet.has(full)) {
                            reportedSet.add(full);
                            if (typeof window.__grab_report_instant_order === 'function') {
                                try { window.__grab_report_instant_order(full, source || 'dom'); } catch (e) {}
                            }
                        }
                    };

                    const extractFromText = (txt, source) => {
                        if (!txt || txt.length > 250000) return;
                        if (isHistoryContext()) return;
                        // Note: Do NOT filter out 'delivered' because Grab cards say 'Delivered by Grab'!
                        if (txt.length < 300) {
                            const lower = txt.toLowerCase();
                            if ((lower.includes('order cancelled') || lower.includes('status: cancelled')) &&
                                !lower.includes('preparing') && !lower.includes('incoming')) {
                                return;
                            }
                        }
                        gfRegex.lastIndex = 0;
                        let m;
                        while ((m = gfRegex.exec(txt)) !== null) {
                            if (m && m[1]) {
                                reportOrder(m[1], source);
                            }
                        }
                    };

                    // 2. Passive, lightweight DOM MutationObserver (only checks added order elements, ignores text timer ticks)
                    const obs = new MutationObserver((mutations) => {
                        if (isHistoryContext()) return;
                        for (const mut of mutations) {
                            if (mut.addedNodes && mut.addedNodes.length > 0) {
                                for (let i = 0; i < mut.addedNodes.length; i++) {
                                    const node = mut.addedNodes[i];
                                    if (node.nodeType === 1) {
                                        const txt = node.textContent || '';
                                        if (txt && (txt.includes('GF') || txt.includes('gf') || txt.includes('Order') || txt.includes('order'))) {
                                            extractFromText(txt, 'dom_mutation');
                                        }
                                    }
                                }
                            }
                        }
                    });

                    const attach = () => {
                        const root = document.querySelector('main') || document.body;
                        if (root) {
                            obs.observe(root, { childList: true, subtree: true });
                            extractFromText(root.textContent || '', 'dom_initial');
                        }
                    };
                    if (document.readyState === 'loading') {
                        document.addEventListener('DOMContentLoaded', attach);
                    } else {
                        attach();
                    }

                    // 3. Passive fetch() response listener + capture GET order endpoint
                    const origFetch = window.fetch;
                    if (typeof origFetch === 'function') {
                        window.fetch = async function(...args) {
                            let reqUrl = '';
                            let reqMethod = 'GET';
                            let reqHeaders = {};
                            try {
                                if (typeof args[0] === 'string') {
                                    reqUrl = args[0];
                                } else if (args[0] && args[0].url) {
                                    reqUrl = args[0].url;
                                    if (args[0].method) reqMethod = args[0].method;
                                }
                                if (args[1]) {
                                    if (args[1].method) reqMethod = args[1].method;
                                    if (args[1].headers) {
                                        if (typeof args[1].headers.forEach === 'function') {
                                            args[1].headers.forEach((v, k) => { reqHeaders[k] = v; });
                                        } else if (typeof args[1].headers === 'object') {
                                            Object.assign(reqHeaders, args[1].headers);
                                        }
                                    }
                                }
                                reqMethod = String(reqMethod || 'GET').toUpperCase();
                                for (const [k, v] of Object.entries(reqHeaders)) {
                                    const kl = k.toLowerCase();
                                    if (kl.includes('auth') || kl.includes('token') || kl.includes('grab') || kl.includes('csrf') || kl.includes('ssid')) {
                                        window.__grab_latest_headers[k] = v;
                                    }
                                }
                            } catch (e) {}

                            const resp = await origFetch.apply(this, args);
                            try {
                                const fullUrl = (resp && resp.url ? resp.url : reqUrl).toLowerCase();
                                if (!fullUrl.includes('datadog') && !fullUrl.includes('analytics') && !fullUrl.includes('telemetry') && !fullUrl.includes('sentry')) {
                                    // Strictly ignore history and past order endpoints
                                    if (fullUrl.includes('history') || fullUrl.includes('past') || fullUrl.includes('completed') ||
                                        fullUrl.includes('delivered') || fullUrl.includes('cancelled') || fullUrl.includes('canceled') || fullUrl.includes('archive')) {
                                        return resp;
                                    }

                                    if (resp && resp.status === 200 && reqMethod === 'GET' && !isHistoryContext() &&
                                        (fullUrl.includes('order') || fullUrl.includes('preparing') || fullUrl.includes('merchant') || fullUrl.includes('portal/api'))) {
                                        window.__grab_last_order_net_ts = Date.now();
                                        window.__grab_single_order_get = {
                                            url: (resp && resp.url) || reqUrl,
                                            headers: Object.assign({}, reqHeaders)
                                        };
                                    }
                                    const clone = resp.clone();
                                    clone.text().then(txt => {
                                        if (!isHistoryContext() && txt && (txt.includes('GF-') || txt.includes('gf-') || txt.includes('shortOrder') || txt.includes('displayID') || txt.includes('orders'))) {
                                            extractFromText(txt, 'fetch_hook');
                                        }
                                    }).catch(() => {});
                                }
                            } catch (e) {}
                            return resp;
                        };
                    }

                    // 4. Passive XMLHttpRequest response listener + capture single primary GET order endpoint for round-robin poll
                    window.__grab_last_order_net_ts = Date.now();
                    window.__grab_single_order_get = null;
                    window.__grab_latest_headers = {};

                    const origOpen = XMLHttpRequest.prototype.open;
                    const origSetHeader = XMLHttpRequest.prototype.setRequestHeader;
                    const origSend = XMLHttpRequest.prototype.send;
                    XMLHttpRequest.prototype.open = function(method, url, ...rest) {
                        this.__grab_method = String(method || 'GET').toUpperCase();
                        this.__grab_raw_url = String(url || '');
                        this.__grab_url = this.__grab_raw_url.toLowerCase();
                        this.__grab_headers = {};
                        return origOpen.call(this, method, url, ...rest);
                    };
                    XMLHttpRequest.prototype.setRequestHeader = function(k, v) {
                        try {
                            if (this.__grab_headers) this.__grab_headers[k] = v;
                            const kl = String(k || '').toLowerCase();
                            if (kl.includes('auth') || kl.includes('token') || kl.includes('ssid') || kl.includes('grab') || kl.includes('csrf')) {
                                window.__grab_latest_headers[k] = v;
                            }
                        } catch (e) {}
                        return origSetHeader.call(this, k, v);
                    };
                    XMLHttpRequest.prototype.send = function(...args) {
                        this.addEventListener('load', function() {
                            try {
                                const url = this.__grab_url || '';
                                if (!url.includes('datadog') && !url.includes('analytics') && !url.includes('telemetry') && !url.includes('sentry')) {
                                    // Strictly ignore history and past order endpoints
                                    if (url.includes('history') || url.includes('past') || url.includes('completed') ||
                                        url.includes('delivered') || url.includes('cancelled') || url.includes('canceled') || url.includes('archive')) {
                                        return;
                                    }

                                    const txt = typeof this.responseText === 'string' ? this.responseText : '';
                                    if (this.status === 200 && this.__grab_method === 'GET' && !isHistoryContext() &&
                                        (url.includes('order') || url.includes('preparing') || txt.includes('shortOrder') || txt.includes('orders'))) {
                                        window.__grab_last_order_net_ts = Date.now();
                                        window.__grab_single_order_get = {
                                            url: this.__grab_raw_url,
                                            headers: Object.assign({}, this.__grab_headers || {})
                                        };
                                    }
                                    if (!isHistoryContext() && txt && (txt.includes('GF-') || txt.includes('gf-') || txt.includes('shortOrder') || txt.includes('displayID') || txt.includes('orders'))) {
                                        extractFromText(txt, 'xhr_hook');
                                    }
                                }
                            } catch (e) {}
                        });
                        return origSend.apply(this, args);
                    };

                    // 5. Controlled single-request poll function invoked in round-robin by Python
                    window.__grab_trigger_single_poll = () => {
                        try {
                            if (document.readyState !== 'complete') return false;
                            if (isHistoryContext()) return false;
                            if (Date.now() - (window.__grab_last_order_net_ts || 0) < 2000) return false;
                            if (window.__grab_single_order_get && window.__grab_single_order_get.url) {
                                const getUrl = (window.__grab_single_order_get.url || '').toLowerCase();
                                if (getUrl.includes('history') || getUrl.includes('past') || getUrl.includes('completed')) {
                                    window.__grab_single_order_get = null;
                                    return false;
                                }
                                window.__grab_last_order_net_ts = Date.now();
                                const hdrs = Object.assign({}, window.__grab_single_order_get.headers, window.__grab_latest_headers);
                                if (typeof origFetch === 'function') {
                                    origFetch(window.__grab_single_order_get.url, {
                                        method: 'GET',
                                        headers: hdrs,
                                        credentials: 'include'
                                    }).then(r => {
                                        if (r && r.status === 200) {
                                            return r.text().then(t => extractFromText(t, 'manual_poll_fetch'));
                                        }
                                    }).catch(() => {});
                                    return true;
                                } else {
                                    const xhr = new XMLHttpRequest();
                                    xhr.open('GET', window.__grab_single_order_get.url, true);
                                    xhr.withCredentials = true;
                                    for (const [hk, hv] of Object.entries(hdrs)) {
                                        try { xhr.setRequestHeader(hk, hv); } catch (e) {}
                                    }
                                    xhr.onreadystatechange = function() {
                                        if (xhr.readyState === 4 && xhr.status === 200) {
                                            extractFromText(xhr.responseText || '', 'manual_poll_xhr');
                                        }
                                    };
                                    xhr.send(null);
                                    return true;
                                }
                            }
                        } catch (e) {}
                        return false;
                    };
                                    return true;
                                }
                            }
                        } catch (e) {}
                        return false;
                    };
                })();
            """)
        except Exception as e:
            logger.debug(f"Init script injection notice for {self.store_id}: {e}")

    async def evaluate_page_state(self, page) -> str:
        try:
            url = page.url.lower()
            # Single fast evaluate call without layout-heavy document.body.innerText
            state_info = await asyncio.wait_for(
                page.evaluate("""() => {
                    const hasPassword = !!document.querySelector('input[type="password"]');
                    const hasNav = !!(
                        document.querySelector('h1.page-title') ||
                        document.querySelector('[class*="OrderHeader" i]') ||
                        document.querySelector('[data-testid*="order"]') ||
                        document.querySelector('header') ||
                        document.querySelector('nav') ||
                        document.querySelector('aside') ||
                        window.location.pathname.includes('/order') ||
                        window.location.pathname.includes('/portal')
                    );
                    const titleAndH1 = ((document.title || '') + ' ' + (document.querySelector('h1, h2')?.textContent || '')).toLowerCase();
                    const isUnauth = titleAndH1.includes('unauthorized') || titleAndH1.includes('access denied') || titleAndH1.includes('forbidden');
                    return { hasPassword, hasNav, isUnauth };
                }"""),
                timeout=2.5
            )

            is_unauthorized = state_info.get("isUnauth", False)
            has_password_input = state_info.get("hasPassword", False)
            has_nav = state_info.get("hasNav", False)

            if is_unauthorized and "login" in url:
                try:
                    await page.goto("https://merchant.grab.com/portal", wait_until="commit", timeout=15000)
                    new_status = "AUTHENTICATED"
                except Exception:
                    new_status = "LOGIN_REQUIRED"
            elif is_unauthorized or any(login_kw in url for login_kw in ["login", "signin", "accounts.grab.com"]):
                new_status = "LOGIN_REQUIRED"
            elif has_password_input:
                new_status = "LOGIN_REQUIRED"
            elif any(kw in url for kw in ["merchant.grab.com", "grab.com"]):
                if has_nav or "/portal" in url or "/order" in url:
                    new_status = "AUTHENTICATED"
                else:
                    new_status = "AUTHENTICATING"
            else:
                new_status = "LOGIN_REQUIRED"

            if new_status != self.login_status:
                old_status = self.login_status
                self.login_status = new_status
                self.update_activity()
                logger.info(f"Store {self.store_id} ({self.store_name}) status: {old_status} -> {new_status}")

            return self.login_status
        except Exception as e:
            logger.debug(f"Error checking page state for {self.store_id}: {e}")
            return self.login_status

    async def _on_network_response(self, response):
        try:
            url = response.url.lower()
            if any(ext in url for ext in [
                ".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
                ".woff", ".woff2", ".ttf", "telemetry", "datadog", "analytics",
                "sentry", "google-analytics", "doubleclick", "hotjar", "segment"
            ]):
                return

            if response.status != 200:
                return

            content_type = response.headers.get("content-type", "").lower()
            if not any(ct in content_type for ct in ["json", "text/plain", "event-stream"]):
                return

            # Fast filter: only examine order-related API endpoints to save CDP bandwidth and CPU
            if not any(kw in url for kw in ["order", "kitchen", "merchant", "gateway", "portal/api", "realtime"]):
                return

            body = await response.text()
            if not body or len(body) < 8:
                return

            try:
                data = json.loads(body)
                await self._extract_and_process_orders_from_json(data)
            except Exception:
                if "gf" in body.lower():
                    for m in re.finditer(r"\b(?:GF-?|#GF-?)\s*([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})\b", body, re.IGNORECASE):
                        normalized = self.normalize_short_order_id(f"GF-{m.group(1).upper()}", self.grab_id)
                        if normalized and normalized not in self._seen_order_ids:
                            self._seen_order_ids.add(normalized)
                            await self.event_bus.publish_verified_order(
                                store_id=self.store_id,
                                store_name=self.store_name,
                                order_reference=normalized,
                                order_status="incoming",
                                raw_summary=f"Network stream signal on {self.store_id}"
                            )
            self.update_activity()
        except Exception as e:
            logger.debug(f"Network inspection exception for {self.store_id}: {e}")

    @staticmethod
    def normalize_short_order_id(val: Any, store_grab_id: str = "") -> Optional[str]:
        if val is None:
            return None
        val_str = str(val).strip()
        if not val_str or len(val_str) < 2:
            return None

        # Never treat the store's own merchant grab_id (e.g. 2-C8CX...) as an order ID
        if store_grab_id and store_grab_id.lower() in val_str.lower():
            return None
        if re.match(r"^2-C[A-Z0-9]{10,25}$", val_str, re.IGNORECASE):
            return None

        lower = val_str.lower()
        banned = {
            "mock", "test", "fake", "preparing", "discount", "orders", "order",
            "ready", "portal", "store", "table", "menu", "cancel", "cancelled",
            "history", "delivery", "pickup", "dine", "summary", "incoming",
            "tab", "page", "nav", "header", "button"
        }
        if any(b == lower or lower.startswith(b + " ") or lower.endswith(" " + b) for b in banned):
            return None

        match_gf = re.match(r"^#?GF-?\s*([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})$", val_str, re.IGNORECASE)
        if match_gf:
            token = match_gf.group(1).upper()
            if token.lower() in banned:
                return None
            return f"GF-{token}"

        if re.match(r"^\d{1,6}$", val_str):
            return f"GF-{val_str}"

        return None

    async def _extract_and_process_orders_from_json(self, data: Any):
        candidates = []
        inactive_statuses = {
            "completed", "delivered", "cancelled", "canceled", "rejected",
            "failed", "void", "expired", "history", "past", "refunded",
            "settled", "closed", "dropped"
        }

        short_id_keys = [
            "shortOrderNumber", "short_order_number", "shortOrderID", "short_order_id",
            "displayID", "display_id", "displayOrderId", "display_order_id",
            "shortID", "short_id", "shortCode", "short_code"
        ]

        def traverse(node):
            if isinstance(node, dict):
                raw_status = node.get("status") or node.get("orderStatus") or node.get("order_status") or node.get("state")
                status_str = str(raw_status).strip().lower() if raw_status else "incoming"

                is_inactive = status_str in inactive_statuses

                if not is_inactive:
                    short_ref = None
                    for key in short_id_keys:
                        val = node.get(key)
                        if val is not None:
                            normalized = self.normalize_short_order_id(val, self.grab_id)
                            if normalized:
                                short_ref = normalized
                                break

                    if short_ref:
                        candidates.append((short_ref, status_str))
                    else:
                        for v in node.values():
                            if isinstance(v, str) and len(v) <= 16 and ("gf-" in v.lower() or "gf" in v.lower()):
                                m = re.match(r"^#?GF-?\s*([0-9A-Z]{2,8})$", v.strip(), re.IGNORECASE)
                                if m:
                                    norm = self.normalize_short_order_id(f"GF-{m.group(1).upper()}", self.grab_id)
                                    if norm:
                                        candidates.append((norm, status_str))

                for v in node.values():
                    if isinstance(v, (dict, list)):
                        traverse(v)
            elif isinstance(node, list):
                for item in node:
                    traverse(item)

        traverse(data)

        for ref, status in candidates:
            if ref not in self._seen_order_ids:
                self._seen_order_ids.add(ref)
                await self.event_bus.publish_verified_order(
                    store_id=self.store_id,
                    store_name=self.store_name,
                    order_reference=ref,
                    order_status=status,
                    raw_summary=f"Network payload signal on {self.store_id}"
                )

    async def scan_dom_for_orders(self, page):
        if not self._is_monitoring or self.login_status == "LOGIN_REQUIRED":
            return

        cur_url = (page.url or "").lower()
        if any(h in cur_url for h in ["history", "/past", "tab=completed", "tab=history"]):
            return

        try:
            dom_data = await asyncio.wait_for(
                page.evaluate("""() => {
                    const curHref = (window.location.href || '').toLowerCase();
                    if (curHref.includes('history') || curHref.includes('/past') || curHref.includes('tab=completed') || curHref.includes('tab=history')) {
                        return { orders: [] };
                    }

                    const results = [];
                    if (window.__grab_instant_orders && window.__grab_instant_orders.length > 0) {
                        results.push(...window.__grab_instant_orders);
                        window.__grab_instant_orders = [];
                    }

                    const gfRegex = /\\b(?:GF-?|#GF-?)\\s*(\\d{1,6}[A-Za-z]?|[A-Za-z]?\\d{1,6})\\b/gi;
                    const banned = new Set([
                        'TAB', 'PAGE', 'NAV', 'HEADER', 'BUTTON', 'PREPARING', 'DISCOUNT',
                        'ORDERS', 'ORDER', 'READY', 'PORTAL', 'STORE', 'TABLE', 'MENU',
                        'CANCEL', 'CANCELLED', 'HISTORY', 'DELIVERY', 'PICKUP', 'DINE',
                        'SUMMARY', 'INCOMING', 'MOCK', 'TEST', 'FAKE'
                    ]);

                    // Fast scan of order cards
                    const orderCards = document.querySelectorAll(
                        '[data-testid*="order"], [class*="orderCard" i], [class*="order-card" i], [class*="OrderItem" i], [class*="order-item" i], tr[class*="order" i]'
                    );

                    orderCards.forEach(card => {
                        const text = card.textContent || '';
                        const lower = text.toLowerCase();
                        // Note: Do NOT filter out 'delivered' because Grab cards say 'Delivered by Grab'!
                        if ((lower.includes('order cancelled') || lower.includes('status: cancelled')) &&
                            !lower.includes('preparing') && !lower.includes('incoming')) {
                            return;
                        }
                        gfRegex.lastIndex = 0;
                        let match;
                        while ((match = gfRegex.exec(text)) !== null) {
                            if (match && match[1]) {
                                const code = match[1].toUpperCase();
                                if (!banned.has(code) && (/^\\d{1,6}[A-Z]?$/.test(code) || /^[A-Z]?\\d{1,6}$/.test(code))) {
                                    results.push('GF-' + code);
                                }
                            }
                        }
                    });

                    // Ultra-fast single-pass regex on main content container (avoids querying 3,000+ DOM nodes)
                    if (results.length === 0) {
                        const mainEl = document.querySelector('main, [role="main"], [class*="Order" i]') || document.body;
                        const mainText = mainEl ? (mainEl.textContent || '') : '';
                        if (mainText && (mainText.includes('GF') || mainText.includes('gf'))) {
                            gfRegex.lastIndex = 0;
                            let match;
                            while ((match = gfRegex.exec(mainText)) !== null) {
                                if (match && match[1]) {
                                    const code = match[1].toUpperCase();
                                    if (!banned.has(code) && (/^\\d{1,6}[A-Z]?$/.test(code) || /^[A-Z]?\\d{1,6}$/.test(code))) {
                                        results.push('GF-' + code);
                                    }
                                }
                            }
                        }
                    }

                    return {
                        orders: Array.from(new Set(results))
                    };
                }"""),
                timeout=2.0
            )

            orders_found = dom_data.get("orders", []) if dom_data else []

            for ref in orders_found:
                normalized = self.normalize_short_order_id(ref, self.grab_id)
                if normalized and normalized not in self._seen_order_ids:
                    self._seen_order_ids.add(normalized)
                    if self.login_status != "AUTHENTICATED":
                        self.login_status = "AUTHENTICATED"
                    await self.event_bus.publish_verified_order(
                        store_id=self.store_id,
                        store_name=self.store_name,
                        order_reference=normalized,
                        order_status="incoming",
                        raw_summary="Verified from DOM order card"
                    )

            self.update_activity()
        except Exception as e:
            logger.debug(f"DOM order scan error on {self.store_id}: {e}")

    def get_summary(self) -> Dict[str, Any]:
        clean_name = self.store_name
        if not clean_name:
            num = re.search(r"\d+", self.store_id)
            clean_name = f"Store {int(num.group(0)):02d}" if num else self.store_id
        return {
            "id": self.store_id,
            "name": clean_name,
            "grab_id": self.grab_id,
            "merchant_url": self.merchant_url,
            "login_status": self.login_status,
            "monitoring_status": self.monitoring_status,
            "last_activity": self.last_activity
        }
