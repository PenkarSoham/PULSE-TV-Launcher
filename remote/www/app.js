/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* PULSE phone remote. Runs inside the Android app and in a phone browser (served by the TV). */
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const store = {
  get: key => { try { return localStorage.getItem(key) || ''; } catch { return ''; } },
  set: (key, value) => { try { localStorage.setItem(key, value); } catch { /* private mode */ } },
};
const APP_VERSION = '2.6.1';   // this app's version: keep equal to "version" in remote/package.json
const servedByTv = location.pathname.startsWith('/remote');
let base = store.get('pulse_base');
let token = store.get('pulse_token');

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(Boolean));
  return node;
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', 'icon');
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', PULSE_ICONS[name] || '');
  svg.append(path);
  return svg;
}
$$('[data-icon]').forEach(node => node.prepend(icon(node.dataset.icon)));
const online = value => $('#state').classList.toggle('online', value);
let toastTimer;
function toast(text) {
  const t = $('#toast');
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
}
function normaliseHost(value) {
  let host = value.trim().replace(/^https?:\/\//i, '').replace(/\/.*$/, '');
  if (!/:\d+$/.test(host)) host += ':5000';
  return `http://${host}`;
}

async function api(path, { body, method, quiet, timeout = 30000 } = {}) {
  const init = { method: method || (body !== undefined ? 'POST' : 'GET'), headers: { 'X-Pulse-Token': token }, signal: AbortSignal.timeout(timeout) };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) { init.body = JSON.stringify(body); init.headers['Content-Type'] = 'application/json'; }
  try {
    const res = await fetch(base + path, init);
    if (res.status === 401 && path !== '/api/pair') { showConnect('This phone is no longer paired.'); return { ok: false }; }
    const data = await res.json();
    if (!data.ok && !quiet) toast(data.error || 'That did not work');
    return data;
  } catch {
    if (!quiet) toast('Cannot reach the TV');
    return { ok: false, offline: true };
  }
}
const send = (path, body = {}) => { navigator.vibrate?.(12); return api(path, { body }); };

/* ---------- pairing ---------- */
let pollTimer = null;
function showConnect(message = '') {
  clearTimeout(pollTimer);
  pollTimer = null;
  $('#connect').hidden = false;
  $('#app').hidden = true;
  $('#power-button').hidden = true;
  $('#notch').hidden = true;
  online(false);
  $('#status').textContent = 'Not connected';
  $('#pair-error').textContent = message;
  $('#host').value = servedByTv ? location.host : base.replace('http://', '');
}
$('#pair-form').addEventListener('submit', async e => {
  e.preventDefault();
  base = normaliseHost($('#host').value);
  token = '';
  const ping = await api('/api/ping', { quiet: true, timeout: 6000 });
  if (!ping.ok) { $('#pair-error').textContent = 'Cannot reach PULSE at that address. Check the Wi-Fi and the address.'; return; }
  const r = await api('/api/pair', { body: { pin: $('#pin').value.trim(), name: /Android/i.test(navigator.userAgent) ? 'Android phone' : 'Phone' }, quiet: true });
  if (!r.ok) { $('#pair-error').textContent = r.error || 'Pairing failed'; return; }
  token = r.token;
  store.set('pulse_base', base);
  store.set('pulse_token', token);
  $('#pin').value = '';
  showApp();
});

