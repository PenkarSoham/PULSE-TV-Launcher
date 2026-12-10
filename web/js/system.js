/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Setup assistant, integrity check, updates, screensaver, pairing, casting, polling and start-up. */

const progressBar = percent => h('div', { class: 'progressbar' }, h('i', { style: `transform:scaleX(${percent / 100})` }));

/* ---------- integrity check ---------- */
let integrityLayer = null;
function showIntegrity() {
  if (integrityLayer) return;
  const body = h('div', { class: 'column' });
  integrityLayer = ui.open(h('div', { class: 'sheet wide' }, h('div', { class: 'heading' }, h('span', { class: 'badge warn' }, icon('shield')),
    h('h1', {}, 'System integrity check')), body), { cls: 'solid', locked: true });
  const layer = integrityLayer;
  const glyph = { ok: 'checkCircle', warn: 'alert', fail: 'close' }, rank = { fail: 0, warn: 1, ok: 2 };
  let shape = '';
  const update = async () => {
    const r = await api('/api/integrity', { quiet: true });
    if (layer !== integrityLayer) return;
    if (r.ok) {
      const busy = r.running || r.repairing;
      const next = JSON.stringify([r.progress, r.step, r.results.length, busy]);
      if (next !== shape) {
        shape = next;
        const bad = r.results.filter(x => x.status === 'fail').length, warn = r.results.filter(x => x.status === 'warn').length;
        const focusedRepair = document.activeElement?.dataset.repair !== undefined;
        body.replaceChildren(...[
          r.unclean ? h('p', {}, 'The Raspberry Pi lost power or was not switched off with PULSE’s Shut down button. Please wait while the system is checked. Do not unplug it.') : null,
          progressBar(r.progress),
          h('p', {}, r.repairing ? 'Repairing. This can take several minutes…' : busy ? `${r.step}… ${r.progress}%` : bad ? `${bad} problem(s) need attention.` : warn ? `Check finished with ${warn} warning(s).` : 'No problems found.'),
          // While checking, the newest result stays in view.
          h('div', { class: 'scroll' }, (busy ? [...r.results].reverse() : [...r.results].sort((a, b) => rank[a.status] - rank[b.status]))
            .map(x => h('div', { class: 'item' }, icon(glyph[x.status], `status-${x.status}`), h('span', { class: 'main' }, x.name, h('small', {}, x.detail))))),
          busy ? null : h('div', { class: 'buttons' },
            bad || r.broken.length ? focusable({ class: 'btn', 'data-repair': true, onclick: () => post('/api/integrity/repair') }, 'Repair') : null,
            focusable({ class: 'btn primary', 'data-autofocus': true, onclick: async () => {
              const a = await post('/api/integrity/ack');
              if (!a.ok) return;
              ui.close(layer);
              integrityLayer = null;
              afterBoot();
            } }, 'Continue')),
        ].filter(Boolean));
        if (!busy && ui.top === layer && !focusedRepair) ui.focusFirst();
      }
    }
    setTimeout(update, 1000);
  };
  update();
}

