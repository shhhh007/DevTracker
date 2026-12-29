const BUILTIN_PRODUCTIVE = ["stepik.org", "github.com"];

function api() { return typeof browser !== "undefined" ? browser : chrome; }

function storageGet(keys) {
  return new Promise((resolve) => {
    try {
      if (typeof browser !== "undefined") {
        Promise.resolve(browser.storage.local.get(keys)).then((res) => resolve(res || {})).catch(() => resolve({}));
      } else {
        chrome.storage.local.get(keys, (res) => resolve(res || {}));
      }
    } catch (_) { resolve({}); }
  });
}
function storageSet(obj) {
  return new Promise((resolve) => {
    try {
      if (typeof browser !== "undefined") {
        Promise.resolve(browser.storage.local.set(obj)).then(() => resolve()).catch(() => resolve());
      } else {
        chrome.storage.local.set(obj, () => resolve());
      }
    } catch (_) { resolve(); }
  });
}

async function getDomains(data) {
  const custom = Array.isArray(data.allowedDomains) ? data.allowedDomains : [];
  return Array.from(new Set([...BUILTIN_PRODUCTIVE, ...custom]));
}

async function load() {
  const data = await storageGet(["enabled", "allowedDomains", "categories"]);
  document.getElementById("enabled").checked = data.enabled !== false;
  const domains = await getDomains(data);
  render(domains, data.categories || {});
}

function render(domains, categories) {
  const tbody = document.getElementById("list");
  tbody.innerHTML = "";
  domains.forEach((d) => {
    const isBuiltin = BUILTIN_PRODUCTIVE.includes(d);
    const tr = document.createElement("tr");
    const tdD = document.createElement("td");
    tdD.textContent = d + (isBuiltin ? " (продуктивный источник)" : "");
    const tdC = document.createElement("td");
    const sel = document.createElement("select");
    ["Documentation", "Programming tutorials", "Online courses", "Developer communities", "Other"].forEach((name) => {
      const opt = document.createElement("option");
      opt.value = name; opt.textContent = name;
      if ((categories[d] || (isBuiltin ? "Online courses" : "Other")) === name) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.addEventListener("change", async () => {
      const data = await storageGet(["categories"]);
      const cats = data.categories || {};
      cats[d] = sel.value;
      await storageSet({ categories: cats });
      markSaved();
      notify();
    });
    tdC.appendChild(sel);
    const tdR = document.createElement("td");
    if (!isBuiltin) {
      const btn = document.createElement("button");
      btn.textContent = "Удалить";
      btn.addEventListener("click", async () => {
        const data = await storageGet(["allowedDomains", "categories"]);
        const list = (data.allowedDomains || []).filter((x) => x !== d && !BUILTIN_PRODUCTIVE.includes(x));
        const cats = data.categories || {};
        delete cats[d];
        await storageSet({ allowedDomains: list, categories: cats });
        await load();
        markSaved();
        notify();
      });
      tdR.appendChild(btn);
    }
    tr.appendChild(tdD); tr.appendChild(tdC); tr.appendChild(tdR);
    tbody.appendChild(tr);
  });
}

function markSaved() {
  const el = document.getElementById("saved");
  el.textContent = "Сохранено.";
  setTimeout(() => { el.textContent = ""; }, 1500);
}

function notify() {
  try {
    if (typeof browser !== "undefined") browser.runtime.sendMessage({ type: "settingsUpdated" }).catch(() => {});
    else chrome.runtime.sendMessage({ type: "settingsUpdated" });
  } catch (_) {}
}

document.getElementById("enabled").addEventListener("change", async (e) => {
  await storageSet({ enabled: e.target.checked });
  markSaved();
  notify();
});

document.getElementById("add").addEventListener("click", async () => {
  const raw = document.getElementById("domain").value.trim().toLowerCase();
  if (!raw) return;
  const domain = raw.replace(/^https?:\/\//, "").replace(/\/.*$/, "");
  const category = document.getElementById("category").value;
  const data = await storageGet(["allowedDomains", "categories"]);
  const list = (data.allowedDomains || []).filter((x) => !BUILTIN_PRODUCTIVE.includes(x));
  if (!list.includes(domain)) list.push(domain);
  const cats = data.categories || {};
  cats[domain] = category;
  await storageSet({ allowedDomains: list, categories: cats });
  document.getElementById("domain").value = "";
  await load();
  markSaved();
  notify();
});

void load();
