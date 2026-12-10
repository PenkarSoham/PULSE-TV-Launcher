/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Home screen: clock, wallpaper, dock or grid, continue watching, widgets and suggestions. */
/* ---------- clock & greeting ---------- */
function tick() {
  const now = new Date(), locale = LANGUAGE;
  const time = new Intl.DateTimeFormat(locale, { hour: 'numeric', minute: '2-digit' }).formatToParts(now)
    .filter(p => p.type !== 'dayPeriod').map(p => p.value).join('').trim();
  const date = new Intl.DateTimeFormat(locale, { weekday: 'long', day: 'numeric', month: 'long' }).format(now);
  // Only touch the page when something changed, so that nothing is redrawn every second.
  const put = (el, value) => { if (el.textContent !== value) el.textContent = value; };
  put($('#clock-time'), time);
  put($('#clock-date'), date);
  const hour = now.getHours();
  const profile = P.profiles?.profiles.find(p => p.id === P.profiles.active);
  put($('#greeting strong'), P.settings?.greeting ? `${t(hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : 'evening')}${profile && profile.name !== 'Home' ? ', ' + profile.name : ''}` : '');
  const ambient = $('#ambient-clock');
  if (ambient) { put($('b', ambient), time); put($('span', ambient), date); }
}

function applyAppearance() {
  const s = P.settings;
  LANGUAGE = s.language;
  document.documentElement.lang = s.language;
  document.documentElement.dir = ['ar', 'he'].includes(s.language) ? 'rtl' : 'ltr';
  const b = document.body;
  b.classList.toggle('classic', s.appearance === 'classic');
  b.classList.toggle('small-clock', s.clock_size === 'small');
  b.dataset.clock = s.clock_style;
  // "auto" places the clock away from the brightest part of each scene.
  const auto = { golden: 'left', waterline: 'right', rainforest: 'left' }[s.wallpaper.mode === 'scene' ? s.scene : ''] || 'center';
  b.dataset.align = s.clock_align === 'auto' ? auto : s.clock_align;
  document.documentElement.style.setProperty('--dock', s.dock_scale / 100);
  tick();
}

let wallFlip = false, wallKey = '';
async function loadWallpaper() {
  const r = await api('/api/wallpaper', { quiet: true });
  if (!r.ok) return;
  const w = r.wallpaper, key = w.background + w.foreground;
  if (key === wallKey) return;
  const image = new Image();
  image.onload = () => {
    wallKey = key;
    wallFlip = !wallFlip;
    const on = $(wallFlip ? '#wall-b' : '#wall-a'), off = $(wallFlip ? '#wall-a' : '#wall-b');
    on.style.backgroundImage = bg(w.background);
    on.classList.add('show');
    off.classList.remove('show');
    $('#wall-front').style.backgroundImage = bg(w.foreground);
  };
  image.src = src(w.background);
}

/* ---------- top bar ---------- */
let weatherHead = '';
function renderTopbar() {
  const nav = $('#top-actions');
  const had = nav.contains(document.activeElement) ? [...nav.children].indexOf(document.activeElement) : -1;
  const profile = P.profiles.profiles.find(p => p.id === P.profiles.active);
  nav.replaceChildren(...[
    focusable({ class: 'chip', id: 'weather-chip', onclick: () => openWidget('weather') }, weatherHead || '—'),
    P.settings.search_button && focusable({ class: 'chip', onclick: () => openSearch(), 'aria-label': t('search') }, icon('search'), t('search')),
    focusable({ class: 'chip', onclick: () => openAgent(), 'aria-label': 'PULSE Agent' }, icon('mic')),
    focusable({ class: 'chip', onclick: () => post('/api/action', { action: 'panel' }), 'aria-label': t('panel') }, icon('sliders')),
    focusable({ class: 'chip', onclick: () => openSettings(), 'aria-label': t('settings') }, icon('settings')),
    focusable({ class: 'chip', onclick: openProfiles, 'aria-label': t('profiles') }, h('span', { class: 'dot', style: `background:${profile.color}` }, profile.name.slice(0, 1).toUpperCase())),
    focusable({ class: 'chip', onclick: openPower, 'aria-label': t('power') }, icon('power')),
  ].filter(Boolean));
  if (had >= 0) ui.focus(nav.children[had] || nav.firstChild, true);
}

/* ---------- apps ---------- */
function appTile(app, extra = {}) {
  const face = h('span', { class: 'face', style: `background:${app.color || '#20242f'}` },
    app.icon ? h('img', { src: src(app.icon), alt: '' }) : h('span', { class: 'letter' }, app.name.slice(0, 1).toUpperCase()));
  return focusable({ class: 'app', 'data-id': app.id, 'aria-label': app.name, onclick: () => launch(app.id), onhold: () => appMenu(app), ...extra },
    face, h('span', { class: 'name' }, app.name));
}
function moreTile() {
  return focusable({ class: 'app', 'data-id': '_more', onclick: openApps, 'aria-label': t('other') },
    h('span', { class: 'face', style: 'background:rgba(255,255,255,.16)' }, icon('apps')),
    h('span', { class: 'name' }, t('other')));
}
function launch(app, url) { post('/api/launch', { app, url }); }

