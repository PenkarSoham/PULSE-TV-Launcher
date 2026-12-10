/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Renderer injected into an isolated world of whatever page is showing (after icons.js).
   Uses only DOM APIs and CSSOM so it works under strict CSP and Trusted Types.
   Menus are built once and then updated in place, so moving the focus costs next to nothing.
   No backdrop blur: it is too slow for the Raspberry Pi's graphics chip. */
globalThis.__pulse = (() => {
  const Z = '2147483647';
  const CSS = `
    * { box-sizing: border-box; margin: 0; padding: 0; }
    .root { position: absolute; inset: 0; display: flex; color: #f2f3f5; font-family: Inter, Roboto, system-ui, sans-serif; line-height: 1.3; }
    .root.dim { background: rgba(5, 6, 9, .55); }
    .drawer { margin: 1.2vw 1.2vw 1.2vw auto; width: 29vw; }
    .center { margin: auto; width: 56vw; }
    .bottom { margin: auto auto 1.2vw; width: 62vw; }
    .root.bottom-place.dim { background: rgba(5, 6, 9, .2); }
    .box { display: flex; flex-direction: column; gap: .8vw; max-height: calc(100vh - 2.4vw); overflow: hidden; padding: 1.4vw;
           background: #121419; border: 1px solid #262a35; border-radius: 1.2vw; box-shadow: 0 1vw 3vw rgba(0,0,0,.5); animation: in .18s ease-out; }
    .drawer .box { height: 100%; }
    .center.box, .bottom.box { height: auto; }
    @keyframes in { from { opacity: 0; transform: translateX(2vw); } }
    .center.box, .bottom.box { animation-name: up; }
    @keyframes up { from { opacity: 0; transform: translateY(1.5vw); } }
    h1 { font-size: 1.35vw; font-weight: 600; letter-spacing: -.01em; }
    .sub { font-size: .82vw; color: #9298a6; margin-top: .2vw; min-height: 1.3em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .group { display: grid; gap: .5vw; }
    .item { position: relative; display: flex; align-items: center; gap: .7vw; min-width: 0; border-radius: .75vw; background: #1b1e26; }
    .item svg { flex: 0 0 auto; width: 1.25vw; height: 1.25vw; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .text { min-width: 0; display: flex; flex-direction: column; }
    .label, .note { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .label { font-size: .95vw; font-weight: 550; }
    .note { font-size: .76vw; color: #9298a6; }
    .shortcuts .item { flex-direction: column; justify-content: center; gap: .4vw; padding: .75vw .3vw; }
    .shortcuts .label { font-size: .78vw; }
    .shortcuts .text { align-items: center; max-width: 100%; }
    .tiles .item { padding: .7vw .8vw; }
    .tiles .item.on { background: #2c4a8f; }
    .tiles .item.on .note { color: #c5d3f5; }
    .list { gap: .15vw; }
    .list .item { padding: .62vw .8vw; background: transparent; }
    .list .text { flex: 1; flex-direction: row; align-items: baseline; justify-content: space-between; gap: 1vw; }
    .list .note { text-align: right; max-width: 50%; }
    .list .item.on .label::after { content: ''; display: inline-block; width: .45vw; height: .45vw; margin-left: .6vw; border-radius: 50%; background: #5e8bff; vertical-align: middle; }
    .list svg.more { width: 1vw; height: 1vw; color: #6d7383; }
    .slider .item { padding: .85vw .8vw; }
    .track { flex: 1; height: .4vw; border-radius: 1vw; background: #333846; overflow: hidden; }
    .fill { height: 100%; width: 100%; background: #5e8bff; transform-origin: left; transition: transform .12s; }
    .slider .text { width: 3.4vw; align-items: flex-end; }
    .slider .label { display: none; }
    .slider .note { font-size: .85vw; }
    .cards .item { flex-direction: column; justify-content: center; gap: .6vw; padding: 1.1vw .6vw; }
    .avatar { width: 4.2vw; height: 4.2vw; border-radius: 1vw; display: flex; align-items: center; justify-content: center; font-size: 1.8vw; font-weight: 650; color: #fff; box-shadow: inset 0 0 0 1px rgba(255,255,255,.14); }
    .cards .text { align-items: center; max-width: 100%; }
    .footer .item { justify-content: center; padding: .65vw; }
    .keys { gap: .3vw; }
    .keys .item { justify-content: center; padding: .65vw 0; border-radius: .5vw; }
    .keys .label { font-size: 1.15vw; }
    .bottom .shortcuts .item { flex-direction: row; padding: .65vw; }
    .item, .list .item { transition: background-color .1s, color .1s; }
    .item.focus, .list .item.focus, .tiles .item.on.focus { background: #f2f3f5; color: #0d0f13; }
    .item.focus .note, .item.focus svg.more, .tiles .item.on.focus .note { color: #4b5161; }
    .slider .item.focus .track { background: #c9cdd6; }
    .tiles .item.on.focus { box-shadow: inset 0 0 0 .18vw #5e8bff; }
    .toast { max-width: 32vw; padding: .9vw 1.2vw; background: #15171d; border: 1px solid #2a2e39; border-radius: .8vw; color: #f2f3f5; font-family: Inter, Roboto, system-ui, sans-serif; box-shadow: 0 .6vw 2vw rgba(0,0,0,.45); }
    .toast small { display: block; font-size: .75vw; font-weight: 600; color: #9298a6; margin-bottom: .2vw; }
    .toast p { font-size: 1.05vw; line-height: 1.45; }
    .osd { display: flex; align-items: center; gap: .9vw; width: 24vw; padding: .85vw 1.2vw; }
    .osd svg { width: 1.4vw; height: 1.4vw; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .osd span { width: 3vw; text-align: right; font-size: .95vw; font-weight: 600; font-variant-numeric: tabular-nums; }
  `;
  let sheet;
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const icon = (name, cls) => {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    if (cls) svg.setAttribute('class', cls);
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', globalThis.PULSE_ICONS?.[name] || '');
    svg.appendChild(path);
    return svg;
  };
  /* A shadow-root host pinned above the page. Content survives until it is removed. */
  const host = (id, css) => {
    let h = document.getElementById(id);
    if (!h) {
      h = document.createElement('div');
      h.id = id;
      h.attachShadow({ mode: 'open' });
      if (!sheet) { sheet = new CSSStyleSheet(); sheet.replaceSync(CSS + (globalThis.__pulseFxCss || '')); }
      h.shadowRoot.adoptedStyleSheets = [sheet];
    }
    h.style.cssText = css;
    const parent = document.fullscreenElement || document.documentElement;
    if (h.parentNode !== parent) parent.appendChild(h);
    return h.shadowRoot;
  };
  const remove = id => document.getElementById(id)?.remove();
  let toastTimer, volumeTimer, captionTimer, fxTimer, fxState = 'idle', shown = null;

  const label = item => el('div', 'label', item.label);
  function buildItem(item, style) {
    const node = el('div', 'item');
    const text = el('div', 'text');
    if (item.color !== undefined) {
      const avatar = el('div', 'avatar', item.letter);
      avatar.style.background = item.color || '#2a2e39';
      node.appendChild(avatar);
    }
    if (item.icon) node.appendChild(icon(item.icon));
    let fill = null;
    if (style === 'slider') {
      const track = el('div', 'track');
      fill = track.appendChild(el('div', 'fill'));
      node.appendChild(track);
    }
    let note = null;
    // Letter keys show their character; the other keys are icon plus name.
    text.appendChild(label(item));
    if (style === 'list' || style === 'tiles' || style === 'slider') note = text.appendChild(el('div', 'note'));
    node.appendChild(text);
    if (item.more) node.appendChild(icon('chevronRight', 'more'));
    return { node, note, fill };
  }
  function paint(part, item, focused) {
    part.node.classList.toggle('focus', focused);
    part.node.classList.toggle('on', !!item.on);
    if (part.note && part.note.textContent !== (item.sub || '')) part.note.textContent = item.sub || '';
    if (part.fill) part.fill.style.transform = `scaleX(${item.level / 100})`;
  }
  const signature = s => JSON.stringify([s.view, s.place, s.groups.map(g => [g.style, g.items.map(i => [i.id, i.label, i.icon])])]);

  return {
    menu(s) {
      const root = host('pulse-menu', `position:fixed;inset:0;z-index:${Z};pointer-events:none`);
      const key = signature(s);
      if (!shown || shown.key !== key || shown.root !== root || !root.firstChild) {
        const veil = el('div', `root ${s.place}-place`);
        const box = el('div', `box ${s.place}`);
        const head = el('div');
        head.appendChild(el('h1', '', s.title));
        const sub = head.appendChild(el('div', 'sub'));
        box.appendChild(head);
        const parts = [];
        for (const group of s.groups) {
          const grid = el('div', `group ${group.style}`);
          grid.style.gridTemplateColumns = `repeat(${group.cols}, minmax(0, 1fr))`;
          for (const item of group.items) {
            const part = buildItem(item, group.style);
            parts.push(part);
            grid.appendChild(part.node);
          }
          box.appendChild(grid);
        }
        veil.appendChild(box);
        // Opening another view of an already open menu should not replay the entrance.
        if (shown && shown.root === root && root.firstChild && shown.place === s.place) box.style.animation = 'none';
        root.replaceChildren(veil);
        shown = { key, root, veil, sub, parts, place: s.place };
      }
      shown.veil.classList.toggle('dim', !!s.dim);
      if (shown.sub.textContent !== s.sub) shown.sub.textContent = s.sub;
      s.groups.flatMap(g => g.items).forEach((item, i) => paint(shown.parts[i], item, i === s.focus));
      return true;
    },
    close() { remove('pulse-menu'); shown = null; return true; },
    toast(title, text) {
      const root = host('pulse-toast', `position:fixed;right:2vw;top:2vw;z-index:${Z};pointer-events:none`);
      const box = el('div', 'toast');
      box.appendChild(el('small', '', title));
      box.appendChild(el('p', '', text));
      root.replaceChildren(box);
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => remove('pulse-toast'), Math.min(15000, 3500 + text.length * 40));
      return true;
    },
    volume(level, muted) {
      const root = host('pulse-volume', `position:fixed;left:50%;bottom:6vh;transform:translateX(-50%);z-index:${Z};pointer-events:none`);
      const box = el('div', 'toast osd');
      box.appendChild(icon(muted ? 'mute' : 'volume'));
      const track = box.appendChild(el('div', 'track'));
      track.appendChild(el('div', 'fill')).style.transform = `scaleX(${muted ? 0 : level / 100})`;
      box.appendChild(el('span', '', `${level}%`));
      root.replaceChildren(box);
      clearTimeout(volumeTimer);
      volumeTimer = setTimeout(() => remove('pulse-volume'), 1800);
      return true;
    },
    /* Edge light while the agent listens, thinks or speaks (see css/agentfx.css). */
    fx(state, size = 40) {
      fxState = state;
      clearTimeout(fxTimer);
      if (state === 'idle') {
        const existing = document.getElementById('pulse-fx');
        const aura = existing && existing.shadowRoot.getElementById('aura');
        if (aura) aura.dataset.state = 'idle';
        fxTimer = setTimeout(() => { if (fxState === 'idle') remove('pulse-fx'); }, 700);
        return true;
      }
      const root = host('pulse-fx', `position:fixed;inset:0;z-index:${Z};pointer-events:none`);
      let aura = root.getElementById('aura');
      if (!aura) {
        aura = el('div');
        aura.id = 'aura';
        aura.dataset.state = 'idle';
        for (const side of ['t', 'r', 'b', 'l']) { const edge = el('div', 'edge ' + side); edge.appendChild(el('i')); aura.appendChild(edge); }
        root.replaceChildren(aura);
        aura.getBoundingClientRect();           // let the fade-in start from "idle"
      }
      aura.style.setProperty('--t', `${size / 10.8}vmin`);   // size is pixels on a 1080p screen
      aura.dataset.state = state;
      return true;
    },
    /* The reply (or what was heard) at the bottom of the screen. */
    caption(sentences, index, ttl, heard) {
      clearTimeout(captionTimer);
      if (!sentences.length && !heard) { remove('pulse-caption'); return true; }
      const root = host('pulse-caption', `position:fixed;inset:0;z-index:${Z};pointer-events:none`);
      let box = root.getElementById('caption');
      if (!box) {
        box = el('div');
        box.id = 'caption';
        root.replaceChildren(box);
        box.getBoundingClientRect();
      }
      const plate = el('div', 'plate');
      if (sentences.length) {
        if (heard) plate.appendChild(el('small', '', `“${heard}”`));
        const p = el('p');
        sentences.forEach((s, i) => {
          const span = el('span', index < 0 || i === index ? 'now' : i < index ? 'past' : '', s + ' ');
          p.appendChild(span);
        });
        plate.appendChild(p);
      } else {
        plate.appendChild(el('p', 'heard', `“${heard}”`));
      }
      box.replaceChildren(plate);
      box.classList.add('on');
      captionTimer = setTimeout(() => { box.classList.remove('on'); setTimeout(() => remove('pulse-caption'), 450); }, Math.max(0.1, ttl) * 1000);
      return true;
    },
    cursor(x, y, clicked) {
      if (x === null) { remove('pulse-cursor'); return true; }
      const root = host('pulse-cursor', `position:fixed;left:0;top:0;z-index:${Z};pointer-events:none`);
      let dot = root.firstChild;
      if (!dot) {
        dot = root.appendChild(el('div'));
        dot.style.cssText = 'position:fixed;left:0;top:0;width:22px;height:22px;margin:-14px;border-radius:50%;border:3px solid #fff;box-shadow:0 0 0 1px #000,0 2px 8px rgba(0,0,0,.5);transition:transform 90ms linear,background-color 120ms;will-change:transform';
      }
      dot.style.background = clicked ? '#5e8bff' : 'rgba(94,139,255,.35)';
      dot.style.transform = `translate(${x}px,${y}px) scale(${clicked ? 1.4 : 1})`;
      return true;
    },
    /* Arrow-key focus movement for sites built for a mouse. Returns false to let the page have the key. */
    spatial(dir) {
      const active = document.activeElement;
      if (active && (active.tagName === 'VIDEO' || (document.fullscreenElement && document.querySelector('video')))) return false;
      const visible = n => {
        const r = n.getBoundingClientRect();
        if (r.width <= 4 || r.height <= 4) return false;
        const c = getComputedStyle(n);
        return c.visibility !== 'hidden' && c.display !== 'none' && +c.opacity > 0.05;
      };
      const all = [...document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex]:not([tabindex="-1"]),[role=button],[role=link],[onclick]')];
      const vertical = dir === 'up' || dir === 'down';
      const sign = dir === 'down' || dir === 'right' ? 1 : -1;
      const from = active && active !== document.body && visible(active) ? active.getBoundingClientRect() : null;
      let best = null, score = Infinity;
      for (const n of all) {
        if (n === active) continue;
        const r = n.getBoundingClientRect();
        // Cheap distance test first: large pages have thousands of links.
        if (r.bottom < -innerHeight || r.top > innerHeight * 2) continue;
        const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        let s;
        if (!from) {
          if (cy < 0 || cy > innerHeight || cx < 0 || cx > innerWidth) continue;
          s = cy * 2 + cx;
        } else {
          const ox = from.left + from.width / 2, oy = from.top + from.height / 2;
          const ahead = sign * (vertical ? cy - oy : cx - ox);
          if (ahead < 4) continue;
          const gap = vertical
            ? Math.max(0, r.left - from.right, from.left - r.right)
            : Math.max(0, r.top - from.bottom, from.top - r.bottom);
          s = ahead + gap * 3 + Math.abs(vertical ? cx - ox : cy - oy) * 0.3;
        }
        if (s < score && visible(n)) { score = s; best = n; }
      }
      const reach = best && Math.abs(best.getBoundingClientRect().top) < innerHeight * 1.8;
      if (best && reach) {
        document.querySelectorAll('[data-pulse-focus]').forEach(n => { n.style.outline = ''; n.removeAttribute('data-pulse-focus'); });
        best.focus({ preventScroll: true });
        best.setAttribute('data-pulse-focus', '');
        best.style.outline = '4px solid #5e8bff';
        best.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' });
      } else {
        scrollBy({ top: vertical ? sign * innerHeight * 0.6 : 0, left: vertical ? 0 : sign * innerWidth * 0.5, behavior: 'smooth' });
      }
      return true;
    },
  };
})();
