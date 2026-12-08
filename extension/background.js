const LOCALHOST_BASE = "http://127.0.0.1:8767";
let TOTAL_STORES = 35;
let knownStoreIds = [];
const DEFAULT_PORTAL_URL = "https://merchant.grab.com/order";

// Dynamic Store Grab IDs Mapping (learned from backend config or live Grab URLs)
const STORE_GRAB_IDS = {};
const GRAB_TO_STORE_ID = {};
const STORE_NAMES = {};

// Hydrate saved default store names from persistent browser storage
try {
  browser.storage.local.get(null).then(data => {
    if (data) {
      for (const [k, v] of Object.entries(data)) {
        if (k.startsWith("default_store_") && v) {
          const sid = k.replace("default_store_", "");
          STORE_NAMES[sid] = v;
        }
      }
    }
  }).catch(() => {});
} catch (e) {}

// Resolve the exact Grab preparing orders URL for a store
function getStorePreparingUrl(storeId) {
  let normId = storeId;
  const match = String(storeId).match(/\d+/);
  if (match) {
    normId = "store_" + String(parseInt(match[0], 10)).padStart(2, "0");
  }
  const grabId = STORE_GRAB_IDS[normId];
  if (grabId) {
    return `https://merchant.grab.com/order/${grabId}/preparing`;
  }
  return DEFAULT_PORTAL_URL;
}

// In-memory store cache & tab tracking
const storeCache = {};
let openStoreTabsMap = {}; // { "store_01": { tabId, windowId, url }, ... }
const tabIdToStoreId = {}; // tabId -> "store_01" for instant 0ms event lookup
let currentStoresWindowId = null;
let currentDashboardWindowId = null;
const dashboardTabIds = new Set();
let lastProcessedFocusId = null;
let isRestoringTabs = false;
let isRestoringDashboard = false;
let isRemovingStores = false;
let isAuditing = false;
let auditTimer = null;
let autoReopenTimer = null;
let autoReopenDashboardTimer = null;
let lastAutoReopenTime = 0;
let lastAutoReopenDashboardTime = 0;
const extensionStartedAt = Date.now();
let hasSeenAnyStoreTab = false;
let hasSeenDashboard = false;
const intentionallyRemovedIds = new Set();

function isDashboardTabUrl(url) {
  const lower = String(url || "").toLowerCase();
  return lower.includes("127.0.0.1:8767") || lower.includes("localhost:8767");
}

function scheduleAutoReopenDashboard(delayMs = 1200, reason = "dashboard_closed", resetExisting = false) {
  if (isRestoringDashboard) return;
  if (autoReopenDashboardTimer) {
    if (!resetExisting) return;
    clearTimeout(autoReopenDashboardTimer);
  }
  autoReopenDashboardTimer = setTimeout(() => {
    autoReopenDashboardTimer = null;
    autoReopenDashboard(reason);
  }, delayMs);
}

async function autoReopenDashboard(reason = "dashboard_closed") {
  if (isRestoringDashboard) return;

  const now = Date.now();
  if (now - lastAutoReopenDashboardTime < 3000) {
    scheduleAutoReopenDashboard(3000 - (now - lastAutoReopenDashboardTime) + 200, reason);
    return;
  }

  isRestoringDashboard = true;
  try {
    // Verify live tabs first so we NEVER create a duplicate Dashboard window
    const liveTabs = await browser.tabs.query({});
    const existingDashTab = liveTabs.find(t => isDashboardTabUrl(t.url));
    if (existingDashTab) {
      dashboardTabIds.add(existingDashTab.id);
      currentDashboardWindowId = existingDashTab.windowId;
      hasSeenDashboard = true;
      return;
    }

    lastAutoReopenDashboardTime = Date.now();
    console.log(`[Bridge Auto-Reopen] Dashboard window/tab exited (${reason}). Reopening automatically...`);
    logToBackend(`[Auto-Reopen] Dashboard window/tab exited (${reason}). Reopening automatically...`);

    // If the dedicated Dashboard window still exists (only its tab was closed) and isn't the stores window, reopen tab inside it
    let reusableDashWinId = null;
    if (currentDashboardWindowId && currentDashboardWindowId !== currentStoresWindowId) {
      try {
        await browser.windows.get(currentDashboardWindowId);
        reusableDashWinId = currentDashboardWindowId;
      } catch (e) {
        reusableDashWinId = null;
      }
    }

    if (reusableDashWinId) {
      const newTab = await browser.tabs.create({
        windowId: reusableDashWinId,
        url: LOCALHOST_BASE,
        active: true
      });
      if (newTab && newTab.id) {
        dashboardTabIds.add(newTab.id);
        hasSeenDashboard = true;
      }
      await browser.windows.update(reusableDashWinId, { focused: true }).catch(() => {});
    } else {
      // Dedicated Dashboard window was closed -> reopen a fresh dedicated Dashboard window
      const newDashWin = await browser.windows.create({
        url: LOCALHOST_BASE,
        focused: true
      });
      if (newDashWin) {
        currentDashboardWindowId = newDashWin.id;
        if (newDashWin.tabs && newDashWin.tabs[0] && newDashWin.tabs[0].id) {
          dashboardTabIds.add(newDashWin.tabs[0].id);
        }
        hasSeenDashboard = true;
      }
    }

    scheduleAudit(500);
  } catch (err) {
    console.warn("[Bridge Auto-Reopen] Error reopening Dashboard window:", err);
  } finally {
    isRestoringDashboard = false;
  }
}

function scheduleAudit(delayMs = 250) {
  if (auditTimer) clearTimeout(auditTimer);
  auditTimer = setTimeout(auditStoreTabs, delayMs);
}

// Debounced automatic reopen of closed store tabs or closed store window
function scheduleAutoReopen(delayMs = 1200, reason = "missing_store", resetExisting = false) {
  if (isRemovingStores || isRestoringTabs) return;
  if (autoReopenTimer) {
    if (!resetExisting) return; // Never let periodic audits push back an already-pending reopen
    clearTimeout(autoReopenTimer);
  }
  autoReopenTimer = setTimeout(() => {
    autoReopenTimer = null;
    autoReopenMissingStores(reason);
  }, delayMs);
}

async function autoReopenMissingStores(reason = "missing_store") {
  if (isRemovingStores || isRestoringTabs) return;

  const now = Date.now();
  // Cooldown to prevent rapid restore loops if Firefox is still settling
  if (now - lastAutoReopenTime < 3000) {
    scheduleAutoReopen(3000 - (now - lastAutoReopenTime) + 200, reason);
    return;
  }

  try {
    // Always check latest backend store list so intentionally removed stores are NEVER reopened
    const backendStores = await fetchStoresConfig();
    if (!Array.isArray(backendStores) || backendStores.length === 0) return;

    const configuredIds = backendStores.map(s => s.id).filter(id => !intentionallyRemovedIds.has(id));
    const missing = configuredIds.filter(sid => !openStoreTabsMap[sid]);
    if (missing.length === 0) return;

    lastAutoReopenTime = Date.now();
    console.log(`[Bridge Auto-Reopen] Detected ${missing.length} exited store(s) (${reason}): ${missing.slice(0, 6).join(", ")}${missing.length > 6 ? "..." : ""}. Reopening automatically...`);
    logToBackend(`[Auto-Reopen] Detected ${missing.length} exited store(s) (${reason}). Reopening automatically...`);

    await openOrRestoreStoreTabs({ isAuto: true });
  } catch (err) {
    console.warn("[Bridge Auto-Reopen] Error during automatic reopen:", err);
  }
}

