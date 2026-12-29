"""Jobs: the work that runs on a timetable. The watch pass runs every 5 minutes.

A job that breaks never stops the jobs after it (FR-37): an AI outage must not stop the
timer check, learning or the heartbeat.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from sqlite3 import Connection
from zoneinfo import ZoneInfo

from wattsitter import (
    actuator,
    calc,
    config,
    goal,
    house,
    learn,
    limits,
    notify,
    owner,
    prefs,
    readings,
    signals,
    store,
    timers,
    trace,
    words,
)
from wattsitter.agents import housemate
from wattsitter.agents import planner as planner_agent
from wattsitter.agents import tools as agent_tools
from wattsitter.config import Config
from wattsitter.llm import Llm, OverBudget, Unreachable
from wattsitter.notify import Message, NotSent, Publish
from wattsitter.owner import Decision, Outcome
from wattsitter.policy import Policy
from wattsitter.signals import Event

LOOKBACK = timedelta(hours=24)  # how far back each pass looks for unusual runs
WATCH_EVERY = timedelta(minutes=5)  # signals should come while it happens
TIMERS_EVERY = timedelta(days=1)
LEARN_EVERY = timedelta(days=1)  # learning and the change check
GOAL_EVERY = timedelta(minutes=10)  # the month's status, kept fresh for the chats
RECENT = timedelta(days=2)  # a change point compares these last days with the ones before
MAX_TRIES = 3  # failed tries before an event is parked
LOOKED = ("left_on", "unusual_use", "automation_drift", "override", "change_point")  # the rest
# (offline, lost contact, logger stopped, timers changed) are notices: no AI needed
PATTERN = timedelta(days=7)  # a timer's drift is asked about once a week, if it repeats
QUESTION_LIFE = timedelta(hours=12)  # an unanswered question expires this long after it is due
FRESH = timedelta(hours=1)  # after this, what a device drew when asked about says nothing of now
REMIND = timedelta(hours=2)  # "remind me later"
PLAN_RETRY = timedelta(hours=6)  # a Planner run that did not finish is tried again after this
PLAN_TRIES = 3  # runs for one week's plan at most, paid or not
SUMMARY_AT = time(21, 0)  # the day's notes, in one quiet message
NOTES_SINCE = timedelta(days=1)  # the summary and the inbox show notes this recent
PROFILE_DAYS = timedelta(days=28)  # the usual week is built from this many days
OUTAGES = {"no_contact": "Lost contact with the plugs", "logger_stopped": "The logger stopped"}
OUTAGE_PUSH = timedelta(hours=1)  # an outage noticed later than this stays in the app
NEW_PLUG = timedelta(days=1)  # a plug first seen this recently, with no card, asks to be set up


@dataclass(frozen=True)
class Sender:
    """How messages reach the owner: ntfy, the hub's address and the button secret."""

    publish: Publish
    base_url: str  # the inbox, as the phone reaches it: the buttons' address
    secret: str


def run_due(
    app: Connection, energy: Connection, cfg: Config, *, site_id: int, now: datetime,
    llm: Llm | None = None, sender: Sender | None = None,
) -> tuple[list[Event], list[Outcome], list[Message]]:  # fmt: skip
    """Run each job whose time has come. Passes missed while the app was down run once.

    llm: None when there is no API key. The housemate is then skipped and signals wait.
    sender: None when no [owner] is set. Questions then wait in the inbox.
    """
    cfg = limits.limited(cfg, app, site_id)  # read afresh each run: the owner may change it
    events: list[Event] = []
    looked: list[Outcome] = []
    sent: list[Message] = []
    if _due(app, site_id, "watch", WATCH_EVERY, now):
        store.expire_questions(app, site_id=site_id, before=now - QUESTION_LIFE)
        events += _safely(app, site_id, now, "watch", lambda: watch_pass(
            app, energy, cfg, site_id=site_id, now=now)) or []  # fmt: skip
        if llm:
            looked = _safely(app, site_id, now, "look_pass", lambda: look_pass(
                app, energy, cfg, llm, site_id=site_id, now=now)) or []  # fmt: skip
        _safely(app, site_id, now, "setup", lambda: setup_pass(app, site_id=site_id, now=now))
        sent += _safely(app, site_id, now, "outage_pass", lambda: outage_pass(
            app, sender, site_id=site_id, now=now, tz=cfg.tz)) or []  # fmt: skip
        _safely(app, site_id, now, "watch_only", lambda: watch_only_pass(
            app, site_id=site_id, now=now, tz=cfg.tz))  # fmt: skip
        if sender:  # a broken send leaves every question in the inbox
            sent += _safely(app, site_id, now, "send_pass", lambda: send_pass(
                app, energy, cfg, sender, site_id=site_id, now=now)) or []  # fmt: skip
        store.set_last_run(app, site_id=site_id, job="watch", at=now)
    if sender and _summary_due(app, site_id, now, cfg.tz):
        try:
            if m := summary_pass(app, sender, site_id=site_id, now=now):
                sent.append(m)
            store.set_last_run(app, site_id=site_id, job="summary", at=now)
        except NotSent as err:  # try again on the next pass
            _broken(app, site_id, now, "not_sent", err)
    if _due(app, site_id, "timers", TIMERS_EVERY, now):
        events += _safely(app, site_id, now, "timers", lambda: timer_check(
            app, cfg, site_id=site_id, now=now)) or []  # fmt: skip
        store.set_last_run(app, site_id=site_id, job="timers", at=now)
    if cfg.goal and _due(app, site_id, "goal", GOAL_EVERY, now):
        events += _safely(app, site_id, now, "goal", lambda: goal_check(
            app, energy, cfg, site_id=site_id, now=now)) or []  # fmt: skip
        store.set_last_run(app, site_id=site_id, job="goal", at=now)
    if llm and _plan_due(app, site_id, now, cfg.tz):
        if m := _safely(app, site_id, now, "plan", lambda: plan_pass(
                app, energy, cfg, llm, site_id=site_id, now=now, sender=sender)):  # fmt: skip
            sent.append(m)
    if _due(app, site_id, "learn", LEARN_EVERY, now):
        _safely(app, site_id, now, "learn", lambda: learn_pass(
            app, energy, cfg, site_id=site_id, now=now))  # fmt: skip
        events += _safely(app, site_id, now, "change", lambda: change_check(
            app, energy, cfg, site_id=site_id, now=now)) or []  # fmt: skip
        _safely(app, site_id, now, "prune", lambda: prune_pass(app, cfg, site_id=site_id,
                                                              now=now))  # fmt: skip
        store.set_last_run(app, site_id=site_id, job="learn", at=now)
    _recheck(app, energy, cfg, site_id, now)
    return events, looked, sent


