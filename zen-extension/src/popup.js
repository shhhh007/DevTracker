function send(msg) {
  return new Promise((resolve) => {
    try {
      if (typeof browser !== "undefined") {
        Promise.resolve(browser.runtime.sendMessage(msg))
          .then((res) => resolve(res || null))
          .catch(() => resolve(null));
      } else {
        chrome.runtime.sendMessage(msg, (res) => resolve(res || null));
      }
    } catch (_) {
      resolve(null);
    }
  });
}

async function refresh() {
  const res = await send({ type: "getStatus" });
  const status = document.getElementById("status");
  const domain = document.getElementById("domain");
  if (!res || !res.ok) {
    status.textContent = "Нет связи";
    domain.textContent = "-";
    return;
  }
  status.textContent = res.enabled ? "Включено" : "Выключено";
  status.style.color = res.enabled ? "#7dd97d" : "#f08a8a";
  domain.textContent = res.currentDomain || "-";
}

document.getElementById("toggle").addEventListener("click", async () => {
  await send({ type: "toggleEnabled" });
  await refresh();
});

document.getElementById("options").addEventListener("click", () => {
  try {
    if (typeof browser !== "undefined") browser.runtime.openOptionsPage();
    else chrome.runtime.openOptionsPage();
  } catch (_) {}
});

void refresh();
