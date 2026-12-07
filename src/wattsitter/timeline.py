"""The home's timeline: what the agents saw and did, and what the owner decided, by device
and time (C1). Code writes each line; the Assistant reads it with its recall tool.

The first shared memory: before it, each agent kept what it saw to itself. Sources: the
notices (the housemate's notes and questions, the weekly plan, alerts) and the plan
changes the owner used, said Not now to, or that failed.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Connection
from zoneinfo import ZoneInfo

from wattsitter import store

LIMIT = 10  # lines the model gets: the newest
WHO = {"housemate": "Housemate", "planner": "Weekly plan", "hub": "Hub"}
DID = {"note": " noted", "ask": " asked you", "alert": " alert", "plan": ""}
DECIDED = {"done": "You used:", "not_now": "You said Not now to", "failed": "The change failed:"}
AGAIN = " (you allowed it again later)"  # F10: a Not now taken back


@dataclass(frozen=True)
class Entry:
    at: datetime
    mac: str | None  # None: the whole home
    text: str  # who did what, and its words


def entries(app: Connection, *, site_id: int, now: datetime, since: datetime,
            mac: str | None = None) -> list[Entry]:  # fmt: skip
    """Everything from since to now, newest first: one device's, or the whole home's."""
    found = [
        Entry(n.at, n.mac, f"{WHO.get(n.agent, n.agent)}{DID.get(n.kind, '')}: {n.text}")
        for n in store.notices(app, site_id=site_id, now=now, mac=mac, since=since)
    ]
    for item, reason, again in store.decided_items(app, site_id=site_id, mac=mac):
        at = datetime.fromisoformat(item.decided)
        if since <= at <= now:
            what = f"{item.was} to {item.becomes}" if item.was else item.becomes
            text = f"{DECIDED[item.status]} {what}" + (f": {reason}" if reason else "")
            found.append(Entry(at, item.plug_mac, text + (AGAIN if again else "")))
    return sorted(found, key=lambda e: e.at, reverse=True)


def say(found: list[Entry], *, names: Mapping[str, str], since: datetime, tz: str) -> str:
    """The newest LIMIT entries as lines for the model, with the time and the device."""
    zone = ZoneInfo(tz)
    start = f"{since.astimezone(zone):%a %d %b %H:%M}"
    if not found:
        return f"Nothing noted since {start}."
    lines = [f"Since {start}, newest first:"] + [
        f"{e.at.astimezone(zone):%a %d %b %H:%M} · {_place(e.mac, names)} · {e.text}"
        for e in found[:LIMIT]
    ]
    if (more := len(found) - LIMIT) > 0:
        lines.append(f"{more} older not shown.")  # a later since shows fewer, never these
    return "\n".join(lines)


def _place(mac: str | None, names: Mapping[str, str]) -> str:
    return "Home" if mac is None else names.get(mac, "a device no longer set up")
