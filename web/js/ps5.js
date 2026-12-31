/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Console-style visuals: the moving background, popups and confetti. Colours come from the logo. */

const P5 = { accent: '#5e8bff', white: '#f2f3f5', soft: '#9ab4ff', cyan: '#6accdc', peach: '#d3807a', dim: '#9298a6' };

/* Slow light waves and floating specks on a canvas. Returns a function that stops it. Drawn at half size and 30 fps: the Pi has to do other work too. */
function ps5Backdrop(canvas) {
  const ctx = canvas.getContext('2d');
  let w = 0, hgt = 0, raf = 0, last = 0, alive = true;
  const fit = () => { w = canvas.width = Math.max(320, Math.round(canvas.clientWidth / 2)); hgt = canvas.height = Math.max(180, Math.round(canvas.clientHeight / 2)); };
  fit();
  const specks = Array.from({ length: 48 }, () => ({ x: Math.random(), y: Math.random(), r: .6 + Math.random() * 1.6, v: .008 + Math.random() * .02, p: Math.random() * 6.28 }));
  const waves = [
    { y: .62, a: .07, k: 1.6, s: .16, c: '94,139,255', al: .10 },
    { y: .70, a: .09, k: 1.1, s: -.11, c: '94,139,255', al: .07 },
    { y: .78, a: .06, k: 2.3, s: .09, c: '94,139,255', al: .045 },
  ];
  const draw = now => {
    if (!alive) return;
    raf = requestAnimationFrame(draw);
    if (now - last < 33) return;
    const dt = Math.min(.1, (now - last) / 1000); last = now;
    const t = now / 1000;
    if (canvas.clientWidth / 2 > w * 1.3 || canvas.clientWidth / 2 < w * .7) fit();
    ctx.clearRect(0, 0, w, hgt);
    ctx.globalCompositeOperation = 'lighter';
    for (const wave of waves) {
      const g = ctx.createLinearGradient(0, hgt * (wave.y - .15), 0, hgt);
      g.addColorStop(0, `rgba(${wave.c},0)`); g.addColorStop(.35, `rgba(${wave.c},${wave.al})`); g.addColorStop(1, `rgba(${wave.c},0)`);
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.moveTo(0, hgt);
      for (let x = 0; x <= w; x += 8) ctx.lineTo(x, hgt * (wave.y + wave.a * Math.sin(x / w * wave.k * 6.28 + t * wave.s * 6.28) + wave.a * .5 * Math.sin(x / w * 9 - t * .4)));
      ctx.lineTo(w, hgt);
      ctx.closePath();
      ctx.fill();
    }
    for (const s of specks) {
      s.y -= s.v * dt; if (s.y < -.02) { s.y = 1.02; s.x = Math.random(); }
      ctx.fillStyle = `rgba(242,243,245,${.25 + .35 * Math.sin(t * 1.3 + s.p)})`;
      ctx.beginPath(); ctx.arc(s.x * w, s.y * hgt, s.r, 0, 6.28); ctx.fill();
    }
  };
  raf = requestAnimationFrame(draw);
  return () => { alive = false; cancelAnimationFrame(raf); };
}