/* ---------- system updates ---------- */
let updateLayer = null;
function showUpdatePrompt(status, manual) {
  if (updateLayer || !status.packages.length) { if (manual) toast('No system updates'); return; }
  const names = status.packages.slice(0, 40).map(p => `${p.name} ${p.new}`);
  const content = h('div', { class: 'scroll' },
    h('p', {}, `${status.packages.length} package update(s) are ready for your Raspberry Pi. Install now, or wait?`),
    h('p', { style: 'font-size:.9rem' }, names.join(', ') + (status.packages.length > 40 ? '…' : '')),
    h('div', { class: 'buttons' },
      focusable({ class: 'btn', onclick: () => { post('/api/updates/snooze', { hours: 168 }); ui.close(layer); } }, `${t('later')} (7 days)`),
      focusable({ class: 'btn', 'data-autofocus': true, onclick: () => { post('/api/updates/snooze', { hours: 24 }); ui.close(layer); } }, `${t('later')} (tomorrow)`),
      focusable({ class: 'btn primary', onclick: async () => {
        if (!status.helper) return toast('Run ./install.sh once to allow PULSE to install updates');
        const r = await post('/api/updates/apply');
        if (r.ok) { ui.close(layer); showUpdateProgress(); }
      } }, t('update'))));
  const layer = updateLayer = sheet(t('updates'), null, content, { wide: true, onClose: () => { updateLayer = null; } });
}
let progressLayer = null;
function showUpdateProgress() {
  if (progressLayer) return;
  const body = h('div', { class: 'scroll' });
  const layer = progressLayer = ui.open(h('div', { class: 'sheet' }, h('h1', {}, 'Installing updates'), body), { cls: 'solid', locked: true });
  const update = async () => {
    const r = await api('/api/updates', { quiet: true });
    if (progressLayer !== layer) return;
    if (r.ok) {
      const p = r.progress, running = p.state === 'running';
      const close = () => { ui.close(layer); progressLayer = null; };
      body.replaceChildren(...[
        h('p', {}, running ? 'Do not switch off or unplug the Raspberry Pi.' : p.message),
        progressBar(p.percent),
        h('p', {}, `${p.percent}% · ${p.message}`),
        running ? null : h('div', { class: 'buttons' },
          focusable({ class: 'btn', 'data-autofocus': true, onclick: close }, p.state === 'done' && r.reboot_required ? t('later') : t('done')),
          p.state === 'done' && r.reboot_required ? focusable({ class: 'btn primary', onclick: () => post('/api/power', { action: 'restart' }) }, t('restart')) : null),
      ].filter(Boolean));
      if (!running) { if (!body.contains(document.activeElement)) ui.focusFirst(); return; }
    }
    setTimeout(update, 1500);
  };
  update();
}
/* ---------- PULSE updates (GitHub releases) ---------- */
/* Optional updates can wait; a compulsory one locks the launcher and installs itself after a countdown. */
let appLayer = null;
function showAppUpdate(r, manual) {
  const a = r.app, L = a.latest;
  if (!L) { if (manual) toast(a.error || `PULSE is up to date (${a.current})`); return; }
  if (appLayer) return;
  const required = a.required;
  const body = h('div', { class: 'scroll' });
  let timer = null, left = 60, button = null;
  const layer = appLayer = ui.open(h('div', { class: 'sheet wide' },
    h('h1', {}, required ? 'Required PULSE update' : 'PULSE update available'), body),
  { cls: required ? 'solid' : '', locked: required, onClose: () => { appLayer = null; clearInterval(timer); } });
  const watch = async () => {
    const s = await api('/api/updates', { quiet: true });
    if (appLayer !== layer) return;
    if (s.ok && s.app.current === L.tag) return location.reload();
    if (s.ok && !s.app.busy && s.app.error) return draw(s.app.error);
    setTimeout(watch, 2000);
  };
  const install = async () => {
    clearInterval(timer);
    body.replaceChildren(h('p', {}, `Installing ${L.name}. Do not switch off or unplug the Raspberry Pi.`),
      h('p', {}, 'PULSE restarts by itself when the update is in.'));
    const res = await post('/api/updates/app');
    if (!res.ok) return draw(res.error || 'The update could not start');
    setTimeout(watch, 2500);
  };
  const draw = error => {
    clearInterval(timer);
    button = focusable({ class: 'btn primary', 'data-autofocus': true, onclick: install }, error ? 'Try again' : t('update'));
    body.replaceChildren(...[
      h('p', {}, required ? `${L.name} is required. PULSE may not work correctly until it is installed.`
        : `${L.name} is ready to install. This TV box has ${a.current}.`),
      error ? h('p', { style: 'color:#ff8a8a' }, error) : null,
      L.notes ? h('p', { style: 'font-size:.9rem;white-space:pre-line' }, L.notes.slice(0, 700)) : null,
      h('div', { class: 'buttons' }, ...[
        required ? null : focusable({ class: 'btn', onclick: () => { sessionStorage.setItem(`pulse_app_later_${L.tag}`, '1'); ui.close(layer); } }, t('later')),
        button].filter(Boolean)),
    ].filter(Boolean));
    ui.focusFirst();
    if (required && !error) {
      const tick = () => { button.textContent = `${t('update')} (${left})`; if (left-- <= 0) install(); };
      tick();
      timer = setInterval(tick, 1000);
    }
  };
  draw(a.error && required ? a.error : '');
}
function maybeAskAppUpdate(r) {
  const a = r.app;
  if (!a?.latest || !P.settings.setup_done || integrityLayer || progressLayer || appLayer) return;
  if (a.required) { if (ambientLayer) setAmbient(false); return showAppUpdate(r); }
  if (sessionStorage.getItem(`pulse_app_later_${a.latest.tag}`) || ui.top || ambientLayer) return;
  showAppUpdate(r);
}
let asked = false;
function maybeAskUpdate(status) {
  if (asked || sessionStorage.getItem('pulse_update_asked') || !P.settings.setup_done || integrityLayer || ui.top || ambientLayer) return;
  if (status.packages.length && !status.snoozed && status.progress.state !== 'running') {
    asked = true;
    sessionStorage.setItem('pulse_update_asked', '1');
    showUpdatePrompt(status);
  }
}

