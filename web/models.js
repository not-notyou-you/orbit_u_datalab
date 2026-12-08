// web/models.js — the Models page (web/models.html).
//
// Three levels, all addressable by hash so links and the back button work:
//   #                                  two study cards
//   #<study>[/<stage>[/<section>]]     stage bar + one stage (+ an open notebook section)
//   #<study>/modeling/<model>[/<step>] one model, sub-steps a–f
//
// Content is static JSON from scripts/build_models_content.py (web/models/):
// index.json for the cards, <study>/meta.json for a study, and the notebook
// cells of a stage or model only when a section is opened. Nothing here calls
// /api, so the page works without logging in (DOCS/DECISIONS.md D29, D32).
//
// UI text is English by default with an Indonesian toggle shared with Home
// (localStorage 'orbitu.lang'); notebook content stays Indonesian as written.
(() => {
  'use strict';

  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const BASE = 'models/';

  // ------------------------------------------------------------------ i18n
  const T = {
    en: {
      'skip': 'Skip to content', 'loading': 'Loading…',
      'nav.home': 'Home', 'nav.create': 'Create Dataset', 'nav.catalog': 'Dataset Catalog',
      'nav.live': 'Live Monitoring', 'nav.models': 'Models', 'nav.open': 'Open app', 'nav.kit': 'Starter Kit',
      'kit.title': 'Run these models on your own data',
      'kit.desc': "The Starter Kit rebuilds both studies' methods for any region and any DataLab download: baselines, Random Forest, deep models and an honest evaluation, trained from scratch on your machine.",
      'kit.cta': 'Get the Starter Kit',
      'foot.product': 'Product', 'foot.credits': 'Data & credits',
      'foot.code': 'Notebooks and apps: MIT licence, by their authors',
      toggle: 'Bahasa Indonesia',
      'status.connecting': 'Connecting...', 'status.ok': 'Connected', 'status.degraded': 'Database issue', 'status.down': 'Disconnected',
      models: 'Models',
      h1: 'Seeing water <span>from space</span>',
      shotAlt: (n) => `Screenshot of the ${n} app`,
      studiesTitle: 'Choose a study',
      region: 'Region', predicts: 'Predicts', chosen: 'Selected model',
      explore: 'Explore the study', tryApp: 'Try the app', download: 'Notebook',
      downloadLong: 'Notebook',
      more: 'Read more', less: 'Show less', showTable: 'Show as table', model: 'Model',
      stage: 'Stage', stagesNav: 'Stages', notebookCh: 'Notebook',
      stageTitles: { problem: 'Problem Understanding', data: 'Data & EDA', prep: 'Data Preparation',
        modeling: 'Modeling', evaluation: 'Evaluation', deployment: 'Deployment', advanced: 'Further Analysis' },
      sections: 'Notebook sections',
      sectionsHint: 'Open a section to read the notebook\'s own text. The original cells (code, printed output, tables and figures) sit behind the button inside it.',
      nbLang: 'Notebook content is in Indonesian, as written by its authors.',
      chapter: 'Ch.', appendix: 'Appendix',
      viewCode: (n) => n > 1 ? `View code (${n} cells)` : 'View code',
      copy: 'Copy', copied: 'Copied', close: 'Close', codeOf: 'Notebook code',
      cell: 'cell', partial: 'related outputs only',
      openImg: 'Open full size', imgAlt: (i) => `Figure output of notebook cell ${i}`,
      cellNote: 'Cell numbers count from 0, in notebook order.',
      modelsTitle: 'Models compared', openModel: 'Open model',
      deployed: 'used by the app',
      kinds: { baseline: 'Baseline', conventional: 'Conventional', dl: 'Deep learning' },
      steps: { concept: 'Concept', input: 'Inputs', architecture: 'Architecture',
        training: 'Training', results: 'Results', tradeoffs: 'Trade-offs' },
      stepsNav: 'Model sub-steps', prev: 'Previous', next: 'Next',
      facts: 'Settings', otherModels: 'Models in this study', allModels: 'All models',
      results: 'Test results', lower: 'lower is better', higher: 'higher is better',
      chartTitle: (m) => `${m} per model on the test set`,
      tableLabel: 'Table view', significance: 'Significance tests', decision: 'Decision',
      rank: (r, n, m) => `Rank ${r} of ${n} on ${m}.`,
      ci: 'CI 95%', noCells: 'No notebook cells for this sub-step.',
      shown: 'Notebook cells for this sub-step',
      err: 'Could not load this content. Reload the page to try again.',
      notFound: 'This page does not exist.', backHome: 'Back to Models',
      size: (mb) => `${mb} MB`,
    },
    id: {
      'skip': 'Lewati ke konten', 'loading': 'Memuat…',
      'nav.home': 'Beranda', 'nav.create': 'Buat Dataset', 'nav.catalog': 'Katalog Dataset',
      'nav.live': 'Pemantauan Live', 'nav.models': 'Model', 'nav.open': 'Buka aplikasi', 'nav.kit': 'Starter Kit',
      'kit.title': 'Jalankan model ini pada data Anda sendiri',
      'kit.desc': 'Starter Kit menyusun ulang metode kedua studi untuk wilayah mana pun dan unduhan DataLab apa pun: baseline, Random Forest, model deep learning, dan evaluasi yang jujur, dilatih dari nol di komputer Anda.',
      'kit.cta': 'Unduh Starter Kit',
      'foot.product': 'Produk', 'foot.credits': 'Data & kredit',
      'foot.code': 'Notebook dan aplikasi: lisensi MIT, milik penulisnya',
      toggle: 'English',
      'status.connecting': 'Menghubungkan...', 'status.ok': 'Terhubung', 'status.degraded': 'Masalah database', 'status.down': 'Terputus',
      models: 'Model',
      h1: 'Melihat air <span>dari angkasa</span>',
      shotAlt: (n) => `Tangkapan layar aplikasi ${n}`,
      studiesTitle: 'Pilih studi',
      region: 'Wilayah', predicts: 'Yang diprediksi', chosen: 'Model terpilih',
      explore: 'Jelajahi studi', tryApp: 'Coba aplikasi', download: 'Notebook',
      downloadLong: 'Notebook',
      more: 'Selengkapnya', less: 'Ringkas', showTable: 'Lihat sebagai tabel', model: 'Model',
      stage: 'Tahap', stagesNav: 'Tahapan', notebookCh: 'Notebook',
      stageTitles: { problem: 'Pemahaman Masalah', data: 'Data & EDA', prep: 'Persiapan Data',
        modeling: 'Modeling', evaluation: 'Evaluasi', deployment: 'Deployment', advanced: 'Analisis Lanjutan' },
      sections: 'Subbagian notebook',
      sectionsHint: 'Buka subbagian untuk membaca teks notebook. Sel aslinya (kode, output teks, tabel, dan gambar) ada di balik tombol di dalamnya.',
      nbLang: '',
      chapter: 'Bab', appendix: 'Lampiran',
      viewCode: (n) => n > 1 ? `Lihat kode (${n} sel)` : 'Lihat kode',
      copy: 'Salin', copied: 'Tersalin', close: 'Tutup', codeOf: 'Kode notebook',
      cell: 'sel', partial: 'hanya output terkait',
      openImg: 'Buka ukuran penuh', imgAlt: (i) => `Output gambar sel notebook ${i}`,
      cellNote: 'Nomor sel dihitung dari 0, sesuai urutan di notebook.',
      modelsTitle: 'Model yang dibandingkan', openModel: 'Lihat model',
      deployed: 'dipakai aplikasi',
      kinds: { baseline: 'Baseline', conventional: 'Konvensional', dl: 'Deep learning' },
      steps: { concept: 'Konsep', input: 'Input', architecture: 'Arsitektur',
        training: 'Training', results: 'Hasil', tradeoffs: 'Plus-minus' },
      stepsNav: 'Sub-tahap model', prev: 'Sebelumnya', next: 'Berikutnya',
      facts: 'Pengaturan', otherModels: 'Model di studi ini', allModels: 'Semua model',
      results: 'Hasil uji', lower: 'makin kecil makin baik', higher: 'makin besar makin baik',
      chartTitle: (m) => `${m} per model pada data uji`,
      tableLabel: 'Tampilan tabel', significance: 'Uji signifikansi', decision: 'Keputusan',
      rank: (r, n, m) => `Peringkat ${r} dari ${n} untuk ${m}.`,
      ci: 'CI 95%', noCells: 'Tidak ada sel notebook untuk sub-tahap ini.',
      shown: 'Sel notebook untuk sub-tahap ini',
      err: 'Konten ini gagal dimuat. Muat ulang halaman untuk mencoba lagi.',
      notFound: 'Halaman ini tidak ada.', backHome: 'Kembali ke Model',
      size: (mb) => `${mb} MB`,
    },
  };
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  };
  let lang = store.get('orbitu.lang') || ((navigator.language || '').toLowerCase().startsWith('id') ? 'id' : 'en');
  const t = (k) => T[lang][k];
  // Bilingual values from the JSON: {id, en} or a plain string.
  const L = (v) => (v && typeof v === 'object' && !Array.isArray(v)) ? (v[lang] || v.id || v.en || '') : (v ?? '');

  function applyStatic() {
    document.documentElement.lang = lang;
    $$('[data-i18n]').forEach((el) => { const v = T[lang][el.dataset.i18n]; if (typeof v === 'string') el.textContent = v; });
    const btn = $('#langToggle');
    btn.textContent = lang === 'id' ? 'EN' : 'ID';
    btn.setAttribute('aria-label', t('toggle'));
    $('#year').textContent = String(new Date().getFullYear());
    renderHealth();
  }

  // ------------------------------------------------------------- status dot
  // Same dot as Home and the app: colour only, the text is for screen readers
  // and the tooltip. /api/health is public; if it fails the dot turns red and
  // nothing else on this page depends on it.
  let health = null;  // 'ok' | 'degraded' | 'down' | null (still connecting)
  function renderHealth() {
    const dot = $('#statusDot');
    if (!dot) return;
    dot.className = 'status-dot' + (health ? ' ' + health : '');
    const label = $('#statusLabel');
    label.textContent = t('status.' + (health || 'connecting'));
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

  // --------------------------------------------------------------- helpers
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (v, d = 2) => (v == null || Number.isNaN(v)) ? '–'
    : new Intl.NumberFormat(lang === 'id' ? 'id-ID' : 'en-US', { minimumFractionDigits: d, maximumFractionDigits: d }).format(v).replace('-', '−');
  const fmtInt = (v) => new Intl.NumberFormat(lang === 'id' ? 'id-ID' : 'en-US').format(v);
  const factValue = (v) => typeof v === 'number' ? fmtInt(v) : esc(L(v));
  const href = (...parts) => '#' + parts.filter(Boolean).map(encodeURIComponent).join('/');

  // Hand-written text from the TOML: paragraphs, "- " lists, **bold**, *em*, `code`.
  function md(src) {
    const inline = (s) => esc(s)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>');
    return String(L(src) || '').trim().split(/\n\s*\n/).map((block) => {
      const lines = block.split('\n');
      if (lines.every((l) => /^\s*- /.test(l))) return '<ul>' + lines.map((l) => `<li>${inline(l.replace(/^\s*- /, ''))}</li>`).join('') + '</ul>';
      return `<p>${inline(lines.join(' '))}</p>`;
    }).join('');
  }

  // Small Python highlighter: the build ships raw code to keep the JSON small.
  const PY_KW = new Set('False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield'.split(' '));
  const PY_BI = new Set('print len range enumerate zip dict list set tuple int float str bool min max sum abs round sorted open isinstance super map filter any all getattr setattr type object'.split(' '));
  const TOK = /(#[^\n]*)|((?:[rRbBfFuU]{1,2})?(?:"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'))|(@[\w.]+)|(\b\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?\b)|([A-Za-z_]\w*)/g;
  function highlight(src) {
    let out = '', last = 0, prev = '', m;
    TOK.lastIndex = 0;
    while ((m = TOK.exec(src))) {
      out += esc(src.slice(last, m.index));
      const [tok, com, str, dec, num, id] = m;
      let cls = '';
      if (com) cls = 'c'; else if (str) cls = 's'; else if (dec) cls = 'd'; else if (num) cls = 'n';
      else if (id) cls = (prev === 'def' || prev === 'class') ? 'f' : PY_KW.has(id) ? 'k' : PY_BI.has(id) ? 'b' : '';
      out += cls ? `<span class="t-${cls}">${esc(tok)}</span>` : esc(tok);
      if (id) prev = id;
      last = TOK.lastIndex;
    }
    return out + esc(src.slice(last));
  }

  // ------------------------------------------------------------------ data
  let index = null;
  const cache = new Map();
  function getJSON(path) {
    if (!cache.has(path)) {
      const v = index ? `?v=${index.build}` : `?t=${Date.now()}`;
      const p = fetch(BASE + path + v, { cache: index ? 'default' : 'no-store' })
        .then((r) => { if (!r.ok) throw new Error(`${r.status} ${path}`); return r.json(); });
      p.catch(() => cache.delete(path));
      cache.set(path, p);
    }
    return cache.get(path);
  }
  const loadIndex = () => index ? Promise.resolve(index) : getJSON('index.json').then((d) => (index = d));
  const loadMeta = (sid) => getJSON(`${sid}/meta.json`);
  const asset = (sid, p) => `${BASE}${sid}/${p}?v=${index.build}`;

  // ------------------------------------------------------------------ route
  function parse() {
    const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean).map((p) => { try { return decodeURIComponent(p); } catch { return p; } });
    return { sid: parts[0] || null, stage: parts[1] || null, sub: parts[2] || null, step: parts[3] || null };
  }

  let last = {};
  async function route() {
    const r = parse();
    const view = $('#view');
    // Starter Kit call-out: only on the Models home (two study cards), not on study pages.
    const kit = $('.mdl-kitcta');
    if (kit) kit.hidden = Boolean(r.sid);
    try {
      await loadIndex();
      if (!r.sid) { renderHome(); finish(r); return; }
      if (!index.studies.some((s) => s.id === r.sid)) { notFound(); finish(r); return; }
      const meta = await loadMeta(r.sid);
      const stage = meta.stages.find((s) => s.slug === (r.stage || 'problem'));
      if (!stage) { notFound(); finish(r); return; }
      const model = stage.slug === 'modeling' && r.sub ? meta.models.find((m) => m.slug === r.sub) : null;
      if (model) renderModel(meta, model, r.step && meta.models && model.steps.includes(r.step) ? r.step : 'concept');
      else renderStudy(meta, stage, r.sub);
      finish(r);
    } catch (e) {
      console.error(e);
      view.innerHTML = `<p class="mdl-error" role="alert">${esc(t('err'))}</p>`;
    }
  }
  function finish(r) {
    // Scroll: new study or level -> top; new stage or sub-step -> keep the bar in view.
    const sameStudy = last.sid === r.sid;
    const sameModel = sameStudy && last.stage === r.stage && last.sub === r.sub;
    const bar = $('.mdl-stepper');
    if (r.sub && !(r.stage === 'modeling' && $('.mdl-model'))) {
      openSection(r.sub, true);
    } else if (!sameStudy || !bar) {
      window.scrollTo({ top: 0 });
    } else if (!sameModel || last.step !== r.step) {
      const top = bar.getBoundingClientRect().top;
      if (top < 0) window.scrollTo({ top: window.scrollY + top - 90 });
    }
    $$('.mdl-stepper, .mdl-substeps, .mdl-mswitch ol').forEach((nav) => {
      const cur = $('[aria-current]', nav);
      if (cur) nav.scrollLeft = cur.offsetLeft - (nav.clientWidth - cur.offsetWidth) / 2;
    });
    last = r;
    syncNav(false);
  }

  function crumbs(items) {
    $('#crumbs').hidden = !items.length;
    $('#crumbs').innerHTML = '<ol>' + items.map((it, i) => i === items.length - 1
      ? `<li><span aria-current="page">${esc(it[0])}</span></li>`
      : `<li><a href="${it[1]}">${esc(it[0])}</a></li>`).join('') + '</ol>';
  }
  const stageName = (slug) => t('stageTitles')[slug] || slug;
  const nbSize = (meta) => (meta.notebook.bytes / 1048576).toFixed(1);

  // Small inline SVG icons (no emoji): external link and download.
  const ICON = {
    ext: '<svg class="mdl-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3h7v7M13 3 6.5 9.5M11 9.5V13H3V5h3.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    dl: '<svg class="mdl-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.5v8M4.5 7 8 10.5 11.5 7M3 13.5h10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    code: '<svg class="mdl-ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M5.5 4.5 2 8l3.5 3.5M10.5 4.5 14 8l-3.5 3.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };
  function actions(sid, appUrl, nbMB) {
    return `<div class="mdl-actions">
      <a class="mdl-act" href="${esc(appUrl)}" target="_blank" rel="noopener">${esc(t('tryApp'))} ${ICON.ext}</a>
      <a class="mdl-act" href="${asset(sid, 'the_notebook.ipynb')}" download="${esc(sid)}_the_notebook.ipynb"${nbMB ? ` title=".ipynb · ${esc(t('size')(nbMB))}"` : ''}>${esc(t('downloadLong'))} ${ICON.dl}</a>
    </div>`;
  }

  // ------------------------------------------------------------------ home
  function renderHome() {
    crumbs([]);
    document.title = `${t('models')} · Orbit-U`;
    // Each card: the study's neon map as the cover; the app screenshot sits
    // beside the title as its own small window (it links to the app).
    const cards = index.studies.map((s) => {
      const name = L(s.title);
      const vis = s.map ? `<a class="mdl-vis" href="${href(s.id)}" tabindex="-1" aria-hidden="true">
          <img class="mdl-vis-map" src="${asset(s.id, s.map)}" width="1000" height="625" alt="" decoding="async"></a>` : '';
      const shot = s.shot ? `<a class="mdl-shot" href="${esc(s.app_url)}" target="_blank" rel="noopener" title="${esc(t('tryApp'))}">
          <span class="mdl-shot-bar"><i></i><i></i><i></i></span>
          <img src="${asset(s.id, s.shot)}" width="1000" height="625" alt="${esc(t('shotAlt')(name))}" loading="lazy" decoding="async"></a>` : '';
      return `<article class="mdl-study">
        ${vis}
        <div class="mdl-study-body">
          <div class="mdl-study-text">
            <p class="mdl-study-kicker">${esc(L(s.region))}</p>
            <h3><a href="${href(s.id)}">${esc(name)}</a></h3>
          </div>
          ${shot}
          <div class="mdl-study-foot">
            <a class="btn btn-primary" href="${href(s.id)}">${esc(t('explore'))} <span aria-hidden="true">→</span></a>
            ${actions(s.id, s.app_url)}
          </div>
        </div>
      </article>`;
    }).join('');
    $('#view').innerHTML = `
      <header class="mdl-hero"><h1 class="lp-h1">${t('h1')}</h1></header>
      <section aria-label="${esc(t('studiesTitle'))}"><div class="mdl-studies">${cards}</div></section>`;
  }

  function notFound() {
    crumbs([[t('models'), '#'], ['404']]);
    $('#view').innerHTML = `<div class="mdl-error"><p>${esc(t('notFound'))}</p><a class="btn btn-ghost" href="#">${esc(t('backHome'))}</a></div>`;
  }

  // ------------------------------------------------------------------ study
  function studyHeader(meta) {
    // One compact row: the study is context here, not the content.
    return `<header class="mdl-head">
      <h1 class="mdl-h1" title="${esc(L(meta.predicts))}">${esc(L(meta.title))}</h1>
      ${actions(meta.id, meta.app_url, nbSize(meta))}
    </header>`;
  }
  // Stage bar: one row of buttons with a chevron between them (drawn in CSS).
  function stepper(meta, current) {
    const i = Math.max(0, meta.stages.findIndex((s) => s.slug === current));
    return `<nav class="mdl-stepper" aria-label="${esc(t('stagesNav'))}"><ol>` + meta.stages.map((s, k) =>
      `<li class="${k < i ? 'is-done' : ''}"><a href="${href(meta.id, s.slug)}"${s.slug === current ? ' aria-current="step"' : ''}>${esc(stageName(s.slug))}</a></li>`).join('') + '</ol></nav>';
  }

  function renderStudy(meta, stage, openAnchor) {
    const title = L(meta.title);
    crumbs([]);
    document.title = `${stageName(stage.slug)} · ${title} · Orbit-U`;
    // The whole summary (and the key points) is one block, clamped to a few
    // lines with a fade; the "Read more / Show less" button always sits under it.
    const points = (stage.points || []).length
      ? `<ul class="mdl-points">${stage.points.map((p) => `<li>${md(p).replace(/^<p>|<\/p>$/g, '')}</li>`).join('')}</ul>` : '';
    const summary = `<div class="mdl-clamp" id="stageSummary"><div class="mdl-prose mdl-lead">${md(stage.summary)}</div>${points}</div>
      <button class="mdl-more-btn" type="button" aria-expanded="false" aria-controls="stageSummary" hidden><span>${esc(t('more'))}</span><i aria-hidden="true"></i></button>`;
    let extra = '';
    if (stage.slug === 'modeling') extra = modelCards(meta);
    if (stage.slug === 'evaluation') extra = resultsBlock(meta, null) + decisionBlock(meta);
    const secs = stage.sections.map((s) => `
      <details class="mdl-sec${s.aux ? ' is-aux' : ''}" data-anchor="${esc(s.anchor)}" id="sec-${esc(s.anchor)}">
        <summary><span class="mdl-sec-n">${s.aux ? esc(t('appendix')) : `${esc(t('chapter'))} ${esc(s.anchor)}`}</span><span class="mdl-sec-t">${esc(s.title)}</span></summary>
        <div class="mdl-sec-body"><p class="mdl-loading">${esc(t('loading'))}</p></div>
      </details>`).join('');
    $('#view').innerHTML = `
      ${studyHeader(meta)}
      ${stepper(meta, stage.slug)}
      <section class="mdl-stage" aria-labelledby="stageTitle">
        <h2 class="mdl-h2" id="stageTitle">${esc(stageName(stage.slug))}</h2>
        ${summary}
        ${extra}
        <h3 class="mdl-h3 mdl-secs-h">${esc(t('sections'))}</h3>
        <div class="mdl-secs">${secs}</div>
      </section>`;
    wireClamp();
    $$('.mdl-sec').forEach((d) => d.addEventListener('toggle', () => {
      if (d.open) fillSection(meta, stage, d);
      // keep the address in step with what is open, without a new history entry
      const want = d.open ? href(meta.id, stage.slug, d.dataset.anchor) : href(meta.id, stage.slug);
      if (d.open || parse().sub === d.dataset.anchor) { history.replaceState(null, '', want); last = parse(); }
    }));
  }

  function wireClamp() {
    const box = $('#stageSummary'), btn = $('.mdl-more-btn');
    if (!box || !btn) return;
    if (box.scrollHeight <= box.clientHeight + 8) { box.classList.add('is-open'); return; }  // short: nothing to hide
    btn.hidden = false;
    btn.addEventListener('click', () => {
      const open = !box.classList.contains('is-open');
      box.classList.toggle('is-open', open);
      btn.setAttribute('aria-expanded', String(open));
      btn.firstElementChild.textContent = open ? t('less') : t('more');
      if (!open && box.getBoundingClientRect().top < 90) box.scrollIntoView({ block: 'start' });
    });
  }

  function openSection(anchor, scroll) {
    const d = document.getElementById('sec-' + anchor);
    if (!d) return;
    d.open = true;
    if (scroll) requestAnimationFrame(() => d.scrollIntoView({ block: 'start' }));
  }

  async function fillSection(meta, stage, d) {
    if (d.dataset.filled) return;
    d.dataset.filled = '1';
    const body = $('.mdl-sec-body', d);
    try {
      const data = await getJSON(`${meta.id}/${stage.file}`);
      const sec = data.sections.find((s) => s.anchor === d.dataset.anchor);
      const mdCells = sec.cells.filter((c) => c.t === 'md');
      const codeCells = sec.cells.filter((c) => c.t !== 'md');
      body.innerHTML = (sec.note ? `<div class="mdl-prose mdl-note">${md(sec.note)}</div>` : '')
        + mdCells.map((c) => `<div class="nb-md">${c.html}</div>`).join('')
        + cellsBlock(meta.id, codeCells, sec.title);
    } catch (e) {
      console.error(e);
      delete d.dataset.filled;
      body.innerHTML = `<p class="mdl-error" role="alert">${esc(t('err'))}</p>`;
    }
  }

  // Notebook cells on the page: figures appear right away; the code and its
  // text/table output open in a modal ("View code") with a copy button per cell.
  const cellStore = new Map();
  function cellsBlock(sid, cells, title) {
    const prose = cells.filter((c) => c.t === 'md').map((c) => `<div class="nb-md">${c.html}</div>`).join('');
    const code = cells.filter((c) => c.t !== 'md');
    const figs = code.flatMap((c) => (c.out || []).filter((o) => o.t === 'img').map((o) => {
      const src = asset(sid, o.src);
      return `<a class="nb-fig" href="${src}" target="_blank" rel="noopener" title="${esc(t('openImg'))}"><img src="${src}" width="${o.w}" height="${o.h}" loading="lazy" decoding="async" alt="${esc(t('imgAlt')(c.i))}"></a>`;
    }));
    const withCode = code.filter((c) => c.src || (c.out || []).some((o) => o.t !== 'img'));
    let btn = '';
    if (withCode.length) {
      const id = 'c' + Math.random().toString(36).slice(2, 9);
      cellStore.set(id, { sid, title, cells: withCode });
      btn = `<button class="mdl-cells-btn" type="button" aria-haspopup="dialog" data-cells="${id}">${ICON.code}<span>${esc(t('viewCode')(withCode.length))}</span></button>`;
    }
    return prose + (figs.length ? `<div class="nb-figs">${figs.join('')}</div>` : '') + btn;
  }

  let modal = null;
  function openCode(id, opener) {
    const entry = cellStore.get(id);
    if (!entry) return;
    if (!modal) {
      modal = document.createElement('dialog');
      modal.className = 'mdl-modal';
      modal.setAttribute('aria-labelledby', 'mdlModalTitle');
      document.body.appendChild(modal);
      // Tutup lewat efek TV mati (auth.js TvFx), termasuk Esc.
      const closeModal = () => (window.TvFx ? TvFx.closeDialog(modal) : modal.close());
      if (window.TvFx) TvFx.bindDialog(modal);
      modal.addEventListener('click', (e) => {
        if (e.target === modal) closeModal();                        // backdrop
        const x = e.target.closest('.mdl-modal-x'); if (x) closeModal();
        const cp = e.target.closest('.nb-copy'); if (cp) copyCell(cp);
      });
      modal.addEventListener('close', () => {
        document.body.classList.remove('has-modal');
        if (modal._opener) modal._opener.focus();
      });
    }
    modal._cells = entry.cells;
    modal._opener = opener;
    modal.innerHTML = `<div class="mdl-modal-in">
      <header class="mdl-modal-head">
        <div><p class="mdl-modal-k">${esc(t('codeOf'))}</p><h2 id="mdlModalTitle">${esc(entry.title || '')}</h2></div>
        <button class="mdl-modal-x" type="button" aria-label="${esc(t('close'))}"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg></button>
      </header>
      <div class="mdl-modal-body">${entry.cells.map((c, k) => renderCell(c, k)).join('')}</div>
    </div>`;
    document.body.classList.add('has-modal');
    modal.showModal();
    if (window.TvFx) TvFx.on(modal);
    $('.mdl-modal-x', modal).focus();
  }
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('.mdl-cells-btn[data-cells]');
    if (btn) openCode(btn.dataset.cells, btn);
  });

  async function copyCell(btn) {
    const src = modal._cells[+btn.dataset.k].src || '';
    let ok = false;
    try { await navigator.clipboard.writeText(src); ok = true; } catch {
      const ta = document.createElement('textarea');
      ta.value = src; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;opacity:0';
      modal.appendChild(ta); ta.select();
      try { ok = document.execCommand('copy'); } catch { ok = false; }
      ta.remove();
    }
    if (!ok) return;
    const label = btn.lastElementChild;
    label.textContent = t('copied'); btn.classList.add('is-done');
    clearTimeout(btn._t);
    btn._t = setTimeout(() => { label.textContent = t('copy'); btn.classList.remove('is-done'); }, 1600);
  }

  const COPY_ICO = '<svg class="mdl-ico" viewBox="0 0 16 16" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M10.5 3.5v-.5A1.5 1.5 0 0 0 9 1.5H4A1.5 1.5 0 0 0 2.5 3v5A1.5 1.5 0 0 0 4 9.5h.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';
  function renderCell(c, k) {
    const copy = c.src ? `<button class="nb-copy" type="button" data-k="${k}">${COPY_ICO}<span>${esc(t('copy'))}</span></button>` : '';
    const head = `<div class="nb-head" title="${esc(t('cell'))} ${c.i}"><span>In [${c.n ?? ' '}]</span>${c.partial ? `<span class="nb-partial">${esc(t('partial'))}</span>` : ''}${copy}</div>`;
    const code = c.src ? `<pre class="nb-code"><code>${highlight(c.src)}</code></pre>` : '';
    const outs = (c.out || []).map((o) => {
      if (o.t === 'text') return `<pre class="nb-out">${esc(o.text)}</pre>`;
      if (o.t === 'err') return `<pre class="nb-out nb-err">${esc(o.text)}</pre>`;
      if (o.t === 'table') return `<div class="nb-table">${o.html}</div>`;
      return '';
    }).join('');
    return `<figure class="nb-cell">${head}${code}${outs ? `<div class="nb-outs">${outs}</div>` : ''}</figure>`;
  }

  // ------------------------------------------------------------- model cards
  function rowsOf(meta, m) {
    const rows = (meta.results.rows || []).filter((r) => (m.rows || []).includes(r.model));
    return rows;
  }
  function primaryCol(meta) {
    return (meta.results.columns || []).find((c) => c.key === meta.results.primary);
  }
  function cardMetric(meta, m) {
    const col = primaryCol(meta);
    const vals = rowsOf(meta, m).map((r) => r[col.key]);
    if (!vals.length) return '';
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const v = lo === hi ? fmt(lo, col.digits) : `${fmt(lo, col.digits)}–${fmt(hi, col.digits)}`;
    return `<span class="mdl-mc-metric"><span>${esc(L(col.label))}</span><b>${v}</b></span>`;
  }
  function modelCards(meta) {
    return `<h3 class="mdl-h3">${esc(t('modelsTitle'))}</h3><div class="mdl-mcards">` + meta.models.map((m) => `
      <a class="mdl-mcard${m.deployed ? ' is-deployed' : ''}" href="${href(meta.id, 'modeling', m.slug)}" title="${esc(L(m.card))}">
        <span class="mdl-mc-kind">${esc(t('kinds')[m.kind] || m.kind)}${m.deployed ? ` · <span class="mdl-badge">${esc(t('deployed'))}</span>` : ''}</span>
        <span class="mdl-mc-name">${esc(m.name)} <span class="mdl-mc-go" aria-hidden="true">→</span></span>
        ${cardMetric(meta, m)}
      </a>`).join('') + '</div>';
  }

  // ------------------------------------------------------------- results
  function niceStep(max, n = 5) {
    const raw = max / n, p = 10 ** Math.floor(Math.log10(raw));
    return [1, 2, 2.5, 5, 10].map((k) => k * p).find((s) => s >= raw);
  }
  function resultsBlock(meta, highlight) {
    const R = meta.results;
    if (!R || !R.rows) return '';
    const col = primaryCol(meta);
    const low = col.better === 'low';
    const rows = [...R.rows].sort((a, b) => low ? a[col.key] - b[col.key] : b[col.key] - a[col.key]);
    const hi = (r) => highlight ? highlight.includes(r.model) : !!r.deployed;
    const top = Math.max(...rows.map((r) => (r.ci ? r.ci[1] : r[col.key])));
    let max, step;
    if (!low && top <= 1) { max = 1; step = 0.2; } else { step = niceStep(top); max = Math.ceil(top / step) * step; }
    const pct = (v) => `${Math.max(0, Math.min(100, (v / max) * 100))}%`;
    const ticks = []; for (let v = 0; v <= max + 1e-9; v += step) ticks.push(v);
    const grid = ticks.map((v) => `<b style="left:${pct(v)}"></b>`).join('');
    const label = L(col.label);
    const chartRows = rows.map((r) => {
      const v = r[col.key];
      const tip = `${r.model}: ${fmt(v, col.digits)}${r.ci ? ` · ${t('ci')} ${fmt(r.ci[0], col.digits)}–${fmt(r.ci[1], col.digits)}` : ''} · ${t('kinds')[r.kind] || r.kind}`;
      return `<li class="mdl-ch-row${hi(r) ? ' is-hl' : ''}" tabindex="0" data-tip="${esc(tip)}">
        <span class="mdl-ch-label">${esc(r.model)}${r.deployed ? ` <span class="mdl-badge">${esc(t('deployed'))}</span>` : ''}</span>
        <span class="mdl-ch-track">${grid}${r.ci ? `<i class="mdl-ch-ci" style="left:${pct(r.ci[0])};width:calc(${pct(r.ci[1])} - ${pct(r.ci[0])})"></i>` : ''}<i class="mdl-ch-dot" style="left:${pct(v)}"></i></span>
        <span class="mdl-ch-val">${fmt(v, col.digits)}</span>
      </li>`;
    }).join('');
    const axis = `<div class="mdl-ch-axis" aria-hidden="true"><span></span><span class="mdl-ch-ticks">${ticks.map((v) => `<span style="left:${pct(v)}">${fmt(v, step < 1 ? 1 : 0)}</span>`).join('')}</span><span></span></div>`;
    // table: best value per column in bold
    const best = {};
    for (const c of R.columns) {
      const vals = R.rows.map((r) => r[c.key]).filter((v) => v != null);
      best[c.key] = c.better === 'low' ? Math.min(...vals) : Math.max(...vals);
    }
    const table = `<div class="mdl-table-wrap"><table class="mdl-table">
      <caption>${esc(L(R.period))}</caption>
      <thead><tr><th scope="col">Model</th>${R.columns.map((c) => `<th scope="col">${esc(L(c.label))}<span class="mdl-dim">${c.better === 'low' ? ' ↓' : ' ↑'}</span></th>`).join('')}</tr></thead>
      <tbody>${R.rows.map((r) => `<tr${hi(r) ? ' class="is-hl"' : ''}><th scope="row">${esc(r.model)}${r.deployed ? ` <span class="mdl-badge">${esc(t('deployed'))}</span>` : ''}<span class="mdl-dim mdl-kind"> ${esc(t('kinds')[r.kind] || r.kind)}</span></th>${R.columns.map((c) => {
        const v = r[c.key]; const s = fmt(v, c.digits);
        return `<td>${v === best[c.key] ? `<strong>${s}</strong>` : s}</td>`;
      }).join('')}</tr>`).join('')}</tbody></table></div>`;
    return `<section class="mdl-results" aria-label="${esc(t('results'))}">
      <figure class="mdl-chart">
        <figcaption><b>${esc(t('chartTitle')(label))}</b> <span class="mdl-dim">${esc(low ? t('lower') : t('higher'))}</span></figcaption>
        <ul class="mdl-ch-rows">${chartRows}</ul>
        ${axis}
        <p class="mdl-hint">${esc(L(R.ci_note))}</p>
      </figure>
      <details class="mdl-more mdl-more-table"><summary data-more="${esc(t('showTable'))}" data-less="${esc(t('less'))}"></summary>${table}</details>
    </section>`;
  }
  function decisionBlock(meta) {
    const sig = (meta.significance || []).map((s) => `<li>${md(s).replace(/^<p>|<\/p>$/g, '')}</li>`).join('');
    return (L(meta.decision) ? `<div class="mdl-decision"><h3 class="mdl-h3">${esc(t('decision'))}</h3><div class="mdl-prose">${md(meta.decision)}</div></div>` : '')
      + (sig ? `<details class="mdl-more"><summary data-more="${esc(t('significance'))}" data-less="${esc(t('significance'))}"></summary><ul class="mdl-points">${sig}</ul></details>` : '');
  }
  function rankLine(meta, m) {
    const col = primaryCol(meta);
    const rows = [...meta.results.rows].sort((a, b) => col.better === 'low' ? a[col.key] - b[col.key] : b[col.key] - a[col.key]);
    const mine = rowsOf(meta, m);
    if (mine.length !== 1) return '';
    return `<p class="mdl-rank">${esc(t('rank')(rows.indexOf(mine[0]) + 1, rows.length, L(col.label)))}</p>`;
  }

  // ------------------------------------------------------------- model page
  function renderModel(meta, m, step) {
    const title = L(meta.title);
    crumbs([]);
    document.title = `${m.name} · ${title} · Orbit-U`;
    const i = m.steps.indexOf(step);
    const letters = 'abcdef';
    const tabs = `<nav class="mdl-substeps" aria-label="${esc(t('stepsNav'))}"><ol>` + m.steps.map((s, k) =>
      `<li><a href="${href(meta.id, 'modeling', m.slug, s)}"${s === step ? ' aria-current="step"' : ''}><span class="mdl-step-n">${letters[k]}</span><span class="mdl-step-t">${esc(t('steps')[s])}</span></a></li>`).join('') + '</ol></nav>';
    // Model switcher at the top: every model of the study, same sub-step kept,
    // so two models can be compared step by step; "All models" goes back to the cards.
    const switcher = `<nav class="mdl-mswitch" aria-label="${esc(t('otherModels'))}">
        <a class="mdl-mswitch-all" href="${href(meta.id, 'modeling')}"><span aria-hidden="true">←</span> ${esc(t('allModels'))}</a>
        <ol>${meta.models.map((o) => `<li><a href="${href(meta.id, 'modeling', o.slug, step)}"${o.slug === m.slug ? ' aria-current="page"' : ''}${o.deployed ? ` title="${esc(t('deployed'))}"` : ''}>${esc(o.name)}${o.deployed ? '<i class="mdl-mswitch-dot" aria-hidden="true"></i>' : ''}</a></li>`).join('')}</ol>
      </nav>`;
    const prev = i > 0 ? `<a class="btn btn-ghost" href="${href(meta.id, 'modeling', m.slug, m.steps[i - 1])}">← ${letters[i - 1]}. ${esc(t('steps')[m.steps[i - 1]])}</a>` : '<span></span>';
    const next = i < m.steps.length - 1 ? `<a class="btn btn-ghost" href="${href(meta.id, 'modeling', m.slug, m.steps[i + 1])}">${letters[i + 1]}. ${esc(t('steps')[m.steps[i + 1]])} →</a>` : '<span></span>';
    $('#view').innerHTML = `
      ${studyHeader(meta)}
      ${stepper(meta, 'modeling')}
      <section class="mdl-model" aria-labelledby="modelTitle">
        ${switcher}
        <p class="mdl-stage-kicker">${esc(t('kinds')[m.kind] || m.kind)}</p>
        <h2 class="mdl-h2" id="modelTitle">${esc(m.name)}${m.deployed ? ` <span class="mdl-badge mdl-badge-lg">${esc(t('deployed'))}</span>` : ''}</h2>
        <p class="mdl-sub mdl-dim">${esc(L(m.card))}</p>
        ${tabs}
        <div class="mdl-step" id="stepBody"><p class="mdl-loading">${esc(t('loading'))}</p></div>
        <div class="mdl-pager">${prev}${next}</div>
      </section>`;
    getJSON(`${meta.id}/${m.file}`).then((data) => {
      const s = data.steps.find((x) => x.slug === step);
      const body = $('#stepBody');
      if (!body) return;
      const facts = (s.facts || []).length
        ? `<dl class="mdl-facts">${s.facts.map((f) => `<div><dt>${esc(L(f.label))}</dt><dd>${factValue(f.value)}</dd></div>`).join('')}</dl>` : '';
      const res = step === 'results' ? rankLine(meta, m) + resultsBlock(meta, m.rows) : '';
      const cells = (s.cells || []).length ? cellsBlock(meta.id, s.cells, `${m.name} · ${t('steps')[step]}`) : '';
      // A note shared by several models (e.g. common training setup) only on the concept step.
      const shared = step === 'concept' && m.shared ? `<p class="mdl-hint">${esc(L(m.shared))}</p>` : '';
      body.innerHTML = `<h3 class="mdl-h3">${letters[i]}. ${esc(t('steps')[step])}</h3>
        <div class="mdl-prose">${md(s.text)}</div>${shared}${facts}${res}${cells}`;
    }).catch((e) => {
      console.error(e);
      const body = $('#stepBody');
      if (body) body.innerHTML = `<p class="mdl-error" role="alert">${esc(t('err'))}</p>`;
    });
  }

  // ------------------------------------------------------------- tooltip
  const tip = $('#tip');
  function showTip(row) {
    tip.textContent = row.dataset.tip;
    tip.hidden = false;
    const r = row.querySelector('.mdl-ch-dot').getBoundingClientRect();
    const w = tip.offsetWidth;
    tip.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.left + r.width / 2 - w / 2))}px`;
    tip.style.top = `${r.top + window.scrollY - tip.offsetHeight - 10}px`;
  }
  const hideTip = () => { tip.hidden = true; };
  document.addEventListener('pointerover', (e) => { const row = e.target.closest('.mdl-ch-row'); if (row) showTip(row); });
  document.addEventListener('pointerout', (e) => { const row = e.target.closest('.mdl-ch-row'); if (row && !row.contains(e.relatedTarget)) hideTip(); });
  document.addEventListener('focusin', (e) => { const row = e.target.closest('.mdl-ch-row'); if (row) showTip(row); else hideTip(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') hideTip(); });
  window.addEventListener('scroll', hideTip, { passive: true });

  // ------------------------------------------------------------- start
  $('#langToggle').addEventListener('click', () => {
    lang = lang === 'id' ? 'en' : 'id';
    store.set('orbitu.lang', lang);
    applyStatic();
    const open = $$('.mdl-sec[open]').map((d) => d.dataset.anchor);
    route().then(() => open.forEach((a) => openSection(a, false)));
  });
  // ------------------------------------------------------------- navbar + stage bar
  // On a study page there are two sticky bars: the navbar (top 18px) and the
  // stage bar under it (top 84px). Once the bar has scrolled to where it would
  // meet the navbar's line, the navbar folds into its logo circle on the bar's
  // left cap (CSS: body.mdl-merged in models.css); scrolling back up unfolds it.
  // Pointing at (or tabbing into) the folded logo "peeks": the two bars split
  // back to their own places until the pointer leaves the band they occupy.
  // Desktop only: under 901px the navbar is a full-width bar with its own menu.
  const navZone = $('.floatnav-zone');
  const nav = $('.floatnav', navZone);
  const wide = window.matchMedia('(min-width: 901px)');
  const NAV_TOP = 18;
  const BAR_TOP = 84;  // .mdl-stepper's sticky top when the bars are apart
  let navTick = 0;
  let peek = false;
  function setPeek(on) {
    if (peek === on) return;
    peek = on;
    syncNav(false);
  }
  nav.addEventListener('pointerenter', () => { if (document.body.classList.contains('mdl-merged')) setPeek(true); });
  nav.addEventListener('focusin', () => { if (document.body.classList.contains('mdl-merged')) setPeek(true); });
  nav.addEventListener('focusout', (e) => { if (!nav.contains(e.relatedTarget) && !nav.matches(':hover')) setPeek(false); });
  // The band: from the top of the window to just under the stage bar at 84px.
  // Moving down into the page (or out of the window) folds the bars together again.
  document.addEventListener('pointermove', (e) => {
    if (!peek || nav.contains(document.activeElement)) return;
    const bar = $('.mdl-stepper');
    const bottom = BAR_TOP + (bar ? bar.offsetHeight : 0) + 16;
    if (e.clientY > bottom) setPeek(false);
  }, { passive: true });
  document.documentElement.addEventListener('pointerleave', () => { if (!nav.contains(document.activeElement)) setPeek(false); });
  function syncNav(still) {
    navTick = 0;
    const body = document.body;
    if (!wide.matches) {
      body.classList.remove('mdl-navjs', 'mdl-merged');
      return;
    }
    if (still || !body.classList.contains('mdl-navjs')) body.classList.add('mdl-nav-still');
    const bar = $('.mdl-stepper');
    const head = bar && bar.previousElementSibling;
    let merged = false;
    if (head) {
      // where the bar would sit if it were not sticky
      const natural = head.getBoundingClientRect().bottom + parseFloat(getComputedStyle(head).marginBottom || 0);
      merged = natural < NAV_TOP;
    }
    if (!merged) peek = false;  // back near the top: nothing left to peek at
    merged = merged && !peek;
    body.classList.toggle('mdl-merged', merged);
    // centred when expanded (nav.scrollWidth is its full width even while folded),
    // or on the bar's left edge when merged
    const x = merged ? bar.getBoundingClientRect().left
      : Math.max(0, (navZone.clientWidth - Math.min(nav.scrollWidth, 1080)) / 2);
    body.style.setProperty('--mdl-nav-x', `${Math.round(x)}px`);
    body.style.setProperty('--mdl-nav-h', `${nav.offsetHeight}px`);
    body.classList.add('mdl-navjs');
    if (body.classList.contains('mdl-nav-still')) {
      requestAnimationFrame(() => requestAnimationFrame(() => body.classList.remove('mdl-nav-still')));
    }
  }
  const queueNav = () => { if (!navTick) navTick = requestAnimationFrame(() => syncNav(false)); };
  window.addEventListener('scroll', queueNav, { passive: true });
  window.addEventListener('resize', () => syncNav(true));

  window.addEventListener('hashchange', route);
  // Kartu 1:1 di blok Starter Kit: tahap-tahap kit, berganti tiap 1,5 detik.
  function initKitCard() {
    const card = document.getElementById('kcSq');
    if (!card) return;
    // Duotone icons (48 px grid): .f = translucent fill, .a = bright accent; colours in models.css (.kc-sq-ico).
    const P = '<svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">';
    const STAGES = [
      ['Check data', P + '<rect class="f" x="8" y="6" width="26" height="34" rx="4"/><path d="M14 16h14M14 23h10M14 30h7"/><circle class="a" cx="34" cy="34" r="9"/><path class="k" d="M30 34l3 3 5-6"/></svg>'],
      ['Exploratory analysis', P + '<path d="M6 40h36"/><rect class="f" x="9" y="26" width="6" height="14" rx="1.5"/><rect class="f" x="19" y="16" width="6" height="24" rx="1.5"/><rect class="f" x="29" y="21" width="6" height="19" rx="1.5"/><path d="M8 20l9-8 8 5 13-9" /><circle class="a" cx="38" cy="8" r="2.5"/></svg>'],
      ['Baselines', P + '<path d="M6 38h36" opacity=".5"/><path class="f" d="M6 30h36v8H6z" stroke="none"/><path d="M6 30h36" stroke-dasharray="4 4"/><path d="M6 22c6-6 10 4 16-2s10-8 20-4"/><circle class="a" cx="42" cy="16" r="2.5"/></svg>'],
      ['Random Forest', P + '<path class="f" d="M16 6l9 13h-5l7 10H5l7-10H7z"/><path d="M16 29v11"/><path class="f" d="M34 12l7 10h-4l5 8H25l5-8h-4z"/><path d="M34 30v10M4 40h40"/></svg>'],
      ['LSTM', P + '<path class="f" d="M4 40V30l8-8 8 6 8-14 8 6 8-8v28z" stroke="none"/><path d="M4 30l8-8 8 6 8-14 8 6 8-8"/><circle class="a" cx="28" cy="14" r="3"/><circle cx="12" cy="22" r="2"/><circle cx="36" cy="20" r="2"/></svg>'],
      ['ContextCNN', P + '<rect class="f" x="4" y="14" width="18" height="18" rx="2"/><rect class="f" x="15" y="9" width="18" height="18" rx="2"/><rect x="26" y="4" width="18" height="18" rx="2"/><path d="M26 13h18M35 4v18" opacity=".6"/><circle class="a" cx="35" cy="13" r="3"/></svg>'],
      ['Temporal Transformer', P + '<circle class="f" cx="24" cy="24" r="7"/><circle cx="8" cy="10" r="3.5"/><circle cx="40" cy="10" r="3.5"/><circle cx="8" cy="38" r="3.5"/><circle cx="40" cy="38" r="3.5"/><path d="M11 12l8 7M37 12l-8 7M11 36l8-7M37 36l-8-7"/><circle class="a" cx="24" cy="24" r="2.5"/></svg>'],
      ['Evaluation', P + '<circle class="f" cx="24" cy="24" r="17"/><circle cx="24" cy="24" r="10"/><circle class="a" cx="24" cy="24" r="3"/><path d="M24 4v6M24 38v6M4 24h6M38 24h6"/></svg>'],
    ];
    const $ = (id) => document.getElementById(id);
    const body = $('kcBody'), bar = $('kcBar');
    $('kcOf').textContent = '/ ' + String(STAGES.length).padStart(2, '0');
    let i = 0;
    function show() {
      const [name, ico] = STAGES[i];
      $('kcN').textContent = String(i + 1).padStart(2, '0');
      $('kcName').textContent = name;
      $('kcIco').innerHTML = ico;
      const head = body.previousElementSibling;
      body.classList.remove('kc-in'); head.classList.remove('kc-in'); bar.classList.remove('run');
      void body.offsetWidth;
      body.classList.add('kc-in'); head.classList.add('kc-in'); bar.classList.add('run');
      i = (i + 1) % STAGES.length;
    }
    show();
    setInterval(show, 1500);
  }

  initKitCard();
  applyStatic();
  route();
  checkHealth();
  setInterval(checkHealth, 15000);
})();
