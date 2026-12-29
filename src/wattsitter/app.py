"""The web app: the pages (web/), the taps from the phone, and the chats (web/chat.py).

Pages need the owner's login (web/login.py): Tailscale or a password. The phone's buttons
need none: each carries a token signed with the secret, so a guessed address does nothing,
and once a question is answered its token does nothing either. The jobs run apart from this
app (`wattsitter run`).
"""

from datetime import date, datetime
from sqlite3 import Connection

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from wattsitter import __version__, actuator, config, jobs, notify, store
from wattsitter.config import Config
from wattsitter.notify import Message, NotSent, Publish
from wattsitter.web import (
    activity,
    assistant,
    chat,
    devices,
    groups,
    headers,
    hear,
    home,
    login,
    notifications,
    patterns,
    plan,
    speech,
    timeline,
    voice,
)
from wattsitter.web import settings as settings_page
from wattsitter.web.deps import (  # noqa: F401 (re-exported: tests override these)
    WEB,
    Cfg,
    Db,
    Now,
    Say,
    Secret,
    back_here,
    clock,
    connect,
    database,
    known,
    pages,
    publisher,
    secret,
    settings,
    stepper,
    toast_url,
)

ANYWAY = "Switch off anyway"  # the second tap, after the warning that a device is in use

config.refuse_old_names()
app = FastAPI(title="Wattsitter", version=__version__)
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
app.add_middleware(login.HostCheck)
app.add_middleware(headers.SecurityHeaders)  # added last, so it wraps the host check too
app.include_router(login.router)
app.include_router(home.router)
app.include_router(patterns.router)
app.include_router(activity.router)
app.include_router(notifications.router)
app.include_router(devices.router)
app.include_router(groups.router)
app.include_router(settings_page.router)
app.include_router(chat.router)
app.include_router(assistant.router)
app.include_router(plan.router)
app.include_router(timeline.router)
app.include_router(voice.router)
app.include_router(hear.router)
app.include_router(speech.router)


@app.exception_handler(actuator.CannotSend)
def cannot_send(_: Request, err: actuator.CannotSend) -> JSONResponse:
    return JSONResponse({"detail": str(err)}, status_code=409)


Tapped = Response  # the done page, or back to Home with a toast (FastAPI takes no union)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check for the hub's service manager and CI."""
    return {"status": "ok", "version": __version__}


@app.post("/answer/{question_id}/{choice}/{tok}", response_class=HTMLResponse)
def answer(request: Request, question_id: int, choice: int, tok: str, cfg: Cfg, key: Secret,
           now: Now, say: Say, data: Db) -> Tapped:  # fmt: skip
    """A tap on one choice of one question."""
    if not notify.valid(key, tok, question_id, choice):
        raise HTTPException(403, "Not a button from this hub")
    try:
        return _answered(request, question_id, choice, cfg, key, now, say, data)
    except actuator.InUse as err:
        return _warned(request, str(err), notify.anyway_url("", key, question_id, choice), say,
                       _hub(cfg))  # fmt: skip


@app.post("/anyway/{question_id}/{choice}/{tok}", response_class=HTMLResponse)
def anyway(request: Request, question_id: int, choice: int, tok: str, cfg: Cfg, key: Secret,
           now: Now, say: Say, data: Db) -> Tapped:  # fmt: skip
    """Switch off anyway: the same answer, after the warning that the device is in use."""
    if not notify.valid(key, tok, "anyway", question_id, choice):
        raise HTTPException(403, "Not a button from this hub")
    return _answered(request, question_id, choice, cfg, key, now, say, data, anyway=True)


@app.post("/undo/{write_id}/{tok}", response_class=HTMLResponse)
def undo(request: Request, write_id: int, tok: str, cfg: Cfg, key: Secret, now: Now, say: Say,
         data: Db) -> Tapped:  # fmt: skip
    """Switch a plug back on after a switch off, from the inbox or the phone."""
    if not notify.valid(key, tok, "undo", write_id):
        raise HTTPException(403, "Not a button from this hub")
    db, site = data
    found = dict(store.undoable(db, site_id=site, since=now - actuator.UNDO_FOR))
    if (plug := found.get(write_id)) is None:
        raise HTTPException(409, "It was changed again since, or it is over a day old.")
    done = actuator.switch(db, cfg, site_id=site, plug=plug, on=True, why=f"undo:{write_id}",
                           now=now)  # fmt: skip
    return _done(request, key, done, say)