/* ---------- screensaver ---------- */
let ambientLayer = null;
function setAmbient(on) {
  if (on && !ambientLayer) {
    if (integrityLayer || progressLayer) return;
    const stage = h('div', { class: 'amb-stage' });
    ambientLayer = ui.open(h('div', { style: 'position:absolute;inset:0' }, stage,
      h('div', { id: 'ambient-clock' }, h('b'), h('span'), h('span', { style: 'display:block;opacity:.7' }, weatherHead))), { cls: 'black' });
    ambientBg.start(stage);
    tick();
  } else if (!on && ambientLayer) {
    ambientBg.stop();
    ui.close(ambientLayer);
    ambientLayer = null;
  }
}
P.hooks.wake = () => {
  if (!ambientLayer) return false;
  setAmbient(false);
  post('/api/ambient', { on: false });
  return true; // the key that wakes the screen does nothing else
};

/* ---------- pairing ---------- */
let pairLayer = null;
async function openPairing() {
  const r = await post('/api/pair/start');
  if (!r.ok) return;
  pairLayer = sheet('Pair your phone', 'In the PULSE app enter the address and this code. The code works once and expires in 3 minutes.',
    h('div', { class: 'column' }, h('div', { class: 'pairing' }, r.qr ? h('img', { class: 'qr', src: r.qr, alt: 'QR code' }) : null,
      h('div', { class: 'details' }, h('p', {}, 'Address  ', h('b', {}, r.url.replace(/\/remote\/$/, ''))), h('div', { class: 'pin' }, r.pin),
        h('p', {}, `No app? Open ${r.url} in the phone’s browser.`))),
      h('div', { class: 'buttons' }, focusable({ class: 'btn', onclick: () => ui.close() }, t('done')))),
    { onClose: () => { pairLayer = null; post('/api/pair/stop'); } });
}

/* ---------- casting from the phone ---------- */
let castLayer = null;
/* A cast is shown once: closing it (or the end of a video) deletes the file from the TV box. */
function showCast(event) {
  if (castLayer) ui.close(castLayer);
  const name = decodeURIComponent(event.url.split('/').pop());
  const media = event.type === 'video'
    ? h('video', { class: 'media', src: src(event.url), autoplay: true, controls: false })
    : h('img', { class: 'media', src: src(event.url), alt: '' });
  const layer = castLayer = ui.open(media, { cls: 'black', onClose: () => { if (castLayer === layer) castLayer = null; post('/api/cast/done', { name }); }, onKey: e => {
    if (media.tagName !== 'VIDEO') return false;
    if (e.key === 'Enter' || e.key === ' ') media.paused ? media.play() : media.pause();
    else if (e.key === 'ArrowLeft') media.currentTime -= 10;
    else if (e.key === 'ArrowRight') media.currentTime += 10;
    else return false;
    return true;
  } });
  if (media.tagName === 'VIDEO') media.addEventListener('ended', () => ui.close(layer));
}

