"""/speech-test: the mic, measured (EV-48). The owner reads set lines into the app's own
message bar and mic (chat.js, as in every chat), and each line is scored as it comes in.
After the last line the page shows the scores. Each phone keeps its own set, on the hub."""

import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from wattsitter import config, notify, speech
from wattsitter.config import Config
from wattsitter.web.deps import Cfg, Field, Now, Secret, Shell, Tok, ears_tok, pages, require
from wattsitter.web.login import Owner

router = APIRouter(dependencies=[Owner])
BASE = "/speech-test"
ONE_LINE = threading.Lock()  # a line is read, checked and saved as one step


def _set(request: Request, cfg: Config) -> tuple[Path, str, list[str], list[speech.Line]]:
    """Where the sets are kept, this phone, the device names and the lines to read."""
    names = [config.device(cfg, p).name for p in cfg.plugs]
    folder = cfg.app_db.parent / "speech"
    return folder, speech.phone(request.headers.get("user-agent", "")), names, speech.lines(names)


def _view(rows: list[speech.Row], names: list[str], todo: list[speech.Line]) -> dict:
    n = len(rows)
    return {"total": len(todo), "next": todo[n] if n < len(todo) else None, "n": n + 1,
            "result_": speech.summary(rows, names) if n >= len(todo) else None}  # fmt: skip


def marks(row: speech.Row, names: list[str]) -> list[str]:
    """One line's scores, in words."""
    out = [f"Words right {1 - speech.wer(row.line.text, row.heard):.0%}"]
    if row.line.keys:
        out.append("Numbers right" if speech.keys_right(row.line, row.heard) else "Numbers missed")
    if (f := speech.found(row.line, row.heard, names)) is not None:
        out.append("Device found" if f else "Device missed")
    return out


@router.get(BASE, response_class=HTMLResponse, dependencies=[Shell])
def page(request: Request, cfg: Cfg, key: Secret) -> HTMLResponse:
    folder, phone, names, todo = _set(request, cfg)
    rows = speech.saved(folder, phone)
    return pages.TemplateResponse(request, "speech.html", {
        "title": "Test the mic", "page": "settings", "base": BASE, "hint": "Read the line",
        "tok": notify.token(key, "speech"), "voice": "", "ears": ears_tok(key),
        "marks": marks, "names": names, "rows": rows, "todo": todo,
        **_view(rows, names, todo)})  # fmt: skip


@router.post(f"{BASE}/say", response_class=HTMLResponse)
def say(request: Request, tok: Tok, text: Field, cfg: Cfg, key: Secret, now: Now
        ) -> Response:  # fmt: skip
    """One line read: saved and scored, then the next line, or the scores after the last.
    The same words again just after are a second tap on Send: nothing more is saved."""
    require(key, tok, "speech")
    if len(heard := text.strip()) > speech.HEARD_MAX:
        raise HTTPException(422, f"A line is at most {speech.HEARD_MAX} characters.")
    folder, phone, names, todo = _set(request, cfg)
    with ONE_LINE:
        if speech.just_saved(folder, phone, heard, now):
            return Response(status_code=204)  # htmx shows nothing for a 204
        rows = speech.saved(folder, phone)
        if len(rows) >= len(todo):
            raise HTTPException(409, "This set is done. Start again for a new one.")
        speech.save(folder, phone, todo[len(rows)], heard, now)
    rows = speech.saved(folder, phone)
    return pages.TemplateResponse(request, "_speech_said.html", {
        "row": rows[-1], "marks": marks, "names": names, "base": BASE,
        "tok": notify.token(key, "speech"), **_view(rows, names, todo)})  # fmt: skip


@router.post(f"{BASE}/again")
def again(request: Request, tok: Tok, cfg: Cfg, key: Secret, now: Now) -> RedirectResponse:
    require(key, tok, "speech")
    folder, phone, _, _ = _set(request, cfg)
    speech.start_again(folder, phone, now)
    return RedirectResponse(BASE, status_code=303)