def _recheck(app: Connection, energy: Connection, cfg: Config, site_id: int, now: datetime
             ) -> None:  # fmt: skip
    """Once each local day: check this week's open plan changes again (FM-15). The replay
    ends at the last midnight, so the first pass of a day has all there is."""
    if not _new_day(app, site_id, "recheck", now, cfg.tz):
        return
    tools = planner_agent.PlanTools(agent_tools.Tools(app, energy, cfg, site_id, now),
                                    planner_agent.week_start(now, tz=cfg.tz))  # fmt: skip
    _safely(app, site_id, now, "recheck", lambda: planner_agent.recheck(tools))
    store.set_last_run(app, site_id=site_id, job="recheck", at=now)


def _safely[T](app: Connection, site_id: int, now: datetime, job: str, run: Callable[[], T]
               ) -> T | None:  # fmt: skip
    """Run one job. A bug in it is logged, and the other jobs still run (FR-37: a broken job
    never stops the others). It runs again at its next time."""
    try:
        return run()
    except Exception as err:
        _broken(app, site_id, now, f"{job}_failed", err)
        return None


def _broken(app: Connection, site_id: int, now: datetime, action: str, err: Exception) -> None:
    store.add_audit(app, site_id=site_id, at=now, actor="code", action=action, ref="job:watch",
                    detail={"error": f"{type(err).__name__}: {err}"})  # fmt: skip


def _summary_due(app: Connection, site_id: int, now: datetime, tz: str) -> bool:
    """After 21:00, once a day."""
    late = now.astimezone(ZoneInfo(tz)).time() >= SUMMARY_AT
    return late and _new_day(app, site_id, "summary", now, tz)


def _new_day(app: Connection, site_id: int, job: str, now: datetime, tz: str) -> bool:
    """The job has not run yet on this local day."""
    last, zone = store.last_run(app, site_id=site_id, job=job), ZoneInfo(tz)
    return last is None or last.astimezone(zone).date() != now.astimezone(zone).date()


def _plan_due(app: Connection, site_id: int, now: datetime, tz: str) -> bool:
    """The week the plan would be for has none yet, and it is Sunday after 18:00 (the coming
    week's), or the month is heading over the goal (goal drift this week), or a run for it
    did not finish. Each retry waits PLAN_RETRY; at most PLAN_TRIES runs a week."""
    week = planner_agent.plan_week(now, tz=tz)
    if store.has_plan(app, site_id=site_id, week=week):
        return False
    tries = _plan_tries(app, site_id, week)
    if tries >= PLAN_TRIES or not _due(app, site_id, "plan", PLAN_RETRY, now):
        return False
    local = now.astimezone(ZoneInfo(tz))
    sunday = local.weekday() == 6 and local.time() >= planner_agent.PLAN_AT  # noqa: PLR2004
    drift = store.has_event(app, site_id=site_id, kind="goal_drift",
                            since=planner_agent.week_start(now, tz=tz))  # fmt: skip
    return bool(tries) or sunday or drift


def _plan_tries(app: Connection, site_id: int, week: str) -> int:
    return int(store.setting(app, site_id=site_id, key=f"plan_tries:{week}") or 0)


