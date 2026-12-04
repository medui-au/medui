"""Checks on per-document enrichment replies (document store phase 2, plan §5, C1-C9).

Pure functions, no database. The fixtures are the 11 invented test documents and the 33 replies that
a local model (qwen3.8:27b) gave to prompt v0.5 (2026-11-30).
Every document and value here is invented.
"""
import json
from pathlib import Path

import pytest

from app.services import doc_store_enrichment as e

FIX = Path(__file__).parent / 'fixtures' / 'enrichment'
DOC = ('INVENTED TEST DOCUMENT. Cardiology review. Metoprolol was ceased because of bradycardia. '
       'Ramipril 5 mg daily continues unchanged. Echocardiogram shows LVEF 55%. '
       'Past history: Hypertension. No evidence of heart failure. Review in 6 weeks.')


def reply(**over):
    j = {
        'no_clinical_content': False, 'document_type': 'letter', 'author_role': 'cardiologist',
        'summary': 'Metoprolol ceased: bradycardia.\nLVEF 55%.\nReview in 6 weeks.',
        'clinical_score': 4, 'administrative': False,
        'medication_changes': [
            {'drug': 'Metoprolol', 'change': 'stopped', 'setting': 'on_discharge_or_ongoing',
             'date_stated': '', 'detail': 'bradycardia', 'evidence': 'Metoprolol was ceased because of bradycardia'},
            {'drug': 'Ramipril', 'change': 'continued', 'setting': 'on_discharge_or_ongoing',
             'date_stated': '', 'detail': '5 mg daily', 'evidence': 'Ramipril 5 mg daily continues unchanged'},
        ],
        'diagnoses_stated': [{'term': 'Hypertension', 'new': False, 'date_stated': '', 'evidence': 'Hypertension'}],
        'problems': [], 'procedures_stated': [
            {'term': 'Echocardiogram', 'when': 'done', 'evidence': 'Echocardiogram shows LVEF 55%'}],
        'follow_up_stated': [{'what': 'Review', 'when': '6 weeks', 'evidence': 'Review in 6 weeks'}],
        'negatives_stated': [{'term': 'heart failure', 'evidence': 'No evidence of heart failure'}],
    }
    j.update(over)
    return json.dumps(j)


# ---- the saved replies -------------------------------------------------------------------------

def _pairs():
    for f in sorted((FIX / 'replies').glob('*.json.txt')):
        doc = f.name.rsplit('_r', 1)[0] + '.txt'
        yield f.name, (FIX / 'docs' / doc).read_text(encoding='utf-8'), f.read_text(encoding='utf-8')


SAVED = list(_pairs())


def test_fixtures_present():
    assert len(SAVED) == 33


@pytest.mark.parametrize('name,doc,raw', SAVED, ids=[s[0] for s in SAVED])
def test_saved_reply_passes(name, doc, raw):
    o = e.check(raw, doc)
    expected = 'no_content' if name.startswith(('04_', '05_')) else 'ok'
    assert o.status == expected, (o.status, o.reason)
    assert not o.retry
    assert o.checks['dropped_quote'] == 0
    assert o.checks['summary_figures_unsupported'] == 0
    assert set(o.result) == set(e.KEYS)
    assert isinstance(o.result['summary'], str)


def test_saved_replies_drop_hospital_only_medicines():
    dropped = sum(e.check(raw, doc).checks['dropped_in_hospital'] for _, doc, raw in SAVED)
    assert dropped == 20          # the discharge summaries' in-hospital items, all runs
    for name, doc, raw in SAVED:
        for item in e.check(raw, doc).result['medication_changes']:
            assert item['setting'] == 'on_discharge_or_ongoing', name


def test_admin_letter_keeps_its_flag_and_line():
    name, doc, raw = next(s for s in SAVED if s[0].startswith('04_'))
    o = e.check(raw, doc)
    assert o.status == 'no_content' and o.result['administrative'] is True


