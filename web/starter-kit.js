// web/starter-kit.js — the Starter Kit page (web/starter-kit.html).
//
// Reads web/starter-kit/manifest.json (built by scripts/build_starter_kit.py
// from starter_kit/manifest.toml) and renders:
//   - the "which data for which component" table,
//   - the component picker: ticking a component ticks everything it depends on
//     (marked "needed by ..."), the kit core is always in,
//   - "Download selected": fetches web/starter-kit/files.json once and builds a
//     ZIP in the browser (deflate via CompressionStream where available, else
//     stored), with the same top folder as the full ZIP so both can be unzipped
//     into one place. No /api call, no login (DOCS/DECISIONS.md D34).
//
// Page text is English; the ID toggle (shared with Home and Models through
// localStorage 'orbitu.lang') translates only the navbar and footer.
(() => {
  'use strict';

  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const BASE = 'starter-kit/';
  const icon = (name) => (typeof ICONS !== 'undefined' && ICONS[name]) || '';
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // ------------------------------------------------------------------ i18n (navbar, footer)
  const T = {
    en: {
      skip: 'Skip to content', 'nav.home': 'Home', 'nav.create': 'Create Dataset', 'nav.catalog': 'Dataset Catalog',
      'nav.live': 'Live Monitoring', 'nav.models': 'Models', 'nav.kit': 'Starter Kit',
      'foot.product': 'Product', 'foot.credits': 'Data & credits',
      'foot.code': 'Notebooks and apps: MIT licence, by their authors', toggle: 'Bahasa Indonesia',
      'status.connecting': 'Connecting...', 'status.ok': 'Connected', 'status.degraded': 'Database issue',
      'status.down': 'Disconnected',
    },
    id: {
      skip: 'Langsung ke konten', 'nav.home': 'Beranda', 'nav.create': 'Buat Dataset', 'nav.catalog': 'Katalog Dataset',
      'nav.live': 'Pemantauan Live', 'nav.models': 'Model', 'nav.kit': 'Starter Kit',
      'foot.product': 'Produk', 'foot.credits': 'Data & kredit',
      'foot.code': 'Notebook dan aplikasi: lisensi MIT, milik penulisnya', toggle: 'English',
      'status.connecting': 'Menghubungkan...', 'status.ok': 'Terhubung', 'status.degraded': 'Masalah database',
      'status.down': 'Terputus',
    },
  };
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  };
  let lang = store.get('orbitu.lang') || ((navigator.language || '').toLowerCase().startsWith('id') ? 'id' : 'en');
  const t = (k) => T[lang][k];

  function applyStatic() {
    // The page body stays English, so <html lang> only changes inside the nav and footer.
    $$('[data-i18n]').forEach((el) => {
      const v = T[lang][el.dataset.i18n];
      if (typeof v === 'string') { el.textContent = v; el.lang = lang; }
    });
    const btn = $('#langToggle');
    btn.textContent = lang === 'id' ? 'EN' : 'ID';
    btn.setAttribute('aria-label', t('toggle'));
    $('#year').textContent = String(new Date().getFullYear());
    renderHealth();
  }
  $('#langToggle').addEventListener('click', () => {
    lang = lang === 'id' ? 'en' : 'id';
    store.set('orbitu.lang', lang);
    applyStatic();
  });

  // ------------------------------------------------------------------ status dot
  let health = null;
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

  // ------------------------------------------------------------------ icons in static markup
  function fillIcons(root = document) {
    $$('[data-icon]', root).forEach((el) => { if (!el.firstChild) el.innerHTML = icon(el.dataset.icon); });
  }

  // ------------------------------------------------------------------ manifest helpers
  let M = null;           // manifest.json
  let C = {};             // id -> component
  const chosen = new Set();  // components ticked by the user (not their dependencies)

  const kb = (b) => `${Math.max(1, Math.round(b / 1024))} KB`;
  const GROUPS = [
    { id: 'base', title: 'Always included and added for you', kinds: ['core', 'infra'] },
    { id: 'eda', title: 'Exploration', tasks: ['eda'] },
    { id: 'timeseries', title: 'Time series: flooded area at the next observation', tasks: ['timeseries'] },
    { id: 'pixelmap', title: 'Pixel map: water pixels at the next observation', tasks: ['pixelmap'] },
  ];
  const groupOf = (c) => GROUPS.find((g) => (g.kinds && g.kinds.includes(c.kind)) || (g.tasks && g.tasks.includes(c.task) && !['core', 'infra'].includes(c.kind)));
  const LABELS = { s1_vv: 'Sentinel-1', s1_vh: 'Sentinel-1', modis_flood: 'MODIS' };
  const REQ = { 'requirements/core.txt': 'core', 'requirements/eda.txt': 'statsmodels',
    'requirements/tabular.txt': 'scikit-learn', 'requirements/dl.txt': 'PyTorch' };

  function effective() {
    const out = new Set(['core']);
    chosen.forEach((id) => C[id].closure.forEach((d) => out.add(d)));
    return out;
  }
  // Which chosen components pull `id` in (empty if it is chosen itself or not needed).
  function neededBy(id) {
    return [...chosen].filter((c) => c !== id && C[c].closure.includes(id)).map((c) => C[c].title);
  }
  function needsOf(c) {
    // the strictest need along the dependency chain
    let obs = 0; let grid = null; const labels = new Set(); let gpu = 'no';
    const rank = { no: 0, optional: 1, recommended: 2 };
    c.closure.forEach((d) => {
      const n = C[d].needs || {};
      if (n.min_obs) obs = Math.max(obs, n.min_obs);
      if (n.min_grid_px) grid = Math.max(grid || 0, n.min_grid_px === 'patch' ? M.patch_min_px : n.min_grid_px);
      (n.label_any || []).forEach((l) => labels.add(LABELS[l] || l));
      if (rank[C[d].gpu] > rank[gpu]) gpu = C[d].gpu;
    });
    const reqs = [...new Set(c.closure.flatMap((d) => C[d].requirements))];
    return { obs, grid, labels: [...labels], gpu, reqs };
  }

  // ------------------------------------------------------------------ data table
  function renderNeeds() {
    const list = M.components.filter((c) => !['core', 'infra'].includes(c.kind));
    const labelOf = (n) => (n.labels.length ? n.labels.join(' or ') : 'any source');
    const labels = new Set(list.map((c) => labelOf(needsOf(c))));
    const oneLabel = labels.size === 1 ? [...labels][0] : null;   // same for all: say it once
    const rows = list.map((c) => {
      const n = needsOf(c);
      const gpu = { no: 'No', optional: 'Optional', recommended: 'Recommended' }[n.gpu] || n.gpu;
      const pk = n.reqs.map((r) => REQ[r] || r.replace(/^requirements\//, '')).filter((x) => x !== 'core');
      const kind = c.kind === 'model' ? 'model' : c.kind === 'task' ? 'task' : 'stage';
      const dash = '<span class="kit-nil">–</span>';
      return `<tr>
        <th scope="row"><span class="kit-cname">${esc(c.title)}</span><span class="kit-kind kit-kind-${kind}">${kind}</span></th>
        ${oneLabel ? '' : `<td data-label="Water label from">${esc(labelOf(n))}</td>`}
        <td data-label="Min. observations" class="kit-num">${n.obs ? `<strong>${n.obs}</strong> dates` : dash}</td>
        <td data-label="Min. grid" class="kit-num">${n.grid ? `<strong>${n.grid} × ${n.grid}</strong> px` : dash}</td>
        <td data-label="GPU"><span class="kit-gpu kit-gpu-${esc(n.gpu)}">${esc(gpu)}</span></td>
        <td data-label="Extra packages">${pk.length ? `<span class="kit-pkgs">${pk.map((x) => `<span class="kit-chip">${esc(x)}</span>`).join('')}</span>` : dash}</td></tr>`;
    }).join('');
    $('#needs').innerHTML = `<table class="mdl-table kit-table">
      <caption>${oneLabel ? `Water label: ${esc(oneLabel)}. ` : ''}A GPU only shortens training.</caption>
      <thead><tr><th scope="col">Component</th>${oneLabel ? '' : '<th scope="col">Water label from</th>'}<th scope="col">Min. observations</th>
      <th scope="col">Min. grid</th><th scope="col">GPU</th><th scope="col">Extra packages</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  }

  // ------------------------------------------------------------------ picker
  function renderPicker() {
    const html = GROUPS.map((g) => {
      const items = M.components.filter((c) => groupOf(c) === g);
      if (!items.length) return '';
      return `<fieldset class="kit-group" data-group="${g.id}"><legend>${esc(g.title)}</legend>${items.map((c) => {
        const base = g.id === 'base';
        const n = needsOf(c);
        const chips = [];
        if (c.kind === 'model') chips.push('model');
        if (n.obs && !base) chips.push(`${n.obs}+ observations`);
        if (c.gpu !== 'no') chips.push(`GPU ${c.gpu}`);
        if (c.notebooks.length) chips.push(`${c.notebooks.length} notebook${c.notebooks.length > 1 ? 's' : ''}`);
        return `<label class="kit-comp${base ? ' is-base' : ''}" data-id="${esc(c.id)}">
          <input type="checkbox" value="${esc(c.id)}"${base ? ' disabled' : ''} aria-describedby="why-${esc(c.id)} sum-${esc(c.id)}">
          <span class="kit-box" aria-hidden="true">${icon('check')}</span>
          <span class="kit-comp-body">
            <span class="kit-comp-title">${esc(c.title)}</span>
            <span class="kit-comp-sum" id="sum-${esc(c.id)}">${esc(c.summary)}</span>
            <span class="kit-chips">${chips.map((x) => `<span class="kit-chip">${esc(x)}</span>`).join('')}</span>
            <span class="kit-why" id="why-${esc(c.id)}"></span>
          </span></label>`;
      }).join('')}</fieldset>`;
    }).join('');
    const host = $('#picker');
    host.innerHTML = html;
    host.addEventListener('change', (e) => {
      const box = e.target.closest('input[type=checkbox]');
      if (!box) return;
      const id = box.value;
      if (box.checked) chosen.add(id); else chosen.delete(id);
      update();
    });

    const presets = [
      ['Everything', () => M.components.filter((c) => c.kind === 'model' || c.kind === 'stage').map((c) => c.id)],
      ['Exploration', () => ['eda']],
      ['Time series', () => ['eda', ...M.components.filter((c) => c.task === 'timeseries').map((c) => c.id)]],
      ['Pixel map', () => ['eda', ...M.components.filter((c) => c.task === 'pixelmap').map((c) => c.id)]],
      ['Core only', () => []],
    ];
    $('#presets').innerHTML = presets.map(([name], i) => `<button type="button" class="kit-preset" data-i="${i}" aria-pressed="false">${esc(name)}</button>`).join('');
    $('#presets').addEventListener('click', (e) => {
      const b = e.target.closest('.kit-preset');
      if (!b) return;
      chosen.clear();
      presets[+b.dataset.i][1]().forEach((id) => chosen.add(id));
      update();
    });
    presetsList = presets;
  }
  let presetsList = [];

  function selection() {
    const eff = effective();
    const ids = M.components.map((c) => c.id).filter((id) => eff.has(id));
    const files = [...new Set(ids.flatMap((id) => C[id].files.concat(C[id].requirements)))];
    return { ids, files };
  }

  function update() {
    const eff = effective();
    $$('.kit-comp').forEach((row) => {
      const id = row.dataset.id;
      const box = $('input', row);
      const by = neededBy(id);
      const base = row.classList.contains('is-base');
      const isChosen = chosen.has(id);
      const auto = eff.has(id) && !isChosen;
      box.checked = eff.has(id);
      // a dependency of something chosen cannot be unticked on its own
      box.disabled = base || (auto && by.length > 0);
      row.classList.toggle('is-on', eff.has(id));
      row.classList.toggle('is-auto', auto);
      const why = $('.kit-why', row);
      if (id === 'core') why.textContent = 'Always included.';
      else if (auto && by.length) why.textContent = `Added: needed by ${by.join(', ')}.`;
      else if (base) why.textContent = 'Added when a component needs it.';
      else why.textContent = '';
    });
    const { ids, files } = selection();
    const bytes = files.reduce((s, f) => s + (fileSizes[f] || 0), 0);
    const models = ids.filter((id) => C[id].kind === 'model').length;
    $('#sumLine').textContent = `${ids.length} component${ids.length > 1 ? 's' : ''}` +
      (models ? `, ${models} model${models > 1 ? 's' : ''}` : '') + `, ${files.length} files` +
      (bytes ? `, about ${kb(bytes)} before compression` : '') + '.';
    const order = Object.keys(REQ);
    const reqs = [...new Set(ids.flatMap((id) => C[id].requirements))]
      .sort((x, y) => (order.indexOf(x) + 1 || 99) - (order.indexOf(y) + 1 || 99));
    const nbs = ids.flatMap((id) => C[id].notebooks).sort();
    $('#sumNb').innerHTML = nbs.map((n) => `<code>${esc(n)}</code>`).join(' ');
    const sel = $('#dlSel');
    sel.disabled = false;
    $('#dlSelText').textContent = chosen.size ? 'Download selected' : 'Download core only';
    // pressed state of the presets
    $$('.kit-preset').forEach((b) => {
      const want = new Set(presetsList[+b.dataset.i][1]());
      b.setAttribute('aria-pressed', String(want.size === chosen.size && [...want].every((x) => chosen.has(x))));
    });
  }

  let fileSizes = {};   // path -> bytes, from manifest.json

  // ------------------------------------------------------------------ ZIP in the browser
  const CRC = (() => {
    const tbl = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
      tbl[n] = c >>> 0;
    }
    return (buf) => {
      let c = 0xFFFFFFFF;
      for (let i = 0; i < buf.length; i++) c = tbl[(c ^ buf[i]) & 0xFF] ^ (c >>> 8);
      return (c ^ 0xFFFFFFFF) >>> 0;
    };
  })();

  async function deflate(data) {
    if (typeof CompressionStream === 'undefined') return null;
    try {
      const s = new Blob([data]).stream().pipeThrough(new CompressionStream('deflate-raw'));
      return new Uint8Array(await new Response(s).arrayBuffer());
    } catch { return null; }
  }

  // Same fixed timestamp as the full ZIP (2026-01-01 00:00), so contents decide equality.
  const DOS_TIME = 0;
  const DOS_DATE = ((2026 - 1980) << 9) | (1 << 5) | 1;

  async function makeZip(entries) {
    const enc = new TextEncoder();
    const parts = [];
    const central = [];
    let offset = 0;
    for (const [name, text] of entries) {
      const nameB = enc.encode(name);
      const raw = enc.encode(text);
      const crc = CRC(raw);
      const z = await deflate(raw);
      const useZ = z && z.length < raw.length;
      const body = useZ ? z : raw;
      const method = useZ ? 8 : 0;
      const lh = new DataView(new ArrayBuffer(30));
      lh.setUint32(0, 0x04034b50, true); lh.setUint16(4, 20, true); lh.setUint16(6, 0x0800, true);
      lh.setUint16(8, method, true); lh.setUint16(10, DOS_TIME, true); lh.setUint16(12, DOS_DATE, true);
      lh.setUint32(14, crc, true); lh.setUint32(18, body.length, true); lh.setUint32(22, raw.length, true);
      lh.setUint16(26, nameB.length, true); lh.setUint16(28, 0, true);
      parts.push(new Uint8Array(lh.buffer), nameB, body);
      const ch = new DataView(new ArrayBuffer(46));
      ch.setUint32(0, 0x02014b50, true); ch.setUint16(4, 0x0314, true); ch.setUint16(6, 20, true);
      ch.setUint16(8, 0x0800, true); ch.setUint16(10, method, true); ch.setUint16(12, DOS_TIME, true);
      ch.setUint16(14, DOS_DATE, true); ch.setUint32(16, crc, true); ch.setUint32(20, body.length, true);
      ch.setUint32(24, raw.length, true); ch.setUint16(28, nameB.length, true);
      ch.setUint32(38, (0o100644 << 16) >>> 0, true); ch.setUint32(42, offset, true);
      central.push(new Uint8Array(ch.buffer), nameB);
      offset += 30 + nameB.length + body.length;
    }
    const cdSize = central.reduce((s, p) => s + p.length, 0);
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true); end.setUint16(8, entries.length, true); end.setUint16(10, entries.length, true);
    end.setUint32(12, cdSize, true); end.setUint32(16, offset, true);
    return new Blob([...parts, ...central, new Uint8Array(end.buffer)], { type: 'application/zip' });
  }

  let bundle = null;
  async function loadBundle() {
    if (!bundle) {
      const r = await fetch(BASE + M.files_bundle, { cache: 'no-cache' });
      if (!r.ok) throw new Error(`files bundle: HTTP ${r.status}`);
      bundle = await r.json();
    }
    return bundle;
  }

  async function downloadSelected() {
    const btn = $('#dlSel');
    const note = $('#dlNote');
    btn.disabled = true;
    note.textContent = 'Building your ZIP…';
    try {
      const b = await loadBundle();
      const { ids, files } = selection();
      const missing = files.filter((f) => !(f in b.files));
      if (missing.length) throw new Error(`missing in bundle: ${missing.join(', ')}`);
      const entries = files.sort().map((f) => [`${b.top_folder}/${f}`, b.files[f]]);
      const blob = await makeZip(entries);
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `orbitu-starter-kit-${ids.length === M.components.length ? 'full' : 'custom'}.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 30000);
      note.textContent = `Ready: ${files.length} files, ${kb(blob.size)}. Unzip it, then follow step 3 above.`;
    } catch (err) {
      console.error(err);
      note.textContent = 'The ZIP could not be built in this browser. Use "Download full kit" instead.';
    } finally {
      btn.disabled = false;
    }
  }

  // ------------------------------------------------------------------ start
  async function start() {
    fillIcons();
    try {
      const r = await fetch(BASE + 'manifest.json', { cache: 'no-cache' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      M = await r.json();
    } catch (err) {
      console.error(err);
      const msg = '<p class="mdl-error">The component list could not be loaded. "Download full kit" still works.</p>';
      $('#needs').innerHTML = msg;
      $('#picker').innerHTML = msg;
      return;
    }
    C = Object.fromEntries(M.components.map((c) => [c.id, c]));
    fileSizes = M.file_bytes || {};
    $('#fullSize').textContent = kb(M.full_zip.bytes);
    renderNeeds();
    renderPicker();
    $('#dlSel').addEventListener('click', downloadSelected);
    // Start with the exploration stage ticked: the first thing anyone runs.
    chosen.add('eda');
    update();
    if (location.hash === '#pick') $('#pick').focus({ preventScroll: true });
  }

  applyStatic();
  start();
  checkHealth();
  setInterval(checkHealth, 15000);
})();
