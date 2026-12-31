/* Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
   SPDX-License-Identifier: Apache-2.0 */
/* The demo add-on's TV page. It shows the hooks PULSE uses:
     ?search=<q>&catalog=<c>         open straight into a search          window.pulseOpenSearch(q, catalog)
     ?play=<id>&catalog=<c>          open straight into playback          window.pulsePlayContent(id, {catalog})
     ?play_query=<title>             search, then play the first result   window.pulsePlayContent(title, {searchFirst: true})
     Back on the remote              window.pulseOnBack() returns true when it closed something
     Controls from the phone         window.pulsePlayerControl(command, value) returns false if it cannot
   While something plays, the page reports its state to /api/now so the phone remote can show it.
   The remote's arrows, OK and Back reach this page unchanged because the manifest says "tv_ui": true. */
(() => {
  const PREFIX = location.pathname.replace(/\/+$/, '');       // /addon/<id>: the page never hard-codes its id
  const $ = s => document.querySelector(s);
  const grid = $('#grid'), player = $('#player'), video = $('#video');
  let films = [], current = null, lastReport = 0, searchTimer;

  /* What this player offers. Quality switches between real files; "Audio off" and the sample subtitle lines
     stand in for the separate tracks a full service would have. */
  const SPEEDS = [0.5, 1, 1.25, 1.5, 2];
  const AUDIOS = [{ id: 'original', label: 'Original' }, { id: 'off', label: 'Audio off' }];
  const SUBTITLES = [{ id: 'off', label: 'Off' }, { id: 'en', label: 'English (sample)' }, { id: 'hi', label: 'हिन्दी (sample)' }];
  const SAMPLE = { en: 'English sample subtitles', hi: 'हिन्दी उपशीर्षक का नमूना' };
  let quality = '720p', subtitles = 'off', tracks = null;

  function setSubtitles(id) {
    if (!tracks) {   // made once: a video element cannot drop a text track
      tracks = {};
      for (const [lang, line] of Object.entries(SAMPLE)) {
        tracks[lang] = video.addTextTrack('subtitles', lang, lang);
        for (let s = 0; s < 1200; s += 4) tracks[lang].addCue(new VTTCue(s, s + 3.5, line));
      }
    }
    subtitles = id;
    for (const [lang, track] of Object.entries(tracks)) track.mode = lang === id ? 'showing' : 'disabled';
  }

  function setQuality(id) {
    const at = video.currentTime, paused = video.paused, rate = video.playbackRate;
    quality = id;
    video.src = current.qualities[id];
    video.addEventListener('loadedmetadata', () => { video.currentTime = at; video.playbackRate = rate; if (!paused) video.play(); }, { once: true });
  }

  function tellPulse() {
    if (!current || !video.duration) return;
    fetch(`${PREFIX}/api/now`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
      id: current.id, position: video.currentTime, duration: video.duration, playing: !video.paused,
      speed: video.playbackRate, speeds: SPEEDS, audio: video.muted ? 'off' : 'original', audios: AUDIOS,
      quality, qualities: Object.keys(current.qualities), subtitles, subtitle_options: SUBTITLES }) });
  }
  const stopTelling = () => navigator.sendBeacon(`${PREFIX}/api/now/clear`);
  setInterval(tellPulse, 3000);                          // PULSE forgets a player that is silent for 15 s
  ['play', 'pause', 'seeked', 'ratechange', 'volumechange', 'loadedmetadata'].forEach(e => video.addEventListener(e, tellPulse));
  addEventListener('pagehide', stopTelling);

  window.pulsePlayerControl = (command, value) => {
    if (!current) return false;
    if (command === 'play') video.play();
    else if (command === 'pause') video.pause();
    else if (command === 'playpause') video.paused ? video.play() : video.pause();
    else if (command === 'seek') video.currentTime = Math.max(0, value);
    else if (command === 'seek_by') video.currentTime = Math.max(0, video.currentTime + value);
    else if (command === 'speed') video.playbackRate = video.defaultPlaybackRate = value;
    else if (command === 'audio') video.muted = value === 'off';
    else if (command === 'quality') setQuality(value);
    else if (command === 'subtitles') setSubtitles(value);
    else return false;
    setTimeout(tellPulse, 150);
    return true;
  };

  const getJSON = async (path, init) => (await fetch(PREFIX + path, init)).json();

  function card(film) {
    const b = document.createElement('button');
    b.className = 'card';
    b.dataset.id = film.id;
    const img = document.createElement('img');
    img.src = film.poster;
    img.alt = '';
    const label = document.createElement('span');
    label.textContent = film.resume > 5 ? `${film.title} · resume` : film.title;
    b.append(img, label);
    b.addEventListener('click', () => play(film.id));
    return b;
  }

  function show(list, heading) {
    $('#heading').textContent = heading;
    grid.replaceChildren(...list.map(card));
    $('#empty').hidden = list.length > 0;
    (grid.firstElementChild || $('#q')).focus();
  }

  async function loadAll() {
    const r = await getJSON('/api/catalog');
    films = r.results;
    $('#credit').textContent = r.attribution;
    return films;
  }

  async function search(query, catalog) {
    $('#q').value = query;
    if (!query.trim()) return show(films, 'Open Movies');
    const r = await getJSON(`/api/search?q=${encodeURIComponent(query)}${catalog ? `&catalog=${encodeURIComponent(catalog)}` : ''}`);
    const ids = new Set((r.results || []).map(x => x.id));
    show(films.filter(f => ids.has(f.id)), `Results for “${query}”`);
    return r.results || [];
  }

  async function play(id) {
    const film = films.find(f => f.id === id);
    if (!film) return false;
    current = film;
    $('#now').textContent = film.title;
    quality = film.qualities['720p'] ? '720p' : Object.keys(film.qualities)[0];
    video.src = film.qualities[quality];
    video.muted = false;
    video.defaultPlaybackRate = 1;
    setSubtitles('off');
    player.hidden = false;
    video.addEventListener('loadedmetadata', () => {
      if (film.resume > 5 && film.resume < video.duration - 10) video.currentTime = film.resume;   // resume where it was left
    }, { once: true });
    video.play().catch(() => {});
    return true;
  }

  function report(force) {
    if (!current || !video.duration) return;
    const now = Date.now();
    if (!force && now - lastReport < 10000) return;
    lastReport = now;
    current.resume = video.currentTime;
    fetch(`${PREFIX}/api/progress`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: current.id, position: Math.round(video.currentTime), duration: Math.round(video.duration) }) });
  }

  function closePlayer() {
    report(true);
    video.pause();
    video.removeAttribute('src');
    video.load();
    player.hidden = true;
    const id = current?.id;
    current = null;
    stopTelling();
    (grid.querySelector(`[data-id="${id}"]`) || grid.firstElementChild || $('#q')).focus();   // back to the film that was playing
  }

  video.addEventListener('timeupdate', () => report(false));
  video.addEventListener('pause', () => report(true));
  video.addEventListener('ended', () => { report(true); closePlayer(); });

  // In the player, OK and the arrows control the video; preventDefault() keeps the D-pad helper out of it.
  document.addEventListener('keydown', e => {
    if (player.hidden) return;
    if (e.key === 'Enter' || e.key === ' ') video.paused ? video.play() : video.pause();
    else if (e.key === 'ArrowLeft') video.currentTime = Math.max(0, video.currentTime - 10);
    else if (e.key === 'ArrowRight') video.currentTime = Math.min(video.duration || 0, video.currentTime + 10);
    else if (e.key === 'Escape') closePlayer();
    else return;
    e.preventDefault();
  }, true);

  $('#q').addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => search($('#q').value), 350); });
  $('#all').addEventListener('click', () => search(''));

  /* ---- hooks PULSE calls when the page is already open ---- */
  window.pulseOpenSearch = (query, catalog) => { if (!player.hidden) closePlayer(); search(query || '', catalog); };
  window.pulsePlayContent = async (target, options = {}) => {
    if (options.searchFirst) {
      const found = await search(target, options.catalog);
      return found.length ? play(found[0].id) : false;
    }
    return play(target);
  };
  window.pulseOnBack = () => {
    if (!player.hidden) { closePlayer(); return true; }
    if ($('#q').value) { search(''); return true; }
    return false;                    // nothing to close: PULSE goes back to Home
  };
  window.addEventListener('message', e => {   // the postMessage form of the same hooks
    if (e.data?.type === 'pulse:search') window.pulseOpenSearch(e.data.query, e.data.catalog);
    if (e.data?.type === 'pulse:play') window.pulsePlayContent(e.data.id, e.data);
  });

  /* ---- first screen: honour the address PULSE opened ---- */
  (async () => {
    await loadAll();
    const p = new URLSearchParams(location.search);
    if (p.get('play')) { show(films, 'Open Movies'); play(p.get('play')); }
    else if (p.get('play_query')) window.pulsePlayContent(p.get('play_query'), { searchFirst: true, catalog: p.get('catalog') });
    else if (p.get('search')) search(p.get('search'), p.get('catalog'));
    else show(films, 'Open Movies');
  })();
})();
