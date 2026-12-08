"""The timeline: what the agents saw and did, and what the owner decided, by device and time.

The Assistant reads it with recall. Before it, the Assistant could not see the housemate's
notes: "why did the TV not come on?" started again from raw readings (C1, 2026-12-07).
"""

from datetime import timedelta

import pytest

from wattsitter import evals, store, timeline
from wattsitter.agents import assistant

HOUR = timedelta(hours=1)
MISS = evals.TIMER_MISS


@pytest.fixture
def t():
    """The eval house on Sunday 15 Nov 02:30, with what the agents and the owner did."""
    _, tools = evals.review_case(evals.settings())
    app, now = tools.base.app, evals.SUNDAY
    store.add_notice(app, site_id=1, at=now - 2 * HOUR, kind="note", agent="housemate",
                     ref="audit:901", text=MISS, mac=evals.TV[1])  # fmt: skip
    store.add_notice(app, site_id=1, at=now - 3 * HOUR, kind="note", agent="housemate",
                     ref="audit:902", text="Desk 2 was left on.", mac=evals.DESK[1])  # fmt: skip
    store.add_notice(app, site_id=1, at=now - 4 * HOUR, kind="plan", agent="planner",
                     ref="plan:1", text="Three changes this week.", link="/plan")  # fmt: skip
    store.add_notice(app, site_id=1, at=now - timedelta(days=9), kind="note",
                     agent="housemate", ref="audit:903", text="Old news.",
                     mac=evals.TV[1])  # fmt: skip
    store.add_notice(app, site_id=1, at=now + HOUR, kind="ask", agent="housemate",
                     ref="question:9", text="Asked again later.", mac=evals.TV[1])  # fmt: skip
    tv = next(i for i in store.plan_items(app, plan_id=1) if i.plug_mac == evals.TV[1])
    store.decide_item(app, item_id=tv.id, status="not_now", now=now - HOUR,
                      reason="We watch late at weekends.")  # fmt: skip
    return tools


def recall(t, device="LG TV", since=""):
    return assistant.recall({"device": device, "since": since}, t)


def test_recall_gives_a_devices_week_newest_first(t):
    assert recall(t) == (
        "Since Sun 08 Nov 02:30, newest first:\n"
        "Sun 15 Nov 01:30 · LG TV · You said Not now to Off at 01:00, every day → Off at"
        " 23:30, every day: We watch late at weekends.\n"
        f"Sun 15 Nov 00:30 · LG TV · Housemate noted: {MISS}"
    )


def test_recall_with_no_device_gives_the_whole_home(t):
    said = recall(t, device="")
    assert said.splitlines()[1:] == [
        "Sun 15 Nov 01:30 · LG TV · You said Not now to Off at 01:00, every day → Off at"
        " 23:30, every day: We watch late at weekends.",
        f"Sun 15 Nov 00:30 · LG TV · Housemate noted: {MISS}",
        "Sat 14 Nov 23:30 · Desk 2 · Housemate noted: Desk 2 was left on.",
        "Sat 14 Nov 22:30 · Home · Weekly plan: Three changes this week.",
    ]


def test_recall_reads_back_as_far_as_asked(t):
    assert "Old news." in recall(t, since="2026-11-01 00:00")
    assert recall(t, since="2026-11-15 02:00") == "Nothing noted since Sun 15 Nov 02:00."


def test_recall_shows_only_the_newest_lines(t):
    for n in range(12):
        store.add_notice(t.base.app, site_id=1, at=evals.SUNDAY - timedelta(minutes=n + 1),
                         kind="alert", agent="hub", ref=f"alert:{n}", text=f"Alert {n}.",
                         mac=evals.TV[1])  # fmt: skip
    lines = recall(t).splitlines()
    assert len(lines) == 1 + timeline.LIMIT + 1
    assert lines[1] == "Sun 15 Nov 02:29 · LG TV · Hub alert: Alert 0."
    assert lines[-1] == "4 older not shown."


def test_a_not_now_allowed_again_says_so(t):
    """F10: the owner took the Not now back, so the model must not say it still stands."""
    tv = next(i for i in store.plan_items(t.base.app, plan_id=1) if i.plug_mac == evals.TV[1])
    store.allow_again(t.base.app, site_id=1, item_id=tv.id, now=evals.SUNDAY)
    assert recall(t).splitlines()[1].endswith("weekends. (you allowed it again later)")


def test_done_and_failed_changes_are_there_too(t):
    box, _, printer = store.plan_items(t.base.app, plan_id=1)
    store.decide_item(t.base.app, item_id=box.id, status="done", now=evals.SUNDAY - HOUR)
    store.decide_item(t.base.app, item_id=printer.id, status="failed", now=evals.SUNDAY - HOUR)
    said = recall(t, device="")
    assert "PeoTV box · You used: On at 06:00, every day → On at 09:30, every day" in said
    assert "3D printer · The change failed: Switch it off" in said