def plan_pass(
    app: Connection, energy: Connection, cfg: Config, llm: Llm, *, site_id: int, now: datetime,
    sender: Sender | None,
) -> Message | None:  # fmt: skip
    """Run the Planner once and save the week's plan; the older plans' open items expire.
    With items, one quiet message with a link to the Plan tab; an empty plan sends nothing.
    At a budget cap or with the model out of reach, it waits PLAN_RETRY."""
    week = planner_agent.plan_week(now, tz=cfg.tz)
    tries = _plan_tries(app, site_id, week)
    drift = store.has_event(app, site_id=site_id, kind="goal_drift",
                            since=planner_agent.week_start(now, tz=cfg.tz))  # fmt: skip
    cause = "retry" if tries else "goal drift" if drift else "Sunday 18:00"
    store.set_last_run(app, site_id=site_id, job="plan", at=now)  # one try, paid or not
    store.set_setting(app, site_id=site_id, key=f"plan_tries:{week}", value=str(tries + 1))
    tools = agent_tools.Tools(app, energy, cfg, site_id, now)
    with trace.run(app, site_id=site_id, run_id=f"plan:{week}", agent="planner", cause=cause,
                   now=now):  # fmt: skip
        try:
            p = planner_agent.plan(tools, llm=llm, run_id=f"plan:{week}")
        except (OverBudget, Unreachable) as err:
            trace.outcome(trace.STOPPED.get(type(err).__name__, "failed"))
            return None
        with trace.step("send", "save plan") as s:
            saved = planner_agent.save(app, p, site_id=site_id, cfg=cfg, now=now)
            s.done("kept on the Plan tab" if saved else "not kept", error=saved is None)
        n = len(p.items)
        trace.outcome(f"{n} change{'s' if n != 1 else ''}" if saved else "no plan")
        if saved is None or not p.items:
            return None
        title = f"This week's plan: {n} change{'s' if n != 1 else ''}"
        nid = store.add_notice(app, site_id=site_id, at=now, kind="plan", agent="planner",
                               ref=f"plan:{week}", title=title, text=p.summary,
                               link="/plan")  # fmt: skip
        if sender is None or nid is None:
            return None
        opens = notify.read_url(sender.base_url, sender.secret, [nid])
        m = Message(title, p.summary, (notify.Button("Open the plan", opens, post=False),),
                    quiet=True, agent="planner")  # fmt: skip
        try:
            with trace.step("send", "phone message", m.title) as s:
                sent = deliver(app, sender, site_id=site_id, notice_id=nid, kind="plan",
                               message=m, now=now, tz=cfg.tz)  # fmt: skip
                s.done("sent" if sent else "kept in the app: plan pushes are off")
        except NotSent as err:  # the plan is saved: the Plan tab and the inbox show it
            _broken(app, site_id, now, "not_sent", err)
            return None
        return sent


def _due(app: Connection, site_id: int, job: str, every: timedelta, now: datetime) -> bool:
    last = store.last_run(app, site_id=site_id, job=job)
    return last is None or now - last >= every


def watch_pass(
    app: Connection, energy: Connection, cfg: Config, *, site_id: int, now: datetime
) -> list[Event]:
    """Check every known plug with its own policy; save new events and return them."""
    macs = store.plug_macs(app, site_id=site_id)
    rounds = readings.last_rounds(energy, n=signals.PASS_ROUNDS, end=now)
    outages = signals.offline_events(rounds, macs)
    found = [e for e in outages if not _reported(app, energy, site_id, e)]
    if stopped := signals.logger_stopped(readings.last_round(energy, end=now), now=now):
        found.append(stopped)  # its dedupe key is its start, so one event per stop
    for name, mac in macs.items():
        usual = signals.usual_week(store.load_profile(app, mac=mac))  # no profile: never unusual
        rows = readings.power(energy, plug=name, start=now - LOOKBACK, end=now)
        dev = config.device(cfg, name, store.learned(app, mac=mac))
        policy = dev.policy
        found += signals.automation_events(mac, store.load_timers(app, mac=mac), rows, usual,
                                           now=now, tz=cfg.tz, policy=policy)  # fmt: skip
        if house.runs_always(store.load_card(app, mac=mac), dev.must_run):
            continue  # a fridge's or router's cycles are normal (FM-04)
        runs = signals.unusual_runs(rows, usual, tz=cfg.tz, policy=policy)
        found += [signals.run_event(mac, run) for run in runs]
    return [
        e for e in found
        if store.add_event(app, site_id=site_id, event=e, dedupe=signals.dedupe_key(e, tz=cfg.tz))
    ]  # fmt: skip


def _waiting(app: Connection, site_id: int) -> list[tuple[int, Event]]:
    """The signals the housemate has not looked at yet, as (id, event), oldest first."""
    return sorted((pair for kind in LOOKED
                   for pair in store.new_events(app, site_id=site_id, kind=kind)),
                  key=lambda pair: pair[0])  # fmt: skip


def look_pass(
    app: Connection, energy: Connection, cfg: Config, llm: Llm, *, site_id: int, now: datetime
) -> list[Outcome]:
    """The housemate looks at each new signal once, oldest first (FR-15 v2).

    Code skips what needs no look first: a habit covers it, or a timer's drift is not a
    pattern yet. At a budget cap, or with the model out of reach, the pass stops and the
    rest wait. Any other error counts a try for that event only; after MAX_TRIES it is
    parked (FR-37).
    """
    plugs = {mac: name for name, mac in store.plug_macs(app, site_id=site_id).items()}
    found: list[Outcome] = []
    for eid, e in _waiting(app, site_id):
        try:
            out = _look(app, energy, cfg, llm, eid, e, plugs[e.plug_mac or ""], site_id, now)
        except (OverBudget, Unreachable):
            break
        except Exception as err:  # one bad event must not stop the others
            _failed(app, site_id, eid, err, now)
            continue
        store.event_done(app, event_id=eid, status="done" if out.looked else "skipped",
                         habit_id=out.habit_id)  # fmt: skip
        found.append(out)
    return found