# ---- C1 ----------------------------------------------------------------------------------------

def test_text_cap_by_context():
    assert 140_000 < e.text_cap(65_536) < 200_000
    assert 600_000 < e.text_cap(262_144) < 800_000
    assert e.text_cap(4_000) == 0


def test_cap_text_cuts_on_space_and_check_notes_it():
    long = ('word ' * 60_000)            # 300k characters
    sent, cut = e.cap_text(long, 65_536)
    assert cut and len(sent) <= e.text_cap(65_536) and not sent.endswith('wor')
    short, cut2 = e.cap_text(DOC, 65_536)
    assert short == DOC and not cut2
    o = e.check(reply(), DOC, truncated=True)
    assert o.status == 'truncated' and 'Only the first' in o.result['summary'] and o.checks['truncated']


# ---- C2 / C9 -----------------------------------------------------------------------------------

def test_parse_strips_thinking_and_fences():
    raw = '<think>hidden</think>\n```json\n' + reply() + '\n```'
    assert e.check(raw, DOC).status == 'ok'


def test_parse_handles_braces_and_escapes_in_strings():
    raw = 'Here: ' + reply(summary='Brace } and quote \\" inside.\nLVEF 55%.')
    assert e.parse(raw)['summary'].startswith('Brace }')


@pytest.mark.parametrize('raw,reason', [
    ('not json at all', 'not_json'),
    ('{"summary": "only one key"}', 'keys_missing'),
])
def test_unusable_reply_fails_then_retries_once(raw, reason):
    first = e.check(raw, DOC)
    assert first.status == 'failed' and first.reason == reason and first.retry and first.result is None
    assert not e.check(raw, DOC, final=True).retry


def test_output_limit_is_a_failed_attempt():
    o = e.check(reply(), DOC, finish_reason='length')
    assert o.status == 'failed' and o.reason == 'output_limit' and o.retry


def test_copied_placeholder_fails():
    o = e.check(reply(document_type='{type as stated or evident, e.g. letter}'), DOC)
    assert o.status == 'failed' and o.reason == 'placeholder_copied'


# ---- C3 ----------------------------------------------------------------------------------------

def test_summary_list_becomes_a_string():
    o = e.check(reply(summary=['Metoprolol ceased.', 'LVEF 55%.']), DOC)
    assert o.result['summary'] == 'Metoprolol ceased.\nLVEF 55%.'


def test_near_miss_labels_are_mapped():
    meds = json.loads(reply())['medication_changes']
    meds[0]['change'] = 'ceased'
    meds[1]['change'] = 'Held'
    o = e.check(reply(medication_changes=meds,
                      problems=[{'term': 'bradycardia', 'status': 'active', 'date_stated': '',
                                 'evidence': 'ceased because of bradycardia'}]), DOC)
    changes = [m['change'] for m in o.result['medication_changes']]
    assert changes == ['stopped', 'withheld']
    assert o.result['problems'][0]['status'] == 'ongoing'
    assert o.checks['labels_mapped'] == 3


def test_unknown_labels_become_neutral():
    meds = json.loads(reply())['medication_changes']
    meds[0]['change'] = 'adjusted somehow'
    o = e.check(reply(medication_changes=meds[:1],
                      procedures_stated=[{'term': 'Echocardiogram', 'when': 'maybe',
                                          'evidence': 'Echocardiogram shows LVEF'}]), DOC)
    assert o.result['medication_changes'][0]['change'] == 'other'
    assert o.result['procedures_stated'][0]['when'] == ''


def test_score_out_of_range_is_dropped_not_guessed():
    o = e.check(reply(clinical_score=9), DOC)
    assert o.result['clinical_score'] is None and o.checks['score_missing']


# ---- C4 ----------------------------------------------------------------------------------------

