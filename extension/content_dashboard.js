(function() {
  console.log("[Dashboard Content Script] Connected to Centralized Dashboard");

  window.postMessage({ type: "GRAB_BRIDGE_EXTENSION_READY" }, "*");

  // Listen for direct messages from background
  browser.runtime.onMessage.addListener((message) => {
    if (message.action === "direct_store_update" && message.store) {
      console.log("[Dashboard Content Script] Received store update:", message.store);
      window.postMessage({
        type: "STORE_DATA_UPDATED",
        store: message.store
      }, "*");
    }
  });

  // Listen for requests from dashboard to open or switch store tabs
  window.addEventListener("message", (event) => {
    if (!event.data) return;

    if (event.data.type === "OPEN_35_STORE_TABS") {
      console.log("[Dashboard Content Script] Requesting background to open 35 isolated store tabs...");
      browser.runtime.sendMessage({ action: "open_35_stores" });
    }

    if (event.data.type === "SWITCH_STORE_TAB") {
      console.log("[Dashboard Content Script] Forwarding switch/reopen tab request for:", event.data.storeId, "forceReload:", event.data.forceReload);
      browser.runtime.sendMessage({
        action: "switch_to_store_tab",
        storeId: event.data.storeId,
        storeNumber: event.data.storeNumber,
        forceReload: !!event.data.forceReload
      });
    }

    if (event.data.type === "ADD_STORES") {
      console.log("[Dashboard Content Script] Forwarding add stores request, count:", event.data.count);
      browser.runtime.sendMessage({
        action: "add_stores",
        count: event.data.count
      });
    }

    if (event.data.type === "REMOVE_STORES") {
      console.log("[Dashboard Content Script] Forwarding remove stores request:", event.data.storeIds);
      browser.runtime.sendMessage({
        action: "remove_stores",
        storeIds: event.data.storeIds
      });
    }
  });
})();
