"""The Assistant's chat (5d), Wattsitter's one chat since T3: it shows at the foot of the
Timeline, and /ask goes there. One running chat for the home; /ask/new starts a fresh one.
The talk streams as in the other chats (web/chat.py). A draft is done only by the owner's
tap: a habit is saved, a timer change and a switch off go through the Actuator, a change
can go on the plan, and a helper's draft (a setup card, a plan talk change) does what its
own chat did. Old /ask and /plan/talk links open this chat.

The chat can be about one device (S5): /ask?plug=X from its page, or Why? on a Home
question, which also shows the Housemate's own reason, written by code.
"""

import threading
from dataclasses import replace
from datetime import datetime, timedelta
from html import escape
from sqlite3 import Connection
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse

from wattsitter import actuator, config, house, notify, store, words
from wattsitter.agents import assistant, review, setup
from wattsitter.config import Config
from wattsitter.llm import StepSend
from wattsitter.web import chat
from wattsitter.web.deps import (
    ONE_TAP,
    Cfg,
    Connect,
    Db,
    Field,
    Model,
    Now,
    Secret,
    Shell,
    Tok,
    ears_tok,
    from_here,
    pages,
    require,
    toast_url,
    voice_tok,
)
from wattsitter.web.login import Owner

router = APIRouter(dependencies=[Owner])
BASE = "/ask"


@router.get("/ask", dependencies=[Shell])
def ask_page(plug: str | None = None) -> RedirectResponse:
    """Old links (T3): the chat is at the foot of the Timeline; ?plug=X keeps its device."""
    return RedirectResponse("/timeline" + (f"?plug={plug}" if plug is not None else ""),
                            status_code=303)  # fmt: skip


@router.get("/plan/talk/{scope}")
def plan_talk() -> RedirectResponse:
    """An old plan talk link (an item or "all"), saved on a phone or in Logs: plan talk is
    in this chat now (T3)."""
    return RedirectResponse(TIMELINE, status_code=303)


@router.get("/ask/new", dependencies=[Shell])
def new(request: Request, now: Now, data: Db) -> RedirectResponse:
    """A fresh chat. The open one is closed and shows in the Timeline if the owner asked
    something in it. It is kept while a reply runs, or is about to start: the owner's
    message came in the last REPLY_DUE (its page opens the reply just after)."""
    db, site = data
    if not from_here(request):
        return RedirectResponse(TIMELINE, status_code=303)
    chat_id, _ = open_chat(db, site, now)
    with chat.RUNS_LOCK:
        if not _busy(db, chat_id, now) and _asked(db, chat_id):
            store.close_chat(db, chat_id=chat_id, status="closed")
    return RedirectResponse(TIMELINE, status_code=303)


def _asked(db: Connection, chat_id: int) -> bool:
    """Did the owner say anything in the chat? Only then it shows in the Timeline."""
    return any(r == "owner" for _, r, _ in store.turns(db, chat_id=chat_id))


@router.get("/ask/chats/{chat_id}", response_model=None, dependencies=[Shell])
def past(request: Request, chat_id: int, key: Secret, now: Now, data: Db
         ) -> HTMLResponse | RedirectResponse:  # fmt: skip
    """A past chat, to read back, with Continue this chat. The open one is on the Timeline."""
    db, site = data
    if chat_id == store.open_assistant(db, site_id=site, now=now):
        return RedirectResponse(TIMELINE, status_code=303)
    _past_or_404(db, site, chat_id)
    return pages.TemplateResponse(request, "ask_past.html", {
        "title": "Ask", "page": "ask", "turns": chat.log(db, site, chat_id), "chat_id": chat_id,
        "tok": notify.token(key, "ask"), "turn_animal": "assistant", "joins": True})  # fmt: skip


