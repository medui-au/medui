"""Tidy Up without AI (ADR-199). Every text here is invented."""
from app.services.text_tidy import tidy


def test_joins_a_paragraph_broken_mid_sentence():
    text = ('Thank you for seeing this invented patient today, who has had three months of\n'
            'exertional chest tightness relieved by rest. An ECG in the practice showed\n'
            'sinus rhythm with no acute changes.')
    assert tidy(text) == ('Thank you for seeing this invented patient today, who has had three months of '
                          'exertional chest tightness relieved by rest. An ECG in the practice showed '
                          'sinus rhythm with no acute changes.')


def test_a_blank_line_inside_a_sentence_goes_and_paragraphs_keep_one():
    text = ('The patient reports better sleep since the change and\n\n\nless daytime fatigue overall.\n\n\n\n'
            'Plan to review in four weeks with repeat bloods beforehand.')
    assert tidy(text) == ('The patient reports better sleep since the change and less daytime fatigue overall.'
                          '\n\nPlan to review in four weeks with repeat bloods beforehand.')


def test_lists_labels_headings_and_signature_are_kept():
    text = ('Dear Dr Example,\n\n**Assessment**\nBP: 128/80\nWeight: 82 kg\n\nPlan:\n- Start an invented tablet\n'
            '- Repeat HbA1c in three months\n1. Diet review\n2. Exercise\n\nKind regards,\nDr Invented Doctor\n'
            'MBBS FRACGP\n---\nINVENTED MEDICAL CENTRE')
    assert tidy(text) == text


def test_spaces_and_invisible_characters():
    text = 'Seen  today in clinic ,  doing well .​\r\nNo  changes\t needed .  '
    assert tidy(text) == 'Seen today in clinic, doing well.\nNo changes needed.'


def test_short_lines_stand_alone_unless_the_sentence_runs_on():
    assert tidy('Invented Clinic\n1 Example Street\nExampletown') == 'Invented Clinic\n1 Example Street\nExampletown'
    assert tidy('Reviewed with the\nresults today.') == 'Reviewed with the results today.'


def test_words_never_change_and_empty_input():
    text = 'Paracetamol 1 g qid prn.   Max 4 g/24 h.\n\n\nFollow up: GP 1/52 (sooner if worse).'
    out = tidy(text)
    assert out.split() == text.split()
    assert tidy('') == '' and tidy(None) == '' and tidy('\n\n  \n') == ''


def test_table_rows_and_markdown_headings_are_kept():
    text = '## Results\n| Test | Value |\n|---|---|\n| Hb | 135 |'
    assert tidy(text) == text


def test_unbulleted_steps_stay_on_their_own_lines():
    text = ('Preheat the oven to 180 degrees and line a large tray with baking paper\n'
            'Mix the flour, the invented spice blend and the salt in a large bowl\n'
            'Bake for twenty minutes until golden')
    assert tidy(text) == text


def test_a_wrapped_paragraph_of_full_sentences_flows():
    text = ('The invented patient attended for review of their blood pressure today.\n'
            'Home readings have averaged well within the target range this month.\n'
            'No change.')
    assert tidy(text) == ('The invented patient attended for review of their blood pressure today. '
                          'Home readings have averaged well within the target range this month. No change.')