// Helper to determine store ID from URL or container info
async function getStoreIdFromTab(tab) {
  if (!tab) return null;
  // 1. Prioritize container ID match ("firefox-container-{5+num}") - Container is store identity
  if (tab.cookieStoreId && tab.cookieStoreId !== "firefox-default") {
    if (tab.cookieStoreId.startsWith("firefox-container-")) {
      const cidNum = parseInt(tab.cookieStoreId.replace("firefox-container-", ""), 10);
      if (cidNum >= 6) {
        const num = cidNum - 5;
        const storeId = "store_" + String(num).padStart(2, "0");
        return { storeId: storeId, storeNumber: num, containerName: `store_${num}` };
      }
    }
    try {
      const ctx = await browser.contextualIdentities.get(tab.cookieStoreId);
      if (ctx && ctx.name) {
        const match = ctx.name.match(/(?:store[_\s]*)(\d+)/i);
        if (match) {
          const num = parseInt(match[1], 10);
          const storeId = "store_" + String(num).padStart(2, "0");
          return { storeId: storeId, storeNumber: num, containerName: ctx.name };
        }
      }
    } catch (err) {}
  }
  // 2. Fallback URL Grab ID match only if not containerized
  const tabUrl = (tab.url || "").toUpperCase();
  for (const [gid, sid] of Object.entries(GRAB_TO_STORE_ID)) {
    if (tabUrl.includes(gid)) {
      const num = parseInt(sid.replace("store_", ""), 10);
      return { storeId: sid, storeNumber: num, containerName: `store_${num}` };
    }
  }
  return null;
}

// Forward store data to Centralized Dashboard backend (instant 0ms dispatch)
async function forwardStoreDataToDashboard(payload) {
  try {
    await fetch(`${LOCALHOST_BASE}/api/store-data`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
  } catch (err) {}
}

// Audit all open tabs in real time and sync accurate state to Centralized Dashboard
async function auditStoreTabs() {
  if (isAuditing) return;
  isAuditing = true;
  try {
    const [tabs, contexts] = await Promise.all([
      browser.tabs.query({}),
      browser.contextualIdentities.query({}).catch(() => [])
    ]);

    const ctxMap = {};
    for (const c of contexts) {
      if (c && c.cookieStoreId) ctxMap[c.cookieStoreId] = c.name;
    }

    const newOpenMap = {};
    let foundStoresWinId = null;
    let foundDashboardWinId = null;

    // Reset mapping
    for (const k of Object.keys(tabIdToStoreId)) delete tabIdToStoreId[k];
    dashboardTabIds.clear();

    for (const tab of tabs) {
      if (isDashboardTabUrl(tab.url)) {
        dashboardTabIds.add(tab.id);
        foundDashboardWinId = tab.windowId;
        hasSeenDashboard = true;
      }
      if (!tab.cookieStoreId || tab.cookieStoreId === "firefox-default") continue;

      // Automatically mute all store window tabs by default so Grab ringtone does not double
      if (!tab.mutedInfo || !tab.mutedInfo.muted) {
        browser.tabs.update(tab.id, { muted: true }).catch(() => {});
      }

      let resolvedStoreId = null;
      let resolvedStoreNum = null;
      const tabUrl = (tab.url || "").toUpperCase();

      // Tier 1: Check container ID ("firefox-container-{5+num}") - Container is primary store identity
      if (tab.cookieStoreId && tab.cookieStoreId.startsWith("firefox-container-")) {
        const cidNum = parseInt(tab.cookieStoreId.replace("firefox-container-", ""), 10);
        if (cidNum >= 6) {
          resolvedStoreNum = cidNum - 5;
          resolvedStoreId = "store_" + String(resolvedStoreNum).padStart(2, "0");
        }
      }

      // Tier 2: Check container name from ctxMap
      if (!resolvedStoreId && tab.cookieStoreId) {
        const cName = ctxMap[tab.cookieStoreId];
        if (cName) {
          const m = cName.match(/(?:store[_\s]*)(\d+)/i);
          if (m) {
            resolvedStoreNum = parseInt(m[1], 10);
            resolvedStoreId = "store_" + String(resolvedStoreNum).padStart(2, "0");
          }
        }
      }

      // Tier 3: Fallback check URL Grab ID only if not containerized
      if (!resolvedStoreId) {
        for (const [gid, sid] of Object.entries(GRAB_TO_STORE_ID)) {
          if (tabUrl.includes(gid)) {
            resolvedStoreId = sid;
            resolvedStoreNum = parseInt(sid.replace("store_", ""), 10);
            break;
          }
        }
      }

      if (resolvedStoreId && resolvedStoreNum) {
        tabIdToStoreId[tab.id] = resolvedStoreId;
        foundStoresWinId = tab.windowId;

        // If multiple tabs exist in same container, prioritize the active Grab/preparing tab
        const existing = newOpenMap[resolvedStoreId];
        const isPreparing = tabUrl.includes("/PREPARING") || tabUrl.includes("/ORDER/");
        const isGrab = tabUrl.includes("MERCHANT.GRAB.COM");

        let shouldReplace = false;
        if (!existing) {
          shouldReplace = true;
        } else {
          const existingUrl = (existing.url || "").toUpperCase();
          const existingIsPrep = existingUrl.includes("/PREPARING") || existingUrl.includes("/ORDER/");
          const existingIsGrab = existingUrl.includes("MERCHANT.GRAB.COM");
          if (!existingIsPrep && isPreparing) {
            shouldReplace = true;
          } else if (!existingIsGrab && isGrab) {
            shouldReplace = true;
          }
        }

        if (shouldReplace) {
          newOpenMap[resolvedStoreId] = {
            tabId: tab.id,
            windowId: tab.windowId,
            storeNumber: resolvedStoreNum,
            containerName: ctxMap[tab.cookieStoreId] || `store_${resolvedStoreNum}`,
            url: tab.url || ""
          };
        }
      }
    }

    currentStoresWindowId = foundStoresWinId;
    if (foundDashboardWinId) {
      currentDashboardWindowId = foundDashboardWinId;
    }
    openStoreTabsMap = newOpenMap;
    if (Object.keys(newOpenMap).length > 0) {
      hasSeenAnyStoreTab = true;
    }

    // Build complete store sync payload
    const syncPayload = {};
    const nowIso = new Date().toISOString();

    const storeIdsToAudit = [];
    if (Array.isArray(knownStoreIds) && knownStoreIds.length > 0) {
      storeIdsToAudit.push(...knownStoreIds);
    } else {
      for (let i = 1; i <= TOTAL_STORES; i++) {
        storeIdsToAudit.push("store_" + String(i).padStart(2, "0"));
      }
    }
    for (const sid of Object.keys(newOpenMap)) {
      if (!storeIdsToAudit.includes(sid)) storeIdsToAudit.push(sid);
    }

    for (const sid of storeIdsToAudit) {
      if (newOpenMap[sid]) {
        // Tab is physically present in the browser - CANNOT BE CLOSED
        const tabInfo = newOpenMap[sid];
        const tabUrl = (tabInfo.url || "").toLowerCase();
        const cached = storeCache[sid] || {};

        let tabStatus = "Logged In (Online)";

        const isLoginPage = /login|auth|challenge|session|signin/i.test(tabUrl) ||
                            tabUrl.includes("weblogin.grab.com") ||
                            tabUrl.includes("accounts.grab.com");

        const isGrabDomain = tabUrl.includes("merchant.grab.com");
        const isNetError = /^about:(neterror|blank|blocked)/i.test(tabUrl);

        if (isNetError) {
          tabStatus = "Disconnected";
        } else if (isLoginPage) {
          tabStatus = "Login Required";
        } else if (isGrabDomain) {
          // Keep active status if previously reported by content script, never inherit Closed
          if (cached.status && cached.status !== "Closed" && cached.status !== "Disconnected") {
            tabStatus = cached.status;
          } else {
            tabStatus = "Logged In (Online)";
          }
        } else {
          tabStatus = "Disconnected";
        }

        if (storeCache[sid]) {
          storeCache[sid].status = tabStatus;
        }

        syncPayload[sid] = {
          store_id: sid,
          store_name: cached.store_name || STORE_NAMES[sid] || "",
          status: tabStatus,
          url: tabInfo.url,
          last_updated: nowIso
        };
      } else {
        // Tab is TRULY MISSING / CLOSED (no tab in this container)
        if (storeCache[sid]) {
          storeCache[sid].status = "Closed";
        }
        syncPayload[sid] = {
          store_id: sid,
          store_name: storeCache[sid] ? storeCache[sid].store_name : (STORE_NAMES[sid] || ""),
          status: "Closed",
          last_updated: nowIso
        };
      }
    }

    // Immediately sync state to Dashboard backend
    await fetch(`${LOCALHOST_BASE}/api/store-sync`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        stores: syncPayload,
        window_open: !!foundStoresWinId,
        open_count: Object.keys(newOpenMap).length
      })
    });

    // Periodic fallback auto-reopen: if any configured store is missing after startup grace period, reopen automatically
    const pastStartupGrace = hasSeenAnyStoreTab || (Date.now() - extensionStartedAt > 10000);
    if (pastStartupGrace && !isRemovingStores && !isRestoringTabs && Array.isArray(knownStoreIds) && knownStoreIds.length > 0) {
      const missingConfigured = knownStoreIds.filter(sid => !newOpenMap[sid] && !intentionallyRemovedIds.has(sid));
      if (missingConfigured.length > 0) {
        scheduleAutoReopen(1500, foundStoresWinId ? "audit_missing_tabs" : "audit_window_closed");
      }
    }

    // Periodic fallback auto-reopen for Dashboard window/tab if closed while Firefox is still running
    const pastDashGrace = hasSeenDashboard || (Date.now() - extensionStartedAt > 10000);
    if (pastDashGrace && !isRestoringDashboard && dashboardTabIds.size === 0) {
      scheduleAutoReopenDashboard(1500, "audit_dashboard_missing");
    }
  } catch (err) {
  } finally {
    isAuditing = false;
  }
}