def _look(
    app: Connection, energy: Connection, cfg: Config, llm: Llm, eid: int, e: Event, plug: str,
    site_id: int, now: datetime,
) -> Outcome:  # fmt: skip
    mac, zone, ref = e.plug_mac or "", ZoneInfo(cfg.tz), f"event:{eid}"
    device = config.device(cfg, plug, store.learned(app, mac=mac))
    said = words.event_words(e, {mac: device.name}, tz=cfg.tz)
    with trace.run(app, site_id=site_id, run_id=ref, agent="housemate", cause=e.kind,
                   signal=said, now=now):  # fmt: skip
        with trace.step("check", "seen before?") as s:
            skip, signal, habit, earlier = _skip(app, site_id, mac, e, device.policy, zone)
            s.blocked(skip)
        if skip:
            trace.note("skip", "skipped", output=skip, status="blocked")
            trace.outcome("skipped", repeats=earlier)
            store.add_audit(app, site_id=site_id, at=now, actor="code", action="skipped",
                            ref=ref, detail={"why": skip})  # fmt: skip
            return Outcome(eid, device.name, None, skip, looked=False, habit_id=habit)
        tools = agent_tools.Tools(app, energy, cfg, site_id, now)
        look = housemate.look(said + signal, plug, tools=tools, llm=llm, run_id=ref)
        if (d := look.decision) is None:
            why = f"no decision: {look.blocked}"
            trace.outcome("no decision")
            detail = {"why": why, "tools": ", ".join(look.tools)}
            store.add_audit(app, site_id=site_id, at=now, actor="agent", action="dropped",
                            ref=ref, detail=detail)  # fmt: skip
            return Outcome(eid, device.name, None, why)
        why, qid = "", None
        trace.outcome(DONE[d.action])
        if d.action == "ask":  # the housemate no longer proposes (ADR-010)
            d, why, qid = _ask(app, energy, cfg, site_id, (eid, e, plug, mac), device, d, now)
            if d is None:  # another run asked about it first
                return Outcome(eid, device.name, None, why)
        if d.action == "note":
            trace.note("send", "note", output=d.text)
        detail = {"text": d.text, "why": why, "tools": ", ".join(look.tools)}
        store.add_audit(app, site_id=site_id, at=now, actor="agent", action=d.action, ref=ref,
                        detail=detail)  # fmt: skip
        return Outcome(eid, device.name, d, why, question_id=qid)


DONE = {"ask": "asked you", "note": "noted", "ignore": "ignored"}  # a run's outcome


def _ask(
    app: Connection, energy: Connection, cfg: Config, site_id: int,
    signal: tuple[int, Event, str, str], device: config.Device, d: Decision, now: datetime,
) -> tuple[Decision | None, str, int | None]:  # fmt: skip
    """Where a question goes: (the decision kept, why, the question's id). A draw too small
    to ask about makes it a note, by day as in the morning (send_pass). The night rule may
    hold it for the morning; the day's limits turn it into a note. None: another run asked
    about it first."""
    eid, e, plug, mac = signal
    local, watts = now.astimezone(ZoneInfo(cfg.tz)), _watts(energy, plug, e, now)
    with trace.step("check", "worth asking") as s:
        small = ""
        if too_small(watts, device):
            small = f"too small: {device.name} draws {watts:.0f} W, under {device.policy.on_w:g} W"
        s.blocked(small)
    if small:
        trace.outcome("too small to ask")
        return Decision("note", as_note(d.text)), small, None
    with trace.step("check", "night rule") as s:
        due = owner.send_at(local, watts,
                            night_wake_w=device.policy.night_wake_w,
                            hours=prefs.quiet_hours(app, site_id=site_id))  # fmt: skip
        s.done("reaches you now" if due == local else f"waits until {due:%a %H:%M}")
    with trace.step("check", "daily limit") as s:
        held = _held(app, site_id, mac, device.name, due, cfg.policy)
        s.blocked(held)
    if held:
        trace.outcome("held by daily limit")
        return Decision("note", as_note(d.text)), held, None  # not lost: it is in the summary
    qid = store.add_question(app, site_id=site_id, event_id=eid, mac=mac, decision=d,
                             send_at=due, now=now)  # fmt: skip
    if qid is None:
        trace.outcome("handled by another run")
        return None, "handled by another run", None
    why = "reaches you now" if due == local else f"reaches you at {due:%a %H:%M}"
    trace.note("send", "question", output=why)
    if due != local:
        trace.outcome("held by night rule")
    return d, why, qid


def too_small(watts: float, device: config.Device) -> bool:
    """Too little to ask the owner about: under the watts at which the plug counts as on.
    One rule for a new question and for the night's, checked again in the morning."""
    return watts < device.policy.on_w


def as_note(text: str) -> str:
    """A question's words as a note: a note has no buttons, so its asking sentences go. All
    of it stays if there is nothing else."""
    said = [x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if not x.endswith("?")]
    return " ".join(said) or text


def _skip(
    app: Connection, site_id: int, mac: str, e: Event, policy: Policy, zone: ZoneInfo
) -> tuple[str, str, int | None, str]:  # fmt: skip
    """(why code skips this signal, or "", what to add to its words for the agent, the
    habit that explains it, if one does, and the earlier run it repeats, or "")."""
    if e.kind in ("left_on", "unusual_use"):
        local = e.start.astimezone(zone)
        habits = store.habits(app, mac=mac)
        if found := next(((hid, h) for hid, h in habits if house.covers(h, local)), None):
            return f"habit: {found[1].text}", "", found[0], ""  # counted when the event is done
    if e.kind != "automation_drift":
        return "", "", None, ""
    recent = store.recent_events(app, site_id=site_id, mac=mac, kind=e.kind,
                                 since=e.start - PATTERN)  # fmt: skip
    same = [
        (i, s, x) for i, s, x in recent if x.facts["slot"] == e.facts["slot"] and x.start <= e.start
    ]
    days = len({x.start.astimezone(zone).date() for _, _, x in same})
    if done := [i for i, s, _ in same if s == "done"]:
        why = f"grouped: timer {e.facts['slot']} was looked at in the last 7 days"
        return why, "", None, f"event:{done[-1]}"
    if days < policy.drift_days:
        why = f"waiting: timer {e.facts['slot']} drifted on {days} of the last 7 days"
        return why, "", None, ""
    return "", f". The same timer did this on {days} of the last 7 days", None, ""