/* ---------- first-run setup ---------- */
function openSetup() {
  if (ui.stack.some(l => l.setup)) return;
  const body = h('div', { class: 'scroll setup' });
  const layer = ui.open(h('div', { class: 'sheet wide' }, body), { cls: 'solid', locked: true, setup: true });
  let step = 0;
  const entry = (label, value, run) => focusable({ class: 'item', onclick: run }, h('span', { class: 'main' }, label),
    h('span', { class: 'value' }, value || ''), icon('chevronRight', 'chevron'));
  const dialog = item => entry(item.label, item.value, item.run);
  const steps = [
    ['Welcome to PULSE', 'Choose your language.', () => [dialog(choice(t('language'), P.settings.language, LANGS.map((l, i) => [l, LANG_NAMES[i]]), v => set('language', v).then(render)))]],
    ['Your profile', 'Name the first profile. You can add up to three.', () => {
      const p = P.profiles.profiles.find(x => x.id === P.profiles.active);
      const edit = (name, color) => post('/api/profiles', { action: 'edit', id: p.id, name, color }).then(refresh).then(render);
      return [entry('Name', p.name, async () => { const name = await ask('Profile name', { value: p.name }); if (name) edit(name, p.color); }),
        h('div', { class: 'swatches' }, COLORS.map(c => focusable({ class: `swatch ${c === p.color ? 'current' : ''}`, style: `background:${c}`, 'aria-label': 'Profile colour', onclick: () => edit(p.name, c) })))];
    }],
    [t('appearance'), 'Pick how Home looks.', () => [
      dialog(choice('Layout', P.settings.appearance, [['scenes', 'Night Scenes'], ['classic', 'Classic']], v => set('appearance', v).then(render))),
      dialog(choice('Scene', P.settings.scene, SCENES, v => set('scene', v).then(loadWallpaper).then(render)))]],
    ['Location', 'Used for weather, news and what is available to stream.', () => [dialog(CATEGORIES.home.rows().find(x => x.label === 'Location'))]],
    ['Phone and API keys', 'All optional. Keys can also be entered from the phone app after pairing.', () => [entry('Pair a phone', '', openPairing),
      ...CATEGORIES.agent.rows().filter(x => /API key/.test(x.label)).map(dialog)]],
    ['Your remote', 'Home: home. Home twice: recent apps. Home three times: control panel. Red: search. Hold OK on any app or card for more options.',
      () => [entry('Change a button', '', captureButton)]],
  ];
  const render = () => {
    const [title, text, content] = steps[step];
    const keep = $$('[data-f]', body).indexOf(document.activeElement);
    body.replaceChildren(h('div', { class: 'steps', 'aria-label': `Step ${step + 1} of ${steps.length}` }, steps.map((_, i) => h('i', { class: i <= step ? 'done' : '' }))),
      h('h1', {}, title), h('p', {}, text), ...content(),
      h('div', { class: 'buttons' },
        step ? focusable({ class: 'btn', onclick: () => { step--; render(); } }, t('back')) : null,
        focusable({ class: 'btn primary', 'data-autofocus': true, onclick: async () => {
          if (step < steps.length - 1) { step++; render(); return; }
          await saveSettings({ setup_done: true });
          ui.close(layer);
          afterBoot();
        } }, step < steps.length - 1 ? t('next') : t('done'))) || '');
    if (ui.top === layer) {
      const items = $$('[data-f]', body);
      ui.focus(keep >= 0 && items[keep] && layer.step === step ? items[keep] : $('[data-autofocus]', body), true);
    }
    layer.step = step;
  };
  render();
}

/* ---------- agent bubble ---------- */
let bubbleTimer;
function agentEvent(e) {
  const chat = ui.stack.find(l => l.agent);
  if (chat) chat.add(e.text, e.role);
  if (chat || P.settings.agent.captions !== false) return;   // the caption at the bottom shows replies now
  const bubble = $('#bubble');
  bubble.textContent = e.role === 'user' ? `“${e.text}”` : e.text;
  bubble.hidden = false;
  clearTimeout(bubbleTimer);
  bubbleTimer = setTimeout(() => { bubble.hidden = true; }, Math.min(15000, 4000 + e.text.length * 45));
}

/* ---------- state sync ---------- */
async function refresh() {
  const r = await api('/api/bootstrap', { quiet: true });
  if (!r.ok) return null;
  Object.assign(P, { settings: r.settings, apps: r.apps, profiles: r.profiles, keys: r.keys, actions: r.actions, defaultMap: r.default_map, version: r.version, voices: r.voices, addons: r.addons });
  applyAppearance();
  buildHome();
  renderApps();
  renderSettings();
  return r;
}
let lastShape = '';
function onSettings() {
  applyAppearance();
  const s = P.settings;
  const shape = JSON.stringify([s.appearance, s.dock_scale, s.dock_rows, s.widgets, s.search_button, s.language, s.location, s.units, s.weather_provider, s.football_leagues, s.football_teams, s.news_country, s.prayer_method]);
  if (shape !== lastShape) { lastShape = shape; buildHome(); }
  loadWallpaper();
  renderSettings();
  const source = JSON.stringify([s.region, s.language]);
  if (onSettings.source && onSettings.source !== source) loadRails();
  onSettings.source = source;
}

