/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Shared helpers: API, DOM building, remote-friendly focus, layers, menus, keyboard. */
const P = { settings: null, apps: [], profiles: null, keys: {}, overlayOpen: false, hooks: {} };
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];

/* DOM builder. Text is always inserted as text, never as HTML. */
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'style') node.style.cssText = v;
    else if (k === 'onclick') node.addEventListener('click', v);
    else if (k === 'onhold') node.addEventListener('hold', v);
    else if (k === 'onfocus') node.addEventListener('focus', v);
    else node.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) node.append(c);
  return node;
}
const focusable = (props, ...children) => h('button', { 'data-f': true, ...props }, ...children);
function icon(name, cls = '') {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', `icon ${cls}`);
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', PULSE_ICONS[name] || '');
  svg.append(path);
  return svg;
}
/* A horizontally sliding row. The remote moves the rail with a transform, which the GPU animates. */
const row = items => h('div', { class: 'row' }, h('div', { class: 'rail' }, items));

/* ---------- API ---------- */
async function api(path, options = {}) {
  const init = { headers: { 'X-Pulse-Token': window.PULSE_TOKEN } };
  if (options.body !== undefined) {
    init.method = 'POST';
    if (options.body instanceof FormData) init.body = options.body;
    else { init.body = JSON.stringify(options.body); init.headers['Content-Type'] = 'application/json'; }
  }
  if (options.method) init.method = options.method;
  try {
    const res = await fetch(path, init);
    const data = await res.json();
    if (!data.ok && !options.quiet) toast(data.error || 'Something went wrong');
    return data;
  } catch (e) {
    if (!options.quiet) toast('PULSE is not responding');
    return { ok: false, error: String(e) };
  }
}
const post = (path, body = {}) => api(path, { body });
/* Protected media needs the token in the address. */
const src = url => url && url.startsWith('/media/') ? `${url}${url.includes('?') ? '&' : '?'}t=${encodeURIComponent(window.PULSE_TOKEN)}` : url;
const bg = url => url ? `url("${String(src(url)).replace(/["\\\n]/g, c => encodeURIComponent(c))}")` : 'none';

let toastTimer;
function toast(...content) {
  const el = $('#toast');
  el.replaceChildren(...content);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 4000);
}
function volumeToast(level, muted) {
  const bar = h('div', { class: 'progressbar' }, h('i', { style: `transform:scaleX(${muted ? 0 : level / 100})` }));
  toast(icon(muted ? 'mute' : 'volume'), bar, muted ? 'Muted' : `${level}%`);
}

/* ---------- sounds ---------- */
let audio;
function sound(kind) {
  if (!P.settings?.ui_sounds) return;
  try {
    audio ||= new AudioContext();
    const o = audio.createOscillator(), g = audio.createGain(), now = audio.currentTime;
    const [from, to, len] = { move: [620, 520, .035], click: [440, 760, .07], back: [520, 300, .07] }[kind];
    o.frequency.setValueAtTime(from, now);
    o.frequency.exponentialRampToValueAtTime(to, now + len);
    g.gain.setValueAtTime(.05, now);
    g.gain.exponentialRampToValueAtTime(.001, now + len);
    o.connect(g).connect(audio.destination);
    o.start(now);
    o.stop(now + len);
  } catch { /* sound is optional */ }
}

/* ---------- motion ----------
   Positions are worked out from the layout plus where each rail or list is heading, never from
   what is on screen mid-animation, so fast or held presses always land where expected. */
function layoutRect(el) {
  let left = 0, top = 0;
  for (let n = el; n; n = n.offsetParent) { left += n.offsetLeft; top += n.offsetTop; }
  for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
    left += (p._x || 0) - p.scrollLeft;
    top += (p._y || 0) - (p._glide ? p._glide.top : p.scrollTop);
  }
  return { left, top, width: el.offsetWidth, height: el.offsetHeight, right: left + el.offsetWidth, bottom: top + el.offsetHeight };
}
const centre = r => ({ x: r.left + r.width / 2, y: r.top + r.height / 2 });

