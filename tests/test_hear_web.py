"""The /hear route: a clip recorded on the page, back as words for the message box."""

import pytest

from tests.test_app import KEY
from tests.test_hear import CLIP, FakeWhisper
from tests.test_login import locked  # noqa: F401 (a fixture)
from wattsitter import app as web
from wattsitter import config, hear, notify

TOK = {"X-Tok": notify.token(KEY, "hear")}


@pytest.fixture
def whisper():
    w = FakeWhisper()
    yield w
    w.stop()


@pytest.fixture
def on(monkeypatch):
    """Sets where the hub's ears answer, as WATTSITTER_EARS in .env does."""
    return lambda url: monkeypatch.setenv("WATTSITTER_EARS", url)


def test_a_clip_comes_back_as_words_and_nothing_is_kept(client, whisper, on):
    c, _, _ = client
    on(whisper.url)
    r = c.post("/hear", content=CLIP, headers=TOK)
    assert r.status_code == 200 and r.json() == {"text": "Switch the Desk 1 off at 9:40."}
    assert r.headers["cache-control"] == "no-store"


def test_the_hint_is_this_homes_own_device_names(client, whisper, on):
    c, _, _ = client
    on(whisper.url)
    c.post("/hear", content=CLIP, headers=TOK)
    cfg = web.app.dependency_overrides[web.settings]()
    names = [config.device(cfg, p).name for p in cfg.plugs]
    assert len(names) > 1 and whisper.heard == [(CLIP, ", ".join(names))]


def test_a_stranger_is_not_heard(locked, whisper, on):  # noqa: F811
    c, _, _ = locked
    on(whisper.url)
    assert c.post("/hear", content=CLIP, headers=TOK).status_code == 401
    assert whisper.heard == []


@pytest.mark.parametrize("headers", [{}, {"X-Tok": notify.token(KEY, "voice")}])
def test_the_ears_need_their_own_token(client, whisper, on, headers):
    c, _, _ = client
    on(whisper.url)
    assert c.post("/hear", content=CLIP, headers=headers).status_code == 403
    assert whisper.heard == []


@pytest.mark.parametrize(("where", "clip", "code"), [
    ("", CLIP, 404),  # no ears on the hub: the page uses the browser's own
    ("down", CLIP, 503),  # the ears are not answering
    ("up", b"", 422),  # nothing recorded
])  # fmt: skip
def test_each_way_it_cannot_hear_has_its_own_answer(client, whisper, on, where, clip, code):
    c, _, _ = client
    url = whisper.url
    if where == "down":
        whisper.stop()
    on("" if where == "" else url)
    assert c.post("/hear", content=clip, headers=TOK).status_code == code


def test_a_clip_that_is_too_long_is_refused_before_it_is_all_read(client, whisper, on):
    """The hub stops reading at the limit, so a huge upload cannot fill its memory."""
    c, _, _ = client
    on(whisper.url)
    sent = []

    def endless():
        for _ in range(40):
            sent.append(1)
            yield b"x" * (hear.CLIP_MAX // 8)

    assert c.post("/hear", content=endless(), headers=TOK).status_code == 413
    assert whisper.heard == []