function renderHero() {
  const hero = $('#hero');
  const apps = P.apps.filter(a => !a.hidden && !a.other);
  const tiles = [...apps.map(a => appTile(a)), moreTile()];
  if (P.settings.appearance === 'classic') hero.replaceChildren(h('div', { id: 'grid' }, tiles));
  else {
    const rows = Math.max(1, Math.min(3, P.settings.dock_rows));
    const scale = P.settings.dock_scale / 100;
    const fit = Math.max(3, Math.floor((innerWidth * .94) / (parseFloat(getComputedStyle(document.documentElement).fontSize) * 8.3 * scale)));
    const columns = Math.min(fit, Math.ceil(tiles.length / rows));
    hero.replaceChildren(h('div', { id: 'dock', style: `grid-template-columns:repeat(${columns},auto)` }, tiles));
  }
}

/* ---------- continue watching & recents ---------- */
async function renderHistory() {
  const r = await api('/api/home', { quiet: true });
  if (!r.ok) return;
  const watching = $('#watching'), recent = $('#recents');
  const names = Object.fromEntries(P.apps.map(a => [a.id, a.name]));
  keepFocus(watching, () => watching.replaceChildren(...(r.continue_watching.length ? [h('h2', {}, t('continue')),
    row(r.continue_watching.map(c => focusable({
      class: 'card wide', 'data-id': c.key,
      onclick: () => post('/api/continue', { key: c.key }),
      onhold: () => menu(c.title, [{ label: 'Play', glyph: 'play', run: () => post('/api/continue', { key: c.key }) },
        { label: 'Remove from Continue Watching', glyph: 'trash', run: () => post('/api/continue', { key: c.key, action: 'remove' }) }]),
    }, picture(c.image), h('span', { class: 'label' }, c.title, h('small', {}, names[c.app] || c.app)),
    h('span', { class: 'progress' }, h('i', { style: `width:${Math.min(100, 100 * c.position / c.duration)}%` })))))] : [])));
  const apps = r.recents.map(id => P.apps.find(a => a.id === id)).filter(a => a && !a.hidden).slice(0, 8);
  keepFocus(recent, () => recent.replaceChildren(...(apps.length ? [h('h2', {}, t('recent')),
    row(apps.map(a => focusable({ class: 'card wide', 'data-id': a.id, style: `width:15rem;height:8.4rem;background:${a.color}`, onclick: () => launch(a.id) },
      a.icon ? h('img', { class: 'logo', src: src(a.icon), alt: '' }) : null,
      h('span', { class: 'label' }, a.name))))] : [])));
}

/* Card artwork. Decoding off the main thread keeps the remote responsive while images arrive. */
function picture(url, onMissing) {
  if (!url) { onMissing?.(); return null; }
  const image = h('img', { class: 'art', alt: '', decoding: 'async', loading: 'lazy' });
  image.onerror = () => { image.remove(); onMissing?.(); };
  image.src = src(url);
  return image;
}

/* Re-render a section without losing the user's place in it. */
function keepFocus(container, render) {
  const active = document.activeElement;
  const inside = container.contains(active);
  const id = inside && active.dataset.id, index = inside ? $$('[data-f]', container).indexOf(active) : -1;
  document.body.classList.add('instant'); // rebuilt rows jump straight back into place
  render();
  if (inside && !ui.top) {
    const items = $$('[data-f]', container);
    const next = items.find(e => e.dataset.id === id) || items[Math.min(index, items.length - 1)];
    if (next) ui.focus(next, true); else ui.focusFirst();
  }
  requestAnimationFrame(() => requestAnimationFrame(() => document.body.classList.remove('instant')));
}

/* ---------- widgets ---------- */
const widgetData = {};
async function loadWidget(id) {
  const r = await api(`/api/widget/${id}`, { quiet: true });
  if (!r.ok) return;
  const w = widgetData[id] = r.widget;
  if (id === 'weather') { weatherHead = w.error ? '' : `${w.head} · ${w.sub.split(' · ')[0]}`; const chip = $('#weather-chip'); if (chip) chip.textContent = weatherHead || '—'; }
  const tile = $(`.widget[data-id="${id}"]`);
  if (tile) fillWidget(tile, w);
}
function fillWidget(tile, w) {
  tile.replaceChildren(h('em', {}, w.title), h('strong', {}, w.head || '…'), h('span', {}, w.sub || ''));
}
function renderWidgets() {
  const box = $('#widgets');
  keepFocus(box, () => box.replaceChildren(h('h2', {}, t('today')), row(P.settings.widgets.map(id => {
    const tile = focusable({ class: 'widget', 'data-id': id, onclick: () => openWidget(id), onhold: () => widgetMenu(id) });
    fillWidget(tile, widgetData[id] || { title: id });
    return tile;
  }))));
  new Set(['weather', ...P.settings.widgets]).forEach(loadWidget);
}
function widgetMenu(id) {
  const list = [...P.settings.widgets], i = list.indexOf(id);
  const move = d => { const j = i + d; if (j < 0 || j >= list.length) return; [list[i], list[j]] = [list[j], list[i]]; saveSettings({ widgets: list }); };
  menu(widgetData[id]?.title || id, [{ label: 'Move left', glyph: 'chevronLeft', run: () => move(-1) }, { label: 'Move right', glyph: 'chevronRight', run: () => move(1) },
    { label: 'Remove from Home', glyph: 'trash', desc: 'Add it again in Settings', run: () => saveSettings({ widgets: list.filter(w => w !== id) }) }]);
}
async function openWidget(id) {
  if (!widgetData[id]) await loadWidget(id);
  const w = widgetData[id];
  if (!w) return;
  menu(w.title, w.items.length ? w.items.map(item => ({
    label: item.title, desc: item.sub, value: item.value, on: item.on, icon: item.img, keep: !item.search,
    run: item.search ? () => openSearch(item.search) : null,
  })) : [{ label: w.sub || 'Nothing to show right now' }], w.sub);
}