// Instant 0ms browser tab & window event listeners
browser.tabs.onRemoved.addListener((tabId, removeInfo) => {
  // Check if the Dashboard tab was closed
  if (dashboardTabIds.has(tabId)) {
    dashboardTabIds.delete(tabId);
    if (dashboardTabIds.size === 0) {
      const isWinClosing = !!(removeInfo && removeInfo.isWindowClosing);
      console.log(`[Bridge] Dashboard tab close confirmed (Tab ID ${tabId}, isWindowClosing=${isWinClosing})`);
      scheduleAutoReopenDashboard(isWinClosing ? 1200 : 1000, isWinClosing ? "dashboard_window_closing" : "dashboard_tab_closed", isWinClosing);
    }
  }

  const storeId = tabIdToStoreId[tabId];
  if (storeId) {
    delete tabIdToStoreId[tabId];
    // Ignore tabs intentionally closed via "- Remove Stores"
    if (isRemovingStores || intentionallyRemovedIds.has(storeId)) {
      scheduleAudit(200);
      return;
    }
    // Check if any other tab for this storeId is still open in this container
    const remainingTabs = Object.values(tabIdToStoreId).filter(sid => sid === storeId);
    if (remainingTabs.length === 0) {
      console.log(`[Bridge] Close confirmed for ${storeId} (Tab ID ${tabId})`);
      delete openStoreTabsMap[storeId];
      if (storeCache[storeId]) storeCache[storeId].status = "Closed";

      forwardStoreDataToDashboard({
        store_id: storeId,
        status: "Closed"
      });

      // Automatically reopen closed store tab (use slightly longer resettable debounce if whole window is closing so all tabs restore in 1 window)
      const isWinClosing = !!(removeInfo && removeInfo.isWindowClosing);
      scheduleAutoReopen(isWinClosing ? 1500 : 1000, isWinClosing ? "store_window_closing" : `tab_closed_${storeId}`, isWinClosing);
    }
  }
  scheduleAudit(200);
});

browser.windows.onRemoved.addListener((windowId) => {
  if (windowId === currentDashboardWindowId) {
    console.log("[Bridge] Instant 0ms window close detected for Dashboard Window ID:", windowId);
    currentDashboardWindowId = null;
    dashboardTabIds.clear();
    scheduleAutoReopenDashboard(1200, "dashboard_window_closed", true);
  }
  if (windowId === currentStoresWindowId) {
    console.log("[Bridge] Instant 0ms window close detected for Stores Window ID:", windowId);
    currentStoresWindowId = null;
    openStoreTabsMap = {};
    for (const k of Object.keys(tabIdToStoreId)) delete tabIdToStoreId[k];

    const syncPayload = {};
    const storeIdsToAudit = (Array.isArray(knownStoreIds) && knownStoreIds.length > 0)
      ? knownStoreIds
      : Array.from({ length: TOTAL_STORES }, (_, i) => "store_" + String(i + 1).padStart(2, "0"));

    for (const sid of storeIdsToAudit) {
      if (storeCache[sid]) storeCache[sid].status = "Closed";
      syncPayload[sid] = { store_id: sid, status: "Closed" };
    }

    fetch(`${LOCALHOST_BASE}/api/store-sync`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        stores: syncPayload,
        window_open: false,
        open_count: 0
      })
    }).catch(() => {});

    // Automatically reopen the entire closed store window cleanly in 1 single window
    if (!isRemovingStores) {
      scheduleAutoReopen(1500, "stores_window_closed", true);
    }
  }
  scheduleAudit(300);
});

browser.tabs.onCreated.addListener((tab) => {
  if (tab.cookieStoreId && tab.cookieStoreId !== "firefox-default") {
    browser.tabs.update(tab.id, { muted: true }).catch(() => {});
  }
  scheduleAudit(250);
});

browser.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (tab && tab.cookieStoreId && tab.cookieStoreId !== "firefox-default") {
    if (!tab.mutedInfo || !tab.mutedInfo.muted) {
      browser.tabs.update(tabId, { muted: true }).catch(() => {});
    }
  }
  if (changeInfo.url || changeInfo.status === "complete") {
    scheduleAudit(250);
  }
});

// Periodic fallback audit every 3 seconds (hydrates store list automatically on startup)
setTimeout(() => {
  fetchStoresConfig().finally(() => auditStoreTabs());
}, 1000);
setInterval(async () => {
  if (!Array.isArray(knownStoreIds) || knownStoreIds.length === 0) {
    await fetchStoresConfig();
  }
  await auditStoreTabs();
}, 3000);

// Active round-robin background tab wake-up and order scan (prevents background throttling/sleep)
setInterval(async () => {
  const tabIds = Object.keys(tabIdToStoreId);
  for (const tidStr of tabIds) {
    const tid = parseInt(tidStr, 10);
    if (!isNaN(tid)) {
      browser.tabs.sendMessage(tid, { action: "keep_alive_and_scan" }).catch(() => {});
    }
  }
}, 2000);

// Fetch store configuration from localhost dashboard API
async function fetchStoresConfig() {
  try {
    const resp = await fetch(`${LOCALHOST_BASE}/api/stores`);
    if (resp.ok) {
      const data = await resp.json();
      if (Array.isArray(data) && data.length > 0) {
        TOTAL_STORES = data.length;
        knownStoreIds = data.map(s => s.id);
        for (const s of data) {
          if (s.id && s.grab_id) {
            STORE_GRAB_IDS[s.id] = s.grab_id;
            GRAB_TO_STORE_ID[s.grab_id.toUpperCase()] = s.id;
          }
          if (s.id && s.name) {
            let n = s.name.trim();
            if (!n) { n = s.id.replace("store_", "Store "); }
            // If real detected store name, record as default store and persist
            if (!n.toLowerCase().startsWith("store_") && !n.toLowerCase().startsWith("store ")) {
              STORE_NAMES[s.id] = n;
              try { browser.storage.local.set({ [`default_store_${s.id}`]: n }); } catch (e) {}
            } else if (!STORE_NAMES[s.id]) {
              STORE_NAMES[s.id] = n;
            }
          }
        }
      }
      return data;
    }
  } catch (err) {
    console.warn("[Bridge] Unable to fetch /api/stores from localhost:", err.message);
  }
  return null;
}

