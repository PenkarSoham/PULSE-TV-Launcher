/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Search, apps, profiles, power, agent and settings screens. */

/* ---------- voice input (only if the Pi has a microphone) ---------- */
async function dictate() {
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch { toast('No microphone on the TV. Use the PULSE phone app for voice.'); return ''; }
  const recorder = new MediaRecorder(stream), chunks = [];
  recorder.ondataavailable = e => chunks.push(e.data);
  const done = new Promise(resolve => { recorder.onstop = resolve; });
  recorder.start();
  post('/api/agent/listening', { on: true, ttl: 12 });   // the agent stops talking and the screen glows
  toast('Listening for 5 seconds…');
  await new Promise(r => setTimeout(r, 5000));
  recorder.stop();
  await done;
  stream.getTracks().forEach(track => track.stop());
  post('/api/agent/listening', { on: false });
  const form = new FormData();
  form.append('audio', new Blob(chunks), 'speech.webm');
  const r = await api('/api/transcribe', { body: form });
  return r.ok ? r.text : '';
}

/* ---------- search ---------- */
function openSearch(initial = '') {
  if (ui.stack.some(l => l.search)) return;
  const results = h('div', { class: 'results' });
  const chips = h('div', { class: 'chips' });
  // source: 'all', or the id of an installed add-on that can be searched (direct_search).
  let timer, sequence = 0, source = 'all';
  /* One add-on's results, filled in when it answers. A slow add-on only delays its own row. */
  const addonResults = (a, query, mine, single) => {
    const title = h('h2', {}, single ? `Results in ${a.name}` : `In ${a.name}`);
    const box = h('div', { class: 'addon-results' }, title, h('p', { class: 'empty' }, `Searching ${a.name}…`));
    api(`/api/addons/${encodeURIComponent(a.id)}/search?q=${encodeURIComponent(query)}`, { quiet: true }).then(res => {
      if (mine !== sequence || !box.isConnected) return;   // a newer search or another source replaced this one
      const open = focusable({ class: 'chip', onclick: () => launch(a.id, res.search_url || a.search_url) }, icon('search'), `Open ${a.name} search`);
      let body;
      if (res.auth_required) body = [h('p', { class: 'empty' }, res.error || `${a.name} needs you to sign in.`),
        row([focusable({ class: 'chip', onclick: () => launch(a.id, res.auth_url || a.search_url) }, icon('user'), `Verify ${a.name} session`)])];
      else if (!res.ok) body = [h('p', { class: 'empty' }, res.error || `${a.name} could not search.`), row([open])];
      else if (!res.results.length) body = [h('p', { class: 'empty' }, `Nothing found in ${a.name}.`), row([open])];
      else body = [row(res.results.map(m => posterCard(m))), row([open])];
      box.replaceChildren(title, ...body);
    });
    return box;
  };
  const render = (r, query, mine) => {
    const addons = r.searchable_addons || [];
    if (source !== 'all' && !addons.some(a => a.id === source)) source = 'all';
    const section = (title, items) => items.length ? [h('h2', {}, title), row(items)] : [];
    const pickSource = id => { source = id; render(r, query, mine); ui.focus($(`[data-source="${id}"]`, results), true); };
    const sources = addons.length ? [h('h2', {}, 'Search in'), row([{ id: 'all', name: 'All' }, ...addons].map(a =>
      focusable({ class: `chip ${source === a.id ? 'on' : ''}`, 'data-source': a.id, 'aria-pressed': String(source === a.id), onclick: () => pickSource(a.id) }, a.name)))] : [];
    results._glide = null;
    results.scrollTop = 0;
    if (source !== 'all') {
      const a = addons.find(x => x.id === source);
      results.replaceChildren(...sources, addonResults(a, query, mine, true));
      return;
    }
    results.replaceChildren(...[
      ...sources,
      ...section(t('apps'), r.apps.map(a => focusable({ class: 'chip', onclick: () => launch(a.id) }, a.name))),
      ...section('Search inside', r.quick.map(q => focusable({ class: 'chip', onclick: () => launch(q.app, q.url) }, q.label))),
      ...addons.map(a => addonResults(a, query, mine, false)),
      ...section('Movies & series', r.titles.map(m => posterCard(m))),
      ...section('YouTube', r.videos.map(m => posterCard(m))),
    ]);
    if (!r.titles.length && !r.videos.length) results.append(h('p', { class: 'empty' }, 'No matching titles. Try “Search inside” an app.'));
    if (!r.has_keys.youtube) results.append(h('p', { class: 'empty' }, 'Add a YouTube API key in Settings to list videos here.'));
    if (!r.has_keys.tmdb) results.append(h('p', { class: 'empty' }, 'Add a TMDB key in Settings to see where each title is streaming.'));
  };
  const run = async query => {
    const mine = ++sequence;
    if (!query.trim()) { results.replaceChildren(h('p', { class: 'empty' }, 'Search movies, series, videos and apps across your services.')); chips.replaceChildren(); return; }
    results.setAttribute('aria-busy', 'true');
    if (!results.querySelector('.row')) results.replaceChildren(h('p', { class: 'empty' }, 'Searching…'));
    const r = await api(`/api/search?q=${encodeURIComponent(query)}`);
    if (mine !== sequence || !r.ok) return;
    results.removeAttribute('aria-busy');
    chips.replaceChildren(...r.suggestions.slice(0, 5).map(s => focusable({ class: 'chip', onclick: () => k.set(s) }, s)));
    render(r, query, mine);
  };
  const k = keyboard({
    value: initial,
    onChange: v => { clearTimeout(timer); timer = setTimeout(() => run(v), 500); },
    onDone: v => { clearTimeout(timer); run(v); const first = $('[data-f]', results); if (first) ui.focus(first); },
  });
  const voice = focusable({ class: 'btn', onclick: async () => { const text = await dictate(); if (text) k.set(text.replace(/[.?!]$/, '')); } }, icon('mic'), 'Voice');
  const side = h('aside', { class: 'column search-side' }, k.box, k.keys, h('div', { class: 'buttons start' }, voice), chips);
  // Up and down stay in the results column; right from the edge of the keyboard goes into the results.
  const onMove = (dir, el) => {
    if ((dir === 'up' || dir === 'down') && results.contains(el)) {
      const next = nearest(el, $$('[data-f]', results).filter(e => e.offsetWidth > 0), dir);
      if (next) ui.focus(next);
      return true;
    }
    if (dir !== 'right' || !side.contains(el) || nearest(el, $$('[data-f]', side), dir)) return false;
    const y = layoutRect(el).top, cards = $$('.rail > :first-child', results);
    const target = cards.sort((a, b) => Math.abs(layoutRect(a).top - y) - Math.abs(layoutRect(b).top - y))[0];
    if (target) ui.focus(target);
    return true;
  };
  ui.open(h('div', { class: 'full' }, h('h1', {}, t('search')), h('div', { class: 'split' }, side, h('section', {}, results))),
    { cls: 'solid', search: true, onKey: k.onKey, onMove, onClose: () => clearTimeout(timer) });
  run(initial);
  ui.focus($('.key', ui.top.el), true);
}
P.hooks.search = letter => openSearch(letter);

