// Practice Protocols → Condition names, Phrases, Medicines (ADR-244): search, approve, add and edit.
(function () {
  const bar = document.getElementById('cw');
  if (!bar) return;
  const $ = id => document.getElementById(id);
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const kind = bar.dataset.kind, rows = [...document.querySelectorAll('tr[data-row]')];
  const q = $('cw-q'), status = $('cw-status'), all = $('cw-all'), memo = 'cw-' + kind;
  const words = new Map(rows.map(r => [r, r.textContent.toLowerCase()]));
  let busy = false;

  // ── Search and filter; kept when the page reloads after a change ──
  function shown() { return rows.filter(r => !r.hidden); }
  function filter() {
    const parts = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    rows.forEach(r => {
      r.hidden = !!(status.value && r.dataset.ok !== status.value) || !parts.every(p => words.get(r).includes(p));
    });
    const n = shown().length, waiting = shown().filter(r => r.dataset.ok === 'no').length;
    $('cw-count').textContent = n + ' of ' + rows.length + ' shown';
    $('cw-none').hidden = n > 0;
    if (all) { all.disabled = !waiting; all.textContent = waiting ? 'Approve all shown (' + waiting + ')' : 'Approve all shown'; }
    sessionStorage.setItem(memo, JSON.stringify([q.value, status.value]));
  }
  try { [q.value, status.value] = JSON.parse(sessionStorage.getItem(memo)) || ['', '']; } catch (e) { /* nothing kept */ }
  q.addEventListener('input', filter);
  status.addEventListener('change', filter);
  filter();
  const y = sessionStorage.getItem(memo + '-y');
  if (y) { sessionStorage.removeItem(memo + '-y'); window.scrollTo(0, +y); }

  async function send(path, body, errorBox) {
    if (busy) return;
    busy = true; errorBox.textContent = '';
    try {
      const r = await fetch(bar.dataset.base + path, {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf}, body: JSON.stringify(body)});
      const out = await r.json().catch(() => ({}));
      if (!r.ok || !out.ok) throw new Error(out.error || 'Not saved. Reload the page and try again.');
      sessionStorage.setItem(memo + '-y', window.scrollY);
      location.reload();
    } catch (e) {
      busy = false;
      errorBox.textContent = e instanceof TypeError ? 'MedUI could not be reached, so nothing was saved.' : e.message;
      errorBox.scrollIntoView({block: 'nearest'});
    }
  }
  const ref = r => ({id: +r.dataset.row, stamp: r.dataset.stamp});

  document.querySelectorAll('[data-approve]').forEach(b => b.addEventListener('click', () =>
    send('approve', {rows: [ref(b.closest('tr'))], approve: b.dataset.approve === 'yes'}, $('cw-error'))));
  if (!all) return;
  all.addEventListener('click', () => {
    const picked = shown().filter(r => r.dataset.ok === 'no');
    const what = picked.length === 1 ? 'this ' + bar.dataset.one : 'these ' + picked.length + ' ' + bar.dataset.many;
    if (picked.length && confirm('Approve ' + what + ' on behalf of the practice?\n\nBy approving, you confirm you have read the wording. It can be used in the next care plan.'))
      send('approve', {rows: picked.map(ref), approve: true}, $('cw-error'));
  });

  // ── Add and edit ──
  const dlg = $('cw-dialog'), form = $('cw-form'), picks = [...dlg.querySelectorAll('[data-key]')];
  let row = null, opened = '';
  const keys = v => (v || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
  function values() {
    const v = Object.fromEntries(new FormData(form));
    if (kind === 'phrases') v.handles = picks.filter(p => p.checked).map(p => p.dataset.key).join(', ');
    return v;
  }
  function open(r, v) {
    row = r; form.reset(); $('cw-form-error').textContent = '';
    [...form.elements].forEach(e => { if (e.name) e.value = v[e.name] || ''; });
    const on = keys(v.handles);
    picks.forEach(p => { p.checked = on.includes(p.dataset.key); p.parentElement.hidden = false; });
    [...picks].sort((a, b) => b.checked - a.checked).forEach(p => p.closest('.cw-picks').append(p.parentElement));   // ticked ones first
    $('cw-title').textContent = (r ? 'Edit this ' : 'Add a ') + bar.dataset.one;
    $('cw-remove').hidden = !r;
    preview(); opened = JSON.stringify(values()); dlg.showModal();
  }
  function close() {
    if (JSON.stringify(values()) === opened || confirm('Close without saving your changes?')) dlg.close();
  }
  document.querySelectorAll('[data-edit]').forEach(b => b.addEventListener('click', () => {
    const r = b.closest('tr'); open(r, JSON.parse(r.dataset.values));
  }));
  document.querySelectorAll('[data-gap]').forEach(b => b.addEventListener('click', () => open(null, JSON.parse(b.dataset.gap))));
  $('cw-add').addEventListener('click', () => open(null, {}));
  $('cw-cancel').addEventListener('click', close);
  dlg.addEventListener('cancel', e => { e.preventDefault(); close(); });
  form.addEventListener('submit', e => e.preventDefault());
  dlg.querySelectorAll('[data-save]').forEach(b => b.addEventListener('click', () =>
    send('save', {...(row ? ref(row) : {}), values: values(), approve: b.dataset.save === 'yes'}, $('cw-form-error'))));
  $('cw-remove').addEventListener('click', () => {
    if (confirm('Remove this ' + bar.dataset.one + '? Plans already made keep it. The wording stays in the list of changes.'))
      send('remove', ref(row), $('cw-form-error'));
  });

  // ── How it reads. The server fills a phrase the same way (plan_phrases.fill). ──
  const join = a => a.length < 2 ? a.join('') : a.slice(0, -1).join(', ') + ' and ' + a[a.length - 1];
  const bare = h => h.replace(/^an? /, '');
  function preview() {
    const box = $('cw-preview'), v = values();
    if (!box) return;
    if (kind === 'names') { box.textContent = v.handle ? 'You have ' + v.handle + '. … your ' + bare(v.handle) + ' …' : ''; return; }
    const names = picks.filter(p => p.checked).slice(0, 2).map(p => p.dataset.handle);
    box.textContent = v.phrase.replace(/\{(your )?conditions\}/gi, (m, your) => {
      if (!names.length) return '…';
      const text = your ? your + join(names.map(bare)) : join(names);
      return !your && m[1] === 'C' ? text[0].toUpperCase() + text.slice(1) : text;
    });
  }
  form.addEventListener('input', preview);
  dlg.querySelectorAll('[data-slot]').forEach(b => b.addEventListener('click', () => {
    const t = $('f-phrase'); t.setRangeText(b.dataset.slot, t.selectionStart, t.selectionEnd, 'end'); t.focus(); preview();
  }));
  if ($('cw-pickq')) $('cw-pickq').addEventListener('input', e => {
    const s = e.target.value.toLowerCase();
    picks.forEach(p => { p.parentElement.hidden = !p.dataset.handle.toLowerCase().includes(s); });
  });
})();