/* ---------- pairing by QR code ---------- */
/* The TV's code holds its address and the pairing code: http://<tv>:<port>/remote/#pin=123456 */
function readPairingCode(text) {
  try {
    const url = new URL(text);
    const pin = new URLSearchParams(url.hash.slice(1)).get('pin');
    return url.protocol === 'http:' && url.pathname === '/remote/' && /^\d{6}$/.test(pin || '') ? { host: url.host, pin } : null;
  } catch { return null; }
}
function pairWith({ host, pin }) {
  $('#host').value = host;
  $('#pin').value = pin;
  $('#pair-form').requestSubmit();
}
let camera = null, opening = false;
function stopScan() {
  camera?.getTracks().forEach(t => t.stop());
  camera = null;
  $('#scan-video').srcObject = null;
  $('#scanner').hidden = true;
}
async function startScan() {
  if (camera || opening) return;
  opening = true;
  $('#pair-error').textContent = '';
  try { camera = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } }); }
  catch { $('#pair-error').textContent = 'Allow camera access to scan, or type the address and code.'; return; }
  finally { opening = false; }
  const video = $('#scan-video'), canvas = el('canvas'), draw = canvas.getContext('2d', { willReadFrequently: true });
  const stream = camera;
  $('#scanner p').textContent = 'Point the camera at the QR code on the TV';
  video.srcObject = stream;
  $('#scanner').hidden = false;
  await video.play().catch(() => {});
  const look = () => {
    if (camera !== stream) return;
    if (video.videoWidth) {
      const scale = Math.min(1, 800 / video.videoWidth);
      canvas.width = video.videoWidth * scale; canvas.height = video.videoHeight * scale;
      draw.drawImage(video, 0, 0, canvas.width, canvas.height);
      const found = jsQR(draw.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height);
      const code = found && readPairingCode(found.data);
      if (code) { stopScan(); navigator.vibrate?.(30); return pairWith(code); }
      if (found) $('#scanner p').textContent = 'That is not a PULSE pairing code';
    }
    setTimeout(look, 200);
  };
  look();
}
// The camera is only available to the app (and to secure pages); in a phone's browser its own camera app opens the TV's code.
if (!servedByTv && navigator.mediaDevices?.getUserMedia) $('#scan-button').hidden = $('#scan-or').hidden = false;
$('#scan-button').addEventListener('click', startScan);
$('#scan-cancel').addEventListener('click', stopScan);
document.addEventListener('visibilitychange', () => { if (document.hidden) stopScan(); });

/* Once per connection the TV says which phone app version it expects. The browser version served by the TV is always current. */
const versionKey = v => String(v || '').split('.').map(n => parseInt(n, 10) || 0);
const olderThan = (a, b) => { const x = versionKey(a), y = versionKey(b); for (let i = 0; i < 3; i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0); } return false; };
async function checkAppVersion() {
  if (servedByTv) return;
  const ping = await api('/api/ping', { quiet: true, timeout: 6000 });
  const want = ping.ok && ping.remote;
  if (!want || !olderThan(APP_VERSION, want.latest)) return;
  const required = olderThan(APP_VERSION, want.min);
  const box = el('div', { class: 'app-update', role: 'alertdialog' }, el('div', { class: 'card' },
    el('h2', {}, required ? 'Update PULSE Remote' : 'A newer PULSE Remote is available'),
    el('p', {}, required ? `This TV runs PULSE ${ping.version} and needs PULSE Remote ${want.min} or newer to work properly. You have ${APP_VERSION}.`
      : `You have ${APP_VERSION}; the latest is ${want.latest}. It works with this TV, but the update adds the newest features.`),
    el('a', { class: 'primary', href: want.download, target: '_blank', rel: 'noopener' }, 'Get the update'),
    required ? null : el('button', { onclick: () => box.remove() }, 'Later')));
  document.body.append(box);
}

async function showApp() {
  checkAppVersion();
  $('#connect').hidden = true;
  $('#app').hidden = false;
  $('#power-button').hidden = false;
  $('#status').textContent = 'Connecting…';
  await loadState();
  if (!pollTimer) poll();
}

/* ---------- live state ---------- */
let seq = -1;
async function poll() {
  pollTimer = null;
  if (!document.hidden) {
    const r = await api(`/api/poll?since=${seq}`, { quiet: true, timeout: 8000 });
    if (r.ok) {
      seq = r.seq;
      online(true);
      $('#status').textContent = r.media.playing ? `Playing ${r.media.title}` : r.on_home ? 'On Home' : r.media.title || 'Connected';
      showPlayer(r.player);
      for (const e of r.events) {
        if (e.kind === 'agent') chat(e.text, e.role);
        if (e.kind === 'agent_state') agentState(e.state);
        if (e.kind === 'picks') picksCard(e);
        if (['apps', 'history', 'settings'].includes(e.kind)) loadState();
      }
    } else if (r.offline) {
      online(false);
      $('#status').textContent = 'Reconnecting…';
    }
    if ($('#app').hidden) return;
  }
  pollTimer = setTimeout(poll, agentBusy ? 500 : 1500);   // quicker while the agent is working, so the status keeps up
}

