/* The copy icon beside the funding badges (ADR-259): asks MedUI for the medical history, made from Best
   Practice at that moment, and puts it on the clipboard as plain text, one line for each category. */
(function () {
  'use strict';

  function asText(html) {
    // Plain text: the heading, then one line for each category, as a doctor would type it (ADR-259).
    const box = document.createElement('div');
    box.innerHTML = html;
    return Array.from(box.children).map(el => el.textContent.replace(/\s+/g, ' ').trim())
      .filter(Boolean).join('\n');
  }

  function show(btn, state, message) {
    btn.classList.remove('is-done', 'is-failed');
    btn.classList.add(state);
    btn.title = message;
    clearTimeout(btn._copyTimer);
    btn._copyTimer = setTimeout(() => {
      btn.classList.remove(state);
      btn.title = 'Copy History to Clipboard';
    }, state === 'is-done' ? 2000 : 5000);
  }

  function copy(btn) {
    if (btn.disabled) return;
    btn.disabled = true;
    const made = fetch(btn.dataset.url, {cache: 'no-store', credentials: 'same-origin',
                                         headers: {'Accept': 'application/json'}})
      .then(r => r.json().catch(() => ({error: 'MedUI did not answer.'})))
      .then(d => {
        if (d.error || !d.html) throw Object.assign(new Error(d.error || 'Nothing to copy.'), {ours: true});
        return d.html;
      });
    let written;
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      // A promise inside the item keeps the click's permission while Best Practice is read.
      written = navigator.clipboard.write([new ClipboardItem({
        'text/plain': made.then(h => new Blob([asText(h)], {type: 'text/plain'}))})]);
    } else if (navigator.clipboard) {
      written = made.then(h => navigator.clipboard.writeText(asText(h)));
    } else {
      written = Promise.reject(new Error('This browser does not allow copying here.'));
    }
    Promise.all([made, written])
      .then(() => show(btn, 'is-done', 'History copied'))
      .catch(e => show(btn, 'is-failed', e && e.ours ? e.message : 'Could not copy. Try again.'))
      .finally(() => { btn.disabled = false; });
  }

  document.addEventListener('click', e => {
    const btn = e.target.closest('[data-copy-history]');
    if (btn) { e.preventDefault(); copy(btn); }
  });
})();
