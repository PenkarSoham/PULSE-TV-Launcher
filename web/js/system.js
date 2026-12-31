/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Setup assistant, integrity check, updates, screensaver, pairing, casting, polling and start-up. */

const progressBar = percent => h('div', { class: 'progressbar' }, h('i', { style: `transform:scaleX(${percent / 100})` }));

/* ---------- integrity check ---------- */
let integrityLayer = null;
function showIntegrity() {
  if (integrityLayer) return;
  const canvas = h('canvas', { class: 'p-fx' });
  const title = h('h1', { class: 'p-title' }, 'Checking your system');
  const sub = h('p', { class: 'p-sub' });
  let mark = h('div', { class: 'p-logo' });
  const fill = h('i', { style: 'transform:scaleX(0)' });
  const bar = h('div', { class: 'p-bar' }, fill);
  const pct = h('div', { class: 'p-pct' }, '0%');
  const note = h('p', { class: 'p-note' }, 'Please do not switch off or unplug the Raspberry Pi.');
  const results = h('div', { class: 'p-results', hidden: true });
  const buttons = h('div', { class: 'p-buttons', hidden: true });
  const stop = ps5Backdrop(canvas);
  const layer = integrityLayer = ui.open(h('div', { class: 'p-screen' }, canvas,
    h('div', { class: 'p-center' }, mark, title, sub, bar, pct, results, buttons, note)),
  { cls: 'solid ps5', locked: true, onClose: () => { stop(); integrityLayer = null; } });
  const skip = async () => {
    const a = await post('/api/integrity/skip');
    if (!a.ok) return;
    ui.close(layer);
    afterBoot();
  };
  const glyph = { ok: 'checkCircle', warn: 'alert', fail: 'close' }, rank = { fail: 0, warn: 1, ok: 2 };
  const proceed = async () => {
    const a = await post('/api/integrity/ack');
    if (!a.ok) return;
    ui.close(layer);
    afterBoot();
  };
  let shape = '', timer = null;
  const update = async () => {
    const r = await api('/api/integrity', { quiet: true });
    if (layer !== integrityLayer) return;
    if (r.ok) {
      const busy = r.running || r.repairing;
      fill.style.transform = `scaleX(${r.progress / 100})`;
      pct.textContent = `${r.progress}%`;
      const next = JSON.stringify([r.step, r.results.length, busy, r.repairing, r.finished]);
      if (next !== shape) {
        shape = next;
        const bad = r.results.filter(x => x.status === 'fail').length, warn = r.results.filter(x => x.status === 'warn').length;
        const focusedRepair = document.activeElement?.dataset.repair !== undefined;
        results.hidden = busy || !r.results.length || (!bad && !warn);
        buttons.hidden = busy;
        bar.hidden = pct.hidden = !busy;
        note.hidden = !busy;
        if (!busy && !r.finished) {
          // Owed after an unclean shutdown, not started: the person decides.
          title.textContent = 'PULSE was not shut down properly';
          sub.textContent = 'A quick check makes sure nothing was damaged. It takes a few seconds.';
          note.hidden = true;
          buttons.replaceChildren(
            focusable({ class: 'p-pill', 'data-autofocus': true, onclick: () => post('/api/integrity/start') }, 'Check now'),
            focusable({ class: 'p-pill', onclick: skip }, 'Skip for now'));
          if (ui.top === layer) ui.focusFirst();
        } else if (busy) {
          title.textContent = r.repairing ? 'Repairing your system' : 'Checking your system';
          sub.textContent = r.repairing ? 'This can take several minutes.' : r.unclean ? 'The Raspberry Pi lost power or was not switched off with PULSE. A quick check makes sure everything is fine.' : r.step;
        } else {
          title.textContent = bad ? 'Your system needs attention' : warn ? 'Check finished with a warning' : 'Everything looks good';
          sub.textContent = bad ? `${bad} problem(s) found.` : warn ? `${warn} warning(s). PULSE will keep working.` : 'No problems found.';
          if (!bad && !warn) {
            const done = h('div', { style: 'height:11rem;display:flex;align-items:center' });
            done.innerHTML = '<svg class="p-check" viewBox="0 0 52 52"><circle cx="26" cy="26" r="24"/><path d="M15 27l8 8 15-17"/></svg>';
            mark.replaceWith(mark = done);
          }
          results.replaceChildren(...r.results.filter(x => x.status !== 'ok').sort((a, b) => rank[a.status] - rank[b.status]).map(x =>
            h('div', { class: 'p-row' }, icon(glyph[x.status], `status-${x.status}`), h('span', {}, x.name, h('small', {}, x.detail)))));
          buttons.replaceChildren(...[
            bad || r.broken.length ? focusable({ class: 'p-pill', 'data-repair': true, onclick: () => post('/api/integrity/repair') }, 'Repair') : null,
            focusable({ class: 'p-pill', 'data-autofocus': true, onclick: proceed }, 'Continue')].filter(Boolean));
          if (ui.top === layer && !focusedRepair) ui.focusFirst();
          if (!bad && !warn && !timer) timer = setTimeout(() => { if (layer === integrityLayer) proceed(); }, 2200);
        }
      }
    }
    setTimeout(update, 700);
  };
  update();
}