const HANDLERS = {
  apps: () => refresh(),
  settings: () => refresh().then(() => loadWallpaper()),
  history: () => renderHistory(),
  wallpaper: () => loadWallpaper(),
  agent: agentEvent,
  agent_state: e => agentFx.state(e.state),
  caption: e => agentFx.caption(e),
  addon_staged: e => offerAddon(e.token, e.manifest, e.requirements, e.action, e.installed_version),
  toast: e => toast(e.text),
  volume: e => volumeToast(e.level, e.muted),
  cast: showCast,
  search: e => { const open = ui.stack.find(l => l.search); if (open) ui.close(open); openSearch(e.query); },
  captured: e => P.hooks.captured?.(e.key),
  paired: () => { if (pairLayer) ui.close(pairLayer); toast('Phone paired'); renderSettings(); },
  ambient: e => setAmbient(e.on),
  updates: () => api('/api/updates', { quiet: true }).then(r => r.ok && maybeAskUpdate(r)),
  app_update: () => api('/api/updates', { quiet: true }).then(r => r.ok && maybeAskAppUpdate(r)),
};
let seq = -1, wasHome = true;
async function poll() {
  const r = await api(`/api/poll?since=${seq}`, { quiet: true });
  if (r.ok) {
    if (seq >= 0) r.events.forEach(e => HANDLERS[e.kind]?.(e));
    seq = r.seq;
    P.overlayOpen = r.overlay;
  }
  setTimeout(poll, document.hidden ? 3000 : agentFx.busy ? 200 : 700);
}

/* ---------- routes used by the remote and control panel ---------- */
function route() {
  const [name, ...rest] = location.hash.slice(1).split('/');
  if (!name) return;
  history.replaceState(null, '', location.pathname);
  if (integrityLayer || progressLayer || appLayer?.locked || ui.stack.some(l => l.setup)) return;
  setAmbient(false);
  ui.closeAll();
  if (name === 'search') openSearch(rest.length ? decodeURIComponent(rest.join('/')) : '');
  else if (name === 'settings') openSettings(rest[0]);
  else if (name === 'agent') openAgent();
  else if (name === 'picks') openPicks();
  else ui.focusFirst();
}
window.addEventListener('hashchange', route);

/* ---------- start ---------- */
async function afterBoot() {
  if (!P.settings.setup_done) return openSetup();
  const r = await api('/api/updates', { quiet: true });
  if (!r.ok) return;
  if (r.progress.state === 'running') showUpdateProgress();
  else { maybeAskAppUpdate(r); maybeAskUpdate(r); }
}

async function start() {
  const boot = $('#boot');
  const seen = sessionStorage.getItem('pulse_booted');
  if (seen) boot.remove();
  let first = await refresh();
  while (!first) { await new Promise(r => setTimeout(r, 1000)); first = await refresh(); }
  seq = first.seq;
  onSettings.source = JSON.stringify([P.settings.region, P.settings.language]);
  lastShape = '';
  await loadWallpaper();
  ui.focusFirst();
  post('/api/ui/ready');
  post('/api/overlay/close');
  if (!seen) {
    sessionStorage.setItem('pulse_booted', '1');
    setTimeout(() => { boot.style.opacity = '0'; setTimeout(() => boot.remove(), 700); }, 900);
  }
  loadRails();
  poll();
  setInterval(tick, 1000);
  setInterval(loadWallpaper, 30000);
  setInterval(() => P.settings.widgets.forEach(loadWidget), 120000);
  setInterval(() => { if (Date.now() - railsLoaded > 3 * 3600e3 && !ui.top) loadRails(); }, 600000);
  if (first.integrity.pending || first.integrity.running) showIntegrity();
  else if (first.ambient) setAmbient(true);
  else if (!location.hash) afterBoot();
  route();
}
start();
