"""Home tells the story (F11): am I on track, what Wattsitter saved, and what to do next.

Every saving is an estimate, not measured. A Planner fix saves what the Planner worked out
for it, in Wh a month, from the readings it replayed (plan_items.wh); an undone fix is open
again, so it does not count. A switch off by an agent saves the plug's watts for as long as
it stayed off (off_wh).
"""

import calendar
from datetime import datetime, timedelta
from sqlite3 import Connection
from typing import Any
from zoneinfo import ZoneInfo

from wattsitter import config, goal, readings, store
from wattsitter.config import Config
from wattsitter.web import fmt


def gap_line(month: goal.Status) -> str:
    """The goal in one plain line: how far over or under, by the month's last day."""
    y, m = map(int, month.month.split("-"))
    end = f"{calendar.monthrange(y, m)[1]} {calendar.month_abbr[m]}"
    kg = fmt.kg_words(abs(month.gap_kg))  # 2 places under 10 kg: never "0.0 kg over"
    if kg == "0.00 kg":
        return f"About on the goal by {end} at this pace."
    if month.gap_kg > 0:
        return f"About {kg} over by {end} at this pace."
    return f"About {kg} under the goal by {end} at this pace."


OFF_CAP = timedelta(hours=8)  # a switch off counts at most this long: about a night
BEFORE = timedelta(minutes=15)  # its watts are the mean of this long before it


def did(db: Connection, cfg: Config, site: int, now: datetime) -> dict[str, Any]:
    """What Wattsitter did this month (H3), all estimates: the saving in kg, kWh and LKR as
    tiles, then a tile per agent. The Planner's fixes save what it worked out for each, a
    month, from every week's plan. A switch off by the Housemate or the Assistant saves the
    plug's watts before it, for as long as it stayed off (until switched back on, or now),
    at most OFF_CAP. Your own taps on Devices are yours, so they are not counted."""
    r = config.rates(cfg)
    done = [i for i in store.done_items(db, site_id=site, limit=-1) if i.wh is not None]
    first = now.astimezone(ZoneInfo(cfg.tz)).replace(day=1, hour=0, minute=0, second=0,
                                                     microsecond=0)  # fmt: skip
    offs = [(who, wh) for why, wh in off_wh(db, cfg, site, first, now)
            if (who := fmt.SWITCHED_BY.get(why.split(":")[0]))]  # fmt: skip
    planner_kwh = sum(i.wh or 0 for i in done) / 1000
    by = {a: [wh for who, wh in offs if who == a] for a in fmt.SWITCHED_BY.values()}
    kwh = planner_kwh + sum(wh for _, wh in offs) / 1000
    w = fmt.worth(kwh, r)
    plans = len({i.plan_id for i in done})
    tiles = [{"agent": "planner", "n": len(done),
              "what": "fix" if len(done) == 1 else "fixes", "from": plural(plans, "plan", "plans"),
              "kwh": planner_kwh}] if done else []  # fmt: skip
    tiles += [{"agent": a, "n": len(whs), "from": "", "kwh": sum(whs) / 1000,
               "what": "switch-off" if len(whs) == 1 else "switch-offs"}
              for a, whs in by.items() if whs]  # fmt: skip
    for t in tiles:  # each agent's share, in the saving's lead unit
        share = fmt.worth(t.pop("kwh"), r)
        t["share"] = (fmt.kg_words(share.kg) if share.kg is not None
                      else fmt.kwh_words(share.kwh))  # fmt: skip
    saved = [(fmt.kg_words(w.kg).removesuffix(" kg"), "kg CO2e")] if w.kg is not None else []
    saved += [(fmt.kwh_words(kwh).removesuffix(" kWh"), "kWh")]
    saved += [(f"{w.lkr:,.0f}", "LKR")] if w.lkr is not None else []
    return {"saved": saved if tiles else [], "who": tiles}


def off_wh(db: Connection, cfg: Config, site: int, since: datetime, now: datetime
           ) -> list[tuple[str, float]]:  # fmt: skip
    """Each switch off since a time with the Wh it saved, as (why, Wh): the plug's mean
    watts in the BEFORE minutes before it, times the hours it stayed off, at most OFF_CAP."""
    offs = store.switch_offs(db, site_id=site, since=since)
    if not offs or not cfg.energy_db.exists():
        return [(why, 0.0) for _, why, _, _ in offs]
    energy = readings.connect(cfg.energy_db)
    try:
        out = []
        for plug, why, at, back in offs:
            got = [w for _, w in readings.power(energy, plug=plug, start=at - BEFORE, end=at)]
            off = min(back or now, at + OFF_CAP) - at
            out.append((why, (sum(got) / len(got) if got else 0.0) * off / timedelta(hours=1)))
        return out
    finally:
        energy.close()


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"
