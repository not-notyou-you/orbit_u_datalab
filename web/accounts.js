// web/accounts.js — halaman Accounts (khusus admin, DOCS/DECISIONS.md D33).
// Dimuat oleh auth.js (data-app) setelah status login diketahui. Server tetap
// yang memutuskan: semua /api/users ditolak 403 untuk non-admin.
(function () {
  'use strict';

  const Auth = window.DatalabAuth;
  const $ = (id) => document.getElementById(id);
  const ICON = {
    plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
    edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>',
    key: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="7.5" cy="15.5" r="4.5"/><path d="M10.7 12.3 21 2M16 7l3 3M14 9l2 2"/></svg>',
    off: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/></svg>',
    on: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
    lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg>',
    prev: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>',
    next: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18l6-6-6-6"/></svg>',
  };

  let users = [];
  const PAGE_SIZE = 5;
  const view = { q: '', sort: '', dir: 1, page: 1 };
  // Kunci urut per kolom header (data-sort di accounts.html).
  const SORT_KEY = {
    name: (u) => (u.display_name || u.username || '').toLowerCase(),
    role: (u) => (u.role === 'admin' ? 0 : 1),
    state: (u) => (u.is_active ? 0 : 1),
    datasets: (u) => u.dataset_count || 0,
    last: (u) => (u.last_login_at ? Date.parse(u.last_login_at) : -Infinity),
    created: (u) => (u.created_at ? Date.parse(u.created_at) : -Infinity),
  };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  async function api(path, opts = {}) {
    const r = await fetch('/api/users' + path, {
      method: opts.method || 'GET',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'DataLab' },
      body: opts.body ? JSON.stringify(opts.body) : undefined,
      cache: 'no-store',
    });
    let data = null;
    try { data = await r.json(); } catch (e) { /* kosong */ }
    if (!r.ok) {
      let msg = (data && data.detail) || ('HTTP ' + r.status);
      if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join('; ');
      const err = new Error(msg);
      err.status = r.status;
      throw err;
    }
    return data;
  }

  function fmtDate(iso) {
    if (!iso) return '<span class="acc-dim">never</span>';
    const d = new Date(iso);
    return esc(d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }));
  }

  // ---------------------------------------------------------------------
  // Render
  // ---------------------------------------------------------------------

  function showGate() {
    $('accGate').classList.remove('hidden');
    $('accMain').classList.add('hidden');
    const signed = !!Auth.user;
    $('accGateText').textContent = signed
      ? 'This page is for administrators. Your account does not have admin access.'
      : 'This page is for administrators. Sign in with an admin account to manage accounts.';
    $('accGateBtn').classList.toggle('hidden', signed);
  }

  async function load() {
    if (!Auth.isAdmin()) { showGate(); return; }
    $('accGate').classList.add('hidden');
    $('accMain').classList.remove('hidden');
    $('accBody').innerHTML = '<tr><td colspan="7" class="acc-dim">Loading…</td></tr>';
    try {
      users = (await api('')).users;
      render();
    } catch (e) {
      if (e.status === 401 || e.status === 403) { showGate(); return; }
      $('accBody').innerHTML = '<tr><td colspan="7" class="acc-err">' + esc(e.message) + '</td></tr>';
    }
  }

  function render() {
    const me = Auth.user && Auth.user.user_id;
    const active = users.filter((u) => u.is_active).length;
    const admins = users.filter((u) => u.is_active && u.role === 'admin').length;
    $('accSummary').textContent = users.length + (users.length === 1 ? ' account' : ' accounts') + ' · ' + active + ' active · ' + admins + ' admin';
    if (!users.length) {
      $('accBody').innerHTML = '<tr><td colspan="7" class="acc-dim">No accounts yet.</td></tr>';
      $('accPager').innerHTML = '';
      return;
    }
    const q = view.q.trim().toLowerCase();
    const list = users.filter((u) =>
      !q || (u.display_name || '').toLowerCase().includes(q) || (u.username || '').toLowerCase().includes(q));
    if (view.sort) {
      const key = SORT_KEY[view.sort];
      list.sort((a, b) => {
        const x = key(a), y = key(b);
        return (x < y ? -1 : x > y ? 1 : 0) * view.dir;
      });
    }
    $('accHead').querySelectorAll('th[aria-sort]').forEach((th) => {
      const k = th.querySelector('[data-sort]').dataset.sort;
      th.setAttribute('aria-sort', k === view.sort ? (view.dir > 0 ? 'ascending' : 'descending') : 'none');
    });
    const pages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
    view.page = Math.min(Math.max(1, view.page), pages);
    const start = (view.page - 1) * PAGE_SIZE;
    renderPager(list.length, pages, start);
    if (!list.length) {
      $('accBody').innerHTML = '<tr><td colspan="7" class="acc-dim">No accounts match the search or filters.</td></tr>';
      return;
    }
    $('accBody').innerHTML = list.slice(start, start + PAGE_SIZE).map((u) => {
      const self = u.user_id === me;
      return '<tr class="' + (u.is_active ? '' : 'is-disabled') + '">' +
        '<td><div class="acc-name">' + esc(u.display_name) + (self ? ' <span class="acc-you">you</span>' : '') + '</div>' +
        '<div class="acc-user">' + esc(u.username) + '</div></td>' +
        '<td><span class="acc-badge role-' + u.role + '">' + (u.role === 'admin' ? 'Admin' : 'User') + '</span></td>' +
        '<td><span class="acc-state ' + (u.is_active ? 'on' : 'off') + '">' + (u.is_active ? 'Active' : 'Disabled') + '</span></td>' +
        '<td class="acc-num">' + u.dataset_count + '</td>' +
        '<td>' + fmtDate(u.last_login_at) + '</td>' +
        '<td>' + fmtDate(u.created_at) + '</td>' +
        '<td class="acc-actions">' +
          '<button type="button" class="acc-act" data-act="edit" data-id="' + u.user_id + '" title="Edit name and role" aria-label="Edit ' + esc(u.username) + '">' + ICON.edit + '</button>' +
          '<button type="button" class="acc-act" data-act="pw" data-id="' + u.user_id + '" title="Reset password" aria-label="Reset password for ' + esc(u.username) + '">' + ICON.key + '</button>' +
          (self ? '' : '<button type="button" class="acc-act ' + (u.is_active ? 'danger' : '') + '" data-act="toggle" data-id="' + u.user_id + '" title="' +
            (u.is_active ? 'Disable account' : 'Enable account') + '" aria-label="' + (u.is_active ? 'Disable ' : 'Enable ') + esc(u.username) + '">' +
            (u.is_active ? ICON.off : ICON.on) + '</button>') +
        '</td></tr>';
    }).join('');
  }

  function renderPager(total, pages, start) {
    const pager = $('accPager');
    if (!total) { pager.innerHTML = ''; return; }
    const info = '<span class="acc-pager-info">' + (start + 1) + '–' + Math.min(start + PAGE_SIZE, total) + ' of ' + total + '</span>';
    if (pages <= 1) { pager.innerHTML = info; return; }
    let btns = '<button type="button" data-page="' + (view.page - 1) + '"' + (view.page === 1 ? ' disabled' : '') + ' aria-label="Previous page">' + ICON.prev + '</button>';
    for (let p = 1; p <= pages; p++) {
      if (pages > 7 && p !== 1 && p !== pages && Math.abs(p - view.page) > 1) {
        if (p === 2 || p === pages - 1) btns += '<span class="acc-pager-gap">…</span>';
        continue;
      }
      btns += '<button type="button" data-page="' + p + '"' + (p === view.page ? ' class="on" aria-current="page"' : '') + '>' + p + '</button>';
    }
    btns += '<button type="button" data-page="' + (view.page + 1) + '"' + (view.page === pages ? ' disabled' : '') + ' aria-label="Next page">' + ICON.next + '</button>';
    pager.innerHTML = info + '<div class="acc-pager-btns">' + btns + '</div>';
  }

  // ---------------------------------------------------------------------
  // Modal
  // ---------------------------------------------------------------------

  // fields: [{name,label,type,value,options,hint,autocomplete}]; onSubmit(values) -> Promise
  function openForm(title, fields, submitText, onSubmit) {
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-labelledby', 'accFormTitle');
    overlay.innerHTML = '<form class="modal acc-modal" novalidate>' +
      '<h3 id="accFormTitle">' + esc(title) + '</h3>' +
      fields.map((f, i) => {
        const id = 'accF' + i;
        let input;
        if (f.type === 'select') {
          input = '<select id="' + id + '" name="' + f.name + '">' + f.options.map(([v, t]) =>
            '<option value="' + v + '"' + (v === f.value ? ' selected' : '') + '>' + esc(t) + '</option>').join('') + '</select>';
        } else {
          input = '<input id="' + id + '" name="' + f.name + '" type="' + (f.type || 'text') + '" value="' + esc(f.value || '') + '"' +
            (f.autocomplete ? ' autocomplete="' + f.autocomplete + '"' : '') + ' autocapitalize="none" spellcheck="false">';
        }
        return '<div class="field"><label for="' + id + '">' + esc(f.label) + '</label>' + input +
          (f.hint ? '<small class="acc-hint">' + esc(f.hint) + '</small>' : '') + '</div>';
      }).join('') +
      '<p class="modal-error hidden" role="alert"></p>' +
      '<div class="modal-actions"><button type="button" class="btn btn-ghost" data-cancel>Cancel</button>' +
      '<button type="submit" class="btn btn-primary">' + esc(submitText) + '</button></div></form>';
    document.body.appendChild(overlay);
    const form = overlay.querySelector('form');
    const err = overlay.querySelector('.modal-error');
    const submit = form.querySelector('[type=submit]');
    TvFx.on(form, overlay);
    let closed = false;
    const close = () => {
      if (closed) return;
      closed = true;
      document.removeEventListener('keydown', onKey, true);
      TvFx.off(form, overlay, () => overlay.remove());
    };
    function onKey(ev) { if (ev.key === 'Escape') { ev.stopPropagation(); close(); } }
    document.addEventListener('keydown', onKey, true);
    overlay.addEventListener('click', (ev) => { if (ev.target === overlay) close(); });
    form.querySelector('[data-cancel]').addEventListener('click', close);
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const values = {};
      fields.forEach((f) => { values[f.name] = form.elements[f.name].value; });
      submit.disabled = true;
      err.classList.add('hidden');
      try {
        await onSubmit(values);
        close();
        await load();
      } catch (e) {
        err.textContent = e.message;
        err.classList.remove('hidden');
        submit.disabled = false;
      }
    });
    const first = form.querySelector('input, select');
    if (first) first.focus();
  }

  const ROLE_OPTS = [['user', 'User: creates and manages own datasets'], ['admin', 'Admin: manages everything, including accounts']];

  function addUser() {
    openForm('Add account', [
      { name: 'username', label: 'Email (used to sign in)', type: 'email', autocomplete: 'off' },
      { name: 'display_name', label: 'Display name', hint: 'Shown as the creator in the Dataset Catalog.' },
      { name: 'role', label: 'Role', type: 'select', options: ROLE_OPTS, value: 'user' },
      { name: 'password', label: 'Password', type: 'password', autocomplete: 'new-password', hint: 'At least 8 characters. Share it with the person privately.' },
    ], 'Create account', (v) => api('', {
      method: 'POST',
      body: { username: v.username.trim(), display_name: v.display_name.trim() || null, role: v.role, password: v.password },
    }));
  }

  function editUser(u) {
    const self = Auth.user && u.user_id === Auth.user.user_id;
    const fields = [{ name: 'display_name', label: 'Display name', value: u.display_name }];
    if (!self) fields.push({ name: 'role', label: 'Role', type: 'select', options: ROLE_OPTS, value: u.role, hint: 'Changing the role signs this account out.' });
    openForm('Edit ' + u.username, fields, 'Save', (v) => api('/' + u.user_id, {
      method: 'PATCH',
      body: self ? { display_name: v.display_name.trim() } : { display_name: v.display_name.trim(), role: v.role },
    }));
  }

  function resetPassword(u) {
    openForm('Reset password: ' + u.username, [
      { name: 'password', label: 'New password', type: 'password', autocomplete: 'new-password', hint: 'At least 8 characters. All of this account\'s sessions are signed out.' },
    ], 'Set password', (v) => api('/' + u.user_id + '/password', { method: 'POST', body: { password: v.password } }));
  }

  async function toggleUser(u, btn) {
    const verb = u.is_active ? 'Disable' : 'Enable';
    if (u.is_active && !await TvFx.confirm({
      title: 'Disable ' + u.username + '?',
      message: 'They are signed out and cannot sign in. Their datasets stay in the catalog.',
      confirmText: 'Disable', danger: true,
    })) return;
    btn.disabled = true;
    try {
      await api('/' + u.user_id, { method: 'PATCH', body: { is_active: !u.is_active } });
      await load();
    } catch (e) {
      TvFx.confirm({ title: verb + ' failed', message: e.message, confirmText: 'OK', cancelText: null });
      btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------------
  // Boot
  // ---------------------------------------------------------------------

  $('accAdd').innerHTML = ICON.plus + '<span>Add account</span>';
  $('accAdd').setAttribute('aria-label', 'Add account');
  $('accGateIcon').innerHTML = ICON.lock;
  $('accSearchIco').innerHTML = ICON.search;
  $('accQ').addEventListener('input', (ev) => { view.q = ev.target.value; view.page = 1; render(); });
  // Klik header: urut naik -> turun -> kembali ke urutan asli.
  $('accHead').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-sort]');
    if (!b) return;
    const k = b.dataset.sort;
    if (view.sort !== k) { view.sort = k; view.dir = 1; }
    else if (view.dir === 1) view.dir = -1;
    else view.sort = '';
    view.page = 1;
    render();
  });
  $('accPager').addEventListener('click', (ev) => {
    const b = ev.target.closest('button[data-page]');
    if (!b || b.disabled) return;
    view.page = Number(b.dataset.page);
    render();
  });
  $('accAdd').addEventListener('click', addUser);
  $('accGateBtn').addEventListener('click', () => Auth.signIn('Sign in with an admin account.'));
  $('accBody').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-act]');
    if (!btn) return;
    const u = users.find((x) => x.user_id === Number(btn.dataset.id));
    if (!u) return;
    if (btn.dataset.act === 'edit') editUser(u);
    else if (btn.dataset.act === 'pw') resetPassword(u);
    else toggleUser(u, btn);
  });
  Auth.onChange(load);
  load();

  // Titik status di navbar (sama dengan halaman lain).
  fetch('/api/health', { cache: 'no-store' }).then((r) => r.ok).catch(() => false).then((ok) => {
    const dot = $('statusDot'), label = $('statusLabel');
    if (dot) dot.classList.add(ok ? 'ok' : 'down');
    if (label) label.textContent = ok ? 'Online' : 'Offline';
  });
})();
