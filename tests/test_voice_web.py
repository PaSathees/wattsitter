"""The /voice route: one sentence of a reply as the hub's audio, for the page to play;
and the message bar telling the page whether the hub has a voice."""

import re

import pytest

from tests.test_app import KEY
from tests.test_login import locked  # noqa: F401 (a fixture)
from tests.test_voice import WAV, FakePiper
from wattsitter import notify
from wattsitter.web import headers

TOK = notify.token(KEY, "voice")


@pytest.fixture
def piper():
    p = FakePiper()
    yield p
    p.stop()


@pytest.fixture
def on(monkeypatch):
    """Sets where the hub's voice answers, as WATTSITTER_VOICE in .env does."""
    return lambda url: monkeypatch.setenv("WATTSITTER_VOICE", url)


def test_a_sentence_comes_back_as_the_hubs_audio(client, piper, on):
    c, _, _ = client
    on(piper.url)
    r = c.post("/voice", data={"tok": TOK, "text": "Desk 2 uses 26 watts."})
    assert r.status_code == 200 and r.content == WAV
    assert r.headers["content-type"] == "audio/wav" and r.headers["cache-control"] == "no-store"


def test_a_stranger_gets_no_voice(locked, piper, on):  # noqa: F811
    """Behind the login like every chat: else anyone on the network could use the hub."""
    c, _, _ = locked
    on(piper.url)
    assert c.post("/voice", data={"tok": TOK, "text": "Hi."}).status_code == 401
    assert piper.heard == []


def test_the_voice_needs_its_own_token(client, piper, on):
    c, _, _ = client
    on(piper.url)
    ask = notify.token(KEY, "ask")
    assert c.post("/voice", data={"tok": ask, "text": "Hi."}).status_code == 403
    assert piper.heard == []


@pytest.mark.parametrize(("where", "text", "code"), [
    ("", "Hi.", 404),  # no voice on the hub: the page uses the phone's
    ("down", "Hi.", 503),  # the voice is not answering
    ("up", "x" * 401, 422),  # more than a sentence
])  # fmt: skip
def test_each_way_it_cannot_speak_has_its_own_answer(client, piper, on, where, text, code):
    c, _, _ = client
    url = piper.url
    if where == "down":
        piper.stop()
    on("" if where == "" else url)
    assert c.post("/voice", data={"tok": TOK, "text": text}).status_code == code


def test_the_message_bar_says_whether_the_hub_has_a_voice(client, piper, on):
    c, _, _ = client
    for url in (piper.url, ""):
        on(url)
        for page in ("/timeline", "/setup/Plug-1"):
            form = re.search(r'<footer class="msgbar">.*?(<form [^>]*>)', c.get(page).text, re.S)
            assert form and (f'data-voice="{TOK}"' in form.group(1)) == bool(url), (page, url)


def test_the_page_may_play_audio_from_the_hub_and_its_own_blobs():
    assert "media-src 'self' blob:" in headers.POLICY
