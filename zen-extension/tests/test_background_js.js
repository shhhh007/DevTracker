const fs = require('fs');
const vm = require('vm');
const path = require('path');

const code = fs.readFileSync(path.resolve(__dirname, '../src/background.js'), 'utf8');

function makeEnv(mode) {
  const sent = [];
  const listeners = { activated: [], updated: [], removed: [], focusChanged: [], idle: [], message: [], alarm: [] };
  const store = { apiToken: 'custom-token-123', enabled: true };
  let focusedWin = { id: 1, focused: true, incognito: false };
  let activeTab = { id: 10, windowId: 1, url: 'https://stepik.org/lesson/1', active: true };

  const strict = (fn, maxArgs) => function (...args) {
    if (args.length > maxArgs) throw new TypeError(`Strict browser API: max ${maxArgs} args, got ${args.length}`);
    return Promise.resolve(fn.apply(this, args));
  };
  const cbWrap = (fn, maxArgs) => function (...args) {
    const cb = args[args.length - 1];
    const params = typeof cb === 'function' ? args.slice(0, -1) : args;
    const res = fn.apply(this, params);
    if (typeof cb === 'function') cb(res);
  };

  const storageGetRaw = (keys) => {
    const res = {};
    for (const k of keys) if (store[k] !== undefined) res[k] = store[k];
    return res;
  };
  const storageSetRaw = (obj) => { Object.assign(store, obj); return undefined; };

  const storageObj = mode === 'firefox'
    ? { local: { get: strict(storageGetRaw, 1), set: strict(storageSetRaw, 1) } }
    : { local: { get: cbWrap(storageGetRaw), set: cbWrap(storageSetRaw) } };

  const apiObj = {
    storage: storageObj,
    windows: {
      WINDOW_ID_NONE: -1,
      getLastFocused: mode === 'firefox' ? strict(() => focusedWin, 0) : cbWrap(() => focusedWin),
      onFocusChanged: { addListener(fn) { listeners.focusChanged.push(fn); } }
    },
    tabs: {
      query: mode === 'firefox' ? strict(() => [activeTab], 1) : cbWrap(() => [activeTab]),
      onActivated: { addListener(fn) { listeners.activated.push(fn); } },
      onUpdated: { addListener(fn) { listeners.updated.push(fn); } },
      onRemoved: { addListener(fn) { listeners.removed.push(fn); } }
    },
    idle: {
      setDetectionInterval() {},
      onStateChanged: { addListener(fn) { listeners.idle.push(fn); } }
    },
    runtime: {
      onMessage: { addListener(fn) { listeners.message.push(fn); } },
      sendMessage: mode === 'firefox' ? strict(() => ({}), 1) : cbWrap(() => ({}))
    },
    alarms: {
      create() {},
      onAlarm: { addListener(fn) { listeners.alarm.push(fn); } }
    }
  };

  async function fakeFetch(url, opts) {
    sent.push({ url, opts, body: JSON.parse(opts.body) });
    return { ok: true, status: 200 };
  }

  const sandbox = {
    fetch: fakeFetch,
    URL,
    Date,
    JSON,
    Set,
    console,
    setTimeout,
    clearTimeout
  };
  if (mode === 'firefox') sandbox.browser = apiObj;
  else sandbox.chrome = apiObj;

  vm.createContext(sandbox);
  vm.runInContext(code, sandbox);

  return {
    sent,
    listeners,
    store,
    setWin(w) { focusedWin = w; },
    setTab(t) { activeTab = t; },
    async fire(fnList, ...args) {
      for (const fn of fnList) fn(...args);
      await new Promise(r => setTimeout(r, 30));
    },
    async sendMsg(msg) {
      return new Promise((resolve) => {
        for (const fn of listeners.message) {
          const ret = fn(msg, {}, (res) => resolve(res));
          if (ret && typeof ret.then === 'function') ret.then(resolve);
        }
      });
    },
    async sleep(ms) { await new Promise(r => setTimeout(r, ms)); }
  };
}

