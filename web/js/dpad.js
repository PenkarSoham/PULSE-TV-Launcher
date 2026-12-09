/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Optional D-pad helper for add-ons. PULSE passes the remote's arrow keys, Enter and Escape straight to an add-on that has
   "tv_ui": true, so the page must handle them itself. A page that has no navigation of its own can add one line:

     <script src="/web/js/dpad.js"></script>

   Arrows then move focus to the nearest button, link, input or element with tabindex, Enter presses the focused element, and the first
   element is focused when the page opens (or the one marked data-autofocus). Keys that the page handles itself, and left/right inside
   a text field, are left alone. Style focus with :focus; a white outline is used when the page does not. */
(() => {
  if (window.__pulseDpad) return;
  window.__pulseDpad = true;

  const style = document.createElement('style');
  style.textContent = ':where(button,a,input,select,textarea,summary,[tabindex],[role=button]):focus-visible{outline:3px solid #fff;outline-offset:2px}';
  document.head.appendChild(style);

  const SELECTOR = 'a[href],button:not([disabled]),input:not([type=hidden]):not([disabled]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"]),[role=button]';

  /* Focusable, drawn, and not hidden behind something else (a player or a dialog sitting on top). */
  function usable(node) {
    if (!node.getClientRects().length || getComputedStyle(node).visibility === 'hidden') return false;
    const r = node.getBoundingClientRect();
    if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth) return true;   // off screen but real: reachable by scrolling
    const top = document.elementFromPoint(Math.min(innerWidth - 1, Math.max(0, r.left + r.width / 2)), Math.min(innerHeight - 1, Math.max(0, r.top + r.height / 2)));
    return !!top && (top === node || node.contains(top) || top.contains(node));
  }

  function first() {
    const wanted = document.querySelector('[data-autofocus]');
    if (wanted && usable(wanted)) return wanted;
    return [...document.querySelectorAll(SELECTOR)].filter(usable)
      .sort((a, b) => { const p = a.getBoundingClientRect(), q = b.getBoundingClientRect(); return (p.top - q.top) || (p.left - q.left); })[0] || null;
  }

  function put(node) {
    node.focus({ preventScroll: true });
    node.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' });
    return true;
  }

  function move(dir) {
    const active = document.activeElement;
    if (!active || active === document.body || active === document.documentElement) { const n = first(); return n ? put(n) : false; }
    const from = active.getBoundingClientRect();
    const vertical = dir === 'up' || dir === 'down', sign = dir === 'down' || dir === 'right' ? 1 : -1;
    const ox = from.left + from.width / 2, oy = from.top + from.height / 2;
    let best = null, score = Infinity;
    for (const node of document.querySelectorAll(SELECTOR)) {
      if (node === active) continue;
      const r = node.getBoundingClientRect();
      const ahead = sign * (vertical ? r.top + r.height / 2 - oy : r.left + r.width / 2 - ox);
      if (ahead < 4) continue;
      const gap = vertical ? Math.max(0, r.left - from.right, from.left - r.right) : Math.max(0, r.top - from.bottom, from.top - r.bottom);
      const s = ahead + gap * 3 + Math.abs(vertical ? r.left + r.width / 2 - ox : r.top + r.height / 2 - oy) * 0.3;
      if (s < score && usable(node)) { score = s; best = node; }
    }
    return best ? put(best) : false;
  }

  window.addEventListener('keydown', e => {
    if (e.defaultPrevented) return;                          // the page handled it
    const active = document.activeElement;
    const dir = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' }[e.key];
    if (dir) {
      if (active && active.tagName === 'VIDEO') return;
      const typing = active && (active.tagName === 'TEXTAREA' || (active.tagName === 'INPUT' && /^(text|search|url|email|password|number|tel)$/.test(active.type || 'text')));
      if (typing && (dir === 'left' || dir === 'right')) {
        const atEdge = dir === 'left' ? active.selectionStart === 0 : active.selectionEnd === active.value.length;
        if (!atEdge) return;                                 // moving the caret
      }
      if (move(dir)) e.preventDefault();
    } else if (e.key === 'Enter' && active && !/^(BUTTON|A|INPUT|SELECT|TEXTAREA|SUMMARY)$/.test(active.tagName)) {
      e.preventDefault();
      active.click();                                        // a div with tabindex acts like a button
    }
  });

  /* Pages draw their content after loading: pick a starting point once something is there. */
  let timer;
  const start = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const active = document.activeElement;
      if (!active || active === document.body) { const n = first(); if (n) n.focus({ preventScroll: true }); }
    }, 200);
  };
  new MutationObserver(start).observe(document.documentElement, { childList: true, subtree: true });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
