"""The hub's ears (ADR-016): a recorded clip sent to Whisper in its own container, with the
device names as a hint, and the words back. Against a fake Whisper."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import pytest

from wattsitter import config, hear

CLIP = b"\0\0\0\x1cftypmp42" + b"\0" * 40  # what an iPhone's recording starts with


class FakeWhisper:
    """The ears' /hear: a clip in, its words out as JSON. `answer` sets what it sends back."""

    def __init__(self) -> None:
        self.heard: list[tuple[bytes, str]] = []
        self.answer: tuple[int, bytes] = (200, b'{"text": "Switch the Desk 1 off at 940."}')
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                clip = self.rfile.read(int(self.headers["Content-Length"]))
                fake.heard.append((clip, unquote(self.headers["X-Names"])))
                code, data = fake.answer
                self.send_response(code)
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
def whisper():
    w = FakeWhisper()
    yield w
    w.stop()


def test_a_clip_comes_back_as_words_with_the_device_names_as_a_hint(whisper):
    assert hear.listen(whisper.url, CLIP, ["Desk 1", "Küche"]) == "Switch the Desk 1 off at 9:40."
    assert whisper.heard == [(CLIP, "Desk 1, Küche")]


def test_a_clip_with_no_speech_comes_back_as_no_words(whisper):
    whisper.answer = (200, b'{"text": "  "}')
    assert hear.listen(whisper.url, CLIP, []) == ""


@pytest.mark.parametrize("answer", [
    (500, b"oops"), (200, b"<html>not JSON"), (200, b"[]"), (200, b"{}"), (200, b'{"text": 3}'),
])  # fmt: skip
def test_ears_that_fail_or_send_no_words_are_unavailable(whisper, answer):
    whisper.answer = answer
    with pytest.raises(hear.Unavailable):
        hear.listen(whisper.url, CLIP, [])


def test_ears_that_are_not_running_are_unavailable(whisper):
    url = whisper.url
    whisper.stop()
    with pytest.raises(hear.Unavailable):
        hear.listen(url, CLIP, [])


def test_a_clip_it_cannot_read_is_the_clips_fault(whisper):
    whisper.answer = (422, b"not audio")
    with pytest.raises(ValueError, match="could not read"):
        hear.listen(whisper.url, CLIP, [])


@pytest.mark.parametrize("clip", [b"", b"x" * (hear.CLIP_MAX + 1)])
def test_no_clip_or_too_long_a_one_is_refused_before_any_call(whisper, clip):
    with pytest.raises(ValueError, match="clip"):
        hear.listen(whisper.url, clip, [])
    assert whisper.heard == []


@pytest.mark.parametrize(("heard", "written"), [
    ("Switch the fan off at 940.", "Switch the fan off at 9:40."),
    ("Turn it on at 550 on weekdays", "Turn it on at 5:50 on weekdays"),
    ("Keep the lamp on until 8.05 tonight.", "Keep the lamp on until 8:05 tonight."),
    ("Turn it on at 10.25", "Turn it on at 10:25"),
    ("switch it off At 1940", "switch it off At 19:40"),
    ("on from 6.30 until 1115, please", "on from 6:30 until 11:15, please"),
    ("Off after 7.15.", "Off after 7:15."),
    ("off before 1000", "off before 10:00"),
])  # fmt: skip
def test_a_time_heard_without_its_colon_gets_it(heard, written):
    """Whisper wrote "at 940" for 9:40 in 4 of 17 lines (2026-12-24)."""
    assert hear.times(heard) == written


@pytest.mark.parametrize("text", [
    "Is it running at 940 watts?",  # an amount, not a time
    "It ran at 1.20 kWh a day",
    "Is the mains at 230 volts?",
    "off after 100 minutes",
    "It sits at 100%",
    "at 975 now",  # no such minute
    "at 2540 now",  # no such hour
    "Compare it until 2026",  # a year
    "It used 940 yesterday",  # nothing says it is a time
    "at 8.5 tonight",  # one digit after the dot: it could be anything
    "at 1.205",
    "at 12345",
    "Switch it off at 9:40.",  # right already
    "What does it do at 9 at night?",
])  # fmt: skip
def test_other_numbers_stay_as_heard(text):
    assert hear.times(text) == text


def test_the_hubs_ears_are_off_unless_set(monkeypatch):
    monkeypatch.delenv("WATTSITTER_EARS", raising=False)
    assert config.ears() == ""
    monkeypatch.setenv("WATTSITTER_EARS", "http://127.0.0.1:8096/")
    assert config.ears() == "http://127.0.0.1:8096"


def test_words_longer_than_a_message_are_cut(whisper):
    whisper.answer = (200, json.dumps({"text": "a " * 900}).encode())
    assert len(hear.listen(whisper.url, CLIP, [])) <= 1000
