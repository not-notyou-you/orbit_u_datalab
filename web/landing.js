// web/landing.js — behaviour for the Home page (web/index.html).
//   1. i18n: English lives in the markup, Indonesian in ID below.
//   2. API health dot + live platform stats.
//   3. Orbit globe: real TLEs (GET /api/orbits, falling back to a bundled file),
//      propagated in the browser with SGP4 (satellite.js).
//   4. Pipeline scroll story + reveal-on-scroll.
(() => {
  'use strict';

  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];

  // ------------------------------------------------------------------ i18n
  const ID = {
    'skip': 'Lewati ke konten',
    'nav.home': 'Beranda', 'nav.create': 'Buat Dataset', 'nav.catalog': 'Katalog Dataset',
    'nav.live': 'Pemantauan Live', 'nav.models': 'Model', 'nav.open': 'Buka aplikasi',
    'status.connecting': 'Menghubungkan...',
    'hero.title': 'Lihat setiap banjir.<br><span>Dari tiga orbit.</span>',
    'hero.lead': 'Radar Sentinel-1, optik MODIS, dan curah hujan GPM yang sudah dibersihkan dan diselaraskan pada satu grid. Satu file per tanggal, lengkap dengan asal-usul setiap pikselnya.',
    'cta.create': 'Buat dataset', 'cta.how': 'Lihat cara kerjanya', 'cta.catalog': 'Jelajahi katalog',
    'globe.live': 'Posisi live', 'globe.aria': 'Globe 3D yang menampilkan orbit langsung satelit Sentinel-1, Terra, Aqua, dan GPM',
    'stats.datasets': 'Dataset dibuat', 'stats.scenes': 'Scene Sentinel-1 diproses',
    'stats.volume': 'Data dikelola', 'stats.areas': 'Area dipantau live',
    'src.title': 'Tiap sensor menutupi kekurangan yang lain',
    'src.lead': 'Radar menembus awan, optik melihat air permukaan dan vegetasi, curah hujan menjelaskan penyebabnya. Bersama-sama, ketiganya menggambarkan banjir lebih lengkap daripada satu sensor saja.',
    'src.s1.kind': 'Radar', 'src.modis.kind': 'Optik', 'src.gpm.kind': 'Curah hujan',
    'src.s1.desc': 'SAR C-band yang menembus awan dan bekerja di malam hari, sinyal paling andal untuk genangan air terbuka.',
    'src.modis.desc': 'Reflektansi permukaan Terra dan Aqua untuk NDWI dan NDVI, plus produk banjir harian NASA, dengan awan di-mask per piksel.',
    'src.gpm.desc': 'Curah hujan satelit yang diakumulasi dalam jendela 24 jam, 72 jam, dan 7 hari: variabel pemicu untuk model banjir.',
    'sample.tag': 'Contoh output',
    'sample.where': '28 Februari 2025 · Tangerang–Jakarta–Bekasi, ±72 × 55 km (5,85–6,35°LS, 106,37–107,02°BT) · area dan tanggal yang sama untuk ketiganya',
    'sample.s1': 'Backscatter VV · air dibiarkan bening', 'sample.modis': 'Amber = banjir · arsiran = awan', 'sample.class': 'kelas banjir',
    'sample.gpm': 'Curah hujan harian · dari sel 0,1°',
    'sample.s1.alt': 'Radar VV Sentinel-1 di Tangerang–Jakarta–Bekasi pada 28 Februari 2025, di atas peta dasar',
    'sample.modis.alt': 'Kelas banjir MODIS di Tangerang–Jakarta–Bekasi pada 28 Februari 2025, awan diarsir, di atas peta dasar',
    'sample.gpm.alt': 'Curah hujan harian GPM IMERG di Tangerang–Jakarta–Bekasi pada 28 Februari 2025, 0 sampai 23,1 mm, di atas peta dasar',
    'modal.opacity': 'Overlay',
    'src.more': 'Detail', 'modal.close': 'Tutup',
    'spec.res': 'Resolusi', 'spec.revisit': 'Revisit', 'spec.by': 'Operator',
    'src.s1.revisit': '~6–12 hari', 'src.daily': 'Harian', 'src.halfhour': '30 menit',
    'pipe.title': 'Dari unduhan mentah menjadi satu file per tanggal',
    'step1.k': 'Unduh', 'step2.k': 'Bersihkan', 'step3.k': 'Periksa', 'step4.k': 'Gabung', 'step5.k': 'Kirim',
    'step1.t': 'Ambil semua sumber untuk area dan tanggal Anda',
    'step1.d': 'Gambar area, pilih rentang tanggal, dan tentukan satelitnya. Orbit-U mengambil Sentinel-1 dari Copernicus, MODIS dari NASA LAADS, dan GPM IMERG dari NASA, dengan unduhan yang bisa dilanjutkan dan verifikasi checksum.',
    'step2.t': 'Koreksi tiap sensor sesuai kebutuhannya',
    'step2.d': 'Radar dikalibrasi, dipotong, dan dibersihkan speckle-nya dengan filter Lee 7×7. Indeks MODIS dibangun dari komposit observasi cerah terbaru per piksel. Curah hujan dijumlahkan dalam jendela 24 jam, 72 jam, dan 7 hari. Tiap sumber bisa tetap RAW atau PROCESSED untuk studi ablasi.',
    'step3.t': 'Beri skor kualitas dan mask piksel yang tidak bisa dipercaya',
    'step3.d': 'Piksel awan, bayangan, dan fill di-mask, setiap scene diberi skor kualitas, dan hasilnya ditulis sebagai Cloud-Optimized GeoTIFF yang efisien untuk di-stream.',
    'step4.t': 'Sejajarkan semuanya dalam satu grid',
    'step4.d': 'Semua layer diproyeksikan ulang ke grid referensi Sentinel-1. Pilih strategi fusi: co-occurrence (hanya tanggal radar), full coverage (setiap hari), atau hybrid (tanggal radar, konteks harian).',
    'step5.t': 'Satu HDF5 per tanggal, lengkap dengan provenance',
    'step5.d': 'Unduh ZIP berisi file siap latih, metadata.json, dan laporan PDF. Lineage setiap produk, dari scene mentah hingga file fusi, tercatat di database.',
    'feat.title': 'Reproducible sejak awal',
    'feat1.t': 'Konfigurasi per satelit', 'feat1.d': 'Atur level pemrosesan, ambang kualitas, dan resolusi untuk tiap sumber secara terpisah.',
    'feat2.t': 'Lineage yang bisa ditelusuri', 'feat2.d': 'Setiap output terhubung kembali ke scene mentah dan langkah yang menghasilkannya.',
    'feat3.t': 'Pemantauan live', 'feat3.d': 'Daftarkan area, dan scene baru diunduh serta diproses otomatis setiap kali satelit melintas.',
    'feat4.t': 'Unduhan tangguh', 'feat4.d': 'Job yang terputus dilanjutkan dari titik terakhir, jadi rentang tanggal panjang selesai tanpa mengulang.',
    'final.title': 'Siap membangun dataset banjir Anda?',
    'cta.kit': 'Unduh Starter Kit',
    'foot.product': 'Produk', 'foot.api': 'Dokumentasi API', 'foot.credits': 'Data & kredit',
    'foot.earth': 'Garis pantai: Natural Earth', 'foot.orbits': 'Elemen orbit: CelesTrak',
  };
  // Strings built in JS, both languages.
  const DYN = {
    en: { ok: 'Connected', degraded: 'Database issue', down: 'Disconnected',
          live: 'CelesTrak', fallback: 'cached', toggle: 'Bahasa Indonesia' },
    id: { ok: 'Terhubung', degraded: 'Masalah database', down: 'Terputus',
          live: 'CelesTrak', fallback: 'cache', toggle: 'English' },
  };
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  };
  let lang = store.get('orbitu.lang') || ((navigator.language || '').toLowerCase().startsWith('id') ? 'id' : 'en');
  const t = (k) => DYN[lang][k];
  const EN = new Map();  // original English, captured once from the markup

  function applyLang() {
    document.documentElement.lang = lang;
    $$('[data-i18n]').forEach((el) => {
      const key = el.dataset.i18n;
      if (!EN.has(key)) EN.set(key, el.innerHTML);
      el.innerHTML = lang === 'id' && ID[key] ? ID[key] : EN.get(key);
    });
    $$('[data-i18n-alt]').forEach((el) => {
      const key = el.dataset.i18nAlt;
      if (!EN.has('alt:' + key)) EN.set('alt:' + key, el.alt);
      el.alt = lang === 'id' && ID[key] ? ID[key] : EN.get('alt:' + key);
    });
    $$('[data-i18n-aria]').forEach((el) => {
      const key = el.dataset.i18nAria;
      if (!EN.has('aria:' + key)) EN.set('aria:' + key, el.getAttribute('aria-label'));
      el.setAttribute('aria-label', lang === 'id' && ID[key] ? ID[key] : EN.get('aria:' + key));
    });
    const btn = $('#langToggle');
    btn.textContent = lang === 'id' ? 'EN' : 'ID';
    btn.setAttribute('aria-label', t('toggle'));
    renderHealth();
    renderTleSource();
  }
  $('#langToggle').addEventListener('click', () => {
    lang = lang === 'id' ? 'en' : 'id';
    store.set('orbitu.lang', lang);
    applyLang();
  });

  // ---------------------------------------------------------- health + stats
  let health = null;  // 'ok' | 'degraded' | 'down' | null (still connecting)
  function renderHealth() {
    if (!health) return;
    $('#statusDot').className = 'status-dot ' + health;
    const label = $('#statusLabel');
    label.removeAttribute('data-i18n');
    label.textContent = t(health);
    label.parentElement.title = label.textContent;
  }
  async function checkHealth() {
    try {
      const r = await fetch('/api/health', { cache: 'no-store' });
      const h = await r.json();
      health = h.db_connected ? 'ok' : 'degraded';
    } catch { health = 'down'; }
    renderHealth();
  }

  const fmtInt = (n) => new Intl.NumberFormat(lang === 'id' ? 'id-ID' : 'en-US').format(Math.round(n));
  function fmtBytes(b) {
    const u = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
    let i = 0;
    while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return { value: b, digits: b < 10 && i > 0 ? 1 : 0, unit: ' ' + u[i] };
  }
  function countUp(el, target, { digits = 0, unit = '' } = {}) {
    const fmt = (v) => (digits ? v.toFixed(digits) : fmtInt(v)) + unit;
    if (reduceMotion) { el.textContent = fmt(target); return; }
    const t0 = performance.now(), dur = 1400;
    const tick = (now) => {
      const p = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - p, 3);
      el.textContent = fmt(target * e);
      if (p < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
  async function getJSON(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(url + ' ' + r.status);
    return r.json();
  }
  async function loadStats() {
    // Public, aggregate-only endpoint: the dataset/scene/area listings need a
    // signed-in session (api/auth.py), and visitors here are anonymous.
    let st = null;
    try { st = await getJSON('/api/public/stats'); } catch { /* keep the dashes */ }
    const set = (key, fn) => { const el = $(`[data-stat="${key}"]`); try { fn(el); } catch { /* keep the dash */ } };
    let started = false;
    const run = () => {
      if (started || !st) return; started = true;
      set('datasets', (el) => countUp(el, st.datasets));
      // Volume of the newest 200 datasets; enough for a headline figure.
      const b = fmtBytes(st.volume_bytes);
      set('volume', (el) => countUp(el, b.value, b));
      set('scenes', (el) => countUp(el, st.scenes));
      if (st.live_areas != null) set('areas', (el) => countUp(el, st.live_areas));
    };
    // Count up when the strip scrolls into view, not before.
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { run(); io.disconnect(); } }, { threshold: 0.4 });
    io.observe($('.lp-stats'));
  }

  // ------------------------------------------------------------ orbit globe
  const COLORS = { s1: '#00F0FF', modis: '#F0A63C', gpm: '#9D8CFF' };
  // ocean = sphere; land = country fill; border = shared country borders (dim);
  // coast/halo = coastline core + glow (bright, outer edge only).
  const GLOBE = {
    ocean: '#07101f', land: '#123d2c', border: 'rgba(110,231,183,0.22)',
    coast: 'rgba(80,245,255,0.95)', halo: 'rgba(0,240,255,0.18)',
  };
  const EARTH_R = 6371;
  const AOI = { name: 'Jakarta', lat: -6.2, lng: 106.85 };
  let sats = [];         // {name, group, color, satrec, lat, lng, alt}
  let tleSource = null;  // 'celestrak' | 'fallback'

  function loadScript(src) {
    return new Promise((res, rej) => {
      const s = document.createElement('script');
      s.src = src; s.async = true; s.onload = res; s.onerror = () => rej(new Error('load ' + src));
      document.head.appendChild(s);
    });
  }
  // globe.gl is shared by the hero and the closing card; load it once.
  let globeLibP = null;
  const loadGlobeLib = () => (window.Globe ? Promise.resolve() : (globeLibP ||= loadScript('vendor/globe.gl.min.js')));
  function hasWebGL() {
    try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); }
    catch { return false; }
  }
  async function loadTles() {
    try {
      // Don't hold the globe hostage to a cold CelesTrak fetch: after 2.5 s use
      // the bundled snapshot (the server keeps fetching and caches for next time).
      const d = await Promise.race([
        getJSON('/api/orbits'),
        new Promise((_, rej) => setTimeout(() => rej(new Error('timeout')), 2500)),
      ]);
      tleSource = d.source; return d.satellites;
    } catch {
      const d = await getJSON('assets/tle-fallback.json');
      tleSource = 'fallback'; return d.satellites;
    }
  }
  function subpoint(satrec, date) {
    const pv = satellite.propagate(satrec, date);
    if (!pv || !pv.position) return null;
    const g = satellite.eciToGeodetic(pv.position, satellite.gstime(date));
    return { lat: satellite.degreesLat(g.latitude), lng: satellite.degreesLong(g.longitude), alt: g.height / EARTH_R };
  }
  function track(satrec, fromMin, toMin, stepMin, now = Date.now()) {
    const pts = [];
    for (let m = fromMin; m <= toMin; m += stepMin) {
      const p = subpoint(satrec, new Date(now + m * 60000));
      if (p) pts.push([p.lat, p.lng, p.alt]);
    }
    return pts;
  }
  function renderTleSource() {
    if (tleSource) $$('.lp-src-live-src').forEach((el) => { el.textContent = '· ' + t(tleSource === 'celestrak' ? 'live' : 'fallback'); });
  }
  function renderLegend() {
    // Each source card lists its own satellites (data-group = s1 | modis | gpm).
    $$('.lp-src-live ul').forEach((ul) => {
      ul.innerHTML = sats.map((s, i) => (s.group !== ul.dataset.group ? '' :
        `<li style="--c:${s.color}"><i></i><span>${s.name.replace(' (MODIS)', '')}</span><em data-i="${i}">…</em></li>`)).join('');
    });
  }
  function updateLegend() {
    $$('.lp-src-live em').forEach((em) => {
      const s = sats[+em.dataset.i];
      if (s.lat == null) return;
      const lat = `${Math.abs(s.lat).toFixed(1)}°${s.lat >= 0 ? 'N' : 'S'}`;
      const lng = `${Math.abs(s.lng).toFixed(1)}°${s.lng >= 0 ? 'E' : 'W'}`;
      em.textContent = `${lat} ${lng} · ${Math.round(s.alt * EARTH_R)} km`;
    });
  }

  async function initGlobe() {
    const tles = await loadTles();
    await loadScript('vendor/satellite.min.js');
    sats = tles.map((s) => ({ ...s, color: COLORS[s.group] || '#fff', satrec: satellite.twoline2satrec(s.tle1, s.tle2) }));
    renderTleSource();
    renderLegend();
    const tickPositions = () => {
      const now = new Date();
      sats.forEach((s) => { const p = subpoint(s.satrec, now); if (p) Object.assign(s, p); });
      updateLegend();
    };
    tickPositions();

    if (!hasWebGL()) { setInterval(tickPositions, 2000); return; }  // poster + legend only
    await loadGlobeLib();

    const el = $('#globe'), wrap = $('.lp-globe-wrap');
    const size = () => ({ w: el.clientWidth, h: el.clientHeight });
    let halo = [];
    // Past (solid, fading) and future (dashed) tracks are computed from the same
    // instant as the markers, so both meet exactly at the satellite.
    let orbitNow = Date.now();
    const paths = () => halo.concat(sats.flatMap((s) => [
      { pts: track(s.satrec, -45, 0, 1, orbitNow), color: ['rgba(0,0,0,0)', s.color], dash: 1, gap: 0, stroke: 1.5 },
      { pts: track(s.satrec, 0, 50, 1, orbitNow), color: s.color, dash: 0.012, gap: 0.008, stroke: 1 },
    ]));
    const marker = (s) => {
      const d = document.createElement('div');
      d.className = 'lp-sat-marker'; d.style.setProperty('--c', s.color);
      d.innerHTML = `<i></i><span>${s.name.replace(' (MODIS)', '')}</span>`;
      return d;
    };

    // Flat, minimal look: solid ocean, green land, dim country borders and a
    // bright glowing coastline. Borders are the polygons' own 1px stroke; the
    // coastline comes from a separate land-outline file (assets/coastline-110m.json)
    // because country rings would also trace borders inside a continent.
    const [land, coast] = await Promise.all([
      getJSON('assets/countries-110m.geojson').then((g) => g.features).catch(() => []),
      getJSON('assets/coastline-110m.json').catch(() => []),
    ]);
    for (const r of coast) {
      const pts = r.map(([lng, lat]) => [lat, lng, 0.005]);
      halo.push({ pts, color: GLOBE.halo, dash: 1, gap: 0, stroke: 1.1 });   // glow
      halo.push({ pts, color: GLOBE.coast, dash: 1, gap: 0, stroke: 0.22 }); // core
    }

    const { w, h } = size();
    const globe = new Globe(el, { animateIn: !reduceMotion })
      .width(w).height(h)
      .backgroundColor('rgba(0,0,0,0)')
      .showGlobe(true).showGraticules(false)
      .showAtmosphere(true).atmosphereColor('#3fe9ff').atmosphereAltitude(0.2)
      .polygonsData(land)
      .polygonCapColor(() => GLOBE.land).polygonSideColor(() => 'rgba(0,0,0,0)')
      .polygonStrokeColor(() => GLOBE.border).polygonAltitude(0.004)
      .polygonsTransitionDuration(0)
      .pathsData(paths())
      .pathPoints('pts').pathPointLat((p) => p[0]).pathPointLng((p) => p[1]).pathPointAlt((p) => p[2])
      .pathColor('color').pathStroke('stroke')
      .pathDashLength('dash').pathDashGap('gap').pathDashAnimateTime(0)
      .pathTransitionDuration(0)
      .htmlElementsData(sats)
      .htmlLat('lat').htmlLng('lng').htmlAltitude('alt').htmlElement(marker).htmlTransitionDuration(0)
      .ringsData([AOI]).ringColor(() => (tt) => `rgba(0,240,255,${1 - tt})`)
      .ringMaxRadius(4).ringPropagationSpeed(2).ringRepeatPeriod(reduceMotion ? 0 : 1400)
      .labelsData([AOI]).labelText('name').labelSize(0.9).labelDotRadius(0.35)
      .labelColor(() => 'rgba(231,236,245,0.9)').labelResolution(2)
      .pointOfView({ lat: -4, lng: 112, altitude: 2.35 }, 0);

    // Ocean: the globe sphere itself. Emissive keeps it evenly lit, so it reads as
    // a flat fill rather than a shaded ball.
    const mat = globe.globeMaterial();
    mat.color.set(GLOBE.ocean);
    mat.emissive.set(GLOBE.ocean);
    mat.emissiveIntensity = 0.6;
    mat.shininess = 0;

    globe.renderer().setPixelRatio(Math.min(devicePixelRatio, 1.75));
    const ctl = globe.controls();
    ctl.enableZoom = false;          // never hijack page scroll
    ctl.autoRotate = !reduceMotion;
    ctl.autoRotateSpeed = 0.35;

    el.classList.add('ready');
    wrap.classList.add('has-globe');

    // Markers and tracks move together every 2 s. Coastline objects in `halo`
    // keep their identity, so globe.gl only rebuilds the 12 orbit lines.
    setInterval(() => {
      orbitNow = Date.now();
      sats.forEach((s) => { const p = subpoint(s.satrec, new Date(orbitNow)); if (p) Object.assign(s, p); });
      updateLegend();
      globe.htmlElementsData(sats);
      globe.pathsData(paths());
    }, 2000);
    new ResizeObserver(() => { const s = size(); globe.width(s.w).height(s.h); }).observe(el);

    // Stop rendering when the hero is off-screen or the tab is hidden.
    let visible = true;
    const sync = () => (visible && !document.hidden ? globe.resumeAnimation() : globe.pauseAnimation());
    new IntersectionObserver((es) => { visible = es[0].isIntersecting; sync(); }).observe(el);
    document.addEventListener('visibilitychange', sync);
  }

  // ------------------------------------------------------ sample maps
  // Each card draws its sample as a transparent overlay on a dark base map, so
  // the area under the data (coast, cities, rivers) stays readable. Leaflet is
  // loaded only when the sources section approaches the viewport.
  const SAMPLE_BOUNDS = [[-6.35, 106.37], [-5.85, 107.02]];  // must match the overlay render box
  // Esri Dark Gray Canvas (no API key): base below the data, place-name
  // labels in a pane above it so city names stay readable through the overlay.
  const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/';
  const TILES = ESRI + 'World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}';
  const LABELS = ESRI + 'World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}';
  const TILE_ATTR = 'Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors';
  let leafletReady = null;
  function loadLeaflet() {
    if (!leafletReady) leafletReady = loadScript('vendor/leaflet/leaflet.js');
    return leafletReady;
  }
  // Fit the view to the sample box exactly. The interactive map can zoom in
  // but never out past the box or be dragged off it, so no empty map shows
  // around the satellite image.
  function fitSample(map, interactive) {
    map.setMinZoom(0);
    // Fit a hair inside the box (0.5%): web-mercator vs the image's lat/lon grid
    // otherwise leaves a 1–2 px sliver of bare map at the left/right edge.
    map.fitBounds(L.latLngBounds(SAMPLE_BOUNDS).pad(-0.005), { padding: [0, 0], animate: false });
    // Fully zoomed out the view IS the box, so there is nothing to drag to;
    // panning only becomes possible after zooming in, and stays inside the box.
    if (interactive) map.setMinZoom(map.getZoom());
  }
  function baseMap(el, interactive) {
    const map = L.map(el, {
      zoomControl: interactive, attributionControl: true, dragging: interactive,
      scrollWheelZoom: false, doubleClickZoom: interactive, boxZoom: false, keyboard: interactive,
      touchZoom: interactive, zoomSnap: 0, zoomDelta: 0.5,  // zoomSnap 0: fit the box exactly
      // Hard wall at the image edge. maxBounds + viscosity must be given here:
      // Leaflet's drag handler only installs the hard limit when they exist at
      // creation time; set later, the map drags past the edge and bounces back.
      maxBounds: SAMPLE_BOUNDS, maxBoundsViscosity: 1.0, bounceAtZoomLimits: false,
    });
    map.attributionControl.setPrefix(false);
    L.tileLayer(TILES, { attribution: TILE_ATTR, maxZoom: 14 }).addTo(map);
    map.createPane('labels');
    map.getPane('labels').style.zIndex = 450;          // above overlayPane (400)
    map.getPane('labels').style.pointerEvents = 'none';
    L.tileLayer(LABELS, { pane: 'labels', maxZoom: 14 }).addTo(map);
    fitSample(map, interactive);
    return map;
  }
  function initSampleMaps() {
    const els = $$('.lp-src-map');
    const io = new IntersectionObserver(async (es) => {
      if (!es.some((e) => e.isIntersecting)) return;
      io.disconnect();
      try { await loadLeaflet(); } catch { return; }
      els.forEach((el) => {
        const map = baseMap(el, false);
        L.imageOverlay(el.dataset.overlay, SAMPLE_BOUNDS, { opacity: 0.8 }).addTo(map);
        new ResizeObserver(() => { map.invalidateSize(); fitSample(map, false); }).observe(el);
      });
    }, { rootMargin: '400px 0px' });
    if (els.length) io.observe(els[0]);
  }

  // --------------------------------------------------------- source modal
  // One <dialog>, filled from whichever card was clicked: its sample image and
  // caption, kind, name, and the hidden .lp-src-info (description + specs).
  // Read at open time, so it is always in the current language.
  function initSourceModal() {
    const dlg = $('#srcModal');
    if (!dlg || typeof dlg.showModal !== 'function') return;
    let opener = null, overlayUrl = null, mmap = null, moverlay = null;
    const slider = $('#srcModalOpacity');
    // Interactive map in the modal: pan/zoom, overlay swapped per source,
    // opacity slider to compare the data with the ground underneath.
    const showModalMap = async () => {
      try { await loadLeaflet(); } catch { return; }
      if (!mmap) mmap = baseMap($('#srcModalMap'), true);
      if (moverlay) moverlay.remove();
      moverlay = L.imageOverlay(overlayUrl, SAMPLE_BOUNDS, { opacity: slider.value / 100 }).addTo(mmap);
      mmap.invalidateSize();
      fitSample(mmap, true);
    };
    slider.addEventListener('input', () => moverlay && moverlay.setOpacity(slider.value / 100));
    // Map drags must not count as a backdrop click.
    $('#srcModalMap').addEventListener('click', (e) => e.stopPropagation());
    const open = (card) => {
      opener = card.querySelector('.lp-src-open');
      dlg.style.setProperty('--sat', getComputedStyle(card).getPropertyValue('--sat'));
      const mapEl = card.querySelector('.lp-src-map');
      $('#srcModalMap').setAttribute('aria-label', mapEl.getAttribute('aria-label'));
      overlayUrl = mapEl.dataset.overlay;
      $('#srcModalCap').innerHTML = card.querySelector('.lp-src-sample figcaption').innerHTML;
      $('#srcModalKind').innerHTML = card.querySelector('.lp-src-kind').innerHTML;
      $('#srcModalTitle').textContent = card.querySelector('.lp-src-name').textContent;
      $('#srcModalInfo').innerHTML = card.querySelector('.lp-src-info').innerHTML;
      $('#srcModalSample').textContent = $$('.lp-sample-note > span').map((s) => s.textContent.trim()).join(': ');
      document.body.classList.add('lp-modal-open');
      dlg.showModal();
      if (window.TvFx) TvFx.on(dlg);                  // efek TV (auth.js)
      showModalMap();
    };
    $$('.lp-src').forEach((card) => card.addEventListener('click', () => open(card)));
    // Tutup lewat efek TV mati bila auth.js termuat; Esc juga (bindDialog).
    const closeDlg = () => (window.TvFx ? TvFx.closeDialog(dlg) : dlg.close());
    if (window.TvFx) TvFx.bindDialog(dlg);
    else document.addEventListener('DOMContentLoaded', () => window.TvFx && TvFx.bindDialog(dlg));
    $('#srcModalClose').addEventListener('click', closeDlg);
    // Click on the backdrop (outside the inner box) closes.
    dlg.addEventListener('click', (e) => { if (e.target === dlg) closeDlg(); });
    dlg.addEventListener('close', () => {
      document.body.classList.remove('lp-modal-open');
      if (opener) opener.focus();
    });
  }

  // ------------------------------------------------- scroll story + reveal
  function initStory() {
    const stage = $('#stage');
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (!e.isIntersecting) return;
        $$('.lp-step').forEach((s) => s.classList.toggle('active', s === e.target));
        stage.dataset.step = e.target.dataset.step;
      });
    }, { rootMargin: '-45% 0px -45% 0px' });
    $$('.lp-step').forEach((s) => io.observe(s));
    $('.lp-step').classList.add('active');

    // Layers arrive one by one when the stage first comes into view; if the
    // reader scrolls back above the section while on step 1, reset so the
    // arrival plays again next time.
    if (reduceMotion) return;
    stage.classList.add('lp-pre');
    new IntersectionObserver(([e]) => {
      if (e.isIntersecting) {
        if (stage.classList.contains('lp-pre')) {
          stage.classList.remove('lp-pre');
          stage.classList.add('lp-arrive');
        }
      } else if (stage.dataset.step === '1' && e.boundingClientRect.top > 0) {
        stage.classList.remove('lp-arrive');
        stage.classList.add('lp-pre');
      }
    }, { threshold: 0.35 }).observe(stage);
  }
  function initReveal() {
    if (reduceMotion) return;
    const els = $$('.lp-section-head, .lp-src, .lp-rf, .lp-final, .lp-stat');
    els.forEach((el) => el.classList.add('lp-reveal'));
    const io = new IntersectionObserver((es) => es.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); }
    }), { threshold: 0.15 });
    els.forEach((el) => io.observe(el));
  }

  // ------------------------------------------------------------------ boot
  $('#year').textContent = new Date().getFullYear();
  applyLang();
  initStory();
  initSourceModal();
  initSampleMaps();
  initReveal();
  checkHealth();
  setInterval(checkHealth, 15000);
  loadStats();
  // Heavy globe after first paint / when the main thread is idle.
  // Closing card: the same earth as the hero (ocean, land, glowing coast,
  // atmosphere) but no satellites or orbits, built when the card comes near.
  async function initCtaGlobe() {
    const el = $('#ctaGlobe');
    if (!el || !hasWebGL()) return;
    await loadGlobeLib();
    const [land, coast] = await Promise.all([
      getJSON('assets/countries-110m.geojson').then((g) => g.features).catch(() => []),
      getJSON('assets/coastline-110m.json').catch(() => []),
    ]);
    const halo = [];
    for (const r of coast) {
      const pts = r.map(([lng, lat]) => [lat, lng, 0.005]);
      halo.push({ pts, color: GLOBE.halo, stroke: 1.1 }, { pts, color: GLOBE.coast, stroke: 0.22 });
    }
    const globe = new Globe(el, { animateIn: false })
      .width(el.clientWidth).height(el.clientHeight)
      .backgroundColor('rgba(0,0,0,0)')
      .showAtmosphere(false)  // halo is a CSS gradient (.lp-final-globe::before)
      .polygonsData(land)
      .polygonCapColor(() => GLOBE.land).polygonSideColor(() => 'rgba(0,0,0,0)')
      .polygonStrokeColor(() => GLOBE.border).polygonAltitude(0.004)
      .polygonsTransitionDuration(0)
      .pathsData(halo)
      .pathPoints('pts').pathPointLat((p) => p[0]).pathPointLng((p) => p[1]).pathPointAlt((p) => p[2])
      .pathColor('color').pathStroke('stroke').pathTransitionDuration(0)
      .pointOfView({ lat: 10, lng: 100, altitude: 2.95 }, 0);
    const mat = globe.globeMaterial();
    mat.color.set(GLOBE.ocean); mat.emissive.set(GLOBE.ocean); mat.emissiveIntensity = 0.6; mat.shininess = 0;
    globe.renderer().setPixelRatio(Math.min(devicePixelRatio, 1.75));
    const ctl = globe.controls();
    ctl.enableZoom = false; ctl.enableRotate = false;
    ctl.autoRotate = !reduceMotion; ctl.autoRotateSpeed = 0.35;
    el.classList.add('ready');
    new ResizeObserver(() => globe.width(el.clientWidth).height(el.clientHeight)).observe(el);
    let visible = true;
    const sync = () => (visible && !document.hidden ? globe.resumeAnimation() : globe.pauseAnimation());
    new IntersectionObserver((es) => { visible = es[0].isIntersecting; sync(); }).observe(el);
    document.addEventListener('visibilitychange', sync);
  }
  // Closing card star field: a canvas of a few hundred stars in three depths,
  // the brightest with a soft halo and a few with diffraction spikes; a subset
  // twinkles while the card is on screen.
  function initCtaStars() {
    const cv = $('#ctaStars');
    if (!cv) return;
    const ctx = cv.getContext('2d');
    const tints = ['255,255,255', '255,255,255', '200,240,255', '255,236,210', '210,220,255'];
    let stars = [], W = 0, H = 0, raf = 0, on = false;
    const build = () => {
      const dpr = Math.min(devicePixelRatio || 1, 2);
      W = cv.clientWidth; H = cv.clientHeight;
      cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const n = Math.round(W * H / 500);
      stars = Array.from({ length: n }, () => {
        const d = Math.random();
        const r = d < 0.75 ? 0.3 + Math.random() * 0.5 : d < 0.96 ? 0.7 + Math.random() * 0.6 : 1.3 + Math.random() * 0.9;
        return { x: Math.random() * W, y: Math.random() * H, r, a: 0.35 + Math.random() * 0.65,
          c: tints[Math.floor(Math.random() * tints.length)],
          tw: Math.random() < 0.3 ? 0.6 + Math.random() * 2 : 0, ph: Math.random() * 6.28, spike: r > 1.8 };
      });
    };
    const draw = (t) => {
      ctx.clearRect(0, 0, W, H);
      for (const s of stars) {
        const a = s.tw ? s.a * (0.55 + 0.45 * Math.sin(t / 1000 * s.tw + s.ph)) : s.a;
        if (s.r > 1.1) {
          const g = ctx.createRadialGradient(s.x, s.y, 0, s.x, s.y, s.r * 5);
          g.addColorStop(0, `rgba(${s.c},${a * 0.5})`); g.addColorStop(1, `rgba(${s.c},0)`);
          ctx.fillStyle = g; ctx.beginPath(); ctx.arc(s.x, s.y, s.r * 5, 0, 6.283); ctx.fill();
        }
        if (s.spike) {
          ctx.strokeStyle = `rgba(${s.c},${a * 0.45})`; ctx.lineWidth = 0.6; ctx.beginPath();
          ctx.moveTo(s.x - s.r * 6, s.y); ctx.lineTo(s.x + s.r * 6, s.y);
          ctx.moveTo(s.x, s.y - s.r * 6); ctx.lineTo(s.x, s.y + s.r * 6); ctx.stroke();
        }
        ctx.fillStyle = `rgba(${s.c},${a})`; ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 6.283); ctx.fill();
      }
    };
    const loop = (t) => { draw(t); raf = on ? requestAnimationFrame(loop) : 0; };
    const sync = () => {
      const run = vis && !document.hidden && !reduceMotion;
      if (run && !on) { on = true; raf = requestAnimationFrame(loop); }
      else if (!run) { on = false; cancelAnimationFrame(raf); }
    };
    let vis = false;
    build(); draw(0);
    new ResizeObserver(() => { build(); draw(performance.now()); }).observe(cv);
    new IntersectionObserver((es) => { vis = es[0].isIntersecting; sync(); }).observe(cv);
    document.addEventListener('visibilitychange', sync);
  }
  initCtaStars();
  const ctaEl = $('#ctaGlobe');
  if (ctaEl) {
    const io = new IntersectionObserver((es) => {
      if (!es[0].isIntersecting) return;
      io.disconnect();
      initCtaGlobe().catch((e) => console.warn('[landing] cta globe unavailable:', e));
    }, { rootMargin: '400px 0px' });
    io.observe(ctaEl);
  }
  const startGlobe = () => initGlobe().catch((e) => console.warn('[landing] globe unavailable:', e));
  if ('requestIdleCallback' in window) requestIdleCallback(startGlobe, { timeout: 1500 });
  else setTimeout(startGlobe, 300);
})();
