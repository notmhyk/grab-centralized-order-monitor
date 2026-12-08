// Grab Merchant Order Monitor — 1 Browser Edition Controller
(function () {
  'use strict';

  let ws = null;
  let stores = [];
  let orders = [];
  let alerts = [];
  let isManagerLoggedIn = false;
  let tabsOpened = false;
  let isOpeningTabs = false;

  // DOM Elements
  const sumTotalStores = document.getElementById('sumTotalStores');
  const sumMonitoredStores = document.getElementById('sumMonitoredStores');
  const sumLoginRequired = document.getElementById('sumLoginRequired');
  const sumErrors = document.getElementById('sumErrors');
  const sumDetectedOrders = document.getElementById('sumDetectedOrders');

  const cpuUsage = document.getElementById('cpuUsage');
  const ramUsage = document.getElementById('ramUsage');
  const chromProcs = document.getElementById('chromProcs');
  const chromRam = document.getElementById('chromRam');

  const managerLoginBadge = document.getElementById('managerLoginBadge');
  const tabsStatusBadge = document.getElementById('tabsStatusBadge');
  const managerDesc = document.getElementById('managerDesc');
  const btnOpenTabs = document.getElementById('btnOpenTabs');

  const ticketsList = document.getElementById('ticketsList');
  const ticketsEmpty = document.getElementById('ticketsEmpty');
  const ticketsCount = document.getElementById('ticketsCount');

  const alertsPanel = document.getElementById('alertsPanel');
  const alertsList = document.getElementById('alertsList');
  const alertsCount = document.getElementById('alertsCount');

  const storesTableBody = document.getElementById('storesTableBody');
  const storesCount = document.getElementById('storesCount');
  const managerStoreCount = document.getElementById('managerStoreCount');
  const storesPanelTitle = document.getElementById('storesPanelTitle');

  const setupStoresModal = document.getElementById('setupStoresModal');
  const setupModalFormBody = document.getElementById('setupModalFormBody');
  const setupModalLoadingBody = document.getElementById('setupModalLoadingBody');
  const setupModalFooter = document.getElementById('setupModalFooter');
  const setupModalError = document.getElementById('setupModalError');
  const inputStoreCount = document.getElementById('inputStoreCount');
  const checkForceLogin = document.getElementById('checkForceLogin');
  const setupLoadingTitle = document.getElementById('setupLoadingTitle');
  const setupLoadingSubtitle = document.getElementById('setupLoadingSubtitle');

  const addStoresModal = document.getElementById('addStoresModal');
  const addModalFormBody = document.getElementById('addModalFormBody');
  const addModalLoadingBody = document.getElementById('addModalLoadingBody');
  const addModalFooter = document.getElementById('addModalFooter');
  const addModalError = document.getElementById('addModalError');
  const inputAddStoreCount = document.getElementById('inputAddStoreCount');
  const addCurrentCount = document.getElementById('addCurrentCount');
  const addStartNum = document.getElementById('addStartNum');
  const addLoadingTitle = document.getElementById('addLoadingTitle');
  const addLoadingSubtitle = document.getElementById('addLoadingSubtitle');

  const removeStoresModal = document.getElementById('removeStoresModal');
  const removeModalFormBody = document.getElementById('removeModalFormBody');
  const removeModalLoadingBody = document.getElementById('removeModalLoadingBody');
  const removeModalFooter = document.getElementById('removeModalFooter');
  const removeModalError = document.getElementById('removeModalError');
  const inputRemoveStoreCount = document.getElementById('inputRemoveStoreCount');
  const removeCurrentCount = document.getElementById('removeCurrentCount');
  const removeLoadingTitle = document.getElementById('removeLoadingTitle');
  const removeLoadingSubtitle = document.getElementById('removeLoadingSubtitle');

  // Remove Stores Edit Mode State
  let isRemoveMode = false;
  const for_remove_stores = new Set();
  const btnRemoveStores = document.getElementById('btnRemoveStores');
  const btnRemoveStoresText = document.getElementById('btnRemoveStoresText');
  const btnCancelRemove = document.getElementById('btnCancelRemove');
  const btnRemoveStoresBanner = document.getElementById('btnRemoveStoresBanner');
  const btnRemoveStoresBannerText = document.getElementById('btnRemoveStoresBannerText');
  const btnCancelRemoveBanner = document.getElementById('btnCancelRemoveBanner');

  function updateRemoveModeUI() {
    const count = for_remove_stores.size;
    if (isRemoveMode) {
      const label = count > 0 ? `SAVED (${count})` : 'SAVED';
      if (btnRemoveStores) {
        btnRemoveStores.style.background = '#059669';
        btnRemoveStores.style.color = '#FFFFFF';
        btnRemoveStores.style.borderColor = '#059669';
        btnRemoveStores.title = 'Click to save and remove marked stores';
      }
      if (btnRemoveStoresText) btnRemoveStoresText.textContent = label;
      if (btnCancelRemove) btnCancelRemove.style.display = 'inline-flex';

      if (btnRemoveStoresBanner) {
        btnRemoveStoresBanner.style.background = '#059669';
        btnRemoveStoresBanner.style.color = '#FFFFFF';
        btnRemoveStoresBanner.style.borderColor = '#059669';
        btnRemoveStoresBanner.title = 'Click to save and remove marked stores';
      }
      if (btnRemoveStoresBannerText) btnRemoveStoresBannerText.textContent = label;
      if (btnCancelRemoveBanner) btnCancelRemoveBanner.style.display = 'inline-flex';
    } else {
      if (btnRemoveStores) {
        btnRemoveStores.style.background = '#FEF2F2';
        btnRemoveStores.style.color = '#DC2626';
        btnRemoveStores.style.borderColor = '#DC2626';
        btnRemoveStores.title = 'Remove store tabs without restart';
      }
      if (btnRemoveStoresText) btnRemoveStoresText.innerHTML = '&minus; Remove Stores';
      if (btnCancelRemove) btnCancelRemove.style.display = 'none';

      if (btnRemoveStoresBanner) {
        btnRemoveStoresBanner.style.background = '#FEF2F2';
        btnRemoveStoresBanner.style.color = '#DC2626';
        btnRemoveStoresBanner.style.borderColor = '#FCA5A5';
        btnRemoveStoresBanner.title = 'Remove store tabs without restart';
      }
      if (btnRemoveStoresBannerText) btnRemoveStoresBannerText.innerHTML = '&minus; Remove Stores';
      if (btnCancelRemoveBanner) btnCancelRemoveBanner.style.display = 'none';
    }
  }

  // Ringtone & Alarm Audio Players
  let soundEnabled = true;
  let pendingReplay = false;
  let isUnlocked = false;

  // Grab Customer Order Ringtone (plays on NEW_ORDER_TICKET)
  const ringtoneAudio = document.getElementById('grabOrderAudio') || new Audio('/static/ringtone/Grab_Ringtone_3s.mp3');
  ringtoneAudio.preload = 'auto';
  ringtoneAudio.loop = false;

  // Store Logged Out / Closed Alarm Player (continuous soft alarm loop)
  const alarmAudio = document.getElementById('storeAlarmAudio') || new Audio('/static/ringtone/Soft%20alarm%20sound%20effect%20-%20No%20Copyright.mp3');
  alarmAudio.preload = 'auto';
  alarmAudio.loop = true;

  let isStoreAlarmActive = false;
  let isAlarmPlaying = false;

  function startStoreAlarm() {
    if (!soundEnabled) return;
    isStoreAlarmActive = true;
    if (isAlarmPlaying && !alarmAudio.paused) return;

    try {
      alarmAudio.muted = false;
      // If order ringtone is actively playing, keep alarm lower so order ticket is clearly heard
      alarmAudio.volume = (!ringtoneAudio.paused && !ringtoneAudio.ended && ringtoneAudio.currentTime > 0) ? 0.2 : 0.8;
      alarmAudio.loop = true;
      const playPromise = alarmAudio.play();
      if (playPromise !== undefined) {
        playPromise
          .then(() => {
            isAlarmPlaying = true;
          })
          .catch(err => {
            console.debug('[ALARM] Audio play waiting for user interaction:', err);
            isAlarmPlaying = false;
          });
      }
    } catch (e) {
      console.debug('[ALARM] Play error:', e);
    }
  }

  function stopStoreAlarm() {
    isStoreAlarmActive = false;
    isAlarmPlaying = false;
    try {
      alarmAudio.pause();
      alarmAudio.currentTime = 0;
    } catch (e) {}
  }

  alarmAudio.addEventListener('ended', function () {
    if (isStoreAlarmActive && soundEnabled) {
      alarmAudio.currentTime = 0;
      alarmAudio.play().catch(() => {});
    }
  });

  const soundToggleBtn = document.getElementById('soundToggleBtn');
  const soundLabel = document.getElementById('soundLabel');

  function updateSoundUI() {
    if (!soundToggleBtn) return;
    if (soundEnabled) {
      soundToggleBtn.style.background = '#10B981';
      if (soundLabel) soundLabel.textContent = 'Sound: Active';
      soundToggleBtn.title = 'Sound enabled. Click to test ringtone (Right-click to mute).';
    } else {
      soundToggleBtn.style.background = '#64748B';
      if (soundLabel) soundLabel.textContent = 'Sound: Muted';
      soundToggleBtn.title = 'Sound muted. Click to re-enable.';
    }
  }

  ringtoneAudio.addEventListener('ended', function () {
    // Restore alarm volume if alarm is active
    if (isStoreAlarmActive && isAlarmPlaying) {
      alarmAudio.volume = 0.8;
    }
    if (pendingReplay && soundEnabled) {
      pendingReplay = false;
      try {
        ringtoneAudio.currentTime = 0;
        const p = ringtoneAudio.play();
        if (p !== undefined) {
          p.catch(err => console.debug('Audio replay note:', err));
        }
      } catch (e) { }
    }
  });

  function unlockAudio() {
    if (!isUnlocked) {
      isUnlocked = true;
      try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (AudioCtx) {
          const ctx = new AudioCtx();
          if (ctx.state === 'suspended') ctx.resume();
        }
      } catch (e) {}
    }
    if (isStoreAlarmActive && soundEnabled && (!isAlarmPlaying || alarmAudio.paused)) {
      startStoreAlarm();
    }
  }
  document.addEventListener('click', unlockAudio, { once: true });
  document.addEventListener('keydown', unlockAudio, { once: true });

  if (soundToggleBtn) {
    soundToggleBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      unlockAudio();
      if (!soundEnabled) {
        soundEnabled = true;
        updateSoundUI();
        checkStoreAlarmState();
      }
      playOrderRingtone();
    });

    soundToggleBtn.addEventListener('contextmenu', function (e) {
      e.preventDefault();
      e.stopPropagation();
      unlockAudio();
      soundEnabled = !soundEnabled;
      updateSoundUI();
      if (!soundEnabled) {
        stopStoreAlarm();
      } else {
        checkStoreAlarmState();
      }
    });
  }

  let lastRingtonePlayedAt = 0;
  function playOrderRingtone() {
    if (!soundEnabled) return;
    const now = Date.now();
    if (now - lastRingtonePlayedAt < 1500) {
      return;
    }
    lastRingtonePlayedAt = now;
    try {
      ringtoneAudio.muted = false;
      ringtoneAudio.volume = 1.0;

      // Temporarily duck the store alarm volume so incoming customer order is loud & clear
      if (isStoreAlarmActive && isAlarmPlaying) {
        alarmAudio.volume = 0.2;
      }

      // If ringtone is already actively playing, queue replay when finished
      if (!ringtoneAudio.paused && !ringtoneAudio.ended && ringtoneAudio.currentTime > 0) {
        pendingReplay = true;
        return;
      }

      ringtoneAudio.currentTime = 0;
      const p = ringtoneAudio.play();
      if (p !== undefined) {
        p.catch(err => console.debug('Audio playback note:', err));
      }
    } catch (err) {
      console.debug('Ringtone trigger error:', err);
    }
  }

  function checkStoreAlarmState() {
    if (!stores || stores.length === 0) {
      stopStoreAlarm();
      return;
    }

    // Do not sound alarm while actively opening or restoring tabs
    if (isOpeningTabs) {
      stopStoreAlarm();
      return;
    }

    // Warning ringtone triggers ONLY when:
    // 1. A store account is logged out (LOGIN_REQUIRED)
    // 2. A store tab is missing/closed (CLOSED)
    // 3. The entire store browser window is missing/closed (all stores CLOSED)
    // Never trigger the warning ringtone for transient Grab in-app error popups ("Something went wrong").
    const closedStores = stores.filter(s => s.monitoring_status === 'CLOSED');
    const loginReqStores = stores.filter(s => s.login_status === 'LOGIN_REQUIRED');

    const hasProblem = (closedStores.length > 0 || loginReqStores.length > 0);

    if (hasProblem) {
      startStoreAlarm();
    } else {
      stopStoreAlarm();
    }
  }

  function openAllStoreTabs() {
    window.GrabMonitor1B.openAllTabs();
  }

  // Connect WebSocket
  function connectWebSocket() {
    // Automatically clear any 1280px Playwright viewport lock
    fetch('/api/fix-viewport', { method: 'POST' }).catch(() => { });

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws`;

    ws = new WebSocket(wsUrl);

    ws.onopen = function () {
      console.log('Connected to 1-Browser Grab Monitor WebSocket.');
    };

    ws.onmessage = function (event) {
      try {
        const msg = JSON.parse(event.data);
        handleMessage(msg);
      } catch (e) {
        console.error('Error parsing WS message:', e);
      }
    };

    ws.onclose = function () {
      console.log('WS disconnected. Reconnecting in 2 seconds...');
      setTimeout(connectWebSocket, 2000);
    };

    ws.onerror = function (err) {
      console.error('WS Error:', err);
      ws.close();
    };
  }

  function handleMessage(msg) {
    switch (msg.type) {
      case 'INIT_STATE':
        stores = msg.data.stores || [];
        orders = msg.data.orders || [];
        alerts = msg.data.alerts || [];
        isManagerLoggedIn = !!msg.data.is_manager_logged_in;
        tabsOpened = !!msg.data.tabs_opened;
        isOpeningTabs = !!msg.data.is_opening_tabs;
        updateManagerBanner();
        renderSummary();
        renderTickets();
        renderStoresTable();
        renderAlerts();
        if (msg.data.telemetry) updateTelemetry(msg.data.telemetry);
        break;

      case 'ALL_STORES_UPDATE':
        if (Array.isArray(msg.data)) {
          stores = msg.data;
        } else {
          stores = msg.data.stores || [];
          isManagerLoggedIn = !!msg.data.is_manager_logged_in;
          tabsOpened = !!msg.data.tabs_opened;
          isOpeningTabs = !!msg.data.is_opening_tabs;
        }
        updateManagerBanner();
        renderSummary();
        renderStoresTable();
        break;

      case 'STORE_UPDATE':
        const updated = msg.data;
        const idx = stores.findIndex(s => s.id === updated.id);
        if (idx !== -1) {
          stores[idx] = updated;
        } else {
          stores.push(updated);
        }
        updateManagerBanner();
        renderSummary();
        renderStoresTable();
        break;

      case 'NEW_ORDER_TICKET':
        const exists = orders.some(o => o.id === msg.data.id || (o.store_id === msg.data.store_id && o.order_reference === msg.data.order_reference));
        if (!exists) {
          orders.unshift(msg.data);
          playOrderRingtone();
          renderTickets();
          renderSummary();
        }
        break;

      case 'ORDER_ACKNOWLEDGED':
        const ackOrder = orders.find(o => o.id === msg.data.order_id);
        if (ackOrder) {
          ackOrder.acknowledged = 1;
          renderTickets();
        }
        break;

      case 'ORDER_UPDATED':
        const updOrder = msg.data;
        const oIdx = orders.findIndex(o => o.id === updOrder.id);
        if (oIdx !== -1) {
          orders[oIdx].store_name = updOrder.store_name;
          renderTickets();
        }
        break;

      case 'ORDER_RESOLVED':
        orders = orders.filter(o => {
          if (o.id === msg.data.order_id) return false;
          if (msg.data.order_reference && o.order_reference && o.order_reference.toUpperCase().trim() === msg.data.order_reference.toUpperCase().trim()) {
            if (msg.data.store_id && o.store_id === msg.data.store_id) {
              return false;
            }
          }
          return true;
        });
        renderTickets();
        renderSummary();
        break;

      case 'TELEMETRY_UPDATE':
        updateTelemetry(msg.data);
        break;

      case 'SYSTEM_ALERT':
        if (!alerts.some(a => a.id === msg.data.id || (a.alert_type === msg.data.alert_type && a.store_id === msg.data.store_id))) {
          alerts.unshift(msg.data);
          renderAlerts();
        }
        break;

      case 'ALERT_DISMISSED':
        alerts = alerts.filter(a => a.id !== msg.data.alert_id);
        renderAlerts();
        break;

      case 'ALL_ALERTS_DISMISSED':
        alerts = [];
        renderAlerts();
        break;

      default:
        break;
    }
  }

  function updateManagerBanner() {
    if (!managerLoginBadge || !btnOpenTabs) return;

    const monitoredCount = stores.filter(s => s.monitoring_status === 'MONITORING' && s.login_status === 'AUTHENTICATED').length;
    const loginReqStores = stores.filter(s => s.login_status === 'LOGIN_REQUIRED');
    const closedStores = stores.filter(s => s.monitoring_status === 'CLOSED');
    const disconnectedStores = stores.filter(s => (s.monitoring_status === 'DISCONNECTED' || s.login_status === 'DISCONNECTED') && s.monitoring_status !== 'CLOSED');
    const totalCount = stores.length;

    // Case 1: Entire store window is closed (or all stores closed)
    if (totalCount > 0 && closedStores.length === totalCount) {
      managerLoginBadge.className = 'status-badge badge-error';
      managerLoginBadge.textContent = 'Store Window Closed';
      managerDesc.innerHTML = `<span style="color: #DC2626; font-weight: 700;">Window Closed:</span> The store browser window was closed. Click <strong>"Open All ${totalCount} Store Tabs"</strong> below to restore all stores.`;
      btnOpenTabs.disabled = isOpeningTabs;
      btnOpenTabs.textContent = isOpeningTabs ? `Opening ${totalCount} Stores...` : `Open All ${totalCount} Store Tabs`;
      btnOpenTabs.className = 'btn btn-primary btn-lg';
      btnOpenTabs.onclick = () => openAllStoreTabs();
    }
    // Case 2: Partial tabs closed (e.g. some tabs exited / removed)
    else if (closedStores.length > 0) {
      const missingList = closedStores.map(s => s.id).slice(0, 6).join(', ') + (closedStores.length > 6 ? '...' : '');
      managerLoginBadge.className = 'status-badge badge-error';
      managerLoginBadge.textContent = `${closedStores.length} Tab${closedStores.length > 1 ? 's' : ''} Missing`;
      managerDesc.innerHTML = `<span style="color: #DC2626; font-weight: 700;">Tabs Missing:</span> <strong>${closedStores.length} store tab(s) (${missingList}) closed.</strong> Click "Restore Missing Tabs" to reopen only the missing store tabs.`;
      btnOpenTabs.disabled = isOpeningTabs;
      btnOpenTabs.textContent = isOpeningTabs ? 'Restoring Tabs...' : `Restore Missing Tabs (${closedStores.length})`;
      btnOpenTabs.className = 'btn btn-primary btn-lg';
      btnOpenTabs.onclick = () => openAllStoreTabs();
    }
    // Case 3: Tabs are open, but some are disconnected or not in preparing tab
    else if (disconnectedStores.length > 0) {
      const discList = disconnectedStores.map(s => s.id).slice(0, 6).join(', ') + (disconnectedStores.length > 6 ? '...' : '');
      managerLoginBadge.className = 'status-badge badge-error';
      managerLoginBadge.textContent = `${disconnectedStores.length} Disconnected`;
      managerDesc.innerHTML = `<span style="color: #DC2626; font-weight: 700;">Connection Alert:</span> <strong>${disconnectedStores.length} store tab(s) (${discList}) disconnected or not on preparing tab.</strong> Click "Reconnect" in the table to restore.`;
      btnOpenTabs.disabled = isOpeningTabs;
      btnOpenTabs.textContent = `Reconnect Disconnected (${disconnectedStores.length})`;
      btnOpenTabs.className = 'btn btn-warning btn-lg';
      btnOpenTabs.onclick = () => {
        disconnectedStores.forEach(s => window.GrabMonitor1B.focusStoreTab(s.id, null, true));
      };
    }
    // Case 4: Tabs are open but some stores require login
    else if (loginReqStores.length > 0) {
      const storeList = loginReqStores.map(s => s.id).slice(0, 6).join(', ') + (loginReqStores.length > 6 ? '...' : '');
      managerLoginBadge.className = 'status-badge badge-pending';
      managerLoginBadge.textContent = `${loginReqStores.length} Store${loginReqStores.length > 1 ? 's' : ''} Need Login`;
      managerDesc.innerHTML = `<span style="color: #C2410C; font-weight: 700;">Action Needed:</span> <strong>${loginReqStores.length} store tab(s) (${storeList}) require login.</strong> Click "Switch" in the table below to log in.`;
      btnOpenTabs.disabled = isOpeningTabs;
      btnOpenTabs.textContent = `All ${totalCount} Tabs Loaded`;
      btnOpenTabs.className = 'btn btn-secondary btn-lg';
      btnOpenTabs.onclick = () => openAllStoreTabs();
    }
    // Case 5: All stores open and actively monitoring
    else if (monitoredCount > 0 && monitoredCount === totalCount) {
      managerLoginBadge.className = 'status-badge badge-active';
      managerLoginBadge.textContent = `${monitoredCount}/${totalCount} Stores Active`;
      managerDesc.textContent = `All ${totalCount} store tabs are open and actively monitoring orders in the store browser window.`;
      btnOpenTabs.disabled = true;
      btnOpenTabs.textContent = `All ${totalCount} Tabs Loaded`;
      btnOpenTabs.className = 'btn btn-secondary btn-lg';
      btnOpenTabs.onclick = () => openAllStoreTabs();
    }
    // Case 6: Some stores monitored (default)
    else if (monitoredCount > 0) {
      managerLoginBadge.className = 'status-badge badge-active';
      managerLoginBadge.textContent = `${monitoredCount}/${totalCount} Active`;
      managerDesc.textContent = `${monitoredCount} stores authenticated and actively monitored.`;
      btnOpenTabs.disabled = true;
      btnOpenTabs.textContent = `All ${totalCount} Tabs Loaded`;
      btnOpenTabs.className = 'btn btn-secondary btn-lg';
      btnOpenTabs.onclick = () => openAllStoreTabs();
    }
    // Case 7: Initial startup / ready
    else {
      managerLoginBadge.className = 'status-badge badge-pending';
      managerLoginBadge.textContent = 'Ready';
      managerDesc.textContent = `Click "Open All ${totalCount || 30} Store Tabs" to launch the store browser.`;
      btnOpenTabs.disabled = isOpeningTabs;
      btnOpenTabs.textContent = isOpeningTabs ? 'Opening Tabs...' : `Open All ${totalCount || 30} Store Tabs`;
      btnOpenTabs.className = 'btn btn-primary btn-lg';
      btnOpenTabs.onclick = () => openAllStoreTabs();
    }

    checkStoreAlarmState();
  }

  function renderSummary() {
    const total = stores.length;
    const monitored = stores.filter(s => s.monitoring_status === 'MONITORING' && s.login_status === 'AUTHENTICATED').length;
    const loginReq = stores.filter(s => s.login_status === 'LOGIN_REQUIRED').length;
    const closedOrError = stores.filter(s => s.monitoring_status === 'ERROR' || s.monitoring_status === 'CLOSED' || s.monitoring_status === 'DISCONNECTED' || s.login_status === 'DISCONNECTED').length;
    const activeOrdersCount = orders.length;

    if (sumTotalStores) sumTotalStores.textContent = total;
    if (sumMonitoredStores) sumMonitoredStores.textContent = monitored;
    if (sumLoginRequired) sumLoginRequired.textContent = loginReq;
    if (sumErrors) sumErrors.textContent = closedOrError;
    if (sumDetectedOrders) sumDetectedOrders.textContent = activeOrdersCount;

    if (managerStoreCount) managerStoreCount.textContent = total;
    if (storesPanelTitle) storesPanelTitle.textContent = `All Stores (${total} Tabs in 1 Browser)`;
    if (storesCount) storesCount.textContent = `${total} configured`;
  }

  function renderStoresTable() {
    if (!storesTableBody) return;
    if (storesCount) storesCount.textContent = `${stores.length} configured`;

    // Clean up any stale rows not present in stores
    const activeIds = new Set(stores.map(s => `store-row-${s.id}`));
    const rows = storesTableBody.querySelectorAll('tr[id^="store-row-"]');
    rows.forEach(r => {
      if (!activeIds.has(r.id)) r.remove();
    });

    stores.forEach(store => {
      const isClosed = store.monitoring_status === 'CLOSED';
      const isDisconnected = store.monitoring_status === 'DISCONNECTED' || (store.login_status === 'DISCONNECTED' && !isClosed);
      const isLoginReq = store.login_status === 'LOGIN_REQUIRED';
      const isAuth = store.login_status === 'AUTHENTICATED' && store.monitoring_status === 'MONITORING';

      let statusBadgeClass = 'badge-pending';
      let statusBadgeText = store.login_status || 'Pending';
      let actionBtnClass = 'btn btn-sm btn-primary';
      let actionBtnText = 'Switch';
      let actionBtnTitle = "Brings browser to front and switches to this store's tab";

      if (isClosed) {
        statusBadgeClass = 'badge-error';
        statusBadgeText = 'Closed';
        actionBtnClass = 'btn btn-sm btn-danger';
        actionBtnText = 'Reopen';
        actionBtnTitle = "Tab is closed. Click to reopen this store's tab!";
      } else if (isDisconnected) {
        statusBadgeClass = 'badge-error';
        statusBadgeText = 'Disconnected';
        actionBtnClass = 'btn btn-sm btn-warning';
        actionBtnText = 'Reconnect';
        actionBtnTitle = "Store tab is disconnected or not on preparing tab. Click to reconnect!";
      } else if (isAuth) {
        statusBadgeClass = 'badge-active';
        statusBadgeText = 'Active';
        actionBtnClass = 'btn btn-sm btn-primary';
        actionBtnText = 'Switch';
        actionBtnTitle = "Store is active in preparing tab. Click to switch to tab.";
      } else if (isLoginReq) {
        statusBadgeClass = 'badge-pending';
        statusBadgeText = 'Login Needed';
        actionBtnClass = 'btn btn-sm btn-primary';
        actionBtnText = 'Switch';
        actionBtnTitle = "Login required. Click to switch to tab and log in.";
      }

      let displayName = (store.name || store.id).trim();
      if (!displayName ) {
        const m = String(store.id).match(/\d+/);
        displayName = m ? `Store ${m[0].padStart(2, "0")}` : store.id;
      }

      const rowId = `store-row-${store.id}`;
      let tr = document.getElementById(rowId);
      const isMarked = isRemoveMode && for_remove_stores.has(store.id);

      if (tr) {
        // Instant in-place DOM update (0ms, no flicker)
        tr.style.backgroundColor = isMarked ? '#FEF2F2' : '';
        const nameEl = tr.querySelector('.store-name-text');
        if (nameEl) {
          if (nameEl.textContent !== displayName) {
            nameEl.textContent = displayName;
            nameEl.title = displayName;
          }
          nameEl.style.textDecoration = isMarked ? 'line-through' : 'none';
          nameEl.style.color = isMarked ? '#DC2626' : '';
        }

        const badgeEl = tr.querySelector('.status-badge');
        if (badgeEl) {
          badgeEl.className = `status-badge ${statusBadgeClass}`;
          badgeEl.textContent = statusBadgeText;
        }

        const actEl = tr.querySelector('.col-activity');
        if (actEl && store.last_activity) {
          actEl.textContent = store.last_activity;
        }

        const actionCell = tr.querySelector('td:last-child');
        if (actionCell) {
          const btnEl = actionCell.querySelector('button:not(.btn-remove-single)');
          if (btnEl && !btnEl.textContent.includes('Switching') && !btnEl.textContent.includes('Loading')) {
            btnEl.className = actionBtnClass;
            btnEl.textContent = actionBtnText;
            btnEl.title = actionBtnTitle;
            const isReconnect = (actionBtnText === 'Reconnect');
            btnEl.onclick = () => window.GrabMonitor1B.focusStoreTab(store.id, btnEl, isReconnect);
          }

          let delBtn = actionCell.querySelector('.btn-remove-single');
          if (isRemoveMode) {
            if (!delBtn) {
              delBtn = document.createElement('button');
              delBtn.className = 'btn btn-sm btn-remove-single';
              actionCell.appendChild(delBtn);
            }
            if (isMarked) {
              delBtn.textContent = 'Undo';
              delBtn.title = `Click to unmark ${displayName}`;
              delBtn.style.cssText = 'padding: 2px 7px; font-size: 11px; margin-left: 6px; color: #475569; background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; cursor: pointer; font-weight: 600;';
            } else {
              delBtn.innerHTML = '&times;';
              delBtn.title = `Mark ${displayName} for removal`;
              delBtn.style.cssText = 'padding: 2px 8px; font-size: 13px; margin-left: 6px; color: #DC2626; background: #FEF2F2; border: 1px solid #FECACA; border-radius: 4px; cursor: pointer; font-weight: bold; line-height: 1.2;';
            }
            delBtn.onclick = () => window.GrabMonitor1B.toggleMarkForRemoval(store.id);
          } else if (delBtn) {
            delBtn.remove();
          }
        }
      } else {
        tr = document.createElement('tr');
        tr.id = rowId;
        if (isMarked) tr.style.backgroundColor = '#FEF2F2';
        const isReconnect = (actionBtnText === 'Reconnect');
        let removeBtnHtml = '';
        if (isRemoveMode) {
          if (isMarked) {
            removeBtnHtml = `<button class="btn btn-sm btn-remove-single" onclick="window.GrabMonitor1B.toggleMarkForRemoval('${store.id}')" title="Click to unmark ${escapeHtml(displayName)}" style="padding: 2px 7px; font-size: 11px; margin-left: 6px; color: #475569; background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; cursor: pointer; font-weight: 600;">Undo</button>`;
          } else {
            removeBtnHtml = `<button class="btn btn-sm btn-remove-single" onclick="window.GrabMonitor1B.toggleMarkForRemoval('${store.id}')" title="Mark ${escapeHtml(displayName)} for removal" style="padding: 2px 8px; font-size: 13px; margin-left: 6px; color: #DC2626; background: #FEF2F2; border: 1px solid #FECACA; border-radius: 4px; cursor: pointer; font-weight: bold; line-height: 1.2;">&times;</button>`;
          }
        }
        tr.innerHTML = `
          <td class="store-cell">
            <div class="store-info-flex">
              <span class="store-id-pill">${store.id}</span>
              <span class="store-name-text" title="${escapeHtml(displayName)}" style="${isMarked ? 'text-decoration: line-through; color: #DC2626;' : ''}">${escapeHtml(displayName)}</span>
            </div>
          </td>
          <td style="text-align: center;"><span class="status-badge ${statusBadgeClass}">${statusBadgeText}</span></td>
          <td class="col-activity" style="color: #64748B; font-size: 11px; text-align: center;">${store.last_activity || 'Never'}</td>
          <td style="text-align: center; white-space: nowrap;">
            <button class="${actionBtnClass}" onclick="window.GrabMonitor1B.focusStoreTab('${store.id}', this, ${isReconnect})" title="${actionBtnTitle}">
              ${actionBtnText}
            </button>
            ${removeBtnHtml}
          </td>
        `;
        storesTableBody.appendChild(tr);
      }
    });
  }

  function renderTickets() {
    if (!ticketsList) return;
    ticketsList.innerHTML = '';

    if (ticketsCount) ticketsCount.textContent = `${orders.length} pending`;

    if (orders.length === 0) {
      if (ticketsEmpty) {
        ticketsEmpty.style.display = 'block';
        ticketsList.appendChild(ticketsEmpty);
      }
      return;
    }

    if (ticketsEmpty) ticketsEmpty.style.display = 'none';

    orders.forEach(order => {
      const card = document.createElement('div');
      card.className = `ticket-card ${order.acknowledged ? 'acknowledged' : 'new'}`;

      const timeStr = order.detected_at ? new Date(order.detected_at).toLocaleTimeString() : '';

      // Ensure store name is never "Loading..." on the ticket card
      let displayStoreName = order.store_name;
      if (!displayStoreName || displayStoreName.toLowerCase().includes('loading') || displayStoreName.toLowerCase().startsWith('store_')) {
        const found = stores.find(s => s.id === order.store_id);
        if (found && found.name && !found.name.toLowerCase().includes('loading') && !found.name.toLowerCase().startsWith('store_')) {
          displayStoreName = found.name;
        } else {
          displayStoreName = order.store_id;
        }
      }

      card.innerHTML = `
        <div class="ticket-info">
          <div class="ticket-store-title">${escapeHtml(displayStoreName)}</div>
          <div class="ticket-order-meta">
            <span class="ticket-order-badge">${escapeHtml(order.order_reference)}</span>
            <span class="ticket-store-id">(${escapeHtml(order.store_id)})</span>
            <span class="ticket-time">${timeStr}</span>
          </div>
        </div>
        <div class="ticket-actions">
          <button class="btn btn-primary" onclick="window.GrabMonitor1B.focusStoreTab('${order.store_id}')">
            View Store Tab
          </button>
          <button class="btn btn-secondary" onclick="window.GrabMonitor1B.resolveOrder(${order.id})">
            Done
          </button>
        </div>
      `;

      ticketsList.appendChild(card);
    });
  }

  function renderAlerts() {
    if (!alertsPanel || !alertsList) return;
    if (alerts.length === 0) {
      alertsPanel.style.display = 'none';
      return;
    }

    alertsPanel.style.display = 'block';
    alertsList.innerHTML = '';
    if (alertsCount) alertsCount.textContent = `${alerts.length} active`;

    alerts.forEach(alert => {
      const el = document.createElement('div');
      el.className = `alert-item severity-${alert.severity || 'warning'}`;
      el.innerHTML = `
        <div style="flex: 1;">
          <strong>[${escapeHtml(alert.alert_type)}]</strong> ${escapeHtml(alert.message)}
          <span style="font-size: 10px; color: #64748B; margin-left: 8px;">${alert.created_at ? new Date(alert.created_at).toLocaleTimeString() : ''}</span>
        </div>
        <button class="btn btn-sm" onclick="window.GrabMonitor1B.dismissAlert(${alert.id})">Dismiss</button>
      `;
      alertsList.appendChild(el);
    });
  }

  function updateTelemetry(data) {
    if (cpuUsage && data.cpu_percent !== undefined) cpuUsage.textContent = `${data.cpu_percent}%`;
    if (ramUsage && data.ram_used_gb !== undefined && data.ram_total_gb !== undefined) {
      ramUsage.textContent = `${data.ram_used_gb} / ${data.ram_total_gb} GB (${data.ram_percent}%)`;
    }
    if (chromProcs && data.chromium_processes !== undefined) chromProcs.textContent = `${data.chromium_processes} procs`;
    if (chromRam && data.chromium_ram_mb !== undefined) chromRam.textContent = `${data.chromium_ram_mb} MB`;
  }

  function escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  // Window API
  window.GrabMonitor1B = {
    openSetupModal: function () {
      if (!setupStoresModal) return;
      if (inputStoreCount) inputStoreCount.value = stores.length || 30;
      if (setupModalError) {
        setupModalError.style.display = 'none';
        setupModalError.textContent = '';
      }
      if (setupModalFormBody) setupModalFormBody.style.display = 'block';
      if (setupModalLoadingBody) setupModalLoadingBody.style.display = 'none';
      if (setupModalFooter) setupModalFooter.style.display = 'flex';
      setupStoresModal.style.display = 'flex';
      if (inputStoreCount) {
        setTimeout(() => inputStoreCount.focus(), 60);
      }
    },
    closeSetupModal: function () {
      if (!setupStoresModal) return;
      setupStoresModal.style.display = 'none';
    },
    submitCreateStores: function () {
      if (!inputStoreCount) return;
      const count = parseInt(inputStoreCount.value, 10);
      if (isNaN(count) || count < 1 || count > 100) {
        if (setupModalError) {
          setupModalError.style.display = 'block';
          setupModalError.textContent = 'Please enter a valid number of stores between 1 and 100.';
        }
        return;
      }

      const forceLogin = checkForceLogin ? checkForceLogin.checked : true;

      // Show loading state
      if (setupModalFormBody) setupModalFormBody.style.display = 'none';
      if (setupModalFooter) setupModalFooter.style.display = 'none';
      if (setupModalLoadingBody) setupModalLoadingBody.style.display = 'block';
      if (setupLoadingTitle) setupLoadingTitle.textContent = `Creating ${count} Store Profiles & Tabs...`;
      if (setupLoadingSubtitle) setupLoadingSubtitle.textContent = `Generating isolated Firefox containers, writing session, and launching ${count} tabs in Window 2. Please wait...`;

      fetch('/api/setup/create-stores', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          store_count: count,
          force_login: forceLogin
        })
      })
      .then(res => {
        if (!res.ok) {
          return res.json().then(j => { throw new Error(j.detail || 'Server returned error ' + res.status); });
        }
        return res.json();
      })
      .then(data => {
        if (setupLoadingTitle) setupLoadingTitle.textContent = 'Setup Complete!';
        if (setupLoadingSubtitle) setupLoadingSubtitle.textContent = `Successfully created ${count} store profiles & tabs. Window 2 is now loading the Grab Merchant login page.`;
        setTimeout(() => {
          window.GrabMonitor1B.closeSetupModal();
        }, 1400);
      })
      .catch(err => {
        if (setupModalLoadingBody) setupModalLoadingBody.style.display = 'none';
        if (setupModalFormBody) setupModalFormBody.style.display = 'block';
        if (setupModalFooter) setupModalFooter.style.display = 'flex';
        if (setupModalError) {
          setupModalError.style.display = 'block';
          setupModalError.textContent = `Failed to create stores: ${err.message}`;
        }
      });
    },
    openAddStoresModal: function () {
      const curCount = stores.length;
      if (addCurrentCount) addCurrentCount.textContent = curCount;
      if (addStartNum) addStartNum.textContent = curCount + 1;
      if (inputAddStoreCount) inputAddStoreCount.value = 1;
      if (addModalFormBody) addModalFormBody.style.display = 'block';
      if (addModalLoadingBody) addModalLoadingBody.style.display = 'none';
      if (addModalFooter) addModalFooter.style.display = 'flex';
      if (addModalError) {
        addModalError.style.display = 'none';
        addModalError.textContent = '';
      }
      if (addStoresModal) addStoresModal.style.display = 'flex';
    },
    closeAddStoresModal: function () {
      if (addStoresModal) addStoresModal.style.display = 'none';
    },
    submitAddStores: function () {
      const count = parseInt(inputAddStoreCount ? inputAddStoreCount.value : '1', 10);
      if (isNaN(count) || count < 1 || count > 50) {
        if (addModalError) {
          addModalError.style.display = 'block';
          addModalError.textContent = 'Please enter a valid count between 1 and 50.';
        }
        return;
      }
      if (addModalFormBody) addModalFormBody.style.display = 'none';
      if (addModalFooter) addModalFooter.style.display = 'none';
      if (addModalLoadingBody) addModalLoadingBody.style.display = 'block';
      if (addLoadingTitle) addLoadingTitle.textContent = `Adding ${count} Store Profile${count > 1 ? 's' : ''}...`;
      if (addLoadingSubtitle) addLoadingSubtitle.textContent = `Appending isolated Firefox container tabs to live session with zero restart. Please wait...`;

      // 1. Direct extension message for instant tab creation
      window.postMessage({ type: "ADD_STORES", count: count }, "*");

      // 2. Backend API call to update stores.json, containers.json, browser_manager sessions
      fetch('/api/setup/add-stores', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ count: count })
      })
      .then(res => {
        if (!res.ok) {
          return res.json().then(j => { throw new Error(j.detail || 'Server error ' + res.status); });
        }
        return res.json();
      })
      .then(data => {
        if (addLoadingTitle) addLoadingTitle.textContent = 'Stores Added!';
        if (addLoadingSubtitle) addLoadingSubtitle.textContent = `Successfully added ${count} new store profile(s). Existing stores remain completely untouched. Total stores: ${data.total_stores || (stores.length + count)}.`;
        setTimeout(() => {
          window.GrabMonitor1B.closeAddStoresModal();
        }, 1200);
      })
      .catch(err => {
        if (addModalLoadingBody) addModalLoadingBody.style.display = 'none';
        if (addModalFormBody) addModalFormBody.style.display = 'block';
        if (addModalFooter) addModalFooter.style.display = 'flex';
        if (addModalError) {
          addModalError.style.display = 'block';
          addModalError.textContent = `Failed to add stores: ${err.message}`;
        }
      });
    },
    toggleRemoveMode: function () {
      if (!isRemoveMode) {
        isRemoveMode = true;
        for_remove_stores.clear();
        updateRemoveModeUI();
        renderStoresTable();
      } else {
        window.GrabMonitor1B.saveRemoveStores();
      }
    },
    cancelRemoveMode: function () {
      isRemoveMode = false;
      for_remove_stores.clear();
      updateRemoveModeUI();
      renderStoresTable();
    },
    toggleMarkForRemoval: function (storeId) {
      const st = stores.find(s => s.id === storeId);
      const displayName = st ? (st.name || st.id) : storeId;

      if (for_remove_stores.has(storeId)) {
        for_remove_stores.delete(storeId);
      } else {
        if (confirm(`Are you sure you want to mark "${displayName}" for removal?\n\nIt will be permanently removed when you click SAVED.`)) {
          for_remove_stores.add(storeId);
        }
      }
      updateRemoveModeUI();
      renderStoresTable();
    },
    saveRemoveStores: function () {
      const count = for_remove_stores.size;
      if (count === 0) {
        window.GrabMonitor1B.cancelRemoveMode();
        return;
      }

      if (stores.length - count < 1) {
        alert('Cannot remove all stores: at least 1 store is required.');
        return;
      }

      if (!confirm(`Permanently remove ${count} selected store(s)?\n\nThis will close their tabs in Firefox and delete their containers. Remaining stores will stay active and untouched.`)) {
        return;
      }

      const storeIds = Array.from(for_remove_stores);
      if (btnRemoveStoresText) btnRemoveStoresText.textContent = 'Saving...';
      if (btnRemoveStoresBannerText) btnRemoveStoresBannerText.textContent = 'Saving...';
      if (btnRemoveStores) btnRemoveStores.disabled = true;
      if (btnRemoveStoresBanner) btnRemoveStoresBanner.disabled = true;

      // 1. Direct extension message for instant tab removal
      window.postMessage({ type: "REMOVE_STORES", storeIds: storeIds }, "*");

      // 2. Backend API call to update stores.json, containers.json, browser_manager sessions
      fetch('/api/setup/remove-stores', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ store_ids: storeIds })
      })
      .then(res => {
        if (!res.ok) {
          return res.json().then(j => { throw new Error(j.detail || 'Server error ' + res.status); });
        }
        return res.json();
      })
      .then(data => {
        console.log(`Successfully removed ${count} stores:`, data);
        isRemoveMode = false;
        for_remove_stores.clear();
        updateRemoveModeUI();
        renderStoresTable();
      })
      .catch(err => {
        alert(`Failed to remove stores: ${err.message}`);
        updateRemoveModeUI();
      })
      .finally(() => {
        if (btnRemoveStores) btnRemoveStores.disabled = false;
        if (btnRemoveStoresBanner) btnRemoveStoresBanner.disabled = false;
      });
    },
    testAlarm: function () {
      startStoreAlarm();
    },
    stopAlarm: function () {
      stopStoreAlarm();
    },
    focusLoginTab: function () {
      fetch('/api/manager/open-login', { method: 'POST' }).catch(console.error);
    },
    snapSideBySide: function () {
      fetch('/api/windows/snap-side-by-side', { method: 'POST' }).catch(console.error);
    },
    openAllTabs: function () {
      isOpeningTabs = true;
      stopStoreAlarm();
      if (btnOpenTabs) {
        btnOpenTabs.disabled = true;
        btnOpenTabs.textContent = 'Opening / Restoring Tabs...';
      }
      // Direct extension trigger via content script
      window.postMessage({ type: "OPEN_35_STORE_TABS" }, "*");
      // Backend trigger to ensure Firefox process is alive & handle side-by-side dock
      fetch('/api/manager/open-tabs', { method: 'POST' })
        .then(res => res.json())
        .then(data => console.log('Open/restore tabs response:', data))
        .catch(err => {
          console.error('Open tabs error:', err);
          if (btnOpenTabs) {
            btnOpenTabs.disabled = false;
            updateManagerBanner();
          }
        });
    },
    focusStoreTab: function (storeId, btnEl, forceReload) {
      if (btnEl) {
        const orig = btnEl.textContent;
        btnEl.textContent = forceReload ? 'Loading...' : 'Switching...';
        setTimeout(() => { btnEl.textContent = orig; }, 1200);
      }
      let num = null;
      const m = String(storeId).match(/\d+/);
      if (m) num = parseInt(m[0], 10);
      window.postMessage({ type: "SWITCH_STORE_TAB", storeId: storeId, storeNumber: num, forceReload: !!forceReload }, "*");
      fetch(`/api/stores/${storeId}/focus?forceReload=${!!forceReload}`, { method: 'POST' }).catch(console.error);
    },
    resolveOrder: function (orderId) {
      orders = orders.filter(o => o.id !== orderId);
      renderTickets();
      renderSummary();
      fetch(`/api/orders/${orderId}/resolve`, { method: 'POST' }).catch(console.error);
    },
    dismissAlert: function (alertId) {
      fetch(`/api/alerts/${alertId}/dismiss`, { method: 'POST' }).catch(console.error);
    },
    dismissAllAlerts: function () {
      fetch('/api/alerts/dismiss-all', { method: 'POST' }).catch(console.error);
    },
    toggleSettingsMenu: function (forceState) {
      const panel = document.getElementById('settingsMenuPanel');
      const toggleBtn = document.getElementById('btnSettingsToggle');
      if (!panel) return;
      const shouldOpen = (typeof forceState === 'boolean') ? forceState : !panel.classList.contains('open');
      panel.classList.toggle('open', shouldOpen);
      if (toggleBtn) {
        toggleBtn.classList.toggle('active', shouldOpen);
        toggleBtn.setAttribute('aria-expanded', shouldOpen ? 'true' : 'false');
      }
    },
    shutdownSystem: function () {
      if (!confirm('Shut down Centralized Order System?\n\nThis will close the Dashboard, all Store tabs, and stop the background server cleanly.')) {
        return;
      }
      stopStoreAlarm();
      const btn = document.getElementById('btnShutdownSystem');
      if (btn) {
        btn.disabled = true;
        btn.textContent = 'Shutting Down...';
      }
      fetch('/api/system/shutdown', { method: 'POST', keepalive: true }).catch(() => {});
    }
  };

  connectWebSocket();
})();