// Smart Open / Restore (used by BOTH automatic reopen and manual Restore/Open buttons):
// 1. If entire window is closed: opens 1 single store window with all isolated tabs inside.
// 2. If some tabs are closed (e.g. 5 tabs exited): ONLY opens the missing tabs inside the existing window!
// 3. If all tabs are already open: brings store window to front (for manual clicks).
async function openOrRestoreStoreTabs(options = {}) {
  const isAuto = !!(options && options.isAuto);
  if (isRestoringTabs) return { success: false, message: "Restore in progress" };
  isRestoringTabs = true;
  console.log(`[Bridge] Checking and restoring missing store tabs (auto=${isAuto})...`);

  try {
    await auditStoreTabs();

    const existingContexts = await browser.contextualIdentities.query({});
    const contextMap = {};
    for (const c of existingContexts) {
      contextMap[c.name.toLowerCase()] = c.cookieStoreId;
    }

    const colors = ["blue", "turquoise", "green", "yellow", "orange", "red", "pink", "purple"];
    const icons = ["cart", "food", "briefcase", "gift", "chill", "circle"];

    const backendStores = await fetchStoresConfig();
    const urlMap = {};
    if (Array.isArray(backendStores)) {
      for (const s of backendStores) {
        if (s.id && s.merchant_url) {
          urlMap[s.id] = s.merchant_url;
        }
      }
    }

    const targetList = (Array.isArray(backendStores) && backendStores.length > 0)
      ? backendStores.map((s, idx) => {
          const m = String(s.id || "").match(/\d+/);
          const parsedNum = m ? parseInt(m[0], 10) : (idx + 1);
          return { id: s.id, num: parsedNum, url: s.merchant_url };
        })
      : Array.from({ length: TOTAL_STORES }, (_, i) => ({
          id: `store_${String(i + 1).padStart(2, "0")}`,
          num: i + 1,
          url: getStorePreparingUrl(`store_${String(i + 1).padStart(2, "0")}`)
        }));

    // Identify which stores are missing
    const missingStores = [];
    for (const item of targetList) {
      const storeId = item.id;
      const i = item.num;
      if (isAuto && intentionallyRemovedIds.has(storeId)) continue;
      if (!openStoreTabsMap[storeId]) {
        const containerName = `store_${i}`;
        const nameKey = containerName.toLowerCase();

        let cookieStoreId = contextMap[nameKey] || contextMap[`store ${i}`] || contextMap[`store ${String(i).padStart(2, "0")}`];
        if (!cookieStoreId) {
          const newCtx = await browser.contextualIdentities.create({
            name: containerName,
            color: colors[(i - 1) % colors.length],
            icon: icons[(i - 1) % icons.length]
          });
          cookieStoreId = newCtx.cookieStoreId;
          contextMap[nameKey] = cookieStoreId;
        }

        const url = urlMap[storeId] || item.url || getStorePreparingUrl(storeId);
        missingStores.push({ storeId, storeNumber: i, containerName, cookieStoreId, url });
      }
    }

    console.log(`[Bridge] Total stores missing: ${missingStores.length} of ${TOTAL_STORES}`);

    // Case 1: All stores are already open
    if (missingStores.length === 0) {
      if (!isAuto && currentStoresWindowId) {
        try {
          await browser.windows.update(currentStoresWindowId, { focused: true });
        } catch (e) {}
      }
      return { success: true, restoredCount: 0, message: "All store tabs are already open." };
    }

    let targetWindowId = currentStoresWindowId;
    if (targetWindowId) {
      try {
        await browser.windows.get(targetWindowId);
      } catch (e) {
        targetWindowId = null;
      }
    }

    // Case 2: Store window was closed (0 store tabs present) -> create 1 single store window
    if (!targetWindowId) {
      const first = missingStores[0];
      const newWin = await browser.windows.create({
        url: first.url,
        cookieStoreId: first.cookieStoreId,
        focused: true
      });
      targetWindowId = newWin.id;
      currentStoresWindowId = newWin.id;

      // Ensure the 1st tab in the newly recreated window is also muted
      if (newWin && newWin.tabs && newWin.tabs[0] && newWin.tabs[0].id) {
        browser.tabs.update(newWin.tabs[0].id, { muted: true }).catch(() => {});
      }

      // Add remaining missing stores to this new window
      for (let j = 1; j < missingStores.length; j++) {
        const item = missingStores[j];
        const newTab = await browser.tabs.create({
          windowId: targetWindowId,
          url: item.url,
          cookieStoreId: item.cookieStoreId,
          active: false
        });
        if (newTab && newTab.id) {
          browser.tabs.update(newTab.id, { muted: true }).catch(() => {});
        }
      }
    } else {
      // Case 3: Store window exists, but some tabs were exited or removed!
      // ONLY open the missing tabs inside the existing store window!
      for (const item of missingStores) {
        const newTab = await browser.tabs.create({
          windowId: targetWindowId,
          url: item.url,
          cookieStoreId: item.cookieStoreId,
          active: false
        });
        if (newTab && newTab.id) {
          browser.tabs.update(newTab.id, { muted: true }).catch(() => {});
        }
      }
      if (!isAuto) {
        try {
          await browser.windows.update(targetWindowId, { focused: true });
        } catch (e) {}
      }
    }

    // Immediate audit after restoring
    setTimeout(auditStoreTabs, 500);

    return { success: true, restoredCount: missingStores.length, windowId: targetWindowId };
  } finally {
    isRestoringTabs = false;
  }
}