/* Ease a list towards a scroll position; a new target simply bends the movement. */
function glide(box, top) {
  if (box._glide) { box._glide.top = top; return; }
  if (Math.abs(box.scrollTop - top) < 1) return;
  const g = box._glide = { top, at: box.scrollTop };
  let last = performance.now();
  const step = now => {
    if (box._glide !== g) return;
    g.at += (g.top - g.at) * (1 - Math.exp(-Math.max(0, now - last) / 60));
    last = now;
    if (Math.abs(g.top - g.at) < .8 || !box.isConnected) { box.scrollTop = g.top; box._glide = null; return; }
    box.scrollTop = g.at;
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
/* Keep the focused element comfortably inside every list around it. */
function reveal(el) {
  for (let box = el.parentElement; box && box !== document.body; box = box.parentElement) {
    if (!box.matches('.scroll, .apps-grid, .results')) continue;
    const inner = layoutRect(el), outer = layoutRect(box);
    const current = box._glide ? box._glide.top : box.scrollTop;
    const offset = inner.top - outer.top;
    const margin = Math.max(0, Math.min(box.clientHeight * .22, (box.clientHeight - inner.height) / 2));
    let top = current;
    if (offset < margin) top += offset - margin;
    else if (offset + inner.height > box.clientHeight - margin) top += offset + inner.height - box.clientHeight + margin;
    glide(box, Math.max(0, Math.min(box.scrollHeight - box.clientHeight, top)));
  }
}
/* Centre the focused card in its rail, without scrolling past either end. */
function slide(rail, el) {
  const first = rail.firstElementChild, last = rail.lastElementChild;
  const pad = parseFloat(getComputedStyle(rail).paddingLeft);
  const from = Math.min(first.offsetLeft, last.offsetLeft) - pad;
  const to = Math.max(first.offsetLeft + first.offsetWidth, last.offsetLeft + last.offsetWidth) + pad;
  const view = rail.parentElement.clientWidth;
  const x = to - from <= view ? 0 : Math.max(view - to, Math.min(-from, view / 2 - el.offsetLeft - el.offsetWidth / 2));
  rail._x = Math.round(x);
  rail.style.transform = `translate3d(${rail._x}px,0,0)`;
}
function scrollHome(y) {
  const track = $('#track');
  track._y = -Math.round(Math.max(0, y));
  track.style.transform = `translate3d(0,${track._y}px,0)`;
}
const homeBlocks = () => [$('#hero'), ...$$('#track .row').map(r => r.parentElement)];
function frameHome(el) {
  const blocks = homeBlocks();
  const block = el.closest('#hero') || el.closest('.row')?.parentElement;
  const i = blocks.indexOf(block);
  const rails = !!el.closest('#suggestions');
  const base = $('#track').getBoundingClientRect().top; // measured with the same transform as the rest
  const y = i <= 0 ? el.getBoundingClientRect().bottom - base - innerHeight * .9
    : block.getBoundingClientRect().top - base - innerHeight * (rails ? .38 : .14);
  scrollHome(y);
  blocks.forEach((b, n) => b.classList.toggle('past', n < i));
  document.body.classList.toggle('scrolled', i > 0);
  document.body.classList.toggle('rails', rails);
}

/* The best item in a direction: the nearest line for up and down, the same line for left and right. */
function nearest(current, items, dir) {
  const a = layoutRect(current), from = centre(a);
  const vertical = dir === 'up' || dir === 'down';
  const sign = dir === 'down' || dir === 'right' ? 1 : -1;
  const ahead = items.filter(e => e !== current).map(e => {
    const r = layoutRect(e), m = centre(r);
    return { e, r, along: sign * (vertical ? m.y - from.y : m.x - from.x), across: Math.abs(vertical ? m.x - from.x : m.y - from.y) };
  }).filter(c => c.along > 3 && (vertical ? (sign > 0 ? c.r.top >= a.bottom - a.height * .4 : c.r.bottom <= a.top + a.height * .4) : true));
  if (!ahead.length) return null;
  if (vertical) {
    const first = Math.min(...ahead.map(c => c.along));
    return ahead.filter(c => c.along < first + Math.max(24, a.height * .6)).sort((x, y) => x.across - y.across)[0].e;
  }
  const level = ahead.filter(c => c.r.top < a.bottom && c.r.bottom > a.top).sort((x, y) => x.along - y.along);
  if (level.length) return level[0].e;
  if (current.closest('.keys, #top-actions')) return null;
  return ahead.sort((x, y) => x.along + x.across * 2 - y.along - y.across * 2)[0].e;
}
const closestX = (from, items) => {
  const x = centre(layoutRect(from)).x;
  const distance = e => Math.abs(centre(layoutRect(e)).x - x);
  return items.reduce((best, e) => (!best || distance(e) < distance(best) ? e : best), null);
};

/* ---------- layers ---------- */
const ui = {
  stack: [],
  get top() { return this.stack[this.stack.length - 1]; },
  scope() { return this.top ? this.top.el : document.body; },
  /* options: cls, locked (back disabled), onClose, onKey(e) and onMove(dir, el) -> true if handled */
  open(content, options = {}) {
    const el = h('div', { class: `layer ${options.cls || ''}` }, content);
    const layer = { el, ...options, previous: document.activeElement };
    el.style.zIndex = 20 + this.stack.length;
    $('#layers').append(el);
    this.stack.push(layer);
    this.cover();
    this.focusFirst();
    return layer;
  },
  cover() { document.body.classList.toggle('covered', this.stack.some(l => /\b(solid|black)\b/.test(l.cls || ''))); },
  close(layer = this.top) {
    const i = this.stack.indexOf(layer);
    if (i < 0) return;
    this.stack.splice(i, 1);
    layer.el.remove();
    this.cover();
    if (i === this.stack.length) {
      const back = layer.previous;
      if (back && back.isConnected && this.scope().contains(back)) this.focus(back, true);
      else this.focusFirst();
    }
    layer.onClose?.();
  },
  closeAll() { [...this.stack].reverse().forEach(l => { if (!l.locked) this.close(l); }); },
  focusFirst() {
    const scope = this.scope();
    const el = $('[data-autofocus]', scope) || (this.top ? $('[data-f]', scope) : $('#hero [data-f]') || $('[data-f]'));
    if (el) this.focus(el, true);
  },
  focus(el, quiet) {
    if (!el) return;
    el.focus({ preventScroll: true });
    if (!quiet) sound('move');
    const rail = el.parentElement;
    if (rail?.classList.contains('rail')) slide(rail, el);
    if (el.closest('#home')) return frameHome(el);
    if (el.closest('#top-actions')) {
      scrollHome(0);
      $$('#home .past').forEach(s => s.classList.remove('past'));
      document.body.classList.remove('scrolled', 'rails');
    } else reveal(el);
  },
  move(dir) {
    const scope = this.scope();
    const current = document.activeElement;
    if (!current?.matches?.('[data-f]') || !scope.contains(current)) return this.focusFirst();
    if (this.top?.onMove?.(dir, current)) return;
    const vertical = dir === 'up' || dir === 'down';
    if (!vertical && current.parentElement.classList.contains('rail')) {
      const forward = (dir === 'right') !== (document.documentElement.dir === 'rtl');
      const next = forward ? current.nextElementSibling : current.previousElementSibling;
      if (next) return this.focus(next);
      if (!this.top) return;
    }
    const shown = e => e.offsetWidth > 0;
    if (!this.top && vertical) return this.moveHome(dir, current, shown);
    const next = nearest(current, $$('[data-f]', scope).filter(shown), dir);
    if (next) this.focus(next);
  },
  /* Home is a stack of blocks, so up and down only ever look at the neighbouring block. */
  moveHome(dir, current, shown) {
    const step = dir === 'down' ? 1 : -1;
    const items = block => $$('[data-f]', block).filter(shown);
    if (current.closest('#top-actions')) {
      if (step > 0) this.focus(this.lastHero?.isConnected ? this.lastHero : items($('#hero'))[0]);
      return;
    }
    const blocks = homeBlocks();
    let i = blocks.indexOf(current.closest('#hero') || current.closest('.row')?.parentElement);
    if (i < 0) return this.focusFirst();
    if (i === 0) {
      const within = nearest(current, items(blocks[0]), dir); // a dock with several rows
      if (within) return this.focus(within);
      this.lastHero = current;
    }
    for (i += step; i >= 0 && i < blocks.length; i += step) {
      const next = i === 0 && this.lastHero?.isConnected ? this.lastHero : closestX(current, items(blocks[i]));
      if (next) return this.focus(next);
    }
    if (step < 0) this.focus(closestX(current, items($('#top-actions'))));
  },
};

/* ---------- key handling: arrows, OK (tap / hold), back ---------- */
const NAV = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' };
let hold = null;
window.addEventListener('keydown', e => {
  if (P.overlayOpen) { // the control panel is open; it is driven by the server
    const key = NAV[e.key] || { Enter: 'ok', Escape: 'back', Backspace: 'back' }[e.key];
    if (key) { e.preventDefault(); post('/api/key', { key }); }
    return;
  }
  if (P.hooks.wake?.(e)) { e.preventDefault(); return; }
  const layer = ui.top;
  if (layer?.onKey?.(e)) { e.preventDefault(); return; }
  if (NAV[e.key]) { e.preventDefault(); ui.move(NAV[e.key]); }
  else if (e.key === 'Enter') {
    e.preventDefault();
    if (e.repeat || hold) return;
    const el = document.activeElement;
    hold = { el, held: false, timer: setTimeout(() => {
      hold.held = true;
      el.dispatchEvent(new CustomEvent('hold'));
    }, 650) };
  } else if (e.key === 'Escape' || e.key === 'Backspace') {
    e.preventDefault();
    sound('back');
    if (layer) { if (!layer.locked) ui.close(); }
    else ui.focusFirst();
  } else if (!layer && e.key.length === 1 && /[a-z0-9]/i.test(e.key) && !e.ctrlKey && !e.metaKey) {
    P.hooks.search?.(e.key);
  }
}, true);
window.addEventListener('keyup', e => {
  if (e.key !== 'Enter' || !hold) return;
  e.preventDefault();
  clearTimeout(hold.timer);
  const { el, held } = hold;
  hold = null;
  if (!held && el.isConnected && el === document.activeElement) { sound('click'); el.click(); }
}, true);
window.addEventListener('contextmenu', e => {
  e.preventDefault();
  e.target.closest('[data-f]')?.dispatchEvent(new CustomEvent('hold'));
});

/* ---------- dialogs ---------- */
function sheet(title, subtitle, body, options = {}) {
  return ui.open(h('div', { class: `sheet ${options.wide ? 'wide' : ''}` },
    h('h1', {}, title), subtitle ? h('p', {}, subtitle) : null, body), options);
}

/* items: {label, desc, value, icon (picture), glyph, on, danger, run, keep} */
function menuItem(item, run) {
  return focusable({ class: `item ${item.danger ? 'danger' : ''}`, 'data-autofocus': item.on, onclick: run },
    item.icon ? h('img', { src: src(item.icon), alt: '', loading: 'lazy' }) : null,
    item.glyph ? icon(item.glyph) : null,
    h('span', { class: 'main' }, item.label, item.desc ? h('small', {}, item.desc) : null),
    item.value ? h('span', { class: 'value' }, item.value) : null,
    item.on ? icon('check', 'tick') : null);
}
function menu(title, items, subtitle) {
  const list = h('div', { class: 'scroll' });
  const layer = sheet(title, subtitle, list);
  items.filter(Boolean).forEach(item => list.append(menuItem(item, () => { if (!item.keep) ui.close(layer); item.run?.(); })));
  ui.focusFirst();
  return layer;
}

function confirmDialog(title, text, yes, run) {
  const layer = sheet(title, text, h('div', { class: 'buttons' },
    focusable({ class: 'btn', 'data-autofocus': true, onclick: () => ui.close(layer) }, t('cancel')),
    focusable({ class: 'btn danger', onclick: () => { ui.close(layer); run(); } }, yes)));
  return layer;
}

const KEY_ROWS = ['1234567890', 'qwertyuiop', "asdfghjkl'", 'zxcvbnm,.-', '@_/:?&=#!+'];
/* On-screen keyboard that also accepts a real keyboard. */
function keyboard({ value = '', password = false, onChange, onDone }) {
  let text = value, shift = false;
  const box = h('div', { class: 'search-box' });
  const keys = h('div', { class: 'keys' });
  const set = v => { text = v; box.textContent = password ? '•'.repeat(v.length) : v; onChange?.(v); };
  const press = c => set(text + (shift ? c.toUpperCase() : c));
  const key = (label, run, cls = '', name) => focusable({ class: `key ${cls}`, onclick: run, 'aria-label': name }, label);
  KEY_ROWS.join('').split('').forEach(c => keys.append(key(c, () => press(c))));
  const shiftKey = key(icon('shift'), () => {
    shift = !shift;
    shiftKey.classList.toggle('on', shift);
    $$('.key', keys).forEach(k => { if (/^[a-z]$/i.test(k.textContent)) k.textContent = shift ? k.textContent.toUpperCase() : k.textContent.toLowerCase(); });
  }, 'w2', 'Shift');
  keys.append(shiftKey, key(icon('space'), () => set(text + ' '), 'w3', 'Space'), key(icon('backspace'), () => set(text.slice(0, -1)), 'w2', 'Delete'),
    key(icon('trash'), () => set(''), '', 'Clear'), key(icon('enter'), () => onDone?.(text), 'w2', 'Enter'));
  box.textContent = password ? '•'.repeat(text.length) : text;
  const onKey = e => {
    if (e.ctrlKey || e.metaKey) return false;
    if (e.key.length === 1) { set(text + e.key); return true; }
    if (e.key === 'Backspace' && text) { set(text.slice(0, -1)); return true; }
    return false;
  };
  return { box, keys, onKey, set, get value() { return text; } };
}

function ask(title, { value = '', password = false } = {}) {
  return new Promise(resolve => {
    let result = null, layer;
    const k = keyboard({ value, password, onDone: v => { result = v; ui.close(layer); } });
    layer = sheet(title, null, h('div', { class: 'scroll' }, k.box, k.keys), { onKey: k.onKey, onClose: () => resolve(result) });
  });
}