@router.post("/ask/chats/{chat_id}/continue")
def resume(chat_id: int, tok: Tok, key: Secret, now: Now, data: Db) -> RedirectResponse:
    """Continue a past chat (F9): it becomes the Ask tab's chat again, and the open one goes
    under Recent. Not while the open chat's reply runs or is about to start."""
    require(key, tok, "ask")
    db, site = data
    _past_or_404(db, site, chat_id)
    open_id, _ = open_chat(db, site, now)
    with chat.RUNS_LOCK:
        if not _busy(db, open_id, now):
            store.reopen_assistant(db, site_id=site, chat_id=chat_id)
    return RedirectResponse(TIMELINE, status_code=303)


def _past_or_404(db: Connection, site: int, chat_id: int) -> None:
    if chat_id not in {i for i, _, _ in store.past_assistant(db, site_id=site, limit=-1)}:
        raise HTTPException(404, "No such chat")


def _busy(db: Connection, chat_id: int, now: datetime) -> bool:
    """Is a reply running in the chat, or about to start: the owner's message came in the
    last REPLY_DUE (its page opens the reply just after)? Call it under chat.RUNS_LOCK: the
    chat is read there, so a message sent a moment before counts."""
    talk = store.turns(db, chat_id=chat_id)
    at = store.last_turn_at(db, chat_id=chat_id)
    due = bool(talk) and talk[-1][1] == "owner" and at is not None and now - at < REPLY_DUE
    return chat_id in chat.RUNS or due


REPLY_DUE = timedelta(minutes=2)  # a message this new has its reply about to start
IDLE = timedelta(hours=1)  # an open chat quiet this long moves into the Timeline
TIMELINE = "/timeline"  # no # link: the page opens at the newest message by itself


@router.post("/ask/say", response_class=HTMLResponse)
def say(request: Request, text: Field, tok: Tok, key: Secret, now: Now,
        data: Db) -> HTMLResponse:  # fmt: skip
    require(key, tok, "ask")
    text = chat.said(text)
    db, site = data
    chat_id, _ = open_chat(db, site, now)
    return chat.take(request, data, chat_id, text, tok=tok, base=BASE, animal="assistant",
                     now=now)  # fmt: skip


@router.post("/ask/talk")
def talk(text: Field, tok: Tok, key: Secret, now: Now, data: Db) -> RedirectResponse:
    """Talk on a plan change, from a page outside the Timeline: the owner's words go into the
    open chat, and the Timeline opens at its end, where the reply streams. While a reply
    is due nothing is written, and a toast says to wait."""
    require(key, tok, "ask")
    text = chat.said(text)
    db, site = data
    chat_id, _ = open_chat(db, site, now)
    with chat.RUNS_LOCK:  # one step with /ask/say, so a message never loses its reply
        due = chat.due(db, chat_id)
        if not due:
            chat.FAILED.discard(chat_id)  # this message's reply is due now
            store.add_turn(db, chat_id=chat_id, site_id=site, role="owner", text=text, now=now)
    if due:
        wait = toast_url("/timeline", "Wait for the reply first, then talk it over.", key)
        return RedirectResponse(wait, status_code=303)
    return RedirectResponse(TIMELINE, status_code=303)


@router.get("/ask/reply")
def reply(tok: str, cfg: Cfg, key: Secret, now: Now, model: Model,
          data: Db) -> StreamingResponse:  # fmt: skip
    """The Assistant's answer to the owner's last message, streamed; one run per chat."""
    require(key, tok, "ask")
    db, site = data
    chat_id, talk = open_chat(db, site, now)
    view = chat_view(db, chat_id, key)
    args = (cfg, site, chat_id, talk, about(cfg, db, site, chat_id), view["draft"], now, model)
    return chat.start_reply(chat_id, chat.log(db, site, chat_id), view,
                            lambda run: threading.Thread(target=_answer, args=(*args, run),
                                                         daemon=True).start())  # fmt: skip


