// web/nav-menu.js — the hamburger menu of the navbar on Home and Models
// (pages with body.landing). Under 901px the tabs leave the bar and open as a
// list under it from the menu button, like the app's own navbar (style.css,
// "Mobile" block). The app keeps its own handler in app.js, because its navbar
// uses .expanded for this; on Home and Models .expanded is always on (the
// desktop bar is always wide), so the open state here is .is-open.
(() => {
  'use strict';
  const nav = document.querySelector('body.landing .floatnav');
  const btn = nav && nav.querySelector('.floatnav-menu');
  if (!btn) return;
  const label = (open) => (document.documentElement.lang === 'id'
    ? (open ? 'Tutup menu' : 'Buka menu')
    : (open ? 'Close menu' : 'Open menu'));

  function setOpen(open) {
    nav.classList.toggle('is-open', open);
    btn.setAttribute('aria-expanded', String(open));
    btn.setAttribute('aria-label', label(open));
  }
  setOpen(false);

  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    setOpen(!nav.classList.contains('is-open'));
  });
  // Close after picking a tab, tapping outside the bar, pressing Escape, or
  // when the window grows past the breakpoint (the desktop bar has no menu).
  nav.addEventListener('click', (e) => { if (e.target.closest('.tab')) setOpen(false); });
  document.addEventListener('click', (e) => {
    if (nav.classList.contains('is-open') && !nav.contains(e.target)) setOpen(false);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && nav.classList.contains('is-open')) { setOpen(false); btn.focus(); }
  });
  window.matchMedia('(min-width: 901px)').addEventListener('change', (e) => { if (e.matches) setOpen(false); });
  // The ID/EN toggle changes <html lang>; keep the button's label in step.
  new MutationObserver(() => btn.setAttribute('aria-label', label(nav.classList.contains('is-open'))))
    .observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
})();
