"""The ears' server (ADR-016): POST /hear takes a recorded clip and gives its words as JSON.

One clip at a time, on purpose: Whisper uses every core it is given, and a home has one
owner talking. The clip lives in memory only while it is heard. Nothing is written or logged.
"""

import io
import json
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import unquote

CLIP_MAX = 4_000_000  # bytes, as in the app (hear.py)
LONGEST_S = 60  # seconds heard; the rest of a longer clip is dropped
RATE = 16000  # samples a second, as Whisper takes them
THREADS = 4


def heard(model: Any, audio: Any, names: str) -> str:
    """The words, on one line. vad_filter leaves out silence, where Whisper makes words up."""
    parts, _ = model.transcribe(audio, language="en", beam_size=5, temperature=0,
                                condition_on_previous_text=False, without_timestamps=True,
                                vad_filter=True, hotwords=names or None)  # fmt: skip
    return " ".join(" ".join(p.text for p in parts).split())


def serve(model: Any, decode: Callable[[bytes], Any], *, host: str, port: int) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        timeout = 10  # seconds a sender may go quiet: one stuck clip cannot block the next

        def do_POST(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            if self.path != "/hear":
                return self.send_error(404)
            if not 0 < size <= CLIP_MAX:
                return self.send_error(413)
            clip = self.rfile.read(size)
            try:
                audio = decode(clip)[: LONGEST_S * RATE]
            except Exception:  # the decoder has many errors: all mean "not a recording"
                return self.send_error(422)
            try:
                text = heard(model, audio, unquote(self.headers.get("X-Names", "")))
            except Exception as err:
                print(f"could not hear a clip: {type(err).__name__}", flush=True)
                return self.send_error(500)
            body = json.dumps({"text": text}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    return HTTPServer((host, port), Handler)


def main() -> None:
    from faster_whisper import WhisperModel, decode_audio  # pyright: ignore[reportMissingImports]

    model = WhisperModel("/model", device="cpu", compute_type="int8", cpu_threads=THREADS)

    def decode(clip: bytes) -> Any:
        return decode_audio(io.BytesIO(clip), sampling_rate=RATE)

    serve(model, decode, host="0.0.0.0", port=5000).serve_forever()


if __name__ == "__main__":
    main()