@router.post("/ask/act", response_class=HTMLResponse)
def act(request: Request, tok: Tok, cfg: Cfg, key: Secret, now: Now, data: Db,
        connect: Connect) -> HTMLResponse:  # fmt: skip
    """The owner's tap on the draft: save the habit, do the timer change, switch off, add
    to the plan; or a helper's draft: save the card, or do what plan talk drafted."""
    require(key, tok, "ask")
    db, site = data
    with ONE_TAP:
        chat_id, d = _draft_or_409(db, site, now)
        if isinstance(d, assistant.Handed) and d.by == "setup":
            mac = store.plug_mac(db, name=d.plug)
            text = setup.save_card(db, cfg, site_id=site, mac=mac, draft=d.draft,
                                   chat_id=chat_id, now=now) if mac else (
                "Not saved: that device is not seen any more.")  # fmt: skip
        elif isinstance(d, assistant.Handed):
            text = _plan_do(db, cfg, site, chat_id, d.draft, now, connect)
        else:
            try:
                text = _do(db, cfg, site, chat_id, d, now, connect)
            except actuator.InUse as err:  # it came into use since: the card says so, and waits
                d = replace(d, watts=err.watts, in_use=True)
                store.set_draft(db, chat_id=chat_id, draft=d.to_json())
                return pages.TemplateResponse(request, "_ask_any.html", chat_view(db, chat_id, key))
        store.set_draft(db, chat_id=chat_id, draft=None)
        store.clear_reads(db, chat_id=chat_id)  # the house may have changed: read it again
        store.add_turn(db, chat_id=chat_id, site_id=site, role="agent", text=text, now=now)
    return HTMLResponse(f'<section class="card"><p>{escape(text)}</p></section>')


def _plan_do(db: Connection, cfg: Config, site: int, chat_id: int, d: review.Draft, now: datetime,
       connect: Any) -> str:  # noqa: ANN401 (the plug connector)  # fmt: skip
    """The owner's tap on a plan talk draft: do the change, do it anyway, or keep the item
    as it is. Says what happened."""
    item = store.plan_item(db, site_id=site, item_id=d.item)
    if item is None or item.status != "open":
        return "Nothing changed: that item is closed already."
    if d.action == "keep":
        store.decide_item(db, item_id=d.item, status="not_now", now=now, reason=d.reason)
        return "Kept as it is. Your reason goes into next week's plan."
    if d.plug not in cfg.plugs or d.change is None:
        return "Not sent: that plug is not in config.toml any more."
    why = f"plan:{d.item} review:{chat_id}"  # plan: so an undo reopens the item
    text = actuator.apply(db, cfg, site_id=site, plug=d.plug, change=d.change, why=why,
                          now=now, connect=connect)  # fmt: skip
    if text.startswith("Done"):
        store.decide_item(db, item_id=d.item, status="done", now=now)
        store.set_item_result(db, item_id=d.item, change=d.change.to_json(), wh=d.wh,
                              becomes=d.after or item.becomes,
                              draws=d.draws)  # what was done, not what was planned  # fmt: skip
    return text


@router.post("/ask/drop", response_class=HTMLResponse)
def drop(tok: Tok, key: Secret, now: Now, data: Db) -> HTMLResponse:
    """Keep the old one: the plan talk card goes, and nothing changes."""
    require(key, tok, "ask")
    db, site = data
    with ONE_TAP:
        chat_id, _ = _draft_or_409(db, site, now)
        text = "Nothing changed."
        store.set_draft(db, chat_id=chat_id, draft=None)
        store.add_turn(db, chat_id=chat_id, site_id=site, role="agent", text=text, now=now)
    return HTMLResponse(f'<section class="card"><p>{escape(text)}</p></section>')


