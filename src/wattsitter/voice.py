"""The hub's voice (ADR-015): a reply read aloud in one natural voice on every phone, with
nothing to set up and no text leaving the home.

Piper's HTTP server runs in its own container (compose.yaml "voice"), with one voice built
into its image. It is GPL-3.0, so the app never imports it: it only sends a sentence over
HTTP and gets WAV audio back. The page asks for a reply a sentence at a time, so the first
words play while the next are made.
"""

import json
import urllib.error
import urllib.request

TEXT_MAX = 400  # one sentence of a reply: the page sends them one by one
WAIT_S = 5.0  # under the page's own wait (6 s, chat.js), so the page hears "not now" first
AUDIO_MAX = 8_000_000  # bytes: about three minutes of speech, far past one sentence


class Unavailable(Exception):
    """The voice did not answer with audio: down, failed, or something else on its port."""


def speak(base: str, text: str, *, timeout_s: float = WAIT_S) -> bytes:
    """`text` as WAV audio, from the voice at `base` (http://127.0.0.1:8095). Raises
    ValueError for no words or more than a sentence, Unavailable if it gives no audio."""
    if not (text := text.strip()) or len(text) > TEXT_MAX:
        raise ValueError(f"Send one sentence, of 1 to {TEXT_MAX} characters.")
    req = urllib.request.Request(f"{base}/synthesize", data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"})  # fmt: skip
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 (our own URL)
            audio = resp.read(AUDIO_MAX + 1)
    except (urllib.error.URLError, OSError) as err:  # HTTPError is a URLError
        raise Unavailable(str(err)) from None
    if not audio.startswith(b"RIFF") or len(audio) > AUDIO_MAX:
        raise Unavailable("the voice sent something that is not WAV audio")
    return audio
