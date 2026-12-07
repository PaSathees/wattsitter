"""The Timeline page (T1, ADR-014): one scroll, newest last, of what every agent did and
what the owner did, by day. Each post opens its log or the page that acts on it today (the
Plan, a question's why, a device's setup).

One message box at the foot asks Wattsitter (T2): it is the Ask chat, shown under the feed
and left out of it. "Ask about this" on a post makes that chat about the post's device.

The rows come from `timeline.posts`; this file shapes them for the page: who and when, the
device's look, a day's quiet notes folded into one line, and the filter by agent.
"""

from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from wattsitter import store, timeline
from wattsitter.web import assistant as ask
from wattsitter.web import chat, fmt, login
from wattsitter.web.deps import Cfg, Db, Now, Secret, Shell, from_here, known, mac_of, pages
from wattsitter.web.patterns import day_name, day_text

router = APIRouter()

WEEK = 7  # days on the first page; Earlier adds as many again
MOST = 56  # days at most on one page
FILTERS = {"assistant": "Wattsitter", "housemate": "Housemate", "planner": "Planner",
           "setup": "Setup"}  # fmt: skip
NAME = {**FILTERS, "hub": "Hub", "you": "You"}
ANIMAL = {"housemate": "housemate", "planner": "planner", "assistant": "assistant"}  # else hub
SAYS = {"ask": "asks", "alert": "alert", "plan": "this week's plan", "decided": "plan"}
OPENS = {"plan": "Open the plan", "ask": "Why it asked", "decided": "Open the plan"}
ICON = {"Open the plan": "plan", "Why it asked": "info", "Open the log": "log"}


@router.get("/timeline", response_class=HTMLResponse, dependencies=[login.Owner, Shell])
def page(request: Request, cfg: Cfg, key: Secret, now: Now, data: Db, who: str = "",
         days: int = WEEK, plug: str | None = None) -> HTMLResponse:  # fmt: skip
    """The last `days` days, by day, oldest day first, with a plug not set up yet last, then
    the open chat. ?plug=X makes the chat about that device; ?plug= about any again."""
    db, site = data
    who = who if who in FILTERS else ""
    days = min(max(days, WEEK), MOST)
    zone = ZoneInfo(cfg.tz)
    chat_id, _ = ask.open_chat(db, site, now)
    if plug is not None and from_here(request):
        store.set_focus(db, chat_id=chat_id, mac=mac_of(cfg, db, site, plug) if plug else None)
    looks = fmt.looks(cfg, db, site)
    found = [p for p in timeline.posts(db, site_id=site, now=now, since=now - timedelta(days=days))
             if shows(p, who) and p.chat_id != chat_id]  # fmt: skip
    macs = store.plug_macs(db, site_id=site)
    unknown = [(plug, looks[mac]["name"]) for plug, mac in macs.items()
               if who in ("", "setup") and not known(store.load_card(db, mac=mac))]  # fmt: skip
    plugs = {mac: p for p, mac in macs.items() if p in cfg.plugs}
    month = fmt.month_status(db, cfg, site, now)
    turns = chat.log(db, site, chat_id)
    name = ask.about(cfg, db, site, chat_id)
    return pages.TemplateResponse(request, "timeline.html", {
        **ask.chat_view(db, chat_id, key), "title": "Timeline", "page": "timeline", "who": who,
        "filters": FILTERS, "days": by_day(found, looks, plugs, now.astimezone(zone).date(), zone),
        "earlier": days + WEEK if days < MOST else None, "unknown": unknown,
        "month": month and fmt.goal_view(month),
        "turns": turns[1:] if any(t.role == "owner" for t in turns) else [],  # no greeting
        "waiting": turns[-1].role == "owner",
        "hint": f"Ask about {name}" if name else "Ask Wattsitter",
        "clear": "/timeline?plug=" if name else ""})  # fmt: skip


def shows(p: timeline.Post, who: str) -> bool:
    """All, or one agent's posts. Plan talk and the owner's plan decisions show under the
    Planner too: the plan is its."""
    return not who or p.who == who or (who == "planner" and (p.chat == "review"
                                                             or p.kind == "decided"))  # fmt: skip


def by_day(found: list[timeline.Post], looks: dict[str, dict[str, str]], plugs: dict[str, str],
           today: date, zone: ZoneInfo) -> list[dict[str, Any]]:  # fmt: skip
    """Posts by local day, each day under its title; a day's quiet notes fold into one item
    where the first of them was, and parts of one chat with nothing between them join."""
    days: list[dict[str, Any]] = []
    for p in found:
        d = p.at.astimezone(zone).date()
        if not days or days[-1]["date"] != d:
            days.append({"date": d, "title": title(d, today), "items": []})
        items = days[-1]["items"]
        if p.kind == "quiet":
            fold: dict[str, Any] | None = next((i for i in items if i["type"] == "quiet"), None)
            if fold is None:
                items.append(fold := {"type": "quiet", "notes": []})
            fold["notes"].append(item(p, looks, plugs, zone))
        elif items and p.chat_id and items[-1].get("chat_id") == p.chat_id:
            items[-1]["turns"] += item(p, looks, plugs, zone)["turns"]
        else:
            items.append(item(p, looks, plugs, zone))
    return days


def title(d: date, today: date) -> str:
    """ "Today, Mon 2 Nov", "Yesterday, Sun 1 Nov" or "Sat 31 Oct"."""
    name = day_name(d, today)
    return name if " " in name else f"{name}, {d:%a} {day_text(d)}"


def item(p: timeline.Post, looks: dict[str, dict[str, str]], plugs: dict[str, str],
         zone: ZoneInfo) -> dict[str, Any]:  # fmt: skip
    """One post as the page shows it. plug: its device's plug, for "Ask about this"."""
    device = looks.get(p.mac or "", {}).get("name", "")
    return {"type": "chat" if p.kind == "chat" else "post", "kind": p.kind,
            "name": NAME.get(p.who, p.who), "animal": ANIMAL.get(p.who, "hub"),
            "you": p.who == "you", "at": fmt.hm(p.at, zone), "device": device,
            "says": SAYS.get(p.kind, ""), "title": p.title, "text": p.text, "link": p.link,
            "opens": (opens := OPENS.get(p.kind, "Open the log")), "icon": ICON[opens],
            "turns": [(role, text, fmt.hm(at, zone)) for role, text, at in p.turns],
            "plan": p.chat == "review", "plug": plugs.get(p.mac or "", ""),
            "chat_id": p.chat_id}  # fmt: skip