def _draft_or_409(db: Connection, site: int, now: datetime
                  ) -> tuple[int, "assistant.Draft | assistant.Handed"]:  # fmt: skip
    """The open chat and its draft; a 409 while a reply is due (its draft comes with it),
    or with no draft."""
    chat_id, talk = open_chat(db, site, now)
    with chat.RUNS_LOCK:
        if chat_id in chat.RUNS or talk[-1][0] == "owner":
            raise HTTPException(409, "Wait for the reply first.")
    found = store.chat(db, chat_id=chat_id)
    if found is None or found.draft is None:
        raise HTTPException(409, "Nothing to do: no draft in this chat.")
    try:
        return chat_id, _parse(db, found.draft)
    except (KeyError, TypeError, ValueError):  # a draft from an older version
        store.set_draft(db, chat_id=chat_id, draft=None)
        raise HTTPException(409, "That card is from an older version. Ask again.") from None


def _parse(db: Connection, raw: dict[str, Any]) -> "assistant.Draft | assistant.Handed":
    mac = store.plug_mac(db, name=raw.get("plug", "")) if raw.get("by") == "setup" else None
    return assistant.handed(raw, store.load_card(db, mac=mac) if mac else house.Card())


@router.post("/ask/why/{question_id}")
def why(question_id: int, tok: Tok, cfg: Cfg, key: Secret, now: Now,
        data: Db) -> RedirectResponse:  # fmt: skip
    """Why? on a Home question: the owner asks, and the Housemate's own reason answers,
    written by code (no model call). The chat is then about that device. Nothing is
    written while a reply is due (one that failed is not), or twice for the same question.
    The Timeline opens at the answer, new or already there."""
    require(key, tok, "ask")
    db, site = data
    q = next((q for q in store.questions(db, site_id=site) if q.id == question_id), None)
    if q is None:
        raise HTTPException(404, "No such question")
    macs = {m: p for p, m in store.plug_macs(db, site_id=site).items() if p in cfg.plugs}
    names = {m: config.device(cfg, p).name for m, p in macs.items()}
    chat_id, _ = open_chat(db, site, now)
    run_id = f"event:{q.event_id}"
    with chat.RUNS_LOCK:  # one step with /ask/say, so a message never loses its reply
        told = any(t.run_id == run_id for t in store.chat_log(db, chat_id=chat_id))
        due = chat.due(db, chat_id)
        if not due:
            store.set_focus(db, chat_id=chat_id, mac=q.plug_mac if q.plug_mac in macs else None)
        if not due and not told:
            e = store.get_event(db, event_id=q.event_id)
            saw = f"I saw this: {words.event_words(e, names, tz=cfg.tz)}. " if e else ""
            name = names.get(q.plug_mac, "this device")
            store.add_turn(db, chat_id=chat_id, site_id=site, role="owner",
                           text=f"Why did you ask about {name}?", now=now)  # fmt: skip
            text = f"{saw}So I asked you: {q.decision.text}"
            store.add_turn(db, chat_id=chat_id, site_id=site, role="agent", text=text, now=now,
                           run_id=run_id)  # fmt: skip
    here = told or not due  # its answer is in the chat: open there
    return RedirectResponse(f"/timeline#why-{q.event_id}" if here else TIMELINE, status_code=303)


def _do(db: Connection, cfg: Config, site: int, chat_id: int, d: assistant.Draft,
        now: datetime, connect: Connect) -> str:  # fmt: skip
    if d.plug not in cfg.plugs:
        return "Not done: that device is not in config.toml any more."
    if d.action == "habit":
        try:
            return assistant.save_habit(db, d, site_id=site, now=now)
        except LookupError as err:
            return str(err)
    if d.action == "switch_off":
        actuator.check_in_use(db, cfg, site_id=site, plug=d.plug, asked_w=d.watts,
                              connect=connect)  # fmt: skip
        text = actuator.switch(db, cfg, site_id=site, plug=d.plug, on=False,
                               why=f"ask:{chat_id}", now=now, connect=connect)  # fmt: skip
        return f"{text} Switch it back on from the inbox for a day." if text.startswith(
            "Done") else text  # fmt: skip
    if d.change is None:
        raise HTTPException(409, "Nothing to do: the draft has no change.")
    if d.action == "add":
        return _add(db, site, d, now)
    text = actuator.apply(db, cfg, site_id=site, plug=d.plug, change=d.change,
                          why=f"ask:{chat_id}", now=now, connect=connect)  # fmt: skip
    return f"{text} You can put it back on the Plan tab for a day." if text.startswith(
        "Done") else text  # fmt: skip