let loading = false;
async function loadState() {
  if (loading) return;
  loading = true;
  const [boot, home] = await Promise.all([api('/api/bootstrap', { quiet: true }), api('/api/home', { quiet: true })]);
  loading = false;
  if (boot.ok) {
    $('#apps').replaceChildren(...boot.apps.filter(a => !a.hidden).map(appButton));
    $$('[data-setting]').forEach(s => { s.value = boot.settings[s.dataset.setting]; });
    $$('[data-agent]').forEach(s => { s.value = String(boot.settings.agent?.[s.dataset.agent]); });
    $$('#keys-form input').forEach(i => { i.placeholder = boot.keys[i.name.replace('_key', '')] ? 'Saved' : 'Not set'; });
  }
  if (home.ok) $('#continue').replaceChildren(...(home.continue_watching.length ? home.continue_watching.map(c =>
    el('button', { className: 'line tap', onclick: () => send('/api/continue', { key: c.key }) }, icon('play'), el('span', { textContent: c.title })))
    : [el('div', { className: 'line' }, el('span', {}, el('small', { textContent: 'Nothing yet' })))]));
}
function appButton(app) {
  const letter = app.name.slice(0, 1).toUpperCase();
  const face = el('span', { className: 'face' });
  face.style.background = app.color || '#20242f';
  if (app.icon) {
    const query = app.icon.startsWith('/media/') ? `${app.icon.includes('?') ? '&' : '?'}t=${encodeURIComponent(token)}` : '';
    const image = el('img', { alt: '' });
    image.onerror = () => face.replaceChildren(letter);
    image.src = base + app.icon + query;
    face.append(image);
  } else face.append(letter);
  return el('button', { onclick: () => send('/api/launch', { app: app.id }) }, face, el('span', { className: 'name', textContent: app.name }));
}

