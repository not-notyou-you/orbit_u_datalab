// web/auth.js
// Login per pengguna di header (lihat api/auth.py dan DOCS/DECISIONS.md D33).
//
// Halaman TIDAK lagi dikunci: pengunjung tanpa login bisa melihat semuanya
// kecuali mengunduh ZIP dataset. Skrip ini:
//   - menaruh tombol "Sign in" (atau nama user + tombol keluar) di navbar,
//   - menyembunyikan elemen ber-atribut data-requires="user" / "admin" sesuai
//     status login (mis. tab Create Dataset),
//   - mencegat klik unduhan ZIP dataset saat belum login dan meminta login dulu,
//   - di /app: memuat app.js (data-app) SETELAH status login diketahui, supaya
//     app.js bisa langsung membaca DatalabAuth.user saat start.
//
// API untuk app.js: DatalabAuth.user, .isAdmin(), .canManage(ds), .signIn(msg),
// .reauth(), .onChange(fn).
(function () {
  'use strict';

  const script = document.currentScript;
  const APP_SRC = script && script.dataset.app;
  const listeners = [];
  let user = null;
  let pending = null;

  const ICONS = {
    user: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/></svg>',
    signIn: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><path d="M10 17l5-5-5-5"/><path d="M15 12H3"/></svg>',
    signOut: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5"/><path d="M21 12H9"/></svg>',
  };

  function h(tag, attrs, children) {
    const el = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (k === 'text') el.textContent = v;
      else if (k === 'html') el.innerHTML = v;
      else el.setAttribute(k, v);
    });
    (children || []).forEach((c) => el.appendChild(c));
    return el;
  }

  // ---------------------------------------------------------------------
  // Form login
  // ---------------------------------------------------------------------

  // "Why sign in?": tombol di form mengganti isi kartu yang sama dengan
  // penjelasan (tombol Back kembali ke form). Ukuran modal tidak berubah.
  function whyBox() {
    const toggle = h('button', {
      type: 'button', class: 'auth-why-toggle', 'aria-expanded': 'false', 'aria-controls': 'authWhy',
    });
    toggle.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/>' +
      '<path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6"/><path d="M12 17h.01"/></svg>' +
      '<span>Why sign in?</span>';
    const items = [
      ['Create datasets', 'Pick an area, date range and satellites, and the platform downloads and processes the data for you.'],
      ['Download the data', 'Full dataset ZIPs are large files; signing in keeps downloads available to lab members.'],
      ['Your name on your work', 'Every dataset you create shows you as its creator in the Dataset Catalog.'],
      ['Only you control your datasets', 'Nobody else can pause, cancel or delete what you created (administrators excepted).'],
    ];
    const list = h('ul', { class: 'auth-why-list' }, items.map(([t, d]) =>
      h('li', {}, [h('strong', { text: t }), h('span', { text: d })])));
    const foot = h('p', { class: 'auth-why-foot',
      text: 'Browsing the catalog, previews, reports and Live Monitoring stays open to everyone. ' +
            'Need an account? Ask the lab administrator.' });
    const back = h('button', { type: 'button', class: 'auth-why-back' });
    back.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>' +
      '<span>Back to sign in</span>';
    const panel = h('section', { class: 'auth-why-view hidden', id: 'authWhy', 'aria-labelledby': 'authWhyTitle' },
      [back, h('h3', { id: 'authWhyTitle', text: 'Why sign in?' }), list, foot]);
    return { toggle, back, panel };
  }

  // Resolve dengan user bila berhasil, null bila dibatalkan.
  function showLogin(message) {
    return new Promise((resolve) => {
      const username = h('input', {
        type: 'text', id: 'authUser', autocomplete: 'username', required: '',
        maxlength: '64', autocapitalize: 'none', spellcheck: 'false',
      });
      const password = h('input', {
        type: 'password', id: 'authPass', autocomplete: 'current-password',
        required: '', maxlength: '512', 'aria-describedby': 'authError',
      });
      const error = h('p', { class: 'modal-error hidden', id: 'authError', role: 'alert' });
      const cancel = h('button', { type: 'button', class: 'btn btn-ghost', text: 'Cancel' });
      const submit = h('button', { type: 'submit', class: 'btn btn-primary', text: 'Sign in' });
      const why = whyBox();
      const form = h('form', { class: 'auth-form-view', novalidate: '' }, [
        h('h3', { id: 'authTitle', text: 'Sign in to Orbit-U DataLab' }),
        h('div', { class: 'field' }, [h('label', { for: 'authUser', text: 'Email or username' }), username]),
        h('div', { class: 'field' }, [h('label', { for: 'authPass', text: 'Password' }), password]),
        error,
        why.toggle,
        h('div', { class: 'modal-actions' }, [cancel, submit]),
      ]);
      // Pesan konteks (mis. "Sign in to download datasets.") hanya saat ada
      // pemicu tertentu; form dari tombol header tidak membawa teks tambahan.
      if (message) form.insertBefore(h('p', { class: 'auth-hint', text: message }), form.children[1]);
      const overlay = h('div', {
        class: 'modal-overlay', id: 'authModal', role: 'dialog',
        'aria-modal': 'true', 'aria-labelledby': 'authTitle',
      }, [h('div', { class: 'modal auth-modal' }, [form, why.panel])]);
      // Ganti isi kartu: tinggi minimal dikunci ke tinggi form supaya
      // modal tidak melompat ukurannya saat berpindah tampilan.
      const card = overlay.firstChild;
      // Pindah tampilan dengan efek TV CRT: layar mengerut jadi garis lalu
      // titik (mati) disertai glitch, isi diganti, lalu menyala kembali.
      const reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
      let busy = false;
      function tvSwap(apply) {
        if (busy) return;
        if (reduce) { apply(); return; }
        busy = true;
        card.classList.add('tv-off');
        card.addEventListener('animationend', function off() {
          card.removeEventListener('animationend', off);
          apply();
          card.classList.remove('tv-off');
          card.classList.add('tv-on');
          card.addEventListener('animationend', function on() {
            card.removeEventListener('animationend', on);
            card.classList.remove('tv-on');
            busy = false;
          });
        });
      }
      why.toggle.addEventListener('click', () => {
        card.style.minHeight = card.offsetHeight + 'px';
        tvSwap(() => {
          form.classList.add('hidden');
          why.panel.classList.remove('hidden');
          why.toggle.setAttribute('aria-expanded', 'true');
          why.back.focus();
        });
      });
      why.back.addEventListener('click', () => {
        tvSwap(() => {
          why.panel.classList.add('hidden');
          form.classList.remove('hidden');
          why.toggle.setAttribute('aria-expanded', 'false');
          why.toggle.focus();
        });
      });
      const opener = document.activeElement;

      // Tutup dengan efek TV mati (sama dengan tvSwap), lalu hapus overlay.
      let closed = false;
      function close(result) {
        if (closed) return;
        closed = true;
        document.removeEventListener('keydown', onKey, true);
        TvFx.off(card, overlay, () => overlay.remove());
        if (opener && opener.focus) opener.focus();
        resolve(result);
      }
      function onKey(ev) {
        if (ev.key === 'Escape') { ev.stopPropagation(); close(null); }
      }
      cancel.addEventListener('click', () => close(null));
      overlay.addEventListener('click', (ev) => { if (ev.target === overlay) close(null); });
      document.addEventListener('keydown', onKey, true);

      form.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const u = username.value.trim();
        const p = password.value;
        if (!u) { username.focus(); return; }
        if (!p) { password.focus(); return; }
        submit.disabled = true;
        submit.textContent = 'Signing in...';
        error.classList.add('hidden');
        try {
          const r = await fetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username: u, password: p }),
          });
          let body = null;
          try { body = await r.json(); } catch (e) { /* bukan JSON */ }
          if (r.ok && body && body.user) {
            setUser(body.user);
            close(body.user);
            return;
          }
          error.textContent = (body && body.detail) || ('Sign-in failed (' + r.status + ')');
          error.classList.remove('hidden');
          password.select();
        } catch (e) {
          error.textContent = 'Cannot reach the server. Check your connection and try again.';
          error.classList.remove('hidden');
        }
        submit.disabled = false;
        submit.textContent = 'Sign in';
      });

      // Buka dengan efek TV menyala.
      document.body.appendChild(overlay);
      TvFx.on(card, overlay);
      username.focus();
    });
  }

  async function signOut() {
    try {
      await fetch('/api/auth/logout', { method: 'POST', headers: { 'X-Requested-With': 'DataLab' } });
    } catch (e) { /* tetap keluar di sisi UI */ }
    // Muat ulang: semua tampilan (kartu, tombol kelola, tab) kembali ke mode
    // publik tanpa perlu tiap komponen tahu cara "logout".
    location.reload();
  }

  // ---------------------------------------------------------------------
  // Header
  // ---------------------------------------------------------------------

  function renderHeader() {
    document.querySelectorAll('.floatnav').forEach((nav) => {
      let slot = nav.querySelector('.nav-auth');
      if (!slot) {
        slot = h('div', { class: 'nav-auth' });
        const before = nav.querySelector('.floatnav-menu');
        nav.insertBefore(slot, before || null);
      }
      slot.innerHTML = '';
      if (!user) {
        const btn = h('button', { type: 'button', class: 'nav-signin', title: 'Sign in' });
        btn.innerHTML = ICONS.signIn + '<span>Sign in</span>';
        btn.addEventListener('click', (ev) => { ev.stopPropagation(); DatalabAuth.signIn(); });
        slot.appendChild(btn);
        return;
      }
      const chip = h('span', {
        class: 'nav-user',
        title: 'Signed in as ' + user.username + (user.role === 'admin' ? ' (administrator)' : ''),
      });
      // Satu chip berisi role saja (User / Admin); nama ada di tooltip.
      chip.appendChild(h('span', {
        class: 'nav-user-role role-' + (user.role === 'admin' ? 'admin' : 'user'),
        text: user.role === 'admin' ? 'Admin' : 'User',
      }));
      const out = h('button', { type: 'button', class: 'nav-signout', title: 'Sign out', 'aria-label': 'Sign out' });
      out.innerHTML = ICONS.signOut;
      out.addEventListener('click', (ev) => { ev.stopPropagation(); signOut(); });
      slot.appendChild(chip);
      slot.appendChild(out);
    });
  }

  function applyVisibility() {
    document.querySelectorAll('[data-requires]').forEach((el) => {
      const need = el.dataset.requires;
      const ok = need === 'admin' ? !!(user && user.role === 'admin') : !!user;
      el.classList.toggle('auth-hidden', !ok);
    });
    document.body.classList.add('auth-ready');
    document.body.classList.toggle('is-signed-in', !!user);
    document.body.classList.toggle('is-admin', !!(user && user.role === 'admin'));
  }

  function setUser(next) {
    user = next || null;
    DatalabAuth.user = user;
    renderHeader();
    applyVisibility();
    listeners.slice().forEach((fn) => { try { fn(user); } catch (e) { console.error(e); } });
  }

  // Unduhan ZIP dataset butuh login: tautan tetap tampil untuk semua orang,
  // tapi klik saat belum login membuka form dulu lalu melanjutkan unduhan.
  const DOWNLOAD_RE = /\/api\/datasets\/\d+\/download(\?|$)/;
  document.addEventListener('click', (ev) => {
    if (user || ev.defaultPrevented) return;
    const a = ev.target.closest && ev.target.closest('a[href]');
    if (!a || !DOWNLOAD_RE.test(a.getAttribute('href'))) return;
    ev.preventDefault();
    DatalabAuth.signIn('Sign in to download datasets.').then((u) => {
      if (u) location.href = a.href;
    });
  }, true);

  // ---------------------------------------------------------------------
  // API publik
  // ---------------------------------------------------------------------

  // ---------------------------------------------------------------------
  // Efek TV CRT untuk semua modal (dipakai app.js, accounts.js, landing.js,
  // models.js). Kelas CSS: .tv-on/.tv-off di kartu, .tv-fade-in/.tv-fade-out
  // di latar; <dialog> memakai ::backdrop (cukup kirim dialognya sebagai kartu).
  // ---------------------------------------------------------------------

  const TV_ON_MS = 850, TV_OFF_MS = 750;
  const reduceMotion = () => !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
  function restart(el, cls) { el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); }

  const TvFx = window.TvFx = {
    // Nyalakan: panggil SETELAH elemen terlihat.
    on(card, backdrop) {
      if (!card) return;
      clearTimeout(card._tvTimer);
      card._tvClosing = false;                     // dibuka lagi saat sedang menutup
      card.classList.remove('tv-off');
      if (backdrop && backdrop !== card) backdrop.classList.remove('tv-fade-out');
      if (reduceMotion()) return;
      restart(card, 'tv-on');
      if (backdrop && backdrop !== card) restart(backdrop, 'tv-fade-in');
      card._tvTimer = setTimeout(() => {
        card.classList.remove('tv-on');
        if (backdrop && backdrop !== card) backdrop.classList.remove('tv-fade-in');
      }, TV_ON_MS + 50);
    },
    // Matikan, lalu done() (sembunyikan/hapus elemen di sana).
    off(card, backdrop, done) {
      if (!card || reduceMotion()) { if (card) card.classList.remove('tv-on'); if (done) done(); return; }
      clearTimeout(card._tvTimer);
      card.classList.remove('tv-on');
      card.classList.add('tv-off');
      if (backdrop && backdrop !== card) {
        backdrop.classList.remove('tv-fade-in');
        backdrop.classList.add('tv-fade-out');
      }
      card._tvTimer = setTimeout(() => {
        if (done) done();
        card.classList.remove('tv-off');
        if (backdrop && backdrop !== card) backdrop.classList.remove('tv-fade-out');
      }, TV_OFF_MS);
    },
    // Untuk overlay .modal-overlay yang disembunyikan dengan kelas .hidden.
    show(overlay) {
      overlay._tvHiding = false;
      overlay.classList.remove('hidden');
      TvFx.on(overlay.querySelector('.modal') || overlay.firstElementChild, overlay);
    },
    hide(overlay, done) {
      if (overlay.classList.contains('hidden') || overlay._tvHiding) return;
      overlay._tvHiding = true;
      TvFx.off(overlay.querySelector('.modal') || overlay.firstElementChild, overlay, () => {
        if (!overlay._tvHiding) return;          // dibuka lagi sebelum selesai
        overlay._tvHiding = false;
        overlay.classList.add('hidden');
        if (done) done();
      });
    },
    // Untuk <dialog>: animasi mati dulu, baru dialog.close().
    closeDialog(dlg) {
      if (!dlg.open || dlg._tvClosing) return;
      dlg._tvClosing = true;
      TvFx.off(dlg, null, () => { dlg._tvClosing = false; dlg.close(); });
    },
    // Pengganti window.confirm/alert dengan efek TV. Resolve true bila
    // dikonfirmasi. opts: {title, message, confirmText, cancelText (null =
    // hanya satu tombol, seperti alert), danger}.
    confirm(opts) {
      return new Promise((resolve) => {
        const o = Object.assign({ title: 'Are you sure?', message: '', confirmText: 'OK', cancelText: 'Cancel', danger: false }, opts);
        const ok = h('button', { type: 'button', class: 'btn ' + (o.danger ? 'btn-danger' : 'btn-primary'), text: o.confirmText });
        const actions = [ok];
        let cancel = null;
        if (o.cancelText) {
          cancel = h('button', { type: 'button', class: 'btn btn-ghost', text: o.cancelText });
          actions.unshift(cancel);
        }
        const body = [h('h3', { id: 'tvConfirmTitle', text: o.title })];
        String(o.message || '').split(/\n\s*\n/).filter(Boolean).forEach((para) => body.push(h('p', { text: para })));
        body.push(h('div', { class: 'modal-actions' }, actions));
        const card = h('div', { class: 'modal' }, body);
        const overlay = h('div', { class: 'modal-overlay tv-confirm', role: 'alertdialog', 'aria-modal': 'true', 'aria-labelledby': 'tvConfirmTitle' }, [card]);
        const opener = document.activeElement;
        let done = false;
        function finish(result) {
          if (done) return;
          done = true;
          document.removeEventListener('keydown', onKey, true);
          TvFx.off(card, overlay, () => overlay.remove());
          if (opener && opener.focus) opener.focus();
          resolve(result);
        }
        function onKey(ev) {
          if (ev.key === 'Escape') { ev.stopPropagation(); finish(false); }
        }
        ok.addEventListener('click', () => finish(true));
        if (cancel) cancel.addEventListener('click', () => finish(false));
        overlay.addEventListener('click', (ev) => { if (ev.target === overlay) finish(false); });
        document.addEventListener('keydown', onKey, true);
        document.body.appendChild(overlay);
        TvFx.on(card, overlay);
        (cancel || ok).focus();
      });
    },
    // Esc pada <dialog>: tahan penutupan bawaan, pakai closeDialog.
    bindDialog(dlg) {
      dlg.addEventListener('cancel', (ev) => { ev.preventDefault(); TvFx.closeDialog(dlg); });
    },
  };

  const DatalabAuth = window.DatalabAuth = {
    user: null,
    isAdmin() { return !!(user && user.role === 'admin'); },
    // Sama dengan api/auth.py can_manage_dataset: admin, atau pembuatnya
    // untuk dataset biasa. Hanya untuk menampilkan tombol; server tetap
    // memutuskan.
    canManage(ds) {
      if (!user || !ds) return false;
      if (user.role === 'admin') return true;
      return ds.created_by_id != null && ds.created_by_id === user.user_id &&
        ds.dataset_kind !== 'LIVE_AREA';
    },
    // Satu form untuk semua pemanggil yang bersamaan. Resolve user / null.
    signIn(message) {
      if (user) return Promise.resolve(user);
      if (!pending) pending = showLogin(message).finally(() => { pending = null; });
      return pending;
    },
    // Dipanggil api() di app.js saat menerima 401: sesi habis atau aksi butuh
    // login. Reject bila dibatalkan, supaya pemanggil berhenti.
    reauth() {
      user = null;
      DatalabAuth.user = null;
      renderHeader();
      applyVisibility();
      return DatalabAuth.signIn('Sign in to continue.').then((u) => {
        if (!u) throw new Error('Sign-in required');
        return u;
      });
    },
    onChange(fn) { listeners.push(fn); },
  };

  function loadApp() {
    if (!APP_SRC) return;
    const s = document.createElement('script');
    s.src = APP_SRC;
    document.body.appendChild(s);
  }

  (async function boot() {
    try {
      const r = await fetch('/api/auth/status', { cache: 'no-store' });
      if (r.ok) {
        const st = await r.json();
        user = st.authenticated ? st.user : null;
        DatalabAuth.user = user;
      }
    } catch (e) {
      // Server tidak terjangkau: lanjut sebagai anonim; app punya indikator
      // koneksinya sendiri.
    }
    const start = () => { renderHeader(); applyVisibility(); loadApp(); };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
  })();
})();