def _add(db: Connection, site: int, d: assistant.Draft, now: datetime) -> str:
    """The owner's tap on Add to the plan: the change goes on this week's plan, open, to do
    from there; its saving counts in the plan's."""
    latest, mac = store.latest_plan(db, site_id=site), store.plug_mac(db, name=d.plug)
    if latest is None or mac is None or d.change is None:
        return "Not added: there is no plan, or that device is not seen any more."
    ready = d.used == 0
    store.add_item(db, site_id=site, plan_id=latest[0], item=(
        mac, d.change.to_json(), "You added it in a chat.", d.saving, ready, d.was, d.becomes,
        d.wh, d.draws))  # fmt: skip
    return f"Added to this week's plan: {d.device}, {d.what}."


def open_chat(db: Connection, site: int, now: datetime) -> tuple[int, list[tuple[str, str]]]:
    """The open chat and its talk; a new chat starts with the greeting, which code writes."""
    chat_id = store.open_assistant(db, site_id=site, now=now)
    if not store.turns(db, chat_id=chat_id):
        store.add_turn(db, chat_id=chat_id, site_id=site, role="agent",
                       text=assistant.GREETING, now=now)  # fmt: skip
    return chat_id, [(role, text) for _, role, text in store.turns(db, chat_id=chat_id)]


def fold_idle(db: Connection, site: int, now: datetime) -> None:
    """Close the open chat if it has been quiet for IDLE, so it shows in the Timeline at its
    own time, not under newer posts. Only when the page opens: an action from a page left
    open keeps the chat it shows. One with a reply running stays."""
    chat_id = store.open_assistant(db, site_id=site, now=now)
    last = store.last_turn_at(db, chat_id=chat_id)
    if last is not None and now - last >= IDLE and _asked(db, chat_id):
        with chat.RUNS_LOCK:
            if chat_id not in chat.RUNS:
                store.close_chat(db, chat_id=chat_id, status="closed")


def about(cfg: Config, db: Connection, site: int, chat_id: int) -> str:
    """The name of the device the chat is about; "" for any device (or one gone from
    config.toml)."""
    found = store.chat(db, chat_id=chat_id)
    plug = store.plug_of(db, site_id=site, mac=found.plug_mac) if found and found.plug_mac else None
    return config.device(cfg, plug).name if plug in cfg.plugs else ""


def chat_view(db: Connection, chat_id: int, key: str) -> dict[str, Any]:
    found = store.chat(db, chat_id=chat_id)
    try:
        draft = _parse(db, found.draft) if found and found.draft else None
    except (KeyError, TypeError, ValueError):  # a draft from an older version: drop it
        draft = None
    return {"draft": draft, "draft_tpl": "_ask_any.html", "tok": notify.token(key, "ask"),
            "voice": voice_tok(key),
            "ears": ears_tok(key),
            "base": BASE, "turn_animal": "assistant", "joins": True,
            "log_chat": chat_id}  # fmt: skip


def _answer(cfg: Config, site: int, chat_id: int, talk: list[tuple[str, str]], about: str,
            draft: "assistant.Draft | assistant.Handed | None", now: datetime,
            model: StepSend | None, run: chat.Run) -> None:  # fmt: skip
    run_id = f"ask:{chat_id}:{len(talk)}"
    chat.answer_with(cfg, site, chat_id, now, model, run, run_id, lambda t, brain, earlier, say:
                     assistant.reply(talk, tools=t, llm=brain, run_id=run_id, on_event=say,
                                     earlier=earlier, device=about, draft=draft))  # fmt: skip