/* ---------- system updates ---------- */
let updateLayer = null;
function showUpdatePrompt(status, manual) {
  if (updateLayer || !status.packages.length) { if (manual) toast('No system updates'); return; }
  const names = status.packages.slice(0, 40).map(p => `${p.name} ${p.new}`);
  const layer = updateLayer = ps5Popup({ kicker: t('updates'), title: `${status.packages.length} system update(s) ready`, wide: true,
    text: names.join(', ') + (status.packages.length > 40 ? '…' : ''),
    buttons: [
      { label: `${t('later')} (7 days)`, run: () => post('/api/updates/snooze', { hours: 168 }) },
      { label: `${t('later')} (tomorrow)`, run: () => post('/api/updates/snooze', { hours: 24 }) },
      { label: t('update'), primary: true, run: async () => {
        if (!status.helper) return toast('Run ./install.sh once to allow PULSE to install updates');
        const r = await post('/api/updates/apply');
        if (r.ok) showUpdateProgress();
      } }] });
  layer.onClose = () => { updateLayer = null; };
}
let progressLayer = null;
function showUpdateProgress() {
  if (progressLayer) return;
  sessionStorage.removeItem('pulse_update_bg');
  $('#upchip')?.remove();
  const canvas = h('canvas', { class: 'p-fx' });
  const title = h('h1', { class: 'p-title' }, 'Installing updates');
  const sub = h('p', { class: 'p-sub' });
  const fill = h('i', { style: 'transform:scaleX(0)' });
  const pct = h('div', { class: 'p-pct' });
  const buttons = h('div', { class: 'p-buttons', hidden: true });
  const note = h('p', { class: 'p-note' }, 'Do not switch off or unplug the Raspberry Pi.');
  const stop = ps5Backdrop(canvas);
  const layer = progressLayer = ui.open(h('div', { class: 'p-screen' }, canvas,
    h('div', { class: 'p-center' }, h('div', { class: 'p-logo small' }), title, sub, h('div', { class: 'p-bar' }, fill), pct, buttons, note)),
  { cls: 'solid ps5', locked: true, onClose: () => { stop(); progressLayer = null; } });
  const update = async () => {
    const r = await api('/api/updates', { quiet: true });
    if (progressLayer !== layer) return;
    if (r.ok) {
      const p = r.progress, running = p.state === 'running';
      fill.style.transform = `scaleX(${p.percent / 100})`;
      pct.textContent = `${p.percent}%`;
      sub.textContent = p.message;
      note.hidden = !running;
      if (running && buttons.hidden) {
        buttons.hidden = false;
        buttons.replaceChildren(focusable({ class: 'p-pill', 'data-autofocus': true, 'data-background': true,
          onclick: () => { ui.close(layer); watchUpdates(); } }, 'Continue in background'));
        ui.focusFirst();
      }
      if (!running) {
        title.textContent = p.state === 'done' ? 'Updates installed' : 'Update finished';
        buttons.hidden = false;
        buttons.replaceChildren(
          focusable({ class: 'p-pill', 'data-autofocus': true, onclick: () => ui.close(layer) }, p.state === 'done' && r.reboot_required ? t('later') : t('done')),
          p.state === 'done' && r.reboot_required ? focusable({ class: 'p-pill', onclick: () => post('/api/power', { action: 'restart' }) }, t('restart')) : '');
        if (!layer.el.contains(document.activeElement)) ui.focusFirst();
        return;
      }
    }
    setTimeout(update, 1500);
  };
  update();
}
/* The installation carries on while the TV is used; a small label shows how far it is. */
let watching = false;
async function watchUpdates() {
  sessionStorage.setItem('pulse_update_bg', '1');
  if (watching) return;
  watching = true;
  const chip = $('#upchip') || document.body.appendChild(h('div', { id: 'upchip' }));
  while (sessionStorage.getItem('pulse_update_bg')) {
    const r = await api('/api/updates', { quiet: true });
    if (r.ok && r.progress.state !== 'running') break;
    if (r.ok) chip.textContent = `Installing updates · ${r.progress.percent}% · keep the Pi on`;
    await new Promise(done => setTimeout(done, 3000));
  }
  watching = false;
  chip.remove();
  if (sessionStorage.getItem('pulse_update_bg')) {   // finished on its own: say how it went
    sessionStorage.removeItem('pulse_update_bg');
    showUpdateProgress();
  }
}
/* ---------- PULSE updates (GitHub releases) ---------- */
/* Optional updates can wait; a compulsory one locks the launcher and installs itself after a countdown. */
let appLayer = null;
function showAppUpdate(r, manual) {
  const a = r.app, L = a.latest;
  if (!L) { if (manual) toast(a.error || `PULSE is up to date (${a.current})`); return; }
  if (appLayer) return;
  const required = a.required;
  const body = h('div', { class: 'p-center', style: 'gap:.9rem' });
  let timer = null, left = 60, button = null;
  const canvas = h('canvas', { class: 'p-fx' });
  const stop = ps5Backdrop(canvas);
  const layer = appLayer = ui.open(h('div', { class: 'p-screen' }, canvas, body),
    { cls: 'solid ps5', locked: required, onClose: () => { appLayer = null; clearInterval(timer); stop(); } });
  const watch = async () => {
    const s = await api('/api/updates', { quiet: true });
    if (appLayer !== layer) return;
    if (s.ok && s.app.current === L.tag) return location.reload();
    if (s.ok && !s.app.busy && s.app.error) return draw(s.app.error);
    setTimeout(watch, 2000);
  };
  const install = async () => {
    clearInterval(timer);
    body.replaceChildren(h('div', { class: 'p-spin' }), h('h1', { class: 'p-title' }, `Installing ${L.name}`),
      h('p', { class: 'p-sub' }, 'PULSE restarts by itself when the update is in.'), h('p', { class: 'p-note' }, 'Do not switch off or unplug the Raspberry Pi.'));
    const res = await post('/api/updates/app');
    if (!res.ok) return draw(res.error || 'The update could not start');
    setTimeout(watch, 2500);
  };
  const draw = error => {
    clearInterval(timer);
    button = focusable({ class: 'p-pill', 'data-autofocus': true, onclick: install }, error ? 'Try again' : t('update'));
    body.replaceChildren(...[
      h('div', { class: 'p-logo small' }),
      h('h1', { class: 'p-title' }, required ? 'Required PULSE update' : 'PULSE update available'),
      h('p', { class: 'p-sub' }, required ? `${L.name} is required. PULSE may not work correctly until it is installed.` : `${L.name} is ready to install. This TV box has ${a.current}.`),
      error ? h('p', { class: 'p-sub', style: 'color:#ff8a8a' }, error) : null,
      L.notes ? h('p', { class: 'p-sub', style: 'white-space:pre-line;font-size:.95rem' }, L.notes.slice(0, 500)) : null,
      h('div', { class: 'p-buttons' }, ...[
        required ? null : focusable({ class: 'p-pill', onclick: () => { sessionStorage.setItem(`pulse_app_later_${L.tag}`, '1'); ui.close(layer); } }, t('later')),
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
  pairLayer = sheet('Pair your phone', 'Scan the QR code with the PULSE app or your camera, or enter the address and code. The code works once and expires in 3 minutes.',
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
  P.news = r.news; P.addonNotices = r.addon_notices;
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
  addon_staged: e => offerAddon(e.token, e.manifest, e.requirements, e.action, e.installed_version, e.compat),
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
/* After an update PULSE says so once, with confetti. Add-ons installed or updated from a terminal are announced the same way, without it. */
function showNews() {
  const news = P.news, notices = P.addonNotices || [];
  P.news = null; P.addonNotices = [];
  const addonCard = () => {
    if (!notices.length) return;
    post('/api/ack/addons');
    const verb = n => n.action === 'update' ? 'updated' : 'installed';
    ps5Popup({ kicker: 'Add-ons', title: notices.length === 1 ? `${notices[0].name} ${verb(notices[0])}` : `${notices.length} add-ons changed`,
      text: notices.map(n => `${n.name} ${verb(n)} · version ${n.version}`).join('\n') });
  };
  if (!news) return addonCard();
  post('/api/ack/news');
  const layer = ps5Popup({ kicker: 'Updated', title: `PULSE is now version ${news.version}`, party: true,
    text: news.notes || `Updated from ${news.previous}.` });
  layer.onClose = addonCard;
  return true;
}

async function afterBoot() {
  if (!P.settings.setup_done) return openSetup();
  showNews();
  const r = await api('/api/updates', { quiet: true });
  if (!r.ok) return;
  if (r.progress.state === 'running') sessionStorage.getItem('pulse_update_bg') ? watchUpdates() : showUpdateProgress();
  else { maybeAskAppUpdate(r); maybeAskUpdate(r); }
}

async function start() {
  const boot = $('#boot');
  const seen = sessionStorage.getItem('pulse_booted');
  const intro = seen ? null : bootIntro($('#boot-canvas'));
  if (seen) boot.remove();
  // Two frames: the black boot screen is on the TV, so the start-up splash above it can go.
  else requestAnimationFrame(() => requestAnimationFrame(() => post('/api/ui/ready')));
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
    // Black, the logo lights up and flies off the screen, a beat of black, then Home fades in. Home is already built underneath.
    intro.open().then(() => revealHome(boot));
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