async function runSuite(mode) {
  const tag = mode === 'firefox' ? '[Zen/Firefox browser.*]' : '[Chrome chrome.*]';
  const env = makeEnv(mode);
  await env.sleep(60);

  // 1. Startup: active tab of focused normal window -> focus stepik.org with custom stored token
  const focusEvents = env.sent.filter(s => s.body.type === 'focus');
  if (!focusEvents.length) throw new Error(tag + ' no focus event sent on startup');
  const first = focusEvents[0];
  if (first.url !== 'http://127.0.0.1:8765/api/event') throw new Error(tag + ' wrong url ' + first.url);
  if (first.opts.headers['X-API-Key'] !== 'custom-token-123') throw new Error(tag + ' stored apiToken not used: ' + first.opts.headers['X-API-Key']);
  if (first.body.domain !== 'stepik.org' || first.body.process !== 'zen.exe') throw new Error(tag + ' bad body ' + JSON.stringify(first.body));
  if ('url' in first.body) throw new Error(tag + ' full URL must NOT be sent, only domain: ' + JSON.stringify(first.body));
  console.log(`${tag} [OK] Sends Stepik active-tab domain to localhost with stored apiToken and process=zen.exe`);

  // 2. Tab switch to GitHub
  env.setTab({ id: 11, windowId: 1, url: 'https://gist.github.com/user/abc', active: true });
  await env.fire(env.listeners.activated, { tabId: 11, windowId: 1 });
  const gh = env.sent.filter(s => s.body.type === 'focus' && s.body.domain === 'gist.github.com');
  if (!gh.length) throw new Error(tag + ' no github focus event');
  console.log(`${tag} [OK] Tab activation updates domain (subdomain preserved)`);

  // 3. Private/incognito window -> stop, no focus of private URL
  env.setWin({ id: 2, focused: true, incognito: true });
  env.setTab({ id: 12, windowId: 2, url: 'https://stepik.org/private-lesson', active: true, incognito: true });
  env.sent.length = 0;
  await env.fire(env.listeners.focusChanged, 2);
  if (env.sent.some(s => s.body.type === 'focus')) throw new Error(tag + ' focus sent for incognito!');
  if (!env.sent.some(s => s.body.type === 'stop')) throw new Error(tag + ' no stop sent on private window');
  console.log(`${tag} [OK] Private/incognito window stops tracking, never sends private URL/domain`);

  // 4. Window blur -> stop, no focus
  env.sent.length = 0;
  await env.fire(env.listeners.focusChanged, -1);
  if (env.sent.some(s => s.body.type === 'focus')) throw new Error(tag + ' focus sent on window blur');
  if (!env.sent.some(s => s.body.type === 'stop')) throw new Error(tag + ' no stop on window blur');
  console.log(`${tag} [OK] Window blur stops tracking`);

  // 5. Browser idle -> stop; active -> resume
  env.setWin({ id: 1, focused: true, incognito: false });
  env.setTab({ id: 13, windowId: 1, url: 'https://github.com/', active: true });
  env.sent.length = 0;
  await env.fire(env.listeners.idle, 'idle');
  if (!env.sent.some(s => s.body.type === 'stop')) throw new Error(tag + ' no stop on browser idle');
  env.sent.length = 0;
  await env.fire(env.listeners.idle, 'active');
  if (!env.sent.some(s => s.body.type === 'focus' && s.body.domain === 'github.com')) throw new Error(tag + ' no resume on browser active');
  console.log(`${tag} [OK] Browser idle stops tracking; active resumes`);

  // 6. onMessage getStatus + toggleEnabled + settings persistence
  const st = await env.sendMsg({ type: 'getStatus' });
  if (!st || !st.ok || st.currentDomain !== 'github.com' || st.productiveDomain !== true) throw new Error(tag + ' bad getStatus ' + JSON.stringify(st));
  const tg = await env.sendMsg({ type: 'toggleEnabled' });
  if (!tg || tg.enabled !== false) throw new Error(tag + ' toggle failed ' + JSON.stringify(tg));
  if (env.store.enabled !== false) throw new Error(tag + ' enabled not persisted to storage');
  console.log(`${tag} [OK] Runtime messages (getStatus, toggleEnabled) work via Promise/callback and persist storage`);

  // 7. Enforce localhost-only backend URL even if storage contains external URL
  await env.sendMsg({ type: 'toggleEnabled' }); // back on
  env.store.backendUrl = 'https://evil.example.com';
  env.sent.length = 0;
  await env.fire(env.listeners.activated, { tabId: 13, windowId: 1 });
  if (env.sent.some(s => String(s.url).includes('evil.example.com'))) throw new Error(tag + ' sent data to non-localhost URL!');
  console.log(`${tag} [OK] Refuses to send events to non-localhost backendUrl`);
}

(async () => {
  await runSuite('firefox');
  await runSuite('chrome');
  console.log('ALL ZEN EXTENSION LOGIC CHECKS PASSED (BOTH BROWSER APIS)');
})().catch(e => { console.error(e); process.exit(1); });
