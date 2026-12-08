(function() {
  if (window.__GRAB_STORE_BRIDGE_LOADED__) return;
  window.__GRAB_STORE_BRIDGE_LOADED__ = true;

  const DEFAULT_PASSWORD = ""; // Set locally per deployment. Never commit real credentials.

  // Dynamic Store Account and Grab ID maps (populated when stores are configured or detected)
  const STORE_ACCOUNTS = {};
  const STORE_GRAB_IDS = {};

  let currentStoreId = null;
  let currentStoreNumber = null;
  let currentContainerName = "";
  let configuredStoreName = "";
  let lastReportedName = "";
  let lastReportedStatus = "";
  let lastHeartbeatTime = 0;
  let lastActiveSyncTime = 0;
  const confirmedOrders = new Set();
  const networkRecentlySeen = new Map();
  let statusBadge = null;
  let orderObserver = null;

  // LocalStorage ready

  // Inject Page-World Keep-Alive and Network Interceptor into the page execution context
  function injectPageWorldKeepAlive() {
    try {
      const code = `
      (function() {
        if (window.__GRAB_KEEP_ALIVE_INSTALLED__) return;
        window.__GRAB_KEEP_ALIVE_INSTALLED__ = true;

        

        // 0. Silence all audio / ringtone output in store tabs (avoids double ringing with dashboard)
        try {
          HTMLMediaElement.prototype.play = function() {
            this.muted = true;
            this.volume = 0;
            return Promise.resolve();
          };
          HTMLAudioElement.prototype.play = function() {
            this.muted = true;
            this.volume = 0;
            return Promise.resolve();
          };
          if (typeof window.Audio !== 'undefined') {
            const OrigAudio = window.Audio;
            window.Audio = function(...args) {
              const a = new OrigAudio(...args);
              a.muted = true;
              a.volume = 0;
              return a;
            };
            window.Audio.prototype = OrigAudio.prototype;
          }
          const AudioCtx = window.AudioContext || window.webkitAudioContext;
          if (AudioCtx) {
            const OrigAudioCtx = AudioCtx;
            window.AudioContext = function(...args) {
              const ctx = new OrigAudioCtx(...args);
              try { ctx.suspend(); } catch (e) {}
              return ctx;
            };
            window.AudioContext.prototype = OrigAudioCtx.prototype;
            if (window.webkitAudioContext) {
              window.webkitAudioContext = window.AudioContext;
            }
          }
        } catch (e) {}

        // 1. Force Page Visibility to always report visible (prevents Grab SPA background sleep)
        try {
          Object.defineProperty(document, 'hidden', {
            get: () => false,
            configurable: true
          });
          Object.defineProperty(Document.prototype, 'hidden', {
            get: () => false,
            configurable: true
          });
          Object.defineProperty(document, 'visibilityState', {
            get: () => 'visible',
            configurable: true
          });
          Object.defineProperty(Document.prototype, 'visibilityState', {
            get: () => 'visible',
            configurable: true
          });
        } catch (e) {}

        // Suppress visibilitychange events that say hidden
        window.addEventListener('visibilitychange', function(e) {
          if (document.visibilityState === 'hidden' || document.hidden) {
            e.stopImmediatePropagation();
          }
        }, true);

        // 2. Intercept window.fetch to inspect Grab order responses & cache endpoint
        const originalFetch = window.fetch;
        window.__grab_last_orders_api = null;
        window.__grab_last_poll_time = 0;

        window.fetch = async function(...args) {
          const response = await originalFetch.apply(this, args);
          try {
            const url = (typeof args[0] === 'string') ? args[0] : (args[0] && args[0].url ? args[0].url : '');
            if (url && (url.includes('/order') || url.includes('/order-service') || url.includes('/orders'))) {
              const reqMethod = (args[1] && args[1].method) ? args[1].method.toUpperCase() : 'GET';
              if (reqMethod === 'GET') {
                window.__grab_last_orders_api = {
                  url: url,
                  headers: (args[1] && args[1].headers) ? args[1].headers : {},
                  timestamp: Date.now()
                };
              }
              const clone = response.clone();
              clone.json().then(data => {
                if (data) {
                  window.dispatchEvent(new CustomEvent('__grab_network_order_payload', { detail: { data, url } }));
                }
              }).catch(() => {});
            }
          } catch (err) {}
          return response;
        };

        // 3. Intercept XMLHttpRequest
        const origOpen = XMLHttpRequest.prototype.open;
        const origSend = XMLHttpRequest.prototype.send;
        XMLHttpRequest.prototype.open = function(method, url, ...rest) {
          this.__grab_url = url;
          this.__grab_method = method;
          return origOpen.apply(this, [method, url, ...rest]);
        };
        XMLHttpRequest.prototype.send = function(...args) {
          this.addEventListener('load', function() {
            try {
              const url = this.__grab_url || '';
              if (url && (url.includes('/order') || url.includes('/order-service') || url.includes('/orders'))) {
                const text = this.responseText;
                if (text && (text.includes('GF-') || text.includes('orderID') || text.includes('shortOrderNumber') || text.includes('orderReference'))) {
                  try {
                    const data = JSON.parse(text);
                    window.dispatchEvent(new CustomEvent('__grab_network_order_payload', { detail: { data, url } }));
                  } catch (e) {}
                }
              }
            } catch (e) {}
          });
          return origSend.apply(this, args);
        };

        // 4. Expose poll trigger for background tab refresh
        window.addEventListener('__grab_trigger_active_poll', function() {
          if (window.__grab_last_orders_api && window.__grab_last_orders_api.url) {
            const now = Date.now();
            if (now - window.__grab_last_poll_time > 3500) {
              window.__grab_last_poll_time = now;
              originalFetch(window.__grab_last_orders_api.url, {
                headers: window.__grab_last_orders_api.headers,
                credentials: 'include'
              }).then(r => r.json()).then(data => {
                if (data) {
                  window.dispatchEvent(new CustomEvent('__grab_network_order_payload', { detail: { data, url: window.__grab_last_orders_api.url } }));
                }
              }).catch(() => {});
            }
          }
        });
      })();
      `;
      const script = document.createElement("script");
      script.textContent = code;
      const target = document.head || document.documentElement;
      if (target) {
        target.appendChild(script);
        script.remove();
      } else {
        document.addEventListener("DOMContentLoaded", () => {
          (document.head || document.documentElement).appendChild(script);
          script.remove();
        }, { once: true });
      }
    } catch (err) {}
  }
  injectPageWorldKeepAlive();

  // Mute any media elements found in Grab store tabs (prevent double ringing)
  function silencePageMedia() {
    try {
      const media = document.querySelectorAll('audio, video');
      for (const m of media) {
        if (!m.muted) m.muted = true;
        if (m.volume !== 0) m.volume = 0;
      }
    } catch (e) {}
  }

  // React-compatible input value setter
  function setReactInputValue(input, val) {
    if (!input) return;
    const descriptor = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value");
    if (descriptor && descriptor.set) {
      descriptor.set.call(input, val);
    } else {
      input.value = val;
    }
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // Realistic click trigger for modern React web applications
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

  // Auto Re-login DOM helpers (no offsetParent checks so background tabs work reliably)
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

  function findPasswordElements() {
    const pwdInput = document.querySelector('input[type="password"]');
    if (!pwdInput) return null;

    let submitBtn = pwdInput.closest('form')?.querySelector('button[type="submit"], button, input[type="submit"]');
    if (!submitBtn) {
      const buttons = Array.from(document.querySelectorAll('button, input[type="submit"], [role="button"]'));
      for (const b of buttons) {
        const t = (b.textContent || b.innerText || b.value || "").trim().toLowerCase();
        if (t.includes("log in") || t.includes("sign in") || t.includes("submit") || t.includes("continue") || t.includes("next")) {
          submitBtn = b;
          break;
        }
      }
    }
    return { input: pwdInput, submit: submitBtn };
  }

  function findUsernameElements() {
    const userInput = document.querySelector('input#Username, input[placeholder*="username" i], input[type="email"], input[name="username"]');
    if (!userInput) return null;

    let submitBtn = userInput.closest('form')?.querySelector('button[type="submit"], button, input[type="submit"]');
    if (!submitBtn) {
      const buttons = Array.from(document.querySelectorAll('button, input[type="submit"], [role="button"]'));
      for (const b of buttons) {
        const t = (b.textContent || b.innerText || b.value || "").trim().toLowerCase();
        if (t.includes("next") || t.includes("continue") || t.includes("log in") || t.includes("sign in")) {
          submitBtn = b;
          break;
        }
      }
    }
    return { input: userInput, submit: submitBtn };
  }

  function attemptAutoRelogin() {
    resolveStoreIdentity();
    if (isOnPreparingTab()) {
      return { success: true, status: "ALREADY_ONLINE" };
    }

    const continueBtn = findContinueButton();
    if (continueBtn) {
      console.log(`[Auto Re-login] Found Continue button for ${currentStoreId || 'store'}. Clicking now...`);
      triggerClick(continueBtn);
      return { success: true, action: "CLICKED_CONTINUE" };
    }

    const pwdElements = findPasswordElements();
    if (pwdElements && pwdElements.input) {
      console.log(`[Auto Re-login] Found password screen for ${currentStoreId || 'store'}. Autofilling & submitting...`);
      setReactInputValue(pwdElements.input, DEFAULT_PASSWORD);
      if (pwdElements.submit) {
        setTimeout(() => triggerClick(pwdElements.submit), 250);
      }
      return { success: true, action: "SUBMITTED_PASSWORD" };
    }

    const userElements = findUsernameElements();
    if (userElements && userElements.input && currentStoreNumber && STORE_ACCOUNTS[currentStoreNumber]) {
      const email = STORE_ACCOUNTS[currentStoreNumber].email;
      if (email) {
        console.log(`[Auto Re-login] Found username screen for ${currentStoreId || 'store'}. Autofilling & submitting...`);
        setReactInputValue(userElements.input, email);
        if (userElements.submit) {
          setTimeout(() => triggerClick(userElements.submit), 250);
        }
        return { success: true, action: "SUBMITTED_USERNAME" };
      }
    }

    return { success: false, status: "NO_LOGIN_FORM_FOUND" };
  }

  // Listen for background-triggered auto-relogin via native browser storage events
  try {
    if (browser.storage && browser.storage.onChanged) {
      browser.storage.onChanged.addListener((changes, area) => {
        if (area === "local" && (changes.auto_relogin_active_until || changes.trigger_ts)) {
          console.log(`[Auto Re-login] Storage trigger received in ${currentStoreId || 'store'}. Executing...`);
          attemptAutoRelogin();
          let retries = 0;
          const interval = setInterval(() => {
            retries++;
            const res = attemptAutoRelogin();
            if ((res && res.success) || retries >= 15) clearInterval(interval);
          }, 350);
        }
      });
    }
  } catch (e) {}

  // Autonomous auto-relogin triggers on window focus and page readiness
  window.addEventListener("focus", () => {
    const curUrl = (window.location.href || "").toLowerCase();
    if (curUrl.includes("saved-accounts") || curUrl.includes("/challenge/") || curUrl.includes("/login")) {
      attemptAutoRelogin();
    }
  });

  const curInitialUrl = (window.location.href || "").toLowerCase();
  if (curInitialUrl.includes("saved-accounts") || curInitialUrl.includes("/challenge/") || curInitialUrl.includes("/login")) {
    let loadAttempts = 0;
    const loadInterval = setInterval(() => {
      loadAttempts++;
      const res = attemptAutoRelogin();
      if ((res && res.success) || loadAttempts >= 20) {
        clearInterval(loadInterval);
      }
    }, 300);
  }

  // Resolve store identity from URL or container info
  function resolveStoreIdentity() {
    if (currentStoreId && currentStoreNumber) return;
    const href = window.location.href || "";
    for (const [gid, s] of Object.entries(STORE_GRAB_IDS)) {
      if (href.includes(gid)) {
        currentStoreId = s.id;
        currentStoreNumber = s.num;
        if (!lastReportedName) lastReportedName = s.name;
        currentContainerName = `store_${s.num}`;
        createOnPagePill(currentContainerName);
        return;
      }
    }
  }

  // Handle password suggestion badge and autofill
  function handlePasswordAutofillAndSuggestion() {
    const pwdInputs = document.querySelectorAll('input[type="password"]');
    for (const pwd of pwdInputs) {
      if (pwd.offsetParent === null) continue;

      if (!pwd.value && !pwd.dataset.grabAutoFilled) {
        pwd.dataset.grabAutoFilled = "true";
        setReactInputValue(pwd, DEFAULT_PASSWORD);
      }

      if (!pwd.dataset.grabPasswordBadgeAdded) {
        pwd.dataset.grabPasswordBadgeAdded = "true";

        const badge = document.createElement("div");
        badge.className = "grab-password-suggestion-badge";
        badge.style.cssText = `
          display: inline-flex;
          align-items: center;
          gap: 6px;
          margin-top: 6px;
          margin-bottom: 8px;
          padding: 6px 12px;
          background: #00B14F;
          color: #ffffff;
          border-radius: 6px;
          font-size: 13px;
          font-weight: 600;
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
          cursor: pointer;
          user-select: none;
          box-shadow: 0 2px 6px rgba(0, 177, 79, 0.3);
          width: fit-content;
        `;
        badge.innerHTML = `<span>Password Suggestion: <strong>${DEFAULT_PASSWORD}</strong> (Click to Fill)</span>`;

        badge.addEventListener("click", (e) => {
          e.preventDefault();
          setReactInputValue(pwd, DEFAULT_PASSWORD);
          badge.innerHTML = `<span>Password Filled!</span>`;
          setTimeout(() => {
            badge.innerHTML = `<span>Password Suggestion: <strong>${DEFAULT_PASSWORD}</strong> (Click to Fill)</span>`;
          }, 2000);
        });

        const parent = pwd.closest('.ant-input-password, .ant-input-affix-wrapper, [class*="password"], [class*="Password"]') || pwd.parentElement;
        if (parent && parent.parentNode) {
          parent.parentNode.insertBefore(badge, parent.nextSibling);
        } else if (pwd.parentNode) {
          pwd.parentNode.appendChild(badge);
        }
      }
    }
  }

  // Handle Username suggestion badge on login step 1
  function handleUsernameSuggestions() {
    resolveStoreIdentity();
    if (!currentStoreNumber) return;
    const account = STORE_ACCOUNTS[currentStoreNumber];
    if (!account || !account.email) return;

    const userInput = document.querySelector('input#Username, input[placeholder*="username" i]');
    if (!userInput) return;

    if (!userInput.value && !userInput.dataset.grabUserFilled) {
      userInput.dataset.grabUserFilled = "true";
      setReactInputValue(userInput, account.email);
    }

    if (!userInput.dataset.grabUserBadgeAdded) {
      userInput.dataset.grabUserBadgeAdded = "true";

      const badge = document.createElement("div");
      badge.className = "grab-username-suggestion-badge";
      badge.style.cssText = `
        display: inline-flex;
        align-items: center;
        gap: 6px;
        margin-top: 6px;
        margin-bottom: 8px;
        padding: 6px 12px;
        background: #0d1117;
        color: #58a6ff;
        border: 1px solid #1f6feb;
        border-radius: 6px;
        font-size: 12px;
        font-weight: 600;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        cursor: pointer;
        user-select: none;
        width: fit-content;
      `;
      badge.innerHTML = `<span>Store ${currentStoreNumber}: <strong>${account.email}</strong> (Click to Fill)</span>`;

      badge.addEventListener("click", (e) => {
        e.preventDefault();
        setReactInputValue(userInput, account.email);
        badge.innerHTML = `<span>Account Filled: ${account.email}</span>`;
        setTimeout(() => {
          badge.innerHTML = `<span>Store ${currentStoreNumber}: <strong>${account.email}</strong> (Click to Fill)</span>`;
        }, 2000);
      });

      const parent = userInput.closest('.ant-input-affix-wrapper, [class*="input"], [class*="Input"]') || userInput.parentElement;
      if (parent && parent.parentNode) {
        parent.parentNode.insertBefore(badge, parent.nextSibling);
      } else if (userInput.parentNode) {
        userInput.parentNode.appendChild(badge);
      }
    }
  }

  // Status pill on bottom-right of page
  function createOnPagePill(containerName) {
    if (document.getElementById("grab-bridge-pill")) return;
    statusBadge = document.createElement("div");
    statusBadge.id = "grab-bridge-pill";
    statusBadge.style.cssText = `
      position: fixed;
      bottom: 14px;
      right: 14px;
      background: rgba(13, 17, 23, 0.94);
      color: #e6edf3;
      border: 1px solid #00B14F;
      border-radius: 20px;
      padding: 6px 14px;
      font-size: 12px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      z-index: 999999;
      box-shadow: 0 4px 12px rgba(0,0,0,0.5);
      display: flex;
      align-items: center;
      gap: 8px;
      pointer-events: none;
    `;
    statusBadge.innerHTML = `<span style="width:8px;height:8px;background:#00B14F;border-radius:50%;display:inline-block;"></span> <strong>${containerName || "Store"}:</strong> Ready`;
    (document.body || document.documentElement).appendChild(statusBadge);
  }

  function updateOnPagePill(name, status) {
    if (!statusBadge) return;
    
    let fallbackName = configuredStoreName;
    
    const displayName = name || fallbackName || (currentStoreNumber ? `Store ${String(currentStoreNumber).padStart(2, "0")}` : (currentContainerName || "Store"));

    const isOnline = status === "Logged In (Online)";
    const isLoginReq = status === "Login Required";
    let color = "#00B14F";
    let statusLabel = "Active";
    if (status === "Disconnected") {
      color = "#DC2626";
      statusLabel = "Disconnected";
    } else if (isLoginReq) {
      color = "#f0883e";
      statusLabel = "Login Required";
    }
    statusBadge.style.borderColor = color;
    statusBadge.innerHTML = `
      <span style="width:8px;height:8px;background:${color};border-radius:50%;display:inline-block;"></span>
      <strong>${currentContainerName || "Store"}:</strong> ${displayName ? `${displayName} - ${statusLabel}` : statusLabel}
    `;
  }

  // Store name extraction on portal
  function extractStoreName() {
    const href = (window.location.href || "").toLowerCase();
    if (
      href.includes("weblogin.grab.com") ||
      href.includes("/login") ||
      href.includes("/signin") ||
      href.includes("/challenge") ||
      window.location.hostname !== "merchant.grab.com"
    ) {
      return null;
    }

    const isBanned = (txt) => {
      if (!txt || txt.length < 2) return true;
      const lower = txt.toLowerCase();
      return (
                        lower.includes("loading") ||
        lower.includes("please wait") ||
        lower.includes("login") ||
        lower.includes("select") ||
        lower.includes("sign in") ||
        lower.includes("portal") ||
        lower.includes("preparing") ||
        lower.includes("history") ||
        lower.includes("orders") ||
        lower === "order" ||
        lower === "store" ||
        lower.startsWith("store_") ||
        lower.startsWith("store ") ||
        lower.includes("all store") ||
        lower === "merchant" ||
        lower === "grab"
      );
    };

    // 1. Check prominent headers and page titles
    const candidateSelectors = [
      '.page-title, h1.page-title, [class*="page-title"]',
      '[class*="OrderHeader"] h1, [class*="OrderHeader"] .page-title, [class*="OrderHeader"] h2, [class*="OrderHeader"]',
      'h1',
      'h2',
      '[data-testid="outlet-name"]',
      '[data-testid="store-name"]',
      '[data-testid="merchant-name"]',
      '[data-testid*="outlet"]',
      '[data-testid*="store"]',
      '[class*="outletName"]',
      '[class*="storeName"]',
      '[class*="merchantName"]',
      '[class*="outlet-name"]',
      '[class*="store-name"]',
      '[class*="StoreSelector"]',
      '[class*="OutletSelector"]',
      'header [class*="outlet"]',
      'header [class*="store"]',
      'header h1, header h2',
      'main h1, main h2'
    ];

    for (const sel of candidateSelectors) {
      try {
        const els = document.querySelectorAll(sel);
        for (const el of els) {
          let text = (el.innerText || el.textContent || "").trim();
          if (text.includes("\n")) text = text.split("\n")[0].trim();
          if (!isBanned(text) && text.length >= 3) {
            return text;
          }
        }
      } catch (e) {}
    }

    // 2. Check document title
    const docTitle = (document.title || "").trim();
    if (docTitle) {
      let cleanTitle = docTitle
        .replace(/grab merchant/gi, "")
        .replace(/merchant portal/gi, "")
        .replace(/merchant/gi, "")
        .replace(/orders/gi, "")
        .replace(/preparing/gi, "")
        .replace(/\|\s*grab/gi, "")
        .replace(/^[\s\-\|\:]+|[\s\-\|\:]+$/g, "")
        .trim();
      if (cleanTitle && !isBanned(cleanTitle) && cleanTitle.length >= 3) {
        return cleanTitle;
      }
    }

    // 3. Check localStorage for outlet/merchant name
    try {
      for (let i = 0; i < window.localStorage.length; i++) {
        const k = window.localStorage.key(i);
        if (k && /outlet|merchant|store|profile|mex/i.test(k)) {
          const raw = window.localStorage.getItem(k);
          if (raw && (raw.startsWith('{') || raw.startsWith('['))) {
            const parsed = JSON.parse(raw);
            const cand = parsed.outletName || parsed.storeName || parsed.merchantName || parsed.name || (parsed.outlet && parsed.outlet.name) || (parsed.store && parsed.store.name);
            if (cand && typeof cand === 'string' && !isBanned(cand) && cand.trim().length >= 3) {
              return cand.trim();
            }
          }
        }
      }
    } catch (e) {}

    return null;
  }

  // Report verified order candidate to Centralized Dashboard backend
  function reportOrderToBackend(normRef, source, details = {}) {
    resolveStoreIdentity();
    if (!normRef || !currentStoreId) return;
    // Strict guard: NEVER report orders unless currently on the Grab Preparing view
    if (!isOnPreparingTab()) {
      console.log(`[Bridge Order Scanner] Suppressed order candidate ${normRef}: tab is not on Grab Preparing view.`);
      return;
    }
    if (confirmedOrders.has(normRef)) return;
    confirmedOrders.add(normRef);

    let summary = `Detected in preparing orders (${source})`;
    if (details.summaryText) {
      summary = details.summaryText;
    }

    let storeDisplayName = extractStoreName();
    if (!storeDisplayName) {
      storeDisplayName = (lastReportedName && !lastReportedName.toLowerCase().includes("loading")) ? lastReportedName : "";
    }
    if (!storeDisplayName && currentStoreNumber && STORE_ACCOUNTS[currentStoreNumber]) {
      storeDisplayName = STORE_ACCOUNTS[currentStoreNumber].name;
    }
    if (!storeDisplayName && currentStoreId) {
      for (const s of Object.values(STORE_GRAB_IDS)) {
        if (s.id === currentStoreId) {
          storeDisplayName = s.name;
          break;
        }
      }
    }
    if (!storeDisplayName) {
      storeDisplayName = currentStoreNumber ? `Store ${String(currentStoreNumber).padStart(2, "0")}` : (currentContainerName || currentStoreId || "Store");
    }

    console.log(`[Bridge Order Scanner] Verified Real Order: ${normRef} for Store: ${currentStoreId} (${storeDisplayName}) via ${source}`);

    const payload = {
      action: "order_detected",
      store_id: currentStoreId,
      store_number: currentStoreNumber,
      store_name: storeDisplayName,
      order_reference: normRef,
      order_status: "incoming",
      source: source,
      summary: summary
    };

    // Dispatch order once via extension background worker with fallback to direct HTTP POST
    browser.runtime.sendMessage(payload).then(resp => {
      if (!resp || !resp.success) {
        confirmedOrders.delete(normRef);
      }
    }).catch(() => {
      fetch("http://127.0.0.1:8767/api/orders/report", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          store_id: currentStoreId,
          store_number: currentStoreNumber,
          store_name: storeDisplayName,
          order_reference: normRef,
          order_status: "incoming",
          source: source,
          summary: summary
        })
      }).then(r => {
        if (!r.ok) confirmedOrders.delete(normRef);
      }).catch(() => {
        confirmedOrders.delete(normRef);
      });
    });
  }

  // Synchronize currently active preparing orders with dashboard
  function syncActiveOrders(visibleRefs) {
    resolveStoreIdentity();
    if (!currentStoreId) return;
    if (!isOnPreparingTab()) return;

    let storeDisplayName = extractStoreName();
    if (!storeDisplayName) {
      storeDisplayName = (lastReportedName && !lastReportedName.toLowerCase().includes("loading")) ? lastReportedName : "";
    }
    if (!storeDisplayName && currentStoreNumber && STORE_ACCOUNTS[currentStoreNumber]) {
      storeDisplayName = STORE_ACCOUNTS[currentStoreNumber].name;
    }
    if (!storeDisplayName && currentStoreId) {
      for (const s of Object.values(STORE_GRAB_IDS)) {
        if (s.id === currentStoreId) {
          storeDisplayName = s.name;
          break;
        }
      }
    }
    if (!storeDisplayName) {
      storeDisplayName = currentStoreNumber ? `Store ${String(currentStoreNumber).padStart(2, "0")}` : (currentContainerName || currentStoreId || "Store");
    }

    // Prune confirmedOrders cache for orders that have left the preparing tab
    for (const ref of confirmedOrders) {
      if (!visibleRefs.includes(ref)) {
        confirmedOrders.delete(ref);
      }
    }

    console.log(`[Bridge Sync] Store ${currentStoreId} (${storeDisplayName}) syncing active preparing orders (${visibleRefs.length}):`, visibleRefs);

    const payload = {
      action: "sync_active_orders",
      store_id: currentStoreId,
      store_number: currentStoreNumber,
      store_name: storeDisplayName,
      active_orders: visibleRefs
    };

    browser.runtime.sendMessage(payload).catch(() => {
      fetch("http://127.0.0.1:8767/api/orders/sync-active", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          store_id: currentStoreId,
          store_number: currentStoreNumber,
          store_name: storeDisplayName,
          active_orders: visibleRefs
        })
      }).catch(() => {});
    });
  }

  // Normalize order identifier
  const bannedKeywords = new Set([
    'TAB', 'PAGE', 'NAV', 'HEADER', 'BUTTON', 'PREPARING', 'DISCOUNT',
    'ORDERS', 'ORDER', 'READY', 'PORTAL', 'STORE', 'TABLE', 'MENU',
    'CANCEL', 'CANCELLED', 'HISTORY', 'DELIVERY', 'PICKUP', 'DINE',
    'SUMMARY', 'INCOMING', 'MOCK', 'TEST', 'FAKE', 'PHP', 'TOTAL',
    'AMOUNT', 'ITEMS', 'DRIVER', 'RECEIPT', 'STATUS', 'ACTION', 'NAME',
    'TIME', 'SCHEDULED', 'NORMAL', 'READY', 'UPCOMING', 'SUBTOTAL',
    'PRINTED', 'UNPRINTED', 'NOT PRINTED'
  ]);

  function normalizeOrderRef(raw) {
    if (!raw) return null;
    let s = String(raw).trim();
    if (s.includes('\n')) s = s.split('\n')[0].trim();
    s = s.replace(/^#+/, '').trim();
    if (!s) return null;

    // Reject long strings (order IDs in Grab are short, max 10 chars e.g. GF-164 or 164)
    if (s.length > 10) return null;

    // Never match Grab merchant IDs (e.g. 2-C8CXR...)
    if (/^2-C/i.test(s)) return null;

    // CRITICAL: A valid Grab order code MUST contain at least one digit!
    // Food items ("Kimbap", "Ramyun") and financial terms ("Subtotal", "Total") have NO digits.
    if (!/\d/.test(s)) {
      return null;
    }

    // Pattern 1: Explicit GF prefix e.g. "GF-164", "GF 164", "GF164", "#GF-164"
    const gfMatch = s.match(/^(?:GF-?|GF\s*)([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})$/i);
    if (gfMatch && gfMatch[1]) {
      const code = gfMatch[1].toUpperCase();
      // Ensure the code itself contains digits and is not just a single digit
      if (!bannedKeywords.has(code) && /\d/.test(code) && code.length >= 2) {
        return 'GF-' + code;
      }
    }

    // Pattern 2: Standalone numeric or short alphanumeric with at least 2 chars and digits, e.g. "164", "092", "164A"
    const codeMatch = s.match(/^([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})$/i);
    if (codeMatch && codeMatch[1]) {
      const code = codeMatch[1].toUpperCase();
      // Standalone code MUST contain digits and have at least 2 characters (rejects single digit item counts like "4")
      if (!bannedKeywords.has(code) && /\d/.test(code) && code.length >= 2) {
        return 'GF-' + code;
      }
    }

    return null;
  }

  // Helper to reliably check if tab is on Grab Preparing tab (via URL or on-page DOM elements)
  function isOnPreparingTab() {
    const curHref = (window.location.href || "").toLowerCase();

    // 1. URL-based disqualification: explicit non-preparing views
    const nonPreparingUrlKeywords = [
      'history', 'past', 'completed', 'cancelled', 'canceled',
      'ready', 'upcoming', 'scheduled',
      'tab=history', 'tab=ready', 'tab=upcoming', 'tab=completed', 'tab=past'
    ];
    if (nonPreparingUrlKeywords.some(k => curHref.includes(k))) {
      return false;
    }

    // 2. Strict DOM negative indicators (elements/text that ONLY exist on History / Past tabs)
    const bodyText = (document.body ? (document.body.textContent || document.body.innerText || "") : "").toLowerCase();
    if (
      bodyText.includes("long order id") ||
      bodyText.includes("completed orders") ||
      bodyText.includes("net sales") ||
      bodyText.includes("cancelled orders") ||
      bodyText.includes("canceled orders") ||
      /summary\s*(?:mon|tue|wed|thu|fri|sat|sun|\d{1,2}\s+[a-z]{3})/i.test(bodyText)
    ) {
      return false;
    }

    // 3. Table Headers check: History table always has LONG ORDER ID or STATUS
    const ths = document.querySelectorAll('table thead th');
    for (const th of ths) {
      const txt = (th.textContent || th.innerText || "").toUpperCase().trim();
      if (txt === "LONG ORDER ID" || txt === "STATUS" || txt === "ORDER STATUS") {
        return false;
      }
    }

    // 4. Tab navigation inspection (find which sub-tab is currently active)
    const tabCandidates = Array.from(document.querySelectorAll('button, a, div, span, [role="tab"]')).filter(el => {
      const t = (el.textContent || el.innerText || "").trim();
      return /^(preparing|ready|upcoming|history)(\s*\(\d+\))?$/i.test(t) && el.children.length <= 1;
    });

    for (const el of tabCandidates) {
      const rawText = (el.textContent || el.innerText || "").trim().toLowerCase();
      const tabName = rawText.split("(")[0].trim();

      let isActive = false;
      if (el.getAttribute("aria-selected") === "true") isActive = true;
      const cls = (el.className || "").toString().toLowerCase();
      if (cls.includes("active") || cls.includes("selected") || cls.includes("current")) isActive = true;
      const parentCls = (el.parentElement ? el.parentElement.className || "" : "").toString().toLowerCase();
      if (parentCls.includes("active") || parentCls.includes("selected") || parentCls.includes("current")) isActive = true;

      if (!isActive) {
        try {
          const style = window.getComputedStyle(el);
          const bbWidth = parseFloat(style.borderBottomWidth) || 0;
          const bbColor = style.borderBottomColor || "";
          const color = style.color || "";
          if (bbWidth > 1 && (bbColor.includes("177") || bbColor.includes("178") || bbColor.includes("green") || color.includes("177") || color.includes("178"))) {
            isActive = true;
          }
        } catch (e) {}
      }

      if (!isActive && el.querySelector('[class*="ink-bar" i], [class*="indicator" i], [class*="underline" i], [class*="active" i]')) {
        isActive = true;
      }

      if (isActive) {
        if (tabName === "history" || tabName === "ready" || tabName === "upcoming") {
          return false;
        }
        if (tabName === "preparing") {
          return true;
        }
      }
    }

    // 5. Positive table signature check: Preparing table has PICKUP IN, RECEIPT, DRIVER, or ITEMS
    let hasPreparingCol = false;
    for (const th of ths) {
      const txt = (th.textContent || th.innerText || "").toUpperCase().trim();
      if (txt.includes("PICKUP IN") || txt.includes("RECEIPT") || txt === "DRIVER" || txt === "ITEMS") {
        hasPreparingCol = true;
        break;
      }
    }
    if (hasPreparingCol) {
      return true;
    }

    // 6. Positive empty-state check on preparing view
    const hasEmptyState = document.querySelector('.ant-empty, [class*="empty" i], .ant-table-placeholder') !== null ||
                          bodyText.includes("no data available");
    if (hasEmptyState && !bodyText.includes("summary") && !bodyText.includes("net sales")) {
      return true;
    }

    // 7. Explicit preparing URL check
    if (curHref.includes('/order/') && (curHref.includes('/preparing') || curHref.includes('tab=preparing'))) {
      return true;
    }

    // 8. Standard Grab Order Portal view (Grab default view is Preparing)
    if (curHref.includes('/order') && !nonPreparingUrlKeywords.some(k => curHref.includes(k))) {
      return true;
    }

    return false;
  }

  // Extract Grab order reference from a table cell that may contain badges/tags/newlines
  function extractOrderRefFromCell(rawText, allowStandaloneNumber = false) {
    if (!rawText) return null;
    const text = String(rawText).trim();
    if (!text) return null;

    // Priority 1: Explicit GF-xxx / #GF-xxx anywhere in text (handles badges like "NEW\nGF-610")
    const explicitMatch = text.match(/\b(?:GF-?|#GF-?)\s*([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})\b/i);
    if (explicitMatch && explicitMatch[1]) {
      const code = explicitMatch[1].toUpperCase();
      if (!bannedKeywords.has(code) && /\d/.test(code) && code.length >= 2) {
        return 'GF-' + code;
      }
    }

    // Priority 2: Line-by-line normalizeOrderRef (only when scanning the known ORDER ID column)
    if (allowStandaloneNumber) {
      const lines = text.split(/[\r\n]+/);
      for (const line of lines) {
        const norm = normalizeOrderRef(line.trim());
        if (norm) return norm;
      }
    }
    return null;
  }

  // Multi-Strategy Order Scanner
  function scanForOrders() {
    resolveStoreIdentity();
    silencePageMedia();
    if (!isOnPreparingTab()) {
      return;
    }

    let ordersFoundInTable = 0;
    let visibleDataRows = 0;
    let unparsedDataRows = 0;
    let hasPreparingTableHeader = false;
    const currentVisibleRefs = new Set();

    // Layer 1: Ant Design / Grab DUI Table Scanning with Dynamic Column Resolution & Split-Table Support
    const tables = document.querySelectorAll('table');
    for (const table of tables) {
      let isInvalidTable = false;
      let orderColIdx = -1;
      let amountColIdx = -1;
      let itemsColIdx = -1;
      let pickupColIdx = -1;
      let driverColIdx = -1;

      let ths = table.querySelectorAll('thead th');
      // Ant Design / DUI horizontal-scroll tables split <thead> and <tbody> into sibling <table> elements
      if (!ths || ths.length === 0) {
        const wrapper = table.closest('.ant-table, .ant-table-container, .dui-table, [class*="table-container" i], [class*="table-wrapper" i]');
        if (wrapper) {
          ths = wrapper.querySelectorAll('thead th');
        }
      }

      ths.forEach((th, idx) => {
        const txt = (th.innerText || th.textContent || '').toUpperCase().trim();
        // Disqualify history tables immediately
        if (txt === 'LONG ORDER ID' || txt === 'STATUS' || txt === 'ORDER STATUS') {
          isInvalidTable = true;
        }
        // Match ORDER ID column precisely (reject ORDER TYPE, ORDER TIME, etc.)
        if (txt === 'ORDER ID' || txt === 'ORDER #' || txt === 'ORDER NO' || txt === 'ORDER NUMBER' || txt === 'SHORT ID' || txt === 'ORDER' || txt === 'ID') {
          orderColIdx = idx;
          hasPreparingTableHeader = true;
        } else if (txt.includes('AMOUNT') || txt.includes('TOTAL')) {
          amountColIdx = idx;
        } else if (txt.includes('ITEMS') || txt === 'ITEM') {
          itemsColIdx = idx;
          hasPreparingTableHeader = true;
        } else if (txt.includes('PICKUP') || txt.includes('TIME')) {
          pickupColIdx = idx;
          hasPreparingTableHeader = true;
        } else if (txt.includes('DRIVER')) {
          driverColIdx = idx;
          hasPreparingTableHeader = true;
        } else if (txt.includes('RECEIPT')) {
          hasPreparingTableHeader = true;
        }
      });

      if (isInvalidTable) {
        continue;
      }

      const rows = table.querySelectorAll('tbody > tr');
      for (const row of rows) {
        // Skip expanded item rows, sub-tables, measure rows, placeholders, and empty states
        if (
          row.classList.contains('ant-table-expanded-row') ||
          row.classList.contains('ant-table-measure-row') ||
          row.classList.contains('ant-table-placeholder') ||
          row.classList.contains('dui-table-expanded-row') ||
          row.classList.contains('dui-table-measure-row') ||
          row.classList.contains('dui-table-placeholder') ||
          row.getAttribute('aria-hidden') === 'true' ||
          row.closest('.ant-table-expanded-row') ||
          row.querySelector('.ant-empty, .dui-empty')
        ) {
          continue;
        }

        const rowText = (row.innerText || row.textContent || '').trim();
        const rowLower = rowText.toLowerCase();
        // NOTE: Never skip "driver arrived" — drivers arrive while orders are STILL in the Preparing tab!
        if (!rowText || rowLower === 'no data' || rowLower.includes('no data available') || rowLower.includes('no active orders')) {
          continue;
        }

        const cells = row.querySelectorAll(':scope > td');
        // Primary Grab order row has at least 3 columns
        if (!cells || cells.length < 3) continue;

        visibleDataRows++;
        let detectedRef = null;
        let summaryParts = [];

        // Check header-identified ORDER ID column (supports badges/tags/newlines inside cell)
        if (orderColIdx >= 0 && orderColIdx < cells.length) {
          const rawCell = (cells[orderColIdx].innerText || cells[orderColIdx].textContent || '').trim();
          detectedRef = extractOrderRefFromCell(rawCell, true);
        }

        // Fallback: search ALL cells in the row for explicit GF-xxx pattern (handles extra checkbox/expand columns or split tables)
        if (!detectedRef) {
          for (let i = 0; i < cells.length; i++) {
            const rawCell = (cells[i].innerText || cells[i].textContent || '').trim();
            detectedRef = extractOrderRefFromCell(rawCell, false);
            if (detectedRef) break;
          }
        }

        if (detectedRef) {
          ordersFoundInTable++;
          currentVisibleRefs.add(detectedRef);
          if (itemsColIdx >= 0 && itemsColIdx < cells.length) {
            const itm = (cells[itemsColIdx].innerText || cells[itemsColIdx].textContent || '').trim();
            if (itm) summaryParts.push(`${itm} items`);
          }
          if (amountColIdx >= 0 && amountColIdx < cells.length) {
            const amt = (cells[amountColIdx].innerText || cells[amountColIdx].textContent || '').trim();
            if (amt) summaryParts.push(amt);
          }
          if (pickupColIdx >= 0 && pickupColIdx < cells.length) {
            const pck = (cells[pickupColIdx].innerText || cells[pickupColIdx].textContent || '').trim();
            if (pck) summaryParts.push(`Pickup: ${pck}`);
          }
          if (driverColIdx >= 0 && driverColIdx < cells.length) {
            const drv = (cells[driverColIdx].innerText || cells[driverColIdx].textContent || '').trim();
            if (drv) summaryParts.push(`Driver: ${drv}`);
          }

          const summaryText = summaryParts.length > 0 ? summaryParts.join(' | ') : 'Preparing order detected';
          reportOrderToBackend(detectedRef, 'table_row', { summaryText });
        } else {
          // A real visible row exists in the Preparing table that we failed to parse — record it so we never falsely clear orders!
          unparsedDataRows++;
        }
      }
    }

    // Layer 2: Order Cards (Kanban view if Grab switches to card view)
    // NEVER query OrderItem (which matches menu items)!
    if (ordersFoundInTable === 0) {
      const cards = document.querySelectorAll(
        '[class*="orderCard" i], [class*="order-card" i], [data-testid*="order-card" i]'
      );
      for (const card of cards) {
        const cardText = (card.innerText || card.textContent || '').trim();
        const cardLower = cardText.toLowerCase();
        if (!cardText || cardLower.includes('no data available') || cardLower === 'no data') continue;

        const gfRegex = /(?:GF-?|#GF-?|GF\s*)\s*([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})\b/gi;
        let m = gfRegex.exec(cardText);
        if (m && m[1]) {
          const code = m[1].toUpperCase();
          if (!bannedKeywords.has(code) && /\d/.test(code) && code.length >= 2) {
            const ref = 'GF-' + code;
            currentVisibleRefs.add(ref);
            reportOrderToBackend(ref, 'order_card', { summaryText: cardText.slice(0, 100) });
            ordersFoundInTable++;
          }
        }
      }
    }

    // Layer 3: Fallback container text scan ONLY if neither table nor cards had any orders
    if (ordersFoundInTable === 0) {
      const mainEl = document.querySelector('main, [role="main"], .ant-layout-content, .dui-layout-content');
      const mainText = (mainEl ? (mainEl.innerText || mainEl.textContent) : '') || '';
      const mainLower = mainText.toLowerCase();
      if (mainLower.includes('completed orders') || mainLower.includes('net sales') || mainLower.includes('long order id')) {
        return;
      }
      if (mainText && (mainText.includes('GF-') || mainText.includes('gf-'))) {
        const gfRegex = /\b(?:GF-?|#GF-?)\s*([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})\b/gi;
        let m;
        while ((m = gfRegex.exec(mainText)) !== null) {
          if (m && m[1]) {
            const code = m[1].toUpperCase();
            if (!bannedKeywords.has(code) && /\d/.test(code) && code.length >= 2) {
              const ref = 'GF-' + code;
              currentVisibleRefs.add(ref);
              reportOrderToBackend(ref, 'main_container_text');
            }
          }
        }
      }
    }

    // Strict verification before syncing active orders for auto-resolution:
    // 1. Check explicit empty state (never use overly broad [class*="empty" i])
    const hasExplicitEmptyState =
      document.querySelector('.ant-empty, .dui-empty, .ant-table-placeholder, .dui-table-placeholder') !== null ||
      (document.body && /no data available|no active orders/i.test(document.body.innerText || ''));

    // 2. Check Ant Design & Grab DUI spinners / skeletons / aria-busy
    const isSpinning = document.querySelector(
      '.ant-spin-spinning, .ant-spin.ant-spin-show-text, .dui-spin-spinning, [class*="spin-spinning" i], .ant-skeleton, .dui-skeleton, [aria-busy="true"]'
    ) !== null;

    // 3. Only allow absence sync when:
    //    - Page is NOT loading/spinning
    //    - The Preparing list table header OR explicit Preparing empty state is visibly mounted (protects against Order Detail views)
    //    - Either we cleanly parsed ALL visible rows (unparsedDataRows === 0), OR the table is explicitly showing "No data available" with 0 data rows
    const isConfirmedEmpty = (currentVisibleRefs.size === 0 && visibleDataRows === 0 && hasExplicitEmptyState);
    const isConfirmedPopulated = (currentVisibleRefs.size > 0 && unparsedDataRows === 0);
    const isSafeToSync = !isSpinning && (hasPreparingTableHeader || hasExplicitEmptyState) && (isConfirmedPopulated || isConfirmedEmpty);

    if (isSafeToSync) {
      const now = Date.now();
      if (now - lastActiveSyncTime >= 2000) {
        lastActiveSyncTime = now;

        // Protect any newly network-detected orders for 15s while React renders them into the DOM
        const activeRefsForSync = new Set(currentVisibleRefs);
        for (const [netRef, seenAt] of networkRecentlySeen.entries()) {
          if (now - seenAt < 15000) {
            activeRefsForSync.add(netRef);
          } else {
            networkRecentlySeen.delete(netRef);
          }
        }

        syncActiveOrders(Array.from(activeRefsForSync));
      }
    }
  }

  // Debounced order scan trigger for MutationObserver (reduces CPU & RAM churn across 25-35 tabs without delaying alerts)
  let orderScanDebounceTimer = null;
  function scheduleDebouncedOrderScan() {
    if (orderScanDebounceTimer) return;
    orderScanDebounceTimer = setTimeout(() => {
      orderScanDebounceTimer = null;
      scanForOrders();
    }, 250);
  }

  // Real-time MutationObserver for instant detection when Grab renders orders
  function setupOrderObserver() {
    if (orderObserver) return;
    const target = document.body || document.documentElement;
    if (!target) return;
    orderObserver = new MutationObserver(() => {
      scheduleDebouncedOrderScan();
    });
    orderObserver.observe(target, { childList: true, subtree: true });
  }

  // Process intercepted network payloads
  window.addEventListener('__grab_network_order_payload', (e) => {
    if (!isOnPreparingTab()) return;

    try {
      const reqUrl = String((e.detail && e.detail.url) || '').toLowerCase();
      if (
        reqUrl.includes('history') || reqUrl.includes('past') || reqUrl.includes('completed') ||
        reqUrl.includes('cancelled') || reqUrl.includes('canceled') || reqUrl.includes('ready') ||
        reqUrl.includes('upcoming') || reqUrl.includes('scheduled') || reqUrl.includes('summary')
      ) {
        return;
      }

      const payload = e.detail && e.detail.data;
      if (!payload) return;

      const detectedRefs = new Set();
      function inspectObj(obj) {
        if (!obj || typeof obj !== 'object') return;
        if (Array.isArray(obj)) {
          for (const item of obj) inspectObj(item);
          return;
        }
        const status = String(obj.status || obj.orderStatus || obj.state || '').toUpperCase();
        if (
          status.includes('CANCEL') || status.includes('COMPLETE') || status.includes('DELIVERED') ||
          status.includes('PAST') || status.includes('READY') || status.includes('COLLECTED') ||
          status.includes('PICKED_UP') || status.includes('UPCOMING') || status.includes('SCHEDULED')
        ) {
          return;
        }
        for (const k of ['shortOrderNumber', 'displayID', 'orderReference', 'shortID', 'orderID', 'shortId', 'short_order_number']) {
          if (obj[k]) {
            const norm = normalizeOrderRef(String(obj[k]));
            if (norm) detectedRefs.add(norm);
          }
        }
        for (const v of Object.values(obj)) {
          if (v && typeof v === 'object') inspectObj(v);
        }
      }
      inspectObj(payload);

      const str = typeof payload === 'string' ? payload : JSON.stringify(payload);
      const gfRegex = /\b(?:GF-?|#GF-?)\s*([0-9]{1,6}[A-Za-z]?|[A-Za-z]?[0-9]{1,6})\b/gi;
      let m;
      while ((m = gfRegex.exec(str)) !== null) {
        if (m && m[1]) {
          const code = m[1].toUpperCase();
          if (!bannedKeywords.has(code) && /\d/.test(code) && code.length >= 2) {
            detectedRefs.add('GF-' + code);
          }
        }
      }

      const now = Date.now();
      for (const ref of detectedRefs) {
        // Record first-seen timestamp to protect newly-arrived orders while React renders the DOM row
        if (!networkRecentlySeen.has(ref)) {
          networkRecentlySeen.set(ref, now);
        }
        reportOrderToBackend(ref, 'network_interceptor');
      }

      scanForOrders();
    } catch (err) {}
  });

  // Fast in-page store refresh (executed when operator switches to this tab or on demand)
  function performFastStoreRefresh() {
    resolveStoreIdentity();

    // 1. If currently on another sub-tab (History, Ready, Upcoming), automatically switch to "Preparing"
    if (!isOnPreparingTab()) {
      const tabCandidates = Array.from(document.querySelectorAll('button, a, div, span, [role="tab"]')).filter(el => {
        const t = (el.textContent || el.innerText || "").trim();
        return /^preparing(\s*\(\d+\))?$/i.test(t);
      });
      if (tabCandidates.length > 0) {
        tabCandidates[0].click();
      }
    }

    // 2. Trigger active network poll for new orders
    window.dispatchEvent(new CustomEvent('__grab_trigger_active_poll'));

    // 3. Note: In-page button clicks removed to prevent unwanted store reloads

    // 4. Immediately scan DOM for orders and report status
    setTimeout(() => {
      scanForOrders();
      checkStatusAndReport();
    }, 120);
  }

  // Handle active wake-up, fast refresh, scan pings, and auto re-login from extension background worker
  browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message.action === "perform_auto_relogin") {
      console.log(`[Auto Re-login] Received perform_auto_relogin request for ${currentStoreId || 'store'}`);
      let retries = 0;
      const maxRetries = 15;
      const interval = setInterval(() => {
        retries++;
        const res = attemptAutoRelogin();
        if ((res && res.success) || retries >= maxRetries) {
          clearInterval(interval);
        }
      }, 350);

      const immediateRes = attemptAutoRelogin();
      if (immediateRes && immediateRes.success) {
        clearInterval(interval);
      }

      sendResponse({ success: true, storeId: currentStoreId });
      return true;
    }

    if (message.action === "fast_refresh_store") {
      performFastStoreRefresh();
      sendResponse({ success: true, storeId: currentStoreId });
      return true;
    }

    if (message.action === "keep_alive_and_scan" || message.action === "background_order_poll") {
      resolveStoreIdentity();
      if (isOnPreparingTab()) {
        scanForOrders();
        window.dispatchEvent(new CustomEvent('__grab_trigger_active_poll'));
      }
      sendResponse({ success: true, storeId: currentStoreId });
      return true;
    }
  });

  // Periodic heartbeat and login state evaluator
  function checkStatusAndReport() {
    resolveStoreIdentity();
    silencePageMedia();
    handlePasswordAutofillAndSuggestion();
    handleUsernameSuggestions();

    // If auto re-login is currently active across the system, attempt login immediately
    try {
      browser.storage.local.get("auto_relogin_active_until").then(res => {
        if (res && res.auto_relogin_active_until && res.auto_relogin_active_until > Date.now()) {
          attemptAutoRelogin();
        }
      }).catch(() => {});
    } catch (e) {}

    if (!currentStoreId) return;

    const curUrl = window.location.href;
    const isLoginPage = /login|auth|challenge|session|signin/i.test(curUrl) || 
                        document.querySelector('input[type="password"]') !== null ||
                        document.querySelector('input#Username') !== null;

    // Strict Grab Store Preparing Orders check
    const isPreparingTab = isOnPreparingTab();

    // Only detect genuine logged-out / session-expired states — IGNORE transient Grab in-app error toasts
    // like "Something went wrong", "Network error", etc. while the store is still logged in and operating.
    const bodyText = (document.body ? (document.body.innerText || document.body.textContent || "") : "").toLowerCase();
    const isLoggedOutText = /session expired|you have been logged out|please log in again/i.test(bodyText);

    let name = extractStoreName();
    let safeConfigName = configuredStoreName;

    const isGeneric = !name || name.toLowerCase().startsWith("store_") || name.toLowerCase().startsWith("store ");
    const isBanned = name && /^(loading|please wait|portal|merchant|undefined|null|order|preparing)$/i.test(name.trim());

    if (name && !isGeneric && !isBanned) {
      // Detected real store name on page! Save as default store name
      configuredStoreName = name.trim();
      safeConfigName = configuredStoreName;
      if (currentStoreId) {
        try {
          browser.storage.local.set({ [`default_store_${currentStoreId}`]: configuredStoreName });
        } catch (e) {}
      }
    }

    const fallbackStoreName = currentStoreNumber ? `Store ${String(currentStoreNumber).padStart(2, "0")}` : (currentContainerName || currentStoreId || "Store");
    let status = "Logged In (Online)";
    if (isLoginPage || isLoggedOutText) {
      status = "Login Required";
      name = safeConfigName || fallbackStoreName;
    } else if (isPreparingTab || curUrl.includes("merchant.grab.com")) {
      status = "Logged In (Online)";
      if (!name || isGeneric) name = safeConfigName || fallbackStoreName;
    } else {
      status = "Disconnected";
      if (!name || isGeneric) name = safeConfigName || fallbackStoreName;
    }

    updateOnPagePill(name, status);

    const now = Date.now();
    const shouldHeartbeat = (now - lastHeartbeatTime > 12000);

    if ((name && name !== lastReportedName) || status !== lastReportedStatus || shouldHeartbeat) {
      lastReportedName = name || lastReportedName || safeConfigName || fallbackStoreName;
      
      lastReportedStatus = status;
      lastHeartbeatTime = now;

      let detectedGrabId = "";
      const grabMatch = window.location.href.match(/\/order\/([A-Za-z0-9\-]+)/);
      if (grabMatch && grabMatch[1]) {
        detectedGrabId = grabMatch[1];
      }

      const payload = {
        action: "store_data_update",
        store_id: currentStoreId,
        store_number: currentStoreNumber,
        store_name: lastReportedName,
        status: status,
        url: window.location.href,
        grab_id: detectedGrabId,
        merchant_url: window.location.href
      };

      browser.runtime.sendMessage(payload).catch(() => {
        fetch("http://127.0.0.1:8767/api/store-data", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            store_id: currentStoreId,
            store_number: currentStoreNumber,
            store_name: lastReportedName,
            status: status,
            grab_id: detectedGrabId,
            merchant_url: window.location.href
          })
        }).catch(() => {});
      });
    }

    if (isPreparingTab) {
      scanForOrders();
    }
  }

  function startMonitoring() {
    resolveStoreIdentity();
    setupOrderObserver();
    checkStatusAndReport();
    setInterval(checkStatusAndReport, 1500);
    setInterval(scanForOrders, 1000);

    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => {
        scanForOrders();
        checkStatusAndReport();
      }, { once: true });
    }
    window.addEventListener("load", () => {
      scanForOrders();
      checkStatusAndReport();
    }, { once: true });
  }

  // Ask background script which Store Container this tab belongs to
  browser.runtime.sendMessage({ action: "get_container_info" }).then(async (info) => {
    if (info && info.storeId) {
      currentStoreId = info.storeId;
      currentStoreNumber = info.storeNumber;
      currentContainerName = info.containerName;
      if (info.configuredName) {
        configuredStoreName = info.configuredName;
      }
      if (!configuredStoreName || configuredStoreName.toLowerCase().startsWith("store_") || configuredStoreName.toLowerCase().startsWith("store ")) {
        try {
          const res = await browser.storage.local.get(`default_store_${currentStoreId}`);
          if (res && res[`default_store_${currentStoreId}`]) {
            configuredStoreName = res[`default_store_${currentStoreId}`];
          }
        } catch (e) {}
      }
      const initialFallback = info.storeNumber ? `Store ${String(info.storeNumber).padStart(2, "0")}` : (currentContainerName || "Store");
      if (!lastReportedName) {
        lastReportedName = configuredStoreName || initialFallback;
      }
      createOnPagePill(currentContainerName);
    }
  }).catch(() => {}).finally(() => {
    startMonitoring();
  });
})();