@pytest.mark.parametrize(
    ("device", "since", "error"),
    [("Toaster", "", "Error: no device named 'Toaster'"),
     ("LG TV", "yesterday", "Error: since is a local time as YYYY-MM-DD HH:MM, or empty")],
)  # fmt: skip
def test_a_bad_recall_says_what_to_fix(t, device, since, error):
    assert recall(t, device, since) == error


def test_a_device_no_longer_set_up_is_still_named():
    e = timeline.Entry(evals.SUNDAY, "AA:00:00:00:00:99", "Hub alert: Gone.")
    said = timeline.say([e], names={}, since=evals.SUNDAY, tz=evals.TZ)
    assert said.endswith("· a device no longer set up · Hub alert: Gone.")


def test_the_assistant_has_recall_and_reads_it_fresh_each_time():
    assert "recall" in [x["name"] for x in assistant.TOOLS]
    assert assistant.STEPS["recall"] == "looking back at what happened"
    assert assistant.VERSION == "assistant-v6"


def test_posts_gather_every_source_oldest_first(t):
    """T1: the Timeline page's rows. A chat counts from the owner's first message; one with
    only the greeting is not shown."""
    app, now = t.base.app, evals.SUNDAY
    minute = timedelta(minutes=1)
    store.add_audit(app, site_id=1, at=now - 5 * HOUR, actor="agent", action="ignore",
                    ref="event:7", detail={"text": "Fridge drew more."})  # fmt: skip
    chat = store.open_assistant(app, site_id=1, now=now - 30 * minute)
    for n, (role, text) in enumerate([("agent", "Ask me."), ("owner", "What is on?"),
                                      ("agent", "Desk 2.")]):  # fmt: skip
        store.add_turn(app, chat_id=chat, site_id=1, role=role, text=text,
                       now=now - (30 - n) * minute)  # fmt: skip
    quiet = store.open_review(app, site_id=1, plan_id=1, item_id=None, now=now - 10 * minute)
    store.add_turn(app, chat_id=quiet, site_id=1, role="agent", text="Hi.", now=now)
    got = timeline.posts(app, site_id=1, now=now, since=now - timedelta(days=7))
    assert [(p.kind, p.who) for p in got] == [
        ("quiet", "housemate"), ("plan", "planner"), ("note", "housemate"),
        ("note", "housemate"), ("decided", "you"), ("chat", "assistant")]  # fmt: skip
    assert (got[0].text, got[0].link) == ("Fridge drew more.", "/activity/runs/event:7")
    assert got[-1].turns == (
        ("owner", "What is on?", now - 29 * minute),
        ("agent", "Desk 2.", now - 28 * minute),
    )  # no greeting: code's
    assert (got[-1].at, got[-1].link, got[-1].chat) == (
        now - 29 * minute,
        f"/activity/chats/{chat}",
        "assistant",
    )
    assert got[1].link == "/plan" and got[4].text.startswith("You said Not now to")


def test_a_chat_shows_as_one_post_for_each_message_of_the_owner(t):
    """A chat that goes on for hours shows each question at its own time, with its replies,
    so a note made between them sits between them."""
    app, now = t.base.app, evals.SUNDAY
    chat = store.open_assistant(app, site_id=1, now=now - 9 * HOUR)
    for role, text, back in [("agent", "Ask me.", 9), ("owner", "Is it on?", 8),
                             ("agent", "Yes.", 8), ("agent", "And Desk 2 too.", 8),
                             ("owner", "And now?", 1), ("agent", "Off now.", 1)]:  # fmt: skip
        store.add_turn(app, chat_id=chat, site_id=1, role=role, text=text, now=now - back * HOUR)
    got = [p for p in timeline.posts(app, site_id=1, now=now, since=now - timedelta(days=1))
           if p.kind == "chat"]  # fmt: skip
    assert [(p.at, [x for _, x, _ in p.turns]) for p in got] == [
        (now - 8 * HOUR, ["Is it on?", "Yes.", "And Desk 2 too."]),
        (now - HOUR, ["And now?", "Off now."])]  # fmt: skip
    assert {p.chat_id for p in got} == {chat}


def test_a_setup_chat_keeps_its_first_question(t):
    """Setup and plan talk open with words the owner answers, so they stay."""
    app, now = t.base.app, evals.SUNDAY
    chat = store.open_review(app, site_id=1, plan_id=1, item_id=None, now=now - 2 * HOUR)
    store.add_turn(app, chat_id=chat, site_id=1, role="agent", text="Three changes. Ask me.",
                   now=now - 2 * HOUR)  # fmt: skip
    store.add_turn(app, chat_id=chat, site_id=1, role="owner", text="Why?", now=now - HOUR)
    got = [p for p in timeline.posts(app, site_id=1, now=now, since=now - timedelta(days=1))
           if p.kind == "chat"]  # fmt: skip
    assert [x for _, x, _ in got[0].turns] == ["Three changes. Ask me.", "Why?"]