def _watts(energy: Connection, plug: str, e: Event, now: datetime) -> float:
    """What the device draws now: its last reading in the last 5 minutes, else the signal's."""
    w = readings.now_w(energy, plug=plug, now=now)
    return float(e.facts.get("peak_w", 0.0)) if w is None else w


def send_pass(
    app: Connection, energy: Connection, cfg: Config, sender: Sender, *, site_id: int,
    now: datetime,
) -> list[Message]:  # fmt: skip
    """Send the questions that are due: each day question on its own, the night's together.

    A night question whose device is off by morning is dropped: nothing to ask. If
    ntfy fails, the rest stay unsent and go on the next pass; the inbox has them all.
    With Needs you off in Settings they are kept in the app only, and never sent later.
    """
    plugs = {mac: name for name, mac in store.plug_macs(app, site_id=site_id).items()}
    due = store.due_questions(app, site_id=site_id, now=now)
    hours, link = prefs.quiet_hours(app, site_id=site_id), _reader(app, sender, site_id)
    out: list[tuple[Message, list[int]]] = []
    nights: list[tuple[owner.Question, str, float | None]] = []
    for q in due:
        plug = plugs[q.plug_mac]
        device = config.device(cfg, plug, store.learned(app, mac=q.plug_mac))
        if not owner.held_for_morning(q, tz=cfg.tz, hours=hours):
            out.append((notify.single(q, device.name, hub=sender.base_url, secret=sender.secret,
                                      click=link([q.id])), [q.id]))  # fmt: skip
            continue
        w = readings.now_w(energy, plug=plug, now=now)
        if w is not None and too_small(w, device):
            store.close_question(app, question_id=q.id)
            store.add_audit(app, site_id=site_id, at=now, actor="code", action="off_by_morning",
                            ref=f"question:{q.id}", detail={"watts": f"{w:g}"})  # fmt: skip
            continue
        nights.append((q, device.name, w))
    if len(nights) == 1:
        q, name, _ = nights[0]
        out.append((notify.single(q, name, hub=sender.base_url, secret=sender.secret,
                                  click=link([q.id])), [q.id]))  # fmt: skip
    elif nights:
        day, ids = now.astimezone(ZoneInfo(cfg.tz)).date(), [q.id for q, _, _ in nights]
        m = notify.night(nights, day=day, hub=sender.base_url, secret=sender.secret,
                         click=link(ids))  # fmt: skip
        out.append((m, ids))
    if not prefs.push_on(app, site_id=site_id, kind="ask"):
        ids = [i for _, qids in out for i in qids]
        store.mark_sent(app, question_ids=ids, now=now)  # handled: kept in the app only
        store.set_phone(app, ids=_question_notices(app, site_id, ids), phone="app")
        return []
    sent = []
    for m, ids in out:
        try:
            sender.publish(m)
        except NotSent as err:
            _broken(app, site_id, now, "not_sent", err)
            break
        store.mark_sent(app, question_ids=ids, now=now)
        store.set_phone(app, ids=_question_notices(app, site_id, ids), phone="sent")
        sent.append(m)
    return sent


def _question_notices(app: Connection, site_id: int, question_ids: list[int]) -> list[int]:
    return store.notice_ids(app, site_id=site_id, refs=[f"question:{q}" for q in question_ids])


def _reader(app: Connection, sender: Sender, site_id: int) -> Callable[[list[int]], str]:
    """The read link of some questions' notices, for their push."""
    return lambda qids: notify.read_url(sender.base_url, sender.secret,
                                        _question_notices(app, site_id, qids))  # fmt: skip


def deliver(
    app: Connection, sender: Sender, *, site_id: int, notice_id: int, kind: str, message: Message,
    now: datetime, tz: str,
) -> Message | None:  # fmt: skip
    """Send one notice's message, as the owner set pushes up in Settings: with its read link,
    and without sound in quiet hours. None: this kind is kept in the app. NotSent goes up to
    the caller and the notice waits."""
    if not prefs.push_on(app, site_id=site_id, kind=kind):
        store.set_phone(app, ids=[notice_id], phone="app")
        return None
    hush = prefs.quiet_hours(app, site_id=site_id).holds(now.astimezone(ZoneInfo(tz)).time())
    m = replace(message, click=notify.read_url(sender.base_url, sender.secret, [notice_id]),
                quiet=message.quiet or hush)  # fmt: skip
    sender.publish(m)
    store.set_phone(app, ids=[notice_id], phone="sent")
    return m


AI_OUT = "ai_out"  # a setting: the AI outage told to the owner, "call id:alerts waiting", or ""


