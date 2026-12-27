/* The Decisions step's page (ADR-224). Display only: the server checks everything again. */
(function () {
    const form = document.getElementById('dp-form');
    if (!form) return;
    const go = document.getElementById('dp-go');
    const affirmed = document.getElementById('dp-affirmed');
    const hide = (el, on) => el && el.classList.toggle('dp-hidden', on);

    // A condition's standard actions show only while the condition is in the plan.
    function groups() {
        form.querySelectorAll('[data-group]').forEach(g => {
            const c = form.querySelector(`[data-condition="${g.dataset.group}"]`);
            hide(g, !!g.dataset.group && !(c && c.checked));
        });
    }

    // A practice phrase names the ticked conditions it applies to, and shows only if there is one.
    // The server fills it in the same way when the page is affirmed (plan_phrases.fill).
    const join = w => w.length < 2 ? (w[0] || '') : w.slice(0, -1).join(', ') + ' and ' + w[w.length - 1];
    function phrases() {
        const rows = form.querySelectorAll('[data-phrase]');
        let shown = 0;
        rows.forEach(r => {
            const keys = r.dataset.handles.split(' ');
            const names = [...form.querySelectorAll('[data-condition]:checked')]
                .filter(c => keys.includes(c.value)).sort((a, b) => a.dataset.order - b.dataset.order)
                .map(c => c.nextSibling.textContent.trim());
            hide(r, !names.length);
            if (!names.length) return;
            shown += 1;
            r.querySelector('[data-phrase-text]').textContent = r.dataset.phrase.replace(/\{(your )?conditions\}/gi, (m, your) => {
                if (your) return your + join(names.map(n => n.replace(/^an? /, '')));
                const t = join(names);
                return m[1] === 'C' ? t[0].toUpperCase() + t.slice(1) : t;
            });
        });
        hide(document.getElementById('dp-no-phrases'), shown > 0);
    }

    function target(row) {
        const choice = row.querySelector('[data-choice]');
        const opt = choice.options[choice.selectedIndex];
        const set = !['', 'none', 'cur'].includes(choice.value);
        hide(row.querySelector('[data-value]'), !(opt && opt.hasAttribute('data-needs-value')));
        // A reason is asked for only when the doctor chooses other than a target listed for this record.
        const listed = !!row.querySelector(`[data-why="${CSS.escape(choice.value)}"][data-why-offered]`);
        const reason = row.querySelector('[data-reason]');
        hide(reason, !set || (listed && !reason.value));
        hide(row.querySelector('[data-status]'), !set);
        hide(row.querySelector('[data-stands]'), choice.value !== 'cur');
        // Why this target: the chosen one's, or each offered one's while none is chosen.
        let any = false;
        row.querySelectorAll('[data-why]').forEach(w => {
            const on = choice.value ? w.dataset.why === choice.value : w.hasAttribute('data-why-offered');
            const named = [...choice.options].find(o => o.value === w.dataset.why);
            w.querySelector('[data-why-name]').textContent = !choice.value && named ? named.text : '';
            hide(w, !on); any = any || on;
        });
        hide(row.querySelector('[data-whys]'), !any);
    }

    // The sentence being affirmed names the targets still to be discussed.
    function sentence() {
        const el = document.getElementById('dp-discuss');
        if (!el || !el.dataset.text) return;
        const names = [...form.querySelectorAll('[data-target]')].filter(r =>
            !r.querySelector('[data-status]').classList.contains('dp-hidden')
            && r.querySelector('[data-status]').value === 'discuss').map(r => r.querySelector('strong').textContent);
        el.textContent = el.dataset.text.replace('{items}', names.join(', '));
        hide(el, !names.length);
    }

    function refresh() { groups(); phrases(); form.querySelectorAll('[data-target]').forEach(target); sentence(); tickAllLabel(); }

    form.addEventListener('change', e => {
        // What was affirmed is what is on the page: any later change needs the tick again.
        if (e.target !== affirmed && affirmed) affirmed.checked = false;
        if (e.target.matches('.dp-tick input[type=checkbox]')) {
            const purpose = form.querySelector(`.dp-purpose[data-for="${CSS.escape(e.target.value)}"]`);
            hide(purpose, !e.target.checked);
        }
        refresh();
        go.disabled = !(affirmed && affirmed.checked);
    });
    form.addEventListener('input', e => {
        if (e.target.matches('[type=text], textarea') && affirmed && affirmed.checked) {
            affirmed.checked = false;
            go.disabled = true;
        }
        if (e.target.matches('[data-own]') && e.target.value.trim()) hide(e.target.nextElementSibling, false);
    });

    const all = document.getElementById('dp-all-discussed');
    if (all) all.addEventListener('change', () => form.querySelectorAll('[data-status]').forEach(s => {
        s.value = all.checked ? 'discussed' : 'discuss';
    }), true);

    // The doctor's own click ticks every vaccine offered; a second click clears them. Never screening.
    const tickAll = form.querySelector('[data-tick-all]');
    const vaccines = tickAll ? [...tickAll.closest('[data-vaccines]').querySelectorAll('input[type=checkbox]')] : [];
    function tickAllLabel() {
        if (tickAll) tickAll.textContent = vaccines.every(v => v.checked) ? 'Clear all' : 'Select all';
    }
    if (tickAll) tickAll.addEventListener('click', () => {
        const on = !vaccines.every(v => v.checked);
        vaccines.forEach(v => { v.checked = on; });
        vaccines[0].dispatchEvent(new Event('change', { bubbles: true }));
    });

    const add = document.getElementById('dp-add-target');
    if (add) add.addEventListener('change', e => {
        e.stopPropagation();
        const sel = form.querySelector(`[name="${add.value}"]`);
        if (sel) { hide(sel.closest('tr'), false); sel.focus(); add.options[add.selectedIndex].remove(); }
        add.value = '';
    });

    form.querySelectorAll('[data-copy-last]').forEach(b => b.addEventListener('click', () => {
        const box = document.getElementById(b.dataset.copyLast);
        box.value = (box.value.trim() ? box.value.trim() + '\n' : '') + b.previousElementSibling.textContent;
        box.dispatchEvent(new Event('input', { bubbles: true }));
        box.focus();
    }));

    // Enter in a one-line box must not submit the page.
    form.addEventListener('keydown', e => {
        if (e.key === 'Enter' && e.target.matches('input')) e.preventDefault();
    });
    form.addEventListener('submit', e => {
        const action = e.submitter ? e.submitter.value : '';
        if (action === 'discard') {
            if (!confirm('Cancel this? What you entered here is discarded, nothing is run and no target changes.')) e.preventDefault();
            return;
        }
        if (action !== 'affirm') return;
        for (const box of form.querySelectorAll('[data-prompt-if-empty]')) {
            if (!box.value.trim() && !confirm(box.dataset.promptIfEmpty)) { e.preventDefault(); box.focus(); return; }
        }
        // The button's own value must still be sent, so it is disabled just after.
        setTimeout(() => { go.disabled = true; go.textContent = 'Saving…'; }, 0);
    });
    window.addEventListener('pageshow', () => { if (affirmed) affirmed.checked = false; go.disabled = true; refresh(); });
    refresh();
}());