@app.post("/ping/{tok}", response_class=HTMLResponse)
def ping(request: Request, tok: str, key: Secret, say: Say) -> Tapped:
    """The phone's tap test (`wattsitter ping`): answers with a message back."""
    if not notify.valid(key, tok, "ping"):
        raise HTTPException(403, "Not a button from this hub")
    return _done(request, key, "Tap works: the phone reached the hub.", say)


@app.post("/night/{night}/{does}/{tok}", response_class=HTMLResponse)
def answer_night(request: Request, night: date, does: str, tok: str, cfg: Cfg, key: Secret,
                 now: Now, say: Say, data: Db) -> Tapped:  # fmt: skip
    """One tap for the night's questions, from the morning message."""
    if not notify.valid(key, tok, night, does):
        raise HTTPException(403, "Not a button from this hub")
    db, site = data
    try:
        done = jobs.answer_night(db, cfg, site_id=site, night=night, does=does, now=now)
    except LookupError as err:
        raise HTTPException(409, err.args[0]) from None
    return _done(request, key, done, say, _switched(db, cfg, key, site, now), _hub(cfg))


def _answered(request: Request, question_id: int, choice: int, cfg: Config, key: str,
              now: datetime, say: Publish | None, data: tuple[Connection, int], *,
              anyway: bool = False) -> Tapped:  # fmt: skip
    db, site = data
    try:
        done = jobs.answer(db, cfg, site_id=site, question_id=question_id, choice=choice,
                           now=now, anyway=anyway)  # fmt: skip
    except LookupError as err:
        raise HTTPException(409, err.args[0]) from None
    return _done(request, key, done, say, _switched(db, cfg, key, site, now), _hub(cfg))


def _warned(request: Request, text: str, url: str, say: Publish | None, hub: str) -> Tapped:
    """The device is in use: say so on the page and the phone, each with a button to switch
    it off anyway. Never a toast: that has no button."""
    if say:
        try:
            say(Message("Still in use?", text, (notify.Button(ANYWAY, f"{hub}{url}"),)))
        except NotSent:
            pass  # the page says it, and the question is still open
    return pages.TemplateResponse(request, "done.html", {
        "title": "Still in use?", "page": "timeline", "lines": [text], "back": "/timeline",
        "anyway": {"url": url, "label": ANYWAY}, "back_label": "Leave it on"})  # fmt: skip


def _hub(cfg: Config) -> str:
    return cfg.owner.inbox_url if cfg.owner else ""


def _switched(db: Connection, cfg: Config, key: str, site: int, now: datetime
              ) -> list[tuple[str, str]]:  # fmt: skip
    """Undo buttons for what this tap switched off: its rows are stamped with its time."""
    return home.undo_rows(db, cfg, key, site, since=now)


def _done(request: Request, key: str, text: str, say: Publish | None,
          undo: list[tuple[str, str]] | None = None, hub: str = ""
          ) -> Tapped:  # fmt: skip
    """What the tap did: as a page and as a quiet message (the phone), with a button to
    switch back on anything it switched off. hub: the phone's address for the hub. A tap on
    the Timeline or Insights (in the background) goes back there with a toast: the
    Overview's Actions has the Switch back on."""
    undo = undo or []
    if say:
        buttons = tuple(
            notify.Button(f"Switch {name} back on", f"{hub}{url}") for name, url in undo
        )
        try:
            say(Message("Done", text, buttons[: notify.MAX_BUTTONS], quiet=True))
        except NotSent:
            pass  # the answer is saved; only the echo is lost
    if page := back_here(request):
        return RedirectResponse(toast_url(page, text, key), status_code=303)
    return pages.TemplateResponse(request, "done.html", {
        "title": "Done", "page": "timeline", "lines": text.splitlines(), "back": "/timeline",
        "undo": undo, "back_label": "Back to the timeline"})  # fmt: skip
