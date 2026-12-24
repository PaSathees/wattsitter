"""The ears' own small server (ears/server.py), with a fake model: what it hands Whisper,
what it answers, and what it refuses. CI's start-up test runs the real one."""

import http.client
import importlib.util
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

FILE = Path(__file__).parent.parent / "ears" / "server.py"
SPEC = importlib.util.spec_from_file_location("ears_server", FILE)
assert SPEC and SPEC.loader
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)


class FakeModel:
    def __init__(self) -> None:
        self.asked: list[tuple[object, dict]] = []

    def transcribe(self, audio, **options):
        self.asked.append((audio, options))
        return iter([SimpleNamespace(text=" Is the lamp"), SimpleNamespace(text=" on? ")]), None


def decode(clip):
    if clip == b"broken":
        raise RuntimeError("no audio stream")
    return list(range(server.LONGEST_S * server.RATE + 5))


@pytest.fixture
def ears():
    model = FakeModel()
    s = server.serve(model, decode, host="127.0.0.1", port=0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield model, f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


def ask(url, clip=b"clip", path="/hear", names="Desk%201%2C%20K%C3%BCche"):
    req = urllib.request.Request(url + path, data=clip, headers={"X-Names": names})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as err:
        return err.code, b""


def test_a_clip_comes_back_as_one_line_of_words(ears):
    _, url = ears
    assert ask(url) == (200, b'{"text": "Is the lamp on?"}')


def test_whisper_gets_the_names_as_a_hint_and_skips_silence(ears):
    """vad_filter: a clip with no speech gives no words. Without it, Whisper makes some up."""
    model, url = ears
    ask(url)
    ask(url, names="")
    first, second = (options for _, options in model.asked)
    assert first["hotwords"] == "Desk 1, Küche" and second["hotwords"] is None
    assert first["vad_filter"] is True and first["language"] == "en"


def test_only_the_first_minute_is_heard(ears):
    model, url = ears
    ask(url)
    assert len(model.asked[0][0]) == server.LONGEST_S * server.RATE


@pytest.mark.parametrize(("clip", "path", "code"), [
    (b"broken", "/hear", 422),  # not a recording
    (b"", "/hear", 413),
    (b"clip", "/other", 404),
])  # fmt: skip
def test_what_it_refuses(ears, clip, path, code):
    model, url = ears
    assert ask(url, clip, path)[0] == code
    assert model.asked == []


def test_a_clip_that_is_too_big_is_refused_before_it_is_read(ears):
    model, url = ears
    c = http.client.HTTPConnection(url.removeprefix("http://"), timeout=5)
    c.putrequest("POST", "/hear")
    c.putheader("Content-Length", str(server.CLIP_MAX + 1))
    c.endheaders()
    assert c.getresponse().status == 413 and model.asked == []
    c.close()


def test_a_model_that_fails_is_a_500_and_the_next_clip_still_works(ears, monkeypatch):
    model, url = ears
    monkeypatch.setattr(model, "transcribe", lambda *a, **k: 1 / 0)
    assert ask(url)[0] == 500
    monkeypatch.undo()
    assert ask(url)[0] == 200