// Switch directly to a store's tab and bring the store window to the front.
// If the tab was closed, reopens it directly to its Grab store preparing URL.
// If forceReload is true or the tab is disconnected/not on preparing, reloads the preparing URL.
async function switchToStoreTab(storeId, storeNumber, forceReload = false) {
  let targetNum = null;
  if (storeNumber) {
    targetNum = parseInt(storeNumber, 10);
  } else if (storeId) {
    const match = String(storeId).match(/\d+/);
    if (match) targetNum = parseInt(match[0], 10);
  }
  if (!targetNum || targetNum < 1 || targetNum > TOTAL_STORES) {
    return { success: false, error: "Invalid store identifier" };
  }

  const paddedNum = String(targetNum).padStart(2, "0");
  const targetId = `store_${paddedNum}`;
  const targetGrabId = (STORE_GRAB_IDS[targetId] || "").toUpperCase();

  let targetUrl = getStorePreparingUrl(targetId);
  const backendStores = await fetchStoresConfig();
  if (Array.isArray(backendStores)) {
    const found = backendStores.find(s => s.id === targetId);
    if (found && found.merchant_url) targetUrl = found.merchant_url;
  }

  console.log(`[Bridge] switchToStoreTab requested for ${targetId} (Store #${targetNum}, Grab ID: ${targetGrabId}, forceReload: ${forceReload})`);

  try {
    // Query ALL live tabs and contexts in Firefox directly right now
    const [tabs, contexts] = await Promise.all([
      browser.tabs.query({}),
      browser.contextualIdentities.query({}).catch(() => [])
    ]);

    const ctxMap = {};
    for (const c of contexts) {
      if (c && c.cookieStoreId) ctxMap[c.cookieStoreId] = c.name;
    }

    let targetTab = null;

    // 1. Priority 1: Direct match by Grab ID in tab.url (100% deterministic)
    if (targetGrabId) {
      for (const tab of tabs) {
        if (!tab.cookieStoreId || tab.cookieStoreId === "firefox-default") continue;
        const u = (tab.url || "").toUpperCase();
        if (u.includes(targetGrabId)) {
          targetTab = tab;
          console.log(`[Bridge] Found ${targetId} by URL Grab ID match (Tab ID ${tab.id}, index ${tab.index})`);
          break;
        }
      }
    }

    // 2. Priority 2: Direct match by container ID or container name
    if (!targetTab) {
      const expectedCid = `firefox-container-${5 + targetNum}`;
      for (const tab of tabs) {
        if (!tab.cookieStoreId || tab.cookieStoreId === "firefox-default") continue;
        if (tab.cookieStoreId === expectedCid) {
          targetTab = tab;
          console.log(`[Bridge] Found ${targetId} by expected container ID ${expectedCid} (Tab ID ${tab.id}, index ${tab.index})`);
          break;
        }
        const cName = ctxMap[tab.cookieStoreId];
        if (cName) {
          const m = cName.match(/(?:store[_\s]*)(\d+)/i);
          if (m && parseInt(m[1], 10) === targetNum) {
            targetTab = tab;
            console.log(`[Bridge] Found ${targetId} by container name ${cName} (Tab ID ${tab.id}, index ${tab.index})`);
            break;
          }
        }
      }
    }

    // 3. Priority 3: Match from openStoreTabsMap cache if previously audited
    if (!targetTab && openStoreTabsMap[targetId]) {
      const cachedTabId = openStoreTabsMap[targetId].tabId;
      targetTab = tabs.find(t => t.id === cachedTabId) || null;
      if (targetTab) {
        console.log(`[Bridge] Found ${targetId} from openStoreTabsMap cache (Tab ID ${targetTab.id})`);
      }
    }

    // Case A: Tab is currently open in Firefox
    if (targetTab) {
      // 1. Pure instant tab switch: activate the tab and focus the window.
      await browser.tabs.update(targetTab.id, { active: true });
      await browser.windows.update(targetTab.windowId, { focused: true });

      // Only reload/navigate if forceReload is explicitly true (e.g. clicking Reconnect button)
      // When clicking Switch, forceReload is false: pure 0ms instant tab focus, NO REFRESH, NO URL CHANGE
      const needsNavigation = !!forceReload;
      if (needsNavigation) {
        console.log(`[Bridge] Reconnecting ${targetId} tab to preparing URL: ${targetUrl}`);
        await browser.tabs.update(targetTab.id, { url: targetUrl });
      } else {
        console.log(`[Bridge] Pure instant switch to ${targetId} (Tab ID ${targetTab.id}) - NO URL CHANGE, NO REFRESH`);
      }

      // Update tracking maps
      openStoreTabsMap[targetId] = {
        tabId: targetTab.id,
        windowId: targetTab.windowId,
        storeNumber: targetNum,
        containerName: ctxMap[targetTab.cookieStoreId] || `store_${targetNum}`,
        url: needsNavigation ? targetUrl : (targetTab.url || targetUrl)
      };
      tabIdToStoreId[targetTab.id] = targetId;
      currentStoresWindowId = targetTab.windowId;

      setTimeout(auditStoreTabs, 400);
      return { success: true, tabId: targetTab.id, windowId: targetTab.windowId };
    }

    // Case B: Tab was closed or not found -> Reopen it inside the stores window
    console.log(`[Bridge] Tab for ${targetId} is missing or closed. Reopening...`);

    let cookieStoreId = null;
    const expectedCid = `firefox-container-${5 + targetNum}`;
    for (const c of contexts) {
      if (c && c.cookieStoreId === expectedCid) {
        cookieStoreId = c.cookieStoreId;
        break;
      }
      const m = (c && c.name ? c.name : "").match(/(?:store[_\s]*)(\d+)/i);
      if (m && parseInt(m[1], 10) === targetNum) {
        cookieStoreId = c.cookieStoreId;
        break;
      }
    }

    if (!cookieStoreId) {
      const colors = ["blue", "turquoise", "green", "yellow", "orange", "red", "pink", "purple"];
      const icons = ["cart", "food", "briefcase", "gift", "chill", "circle"];
      const newCtx = await browser.contextualIdentities.create({
        name: `store_${targetNum}`,
        color: colors[(targetNum - 1) % colors.length],
        icon: icons[(targetNum - 1) % icons.length]
      });
      cookieStoreId = newCtx.cookieStoreId;
    }

    let winId = currentStoresWindowId;
    if (winId) {
      try {
        await browser.windows.get(winId);
      } catch (e) {
        winId = null;
      }
    }

    if (!winId) {
      for (const tab of tabs) {
        if (tab.cookieStoreId && tab.cookieStoreId !== "firefox-default") {
          winId = tab.windowId;
          break;
        }
      }
    }

    if (winId && cookieStoreId) {
      const newTab = await browser.tabs.create({
        windowId: winId,
        url: targetUrl,
        cookieStoreId: cookieStoreId,
        active: true
      });
      if (newTab && newTab.id) {
        browser.tabs.update(newTab.id, { muted: true }).catch(() => {});
      }
      await browser.windows.update(winId, { focused: true });
      currentStoresWindowId = winId;
      setTimeout(auditStoreTabs, 500);
      return { success: true, tabId: newTab.id, windowId: winId, reopened: true };
    } else if (cookieStoreId) {
      const newWin = await browser.windows.create({
        url: targetUrl,
        cookieStoreId: cookieStoreId,
        focused: true
      });
      if (newWin && newWin.tabs && newWin.tabs[0]) {
        browser.tabs.update(newWin.tabs[0].id, { muted: true }).catch(() => {});
      }
      currentStoresWindowId = newWin.id;
      setTimeout(auditStoreTabs, 500);
      return { success: true, tabId: newWin.tabs[0].id, windowId: newWin.id, reopened: true };
    }
  } catch (err) {
    console.warn("[Bridge] Error switching/reopening tab:", err);
  }
  return { success: false, error: "Store tab could not be opened" };
}

// Periodic polling fallback for focus switch and restore requests initiated from dashboard
async function pollFocusRequests() {
  try {
    const resp = await fetch(`${LOCALHOST_BASE}/api/stores/focus-request`);
    if (resp.ok) {
      const data = await resp.json();
      if (data) {
        if (data.action_data) {
          if (data.action_data.action === "ADD_STORES") {
            await addStoreTabs(data.action_data.count);
          } else if (data.action_data.action === "REMOVE_STORES") {
            await removeStoreTabs(data.action_data.store_ids);
          } else if (data.action_data.action === "AUTO_RELOGIN_STORES") {
            await autoReloginStores(data.action_data.store_ids);
          }
        }
        if (data.store_id) {
          lastProcessedFocusId = data.store_id;
          if (data.store_id === "RESTORE_ALL" || data.store_id === "OPEN_ALL") {
            await openOrRestoreStoreTabs();
          } else {
            await switchToStoreTab(data.store_id, null, data.force_reload);
          }
        }
      }
    }
  } catch (err) {}
}

// Add N store tabs to the existing browser session without restarting or resetting
async function addStoreTabs(count) {
  console.log(`[Bridge] Adding ${count} store tab(s) without restart...`);
  const backendStores = await fetchStoresConfig();
  if (!Array.isArray(backendStores) || backendStores.length === 0) {
    return { success: false, error: "Unable to retrieve updated stores list" };
  }

  TOTAL_STORES = backendStores.length;
  knownStoreIds = backendStores.map(s => s.id);
  for (const sid of knownStoreIds) intentionallyRemovedIds.delete(sid);

  let winId = currentStoresWindowId;
  const allTabs = await browser.tabs.query({});
  if (winId) {
    try { await browser.windows.get(winId); } catch (e) { winId = null; }
  }
  if (!winId) {
    for (const t of allTabs) {
      if (t.cookieStoreId && t.cookieStoreId !== "firefox-default") {
        winId = t.windowId;
        currentStoresWindowId = winId;
        break;
      }
    }
  }

  const [liveTabs, contexts] = await Promise.all([
    winId ? browser.tabs.query({ windowId: winId }) : Promise.resolve([]),
    browser.contextualIdentities.query({}).catch(() => [])
  ]);

  const colors = ["blue", "turquoise", "green", "yellow", "orange", "red", "pink", "purple"];
  const icons = ["cart", "food", "briefcase", "gift", "chill", "circle"];
  const addedIds = [];

  for (const s of backendStores) {
    const m = String(s.id).match(/\d+/);
    const num = m ? parseInt(m[0], 10) : 1;
    const expectedCid = `firefox-container-${5 + num}`;

    let ctx = contexts.find(c => c && (c.name === `store_${num}` || c.name === s.id || c.cookieStoreId === expectedCid));
    if (!ctx) {
      try {
        ctx = await browser.contextualIdentities.create({
          name: `store_${num}`,
          color: colors[(num - 1) % colors.length],
          icon: icons[(num - 1) % icons.length]
        });
      } catch (err) {
        console.warn(`[Bridge] Error creating container identity for ${s.id}:`, err);
      }
    }

    const cid = ctx ? ctx.cookieStoreId : expectedCid;
    const exists = liveTabs.some(t => t.cookieStoreId === cid);

    if (!exists && winId) {
      const targetUrl = s.merchant_url || `https://weblogin.grab.com/merchant/login?service_id=MEXUSERS&redirect=${encodeURIComponent("https://merchant.grab.com/portal")}`;
      try {
        const newTab = await browser.tabs.create({
          windowId: winId,
          url: targetUrl,
          cookieStoreId: cid,
          active: false
        });
        if (newTab && newTab.id) {
          browser.tabs.update(newTab.id, { muted: true }).catch(() => {});
          openStoreTabsMap[s.id] = {
            tabId: newTab.id,
            windowId: winId,
            storeNumber: num,
            containerName: `store_${num}`,
            url: targetUrl
          };
          tabIdToStoreId[newTab.id] = s.id;
          addedIds.push(s.id);
          console.log(`[Bridge] Opened new store tab: ${s.id} (Tab ID ${newTab.id})`);
        }
      } catch (err) {
        console.warn(`[Bridge] Error creating new tab for ${s.id}:`, err);
      }
    }
  }

  setTimeout(auditStoreTabs, 500);
  return { success: true, addedStores: addedIds, totalStores: TOTAL_STORES };
}

