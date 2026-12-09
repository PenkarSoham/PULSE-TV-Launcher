/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* Ambient mode backgrounds: slowly drifting colour (aurora), the built-in scenes and the user's pictures,
   cross-fading every few seconds. Every slide moves with transform and opacity only, which the Pi's
   graphics chip can do without redrawing anything. */
const ambientBg = (() => {
  const PALETTES = [   // the colours follow the time of day
    { from: 0, base: '#04060e', colors: ['#2b5fff', '#6a3dff', '#0fb5ae'] },    // night
    { from: 5, base: '#1a1530', colors: ['#ff9a8b', '#ffcf6b', '#6b8bff'] },    // dawn
    { from: 8, base: '#0a2342', colors: ['#4facfe', '#2de2b8', '#b4ec51'] },    // day
    { from: 16, base: '#2a1233', colors: ['#ff7e5f', '#feb47b', '#c471ed'] },   // golden hour
    { from: 19, base: '#110a2c', colors: ['#7b5cff', '#ff5fa2', '#2cd5c4'] },   // dusk
    { from: 22, base: '#04060e', colors: ['#2b5fff', '#6a3dff', '#0fb5ae'] },   // night
  ];
  const make = (tag, cls) => { const n = document.createElement(tag); if (cls) n.className = cls; return n; };
  const pick = list => list[Math.floor(Math.random() * list.length)];
  const palette = () => { const hour = new Date().getHours(); return PALETTES.filter(p => p.from <= hour).pop(); };

  let stage, timer, sources = { images: [], scenes: [] }, count = 0, running = false;

  function aurora() {
    const p = palette(), slide = make('div', 'amb-slide');
    slide.style.background = `radial-gradient(ellipse at 50% 125%, ${p.colors[2]}40, transparent 62%), linear-gradient(165deg, ${p.base}, #000 125%)`;
    p.colors.forEach((color, i) => {
      const blob = make('div', `amb-blob b${i + 1}`);
      blob.style.background = `radial-gradient(circle, ${color}d0 0%, ${color}00 62%)`;
      blob.style.left = `${Math.round(Math.random() * 60 - 15)}vw`;
      blob.style.top = `${Math.round(Math.random() * 50 - 20)}vh`;
      slide.appendChild(blob);
    });
    return slide;
  }

  function picture(url, seconds) {
    const slide = make('div', 'amb-slide'), img = make('div', 'amb-img');
    img.style.backgroundImage = bg(url);
    img.style.animation = `amb-kb${count % 4} ${seconds + 5}s ease-in-out forwards`;
    slide.appendChild(img);
    return slide;
  }

  /* The next kind of background. "Dynamic" alternates aurora, a scene and one of the user's pictures. */
  function kind() {
    const style = P.settings.ambient?.style || 'dynamic', hasPictures = sources.images.length > 0;
    if (style === 'aurora') return 'aurora';
    if (style === 'scenes') return 'scene';
    if (style === 'wallpapers') return hasPictures ? 'image' : 'scene';
    return ['aurora', 'scene', hasPictures ? 'image' : 'aurora'][count % 3];
  }

  function show(slide) {
    const old = [...stage.children];
    stage.appendChild(slide);
    slide.getBoundingClientRect();                 // let the fade start from transparent
    slide.classList.add('on');
    old.forEach(o => { o.classList.remove('on'); setTimeout(() => o.remove(), 3200); });
  }

  function next() {
    if (!running) return;
    const seconds = P.settings.ambient?.interval || 20, what = kind();
    count++;
    if (what === 'aurora') return show(aurora());
    const url = what === 'image' ? pick(sources.images) : `/web/scenes/${pick(sources.scenes.length ? sources.scenes : ['night'])}.svg`;
    const loader = new Image();
    loader.onload = () => running && show(picture(url, seconds));
    loader.onerror = () => running && show(aurora());   // a missing picture must never leave a black screen
    loader.src = src(url);
  }

  return {
    async start(host) {
      stage = host;
      running = true;
      count = Math.floor(Math.random() * 3);
      const r = await api('/api/ambient/sources', { quiet: true });
      if (r.ok) sources = { images: r.images, scenes: r.scenes };
      if (!running) return;
      next();
      timer = setInterval(next, Math.max(5, P.settings.ambient?.interval || 20) * 1000);
    },
    stop() {
      running = false;
      clearInterval(timer);
      stage?.replaceChildren();
    },
  };
})();
