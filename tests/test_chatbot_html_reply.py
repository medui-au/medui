"""The patient chatbot's Open button takes a loose piece of HTML as well as a whole page (ADR-300)."""
from pathlib import Path

PAGE = (Path(__file__).parent.parent / 'app/templates/clinical/chatbot_panel.html').read_text()


def _function(name):
    start = PAGE.index(f'function {name}(')
    return PAGE[start:PAGE.index('\n  }\n', start)]


def test_a_whole_page_is_looked_for_before_a_piece():
    body = _function('extractHtmlDoc')
    assert body.index('if (bare) return bare[0];') < body.index('extractHtmlPiece(text)')


def test_a_piece_must_be_most_of_the_reply():
    assert 'body.length * 2 >= whole.length && isPiece(body)' in _function('extractHtmlPiece')


def test_a_wrapped_piece_cannot_run_scripts_or_fetch_files():
    body = _function('wrapHtmlPiece')
    assert "default-src \\'none\\'" in body and 'script-src' not in body and '<meta charset="utf-8">' in body
