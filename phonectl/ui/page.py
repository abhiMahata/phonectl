"""Single-page web console markup (inline CSS and JS, no build step)."""

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>phonectl</title>
<style>
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; font: 13px/1.45 ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace; background: #0f1114; color: #d7dbe0; }
header { display: flex; gap: 16px; align-items: center; flex-wrap: wrap; padding: 8px 12px; border-bottom: 1px solid #242930; position: sticky; top: 0; background: #0f1114; z-index: 2; }
.name { font-weight: 700; color: #7cc4ff; }
.badge { border: 1px solid #333a43; border-radius: 3px; padding: 1px 6px; color: #aeb6c0; }
nav { margin-left: auto; display: flex; gap: 2px; flex-wrap: wrap; }
nav button { font: inherit; color: #8b949e; background: none; border: 1px solid transparent; padding: 3px 8px; cursor: pointer; }
nav button.active { color: #fff; background: #191d22; border-color: #333a43; }
main { padding: 12px; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 3px 8px; border-bottom: 1px solid #1d2228; white-space: nowrap; }
th { color: #8b949e; font-weight: 400; position: sticky; top: 41px; background: #0f1114; }
tr:hover td { background: #151a1f; }
input[type="search"], input[type="text"] { font: inherit; color: inherit; background: #0a0c0e; border: 1px solid #2b323a; padding: 3px 6px; min-width: 220px; }
select { font: inherit; color: inherit; background: #0a0c0e; border: 1px solid #2b323a; padding: 2px 4px; }
button.act { font: inherit; background: #191d22; color: #d7dbe0; border: 1px solid #333a43; padding: 1px 7px; cursor: pointer; }
button.act:hover { background: #222831; }
button.danger { color: #ffb3b3; border-color: #573030; }
.toolbar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 10px; }
.check { display: inline-flex; gap: 4px; align-items: center; color: #aeb6c0; user-select: none; }
.muted { color: #6d7680; }
.err { color: #ff8d8d; }
.card { border: 1px solid #242930; padding: 8px 10px; }
.card h3 { margin: 0 0 6px; font-size: 11px; text-transform: uppercase; letter-spacing: .08em; color: #8b949e; font-weight: 400; }
.card table td { border: 0; padding: 1px 6px 1px 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
pre { margin: 0; padding: 8px; background: #0a0c0e; border: 1px solid #1d2228; overflow: auto; white-space: pre-wrap; word-break: break-all; }
#log { height: calc(100vh - 210px); overflow-y: auto; border: 1px solid #1d2228; background: #0a0c0e; padding: 4px 8px; }
#log div { white-space: pre-wrap; word-break: break-all; }
#log div.err-line { color: #ff8d8d; }
#log div.warn-line { color: #e6c07b; }
#sh-out { height: calc(100vh - 170px); }
</style>
</head>
<body>
<header>
  <span class="name">phonectl</span>
  <span id="device" class="muted">connecting...</span>
  <nav id="tabs"></nav>
</header>
<main id="view"></main>
<script>
"use strict";

const VIEWS = [
  ['overview', 'OVERVIEW'],
  ['packages', 'PACKAGES'],
  ['logs', 'LOGS'],
  ['processes', 'PROCESSES'],
  ['shell', 'SHELL'],
];

const $ = (selector) => document.querySelector(selector);

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

async function getJSON(url) {
  const res = await fetch(url);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

async function postJSON(url, body) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function fmtKB(kb) {
  if (kb == null) return '?';
  const units = ['KB', 'MB', 'GB', 'TB'];
  let value = kb, unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1; }
  return (unit === 0 ? value : value.toFixed(1)) + ' ' + units[unit];
}

function fmtUptime(seconds) {
  if (seconds == null) return '';
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return days + 'd ' + hours + 'h ' + minutes + 'm';
}

function fail(el, err) {
  el.innerHTML = '<div class="err">' + esc(err.message || err) + '</div>';
}

async function refreshHeader() {
  try {
    const state = await getJSON('/api/state');
    const d = state.device || {};
    const c = state.capabilities || {};
    const b = state.battery || {};
    const parts = [
      d.model || 'unknown device',
      d.android ? 'Android ' + d.android : null,
      'shell:' + (c.shell_uid ?? '?'),
      'su:' + (c.su ? 'yes' : 'no'),
      c.selinux ? 'selinux:' + c.selinux : null,
      b.level != null ? b.level + '%' : null,
    ].filter(Boolean);
    $('#device').innerHTML = parts.map((part) => '<span class="badge">' + esc(part) + '</span>').join(' ');
  } catch (err) {
    $('#device').innerHTML = '<span class="badge err">' + esc(err.message) + '</span>';
  }
}

// -- overview ---------------------------------------------------------

async function renderOverview(el) {
  el.innerHTML = '<div class="muted">scanning device...</div>';
  try {
    const state = await getJSON('/api/state');
    const d = state.device || {}, c = state.capabilities || {}, b = state.battery || {}, sec = state.security || {}, m = state.memory || {};
    const row = (k, v) => '<tr><td class="muted">' + esc(k) + '</td><td>' + esc(v ?? '') + '</td></tr>';
    const storage = (state.storage || []).map((s) => row(s.mount, fmtKB(s.used_kb) + ' / ' + fmtKB(s.total_kb) + ' (' + (s.use || '') + ')')).join('');
    el.innerHTML = '<div class="grid">' +
      '<div class="card"><h3>device</h3><table>' + row('model', d.model) + row('manufacturer', d.manufacturer) + row('android', d.android) + row('sdk', d.sdk) + row('build', d.build) + row('serial', d.serial) + '</table></div>' +
      '<div class="card"><h3>capabilities</h3><table>' + row('shell', 'yes') + row('shell uid', c.shell_uid) + row('root shell', c.root_shell ? 'yes' : 'no') + row('su binary', c.su || 'none') + row('selinux', c.selinux) + row('verified boot', sec.verified_boot) + '</table></div>' +
      '<div class="card"><h3>battery</h3><table>' + row('level', b.level != null ? b.level + '%' : '') + row('status', b.status) + row('temperature', b.temperature_c != null ? b.temperature_c + ' C' : '') + row('voltage', b.voltage_mv != null ? b.voltage_mv + ' mV' : '') + '</table></div>' +
      '<div class="card"><h3>memory / uptime</h3><table>' + row('mem total', m.total_mb != null ? m.total_mb + ' MB' : '') + row('mem available', m.available_mb != null ? m.available_mb + ' MB' : '') + row('uptime', fmtUptime(state.uptime_s)) + '</table></div>' +
      '<div class="card"><h3>storage</h3><table>' + (storage || row('', 'n/a')) + '</table></div>' +
      '</div>';
  } catch (err) { fail(el, err); }
}

// -- packages ---------------------------------------------------------

let pkgList = [];

function pkgButton(action, pkg, cls) {
  return '<button class="act ' + cls + '" data-action="' + esc(action) + '" data-package="' + esc(pkg) + '">' + esc(action) + '</button>';
}

function drawPkgTable() {
  const search = ($('#pkg-search')?.value || '').toLowerCase();
  const showSystem = $('#f-system')?.checked ?? true;
  const showUser = $('#f-user')?.checked ?? true;
  const onlyDisabled = $('#f-disabled')?.checked ?? false;
  const rows = pkgList.filter((p) => {
    if (search && !p.name.toLowerCase().includes(search)) return false;
    if (onlyDisabled && !p.disabled) return false;
    if (!onlyDisabled && (p.system ? !showSystem : !showUser)) return false;
    return true;
  }).map((p) => {
    const actions = [];
    if (p.disabled) {
      actions.push(pkgButton('enable', p.name, ''));
    } else {
      actions.push(pkgButton('disable', p.name, ''));
      actions.push(pkgButton('force-stop', p.name, ''));
    }
    actions.push(pkgButton('uninstall-user', p.name, 'danger'));
    actions.push(pkgButton('clear', p.name, 'danger'));
    return '<tr><td>' + esc(p.name) + '</td><td class="muted">' + (p.system ? 'system' : 'user') + '</td><td>' + (p.disabled ? '<span class="err">disabled</span>' : 'enabled') + '</td><td>' + actions.join(' ') + '</td></tr>';
  });
  $('#pkg-table').innerHTML = '<table><thead><tr><th>package</th><th>type</th><th>state</th><th>actions</th></tr></thead><tbody>' + rows.join('') + '</tbody></table>';
  $('#pkg-count').textContent = rows.length + ' / ' + pkgList.length + ' packages';
}

async function loadPackages(refresh) {
  try {
    const data = await getJSON('/api/packages' + (refresh ? '?refresh=1' : ''));
    pkgList = data.packages || [];
    drawPkgTable();
  } catch (err) {
    $('#pkg-table').innerHTML = '<div class="err">' + esc(err.message) + '</div>';
  }
}

async function runAction(action, pkg) {
  try {
    if (!$('#arm')?.checked) { alert('Arm actions first (checkbox above the table).'); return; }
    const dry = await postJSON('/api/action', { action, package: pkg, dry_run: true });
    const planned = dry.plan;
    let message = 'About to run:\n\n' + planned.command;
    if (planned.reversible) message += '\n\nReversible with:\n' + planned.reversible;
    if (!confirm(message)) return;
    const res = await postJSON('/api/action', { action, package: pkg, armed: true });
    alert('Done: ' + planned.command + (res.output ? '\n\n' + res.output : ''));
    loadPackages(true);
    refreshHeader();
  } catch (err) {
    alert('Failed: ' + err.message);
  }
}

async function renderPackages(el) {
  el.innerHTML =
    '<div class="toolbar">' +
      '<input id="pkg-search" type="search" placeholder="filter by package name">' +
      '<label class="check"><input type="checkbox" id="f-system" checked> system</label>' +
      '<label class="check"><input type="checkbox" id="f-user" checked> user</label>' +
      '<label class="check"><input type="checkbox" id="f-disabled"> disabled only</label>' +
      '<button class="act" id="pkg-rescan">rescan</button>' +
      '<span class="muted" id="pkg-count"></span>' +
    '</div>' +
    '<div class="toolbar"><label class="check"><input type="checkbox" id="arm"> ARM actions</label><span class="muted">every action shows its exact command and undo path before running</span></div>' +
    '<div id="pkg-table"><div class="muted">loading...</div></div>';

  $('#pkg-search').addEventListener('input', drawPkgTable);
  ['#f-system', '#f-user', '#f-disabled'].forEach((selector) => $(selector).addEventListener('change', drawPkgTable));
  $('#pkg-rescan').addEventListener('click', () => loadPackages(true));
  $('#pkg-table').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-action]');
    if (button) runAction(button.dataset.action, button.dataset.package);
  });

  await loadPackages(false);
}

// -- logs -------------------------------------------------------------

let logSource = null;
let logLines = [];
let logPaused = false;
let logMinLevel = 2;
let logFilter = null;
const LEVEL_RANK = { V: 0, D: 1, I: 2, W: 3, E: 4, F: 5 };

function lineRank(line) {
  const match = line.match(/^\S+\s+\S+\s+\d+\s+\d+\s+([VDIWEF]) /);
  return match ? LEVEL_RANK[match[1]] : 2;
}

function logMatches(line) {
  if (lineRank(line) < logMinLevel) return false;
  if (logFilter && !logFilter.test(line)) return false;
  return true;
}

function logLineDiv(line) {
  const div = document.createElement('div');
  div.textContent = line;
  const rank = lineRank(line);
  if (rank >= 4) div.className = 'err-line';
  else if (rank === 3) div.className = 'warn-line';
  return div;
}

function appendLogLine(line) {
  const box = document.getElementById('log');
  if (!box) return;
  const stick = box.scrollTop + box.clientHeight >= box.scrollHeight - 20;
  box.appendChild(logLineDiv(line));
  if (box.childElementCount > 5000) box.firstElementChild.remove();
  if (stick) box.scrollTop = box.scrollHeight;
}

function redrawLogs() {
  const box = document.getElementById('log');
  if (!box) return;
  box.innerHTML = '';
  for (const line of logLines) {
    if (logMatches(line)) box.appendChild(logLineDiv(line));
  }
  box.scrollTop = box.scrollHeight;
}

function startLogStream() {
  if (logSource) return;
  logSource = new EventSource('/api/logs');
  logSource.onopen = () => { const status = document.getElementById('log-status'); if (status) status.textContent = 'streaming'; };
  logSource.onmessage = (event) => {
    const payload = JSON.parse(event.data);
    logLines.push(payload.line);
    if (logLines.length > 5000) logLines.shift();
    if (!logPaused && logMatches(payload.line)) appendLogLine(payload.line);
  };
  logSource.onerror = () => { const status = document.getElementById('log-status'); if (status) status.textContent = 'stream error (retrying)'; };
}

function renderLogs(el) {
  el.innerHTML =
    '<div class="toolbar">' +
      '<input id="log-grep" type="search" placeholder="filter (regex)">' +
      '<label class="check">min level <select id="log-level"><option value="0">V</option><option value="1">D</option><option value="2" selected>I</option><option value="3">W</option><option value="4">E</option><option value="5">F</option></select></label>' +
      '<button class="act" id="log-pause">pause</button>' +
      '<button class="act" id="log-clear">clear</button>' +
      '<span class="muted" id="log-status"></span>' +
    '</div><div id="log"></div>';

  $('#log-grep').addEventListener('input', (event) => {
    try { logFilter = event.target.value ? new RegExp(event.target.value) : null; }
    catch { logFilter = null; }
    redrawLogs();
  });
  $('#log-level').addEventListener('change', (event) => { logMinLevel = Number(event.target.value); redrawLogs(); });
  $('#log-pause').addEventListener('click', (event) => {
    logPaused = !logPaused;
    event.target.textContent = logPaused ? 'resume' : 'pause';
  });
  $('#log-clear').addEventListener('click', () => { logLines = []; redrawLogs(); });

  redrawLogs();
  startLogStream();
}

// -- processes --------------------------------------------------------

async function loadProcesses(refresh) {
  try {
    const data = await getJSON('/api/processes' + (refresh ? '?refresh=1' : ''));
    const rows = (data.processes || []).map((p) =>
      '<tr><td>' + esc(p.pid) + '</td><td>' + esc(p.user) + '</td><td>' + esc(p.name) + '</td><td>' + fmtKB(p.rss_kb) + '</td></tr>');
    $('#proc-table').innerHTML = '<table><thead><tr><th>pid</th><th>user</th><th>name</th><th>rss</th></tr></thead><tbody>' + rows.join('') + '</tbody></table>';
  } catch (err) {
    $('#proc-table').innerHTML = '<div class="err">' + esc(err.message) + '</div>';
  }
}

async function renderProcesses(el) {
  el.innerHTML = '<div class="toolbar"><button class="act" id="proc-refresh">refresh</button><span class="muted">sorted by RSS</span></div><div id="proc-table"><div class="muted">loading...</div></div>';
  $('#proc-refresh').addEventListener('click', () => loadProcesses(true));
  await loadProcesses(false);
}

// -- shell ------------------------------------------------------------

function renderShell(el) {
  el.innerHTML =
    '<div class="toolbar">' +
      '<input id="sh-cmd" type="text" placeholder="shell command, e.g. getprop | grep boot" style="flex:1">' +
      '<label class="check"><input type="checkbox" id="sh-arm"> arm</label>' +
      '<button class="act" id="sh-run">run</button>' +
    '</div><pre id="sh-out"></pre>';
  const run = async () => {
    const command = $('#sh-cmd').value.trim();
    if (!command) return;
    const out = $('#sh-out');
    out.textContent += '$ ' + command + '\n';
    try {
      const res = await postJSON('/api/shell', { command, armed: $('#sh-arm').checked });
      out.textContent += (res.output || '(no output)') + '\n\n';
    } catch (err) {
      out.textContent += 'error: ' + err.message + '\n\n';
    }
    out.scrollTop = out.scrollHeight;
  };
  $('#sh-run').addEventListener('click', run);
  $('#sh-cmd').addEventListener('keydown', (event) => { if (event.key === 'Enter') run(); });
}

// -- tabs -------------------------------------------------------------

const renderers = { overview: renderOverview, packages: renderPackages, logs: renderLogs, processes: renderProcesses, shell: renderShell };
let currentView = 'overview';

function setView(id) {
  currentView = id;
  document.querySelectorAll('#tabs button').forEach((button) => button.classList.toggle('active', button.dataset.view === id));
  const view = $('#view');
  view.innerHTML = '';
  renderers[id](view);
}

const tabs = $('#tabs');
for (const [id, label] of VIEWS) {
  const button = document.createElement('button');
  button.textContent = label;
  button.dataset.view = id;
  button.addEventListener('click', () => setView(id));
  tabs.appendChild(button);
}

setView('overview');
refreshHeader();
setInterval(refreshHeader, 30000);
</script>
</body>
</html>
"""
