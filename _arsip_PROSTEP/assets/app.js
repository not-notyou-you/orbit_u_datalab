// Navigasi presentasi, animasi, lightbox, dan tab peta.
(function () {
  const slides = Array.from(document.querySelectorAll('.slide'));
  const bar = document.querySelector('.progress span');
  const counter = document.getElementById('counter');
  const dots = document.querySelector('.dots');
  let current = 0;

  // Titik navigasi di sisi kanan
  slides.forEach((s, i) => {
    const a = document.createElement('a');
    a.href = '#' + s.id;
    a.dataset.label = s.dataset.title || s.id;
    a.setAttribute('aria-label', a.dataset.label);
    dots.appendChild(a);
  });
  const dotEls = Array.from(dots.children);

  function setCurrent(i) {
    current = i;
    dotEls.forEach((d, j) => d.classList.toggle('on', j === i));
    counter.textContent = String(i + 1).padStart(2, '0') + ' / ' + String(slides.length).padStart(2, '0');
    bar.style.width = ((i + 1) / slides.length * 100) + '%';
  }

  // Animasi isi slide saat masuk layar
  function animate(slide) {
    slide.querySelectorAll('.fill[data-w]').forEach(f => { f.style.width = f.dataset.w + '%'; });
    slide.querySelectorAll('.yb .col[data-h]').forEach(c => { c.style.height = c.dataset.h + 'px'; });
  }

  const io = new IntersectionObserver(entries => {
    entries.forEach(e => {
      if (e.isIntersecting) {
        e.target.classList.add('in');
        animate(e.target);
      }
    });
  }, { threshold: 0.18 });
  slides.forEach(s => io.observe(s));

  const ioCur = new IntersectionObserver(entries => {
    entries.forEach(e => { if (e.isIntersecting) setCurrent(slides.indexOf(e.target)); });
  }, { rootMargin: '-45% 0px -45% 0px' });
  slides.forEach(s => ioCur.observe(s));

  function go(i) {
    i = Math.max(0, Math.min(slides.length - 1, i));
    slides[i].scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  document.getElementById('prev').addEventListener('click', () => go(current - 1));
  document.getElementById('next').addEventListener('click', () => go(current + 1));
  document.getElementById('fs').addEventListener('click', toggleFs);

  function toggleFs() {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen?.();
    else document.exitFullscreen?.();
  }

  document.addEventListener('keydown', e => {
    if (lb.classList.contains('open')) { if (e.key === 'Escape') closeLb(); return; }
    if (['ArrowRight', 'ArrowDown', 'PageDown', ' '].includes(e.key)) { e.preventDefault(); go(current + 1); }
    else if (['ArrowLeft', 'ArrowUp', 'PageUp'].includes(e.key)) { e.preventDefault(); go(current - 1); }
    else if (e.key === 'Home') { e.preventDefault(); go(0); }
    else if (e.key === 'End') { e.preventDefault(); go(slides.length - 1); }
    else if (e.key === 'f' || e.key === 'F') toggleFs();
  });

  // Lightbox untuk gambar
  const lb = document.createElement('div');
  lb.className = 'lb';
  lb.innerHTML = '<img alt=""><p></p>';
  document.body.appendChild(lb);
  function closeLb() { lb.classList.remove('open'); }
  lb.addEventListener('click', closeLb);
  document.querySelectorAll('.fig, .shot').forEach(el => {
    el.addEventListener('click', () => {
      const img = el.querySelector('img');
      lb.querySelector('img').src = img.src;
      const cap = el.closest('figure')?.querySelector('figcaption');
      lb.querySelector('p').textContent = cap ? cap.textContent : (img.alt || '');
      lb.classList.add('open');
    });
  });

  // Tab
  document.querySelectorAll('[data-tabs]').forEach(group => {
    const btns = group.querySelectorAll('.tabs button');
    const panes = group.querySelectorAll('.tabpane');
    btns.forEach((b, i) => b.addEventListener('click', () => {
      btns.forEach(x => x.classList.remove('on'));
      panes.forEach(x => x.classList.remove('on'));
      b.classList.add('on');
      panes[i].classList.add('on');
    }));
  });

  setCurrent(0);
})();