/* ---------- all apps ---------- */
let appsLayer = null, moving = null;
function openApps() {
  moving = null;
  const grid = h('div', { class: 'apps-grid' });
  appsLayer = ui.open(h('div', { class: 'full' }, h('div', {}, h('h1', {}, t('apps')),
    h('p', {}, 'Hold OK on an app to rename, move or hide it.')), grid), {
    cls: 'solid',
    onClose: () => { appsLayer = null; moving = null; },
    onKey: e => {
      if (!moving) return false;
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') editApp(moving, { action: 'move', delta: e.key === 'ArrowLeft' ? -1 : 1 });
      else if (['Enter', 'Escape', 'Backspace'].includes(e.key)) { moving = null; renderApps(); }
      return true;
    },
  });
  appsLayer.grid = grid;
  renderApps();
}
function renderApps() {
  if (!appsLayer) return;
  const grid = appsLayer.grid;
  const keep = grid.contains(document.activeElement) ? document.activeElement.dataset.id : null;
  const shown = P.apps.filter(a => !a.hidden).sort((a, b) => b.other - a.other);
  const tool = (id, glyph, name, run) => focusable({ class: 'app', 'data-id': id, onclick: run },
    h('span', { class: 'face', style: 'background:var(--raised)' }, icon(glyph)), h('span', { class: 'name' }, name));
  grid.replaceChildren(...shown.map(a => appTile(a, moving === a.id ? { class: 'app moving' } : {})),
    tool('_add', 'plus', 'Add app', addApp), tool('_hidden', 'eyeOff', 'Hidden apps', hiddenApps));
  if (ui.top === appsLayer) ui.focus($$('.app', grid).find(e => e.dataset.id === keep) || $('.app', grid), true);
}
const editApp = (id, body) => post(`/api/apps/${id}`, body).then(refresh);

function appMenu(app) {
  const builtin = app.builtin;
  menu(app.name, [
    { glyph: 'play', label: 'Open', run: () => launch(app.id) },
    { glyph: 'keyboard', label: 'Rename', run: async () => { const name = await ask('Rename app', { value: app.name }); if (name !== null) editApp(app.id, { action: 'rename', name }); } },
    { glyph: 'image', label: 'Change icon', run: () => pickIcon(app) },
    { glyph: 'chevronRight', label: 'Move', desc: 'Left and right to move, OK to finish', run: () => { if (!appsLayer) openApps(); moving = app.id; renderApps(); const el = $$('.app', appsLayer.grid).find(e => e.dataset.id === app.id); ui.focus(el, true); } },
    { glyph: 'apps', label: app.other ? 'Move to Home dock' : 'Move to Other Apps', run: () => editApp(app.id, { action: 'other', value: !app.other }) },
    { glyph: 'eyeOff', label: 'Hide', run: () => editApp(app.id, { action: 'hide', value: true }) },
    { glyph: 'info', label: 'App info', run: () => menu(app.name, [
      { label: 'Type', value: app.type === 'native' ? 'Linux app' : 'Web app' },
      { label: app.type === 'native' ? 'Package file' : 'Address', desc: app.desktop || app.url },
      { label: 'Included with PULSE', value: builtin ? 'Yes' : 'No' }]) },
    { glyph: 'trash', label: builtin ? 'Remove' : 'Uninstall', desc: builtin ? 'Restore it later with Reset layout' : 'Removes the tile from PULSE', danger: true,
      run: () => confirmDialog(`Remove ${app.name}?`, 'The tile is removed from every profile.', 'Remove', () => api(`/api/apps/${app.id}`, { method: 'DELETE' }).then(refresh)) },
    { glyph: 'restart', label: 'Reset layout', desc: 'Default order, names and icons', run: () => post('/api/apps/reset').then(refresh) },
  ]);
}
function hiddenApps() {
  const hidden = P.apps.filter(a => a.hidden);
  menu('Hidden apps', hidden.length ? hidden.map(a => ({ label: a.name, value: 'Show', run: () => editApp(a.id, { action: 'hide', value: false }) })) : [{ label: 'No hidden apps' }]);
}
function addApp() {
  menu('Add app', [
    { glyph: 'globe', label: 'Website', desc: 'Add any web app by address', run: async () => {
      const name = await ask('App name'); if (!name) return;
      const url = await ask('Web address', { value: 'https://' }); if (!url) return;
      post('/api/apps', { name, url }).then(refresh);
    } },
    { glyph: 'package', label: 'Installed on this Pi', desc: 'Kodi, VLC and other programs', run: async () => {
      const r = await api('/api/installed');
      if (r.ok) menu('Installed apps', r.apps.map(a => ({ label: a.name, run: () => post('/api/apps', { desktop: a.desktop }).then(refresh) })));
    } },
  ]);
}

/* ---------- icon picker and editor ---------- */
const PALETTE = ['#000000', '#ffffff', '#1c1f2b', '#4f8cff', '#0f6fff', '#00b8a9', '#3ddc97', '#ffd23f', '#ff8a3d', '#ff5d6c', '#e0218a', '#8f5bff', '#6b4f3a', '#8892a6'];
async function pickIcon(app) {
  const r = await api('/api/library?kind=icons');
  if (!r.ok) return;
  menu('Choose an image', [{ label: 'Default icon', run: () => editApp(app.id, { action: 'icon', icon: '' }) },
    { label: 'Letter icon', desc: 'Colour and the first letter', run: () => iconEditor(app, null) },
    ...r.files.map(f => ({ label: f.name, desc: f.folder, icon: f.url, run: () => iconEditor(app, f.url) }))],
  'Pictures, Downloads, USB drives and phone uploads are listed.');
}
function iconEditor(app, url) {
  const canvas = h('canvas', { width: 480, height: 480 });
  const g = canvas.getContext('2d');
  let image = null, zoom = 1, x = 0, y = 0, color = app.color || PALETTE[2];
  const draw = () => {
    g.fillStyle = color;
    g.fillRect(0, 0, 480, 480);
    if (image) {
      const scale = Math.min(480 / image.width, 480 / image.height) * zoom;
      g.drawImage(image, 240 - image.width * scale / 2 + x, 240 - image.height * scale / 2 + y, image.width * scale, image.height * scale);
    } else {
      g.fillStyle = color === '#ffffff' ? '#111' : '#fff';
      g.font = `800 ${240 * zoom}px system-ui`;
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.fillText(app.name.slice(0, 1).toUpperCase(), 240 + x, 256 + y);
    }
  };
  const button = (content, run, name) => focusable({ class: `btn ${name ? 'square' : ''}`, 'aria-label': name, onclick: () => { run(); draw(); } }, content);
  const layer = sheet('Edit icon', null, h('div', { class: 'editor' }, canvas, h('div', { class: 'column' },
    h('div', { class: 'swatches' }, PALETTE.map(c => focusable({ class: 'swatch', style: `background:${c}`, onclick: () => { color = c; draw(); } }))),
    h('div', { class: 'buttons start' }, button(icon('plus'), () => { zoom *= 1.12; }, 'Zoom in'), button(icon('minus'), () => { zoom /= 1.12; }, 'Zoom out'),
      button(icon('chevronLeft'), () => { x -= 18; }, 'Move left'), button(icon('chevronRight'), () => { x += 18; }, 'Move right'),
      button(icon('chevronUp'), () => { y -= 18; }, 'Move up'), button(icon('chevronDown'), () => { y += 18; }, 'Move down')),
    h('div', { class: 'buttons start' }, button('Match edge colour', () => {
      if (!image) return;
      const probe = h('canvas', { width: 32, height: 32 }).getContext('2d');
      probe.drawImage(image, 0, 0, 32, 32);
      const [r, gr, b, alpha] = probe.getImageData(0, 0, 1, 1).data;
      if (alpha > 200) color = '#' + [r, gr, b].map(v => v.toString(16).padStart(2, '0')).join('');
    }), focusable({ class: 'btn primary', onclick: async () => {
      const r = await post('/api/icon', { image: canvas.toDataURL('image/png') });
      if (r.ok) { await editApp(app.id, { action: 'icon', icon: r.icon }); ui.close(layer); }
    } }, t('done'))))), { wide: true });
  if (url) { image = new Image(); image.onload = draw; image.src = src(url); }
  draw();
}

