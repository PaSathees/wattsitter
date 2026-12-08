"""The home's timeline: what the agents saw and did, and what the owner did, by device and
time (ADR-014). Code builds it from the rows the hub keeps already; nothing new is stored.

Two readers: the Timeline page shows every post (T1), and the Assistant's recall tool reads
the lines it needs (C1): notices and the owner's decisions, newest first.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Connection
from zoneinfo import ZoneInfo

from wattsitter import store
from wattsitter.devices.base import change_words

LIMIT = 10  # recall's lines: the newest
WHO = {"housemate": "Housemate", "planner": "Weekly plan", "hub": "Hub"}
DID = {"note": " noted", "ask": " asked you", "alert": " alert", "plan": ""}
DECIDED = {"done": "You used:", "not_now": "You said Not now to", "failed": "The change failed:"}
AGAIN = " (you allowed it again later)"  # F10: a Not now taken back
CHAT_BY = {"setup": "setup", "review": "assistant", "assistant": "assistant"}  # one voice


@dataclass(frozen=True)
class Post:
    """One thing on the timeline."""

    at: datetime
    who: str  # housemate, planner, hub, assistant, setup, or you
    kind: str  # note, ask, alert, plan (notices); quiet (an ignore); chat; decided
    mac: str | None  # the device; None: the whole home
    text: str
    link: str = ""  # where it opens: its log, or its page
    chat: str = ""  # a chat's kind: assistant, review (plan talk) or setup
    title: str = ""  # a notice's own title, e.g. "This week's plan: 3 changes"
    turns: tuple[tuple[str, str, datetime], ...] = ()  # a chat's messages: (role, text, when)
    chat_id: int = 0  # a chat's id; 0: not a chat
    question: int = 0  # a question's id, to answer it here; 0: not a question
    notice: int = 0  # the notice's id, so a link can open this post; 0: not a notice


@dataclass(frozen=True)
class Entry:
    at: datetime
    mac: str | None  # None: the whole home
    text: str  # who did what, and its words


def posts(app: Connection, *, site_id: int, now: datetime, since: datetime) -> list[Post]:
    """Everything from since to now, oldest first."""
    found = [Post(n.at, n.agent, n.kind, n.mac, n.text, n.link, title=n.title,
                  question=_asks(n), notice=n.id)
             for n in store.notices(app, site_id=site_id, now=now, since=since)]  # fmt: skip
    found += [Post(at, "housemate", "quiet", mac, text,
                   f"/activity/runs/{ref}" if (ref or "").startswith("event:") else "")
              for at, mac, text, _who, ref, action in store.notes_since(app, site_id=site_id,
                                                                        since=since)
              if action == "ignore" and at <= now]  # fmt: skip
    found += _decided(app, site_id, now, since)
    for cid, kind, mac, turns in store.chats_between(app, site_id=site_id, since=since,
                                                     until=now):  # fmt: skip
        for part in _parts(kind, turns):
            found.append(Post(part[0][2], CHAT_BY[kind], "chat", mac, "", f"/activity/chats/"
                              f"{cid}", chat=kind, turns=part, chat_id=cid))  # fmt: skip
    return sorted(found, key=lambda p: p.at)


Said = tuple[str, str, datetime]  # one message: (role, text, when)


def _parts(kind: str, turns: list[Said]) -> list[tuple[Said, ...]]:
    """A chat in parts: each message of the owner with the replies after it, so each part
    shows at its own time. The Ask chat's greeting goes: code wrote it, and it is the same
    each time. Setup and plan talk keep their first words, which the owner answers."""
    parts: list[list[Said]] = [[]]
    for turn in turns:
        if turn[0] == "owner" and any(role == "owner" for role, _, _ in parts[-1]):
            parts.append([])
        parts[-1].append(turn)
    if kind == "assistant":  # chats_between gives only chats the owner wrote in
        first = parts[0]
        parts[0] = first[next(i for i, (role, _, _) in enumerate(first) if role == "owner") :]
    return [tuple(p) for p in parts]


def _asks(n: store.Notice) -> int:
    """The question a notice asks, to answer it on the page; 0: none."""
    return int(n.ref.removeprefix("question:")) if n.kind == "ask" else 0


def _decided(app: Connection, site_id: int, now: datetime, since: datetime,
             mac: str | None = None) -> list[Post]:  # fmt: skip
    """The plan changes the owner used, said Not now to, or that failed."""
    found = []
    for item, reason, again in store.decided_items(app, site_id=site_id, mac=mac):
        at = datetime.fromisoformat(item.decided)
        if since <= at <= now:
            what = change_words(item.was, item.becomes)
            text = f"{DECIDED[item.status]} {what}" + (f": {reason}" if reason else "")
            found.append(Post(at, "you", "decided", item.plug_mac,
                              text + (AGAIN if again else ""), "/plan"))  # fmt: skip
    return found


def entries(app: Connection, *, site_id: int, now: datetime, since: datetime,
            mac: str | None = None) -> list[Entry]:  # fmt: skip
    """recall's lines from since to now, newest first: one device's, or the whole home's.
    Notices and the owner's decisions; chats and quiet notes not yet."""
    found = [
        Entry(n.at, n.mac, f"{WHO.get(n.agent, n.agent)}{DID.get(n.kind, '')}: {n.text}")
        for n in store.notices(app, site_id=site_id, now=now, mac=mac, since=since)
    ]
    found += [Entry(p.at, p.mac, p.text) for p in _decided(app, site_id, now, since, mac)]
    return sorted(found, key=lambda e: e.at, reverse=True)


def say(found: list[Entry], *, names: Mapping[str, str], since: datetime, tz: str,
        most: int = LIMIT) -> str:  # fmt: skip
    """The newest `most` entries as lines for the model, with the time and the device."""
    zone = ZoneInfo(tz)
    start = f"{since.astimezone(zone):%a %d %b %H:%M}"
    if not found:
        return f"Nothing noted since {start}."
    lines = [f"Since {start}, newest first:"] + [
        f"{e.at.astimezone(zone):%a %d %b %H:%M} · {_place(e.mac, names)} · {e.text}"
        for e in found[:most]
    ]
    if (more := len(found) - most) > 0:
        lines.append(f"{more} older not shown.")  # a later since shows fewer, never these
    return "\n".join(lines)


def _place(mac: str | None, names: Mapping[str, str]) -> str:
    return "Home" if mac is None else names.get(mac, "a device no longer set up")