def _ai_back(app: Connection, *, site_id: int, now: datetime, zone: ZoneInfo) -> None:
    """The outage told before is over: one notice that says so, and how many alerts waited.
    Over for more than a day (the hub was off), or its calls pruned: no notice."""
    cid, _, n = (store.setting(app, site_id=site_id, key=AI_OUT) or "").partition(":")
    if not cid:
        return
    since = store.llm_call_at(app, site_id=site_id, call_id=int(cid))
    back = store.ai_back(app, site_id=site_id, call_id=int(cid))
    if since and back and back >= now - NOTES_SINCE:
        start, end = since.astimezone(zone), back.astimezone(zone)
        clock = "%H:%M" if start.date() == end.date() else "%a %H:%M"
        waited = {"0": "No alerts waited.", "1": "1 alert waited, none lost."}
        store.add_notice(app, site_id=site_id, at=back, kind="alert", agent="hub",
                         ref=f"outage:ai-{cid}:back", title="AI back",
                         text=f"Out from {start:{clock}} to {end:{clock}}."
                         f" {waited.get(n, f'{n} alerts waited, none lost.')}",
                         link=f"/activity/outages/ai-{cid}")  # fmt: skip
    store.set_setting(app, site_id=site_id, key=AI_OUT, value="")


def outage_pass(app: Connection, sender: Sender | None, *, site_id: int, now: datetime,
                tz: str) -> list[Message]:  # fmt: skip
    """An outage as a notice, once: the AI out of reach (2 failed calls in a row), lost
    contact or the logger stopped; and once more when the AI is back. Each new one goes to
    the phone, unless it was noticed more than OUTAGE_PUSH after it was known (an AI outage:
    at its second failed call; its end: at the first call that worked)."""
    zone = ZoneInfo(tz)
    down = store.ai_down(app, site_id=site_id)
    if down:
        cid, since, known = down
        ref = f"outage:ai-{cid}"
        if known >= now - NOTES_SINCE:  # an old one, pruned, is not noticed again
            store.add_notice(app, site_id=site_id, at=known, kind="alert", agent="hub",
                             ref=ref, title="AI out of reach",
                             text=f"Since {since.astimezone(zone):%H:%M}. Alerts wait, none are"
                             " lost. Timers still run.",
                             link=f"/activity/outages/ai-{cid}")  # fmt: skip
        if store.notice_ids(app, site_id=site_id, refs=[ref]):  # told: count until it is over
            store.set_setting(app, site_id=site_id, key=AI_OUT,
                              value=f"{cid}:{len(_waiting(app, site_id))}")  # fmt: skip
    else:
        _ai_back(app, site_id=site_id, now=now, zone=zone)
    for eid, e in store.events_since(app, site_id=site_id, kinds=tuple(OUTAGES),
                                     since=now - NOTES_SINCE):  # fmt: skip
        store.add_notice(app, site_id=site_id, at=e.start, kind="alert", agent="hub",
                         ref=f"outage:event-{eid}", title=OUTAGES[e.kind],
                         text=f"Since {e.start.astimezone(zone):%H:%M}. No new readings:"
                         " check the hub and its Wi-Fi.",
                         link=f"/activity/outages/event-{eid}")  # fmt: skip
    if sender is None:
        return []
    sent = []
    for n in store.pending_notices(app, site_id=site_id, kinds=("alert",)):
        if n.at < now - OUTAGE_PUSH:
            store.set_phone(app, ids=[n.id], phone="app")
            continue
        try:
            m = deliver(app, sender, site_id=site_id, notice_id=n.id, kind="alert",
                        message=Message(n.title, n.text, agent="hub"), now=now, tz=tz)  # fmt: skip
        except NotSent as err:  # it waits for the next pass
            _broken(app, site_id, now, "not_sent", err)
            break
        sent += [m] if m else []
    return sent


def setup_pass(app: Connection, *, site_id: int, now: datetime) -> None:
    """A new plug with no card yet becomes one notice from the Hub, "New plug", that opens
    its setup chat (UI review D4). It goes to the phone with the outages. Only plugs first
    seen in the last NEW_PLUG: older ones without a card are on Home and Devices already."""
    for name, mac in store.new_plugs(app, site_id=site_id, since=now - NEW_PLUG).items():
        if store.load_card(app, mac=mac) == house.Card():
            store.add_notice(app, site_id=site_id, at=now, kind="alert", agent="hub",
                             ref=f"setup:{mac}", title=f"New plug: {name}",
                             text="Tell Wattsitter what it powers, so it can watch it.",
                             link=f"/setup/{name}")  # fmt: skip


def watch_only_pass(app: Connection, *, site_id: int, now: datetime, tz: str) -> None:
    """Watch-only mode ends on the day the owner set, at local midnight. Only with a login
    set, as turning it off by hand needs one (ADR-011); else it stays on and says why."""
    until = prefs.watch_only_until(app, site_id=site_id)
    if until is None or now.astimezone(ZoneInfo(tz)).date() < until:
        return
    prefs.set_watch_only_until(app, site_id=site_id, day=None)
    if not store.watch_only(app, site_id=site_id):
        return
    if any(config.logins()):
        store.set_watch_only(app, site_id=site_id, on=False, now=now)
        text = "Watch-only mode ended. A tap on Off now switches a device."
    else:
        text = ("Watch-only mode stays on: no login is set. Set one in .env, then turn it off"
                " in Settings.")  # fmt: skip
    store.add_audit(app, site_id=site_id, at=now, actor="code", action="note", ref="settings",
                    detail={"text": text})  # fmt: skip