/* ---------- profiles & power ---------- */
const COLORS = ['#4f8cff', '#ff5d6c', '#3ddc97', '#ffbd45', '#b66bff'];
function openProfiles() {
  const { profiles: list, active } = P.profiles;
  const act = body => post('/api/profiles', body).then(refresh);
  const current = list.find(p => p.id === active);
  let layer;
  const then = run => () => { ui.close(layer); run(); };
  const choices = list.map(p => focusable({ class: `choice ${p.id === active ? 'current' : ''}`, 'data-autofocus': p.id === active,
    onclick: then(() => act({ action: 'switch', id: p.id })) },
  h('span', { class: 'avatar', style: `background:${p.color}` }, p.name.slice(0, 1).toUpperCase()), p.name));
  if (list.length < 3) choices.push(focusable({ class: 'choice', onclick: then(async () => {
    const name = await ask('Profile name');
    if (name) act({ action: 'add', name, color: COLORS[list.length] });
  }) }, h('span', { class: 'avatar', style: 'background:var(--raised-2)' }, icon('plus')), 'Add profile'));
  layer = sheet(t('profiles'), 'Each profile has its own apps, layout and watch history.', h('div', { class: 'column' },
    h('div', { class: 'choices' }, choices), h('div', { class: 'buttons' },
      focusable({ class: 'btn', onclick: then(async () => { const name = await ask('Profile name', { value: current.name }); if (name) act({ action: 'edit', id: active, name, color: current.color }); }) }, 'Rename'),
      list.length > 1 ? focusable({ class: 'btn', onclick: then(() => confirmDialog('Delete this profile?', 'Its layout and watch history are erased.', 'Delete', () => act({ action: 'delete', id: active }))) }, 'Delete') : null)));
}
function openPower() {
  let layer;
  const option = (label, glyph, action) => focusable({ class: 'choice', onclick: () => { ui.close(layer); post('/api/power', { action }); } }, icon(glyph), label);
  layer = sheet(t('power'), 'Always switch off from here to avoid the disk check at the next start.', h('div', { class: 'column' },
    h('div', { class: 'choices' }, option(t('shutdown'), 'power', 'shutdown'), option(t('restart'), 'restart', 'restart'),
      option('Screen off', 'monitorOff', 'screen_off'), option('TV standby', 'moon', 'tv_off'), option('Exit to desktop', 'exit', 'exit')),
    h('div', { class: 'buttons' }, focusable({ class: 'btn', onclick: () => ui.close(layer) }, t('cancel')))), { wide: true });
}

/* ---------- agent ---------- */
function openAgent() {
  if (ui.stack.some(l => l.agent)) return;
  const log = h('div', { class: 'chat scroll' });
  const add = (text, who) => { log.append(h('div', { class: who, dir: 'auto' }, text)); log.scrollTop = log.scrollHeight; };
  const send = async text => { if (text.trim()) await post('/api/agent', { text }); };
  const k = keyboard({ onDone: v => { k.set(''); send(v); } });
  const examples = ['What should I watch?', 'Weather', 'Open YouTube', 'Set sleep timer for 30 minutes'];
  const layer = ui.open(h('div', { class: 'sheet drawer' }, h('div', { class: 'heading' }, h('span', { class: 'badge' }, icon('chat')), h('h1', {}, 'PULSE Agent')), log,
    h('div', { class: 'chips' }, examples.map(x => focusable({ class: 'chip', onclick: () => send(x) }, x)),
      focusable({ class: 'chip', onclick: async () => { const text = await dictate(); if (text) send(text); } }, icon('mic'), 'Speak')),
    k.box, k.keys), { cls: 'side', agent: true, onKey: k.onKey });
  layer.add = add;
  add('Type a request, or use the microphone in the phone app.', 'agent');
  ui.focus($('.chips [data-f]', layer.el), true);
}

/* ---------- picks: titles the agent found for a description ---------- */
async function openPicks() {
  const r = await api('/api/agent/picks');
  if (!r.ok || !r.items.length) return toast('No picks yet. Try: “Find me a good family movie”.');
  ui.open(h('div', { class: 'full' }, h('h1', {}, r.heading || 'Picks'), h('p', {}, `For “${r.query}”`),
    h('div', { class: 'results' }, row(r.items.map(m => posterCard(m))))), { cls: 'solid' });
  ui.focus($('.card', ui.top.el), true);
}

/* ---------- natural voices ---------- */
function voiceRows() {
  const v = P.voices;
  if (!v) return [];
  if (!v.engine) return [info('Natural voice engine', 'Not installed', 'Run: .venv/bin/pip install piper-tts, then restart PULSE')];
  const names = { male: 'Male voice (Ryan)', female: 'Female voice (Lessac)' };
  return Object.entries(v.voices).map(([gender, x]) => {
    const busy = v.download.gender === gender && v.download.total > 1 && v.download.done < v.download.total && !v.download.error;
    if (x.installed) return info(names[gender], 'Ready');
    return button(busy ? `Downloading ${x.person}… ${Math.round(100 * v.download.done / v.download.total)}%` : `Download ${names[gender]}`,
      () => post('/api/voice/download', { gender }).then(r => toast(r.ok ? 'Downloading, about 60 MB…' : r.error || 'Could not start')), 'About 60 MB, once');
  });
}

/* ---------- add-ons ---------- */
function restartPrompt(what) {
  confirmDialog('Restart PULSE?', `${what}. PULSE has to restart to load add-ons. It takes about half a minute.`, 'Restart now', () => post('/api/restart-pulse'));
}
/* action: install | update (a newer version replaces the installed one; only what its manifest lists under "keep" survives) | same | older (refused). */
function offerAddon(token, m, requirements = [], action = 'install', installed = null, compat = null) {
  if (ui.stack.some(l => l.addonOffer)) return;
  if (action === 'same' || action === 'older') {
    return ps5Popup({ kicker: 'Add-ons', title: `${m.name} is already installed`, text: action === 'same' ? `Version ${m.version} is installed.` : `A newer version (${installed}) is installed.` }).addonOffer = true;
  }
  const update = action === 'update';
  const tooOld = compat?.status === 'pulse_too_old', tooNew = compat?.status === 'pulse_too_new';
  const keeps = (m.keep || []).length;
  const lines = [m.description,
    update ? (keeps ? `Updating replaces the old version. Your settings and sign-ins stay (${m.keep.join(', ')}); everything else it saved is deleted.`
      : 'Updating installs a fresh copy: the old version and everything it saved on this TV box (sign-ins, history, settings) are deleted.') : '',
    m.capabilities.length ? `It can: ${m.capabilities.map(c => c.replace(/_/g, ' ')).join(', ')}.` : '',
    requirements.length ? `It installs these Python packages: ${requirements.join(', ')}.` : ''].filter(Boolean).join('\n');
  const warn = tooOld ? `This add-on needs PULSE ${compat.min} or newer. This TV box has ${compat.pulse_version}: update PULSE first.`
    : tooNew ? `Built for PULSE ${compat.min || '?'} to ${compat.max}. This TV box has ${compat.pulse_version}, so it may not work fully.`
    : 'An add-on is a program that runs on this TV box with the same access as PULSE. Install add-ons only from people you trust.';
  const layer = ps5Popup({ kicker: 'Add-ons', wide: true, title: update ? `Update “${m.name}”?` : `Install “${m.name}”?`, text: `${update ? `Version ${installed} → ${m.version}` : `Version ${m.version}`}\n${lines}`, warn,
    buttons: [{ label: t('cancel'), primary: true }, ...(tooOld ? [] : [{ label: update ? t('update') : 'Install', run: async () => {
      toast(update ? 'Updating…' : 'Installing…');
      const r = await post('/api/addons/install', { token });
      if (!r.ok) return toast(r.error || 'Could not install');
      post('/api/ack/addons');           // this confirmation is the announcement; do not repeat it after the restart
      ps5Popup({ kicker: 'Add-ons', title: update ? `${m.name} updated to ${m.version}` : `${m.name} installed`, text: 'PULSE has to restart to load it. It takes about half a minute.',
        buttons: [{ label: 'Restart now', primary: true, run: () => post('/api/restart-pulse') }, { label: t('later') }] });
    } }])] });
  layer.addonOffer = true;
}
async function pickAddonFile() {
  const r = await api('/api/addons/packages');
  if (!r.ok || !r.packages.length) return toast('No .pulseaddon files found in Downloads or on a USB stick. You can also send one from the phone app.');
  menu('Choose an add-on', r.packages.map(p => ({ label: p.name, glyph: 'apps', run: async () => {
    const i = await post('/api/addons/inspect', { path: p.path });
    if (!i.ok) return toast(i.error || 'That file cannot be used');
    offerAddon(i.token, i.manifest, i.requirements, i.action, i.installed_version, i.compat);
  } })));
}
function addonMenu(a) {
  const change = async action => { const r = await post(`/api/addons/${a.id}`, { action }); if (r.ok) { await refresh(); restartPrompt(`${a.name} was changed`); } else toast(r.error); };
  menu(a.name, [
    { label: 'Open', glyph: 'play', run: () => launch(a.id) },
    { label: a.enabled ? 'Turn off' : 'Turn on', glyph: 'power', run: () => change(a.enabled ? 'disable' : 'enable') },
    { label: 'Remove', glyph: 'trash', run: () => confirmDialog(`Remove ${a.name}?`, 'The add-on and everything it saved (sign-ins, history, settings) are deleted from the TV box.', 'Remove', () => change('remove')) },
  ], a.description);
}