// Remove store tabs from existing browser session without restarting or resetting
async function removeStoreTabs(storeIds) {
  if (!Array.isArray(storeIds) || storeIds.length === 0) return { success: false };
  console.log(`[Bridge] Removing store tabs without restart:`, storeIds);

  // Mark as intentionally removed BEFORE closing tabs so auto-reopen never resurrects them
  isRemovingStores = true;
  if (autoReopenTimer) {
    clearTimeout(autoReopenTimer);
    autoReopenTimer = null;
  }
  for (const sid of storeIds) {
    intentionallyRemovedIds.add(sid);
  }
  knownStoreIds = knownStoreIds.filter(sid => !intentionallyRemovedIds.has(sid));

  try {
    const [tabs, contexts] = await Promise.all([
      browser.tabs.query({}),
      browser.contextualIdentities.query({}).catch(() => [])
    ]);

    const removedIds = [];

    for (const storeId of storeIds) {
      const m = String(storeId).match(/\d+/);
      const num = m ? parseInt(m[0], 10) : 0;
      const expectedCid = `firefox-container-${5 + num}`;

      let tabToClose = null;
      if (openStoreTabsMap[storeId] && openStoreTabsMap[storeId].tabId) {
        tabToClose = tabs.find(t => t.id === openStoreTabsMap[storeId].tabId);
      }
      if (!tabToClose && num > 0) {
        tabToClose = tabs.find(t => {
          if (!t.cookieStoreId || t.cookieStoreId === "firefox-default") return false;
          if (t.cookieStoreId === expectedCid) return true;
          const c = contexts.find(ctx => ctx.cookieStoreId === t.cookieStoreId);
          return c && (c.name === `store_${num}` || c.name === storeId);
        });
      }

      if (tabToClose) {
        try {
          await browser.tabs.remove(tabToClose.id);
          console.log(`[Bridge] Closed tab for removed store: ${storeId} (Tab ID ${tabToClose.id})`);
          removedIds.push(storeId);
        } catch (err) {
          console.warn(`[Bridge] Error closing tab for ${storeId}:`, err);
        }
      }

      const ctx = contexts.find(c => c && (c.name === `store_${num}` || c.name === storeId || c.cookieStoreId === expectedCid));
      if (ctx && ctx.cookieStoreId) {
        try {
          await browser.contextualIdentities.remove(ctx.cookieStoreId);
          console.log(`[Bridge] Removed container context for: ${storeId}`);
        } catch (err) {
          console.warn(`[Bridge] Error removing container for ${storeId}:`, err);
        }
      }

      delete openStoreTabsMap[storeId];
      delete storeCache[storeId];
      delete STORE_NAMES[storeId];
      delete STORE_GRAB_IDS[storeId];
      if (tabToClose) {
        delete tabIdToStoreId[tabToClose.id];
      }
    }

    await fetchStoresConfig();
    setTimeout(auditStoreTabs, 500);
    return { success: true, removedStores: removedIds };
  } finally {
    isRemovingStores = false;
  }
}

function logToBackend(message, level = "info") {
  fetch(`${LOCALHOST_BASE}/api/extension/log`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, level })
  }).catch(() => {});
}

const INJECTED_RELOGIN_SCRIPT = `
(function() {
  function log(msg) {
    try {
      console.log('[Auto-Relogin Injected] ' + msg);
    } catch (e) {}
  }

  function triggerClick(el) {
    if (!el) return false;
    try {
      el.removeAttribute('disabled');
      el.disabled = false;
      el.setAttribute('aria-disabled', 'false');
    } catch (e) {}

    try { el.scrollIntoView({ behavior: 'instant', block: 'center' }); } catch (e) {}
    try { el.focus(); } catch (e) {}

    // 1. Direct React fiber onClick trigger (bypasses synthetic event delegation blockers)
    let reactClicked = false;
    try {
      for (const k in el) {
        if (k.startsWith('__reactProps$') || k.startsWith('__reactEventHandlers$')) {
          const props = el[k];
          if (props && typeof props.onClick === 'function') {
            props.onClick({
              preventDefault: () => {},
              stopPropagation: () => {},
              target: el,
              currentTarget: el,
              bubbles: true
            });
            reactClicked = true;
            log('Triggered React fiber onClick on ' + el.tagName);
            break;
          }
        }
      }
    } catch (e) {}

    // 2. Standard PointerEvent and MouseEvent sequence with realistic coordinates
    try {
      const rect = el.getBoundingClientRect();
      const x = rect.left + rect.width / 2;
      const y = rect.top + rect.height / 2;
      const opts = {
        bubbles: true,
        cancelable: true,
        composed: true,
        view: window,
        clientX: x,
        clientY: y,
        button: 0,
        buttons: 1
      };
      if (typeof PointerEvent === 'function') {
        el.dispatchEvent(new PointerEvent('pointerdown', { ...opts, pointerId: 1, pointerType: 'mouse', isPrimary: true }));
      }
      el.dispatchEvent(new MouseEvent('mousedown', opts));
      if (typeof PointerEvent === 'function') {
        el.dispatchEvent(new PointerEvent('pointerup', { ...opts, buttons: 0, pointerId: 1, pointerType: 'mouse', isPrimary: true }));
      }
      el.dispatchEvent(new MouseEvent('mouseup', { ...opts, buttons: 0 }));
    } catch (e) {}

    // 3. Native DOM .click()
    try {
      el.click();
    } catch (e) {}

    // 4. Also trigger child span if present
    try {
      const span = el.querySelector('span');
      if (span) {
        try { span.click(); } catch (e) {}
        for (const k in span) {
          if (k.startsWith('__reactProps$') || k.startsWith('__reactEventHandlers$')) {
            const spProps = span[k];
            if (spProps && typeof spProps.onClick === 'function') {
              spProps.onClick({ preventDefault: () => {}, stopPropagation: () => {}, target: span, currentTarget: span, bubbles: true });
            }
          }
        }
      }
    } catch (e) {}

    return true;
  }

  function findContinueButton() {
    // Priority 1: Exact class from Grab Merchant Saved Accounts: styles__button___3QqYh
    const exactClassBtn = document.querySelector('button.styles__button___3QqYh, button[class*="styles__button"]');
    if (exactClassBtn) return exactClassBtn;

    // Priority 2: Grab DUI primary button (dui-btn-primary)
    const duiBtns = Array.from(document.querySelectorAll('button.dui-btn-primary, button.dui-btn-round, [class*="dui-btn-primary"]'));
    for (const b of duiBtns) {
      const txt = (b.textContent || b.innerText || "").trim().toLowerCase();
      if (!txt.includes("another") && !txt.includes("remove") && !txt.includes("help") && !txt.includes("terms") && !txt.includes("privacy")) {
        return b;
      }
    }

    // Priority 3: Button containing "Continue" text
    const allButtons = Array.from(document.querySelectorAll('button, [role="button"], a.dui-btn'));
    for (const b of allButtons) {
      const txt = (b.textContent || b.innerText || "").trim().toLowerCase();
      if (txt === "continue" || txt.startsWith("continue") || (txt.includes("continue") && !txt.includes("another") && !txt.includes("remove"))) {
        return b;
      }
    }

    // Priority 4: Span containing "Continue" -> parent button
    const spans = Array.from(document.querySelectorAll('span, p, div'));
    for (const s of spans) {
      const txt = (s.textContent || "").trim().toLowerCase();
      if (txt === "continue") {
        return s.closest('button, [role="button"], a') || s;
      }
    }

    // Priority 5: XPath search
    try {
      const xp = document.evaluate("//button[contains(translate(., 'CONTINUE', 'continue'), 'continue')]", document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
      if (xp && xp.singleNodeValue) return xp.singleNodeValue;
    } catch (e) {}

    return null;
  }

  function tryAutoAction() {
    // Check 1: Password screen
    const pwd = document.querySelector('input[type="password"]');
    if (pwd) {
      try {
        const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
        if (desc && desc.set) { desc.set.call(pwd, ""); } else { pwd.value = ""; }
        pwd.dispatchEvent(new Event("input", { bubbles: true }));
        pwd.dispatchEvent(new Event("change", { bubbles: true }));
      } catch (e) {}

      // Find password submit button
      const submitBtn = pwd.closest('form')?.querySelector('button[type="submit"], button') || 
                        document.querySelector('button[type="submit"], button.ant-btn-primary, button.dui-btn-primary, button');
      if (submitBtn) {
        setTimeout(() => triggerClick(submitBtn), 150);
      } else {
        pwd.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', keyCode: 13, code: 'Enter', which: 13, bubbles: true }));
      }
      log('Submitted password screen');
      return true;
    }

    // Check 2: Saved Accounts Continue button
    const continueBtn = findContinueButton();
    if (continueBtn) {
      log('Found Continue button (' + continueBtn.className + '). Clicking now...');
      triggerClick(continueBtn);
      return true;
    }

    return false;
  }

  if (!tryAutoAction()) {
    let attempts = 0;
    const interval = setInterval(() => {
      attempts++;
      if (tryAutoAction() || attempts >= 20) clearInterval(interval);
    }, 250);
  }
})();
`;

