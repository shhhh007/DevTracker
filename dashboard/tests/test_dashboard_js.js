"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const appPath = path.resolve(__dirname, "..", "app.js");
const code = fs.readFileSync(appPath, "utf8");

const elements = {};
function makeEl(id) {
  return {
    id,
    children: [],
    _innerHTML: "",
    set innerHTML(v) {
      this._innerHTML = String(v);
      if (v === "") this.children = [];
    },
    get innerHTML() {
      return this._innerHTML;
    },
    appendChild(child) {
      this.children.push(child);
    },
    addEventListener() {},
    textContent: "",
    value: "",
    checked: false,
    style: {},
    dataset: {},
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
  };
}

const chartsCreated = [];
class FakeChart {
  constructor(ctx, config) {
    this.config = config;
    chartsCreated.push(config);
  }
  destroy() {}
}

let mockData = {
  domains: { domains: [] },
  websites: { websites: [] },
  projects: { projects: [] },
};

const sandbox = {
  console,
  Chart: FakeChart,
  fetch: async (url) => ({
    ok: true,
    status: 200,
    text: async () => {
      if (String(url).includes("/api/stats/domains")) return JSON.stringify(mockData.domains);
      if (String(url).includes("/api/websites")) return JSON.stringify(mockData.websites);
      if (String(url).includes("/api/stats/projects")) return JSON.stringify(mockData.projects);
      return JSON.stringify({});
    },
  }),
  document: {
    getElementById(id) {
      if (!elements[id]) elements[id] = makeEl(id);
      return elements[id];
    },
    createElement(tag) {
      return makeEl("created-" + tag);
    },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    addEventListener() {},
  },
  setInterval() { return 1; },
  clearInterval() {},
  setTimeout() { return 1; },
  clearTimeout() {},
};
sandbox.window = sandbox;

const context = vm.createContext(sandbox);
vm.runInContext(code, context);

(async () => {
  mockData = {
    domains: {
      domains: [
        { domain: "chatgpt.com", total_seconds: 1250, productive: false },
        { domain: "github.com", total_seconds: 300, productive: true },
        { domain: "stepik.org", total_seconds: 120, productive: true },
      ],
    },
    websites: { websites: [{ domain: "manual-only.org", category: "Documentation", enabled: true }] },
    projects: {
      projects: [
        { name: "DevTracker", total_seconds: 600 },
        { name: "Без проекта", total_seconds: 300 },
      ],
    },
  };

  await vm.runInContext("loadBrowser()", context);

  const dRows = elements["domainsTable"].children.map((c) => c.innerHTML);
  assert.equal(dRows.length, 3, "domainsTable must show the 3 real domains from API, not hardcoded sites");
  const allDomHtml = dRows.join("\n");
  assert.ok(allDomHtml.includes("chatgpt.com"), "chatgpt.com must appear in visit stats table");
  assert.ok(allDomHtml.includes("20 мин 50 сек"), "chatgpt.com time must be formatted (1250s)");
  assert.ok(allDomHtml.includes("не учитывается в продуктивном"), "chatgpt.com marked non-productive");
  assert.ok(allDomHtml.includes("github.com") && allDomHtml.includes("продуктивный (учитывается)"));
  assert.ok(!allDomHtml.includes("manual-only.org"), "websites reference entries must NOT be mixed into visit stats");

  const wHtml = elements["websitesTable"].children.map((c) => c.innerHTML).join("\n");
  assert.ok(wHtml.includes("manual-only.org") && wHtml.includes("Documentation"));
  assert.ok(!wHtml.includes("chatgpt.com"), "websites reference table stays separate from visit domains");

  assert.ok(
    elements["browserSummary"].textContent.includes("27 мин 50 сек") &&
      elements["browserSummary"].textContent.includes("7 мин"),
    "browser summary shows aggregate times: " + elements["browserSummary"].textContent
  );

  const domChart = chartsCreated[chartsCreated.length - 1];
  assert.deepEqual(Array.from(domChart.data.labels), ["chatgpt.com", "github.com", "stepik.org"]);
  assert.deepEqual(Array.from(domChart.data.datasets[0].backgroundColor), ["#8892b0", "#4fd1a5", "#4fd1a5"]);

  await vm.runInContext("loadProjects()", context);
  const pHtml = elements["projectsTable"].children.map((c) => c.innerHTML).join("\n");
  assert.ok(pHtml.includes("DevTracker") && pHtml.includes("Без проекта"));

  // Empty state must render cleanly without throwing.
  mockData = { domains: { domains: [] }, websites: { websites: [] }, projects: { projects: [] } };
  await vm.runInContext("loadBrowser()", context);
  await vm.runInContext("loadProjects()", context);
  assert.ok(elements["domainsTable"].innerHTML.includes("Пока нет интервалов"));
  assert.ok(elements["websitesTable"].innerHTML.includes("Справочник пуст"));
  assert.ok(elements["projectsTable"].innerHTML.includes("Пока нет данных"));

  console.log("ALL DASHBOARD JS CHECKS PASSED");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