/* Pictures in the ambient folder: the only photos ambient mode shows. */
async function openAmbientPhotos() {
  const r = await api('/api/ambient/photos');
  if (!r.ok) return;
  if (!r.photos.length) return toast('No ambient photos yet. In the phone app, choose "Add an ambient photo".');
  menu('Ambient photos', r.photos.map(p => ({ label: p.name, icon: p.url, desc: 'Select to remove',
    run: () => confirmDialog(`Remove ${p.name}?`, 'It is deleted from the TV box.', 'Remove',
      () => api(`/api/ambient/photos/${encodeURIComponent(p.name)}`, { method: 'DELETE' }).then(openAmbientPhotos)) })),
  `${r.photos.length} photo(s) in ${r.folder}`);
}

/* ---------- settings ---------- */
const saveSettings = async patch => { const r = await post('/api/settings', patch); if (r.ok) { P.settings = r.settings; onSettings(); } };
const set = (key, value) => saveSettings({ [key]: value });
/* Rows are plain objects: switch (a toggle), more (opens something), static (information only). */
const flag = (label, on, run, desc) => ({ label, desc, switch: !!on, run });
const toggle = (label, key, desc) => flag(label, P.settings[key], () => set(key, !P.settings[key]), desc);
function choice(label, current, options, apply, desc) { // options: [[value, text]]
  return { label, desc, more: true, value: (options.find(o => o[0] === current) || [0, String(current)])[1],
    run: () => menu(label, options.map(([value, text]) => ({ label: text, on: value === current, run: () => apply(value) }))) };
}
const pick = (label, key, options, desc) => choice(label, P.settings[key], options, v => set(key, v), desc);
const nums = (key, label, values, suffix = '', desc) => pick(label, key, values.map(v => [v, `${v}${suffix}`]), desc);
const text = (label, current, apply, options = {}) => ({ label, desc: options.desc, more: true,
  value: options.password ? (options.set ? 'Saved' : 'Not set') : current || 'Not set',
  run: async () => { const v = await ask(label, { value: options.password ? '' : current, password: options.password }); if (v !== null) apply(v.trim()); } });
const button = (label, run, desc, value) => ({ label, run, desc, value });
const link = (label, run, desc, value) => ({ label, run, desc, value, more: true });
const info = (label, value, desc) => ({ label, value, desc, static: true });
const group = (title, ...rows) => rows.flat().filter(Boolean).map(r => ({ ...r, group: title }));
const agentSet = patch => saveSettings({ agent: { ...P.settings.agent, ...patch } });
const paper = patch => saveSettings({ wallpaper: { ...P.settings.wallpaper, ...patch } }).then(loadWallpaper);

const ACTION_NAMES = { default: 'Default', none: 'Do nothing', home: 'Home', back: 'Back', panel: 'Control panel', recents: 'Recent apps', search: 'Search', inputs: 'TV inputs', keyboard: 'On-screen keyboard', airmouse_toggle: 'Air mouse on/off', power_menu: 'Power menu', playpause: 'Play / pause', mute: 'Mute', volup: 'Volume up', voldown: 'Volume down', tv_off: 'TV standby', sleep_timer: 'Sleep timer', ambient: 'Ambient mode', agent: 'PULSE Agent', settings: 'Settings' };
const actionName = a => a?.startsWith('app:') ? `Open ${P.apps.find(x => x.id === a.slice(4))?.name || 'app'}` : a?.startsWith('key:') ? `Send key ${a.slice(4)}` : ACTION_NAMES[a] || 'Default';
function mapButton(name) {
  const taps = ['1', '2', '3'];
  menu(`Button: ${name}`, [...taps.map(n => {
    const current = P.settings.button_map[name]?.[n] || 'default';
    const effective = current === 'default' ? P.defaultMap[name]?.[n] : current;
    const apply = action => { const map = structuredClone(P.settings.button_map); map[name] = { ...map[name], [n]: action }; saveSettings({ button_map: map }).then(() => mapButton(name)); };
    return { label: `${n === '1' ? 'Single' : n === '2' ? 'Double' : 'Triple'} press`, value: effective ? actionName(effective) : current === 'default' ? 'Normal' : actionName(current), run: () => menu('Choose action', [
      ...P.actions.map(a => ({ label: ACTION_NAMES[a] || a, on: a === current, run: () => apply(a) })),
      ...P.apps.map(a => ({ label: `Open ${a.name}`, on: current === `app:${a.id}`, run: () => apply(`app:${a.id}`) })),
      { label: 'Send a key code…', run: async () => { const k = await ask('Key to send (for example space, tab, f)'); if (k) apply(`key:${k}`); } },
    ]) };
  }), { label: 'Reset this button', run: () => { const map = structuredClone(P.settings.button_map); delete map[name]; set('button_map', map); } }]);
}
async function captureButton() {
  const layer = sheet('Press a button', 'Press the remote button you want to change. Waiting 15 seconds.',
    h('div', { class: 'buttons' }, focusable({ class: 'btn', onclick: () => ui.close(layer) }, t('cancel'))),
    { onClose: () => { P.hooks.captured = null; post('/api/capture', { on: false }); clearTimeout(layer.timer); } });
  layer.timer = setTimeout(() => ui.close(layer), 15000);
  await post('/api/capture');
  P.hooks.captured = key => { P.hooks.captured = null; clearTimeout(layer.timer); layer.onClose = null; ui.close(layer); mapButton(key); };
}