// Automatically re-login all stores needing login without requiring operator manual tab switching
async function autoReloginStores(targetStoreIds = null) {
  logToBackend(`Auto re-login triggered. Target store IDs: ${targetStoreIds ? JSON.stringify(targetStoreIds) : 'ALL'}`);

  // Broadly signal all store tabs via extension storage
  try {
    if (browser.storage && browser.storage.local) {
      await browser.storage.local.set({
        auto_relogin_active_until: Date.now() + 30000,
        trigger_ts: Date.now()
      });
    }
  } catch (e) {}

  await auditStoreTabs();

  const [tabs, contexts, windows] = await Promise.all([
    browser.tabs.query({}),
    browser.contextualIdentities.query({}).catch(() => []),
    browser.windows.getAll().catch(() => [])
  ]);

  const ctxMap = {};
  for (const c of contexts) {
    if (c && c.cookieStoreId) ctxMap[c.cookieStoreId] = c.name;
  }

  // Identify Dashboard Window and Stores Window
  let dashboardWinId = null;
  let storesWinId = currentStoresWindowId;

  for (const tab of tabs) {
    const tabUrl = (tab.url || "").toLowerCase();
    if (tabUrl.includes("127.0.0.1:8767") || tabUrl.includes("localhost:8767")) {
      dashboardWinId = tab.windowId;
    }
    if (!storesWinId && tab.cookieStoreId && tab.cookieStoreId !== "firefox-default") {
      storesWinId = tab.windowId;
    }
  }

  const candidateTabs = [];
  const processedTabIds = new Set();

  for (const tab of tabs) {
    if (!tab.cookieStoreId || tab.cookieStoreId === "firefox-default") continue;

    let sid = tabIdToStoreId[tab.id];
    let storeNum = null;

    if (!sid) {
      const cName = ctxMap[tab.cookieStoreId];
      if (cName) {
        const m = cName.match(/(?:store[_\s]*)(\d+)/i);
        if (m) {
          storeNum = parseInt(m[1], 10);
          sid = "store_" + String(storeNum).padStart(2, "0");
        }
      }
    }
    if (!sid && tab.cookieStoreId.startsWith("firefox-container-")) {
      const cidNum = parseInt(tab.cookieStoreId.replace("firefox-container-", ""), 10);
      if (cidNum >= 6) {
        storeNum = cidNum - 5;
        sid = "store_" + String(storeNum).padStart(2, "0");
      }
    }

    if (!sid) continue;

    const tabUrl = (tab.url || "").toLowerCase();
    const isLoginPage = tabUrl.includes("weblogin.grab.com") || tabUrl.includes("accounts.grab.com") || tabUrl.includes("/login") || tabUrl.includes("/challenge");
    const isPreparing = tabUrl.includes("/order/") && tabUrl.includes("/preparing");

    if (targetStoreIds && Array.isArray(targetStoreIds) && targetStoreIds.length > 0) {
      const normSid = sid.toLowerCase();
      const sidNum = String(parseInt(sid.replace("store_", ""), 10));
      const isTarget = targetStoreIds.some(t => {
        const tLower = String(t).toLowerCase();
        const tNum = String(parseInt(tLower.replace("store_", ""), 10));
        return tLower === normSid || tNum === sidNum;
      });
      if (!isTarget && !isLoginPage) continue;
    } else {
      if (isPreparing && storeCache[sid] && storeCache[sid].status === "Logged In (Online)") continue;
    }

    if (!processedTabIds.has(tab.id)) {
      processedTabIds.add(tab.id);
      candidateTabs.push({
        storeId: sid,
        storeNumber: storeNum,
        tabId: tab.id,
        windowId: tab.windowId,
        cookieStoreId: tab.cookieStoreId,
        url: tab.url || "",
        isLoginPage: isLoginPage
      });
      if (!storesWinId) storesWinId = tab.windowId;
    }
  }

  logToBackend(`Auto re-login found ${candidateTabs.length} candidate tab(s) to process.`);
  if (candidateTabs.length === 0) {
    return { success: true, count: 0 };
  }

  // Sort candidate tabs by store number so they cycle systematically
  candidateTabs.sort((a, b) => (a.storeNumber || 0) - (b.storeNumber || 0));

  // Step 1: Temporarily focus Stores Window so Firefox allocates full execution priority & user-gesture allowance
  if (storesWinId) {
    try {
      await browser.windows.update(storesWinId, { focused: true });
    } catch (e) {}
  }

  const savedAccountsUrl = `https://weblogin.grab.com/merchant/saved-accounts?service_id=MEXUSERS&redirect=${encodeURIComponent("https://merchant.grab.com/portal")}`;

  // Step 2: Process each store tab sequentially per operator workflow:
  // Go to store tab (display it to screen) -> wait 5 seconds for tab to load -> execute clicking Continue -> if more stores need login, repeat
  for (let i = 0; i < candidateTabs.length; i++) {
    const item = candidateTabs[i];
    logToBackend(`[Re-login] Displaying ${item.storeId} on screen (${i + 1} of ${candidateTabs.length})...`);

    try {
      // 1. Switch to tab and bring window to front so it displays on screen
      await browser.tabs.update(item.tabId, { active: true });
      if (storesWinId) {
        await browser.windows.update(storesWinId, { focused: true }).catch(() => {});
      }

      // 2. Wait 5 seconds for the store tab to finish loading
      logToBackend(`[Re-login] Waiting 5 seconds for ${item.storeId} to load...`);
      await new Promise(resolve => setTimeout(resolve, 5000));

      // 3. Inspect tab URL and execute clicking Continue
      const tInfo = await browser.tabs.get(item.tabId).catch(() => null);
      const curUrl = (tInfo && tInfo.url ? tInfo.url : item.url).toLowerCase();
      const onLogin = curUrl.includes("weblogin.grab.com") || curUrl.includes("accounts.grab.com") || curUrl.includes("/login") || curUrl.includes("/challenge");

      if (onLogin) {
        logToBackend(`[Re-login] Executing Continue click for ${item.storeId}...`);
        await browser.tabs.executeScript(item.tabId, { code: INJECTED_RELOGIN_SCRIPT, allFrames: true }).catch((err) => {
          logToBackend(`[Re-login] executeScript error for ${item.storeId}: ${err.message}`, "warning");
        });
        browser.tabs.sendMessage(item.tabId, { action: "perform_auto_relogin" }).catch(() => {});
      } else {
        logToBackend(`[Re-login] Navigating ${item.storeId} to saved-accounts...`);
        await browser.tabs.update(item.tabId, { url: savedAccountsUrl });
        await new Promise(resolve => setTimeout(resolve, 5000));
        await browser.tabs.executeScript(item.tabId, { code: INJECTED_RELOGIN_SCRIPT, allFrames: true }).catch((err) => {
          logToBackend(`[Re-login] executeScript error for ${item.storeId}: ${err.message}`, "warning");
        });
        browser.tabs.sendMessage(item.tabId, { action: "perform_auto_relogin" }).catch(() => {});
      }

      // 4. Pause 2.5 seconds to allow click reaction / password challenge navigation
      await new Promise(resolve => setTimeout(resolve, 2500));

      // Check if transitioned to password screen and autofill if needed
      const checkInfo = await browser.tabs.get(item.tabId).catch(() => null);
      const afterUrl = (checkInfo && checkInfo.url ? checkInfo.url : "").toLowerCase();
      if (afterUrl.includes("/challenge/") || afterUrl.includes("/password") || afterUrl.includes("/login")) {
        logToBackend(`[Re-login] Password challenge detected for ${item.storeId}. Submitting...`);
        await browser.tabs.executeScript(item.tabId, { code: INJECTED_RELOGIN_SCRIPT, allFrames: true }).catch(() => {});
        browser.tabs.sendMessage(item.tabId, { action: "perform_auto_relogin" }).catch(() => {});
        await new Promise(resolve => setTimeout(resolve, 2000));
      }
    } catch (err) {
      logToBackend(`Error during re-login for ${item.storeId}: ${err.message}`, "warning");
    }
  }

  // Step 3: Finish cycle and return focus to Dashboard window
  await auditStoreTabs();
  if (dashboardWinId) {
    try {
      await browser.windows.update(dashboardWinId, { focused: true });
    } catch (e) {}
  }

  scheduleAudit(500);
  scheduleAudit(2000);
  scheduleAudit(5000);

  return { success: true, count: candidateTabs.length };
}

