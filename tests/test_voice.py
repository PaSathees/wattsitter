"""The hub's voice (ADR-015): a reply's sentence sent to Piper's HTTP server, in its own
container, and its WAV audio back. Against a fake Piper."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wattsitter import config, voice

WAV = b"RIFF" + b"\0" * 40  # enough to pass for audio


class FakePiper:
    """Piper's /synthesize: JSON in, WAV out. `answer` sets what it sends back."""

    def __init__(self) -> None:
        self.heard: list[str] = []
        self.answer: tuple[int, bytes] = (200, WAV)
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                fake.heard.append(json.loads(body)["text"])
                code, data = fake.answer
                self.send_response(code)
                self.send_header("Content-Type", "audio/wav")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def piper():
    p = FakePiper()
    yield p
    p.stop()


def test_a_sentence_comes_back_as_wav_audio(piper):
    assert voice.speak(piper.url, "  Desk 2 uses 26 watts. ") == WAV
    assert piper.heard == ["Desk 2 uses 26 watts."]


@pytest.mark.parametrize("answer", [(500, b"oops"), (200, b"<html>not audio")])
def test_a_voice_that_fails_or_sends_no_audio_is_unavailable(piper, answer):
    piper.answer = answer
    with pytest.raises(voice.Unavailable):
        voice.speak(piper.url, "Hello.")


def test_a_voice_that_is_not_running_is_unavailable(piper):
    url = piper.url
    piper.stop()
    with pytest.raises(voice.Unavailable):
        voice.speak(url, "Hello.")


@pytest.mark.parametrize("text", ["", "   ", "x" * (voice.TEXT_MAX + 1)])
def test_no_words_or_too_many_are_refused_before_any_call(piper, text):
    with pytest.raises(ValueError, match="sentence"):
        voice.speak(piper.url, text)
    assert piper.heard == []


def test_the_hub_voice_is_off_unless_set(monkeypatch):
    monkeypatch.delenv("WATTSITTER_VOICE", raising=False)
    assert config.voice() == ""
    monkeypatch.setenv("WATTSITTER_VOICE", "http://127.0.0.1:8095/")
    assert config.voice() == "http://127.0.0.1:8095"