const SCENES = [['night', 'Night'], ['golden', 'Golden Hour'], ['waterline', 'Waterline'], ['fog', 'Fog'], ['rainforest', 'Rainforest Dawn']];
const category = (glyph, title, about, rows) => ({ glyph, title, about, rows });
const CATEGORIES = {
  appearance: category('palette', () => t('appearance'), 'How Home looks and sounds', () => [
    ...group('Home screen',
      pick('Layout', 'appearance', [['scenes', 'Night Scenes'], ['classic', 'Classic']]),
      pick('Scene', 'scene', SCENES),
      toggle('Cycle through scenes', 'scene_cycle'),
      toggle('Greeting', 'greeting'),
      toggle('Search button', 'search_button'),
      nums('dock_scale', 'Dock size', [50, 65, 80, 90, 100, 115, 130, 150], '%'),
      nums('dock_rows', 'Dock rows', [1, 2, 3])),
    ...group('Clock',
      pick('Size', 'clock_size', [['big', 'Large'], ['small', 'Small, top left']]),
      pick('Style', 'clock_style', [['duo', 'Glass'], ['rounded', 'Rounded'], ['tall', 'Tall']]),
      pick('Position', 'clock_align', [['auto', 'Automatic'], ['left', 'Left'], ['center', 'Centre'], ['right', 'Right']])),
    ...group('General',
      choice(t('language'), P.settings.language, LANGS.map((l, i) => [l, LANG_NAMES[i]]), v => set('language', v)),
      toggle('Interface sounds', 'ui_sounds'),
      pick('Behind the control panel', 'panel_background', [['blur', 'Dimmed'], ['clear', 'Clear']])),
  ]),
  wallpaper: category('image', () => t('wallpaper'), 'Pictures, screensaver and power saving', () => { const w = P.settings.wallpaper; return [
    ...group('Wallpaper',
      choice('Source', w.mode, [['scene', 'Built-in scenes'], ['custom', 'My pictures'], ['folder', 'Shuffle a folder'], ['reddit', 'Reddit']], v => paper({ mode: v })),
      link('Choose pictures', () => chooseWallpapers(false), 'Add name.fg.png beside a picture for a depth layer', `${w.files.length} selected`),
      link('Choose folder', () => chooseWallpapers(true), w.folder),
      text('Subreddits', w.subreddits.join(', '), v => paper({ subreddits: v.split(',').map(s => s.trim()).filter(Boolean) })),
      choice('Change every', w.interval, [1, 2, 3, 5, 10, 15, 20, 25, 30, 60].map(v => [v, `${v} min`]), v => paper({ interval: v })),
      button('Next wallpaper', () => post('/api/wallpaper/next').then(loadWallpaper))),
    ...group('Ambient mode',
      choice('Background', P.settings.ambient.style, [['dynamic', 'Dynamic mix'], ['wallpapers', 'My ambient photos'], ['scenes', 'Scenes'], ['aurora', 'Aurora (colour that follows the time of day)']],
        v => set('ambient', { ...P.settings.ambient, style: v }), 'Dynamic mix fades between aurora colours, scenes and your ambient photos'),
      link('Ambient photos', openAmbientPhotos, 'Only these are shown in ambient mode. Add them with "Add an ambient photo" in the phone app.'),
      choice('Change every', P.settings.ambient.interval, [10, 20, 30, 60, 120].map(v => [v, `${v} seconds`]), v => set('ambient', { ...P.settings.ambient, interval: v }))),
    ...group('Screensaver and power',
      toggle('Screensaver', 'screensaver'),
      nums('idle_minutes', 'Start screensaver after', [1, 2, 5, 10, 20, 30], ' min'),
      toggle('Caffeine mode', 'caffeine', 'Never start the screensaver or turn the screen off'),
      nums('screen_off_minutes', 'Turn screen off after', [0, 15, 30, 60, 120], ' min', '0 keeps the screen on')),
  ]; }),
  home: category('layout', () => 'Widgets', 'What Home shows, and where you are', () => {
    const names = { weather: 'Weather', top: 'Top movies & series', popular: 'Most watched', news: 'News', cricket: 'Cricket', football: 'Football', prayer: 'Prayer times' };
    const on = P.settings.widgets;
    return [
      ...group('Widgets on Home', Object.entries(names).map(([id, name]) => flag(name, on.includes(id),
        () => set('widgets', on.includes(id) ? on.filter(w => w !== id) : [...on, id])))),
      ...group('Location',
        text('Location', P.settings.location.name, async q => {
          const r = await api(`/api/geocode?q=${encodeURIComponent(q)}`);
          if (r.ok) menu('Choose location', r.places.length ? r.places.map(p => ({ label: p.label, run: () => saveSettings({ location: p, region: p.country || P.settings.region, news_country: p.country || P.settings.news_country }) })) : [{ label: 'No match found' }]);
        }, { desc: 'Weather and prayer times' }),
        text('Streaming region', P.settings.region, v => set('region', v.toUpperCase()), { desc: 'Two-letter country code' }),
        text('News country', P.settings.news_country, v => set('news_country', v.toUpperCase()))),
      ...group('Sources',
        pick('Weather source', 'weather_provider', [['open-meteo', 'Open-Meteo'], ['met-norway', 'MET Norway'], ['wttr', 'wttr.in']]),
        pick('Units', 'units', [['metric', 'Celsius'], ['imperial', 'Fahrenheit']]),
        pick('Prayer calculation', 'prayer_method', [[1, 'Karachi'], [2, 'ISNA'], [3, 'Muslim World League'], [4, 'Umm al-Qura'], [5, 'Egypt'], [8, 'Gulf'], [9, 'Kuwait'], [10, 'Qatar'], [11, 'Singapore'], [13, 'Turkey']]),
        text('Football leagues', P.settings.football_leagues.join(', '), v => set('football_leagues', v.split(',').map(s => s.trim()).filter(Boolean)), { desc: 'ESPN codes, e.g. eng.1, esp.1, ind.1' }),
        text('Favourite teams', P.settings.football_teams, v => set('football_teams', v), { desc: 'Comma separated; empty shows all' })),
    ];
  }),
  apps: category('apps', () => t('apps'), 'Add, hide and arrange', () => [
    link('All apps', openApps, 'Rename, move or hide'), link('Add app', addApp), link('Hidden apps', hiddenApps),
    button('Reset layout', () => post('/api/apps/reset').then(refresh), 'Default order, names and icons')]),
  remote: category('remote', () => 'Remote', 'HDMI-CEC and button actions', async () => {
    const r = await api('/api/system');
    const cec = r.cec || { state: 'error', detail: 'Unknown' };
    return [
      ...group('HDMI-CEC',
        info('TV remote', cec.state === 'active' ? 'Active' : cec.state === 'waiting' ? 'Waiting' : 'Problem', `${cec.detail}${cec.last_key ? ' · last button: ' + cec.last_key : ''}`),
        button('Reconnect', () => post('/api/cec', { action: 'reconnect' }).then(renderSettings)),
        toggle('Turn the TV on when PULSE starts', 'cec_turn_on_tv')),
      ...group('Navigation',
        pick('Mode on websites', 'navigation_mode', [['spatial', 'Spatial navigation'], ['air_mouse', 'Air mouse']]),
        nums('air_speed', 'Air mouse speed', [20, 30, 40, 55, 70, 90]),
        toggle('Show mouse pointer', 'show_pointer', 'For a mouse or trackpad plugged into the Raspberry Pi. The air mouse has its own pointer'),
        pick('Held volume button', 'volume_mode', [['standard', 'Repeat'], ['slow', 'Repeat slowly'], ['single', 'One step per press']]),
        nums('repeat_delay', 'Delay before repeat', [250, 350, 500, 750], ' ms'),
        nums('repeat_interval', 'Repeat speed', [60, 90, 130, 200, 300], ' ms'),
        pick('Control panel power button', 'power_action', [['menu', 'Power menu'], ['screen_off', 'Screen off'], ['tv_off', 'TV standby'], ['sleep', 'Sleep']])),
      ...group('Buttons',
        link('Change a button', captureButton, 'Press any remote button to give it single, double and triple press actions'),
        Object.keys({ ...P.defaultMap, ...P.settings.button_map }).map(name => link(name.charAt(0).toUpperCase() + name.slice(1), () => mapButton(name), null,
          actionName(P.settings.button_map[name]?.['1'] || P.defaultMap[name]?.['1'])))),
    ];
  }),
  inputs: category('inputs', () => 'TV inputs', 'Switch and rename HDMI sources', async () => {
    const r = await api('/api/inputs');
    return (r.inputs || []).map(i => link(i.name, () => {
      const save = patch => set('inputs', { ...P.settings.inputs, [i.address]: { name: P.settings.inputs[i.address]?.name || '', hidden: i.hidden, ...patch } });
      menu(i.name, [{ label: 'Switch to this input', glyph: 'inputs', run: () => post('/api/inputs', { address: i.address }) },
        { label: 'Rename', glyph: 'keyboard', run: async () => { const name = await ask('Input name', { value: i.name }); if (name !== null) save({ name }); } },
        { label: i.hidden ? 'Show' : 'Hide', glyph: 'eyeOff', run: () => save({ hidden: !i.hidden }) }]);
    }, i.port, i.hidden ? 'Hidden' : i.current ? 'PULSE' : ''));
  }),
  backlight: category('monitor', () => 'TV backlight', 'LED strip behind the TV that follows the picture', async () => {
    const r = await api('/api/ambilight', { quiet: true });
    if (!r.ok) return [];
    clearTimeout(backlightTimer);
    backlightTimer = setTimeout(() => { if (settingsLayer?.category === 'backlight' && ui.top === settingsLayer) renderSettings(); }, 2000);
    const a = P.settings.ambilight;
    const set = patch => saveSettings({ ambilight: { ...P.settings.ambilight, ...patch } }).then(renderSettings);
    const opt = (label, key, options, desc) => choice(label, a[key], options, v => set({ [key]: v }), desc);
    const number = (label, key, desc) => text(label, String(a[key]), v => /^\d+$/.test(v) ? set({ [key]: Number(v) }) : toast('Enter a number'), { desc });
    const sides = k => ({ leds_top: k[0], leds_right: k[1], leds_bottom: k[2], leds_left: k[3] });
    const PRESETS = [[49, 25, 49, 25], [18, 12, 18, 12], [28, 17, 28, 17], [46, 26, 46, 26], [80, 45, 80, 45], [46, 26, 0, 26]];
    const counts = [a.leds_top, a.leds_right, a.leds_bottom, a.leds_left];
    const total = counts.reduce((x, y) => x + y, 0);
    const state = { off: 'Off', running: 'Syncing', waiting: 'Waiting', error: 'Problem' }[r.status.state] || r.status.state;
    const esp = a.output === 'pulse_esp', bridged = a.source === 'bridge';
    return [
      ...group('Sync',
        flag('Sync lights with the picture', a.enabled, () => set({ enabled: !a.enabled })),
        info('Status', r.status.fps ? `${state} · ${r.status.fps}/s` : state, r.status.message)),
      ...group('Light controller',
        opt('Type', 'output', [['wled', 'WLED'], ['pulse_esp', 'PULSE ESP32 board'], ['ddp', 'DDP (ESPixelStick, Pixelblaze)'], ['e131', 'E1.31 / sACN'], ['udpraw', 'Raw RGB over UDP']], 'Colours are sent over your network with UDP'),
        text('Address', a.host, v => set({ host: v }), { desc: 'IP address or name, for example 192.168.1.50' }),
        esp && text('Token', '', async v => { await post('/api/ambilight/token', { token: v }); renderSettings(); }, { password: true, desc: r.token_set ? 'Saved · enter again to change it' : 'Not set. It is TV_TOKEN in the board’s web_config.py' }),
        !esp && number('UDP port', 'port', '0 uses the usual port for this type')),
      ...group('Picture source',
        opt('Source', 'source', [['screen', 'This TV box'], ['capture', 'HDMI capture card'], ['bridge', 'Hyperion / HyperHDR']], 'A capture card is for a set-top box or console plugged into it'),
        a.source === 'capture' && choice('Capture card', a.video_device, r.devices.length ? r.devices.map(d => [d.path, d.name]) : [[a.video_device, 'None found']], v => set({ video_device: v })),
        bridged && number('Listen on UDP port', 'listen_port', 'Set Hyperion’s LED device to udpraw, host 127.0.0.1, this port')),
      ...group('LED layout',
        choice('Preset', counts.join(), PRESETS.map(p => [p.join(), `${p.reduce((x, y) => x + y)} LEDs · ${p[2] ? `${p[0]} × ${p[1]}` : 'no bottom strip'}`]).concat(PRESETS.some(p => p.join() === counts.join()) ? [] : [[counts.join(), `${total} LEDs · custom`]]), v => set(sides(v.split(',').map(Number)))),
        number('LEDs on top', 'leds_top'), number('LEDs on the right', 'leds_right'), number('LEDs on the bottom', 'leds_bottom'), number('LEDs on the left', 'leds_left'),
        opt('First LED', 'start', [['top_left', 'Top left'], ['top_right', 'Top right'], ['bottom_right', 'Bottom right'], ['bottom_center', 'Bottom centre'], ['bottom_left', 'Bottom left']], 'Seen from the front of the TV'),
        opt('Strip runs', 'direction', [['cw', 'Clockwise'], ['ccw', 'Anticlockwise']]),
        number('Gap at the bottom', 'bottom_gap', 'LEDs left out in the middle, for a TV stand'),
        !esp && opt('Colour order', 'color_order', ['rgb', 'grb', 'brg', 'rbg', 'gbr', 'bgr'].map(v => [v, v.toUpperCase()]), 'Change if red and green are swapped'),
        button('Test layout', () => post('/api/ambilight/test').then(x => toast(x.ok ? 'Top red, right green, bottom blue, left yellow' : x.error)), 'Lights each side in its own colour for 10 seconds')),
      ...(bridged ? [] : group('Picture',
        flag('Skip black bars', a.black_bars, () => set({ black_bars: !a.black_bars }), 'Films with black borders: take the colour from the picture inside them'),
        opt('Brightness', 'brightness', [20, 35, 50, 65, 80, 100].map(v => [v, `${v}%`])),
        opt('Colour strength', 'saturation', [[100, 'Natural'], [120, 'Rich'], [150, 'Vivid'], [180, 'Very vivid']]),
        opt('Smoothness', 'smooth', [['off', 'Off'], ['low', 'Quick'], ['medium', 'Smooth'], ['high', 'Very smooth']]),
        opt('Updates per second', 'fps', [[15, '15 (lightest)'], [20, '20'], [25, '25'], [30, '30']], 'The PULSE ESP32 board takes at most 25'),
        opt('Edge depth', 'depth', [[5, 'Thin'], [10, 'Normal'], [18, 'Deep']], 'How far into the picture each colour is taken from'),
        opt('Gamma', 'gamma', [[10, 'Off'], [18, '1.8'], [22, '2.2'], [26, '2.6']], 'Higher gives deeper colours on the strip'))),
    ];
  }),
  agent: category('chat', () => 'Agent', 'Assistant, voice and API keys', () => [
    ...group('Assistant',
      link('Talk to PULSE Agent', openAgent),
      flag('Spoken replies', P.settings.agent.speak, () => agentSet({ speak: !P.settings.agent.speak })),
      flag('Show replies on screen', P.settings.agent.captions, () => agentSet({ captions: !P.settings.agent.captions }), 'The reply appears at the bottom of the screen'),
      choice('Light thickness', P.settings.agent.effect_size, [[20, 'Very thin'], [30, 'Thin'], [40, 'Medium (about 2 cm)'], [60, 'Thick'], [90, 'Very thick']], v => agentSet({ effect_size: v })),
      flag('Listening and speaking light', P.settings.agent.effects, () => agentSet({ effects: !P.settings.agent.effects }), 'Light around the screen edges: blue while listening, a moving glow while thinking, soft white light while speaking'),
      flag('Wake word “Pulse”', P.settings.agent.wake_word, () => agentSet({ wake_word: !P.settings.agent.wake_word }), 'Needs a USB microphone and requirements-voice.txt')),
    ...group('Voice',
      choice('Voice', P.settings.agent.voice_gender, [['male', 'Male'], ['female', 'Female']], v => agentSet({ voice_gender: v }), 'Natural voices run on this TV box and need no internet'),
      choice('Voice type', P.settings.agent.voice_engine, [['natural', 'Natural (offline)'], ['online', 'Online (Microsoft)']], v => agentSet({ voice_engine: v }), 'If a natural voice is missing, the online voice is used'),
      button('Hear this voice', () => post('/api/voice/test').then(r => { if (!r.ok) toast(r.error || 'Could not speak'); })),
      voiceRows(),
      choice('Online voice', P.settings.agent.voice, [['en-IN-PrabhatNeural', 'Prabhat (India)'], ['en-IN-NeerjaNeural', 'Neerja (India)'], ['en-US-AriaNeural', 'Aria (US)'], ['en-GB-RyanNeural', 'Ryan (UK)'], ['hi-IN-SwaraNeural', 'Swara (Hindi)']], v => agentSet({ voice: v }), 'Used when the voice type is Online')),
    ...group('API keys',
      [['groq', 'Groq API key', 'AI answers and voice. console.groq.com'], ['tmdb', 'TMDB API key', 'Suggestions and where to watch. themoviedb.org'], ['youtube', 'YouTube API key', 'Videos in search. Google Cloud console']]
        .map(([id, label, desc]) => text(label, '', async v => { await post('/api/keys', { [`${id}_key`]: v }); await refresh(); setTimeout(loadRails, 300); }, { password: true, set: P.keys[id], desc }))),
    ...group('Advanced',
      text('AI model', P.settings.agent.model, v => v && agentSet({ model: v })),
      text('Vision model', P.settings.agent.vision_model, v => agentSet({ vision_model: v }), { desc: 'Empty chooses one automatically' })),
  ]),
  addons: category('apps', () => 'Add-ons', 'Apps made by other people', async () => {
    const r = await api('/api/addons');
    const list = r.ok ? r.addons : [];
    return [
      ...group('Installed', list.length ? list.map(a => link(a.name, () => addonMenu(a), a.error || (a.compat?.status === 'pulse_too_old' ? `Needs PULSE ${a.compat.min} or newer` : a.compat?.status === 'pulse_too_new' ? `Built for PULSE up to ${a.compat.max}; may not work fully` : a.description), a.error ? 'Problem' : a.compat?.status !== 'ok' && a.compat ? 'Version' : !a.enabled ? 'Off' : a.running ? 'On' : 'Restart needed'))
        : [info('Nothing installed', '', 'Add-ons appear on Home like any other app')]),
      ...group('Install',
        link('Install from a file', pickAddonFile, 'Looks in Downloads, on USB sticks, and for files sent from the phone app'),
        info('Safety', '', 'An add-on is a program that runs on this TV box. Install only add-ons from people you trust.')),
    ];
  }),
  network: category('wifi', () => 'Network', 'Connection and Wi-Fi', async () => {
    const r = await api('/api/wifi');
    if (!r.ok) return [];
    const wired = r.status.connections.some(c => c.type !== '802-11-wireless');
    return [
      ...group('Status',
        info('IP address', r.status.ip || 'Offline'), r.status.connections.map(c => info(c.name, 'Connected', c.type)),
        flag('Wi-Fi', r.status.enabled, () => {
          if (r.status.enabled && !wired) return toast('Wi-Fi is your only connection, so it stays on');
          post('/api/wifi', { enabled: !r.status.enabled }).then(renderSettings);
        })),
      ...group('Networks', r.networks.map(n => button(n.ssid, async () => {
        const password = n.secure && !n.active ? await ask(`Password for ${n.ssid}`, { password: true }) : '';
        if (password === null) return;
        toast('Connecting…');
        const c = await post('/api/wifi', { ssid: n.ssid, password });
        if (c.ok) { toast('Connected'); renderSettings(); }
      }, n.secure ? 'Secured' : 'Open', n.active ? 'Connected' : `${n.signal}%`))),
    ];
  }),
  bluetooth: category('bluetooth', () => 'Bluetooth', 'Speakers, headphones and controllers', async scan => {
    const r = await api(`/api/bluetooth${scan === true ? '?scan=1' : ''}`);
    if (!r.ok) return [];
    const act = body => post('/api/bluetooth', body).then(renderSettings);
    return [
      flag('Bluetooth', r.powered, () => act({ powered: !r.powered })),
      button('Search for devices', () => { toast('Searching for 8 seconds…'); renderSettings(true); }),
      ...group('Devices', r.devices.map(d => link(d.name, () => menu(d.name, [d.connected ? { label: 'Disconnect', glyph: 'close', run: () => act({ mac: d.mac, action: 'disconnect' }) }
        : { label: 'Pair and connect', glyph: 'bluetooth', run: async () => { await post('/api/bluetooth', { mac: d.mac, action: 'pair' }); await post('/api/bluetooth', { mac: d.mac, action: 'trust' }); act({ mac: d.mac, action: 'connect' }); } },
      { label: 'Forget', glyph: 'trash', run: () => act({ mac: d.mac, action: 'remove' }) }]), d.mac, d.connected ? 'Connected' : ''))),
    ];
  }),
  sound: category('volume', () => 'Sound', 'Volume and output device', async () => {
    const r = await api('/api/system');
    if (!r.ok) return [];
    const vol = body => post('/api/volume', body).then(renderSettings);
    return [
      ...group('Volume', button('Volume up', () => vol({ delta: 5 }), null, `${r.volume.level}%`), button('Volume down', () => vol({ delta: -5 })),
        flag('Mute', r.volume.muted, () => vol({ mute: 'toggle' }))),
      ...group('Output', r.audio.map(o => button(o.name, () => post('/api/audio', { id: o.id }).then(renderSettings), null, o.default ? 'Selected' : ''))),
    ];
  }),
  profiles: category('user', () => t('profiles'), 'Separate layouts and history', () => [link('Manage profiles', openProfiles)]),
  phone: category('phone', () => 'Phone remote', 'Control PULSE from your phone', async () => {
    const r = await api('/api/devices');
    return [link('Pair a phone', openPairing, 'Shows a code and QR for the PULSE app'),
      ...group('Paired phones', (r.devices || []).map(d => button(d.name, () => confirmDialog(`Remove ${d.name}?`, 'It must pair again to control the TV.', 'Remove', () => api(`/api/devices/${d.id}`, { method: 'DELETE' }).then(renderSettings)), `Paired ${new Date(d.paired * 1000).toLocaleDateString()}`, 'Remove')))];
  }),
  updates: category('download', () => t('updates'), 'Raspberry Pi and PULSE', async () => {
    const r = await api('/api/updates');
    if (!r.ok) return [];
    return [
      button('Check for updates', async () => { await post('/api/updates/check'); toast('Checking…'); setTimeout(renderSettings, 12000); }, r.error || (r.checked ? `Last checked ${new Date(r.checked * 1000).toLocaleString()}` : ''), r.checking ? 'Checking…' : ''),
      link('System packages', () => showUpdatePrompt(r, true), r.helper ? '' : 'Run ./install.sh once to enable installing', `${r.packages.length} available`),
      button('PULSE app', () => showAppUpdate(r, true), r.app.error || `This TV box has ${r.app.current}`, r.app.latest ? `${r.app.latest.name}${r.app.compulsory ? ' · required' : ''}` : 'Up to date'),
      choice('Update channel', P.settings.update_channel, [['releases', 'Stable releases'], ['debug-releases', 'Debug releases (early builds)']],
        v => set('update_channel', v).then(() => post('/api/updates/check')).then(() => setTimeout(renderSettings, 6000)), 'Debug releases are pre-releases for testing'),
      toggle('Check automatically', 'update_check'),
      r.reboot_required && button('Restart to finish updating', () => post('/api/power', { action: 'restart' })),
    ].filter(Boolean);
  }),
  system: category('cpu', () => 'System', 'Health, backup and setup', async () => {
    const r = await api('/api/system');
    return [
      ...group('Health', info('Temperature', `${r.temperature} °C`), info('Memory', `${(r.memory.used / 2 ** 30).toFixed(1)} of ${(r.memory.total / 2 ** 30).toFixed(1)} GB`),
        link('Recent apps and memory', () => post('/api/action', { action: 'recents' })),
        button('Run system integrity check', async () => { await post('/api/integrity/start'); showIntegrity(); }),
        toggle('Check after a failed shutdown', 'integrity_check', 'After a power cut or a shutdown that was not done with PULSE, check the system on the next start')),
      ...group('Backup', button('Back up settings', async () => { const b = await post('/api/backup'); if (b.ok) toast(`Saved to ${b.path}`); }, 'Writes to Downloads. API keys are not included.'),
        button('Restore from backup', () => confirmDialog('Restore settings?', 'Replaces apps, layout and settings with pulse-settings.json from Downloads.', 'Restore', async () => { const x = await post('/api/restore'); if (x.ok) { toast('Restored'); refresh(); } }))),
      ...group('Setup', link('Run setup assistant again', openSetup)),
    ];
  }),
  about: category('info', () => t('about'), 'Version and credits', () => [info('PULSE TV Launcher', `v${P.version}`, 'For Raspberry Pi, powered by ONIX'),
    info('Created by', 'Soham Penkar', 'github.com/PenkarSoham/PULSE-TV-Launcher · Apache License 2.0'),
    info('Inspired by', 'tvOS Launcher', 'Feature ideas from techgenius1/tvOS-Launcher (Apache-2.0)'),
    info('Data', '', 'TMDB, Cinemeta, Open-Meteo, MET Norway, wttr.in, Aladhan, ESPN, Google News'),
    info('Design', '', 'Inter typeface (OFL). Icon shapes follow Lucide (ISC).'),
    info('Trademarks', '', 'App names and logos belong to their owners.')]),
};

