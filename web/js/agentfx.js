/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* PULSE Agent feedback on the launcher: edge light while listening, thinking and speaking, and the reply
   caption. Over other apps the same thing is drawn by overlay.js; both use css/agentfx.css. */
const agentFx = (() => {
  const make = (tag, cls) => { const n = document.createElement(tag); if (cls) n.className = cls; return n; };
  const aura = make('div');
  aura.id = 'aura';
  aura.dataset.state = 'idle';
  aura.setAttribute('aria-hidden', 'true');
  for (const side of ['t', 'r', 'b', 'l']) { const edge = make('div', 'edge ' + side); edge.appendChild(make('i')); aura.appendChild(edge); }
  const caption = make('div');
  caption.id = 'caption';
  caption.setAttribute('aria-live', 'polite');
  document.body.append(aura, caption);

  let current = 'idle', hideTimer;
  const effectsOn = () => P.settings?.agent?.effects !== false;

  return {
    /* True while something is happening, so that the launcher polls for events faster. */
    get busy() { return current !== 'idle' || caption.classList.contains('on'); },
    state(state) {
      current = state;
      aura.style.setProperty('--t', `${(P.settings?.agent?.effect_size || 40) / 10.8}vmin`);
      aura.dataset.state = effectsOn() ? state : 'idle';
    },
    caption({ sentences = [], index = -1, ttl = 6, heard = '' }) {
      clearTimeout(hideTimer);
      if (!sentences.length && !heard) { caption.classList.remove('on'); return; }
      const plate = make('div', 'plate');
      if (sentences.length) {
        if (heard) { const small = make('small'); small.textContent = `“${heard}”`; plate.appendChild(small); }
        const p = make('p');
        sentences.forEach((text, i) => {
          const span = make('span', index < 0 || i === index ? 'now' : i < index ? 'past' : '');
          span.textContent = text + ' ';
          p.appendChild(span);
        });
        plate.appendChild(p);
      } else {
        const p = make('p', 'heard');
        p.textContent = `“${heard}”`;
        plate.appendChild(p);
      }
      caption.replaceChildren(plate);
      caption.setAttribute('dir', 'auto');
      caption.classList.add('on');
      hideTimer = setTimeout(() => caption.classList.remove('on'), Math.max(0.1, ttl) * 1000);
    },
  };
})();
