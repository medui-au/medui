"""Sent tab check and users' privacy reports (ADR-115). Invented text only, no database."""
from types import SimpleNamespace

import pytest

from app.services.pipeline.engine import _sent_check
import json
from pathlib import Path

from app.services.privacy_reports_service import MAX_SPAN, may_report, sent_options, span_problem

PROMPT = 'Seen with [Redacted Patient: PT-0a1b2c3d] at Platypus Hearing Clinic today.'


def test_sent_check_keeps_positions_and_types_only():
    pre = {'top_tier': 2, 'detector_version': 'pattern-v22', 'lists': 'abcd1234', 'scanned_ms': 5,
           'patient_identifiers': 'loaded',
           'hits': [{'tier': 2, 'type': 'titled_name', 'kind': 'x', 'coverage': 'y', 'start': 1, 'end': 4}]}
    out = _sent_check(pre)
    assert out['hits'] == [{'tier': 2, 'type': 'titled_name', 'start': 1, 'end': 4}]
    assert 'lists' not in out and 'scanned_ms' not in out


@pytest.mark.parametrize('pre', [None, {}, {'error': 'x'}, {'top_tier': None}])
def test_sent_check_absent_when_not_checked(pre):
    assert _sent_check(pre) is None


def test_a_business_name_can_be_reported():
    start = PROMPT.index('Platypus')
    assert span_problem(PROMPT, start, start + len('Platypus Hearing Clinic')) is None


@pytest.mark.parametrize('start,end', [(None, 3), ('1', 3), (5, 5), (10, 2), (-1, 3), (0, len(PROMPT) + 1)])
def test_bad_spans_are_refused(start, end):
    assert span_problem(PROMPT, start, end) == 'Select the text in the prompt first.'


def test_whitespace_only_is_refused():
    assert span_problem('a    b', 1, 4) == 'Select the text in the prompt first.'


def test_a_token_is_already_redacted():
    start = PROMPT.index('['); end = PROMPT.index(']') + 1
    assert span_problem(PROMPT, start, end) == 'That is already redacted.'


def test_a_token_with_text_around_it_can_be_reported():
    start = PROMPT.index('with'); end = PROMPT.index(']') + 1
    assert span_problem(PROMPT, start, end) is None


def test_a_paragraph_is_refused():
    text = 'x' * (MAX_SPAN + 10)
    assert 'up to' in span_problem(text, 0, MAX_SPAN + 1)


def test_who_may_report():
    run = SimpleNamespace(initiated_by_id=1)
    assert may_report(run, SimpleNamespace(id=1, is_admin=False))
    assert not may_report(run, SimpleNamespace(id=2, is_admin=False))
    assert may_report(run, SimpleNamespace(id=2, is_admin=True))
    assert not may_report(None, SimpleNamespace(id=1, is_admin=True))


# ── ADR-211: the chatbots' and the scribe's Sent tabs pass the same options ──────

ROOT = Path(__file__).resolve().parents[1]


def _run(output, initiated_by_id=1, run_id=42):
    return SimpleNamespace(id=run_id, initiated_by_id=initiated_by_id,
                           output_json=json.dumps(output) if output is not None else None)


def test_sent_options_for_a_stored_run():
    pre = {'top_tier': None, 'detector_version': 'pattern-v31', 'lists': 'abcd', 'hits': []}
    out = sent_options(_run({'precheck': pre}), SimpleNamespace(id=1, is_admin=False))
    assert out == {'sent_check': {'top_tier': None, 'detector_version': 'pattern-v31',
                                  'patient_identifiers': None, 'hits': []},
                   'run_id': 42}


def test_sent_options_no_run_id_for_someone_else():
    out = sent_options(_run({'precheck': {'top_tier': None, 'hits': []}}), SimpleNamespace(id=2, is_admin=False))
    assert 'run_id' not in out and out['sent_check'] is not None


@pytest.mark.parametrize('output', [None, {}, {'precheck': {'error': 'x'}}, ['not', 'a', 'dict']])
def test_sent_options_unchecked_run(output):
    assert sent_options(_run(output), SimpleNamespace(id=1, is_admin=False))['sent_check'] is None


def test_sent_options_bad_json():
    run = SimpleNamespace(id=1, initiated_by_id=1, output_json='{not json')
    assert sent_options(run, SimpleNamespace(id=1, is_admin=False))['sent_check'] is None


@pytest.mark.parametrize('template', ['chatbot_panel.html', 'chatbot_generic_panel.html'])
def test_chatbots_pass_the_check_and_run(template):
    src = (ROOT / 'app/templates/clinical' / template).read_text()
    assert '{check: d.sent_check, runId: d.run_db_id, csrf: CSRF}' in src
    assert "/sent`).then(r => r.json()),\n                           null, null, {csrf:" in src


def test_scribe_passes_the_check_and_run():
    src = (ROOT / 'app/static/js/scribe.js').read_text()
    assert '{check: d.sent_check, runId: d.run_db_id, csrf: csrfToken()}' in src


def test_loaded_sent_tab_uses_the_routes_check_and_run():
    src = (ROOT / 'app/static/js/presend_review.js').read_text()
    assert '{check: d.sent_check, runId: d.run_id, csrf: opts.csrf}' in src
    assert 'function attachSent(turnEl, text, review, system, opts)' in src