async function chooseWallpapers(folderMode) {
  const r = await api('/api/library');
  if (!r.ok) return;
  if (folderMode) {
    const folders = [...new Set(r.files.map(f => f.folder))];
    return menu('Choose folder', folders.length ? folders.map(f => ({ label: f, on: f === P.settings.wallpaper.folder, run: () => paper({ folder: f, mode: 'folder' }) })) : [{ label: 'No pictures found', desc: r.roots.join(', ') }]);
  }
  const selected = new Set(P.settings.wallpaper.files);
  const list = h('div', { class: 'scroll' });
  r.files.forEach(f => {
    const mark = icon('check', 'tick');
    mark.style.visibility = selected.has(f.path) ? '' : 'hidden';
    list.append(focusable({ class: 'item', onclick: () => { selected.has(f.path) ? selected.delete(f.path) : selected.add(f.path); mark.style.visibility = selected.has(f.path) ? '' : 'hidden'; } },
      h('img', { src: src(f.url), alt: '', loading: 'lazy' }), h('span', { class: 'main' }, f.name, h('small', {}, f.folder)), mark));
  });
  const layer = sheet('Choose pictures', r.files.length ? 'Pictures, Downloads, USB drives and phone uploads' : 'No pictures found. Upload some from the phone app.',
    h('div', { class: 'scroll' }, list, h('div', { class: 'buttons' }, focusable({ class: 'btn primary', onclick: () => { ui.close(layer); paper({ files: [...selected], mode: selected.size ? 'custom' : 'scene' }); } }, t('done')))), { wide: true });
}

