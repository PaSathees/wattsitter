"""Plan talk, after its move into the Timeline chat (ADR-014): the owner's tap on a plan
talk card, and the old /plan/talk links, which now open the Timeline chat."""

from datetime import datetime
from sqlite3 import Connection
from typing import Any

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

from wattsitter import actuator, store
from wattsitter.agents import review
from wattsitter.config import Config
from wattsitter.web.login import Owner

router = APIRouter(dependencies=[Owner])


@router.get("/plan/talk/{scope}")
def talk_page() -> RedirectResponse:
    """An old plan talk link (an item or "all"), saved on a phone or in Logs: one chat on
    the Timeline holds the plan talk now."""
    return RedirectResponse("/timeline#chat", status_code=303)


def do(db: Connection, cfg: Config, site: int, chat_id: int, d: review.Draft, now: datetime,
       connect: Any) -> str:  # noqa: ANN401 (the plug connector)  # fmt: skip
    """The owner's tap on a plan talk draft, in any chat: do the change, do it anyway, or
    keep the item as it is. Says what happened."""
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
