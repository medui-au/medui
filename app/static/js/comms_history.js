/* The patient's Message History: point to a message (or Tab to it) to read all of it beside the list, and
   Copy to put the same text on the clipboard. The list is replaced by htmx, so everything is delegated. */
(function () {
  'use strict';
  const list = document.getElementById('comms-history');
  if (!list) return;

  const pop = document.createElement('div');
  pop.className = 'cmsg-pop';
  pop.hidden = true;
  document.body.appendChild(pop);
  let row = null, timer = null;

  const textOf = r => r.querySelector('.cmsg-full').textContent.trim();

  function hide() {
    clearTimeout(timer);
    if (row) row.classList.remove('is-open');
    row = null;
    pop.hidden = true;
  }

  function show(r) {
    hide();
    row = r;
    r.classList.add('is-open');
    pop.textContent = textOf(r);
    pop.hidden = false;
    pop.scrollTop = 0;
    // Touching the list's left edge, so the mouse can move onto it; kept inside the window.
    const at = r.getBoundingClientRect();
    pop.style.left = Math.max(8, at.left - pop.offsetWidth) + 'px';
    pop.style.top = Math.max(8, Math.min(at.top, window.innerHeight - pop.offsetHeight - 8)) + 'px';
  }

  function later(what, ms) {
    clearTimeout(timer);
    timer = setTimeout(what, ms);
  }

  list.addEventListener('mouseover', e => {
    const r = e.target.closest('.cmsg');
    if (!r) return;
    if (r === row) clearTimeout(timer);
    else later(() => show(r), 200);
  });
  list.addEventListener('mouseleave', () => later(hide, 250));
  pop.addEventListener('mouseenter', () => clearTimeout(timer));
  pop.addEventListener('mouseleave', () => later(hide, 250));
  list.addEventListener('focusin', e => { if (e.target.matches('.cmsg:focus-visible')) show(e.target); });
  list.addEventListener('focusout', e => { if (e.target.matches('.cmsg') && e.target === row) hide(); });
  list.addEventListener('scroll', hide);
  list.addEventListener('htmx:beforeSwap', hide);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide(); });

  list.addEventListener('click', e => {
    const btn = e.target.closest('[data-cmsg-copy]');
    if (!btn) return;
    const say = words => {
      btn.textContent = words;
      clearTimeout(btn._timer);
      btn._timer = setTimeout(() => { btn.textContent = 'Copy'; }, 2000);
    };
    if (!navigator.clipboard) { say('Could not copy'); return; }
    navigator.clipboard.writeText(textOf(btn.closest('.cmsg')))
      .then(() => say('Copied ✓'), () => say('Could not copy'));
  }, true);   // capture: the row's buttons keep their clicks to themselves
})();
