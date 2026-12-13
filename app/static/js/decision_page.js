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

    function target(row) {
        const choice = row.querySelector('[data-choice]');
        const opt = choice.options[choice.selectedIndex];
        const set = !['', 'none', 'cur'].includes(choice.value);
        hide(row.querySelector('[data-value]'), !(opt && opt.hasAttribute('data-needs-value')));
        // A reason is asked for only when the doctor moves away from what was offered.
        const reason = row.querySelector('[data-reason]');
        hide(reason, !set || (choice.value === choice.dataset.offered && !reason.value));
        hide(row.querySelector('[data-status]'), !set);
        hide(row.querySelector('[data-stands]'), choice.value !== 'cur');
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

    function refresh() { groups(); form.querySelectorAll('[data-target]').forEach(target); sentence(); }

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