def summary_pass(app: Connection, sender: Sender, *, site_id: int, now: datetime
                 ) -> Message | None:  # fmt: skip
    """The last day's notes in one quiet message, if Notes is on in Settings. None if
    there were none, or it is off (they stay in the app)."""
    since = now - NOTES_SINCE
    notes = [d["text"] for d in store.audit_since(app, site_id=site_id, action="note",
                                                   since=since)]  # fmt: skip
    waiting = store.pending_notices(app, site_id=site_id, kinds=("note",))
    old = [n.id for n in waiting if n.at < since]
    recent = [n.id for n in waiting if n.at >= since]
    store.set_phone(app, ids=old, phone="app")  # too old for this summary
    if not notes:
        return None
    if not prefs.push_on(app, site_id=site_id, kind="note"):
        store.set_phone(app, ids=recent, phone="app")
        return None
    m = notify.summary(notes, click=notify.read_url(sender.base_url, sender.secret, recent)
                       if recent else "")  # fmt: skip
    sender.publish(m)
    store.set_phone(app, ids=recent, phone="sent")
    return m


def _held(
    app: Connection, site_id: int, mac: str, device: str, due: datetime, site: Policy
) -> str:  # fmt: skip
    """Why a question must wait for the summary instead: the day's limits. "" if none."""
    day = due.replace(hour=0, minute=0, second=0, microsecond=0)
    bounds = {"site_id": site_id, "start": day, "end": day + timedelta(days=1)}
    if store.count_questions(app, mac=mac, **bounds):
        return f"held: {device} has a question that day already"
    if (n := store.count_questions(app, **bounds)) >= site.questions_a_day:
        return f"held: {n} questions that day already"
    return ""


def answer(app: Connection, cfg: Config, *, site_id: int, question_id: int, choice: int,
           now: datetime, anyway: bool = False) -> str:  # fmt: skip
    """The owner's tap on a question: do what the choice does, and say what was done.

    A switch off or a timer goes to the Actuator, which checks it and writes it, or records
    it in watch-only mode. A switch off of a device in use raises InUse and leaves the
    question open; anyway: the owner was warned and still wants it.
    """
    q = store.get_question(app, question_id=question_id)
    if q is None or q.status != "open":
        raise LookupError(f"No open question {question_id}.")
    if not 1 <= choice <= len(q.decision.choices):
        raise LookupError(f"Question {question_id} has choices 1 to {len(q.decision.choices)}.")
    c, ref = q.decision.choices[choice - 1], f"question:{question_id}"
    plug, e = store.plug_of(app, site_id=site_id, mac=q.plug_mac) or "", None
    if c.does in ("save_habit", "switch_off_now"):
        e = store.get_event(app, event_id=q.event_id)
    if c.does == "switch_off_now" and not anyway:  # before the answer is kept
        drew = float(e.facts.get("peak_w", 0.0)) if e and now - q.send_at <= FRESH else 0.0
        actuator.check_in_use(app, cfg, site_id=site_id, plug=plug, asked_w=drew)
    if not store.answer_question(app, question_id=question_id, answer=choice, now=now):
        raise LookupError(f"No open question {question_id}.")  # a second tap, at the same time
    store.add_audit(app, site_id=site_id, at=now, actor="owner", action="answer", ref=ref,
                    detail={"choice": c.label, "does": c.does})  # fmt: skip
    name, zone = config.device(cfg, plug).name, ZoneInfo(cfg.tz)
    if c.does == "save_habit":
        h = owner.habit(name, (e.start if e else now).astimezone(zone))
        store.add_habit(app, site_id=site_id, mac=q.plug_mac, habit=h, now=now)
        return f"Saved: {h.text}."
    if c.does == "remind_later":
        store.ask_again(app, question_id=question_id, at=now + REMIND)
        return f"I'll ask again at {(now + REMIND).astimezone(zone):%H:%M}."
    if c.does == "switch_off_now":
        return actuator.switch(app, cfg, site_id=site_id, plug=plug, on=False, why=ref, now=now)
    if c.does == "set_timer":
        return actuator.set_timer(app, cfg, site_id=site_id, plug=plug, off=c.off or "",
                                  on=c.on or "", days=c.days or "", why=ref, now=now)  # fmt: skip
    return "Noted."


def answer_night(app: Connection, cfg: Config, *, site_id: int, night: date, does: str,
                 now: datetime) -> str:  # fmt: skip
    """One tap for the night's questions: each open one that offers `does` gets it. A device
    in use is left on, and its question stays open."""
    zone, done, hours = ZoneInfo(cfg.tz), [], prefs.quiet_hours(app, site_id=site_id)
    for q in store.questions(app, site_id=site_id, status="open"):
        if not (owner.held_for_morning(q, tz=cfg.tz, hours=hours)
                and q.send_at.astimezone(zone).date() == night):  # fmt: skip
            continue
        n = next((n for n, c in enumerate(q.decision.choices, 1) if c.does == does), None)
        if n is not None:
            try:
                done.append(answer(app, cfg, site_id=site_id, question_id=q.id, choice=n, now=now))
            except actuator.InUse as err:
                done.append(f"{err} Its question is still open.")
            except LookupError:
                continue  # answered on its own at the same moment: the rest still go
    if not done:
        raise LookupError(f"No open questions from the night before {night}.")
    return "\n".join(done)


def _failed(app: Connection, site_id: int, eid: int, err: Exception, now: datetime) -> None:
    """Record a failed try; park the event at MAX_TRIES so it stops coming back."""
    ref, error = f"event:{eid}", {"error": f"{type(err).__name__}: {err}"}
    store.add_audit(app, site_id=site_id, at=now, actor="code", action="look_failed",
                    ref=ref, detail=error)  # fmt: skip
    if store.event_failed(app, event_id=eid, limit=MAX_TRIES):
        store.add_audit(app, site_id=site_id, at=now, actor="code", action="event_parked",
                        ref=ref, detail={"tries": str(MAX_TRIES)})  # fmt: skip


