async function updatePopup() {
  try {
    const resp = await browser.runtime.sendMessage({ action: "GET_ALL_STORES" });
    const count = resp && resp.stores ? Object.keys(resp.stores).length : 0;
    document.getElementById("connected-count").innerText = `${count} / 35 Stores Active`;
  } catch (e) {
    document.getElementById("connected-count").innerText = "Ready to Launch";
  }
}

document.getElementById("open-stores-btn").addEventListener("click", () => {
  document.getElementById("open-stores-btn").disabled = true;
  document.getElementById("open-stores-btn").innerText = "Opening 35 Tabs in 1 Window...";
  browser.runtime.sendMessage({ action: "open_35_stores" }).then(() => {
    document.getElementById("open-stores-btn").disabled = false;
    document.getElementById("open-stores-btn").innerText = "Open All 35 Store Tabs (1 Window)";
  });
});

document.getElementById("open-dash-btn").addEventListener("click", () => {
  browser.tabs.create({ url: "http://127.0.0.1:8767" });
});

updatePopup();
setInterval(updatePopup, 2000);