def test_quote_not_in_document_drops_the_item():
    meds = json.loads(reply())['medication_changes']
    meds.append({'drug': 'Atorvastatin', 'change': 'started', 'setting': 'on_discharge_or_ongoing',
                 'date_stated': '', 'detail': '', 'evidence': 'atorvastatin 40 mg started'})
    o = e.check(reply(medication_changes=meds), DOC)
    assert [m['drug'] for m in o.result['medication_changes']] == ['Metoprolol', 'Ramipril']
    assert o.checks['dropped_quote'] == 1


def test_one_word_quote_counts_only_as_the_items_own_name():
    ok = e.check(reply(), DOC)                       # 'Hypertension' quoting itself
    assert [d['term'] for d in ok.result['diagnoses_stated']] == ['Hypertension']
    bad = e.check(reply(diagnoses_stated=[{'term': 'Heart disease', 'new': None, 'date_stated': '',
                                           'evidence': 'Hypertension'}]), DOC)
    assert bad.result['diagnoses_stated'] == [] and bad.checks['dropped_quote'] == 1


def test_quote_shortened_with_ellipsis_counts_when_parts_are_in_order():
    meds = json.loads(reply())['medication_changes']
    meds[0]['evidence'] = 'Metoprolol was ceased... bradycardia'
    meds[1]['evidence'] = 'continues unchanged... Ramipril 5 mg'   # wrong order
    o = e.check(reply(medication_changes=meds), DOC)
    assert [m['drug'] for m in o.result['medication_changes']] == ['Metoprolol']


def test_quote_matching_ignores_case_spacing_and_curly_quotes():
    doc = DOC.replace('No evidence of heart failure', 'No  evidence of “heart failure”')
    neg = [{'term': 'heart failure', 'evidence': 'no evidence of "heart failure"'}]
    o = e.check(reply(negatives_stated=neg), doc)
    assert len(o.result['negatives_stated']) == 1


# ---- C5 / C6 -----------------------------------------------------------------------------------

def test_hospital_only_medicine_is_dropped():
    meds = json.loads(reply())['medication_changes']
    meds[0]['setting'] = 'in_hospital'
    o = e.check(reply(medication_changes=meds), DOC)
    assert [m['drug'] for m in o.result['medication_changes']] == ['Ramipril']
    assert o.checks['dropped_in_hospital'] == 1


def test_duplicate_medicine_change_counts_once():
    meds = json.loads(reply())['medication_changes']
    dup = dict(meds[0], drug='Metoprolol tartrate', evidence='Metoprolol was ceased')
    o = e.check(reply(medication_changes=meds + [dup]), DOC)
    assert len(o.result['medication_changes']) == 2 and o.checks['dropped_duplicate'] == 1


# ---- C7 ----------------------------------------------------------------------------------------

def test_one_unsupported_figure_means_review():
    o = e.check(reply(summary='LVEF 55%.\nReview in 8 weeks.\nRamipril 5 mg.'), DOC)
    assert o.status == 'review' and o.checks['summary_figures_unsupported'] == 1


def test_unreliable_summary_retries_then_is_withheld_but_items_stay():
    bad = reply(summary='LVEF 35%.\nReview in 12 weeks.')
    first = e.check(bad, DOC)
    assert first.status == 'withheld' and first.retry and first.result is None
    final = e.check(bad, DOC, final=True)
    assert final.status == 'withheld' and not final.retry
    assert final.result['summary'] == '' and len(final.result['medication_changes']) == 2


# ---- C8 ----------------------------------------------------------------------------------------

def test_no_clinical_content_is_a_valid_result_with_empty_lists():
    o = e.check(reply(no_clinical_content=True, summary=''), DOC)
    assert o.status == 'no_content' and not o.retry
    assert all(o.result[k] == [] for k in e.LISTS)


def test_checks_hold_counts_only():
    o = e.check(reply(), DOC)
    assert all(isinstance(v, (int, bool)) for v in o.checks.values())