def prune_pass(app: Connection, cfg: Config, *, site_id: int, now: datetime) -> int:
    """Daily: run steps and notices older than trace_days go (ADR-012). Model calls stay: the
    budget reads them. How many runs went."""
    before = now - timedelta(days=cfg.trace_days)
    store.prune_notices(app, site_id=site_id, before=before)
    return store.prune_traces(app, site_id=site_id, before=before)


def change_check(
    app: Connection, energy: Connection, cfg: Config, *, site_id: int, now: datetime
) -> list[Event]:
    """Daily: has a new device appeared on any plug? At most once per history_days a plug."""
    found = []
    for name, mac in store.plug_macs(app, site_id=site_id).items():
        since = now - timedelta(days=config.device(cfg, name).policy.history_days)
        last = store.last_event_start(app, site_id=site_id, kind="change_point", plug_mac=mac)
        if last is not None and last >= since:
            continue  # asked already; the owner's answer or the new levels settle it
        rows = readings.power(energy, plug=name, start=since, end=now)
        recent = [r for r in rows if r[0] >= now - RECENT]
        before = [
            [r for r in rows if now - RECENT * (k + 1) <= r[0] < now - RECENT * k]
            for k in range(1, int((now - since) / RECENT))
        ]  # the earlier windows, each as long as `recent`
        if (e := signals.change_point(mac, before, recent, now=now)) and store.add_event(
            app, site_id=site_id, event=e, dedupe=signals.dedupe_key(e, tz=cfg.tz)
        ):
            found.append(e)
    return found


def learn_pass(
    app: Connection, energy: Connection, cfg: Config, *, site_id: int, now: datetime
) -> dict[str, learn.Levels | None]:
    """Each plug's usual week (FR-02) and its levels, saved. plug name -> levels.

    The usual week comes from the last PROFILE_DAYS, rebuilt daily so it follows new
    habits. A plug with under min_days of readings keeps what it had. One with a single
    level, or none, learns nothing, so it keeps the defaults.
    """
    found: dict[str, learn.Levels | None] = {}
    for name, mac in store.plug_macs(app, site_id=site_id).items():
        policy = config.device(cfg, name).policy
        week = readings.power(energy, plug=name, start=now - PROFILE_DAYS, end=now)
        if profile := calc.build_profile(week, tz=cfg.tz, policy=policy):
            store.save_profile(app, site_id=site_id, mac=mac, profile=profile)
        rows = readings.power(energy, plug=name, end=now,
                                  start=now - timedelta(days=policy.history_days))  # fmt: skip
        if not rows or (now - rows[0][0]).days < policy.min_days:
            continue
        found[name] = lv = learn.levels([w for _, w in rows])
        store.save_learned(app, site_id=site_id, mac=mac, at=now,
                           values=learn.values(lv) if lv else {})  # fmt: skip
    return found


def _reported(app: Connection, energy: Connection, site_id: int, e: Event) -> bool:
    """Is this outage already reported? Yes if an event exists and the plug has not answered
    since it started. For lost contact with every plug, any plug answering ends it."""
    last = store.last_event_start(app, site_id=site_id, kind=e.kind, plug_mac=e.plug_mac)
    if last is None:
        return False
    plug = e.facts.get("plug")  # None for lost contact with every plug
    return not readings.answered(energy, plug=str(plug) if plug else None, start=last, end=e.start)


def timer_check(app: Connection, cfg: Config, *, site_id: int, now: datetime) -> list[Event]:
    """Read every plug's timers again. A timer that changed since the last read is an event."""
    saved = {
        mac: store.load_timers(app, mac=mac)
        for mac in store.plug_macs(app, site_id=site_id).values()
    }
    timers.import_all(app, site_id=site_id, plugs=cfg.plugs, now=now)
    found = [
        signals.timer_mismatch(mac, saved.get(mac, []), store.load_timers(app, mac=mac), now=now)
        for mac in store.plug_macs(app, site_id=site_id).values()
    ]
    return [
        e for e in found
        if e and store.add_event(app, site_id=site_id, event=e,
                                 dedupe=signals.dedupe_key(e, tz=cfg.tz))
    ]  # fmt: skip


def goal_check(
    app: Connection, energy: Connection, cfg: Config, *, site_id: int, now: datetime
) -> list[Event]:
    """Every 10 minutes: the month against the goal, kept for the pages and the agents.
    Heading over it raises goal drift (FR-10) at most once a week, with a note for the
    inbox and the evening summary."""
    found = goal.status(energy, cfg, now=now)  # never the kept one: this keeps it fresh
    if found is None:
        return []
    goal.keep(app, found, site_id=site_id)
    if found.state != "off track":
        return []
    local = now.astimezone(ZoneInfo(cfg.tz)).replace(hour=0, minute=0, second=0, microsecond=0)
    monday = local - timedelta(days=local.weekday())
    week = max(monday, local.replace(day=1))  # a new month starts its own week
    e = Event("goal_drift", None, week, {"projected_kg": round(found.projected_kg, 2),
                                           "goal_kg": found.goal_kg})  # fmt: skip
    if not store.add_event(app, site_id=site_id, event=e, dedupe=signals.dedupe_key(e, tz=cfg.tz)):
        return []  # raised this week already
    text = f"Heading over your carbon goal. {found.text(tz=cfg.tz)}"
    store.add_audit(app, site_id=site_id, at=now, actor="code", action="note", ref="site",
                    detail={"text": text})  # fmt: skip
    return [e]
