"""The scribe page and refused saves (ADR-269)."""
import re
from pathlib import Path

import pytest

from tests.test_practice_protocols import _client, ctx, needs_db  # noqa: F401

JS = Path(__file__).resolve().parents[1] / 'app/static/js/scribe.js'


@pytest.fixture(autouse=True)
def _ai_on(request):
    if 'ctx' in request.fixturenames:
        request.getfixturevalue('ctx').app.config['AI_ENABLED'] = True      # the scribe's pages are 404 without it


@needs_db
def test_an_expired_token_is_refused_with_a_page_and_a_fresh_one_works(ctx, monkeypatch):
    from flask import current_app, g
    monkeypatch.setitem(current_app.config, 'WTF_CSRF_ENABLED', True)
    c = _client(ctx, ctx.doc)
    url = '/voice/patient/1/sync'
    refused = c.post(url, json={'content': ''}, headers={'X-CSRFToken': 'expired'})
    assert refused.status_code == 400 and not refused.is_json                 # how the page tells it from a real answer
    g.pop('csrf_token', None)                       # the tests share one app context, so flask-wtf's per-request token would be reused
    fresh = c.get('/voice/csrf-token')
    assert fresh.json['user_id'] == ctx.doc.id and fresh.headers['Cache-Control'] == 'no-store'
    assert c.post(url, json={'content': ''}, headers={'X-CSRFToken': fresh.json['token']}).status_code == 200


@needs_db
def test_no_token_without_signing_in(ctx):
    from flask import current_app
    r = current_app.test_client().get('/voice/csrf-token')
    assert r.status_code == 302 and '/auth/login' in r.location


@needs_db
def test_a_refused_save_gives_no_transcript_id(ctx):
    r = _client(ctx, ctx.doc).post('/voice/patient/1/save', json={'transcript': '', 'session_id': 'x'})
    assert r.status_code == 400 and r.json['error'] and 'transcript_id' not in r.json


def test_every_post_but_the_audio_goes_through_the_checked_one():
    js = JS.read_text()
    assert len(re.findall(r"method:\s*'POST'", js)) == 2 and "fetch(CHUNK_URL, { method: 'POST'" in js