/* ---------- suggestions ---------- */
const PROVIDERS = { prime: 'Prime Video', netflix: 'Netflix', youtube: 'YouTube' };
function facts(m, ...extra) {
  const text = [m.rating && `${m.rating}`, m.year, ...extra].filter(Boolean).join('   ·   ');
  return h('span', { class: 'meta' }, m.rating ? icon('star') : null, text);
}
function posterCard(m, wide) {
  const card = focusable({
    class: `card ${wide || m.type === 'video' ? 'wide' : ''}`, 'data-id': m.id, 'aria-label': m.title,
    onclick: () => titleSheet(m),
    onfocus: () => showInfo(m),
  });
  const caption = () => card.append(h('span', { class: 'label' }, m.title, m.year ? h('small', {}, m.year) : null));
  // Some catalog posters are missing; the title is shown instead.
  const image = picture(m.poster, caption);
  if (image) card.prepend(image);
  if (m.type === 'video') caption();
  return card;
}
let infoTimer;
function showInfo(m) {
  const info = $('#info');
  if (info) info.dir = 'auto';
  clearTimeout(infoTimer);
  if (!info || ui.top) return;
  // Waits until the remote rests, so that scrolling past posters costs nothing.
  infoTimer = setTimeout(() => {
    info.replaceChildren(h('b', {}, m.title), facts(m, (m.providers || []).map(p => PROVIDERS[p] || p).join(', ')), h('span', {}, m.overview || ''));
    const image = new Image(), b = $('#backdrop');
    if (!m.backdrop) return b.classList.remove('show');
    const mine = infoTimer;
    image.src = src(m.backdrop);
    image.decode().then(() => {
      if (mine !== infoTimer) return;
      b.style.backgroundImage = bg(m.backdrop);
      b.classList.toggle('show', document.body.classList.contains('scrolled'));
    }).catch(() => {});
  }, 220);
}
function titleSheet(m) {
  if (m.type === 'video') return post('/api/launch', { app: 'youtube', url: m.links[0].url });
  const list = h('div', { class: 'scroll' });
  const art = m.backdrop || m.poster;
  const layer = ui.open(h('div', { class: 'sheet detail' },
    art ? h('div', { class: 'art', style: `background-image:${bg(art)}` }) : null,
    h('div', { class: 'body' }, h('h1', {}, m.title), facts(m), m.overview ? h('p', { class: 'overview' }, m.overview) : null, list)));
  list.append(...m.links.map((l, i) => menuItem({ label: l.label, glyph: 'play', desc: m.addon_id ? `Opens in ${m.addon_name || 'the add-on'}` : l.available ? 'Included in your region' : '' },
    () => { ui.close(layer); launch(l.app, l.url); })));
  const best = list.children[Math.max(0, m.links.findIndex(l => l.available))];
  if (best) ui.focus(best, true);
}
let railsLoaded = 0;
async function loadRails() {
  const r = await api('/api/rails', { quiet: true });
  const box = $('#suggestions');
  if (!r.ok || !r.rails.length) {
    if (!box.children.length) box.replaceChildren(h('p', { class: 'empty' }, 'Suggestions need an internet connection. Retrying shortly.'));
    setTimeout(loadRails, 60000);
    return;
  }
  railsLoaded = Date.now();
  keepFocus(box, () => box.replaceChildren(h('div', { id: 'info' }),
    ...r.rails.map(rail => h('div', {}, h('h2', {}, t(rail.id) === rail.id ? rail.title : t(rail.id)), row(rail.items.map(m => posterCard(m)))))));
}

function buildHome() {
  const home = $('#home');
  if (!$('#hero')) {
    // Each rail is its own section so that scrolling stops at every row.
    home.replaceChildren(h('div', { id: 'track' }, ['hero', 'watching', 'widgets', 'recents', 'suggestions'].map(id => h('section', { id }))));
  }
  renderTopbar();
  renderHero();
  renderWidgets();
  renderHistory();
}