/* Confetti from both lower corners, then a short shower. Removes itself. */
function confetti(ms = 6500) {
  if (document.getElementById('confetti')) return;
  const canvas = h('canvas', { id: 'confetti' });
  document.body.append(canvas);
  const ctx = canvas.getContext('2d');
  const w = canvas.width = innerWidth, hgt = canvas.height = innerHeight;
  const colors = Object.values(P5);
  const bit = (x, y, angle, speed) => ({ x, y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed, w: 8 + Math.random() * 10, h: 5 + Math.random() * 7,
    rot: Math.random() * 6.28, vr: (Math.random() - .5) * .35, color: colors[(Math.random() * colors.length) | 0], sway: Math.random() * 6.28 });
  const bits = [];
  for (let i = 0; i < 90; i++) {
    bits.push(bit(0, hgt, -1.05 - Math.random() * .75, 18 + Math.random() * 20));
    bits.push(bit(w, hgt, -2.1 + Math.random() * .75, 18 + Math.random() * 20));
  }
  const start = performance.now();
  let shower = 0;
  const frame = now => {
    const elapsed = now - start;
    if (elapsed > ms) return canvas.remove();
    if (elapsed < ms - 2500 && elapsed > 700 && shower++ % 3 === 0) for (let i = 0; i < 3; i++) bits.push(bit(Math.random() * w, -20, 1.57, 2 + Math.random() * 3));
    ctx.clearRect(0, 0, w, hgt);
    const fade = elapsed > ms - 1200 ? (ms - elapsed) / 1200 : 1;
    ctx.globalAlpha = Math.max(0, fade);
    for (const b of bits) {
      b.vy += .38; b.vx *= .985; b.vy *= .985; b.sway += .08;
      b.x += b.vx + Math.sin(b.sway) * .8; b.y += b.vy; b.rot += b.vr;
      ctx.save(); ctx.translate(b.x, b.y); ctx.rotate(b.rot); ctx.scale(1, Math.cos(b.sway));
      ctx.fillStyle = b.color; ctx.fillRect(-b.w / 2, -b.h / 2, b.w, b.h); ctx.restore();
    }
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

/* A console-style message card. options: kicker, title, text, warn, buttons [{label, primary, run}], party (confetti), wide.
   Every button closes the card first, then runs. Returns the layer. */
function ps5Popup({ kicker, title, text, warn, buttons, party, wide }) {
  const layer = ui.open(h('div', { class: `p-card ${wide ? 'wide' : ''}` },
    h('div', { class: 'p-logo small' }),
    kicker ? h('div', { class: 'p-kicker' }, kicker) : null,
    h('h1', {}, title),
    text ? h('p', {}, text) : null,
    warn ? h('p', { class: 'p-warn' }, warn) : null,
    h('div', { class: 'p-buttons' }, (buttons || [{ label: t('done'), primary: true }]).map((b, i) =>
      focusable({ class: 'p-pill', 'data-autofocus': b.primary || i === 0 ? true : null, onclick: () => { ui.close(layer); b.run?.(); } }, b.label)))), { cls: 'p-pop' });
  if (party) confetti();
  return layer;
}


/* The start-up animation, on one small canvas so the Pi can keep up. Time based: a slow frame skips ahead and never slows the story.
     0.0-0.8 s  pure black
     0.8-2.1 s  a light runs round the logo's edges and draws them, a backlight blooms behind it
     1.9-2.6 s  the logo's faces fill in, then a flare sweeps across it
     hold       the backlight breathes until PULSE is ready; then open() flies the camera through the logo until it has left the
                screen. The stage stays black; the caller fades Home in afterwards (see revealHome).
   Returns { open() -> Promise that resolves when the animation is over }. */
const BOOT_SCIFI = false;   // true adds a HUD: scan line, reticle, boot log, glitch, lens streak and warp streaks
function bootIntro(canvas) {
  const W = canvas.width = Math.min(1920, innerWidth), H = canvas.height = Math.max(180, Math.round(W * innerHeight / innerWidth));
  const ctx = canvas.getContext('2d');
  // The logo is static/pulse/mark.png drawn into a 100 x 100 space. OUT follows the middle of its rim, INN is its triangular opening.
  const OUT = [[16, 11], [16, 89], [83, 50]], INN = [[30.9, 29.5], [30.9, 70.3], [65.6, 50]];
  const HOLE = [42.5, 50];                                             // the centre of the opening: the camera flies through here
  const u0 = H * .36 / 100, MID = [50, 50];
  const logo = new Image(); logo.src = '/static/pulse/mark-hd.png';
  if (document.fonts) document.fonts.load("600 40px Inter");
  const flareCanvas = document.createElement('canvas'); flareCanvas.width = flareCanvas.height = 256;
  const RS = 512, revealCanvas = Object.assign(document.createElement('canvas'), { width: RS, height: RS }), rv = revealCanvas.getContext('2d');
  const clamp = (x, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, x));
  const easeOut = x => 1 - Math.pow(1 - x, 3), easeInOut = x => x < .5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
  const T = BOOT_SCIFI ? { scan: .45, trace: .9, traceLen: 1.3, fill: 1.95, flare: 2.5, ready: 3.3, openLen: 1.15 }
    : { scan: .45, trace: .8, traceLen: 1.3, fill: 1.9, flare: 2.4, ready: 2.9, openLen: 1.15 };
  let openAt = null, wanted = false, finish, raf = 0, started = 0, painted = false;
  const S = H / 720, MONO = `${Math.round(13 * S)}px ui-monospace, "DejaVu Sans Mono", monospace`;
  const LOG = [[1.0, 'INIT DISPLAY ............ OK'], [1.4, 'LINK REMOTE ............. OK'], [1.8, 'LOAD MODULES ............ OK'], [2.2, 'SYNC LIBRARY ............ OK'], [2.7, 'PULSE CORE ONLINE']];
  const dots = Array.from({ length: 46 }, () => ({ a: Math.random() * 6.283, r: .55 + Math.random() * .5, d: Math.random() * .9, v: .7 + Math.random() * .6 }));
  const streaks = Array.from({ length: 90 }, () => ({ a: Math.random() * 6.283, r0: .02 + Math.random() * .12, len: .2 + Math.random() * .6, w: .6 + Math.random() * 1.6, c: Math.random() < .35 ? '255,255,255' : '106,204,220' }));
  const lines = (() => { const c = document.createElement('canvas'); c.width = 4; c.height = 3; const x = c.getContext('2d'); x.fillStyle = 'rgba(0,0,0,.22)'; x.fillRect(0, 2, 4, 1); return ctx.createPattern(c, 'repeat'); })();
  const done = new Promise(r => { finish = r; });

  /* the part of a closed polygon's outline from its start to `frac` of its length, and where the end is */
  const partial = (pts, frac) => {
    const closed = [...pts, pts[0]];
    const lens = closed.slice(1).map((p, i) => Math.hypot(p[0] - closed[i][0], p[1] - closed[i][1]));
    let left = frac * lens.reduce((a, b) => a + b, 0);
    const out = [closed[0]];
    for (let i = 0; i < lens.length && left > 0; i++) {
      const k = Math.min(1, left / lens[i]);
      out.push([closed[i][0] + (closed[i + 1][0] - closed[i][0]) * k, closed[i][1] + (closed[i + 1][1] - closed[i][1]) * k]);
      left -= lens[i];
    }
    return out;
  };
  const poly = (pts, close) => { ctx.beginPath(); pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); if (close) ctx.closePath(); };

  const frame = now => {
    raf = requestAnimationFrame(frame);
    if (!started) started = now;
    const t = (now - started) / 1000;
    const opening = openAt !== null;
    const o = opening ? clamp((t - openAt) / T.openLen) : 0, e = o * o * o;
    // the camera flies toward the middle of the logo and the middle of the screen slides onto the inner triangle
    const u = u0 * (1 + e * 42) * (1 + (opening ? 0 : .03 * easeInOut(clamp((t - T.flare) / 1.2))));
    const ax = MID[0] + (HOLE[0] - MID[0]) * Math.min(1, e * 3), ay = MID[1];
    const lift = H * .05 * (1 - clamp(e * 4));                            // the logo sits a little high to leave room for the name
    const tx = W / 2 - ax * u, ty = H / 2 - ay * u - lift;
    const screen = ([x, y]) => [x * u + tx, y * u + ty];

    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, W, H);
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, W, H);       // always black: the logo flies off the screen and Home fades in afterwards
    if (!painted) { painted = true; $('#boot').style.background = 'transparent'; }   // the canvas now provides the black

    const fade = opening ? 1 - clamp((o - .72) / .28) : 1;       // the last of the logo dissolves as it leaves the screen
    const p = easeInOut(clamp((t - T.trace) / T.traceLen));
    const fillA = easeOut(clamp((t - T.fill) / .7));
    // backlight
    const pulse = t > T.ready ? .5 + .5 * Math.sin((t - T.ready) * 3.2) : 1;
    const glowA = (easeOut(clamp((t - T.trace - .2) / 1.6)) * (.5 + .22 * pulse)) * (opening ? 1 - clamp(o / .5) : 1);
    if (glowA > .001) {
      const cx = W / 2 - (ax - MID[0]) * u, cy = H / 2, r = H * .46;
      const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, r);
      g.addColorStop(0, `rgba(88,162,220,${.55 * glowA})`); g.addColorStop(.45, `rgba(67,108,178,${.28 * glowA})`); g.addColorStop(1, 'rgba(67,108,178,0)');
      ctx.globalCompositeOperation = 'lighter'; ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.globalCompositeOperation = 'source-over';
    }
    // ---- HUD: scan line, reticle, brackets, boot log (screen space) ----
    const hud = opening ? 1 - clamp(o / .22) : 1;
    if (BOOT_SCIFI && hud > 0) {
      ctx.globalAlpha = hud;
      const cx = W / 2, cy = H / 2, line = Math.max(1, S);
      const sc = easeOut(clamp((t - T.scan) / .55));                      // the scan line ignites from the centre
      if (sc > 0) {
        const g = ctx.createLinearGradient(cx - W * .5 * sc, 0, cx + W * .5 * sc, 0);
        g.addColorStop(0, 'rgba(106,204,220,0)'); g.addColorStop(.5, `rgba(180,235,255,${.9 * (1 - .65 * clamp((t - T.scan - .4) / .8))})`); g.addColorStop(1, 'rgba(106,204,220,0)');
        ctx.globalCompositeOperation = 'lighter'; ctx.fillStyle = g; ctx.fillRect(cx - W * .5 * sc, cy - line, W * sc, line * 2); ctx.globalCompositeOperation = 'source-over';
      }
      const ra = easeOut(clamp((t - 1.0) / .8));                           // reticle: dashed arcs and ticks turning against each other
      if (ra > 0) {
        ctx.lineWidth = line; ctx.strokeStyle = `rgba(106,204,220,${.55 * ra})`;
        const r1 = H * .27, r2 = H * .305;
        ctx.setLineDash([r1 * .5, r1 * .22, r1 * .12, r1 * .22]); ctx.lineDashOffset = -t * 60 * S;
        ctx.beginPath(); ctx.arc(cx, cy, r1, 0, 6.2832); ctx.stroke();
        ctx.setLineDash([]);
        ctx.strokeStyle = `rgba(88,162,220,${.5 * ra})`;
        for (let i = 0; i < 72; i++) {
          const a = i / 72 * 6.2832 - t * .35, len = i % 6 === 0 ? 14 * S : 6 * S;
          ctx.beginPath(); ctx.moveTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2); ctx.lineTo(cx + Math.cos(a) * (r2 + len), cy + Math.sin(a) * (r2 + len)); ctx.stroke();
        }
        const sweep = t * 1.6;                                              // a radar sweep
        const sg = ctx.createConicGradient ? ctx.createConicGradient(sweep, cx, cy) : null;
        if (sg) { sg.addColorStop(0, `rgba(106,204,220,${.22 * ra})`); sg.addColorStop(.12, 'rgba(106,204,220,0)'); sg.addColorStop(1, 'rgba(106,204,220,0)'); ctx.fillStyle = sg; ctx.beginPath(); ctx.arc(cx, cy, r1, 0, 6.2832); ctx.fill(); }
      }
      const ba = easeOut(clamp((t - 1.3) / .6)), m = W * .07, arm = 38 * S;   // corner brackets
      if (ba > 0) {
        ctx.strokeStyle = `rgba(137,213,235,${.75 * ba})`; ctx.lineWidth = 2 * S;
        for (const [x, y, dx, dy] of [[m, m, 1, 1], [W - m, m, -1, 1], [m, H - m, 1, -1], [W - m, H - m, -1, -1]]) {
          ctx.beginPath(); ctx.moveTo(x, y + dy * arm); ctx.lineTo(x, y); ctx.lineTo(x + dx * arm, y); ctx.stroke();
        }
        ctx.font = MONO; ctx.textBaseline = 'alphabetic'; ctx.fillStyle = `rgba(137,213,235,${.8 * ba})`;
        ctx.textAlign = 'left'; ctx.fillText('PULSE // OS', m + 10 * S, m + 22 * S);
        ctx.textAlign = 'right'; ctx.fillText(`${String(Math.round(clamp((t - 1) / 2.2) * 100)).padStart(3, '0')}%`, W - m - 10 * S, H - m - 10 * S);
        ctx.textAlign = 'left';
        LOG.forEach(([at, text], i) => {                                    // the boot log types itself, one line after another
          if (t < at) return;
          const chars = Math.min(text.length, Math.floor((t - at) * 46)), last = i === LOG.length - 1;
          ctx.fillStyle = last ? `rgba(255,255,255,${.95 * ba})` : `rgba(137,213,235,${.7 * ba})`;
          ctx.fillText(`> ${text.slice(0, chars)}${chars < text.length && Math.floor(t * 10) % 2 ? '_' : ''}`, m + 10 * S, H - m - (LOG.length - i) * 20 * S + 6 * S);
        });
      }
      // data converging on the logo
      ctx.globalCompositeOperation = 'lighter';
      for (const d of dots) {
        const k = clamp((t - T.trace * .7 - d.d) * d.v / 1.6);
        if (k <= 0 || k >= 1) continue;
        const r = H * (d.r * (1 - easeInOut(k)) + .02), a = d.a + k * .6;
        ctx.fillStyle = `rgba(160,225,245,${.8 * Math.sin(k * 3.14159)})`;
        ctx.fillRect(cx + Math.cos(a) * r * 1.6, cy + Math.sin(a) * r, 2 * S, 2 * S);
      }
      ctx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = 1;
    }
    // the name, letter by letter, with the flare gliding across it
    const wa = opening ? 1 - clamp(o / .12) : 1;
    if (wa > 0 && t > T.fill - .3) {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      const size = H * .07, gap = size * .4, word = 'PULSE';
      ctx.font = `600 ${size}px Inter, "Helvetica Neue", Arial, sans-serif`; ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
      const widths = [...word].map(ch => ctx.measureText(ch).width), total = widths.reduce((a, b) => a + b, 0) + gap * (word.length - 1);
      let x = W / 2 - total / 2; const y = H / 2 + H * .275 - lift;
      const sweepX = W / 2 - total / 2 - size + (total + size * 2) * easeInOut(clamp((t - T.flare - .15) / .9));
      [...word].forEach((ch, i) => {
        const k = easeOut(clamp((t - (T.fill - .3) - i * .11) / .55));
        if (k > 0) {
          const lit = Math.max(0, 1 - Math.abs(sweepX - (x + widths[i] / 2)) / (size * 1.1));
          ctx.globalAlpha = wa * k;
          ctx.fillStyle = `rgb(${Math.round(222 + 33 * lit)},${Math.round(236 + 19 * lit)},255)`;
          ctx.save(); ctx.shadowColor = `rgba(120,200,255,${.35 + .6 * lit})`; ctx.shadowBlur = size * (.22 + .5 * lit);
          ctx.fillText(ch, x, y + (1 - k) * size * .3); ctx.restore();
        }
        x += widths[i] + gap;
      });
      ctx.globalAlpha = 1;
    }
    ctx.setTransform(u, 0, 0, u, tx, ty);
    ctx.lineJoin = ctx.lineCap = 'round';
    ctx.globalAlpha = fade;
    // the edges, drawn by a travelling light; the logo glitches as it locks in
    const glitch = !BOOT_SCIFI ? 0 : (t > 1.95 && t < 2.08) || (t > 2.5 && t < 2.56) ? (Math.random() - .5) * 3.4 : 0;
    if (glitch && !opening) {
      ctx.globalCompositeOperation = 'lighter'; ctx.lineWidth = 5.5;
      for (const [c, d] of [['rgba(255,60,90,.75)', glitch], ['rgba(0,229,255,.75)', -glitch]]) { ctx.strokeStyle = c; ctx.save(); ctx.translate(d, 0); poly(OUT, true); ctx.stroke(); ctx.restore(); }
      ctx.globalCompositeOperation = 'source-over';
    }
    // The logo is revealed by a light that sweeps around it, like a radar line: behind the line the logo is lit, on the line it burns white.
    if (p > 0 && logo.complete && logo.naturalWidth) {
      const a0 = -Math.PI / 2, ang = a0 + p * 6.2832, cxl = HOLE[0] / 100 * RS, cyl = HOLE[1] / 100 * RS;
      const layer = (alpha, tint) => {
        rv.globalCompositeOperation = 'source-over'; rv.clearRect(0, 0, RS, RS);
        rv.drawImage(logo, 0, 0, RS, RS);
        if (tint) { rv.globalCompositeOperation = 'source-in'; rv.fillStyle = tint; rv.fillRect(0, 0, RS, RS); }
        rv.globalCompositeOperation = 'destination-in';
        const g = rv.createConicGradient(a0, cxl, cyl), f = Math.min(.9999, p), soft = .035;
        if (alpha === 'behind') { g.addColorStop(0, 'rgba(0,0,0,1)'); g.addColorStop(Math.max(0, f - soft), 'rgba(0,0,0,1)'); g.addColorStop(f, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,0)'); }
        else { g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(Math.max(0, f - .09), 'rgba(0,0,0,0)'); g.addColorStop(f, 'rgba(0,0,0,1)'); g.addColorStop(Math.min(1, f + .004), 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,0)'); }
        rv.fillStyle = g; rv.fillRect(0, 0, RS, RS);
      };
      if (p >= 1) ctx.drawImage(logo, 0, 0, 100, 100);
      else { layer('behind'); ctx.globalAlpha = fade * (.28 + .72 * easeOut(p)); ctx.drawImage(revealCanvas, 0, 0, 100, 100); }       // the lit part
      if (p < 1) { layer('front', '#dff6ff'); ctx.globalAlpha = fade * .95; ctx.globalCompositeOperation = 'lighter'; ctx.drawImage(revealCanvas, 0, 0, 100, 100); ctx.globalCompositeOperation = 'source-over'; }
      ctx.globalAlpha = fade;
    }
    // a flare crossing the finished logo (painted through the logo's own shape, on a small scratch canvas)
    const q = (t - T.flare) / .9;
    if (q > 0 && q < 1 && !opening && logo.complete && logo.naturalWidth) {
      const f = flareCanvas.getContext('2d'), x = (-.2 + 1.4 * easeInOut(q)) * 256;
      f.globalCompositeOperation = 'source-over'; f.clearRect(0, 0, 256, 256);
      const g = f.createLinearGradient(x - 40, 0, x + 40, 100);
      g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(.5, 'rgba(255,255,255,.7)'); g.addColorStop(1, 'rgba(255,255,255,0)');
      f.fillStyle = g; f.fillRect(0, 0, 256, 256);
      f.globalCompositeOperation = 'destination-in'; f.drawImage(logo, 0, 0, 256, 256);
      ctx.globalCompositeOperation = 'lighter'; ctx.drawImage(flareCanvas, 0, 0, 100, 100); ctx.globalCompositeOperation = 'source-over';
    }
    // anamorphic lens streak through the logo as the flare crosses it
    const fq = clamp((t - T.flare) / .9);
    if (BOOT_SCIFI && fq > 0 && fq < 1 && !opening) {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      const a = Math.sin(fq * 3.14159), g = ctx.createLinearGradient(0, 0, W, 0);
      g.addColorStop(0, 'rgba(106,204,220,0)'); g.addColorStop(.5, `rgba(200,240,255,${.85 * a})`); g.addColorStop(1, 'rgba(106,204,220,0)');
      ctx.globalCompositeOperation = 'lighter'; ctx.fillStyle = g; ctx.fillRect(0, H / 2 - 1.5 * S, W, 3 * S);
      const gl = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, H * .22);
      gl.addColorStop(0, `rgba(255,255,255,${.35 * a})`); gl.addColorStop(1, 'rgba(255,255,255,0)'); ctx.fillStyle = gl; ctx.fillRect(0, 0, W, H);
      ctx.globalCompositeOperation = 'source-over';
    }
    // warp streaks fly past while the camera enters the logo
    if (BOOT_SCIFI && opening && o < .92) {
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'lighter';
      const k = easeInOut(clamp(o * 1.15)), cx = W / 2, cy = H / 2, fadeS = 1 - clamp((o - .6) / .32);
      for (const sk of streaks) {
        const r0 = H * (sk.r0 + k * k * .9), r1 = r0 + H * sk.len * k * .55;
        ctx.strokeStyle = `rgba(${sk.c},${.55 * fadeS * k})`; ctx.lineWidth = sk.w * S;
        ctx.beginPath(); ctx.moveTo(cx + Math.cos(sk.a) * r0, cy + Math.sin(sk.a) * r0); ctx.lineTo(cx + Math.cos(sk.a) * r1, cy + Math.sin(sk.a) * r1); ctx.stroke();
      }
      ctx.globalCompositeOperation = 'source-over';
    }
    // scan lines over the black stage, gone as soon as Home shows
    if (BOOT_SCIFI && (!opening || o < .3)) { ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = opening ? 1 - o / .3 : 1; ctx.fillStyle = lines; ctx.fillRect(0, 0, W, H); ctx.globalAlpha = 1; }
    if (!opening && wanted && t >= T.ready) openAt = t;
    if (opening && o >= 1) { cancelAnimationFrame(raf); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H); finish(); }
  };
  raf = requestAnimationFrame(frame);
  return { open() { wanted = true; return done; } };
}


/* After the logo has flown off the screen: a short black beat, then Home fades in with a soft blue bloom while its parts rise into place. */
function revealHome(boot) {
  const wash = h('div', { id: 'wash' });
  document.body.append(wash);
  setTimeout(() => {
    document.body.classList.add('home-in');
    boot.classList.add('reveal');
    setTimeout(() => { boot.remove(); wash.remove(); document.body.classList.remove('home-in'); }, 2200);
  }, 350);
}