setInterval(pollFocusRequests, 400);

// Runtime message listener
browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.action === "auto_relogin_stores") {
    autoReloginStores(message.storeIds).then(res => {
      sendResponse(res);
    });
    return true;
  }
  if (message.action === "get_container_info") {
    getStoreIdFromTab(sender.tab).then(async (info) => {
      if (info && info.storeId) {
        let defName = STORE_NAMES[info.storeId];
        if (!defName || defName.toLowerCase().startsWith("store_") || defName.toLowerCase().startsWith("store ")) {
          try {
            const saved = await browser.storage.local.get(`default_store_${info.storeId}`);
            if (saved && saved[`default_store_${info.storeId}`]) {
              defName = saved[`default_store_${info.storeId}`];
              STORE_NAMES[info.storeId] = defName;
            }
          } catch (e) {}
        }
        info.configuredName = defName || (info.storeNumber ? `Store ${String(info.storeNumber).padStart(2, "0")}` : (info.storeId || "Store"));
      }
      sendResponse(info || { storeId: null });
    });
    return true;
  }

  if (message.action === "open_35_stores" || message.action === "restore_missing_stores") {
    openOrRestoreStoreTabs().then(res => {
      sendResponse(res);
    });
    return true;
  }

  if (message.action === "switch_to_store_tab") {
    switchToStoreTab(message.storeId, message.storeNumber, message.forceReload).then(res => {
      sendResponse(res);
    });
    return true;
  }

  if (message.action === "add_stores") {
    addStoreTabs(message.count).then(res => {
      sendResponse(res);
    });
    return true;
  }

  if (message.action === "remove_stores") {
    removeStoreTabs(message.storeIds).then(res => {
      sendResponse(res);
    });
    return true;
  }

  if (message.action === "store_data_update") {
    if (sender && sender.tab && sender.tab.id && message.store_id) {
      openStoreTabsMap[message.store_id] = {
        tabId: sender.tab.id,
        windowId: sender.tab.windowId,
        storeNumber: message.store_number,
        containerName: `store_${message.store_number}`,
        url: sender.tab.url || message.url || ""
      };
      tabIdToStoreId[sender.tab.id] = message.store_id;
      currentStoresWindowId = sender.tab.windowId;
    }

    let cleanStoreName = (message.store_name || "").trim();
    const isAuth = message.status && (
      message.status.toLowerCase().includes("online") || 
      message.status.toLowerCase().includes("active") || 
      message.status.toLowerCase().includes("authenticated")
    );
    const isGeneric = !cleanStoreName || cleanStoreName.toLowerCase().startsWith("store_") || cleanStoreName.toLowerCase().startsWith("store ");
    const isBanned = cleanStoreName && /^(loading|please wait|portal|merchant|undefined|null|order|preparing)$/i.test(cleanStoreName);

    if (isAuth && cleanStoreName && !isGeneric && !isBanned) {
      STORE_NAMES[message.store_id] = cleanStoreName;
      try {
        browser.storage.local.set({ [`default_store_${message.store_id}`]: cleanStoreName });
      } catch (e) {}
    } else {
      cleanStoreName = STORE_NAMES[message.store_id] || (message.store_number ? `Store ${String(message.store_number).padStart(2, "0")}` : (message.store_id || "Store"));
    }

    storeCache[message.store_id] = {
      store_id: message.store_id,
      store_number: message.store_number,
      store_name: cleanStoreName,
      status: message.status || "Connected",
      last_updated: new Date().toISOString()
    };

    forwardStoreDataToDashboard({
      store_id: message.store_id,
      store_number: message.store_number,
      store_name: cleanStoreName,
      status: message.status,
      grab_id: message.grab_id,
      merchant_url: message.merchant_url
    });

    sendResponse({ success: true, count: Object.keys(storeCache).length });
    return true;
  }

  if (message.action === "order_detected") {
    const orderStoreName = (message.store_name || STORE_NAMES[message.store_id] || (message.store_number ? `Store ${String(message.store_number).padStart(2, "0")}` : (message.store_id || "Store"))).trim();
    fetch(`${LOCALHOST_BASE}/api/orders/report`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        store_id: message.store_id,
        store_number: message.store_number,
        store_name: orderStoreName,
        order_reference: message.order_reference,
        order_status: message.order_status || "incoming",
        source: message.source || "",
        summary: message.summary || "Reported by Grab Store Bridge Extension"
      })
    }).then(res => {
      sendResponse({ success: res.ok });
    }).catch(err => {
      console.warn("[Bridge] Error reporting order to backend:", err);
      sendResponse({ success: false });
    });
    return true;
  }

  if (message.action === "sync_active_orders") {
    const syncStoreName = (message.store_name || STORE_NAMES[message.store_id] || (message.store_number ? `Store ${String(message.store_number).padStart(2, "0")}` : (message.store_id || "Store"))).trim();
    fetch(`${LOCALHOST_BASE}/api/orders/sync-active`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        store_id: message.store_id,
        store_number: message.store_number,
        store_name: syncStoreName,
        active_orders: message.active_orders || []
      })
    }).then(res => {
      sendResponse({ success: res.ok });
    }).catch(err => {
      sendResponse({ success: false });
    });
    return true;
  }

  if (message.action === "GET_ALL_STORES") {
    sendResponse({ stores: storeCache, open_tabs: openStoreTabsMap });
    return true;
  }
});

console.log("[Bridge] Centralized Grab Store Bridge background worker ready with real-time tab tracking.");