/* ---------- currently playing ---------- */
let playerState = null, seeking = false;
const clock = s => { s = Math.max(0, Math.floor(s)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
  return `${h ? `${h}:${String(m).padStart(2, '0')}` : m}:${String(s % 60).padStart(2, '0')}`; };
const TRACKS = { speed: 'speeds', audio: 'audios', quality: 'qualities', subtitles: 'subtitle_options' };
function showPlayer(p) {
  playerState = p || null;
  const tab = $('#notch');
  tab.hidden = !p;
  tab.classList.toggle('paused', !!p && !p.playing);
  if (!p) { if (tab.classList.contains('active')) $('[data-tab="remote"]').click(); return; }
  const number = [p.season && `S${p.season}`, p.episode && `E${p.episode}`].filter(Boolean).join(' ');
  // The episode's own name is the headline; the show and its number sit above it.
  $('#now-title').textContent = p.title;
  $('#now-sub').textContent = p.kind === 'episode' ? [p.show, number].filter(Boolean).join(' · ') : p.kind === 'movie' ? 'Movie' : 'Now playing';
  $('#notch span').textContent = p.show || p.title;
  const poster = $('#now-poster');
  const src = !p.poster ? '' : p.poster.startsWith('/') ? `${base}${p.poster}?t=${encodeURIComponent(token)}` : p.poster;
  if (poster.dataset.src !== src) {
    poster.dataset.src = src; poster.hidden = !src; if (src) poster.src = src;
    $('#now-backdrop').style.backgroundImage = src ? `url("${encodeURI(decodeURI(src))}")` : '';
  }
  if (!seeking) {
    $('#now-seek').max = p.duration || 1;
    $('#now-seek').value = p.position;
    $('#now-seek').disabled = !p.duration;
    $('#now-pos').textContent = clock(p.position);
    fillSeek();
  }
  $('#now-dur').textContent = p.duration ? clock(p.duration) : 'Live';
  const play = $('#now-play');
  play.replaceChildren(icon(p.playing ? 'pauseSolid' : 'playSolid'));
  for (const [name, key] of Object.entries(TRACKS)) {
    const select = $(`[data-track="${name}"]`);
    const options = name === 'speed' ? p.speeds.map(s => ({ id: String(s), label: `${s}×` })) : p[key];
    select.closest('label').hidden = !options.length;
    if (document.activeElement === select) continue;     // do not move the list while someone is choosing
    const shape = JSON.stringify(options);
    if (select.dataset.shape !== shape) { select.dataset.shape = shape; select.replaceChildren(...options.map(o => el('option', { value: o.id, textContent: o.label }))); }
    select.value = String(p[name]);
    select.previousElementSibling.textContent = select.selectedOptions[0]?.textContent || '—';
  }
}
function fillSeek() {   // the played part of the bar
  const bar = $('#now-seek');
  bar.style.setProperty('--fill', `${100 * bar.value / bar.max}%`);
}
async function control(command, value) {
  const r = await send('/api/player/control', { command, value });
  if (!r.ok) return;
  setTimeout(async () => { const n = await api('/api/player', { quiet: true }); if (n.ok) showPlayer(n.player); }, 400);
}
$$('[data-player]').forEach(b => b.addEventListener('click', () => control(b.dataset.player, b.dataset.value === undefined ? undefined : Number(b.dataset.value))));
$('#now-seek').addEventListener('input', e => { seeking = true; $('#now-pos').textContent = clock(e.target.value); fillSeek(); });
$('#now-seek').addEventListener('change', async e => { await control('seek', Number(e.target.value)); seeking = false; });
$$('[data-track]').forEach(s => s.addEventListener('change', () => { control(s.dataset.track, s.dataset.track === 'speed' ? Number(s.value) : s.value); s.blur(); }));

/* ---------- tabs ---------- */
$$('[data-tab]').forEach(button => button.addEventListener('click', () => {
  if (button.id === 'notch' && button.classList.contains('active')) return $('[data-tab="remote"]').click();
  $$('[data-tab]').forEach(b => b.classList.toggle('active', b === button));
  $$('[data-page]').forEach(p => { p.hidden = p.dataset.page !== button.dataset.tab; });
  scrollTo(0, 0);
  if (button.dataset.tab === 'system') loadSystem();
  if (button.dataset.tab === 'browse') loadState();
}));

$$('[data-mode]').forEach(button => button.addEventListener('click', () => {
  $$('[data-mode]').forEach(b => b.classList.toggle('active', b === button));
  $$('[data-panel]').forEach(p => { p.hidden = p.dataset.panel !== button.dataset.mode; });
}));

/* ---------- remote buttons (arrows repeat while held) ---------- */
$$('[data-key]').forEach(button => {
  const key = button.dataset.key;
  const repeats = ['up', 'down', 'left', 'right'].includes(key);
  let timer = null;
  const stop = () => { clearTimeout(timer); timer = null; };
  if (key === 'ok') {
    // OK is pressed and released separately, so that holding it on the phone is a long press on the TV (app menus, Continue Watching).
    let down = null;
    button.addEventListener('pointerdown', () => { navigator.vibrate?.(12); down = api('/api/key', { body: { key, phase: 'down' }, quiet: true }); });
    const up = () => { if (!down) return; const sent = down; down = null; sent.then(() => api('/api/key', { body: { key, phase: 'up' }, quiet: true })); };
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(e => button.addEventListener(e, up));
    return;
  }
  button.addEventListener('pointerdown', () => {
    send('/api/key', { key });
    if (!repeats) return;
    const again = delay => { timer = setTimeout(async () => { await api('/api/key', { body: { key }, quiet: true }); if (timer) again(110); }, delay); };
    again(450);
  });
  ['pointerup', 'pointerleave', 'pointercancel'].forEach(e => button.addEventListener(e, stop));
});
const on = (selector, handler) => $$(selector).forEach(b => b.addEventListener('click', () => handler(b.dataset, b)));
on('[data-action]', d => send('/api/action', { action: d.action }));
on('[data-media]', d => send('/api/media', { command: d.media }));
on('[data-seek]', d => send('/api/media', { command: 'seek', value: Number(d.seek) }));
on('[data-volume]', d => send('/api/volume', { delta: Number(d.volume) }));   // the TV shows the level itself
on('[data-mute]', () => send('/api/volume', { mute: 'toggle' }));
on('[data-power-menu]', () => send('/api/action', { action: 'power_menu' }));
on('[data-power]', d => {
  if (['shutdown', 'restart'].includes(d.power) && !confirm(`${d.power === 'shutdown' ? 'Shut down' : 'Restart'} the Raspberry Pi?`)) return;
  send('/api/power', { action: d.power });
});
on('[data-cec]', d => send('/api/cec', { action: d.cec }));
on('[data-sleep]', async d => { const r = await send('/api/sleep', { minutes: Number(d.sleep) }); if (r.ok) toast(d.sleep === '0' ? 'Sleep timer off' : `TV sleeps in ${d.sleep} minutes`); });
on('[data-api]', async (d, button) => { if (d.confirm && !confirm(d.confirm)) return; const r = await send(d.api); if (r.ok) toast(`${button.textContent.trim()}: done`); });

/* ---------- touchpad ---------- */
const pad = $('#pad');
const touches = new Map();
let motion = { dx: 0, dy: 0, scroll: 0 }, travelled = 0, started = 0, fingers = 0, flushing = false;
async function flush() {
  if (flushing) return;
  flushing = true;
  while (motion.dx || motion.dy || motion.scroll) {
    const next = motion;
    motion = { dx: 0, dy: 0, scroll: 0 };
    await api('/api/pointer', { body: next, quiet: true });
  }
  flushing = false;
}
pad.addEventListener('pointerdown', e => {
  pad.setPointerCapture(e.pointerId);
  if (!touches.size) { travelled = 0; started = Date.now(); fingers = 0; }
  touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
  fingers = Math.max(fingers, touches.size);
});
pad.addEventListener('pointermove', e => {
  const last = touches.get(e.pointerId);
  if (!last) return;
  const dx = e.clientX - last.x, dy = e.clientY - last.y;
  touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
  travelled += Math.abs(dx) + Math.abs(dy);
  if (fingers > 1) motion.scroll -= dy * 2; else { motion.dx += dx * 2.4; motion.dy += dy * 2.4; }
  flush();
});
['pointerup', 'pointercancel'].forEach(type => pad.addEventListener(type, e => {
  touches.delete(e.pointerId);
  if (type === 'pointerup' && !touches.size && fingers === 1 && travelled < 10 && Date.now() - started < 400) send('/api/pointer', { click: true });
}));

/* ---------- forms ---------- */
const form = (id, handler) => $(id).addEventListener('submit', e => { e.preventDefault(); handler(e.target); });
form('#text-form', async () => { const input = $('#text'); if (input.value) { await send('/api/text', { text: input.value }); input.value = ''; } });
form('#url-form', async () => { const r = await send('/api/cast', { url: $('#url').value.trim().replace(/^(?!https?:\/\/)/i, 'https://') }); if (r.ok) toast('Opened on TV'); });
form('#add-form', async f => { const r = await send('/api/apps', Object.fromEntries(new FormData(f))); if (r.ok) { f.reset(); toast('Added'); } });
form('#keys-form', async f => {
  const keys = Object.fromEntries([...new FormData(f)].filter(([, v]) => v.trim()));
  if (!Object.keys(keys).length) return toast('Enter a key first');
  const r = await send('/api/keys', keys);
  if (r.ok) { f.reset(); toast('Saved on the TV'); loadState(); }
});
form('#search-form', async () => {
  const q = $('#query').value.trim();
  if (!q) return;
  const box = $('#results');
  box.replaceChildren(el('p', { textContent: 'Searching…' }));
  const r = await api(`/api/search?q=${encodeURIComponent(q)}`);
  if (!r.ok) return box.replaceChildren();
  const chips = links => el('div', { className: 'chips' }, ...links.map(l => el('button', { type: 'button', textContent: l.label, onclick: () => send('/api/launch', { app: l.app, url: l.url }) })));
  const rows = [...r.videos, ...r.titles].map(m => el('div', { className: 'title' }, m.poster ? el('img', { src: m.poster, alt: '', loading: 'lazy' }) : null,
    el('div', {}, el('b', { textContent: m.title }), el('small', { textContent: m.year || '' }), chips(m.links))));
  box.replaceChildren(el('h2', { textContent: 'Search inside' }), chips(r.quick), el('div', { className: 'card' }, ...rows));
});
$$('[data-setting]').forEach(s => s.addEventListener('change', () => send('/api/settings', { [s.dataset.setting]: s.value })));
$$('[data-agent]').forEach(s => s.addEventListener('change', () => send('/api/settings', { agent: { [s.dataset.agent]: s.hasAttribute('data-bool') ? s.value === 'true' : s.value } })));

/* ---------- agent and voice ---------- */
function chat(text, who) {
  const box = $('#chat');
  box.append(el('div', { className: who, textContent: text }));
  while (box.children.length > 60) box.firstChild.remove();
  box.scrollTop = box.scrollHeight;
}
/* What the agent is doing, and the titles it found for a description ("a good family movie"). */
let agentBusy = false;
function agentState(state) {
  agentBusy = state !== 'idle';
  const line = $('#agent-state');
  line.hidden = !agentBusy;
  line.dataset.state = state;
  $('span', line).textContent = { listening: 'Listening…', thinking: 'Thinking…', speaking: 'Speaking…' }[state] || '';
}
function picksCard(e) {
  const box = $('#chat');
  const strip = el('section', { className: 'picks' }, el('strong', { textContent: e.heading }));
  const row = el('span', { className: 'strip' });
  for (const item of e.items) {
    const link = item.links.find(l => l.available) || item.links[0];
    const poster = el('img', { alt: '', loading: 'lazy' });
    if (item.poster) poster.src = item.poster;
    row.append(el('button', { type: 'button', onclick: () => link ? send('/api/launch', { app: link.app, url: link.url }) : send('/api/agent', { text: `search for ${item.title}` }) },
      poster, el('small', { textContent: item.title })));
  }
  strip.append(row);
  box.append(strip);
  box.scrollTop = box.scrollHeight;
}
form('#agent-form', () => { const input = $('#ask'); const text = input.value.trim(); if (!text) return; input.value = ''; send('/api/agent', { text }); });
let recorder = null;
$('#mic').addEventListener('click', async () => {
  const button = $('#mic'), input = $('#ask');
  const prompt = text => { input.placeholder = text; };
  if (recorder) { recorder.stop(); return; }
  if (!navigator.mediaDevices?.getUserMedia) return toast('Voice needs the Android app. In a browser, use your keyboard’s microphone.');
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch { return toast('Allow microphone access to talk to PULSE'); }
  const chunks = [];
  recorder = new MediaRecorder(stream);
  const limit = setTimeout(() => recorder?.stop(), 15000);
  // While you talk, PULSE stops speaking and the TV glows. The TV forgets it after 20 s, so a lost phone cannot leave it stuck.
  const listening = on => api('/api/agent/listening', { body: { on, ttl: 20 }, quiet: true });
  listening(true);
  const beat = setInterval(() => listening(true), 8000);
  recorder.ondataavailable = e => chunks.push(e.data);
  recorder.onstop = async () => {
    clearTimeout(limit);
    clearInterval(beat);
    listening(false);
    stream.getTracks().forEach(t => t.stop());
    const type = recorder.mimeType;
    recorder = null;
    button.classList.remove('recording');
    prompt('Thinking…');
    const data = new FormData();
    data.append('audio', new Blob(chunks, { type }), type.includes('mp4') ? 'speech.mp4' : type.includes('ogg') ? 'speech.ogg' : 'speech.webm');
    await api('/api/agent/voice', { body: data, timeout: 60000 });
    prompt('Ask PULSE');
  };
  recorder.start();
  button.classList.add('recording');
  prompt('Listening. Tap the microphone to send');
});

/* ---------- add-ons: the file waits on the TV until someone confirms it there ---------- */
$('#addon-button').addEventListener('click', () => $('#addon-file').click());
$('#addon-file').addEventListener('change', async e => {
  const file = e.target.files[0];
  if (!file) return;
  const data = new FormData();
  data.append('file', file);
  toast('Sending to the TV…');
  const r = await api('/api/addons/upload', { body: data, timeout: 120000 });
  e.target.value = '';
  if (r.ok) toast(`Look at the TV to finish installing ${r.manifest.name}`);
});

/* ---------- cast and snapshot ---------- */
async function upload(input, purpose) {
  const files = [...input.files];
  if (!files.length) return;
  let sent = 0;
  for (const file of files) {
    const data = new FormData();
    data.append('purpose', purpose);
    data.append('file', file);
    toast(files.length > 1 ? `Uploading ${sent + 1} of ${files.length}…` : 'Uploading…');
    const r = await api('/api/upload', { body: data, timeout: 600000 });
    if (!r.ok) break;
    sent++;
  }
  input.value = '';
  if (!sent) return;
  toast(purpose === 'cast' ? 'Showing on TV' : purpose === 'ambient' ? `${sent} ambient photo(s) added`
    : 'Wallpaper added. Choose it in TV Settings.');
}
$('#cast-file').addEventListener('change', e => upload(e.target, 'cast'));
$('#wall-file').addEventListener('change', e => upload(e.target, 'wallpaper'));
$('#amb-file').addEventListener('change', e => upload(e.target, 'ambient'));
$('#shot-button').addEventListener('click', () => {
  const image = $('#shot');
  image.onerror = () => toast('Screen not available');
  image.src = `${base}/api/screenshot?t=${encodeURIComponent(token)}&n=${Date.now()}`;
  image.hidden = false;
});

/* ---------- system ---------- */
async function loadSystem() {
  const [s, u] = await Promise.all([api('/api/system', { quiet: true }), api('/api/updates', { quiet: true })]);
  const line = (label, value) => el('div', { className: 'line' }, el('span', { textContent: label }), el('b', { textContent: value }));
  const action = (label, onclick) => el('button', { className: 'line tap action', textContent: label, onclick });
  if (s.ok) $('#info').replaceChildren(line('TV remote (CEC)', s.cec.detail), line('Volume', `${s.volume.level}%`),
    line('Temperature', `${s.temperature} °C`), line('Memory', `${(s.memory.used / 2 ** 30).toFixed(1)} / ${(s.memory.total / 2 ** 30).toFixed(1)} GB`), line('Address', s.ip || 'Offline'));
  if (!u.ok) return;
  const running = u.progress.state === 'running';
  const rows = [line('System packages', running ? `${u.progress.percent}% ${u.progress.message}` : `${u.packages.length} available`)];
  if (u.packages.length && !running) rows.push(action('Update the Pi now', async () => {
    if (!confirm('Install updates now? Do not unplug the Pi while it runs.')) return;
    const r = await send('/api/updates/apply');
    if (r.ok) loadSystem();
  }));
  const latest = u.app.latest;
  rows.push(line('PULSE', latest ? `${u.app.current || ''} → ${latest.name}${u.app.compulsory ? ' (required)' : ''}` : `${u.app.current || ''} · up to date`));
  if (u.app.error) rows.push(line('PULSE update', u.app.error));
  if (latest) rows.push(action(`Update PULSE to ${latest.name}`, async () => {
    if (!confirm(`Install ${latest.name}? PULSE restarts when it is finished.`)) return;
    const r = await send('/api/updates/app');
    if (r.ok) toast('Updating PULSE…');
  }));
  if (u.reboot_required) rows.push(line('Restart needed', 'to finish updating'));
  rows.push(action('Check for updates', async () => { await send('/api/updates/check'); toast('Checking…'); setTimeout(loadSystem, 12000); }));
  $('#updates').replaceChildren(...rows);
  if (running) setTimeout(loadSystem, 3000);
}
$('#backup').addEventListener('click', async () => { const r = await send('/api/backup'); if (r.ok) toast(`Saved to ${r.path}`); });
$('#forget').addEventListener('click', () => {
  if (!confirm('Unpair this phone?')) return;
  token = '';
  store.set('pulse_token', '');
  showConnect();
});

if (servedByTv) base = location.origin;
const scanned = servedByTv && readPairingCode(location.href);   // the phone's camera app opened the TV's code
if (location.hash) history.replaceState(null, '', location.pathname);
if (base && token) showApp(); else showConnect();
if (scanned && !token) pairWith(scanned);