let settingsLayer = null, backlightTimer = null;
function openSettings(start = 'appearance') {
  if (settingsLayer) return;
  const side = h('aside', { class: 'scroll nav' });
  const heading = h('h2'), about = h('p'), list = h('div', { class: 'scroll' });
  const content = h('section', { class: 'pane' }, h('header', {}, heading, about), list);
  const layer = { side, heading, about, list, nodes: [], cache: {}, shape: '', category: CATEGORIES[start] ? start : 'appearance' };
  // Left and right move between the categories and their settings; up and down stay in one column.
  const onMove = (dir, el) => {
    const forward = document.documentElement.dir === 'rtl' ? 'left' : 'right';
    const inSide = side.contains(el);
    if (dir === 'up' || dir === 'down') {
      const column = inSide ? [...side.children] : settingsLayer.nodes;
      const next = column[column.indexOf(el) + (dir === 'down' ? 1 : -1)];
      if (next) ui.focus(next);
    } else if (inSide && dir === forward) {
      if (settingsLayer.nodes.length) ui.focus(settingsLayer.nodes[0]);
      else renderSettings().then(() => ui.focus(settingsLayer?.nodes[0]));
    } else if (!inSide && dir !== forward) ui.focus($(`[data-category="${settingsLayer.category}"]`, side));
    return true;
  };
  settingsLayer = Object.assign(ui.open(h('div', { class: 'full' }, h('h1', {}, t('settings')), h('div', { class: 'split' }, side, content)),
    { cls: 'solid', onMove, onClose: () => { clearTimeout(settingsLayer?.timer); settingsLayer = null; } }), layer);
  Object.entries(CATEGORIES).forEach(([id, c]) => side.append(focusable({
    class: 'item', 'data-category': id, 'data-autofocus': id === settingsLayer.category,
    onfocus: () => showCategory(id),
    onclick: () => settingsLayer.nodes[0] && ui.focus(settingsLayer.nodes[0]),
  }, icon(c.glyph), h('span', { class: 'main' }, c.title()))));
  markCategory(settingsLayer);
  ui.focusFirst();
  renderSettings();
}
function markCategory(layer) {
  $$('[data-category]', layer.side).forEach(e => {
    e.classList.toggle('on', e.dataset.category === layer.category);
    e.lastChild.textContent = CATEGORIES[e.dataset.category].title();
  });
  layer.heading.textContent = CATEGORIES[layer.category].title();
  layer.about.textContent = CATEGORIES[layer.category].about;
}
/* Highlighting is instant. Settings that need the system are read once the remote rests. */
function showCategory(id) {
  const layer = settingsLayer;
  if (!layer || layer.category === id) return;
  layer.category = id;
  renderPass++;
  markCategory(layer);
  clearTimeout(layer.timer);
  if (CATEGORIES[id].rows.constructor.name !== 'AsyncFunction') return renderSettings();
  const cached = layer.cache[id];
  if (cached) drawRows(layer, id, cached);
  else { layer.list.replaceChildren(h('p', { class: 'empty loading' }, 'Loading…')); layer.nodes = []; layer.shape = ''; }
  layer.timer = setTimeout(renderSettings, 160);
}
function settingRow(row) {
  const node = focusable({ class: `item ${row.static ? 'static' : ''}`, onclick: () => node.row.run?.() });
  node.parts = { desc: h('small'), value: h('span', { class: 'value' }), toggle: 'switch' in row ? h('span', { class: 'switch', role: 'switch' }) : null };
  node.append(h('span', { class: 'main' }, row.label, node.parts.desc), node.parts.value);
  if (node.parts.toggle) node.append(node.parts.toggle);
  if (row.more) node.append(icon('chevronRight', 'chevron'));
  return node;
}
function fillRow(node, row) {
  node.row = row;
  for (const [part, value] of [[node.parts.desc, row.desc], [node.parts.value, row.value]]) {
    part.textContent = value || '';
    part.hidden = !value;
  }
  node.parts.toggle?.classList.toggle('on', row.switch);
  node.parts.toggle?.setAttribute('aria-checked', row.switch);
}
function drawRows(layer, id, rows) {
  const shape = JSON.stringify([id, rows.map(r => [r.group, r.label, 'switch' in r, !!r.static, !!r.more])]);
  if (layer.shape !== shape) { // otherwise only the values are updated, so nothing flickers
    const index = layer.nodes.indexOf(document.activeElement);
    const scroll = layer.shown === id ? layer.list.scrollTop : 0;
    const children = [];
    let box, name;
    layer.nodes = rows.map(row => {
      if (!box || row.group !== name) {
        name = row.group;
        if (name) children.push(h('h3', {}, name));
        children.push(box = h('div', { class: 'group' }));
      }
      const node = settingRow(row);
      box.append(node);
      return node;
    });
    rows.forEach((row, i) => fillRow(layer.nodes[i], row));
    layer.list._glide = null;
    layer.list.replaceChildren(...children);
    layer.list.scrollTop = scroll;
    layer.shape = shape;
    layer.shown = id;
    if (index >= 0 && ui.top === layer) ui.focus(layer.nodes[Math.min(index, rows.length - 1)], true);
  } else rows.forEach((row, i) => fillRow(layer.nodes[i], row));
}
let renderPass = 0;
async function renderSettings(argument) {
  const layer = settingsLayer;
  if (!layer) return;
  const pass = ++renderPass, id = layer.category;
  markCategory(layer);
  const rows = await CATEGORIES[id].rows(argument === true);
  if (pass !== renderPass || settingsLayer !== layer) return;
  layer.cache[id] = rows;
  drawRows(layer, id, rows);
}
