const API = '';
const state = { charts: {}, config: null };

function $(id) { return document.getElementById(id); }
function fmtHm(seconds) {
  seconds = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h} ч ${m} мин`;
  return `${m} мин`;
}
function fmtDuration(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0));
  if (s < 60) return `${s} сек`;
  if (s < 3600) {
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return rem ? `${m} мин ${rem} сек` : `${m} мин`;
  }
  return fmtHm(s);
}
function fmtClock(d) { return d.toLocaleString('ru-RU', { weekday: 'short', day: '2-digit', month: 'long', hour: '2-digit', minute: '2-digit' }); }
function todayIso() {
  const d = new Date();
  const off = d.getTimezoneOffset();
  const local = new Date(d.getTime() - off * 60000);
  return local.toISOString().slice(0,10);
}
async function api(path, opts = {}) {
  const res = await fetch(API + path, { headers: { 'Content-Type': 'application/json', ...(opts.headers||{}) }, ...opts });
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { raw: text }; }
  if (!res.ok) throw new Error((data && data.detail) || res.statusText || 'Request failed');
  return data;
}

function setClock() { $('clock').textContent = fmtClock(new Date()); }

function showPage(name) {
  document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.id === `page-${name}`));
  document.querySelectorAll('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.page === name));
  const titles = {
    overview: ['Обзор', 'Сводка за сегодня и текущая активность.'],
    activity: ['Активность', 'Таймлайн и динамика по дням.'],
    projects: ['Проекты', 'Распределение времени по проектам.'],
    browser: ['Браузер', 'Продуктивное время учитывается только для stepik.org и github.com (включая поддомены).'],
    weekly: ['Неделя', 'Сводка за последние 7 дней.'],
    ai: ['AI-анализ', 'Рекомендации на основе агрегированной статистики.'],
    settings: ['Настройки', 'Отслеживание, сайты и интеграции.'],
  };
  const t = titles[name] || [name, ''];
  $('pageTitle').textContent = t[0];
  $('pageSubtitle').textContent = t[1];
}

function destroyChart(name) { if (state.charts[name]) { state.charts[name].destroy(); delete state.charts[name]; } }
function makeChart(name, ctx, config) {
  destroyChart(name);
  if (typeof Chart === 'undefined') { return null; }
  state.charts[name] = new Chart(ctx, config);
  return state.charts[name];
}

function last7DaysSeries(days) {
  const map = new Map(days.map(d => [d.date, d]));
  const out = [];
  const now = new Date();
  for (let i = 6; i >= 0; i--) {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
    const iso = new Date(d.getTime() - d.getTimezoneOffset()*60000).toISOString().slice(0,10);
    const row = map.get(iso) || { date: iso, total_seconds: 0, vs_code_seconds: 0, browser_seconds: 0, powershell_seconds: 0, stepik_seconds: 0, github_seconds: 0 };
    out.push(row);
  }
  return out;
}

async function loadOverview() {
  const [summary, daily, config] = await Promise.all([
    api('/api/stats/summary'),
    api('/api/stats/daily'),
    api('/api/config'),
  ]);
  state.config = config;
  const days = daily.days || [];
  const today = days.find(d => d.date === todayIso()) || { total_seconds:0, vs_code_seconds:0, browser_seconds:0, powershell_seconds:0, stepik_seconds:0, github_seconds:0 };
  const psSec = today.powershell_seconds || 0;
  const stSec = today.stepik_seconds || 0;
  const ghSec = today.github_seconds || 0;
  $('todayTotal').textContent = fmtHm(today.total_seconds);
  $('todayCode').textContent = fmtHm(today.vs_code_seconds);
  $('todayPowerShell').textContent = fmtHm(psSec);
  $('todayStepik').textContent = fmtHm(stSec);
  $('todayGithub').textContent = fmtHm(ghSec);
  const goalSec = (config.daily_goal_hours || 0) * 3600;
  const pct = goalSec > 0 ? Math.min(100, (today.total_seconds / goalSec) * 100) : 0;
  $('todayGoalMeta').textContent = `Цель: ${config.daily_goal_hours || 0} ч · выполнено ${Math.round(pct)}%`;
  $('todayGoalBar').style.width = pct + '%';

  // current activity: prefer live engine status, fall back to last closed interval
  const sourceLabels = { stepik: 'Stepik', github: 'GitHub', vscode: 'VS Code', powershell: 'PowerShell' };
  try {
    const st = await api('/api/status');
    const cur = st.current;
    if (st.idle) {
      $('currentActivity').textContent = 'Пауза (idle > 10 мин)';
      $('currentActivityMeta').textContent = 'время простоя не учитывается';
    } else if (cur) {
      $('currentActivity').textContent = sourceLabels[cur.source] || 'Не учитывается';
      $('currentActivityMeta').textContent = cur.domain || cur.project || (cur.app ? String(cur.app).slice(0, 50) : '—');
    } else {
      $('currentActivity').textContent = 'Нет активного источника';
      $('currentActivityMeta').textContent = 'ожидание Stepik / GitHub / VS Code / PowerShell';
    }
  } catch {
    $('currentActivity').textContent = 'Нет данных';
    $('currentActivityMeta').textContent = 'статус недоступен';
  }
  $('trackingPill').textContent = (config.tracking_enabled ? '● отслеживание' : '○ пауза');
  $('trackingPill').style.color = config.tracking_enabled ? '#9cc2ff' : '#f0b37a';

  const series = last7DaysSeries(days);
  const labels = series.map(d => d.date.slice(5).split('-').reverse().join('.'));
  makeChart('week', $('weekChart'), {
    type: 'bar',
    data: { labels, datasets: [
      { label: 'VS Code', data: series.map(d => +(d.vs_code_seconds/3600).toFixed(2)), backgroundColor: '#4fd1a5', borderRadius: 4, stack: 'p' },
      { label: 'PowerShell', data: series.map(d => +((d.powershell_seconds||0)/3600).toFixed(2)), backgroundColor: '#c792ea', borderRadius: 4, stack: 'p' },
      { label: 'Stepik', data: series.map(d => +((d.stepik_seconds||0)/3600).toFixed(2)), backgroundColor: '#7c9cff', borderRadius: 4, stack: 'p' },
      { label: 'GitHub', data: series.map(d => +((d.github_seconds||0)/3600).toFixed(2)), backgroundColor: '#f0b37a', borderRadius: 4, stack: 'p' },
    ]},
    options: { responsive:true, maintainAspectRatio:false, scales:{ x:{ stacked:true, ticks:{color:'#9aa6bd'}, grid:{color:'#222836'} }, y:{ stacked:true, ticks:{color:'#9aa6bd'}, grid:{color:'#222836'}, beginAtZero:true } }, plugins:{ legend:{ labels:{ color:'#cfd7e6' } } } }
  });

  const donutData = [today.vs_code_seconds, psSec, stSec, ghSec];
  makeChart('todayDonut', $('todayDonut'), {
    type: 'doughnut',
    data: { labels:['VS Code','PowerShell','Stepik','GitHub'], datasets:[{ data: donutData.map(s=>+(s/60).toFixed(1)), backgroundColor:['#4fd1a5','#c792ea','#7c9cff','#f0b37a'], borderWidth:0 }] },
    options: { responsive:true, maintainAspectRatio:false, plugins:{ legend:{ display:false } }, cutout:'68%' }
  });
  $('todayLegend').innerHTML = `
    <span><i class="dot" style="background:#4fd1a5"></i>VS Code: ${fmtHm(today.vs_code_seconds)}</span>
    <span><i class="dot" style="background:#c792ea"></i>PowerShell: ${fmtHm(psSec)}</span>
    <span><i class="dot" style="background:#7c9cff"></i>Stepik: ${fmtHm(stSec)}</span>
    <span><i class="dot" style="background:#f0b37a"></i>GitHub: ${fmtHm(ghSec)}</span>`;
}

async function loadActivity() {
  const [daily, intervals] = await Promise.all([api('/api/stats/daily'), api('/api/intervals')]);
  const days = (daily.days || []).slice(-14);
  makeChart('daily', $('dailyChart'), {
    type: 'line',
    data: {
      labels: days.map(d => d.date.slice(5).split('-').reverse().join('.')),
      datasets: [
        { label:'Всего продуктивно', data: days.map(d=>+(d.total_seconds/3600).toFixed(2)), borderColor:'#e8eefc', backgroundColor:'rgba(232,238,252,0.1)', tension:.35 },
        { label:'VS Code', data: days.map(d=>+(d.vs_code_seconds/3600).toFixed(2)), borderColor:'#4fd1a5', backgroundColor:'rgba(79,209,165,0.1)', tension:.35 },
        { label:'PowerShell', data: days.map(d=>+((d.powershell_seconds||0)/3600).toFixed(2)), borderColor:'#c792ea', backgroundColor:'rgba(199,146,234,0.1)', tension:.35 },
        { label:'Stepik', data: days.map(d=>+((d.stepik_seconds||0)/3600).toFixed(2)), borderColor:'#7c9cff', backgroundColor:'rgba(124,156,255,0.1)', tension:.35 },
        { label:'GitHub', data: days.map(d=>+((d.github_seconds||0)/3600).toFixed(2)), borderColor:'#f0b37a', backgroundColor:'rgba(240,179,122,0.1)', tension:.35 },
      ]
    },
    options: { responsive:true, maintainAspectRatio:false, scales:{ x:{ ticks:{color:'#9aa6bd'}, grid:{color:'#222836'} }, y:{ ticks:{color:'#9aa6bd'}, grid:{color:'#222836'}, beginAtZero:true } }, plugins:{ legend:{ labels:{ color:'#cfd7e6' } } } }
  });

  // timeline: today's intervals
  const startOfDay = new Date(); startOfDay.setHours(0,0,0,0);
  const startTs = startOfDay.getTime()/1000;
  const todays = (intervals.intervals || []).filter(iv => iv.end >= startTs).slice(-50).reverse();
  const box = $('timeline');
  box.innerHTML = '';
  if (!todays.length) { box.innerHTML = '<div class="muted">Нет интервалов за сегодня.</div>'; return; }
  const sourceLabels = { stepik: 'Stepik', github: 'GitHub', vscode: 'VS Code', powershell: 'PowerShell' };
  for (const iv of todays) {
    const s = new Date(iv.start*1000);
    const e = new Date(iv.end*1000);
    const kind = sourceLabels[iv.source] || 'Не учитывается';
    const badgeClass = (iv.source === 'vscode' || iv.source === 'powershell') ? 'code' : (iv.source ? 'browser' : '');
    const title = iv.domain || iv.project || iv.app || kind;
    const el = document.createElement('div');
    el.className = 'tl-item';
    el.innerHTML = `<div class="tl-time">${s.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})}–${e.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})}</div>
      <div><div class="tl-title">${escapeHtml(title)}</div><div class="muted small">${escapeHtml(iv.app || '')}</div></div>
      <div class="tl-badge ${badgeClass}">${kind}</div>`;
    box.appendChild(el);
  }
}

function escapeHtml(s) { return String(s||'').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

async function loadProjects() {
  const data = await api('/api/stats/projects');
  const projects = data.projects || [];
  const top = projects.slice(0, 8);
  makeChart('projects', $('projectsChart'), {
    type: 'bar',
    data: { labels: top.map(p=>p.name), datasets:[{ label:'Часы', data: top.map(p=>+(p.total_seconds/3600).toFixed(2)), backgroundColor:'#7c9cff', borderRadius: 6 }] },
    options: { indexAxis:'y', responsive:true, maintainAspectRatio:false, scales:{ x:{ ticks:{color:'#9aa6bd'}, grid:{color:'#222836'}, beginAtZero:true }, y:{ ticks:{color:'#cfd7e6'}, grid:{color:'#222836'} } }, plugins:{ legend:{ display:false } } }
  });
  const total = projects.reduce((a,p)=>a+p.total_seconds,0) || 1;
  const tbody = $('projectsTable'); tbody.innerHTML = '';
  if (!projects.length) { tbody.innerHTML = '<tr><td colspan="3" class="muted">Пока нет данных по проектам.</td></tr>'; return; }
  for (const p of projects) {
    const tr = document.createElement('tr');
    const pct = ((p.total_seconds/total)*100).toFixed(1);
    tr.innerHTML = `<td>${escapeHtml(p.name)}</td><td>${fmtHm(p.total_seconds)}</td><td>${pct}%</td>`;
    tbody.appendChild(tr);
  }
}

async function loadBrowser() {
  const [domains, websites] = await Promise.all([api('/api/stats/domains'), api('/api/websites')]);
  const rows = domains.domains || [];
  const prodSeconds = rows.filter(d => d.productive).reduce((a, d) => a + (d.total_seconds || 0), 0);
  const allSeconds = rows.reduce((a, d) => a + (d.total_seconds || 0), 0);
  const summaryEl = $('browserSummary');
  if (summaryEl) {
    summaryEl.textContent = `Всего в браузере (с доменом): ${fmtDuration(allSeconds)} · Продуктивно (Stepik/GitHub): ${fmtDuration(prodSeconds)}`;
  }

  const top = rows.slice(0, 10);
  makeChart('domains', $('domainsChart'), {
    type: 'bar',
    data: {
      labels: top.map(d => d.domain),
      datasets: [{
        label: 'Минуты',
        data: top.map(d => +(d.total_seconds / 60).toFixed(1)),
        backgroundColor: top.map(d => d.productive ? '#4fd1a5' : '#8892b0'),
        borderRadius: 6
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: { ticks: { color: '#9aa6bd', maxRotation: 45 }, grid: { color: '#222836' } },
        y: { ticks: { color: '#9aa6bd' }, grid: { color: '#222836' }, beginAtZero: true }
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const item = top[ctx.dataIndex];
              const status = item && item.productive ? 'продуктивный' : 'не учитывается в продуктивном';
              return ` ${fmtDuration(item ? item.total_seconds : 0)} (${status})`;
            }
          }
        }
      }
    }
  });

  const tbody = $('domainsTable');
  if (tbody) {
    tbody.innerHTML = '';
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="3" class="muted">Пока нет интервалов с известным доменом.</td></tr>';
    }
    for (const d of rows) {
      const tr = document.createElement('tr');
      const statusHtml = d.productive
        ? '<span style="color:#7dd97d">продуктивный (учитывается)</span>'
        : '<span class="muted">не учитывается в продуктивном</span>';
      tr.innerHTML = `<td>${escapeHtml(d.domain)}</td><td>${fmtDuration(d.total_seconds)}</td><td>${statusHtml}</td>`;
      tbody.appendChild(tr);
    }
  }

  // Separate reference list (websites table), NOT visit-time statistics.
  const wbody = $('websitesTable');
  if (wbody) {
    wbody.innerHTML = '';
    const list = websites.websites || [];
    if (!list.length) {
      wbody.innerHTML = '<tr><td colspan="3" class="muted">Справочник пуст. Добавить сайт можно в «Настройках».</td></tr>';
    }
    for (const w of list) {
      const tr = document.createElement('tr');
      tr.innerHTML = `<td>${escapeHtml(w.domain)}</td><td>${escapeHtml(w.category || '—')}</td><td>${w.enabled ? 'да' : 'нет'}</td>`;
      wbody.appendChild(tr);
    }
  }
}

async function loadWeekly() {
  const daily = await api('/api/stats/daily');
  const days = last7DaysSeries(daily.days || []);
  const total = days.reduce((a,d)=>a+d.total_seconds,0);
  const active = days.filter(d=>d.total_seconds>0);
  const avg = active.length ? total/active.length : 0;
  const best = days.reduce((m,d)=> d.total_seconds>(m?.total_seconds||0)?d:m, null);
  $('weekTotal').textContent = fmtHm(total);
  $('weekRange').textContent = `${days[0].date} — ${days[6].date}`;
  $('weekAvg').textContent = fmtHm(avg);
  $('weekBest').textContent = best && best.total_seconds>0 ? best.date : '—';
  $('weekBestMeta').textContent = best && best.total_seconds>0 ? fmtHm(best.total_seconds) : 'нет данных';

  // previous week delta
  const all = daily.days || [];
  const map = new Map(all.map(d=>[d.date,d]));
  const now = new Date();
  let prevTotal = 0;
  for (let i=13; i>=7; i--) {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate()-i);
    const iso = new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,10);
    prevTotal += (map.get(iso)?.total_seconds || 0);
  }
  const delta = total - prevTotal;
  const sign = delta >= 0 ? '+' : '-';
  $('weekDelta').textContent = `${sign}${fmtHm(Math.abs(delta))}`;
  $('weekDelta').style.color = delta >= 0 ? '#7dd97d' : '#f08a8a';

  makeChart('weekly', $('weeklyChart'), {
    type:'bar',
    data:{ labels: days.map(d=>d.date.slice(5).split('-').reverse().join('.')), datasets:[
      { label:'VS Code', data: days.map(d=>+(d.vs_code_seconds/3600).toFixed(2)), backgroundColor:'#4fd1a5', borderRadius:4, stack:'w' },
      { label:'PowerShell', data: days.map(d=>+((d.powershell_seconds||0)/3600).toFixed(2)), backgroundColor:'#c792ea', borderRadius:4, stack:'w' },
      { label:'Stepik', data: days.map(d=>+((d.stepik_seconds||0)/3600).toFixed(2)), backgroundColor:'#7c9cff', borderRadius:4, stack:'w' },
      { label:'GitHub', data: days.map(d=>+((d.github_seconds||0)/3600).toFixed(2)), backgroundColor:'#f0b37a', borderRadius:4, stack:'w' },
    ]},
    options:{ responsive:true, maintainAspectRatio:false, scales:{ x:{ stacked:true, ticks:{color:'#9aa6bd'}, grid:{color:'#222836'} }, y:{ stacked:true, ticks:{color:'#9aa6bd'}, grid:{color:'#222836'}, beginAtZero:true } }, plugins:{ legend:{ labels:{ color:'#cfd7e6' } } } }
  });
}

async function loadSettings() {
  const config = await api('/api/config');
  state.config = config;
  $('goalHours').value = config.daily_goal_hours ?? 2;
  $('idleTimeout').value = config.idle_timeout_seconds ?? 600;
  $('trackingEnabled').checked = !!config.tracking_enabled;
  // integration status only (secrets not returned)
  $('tgToken').placeholder = config.telegram_configured ? 'Токен настроен (введите новый, чтобы заменить)' : 'необязательно';
  $('tgChat').placeholder = config.telegram_configured ? 'Chat ID настроен' : 'необязательно';
  $('nvidiaKey').placeholder = config.nvidia_configured ? 'Ключ настроен (введите новый, чтобы заменить)' : 'необязательно';
}

async function saveSettings() {
  const payload = {
    daily_goal_hours: Number($('goalHours').value || 0),
    idle_timeout_seconds: Number($('idleTimeout').value || 600),
    tracking_enabled: $('trackingEnabled').checked
  };
  await api('/api/config', { method:'POST', body: JSON.stringify(payload) });
  $('settingsSaved').textContent = 'Сохранено.';
  setTimeout(()=>$('settingsSaved').textContent='', 2000);
  await loadOverview();
}

async function saveIntegrations() {
  const payload = {};
  const tgToken = $('tgToken').value.trim();
  const tgChat = $('tgChat').value.trim();
  const nvidiaKey = $('nvidiaKey').value.trim();
  if (tgToken) payload.telegram_bot_token = tgToken;
  if (tgChat) payload.telegram_chat_id = tgChat;
  if (nvidiaKey) payload.nvidia_api_key = nvidiaKey;
  await api('/api/config', { method:'POST', body: JSON.stringify(payload) });
  $('integrationsSaved').textContent = 'Сохранено. Секреты не отображаются повторно.';
  $('tgToken').value = ''; $('tgChat').value = ''; $('nvidiaKey').value = '';
  setTimeout(()=>$('integrationsSaved').textContent='', 3000);
  await loadSettings();
}

async function addDomain() {
  const domain = $('newDomain').value.trim().toLowerCase();
  const category = $('newCategory').value;
  if (!domain) return;
  await api('/api/websites', { method:'POST', body: JSON.stringify({ domain, category, enabled: true }) });
  $('newDomain').value = '';
  $('domainSaved').textContent = 'Домен добавлен.';
  setTimeout(()=>$('domainSaved').textContent='', 2000);
  await loadBrowser();
}

async function runAi() {
  $('aiStatus').textContent = 'Запрос...';
  $('runAiBtn').disabled = true;
  try {
    const res = await api('/api/ai/analyze', { method:'POST', body: JSON.stringify({}) });
    if (res.ok) {
      $('aiResult').textContent = res.summary || 'Пустой ответ.';
      $('aiResult').classList.remove('muted');
    } else {
      $('aiResult').textContent = `AI-анализ недоступен: ${res.error || 'не настроено'}. Приложение продолжает работать без AI.`;
      $('aiResult').classList.add('muted');
    }
    $('aiStatus').textContent = res.provider ? `Провайдер: ${res.provider}` : '';
  } catch (e) {
    $('aiResult').textContent = `Ошибка: ${e.message}`;
    $('aiStatus').textContent = '';
  } finally {
    $('runAiBtn').disabled = false;
  }
}

async function testTelegram() {
  $('integrationsSaved').textContent = 'Отправка тестового сообщения...';
  try {
    const res = await api('/api/telegram/test', { method:'POST', body: JSON.stringify({}) });
    $('integrationsSaved').textContent = res.ok ? 'Тестовое сообщение отправлено.' : `Ошибка Telegram: ${res.error || 'unknown'}`;
  } catch (e) {
    $('integrationsSaved').textContent = `Ошибка: ${e.message}`;
  }
}

async function refreshAll() {
  try {
    await loadOverview();
    const active = document.querySelector('.page.active')?.id;
    if (active === 'page-activity') await loadActivity();
    if (active === 'page-projects') await loadProjects();
    if (active === 'page-browser') await loadBrowser();
    if (active === 'page-weekly') await loadWeekly();
    if (active === 'page-settings') await loadSettings();
  } catch (e) {
    console.error(e);
    $('currentActivityMeta').textContent = 'Ошибка загрузки: ' + e.message;
  }
}

function bind() {
  document.querySelectorAll('.nav-item').forEach(btn => btn.addEventListener('click', async () => {
    showPage(btn.dataset.page);
    try {
      if (btn.dataset.page === 'overview') await loadOverview();
      if (btn.dataset.page === 'activity') await loadActivity();
      if (btn.dataset.page === 'projects') await loadProjects();
      if (btn.dataset.page === 'browser') await loadBrowser();
      if (btn.dataset.page === 'weekly') await loadWeekly();
      if (btn.dataset.page === 'settings') await loadSettings();
    } catch (e) { console.error(e); }
  }));
  $('refreshBtn').addEventListener('click', refreshAll);
  $('saveSettingsBtn').addEventListener('click', () => saveSettings().catch(e => $('settingsSaved').textContent = e.message));
  $('saveIntegrationsBtn').addEventListener('click', () => saveIntegrations().catch(e => $('integrationsSaved').textContent = e.message));
  $('addDomainBtn').addEventListener('click', () => addDomain().catch(e => $('domainSaved').textContent = e.message));
  $('runAiBtn').addEventListener('click', runAi);
  $('testTgBtn').addEventListener('click', testTelegram);
}

async function init() {
  bind();
  setClock();
  setInterval(setClock, 15000);
  await refreshAll();
  setInterval(() => { loadOverview().catch(()=>{}); }, 30000);
}

document.addEventListener('DOMContentLoaded', init);
