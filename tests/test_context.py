"""The context builder (C2, ADR-014): which devices the owner means, and the small pack of
facts about them the Assistant reads first."""

from datetime import timedelta

import pytest

from tests.test_review import Script, say, use
from wattsitter import evals, goal, house, store, words
from wattsitter.agents import context
from wattsitter.llm import Llm

NAMES = ["Desk 2", "3D printer", "LG TV", "PeoTV box"]


@pytest.fixture
def house_():
    """The eval house on Sunday 15 Nov, with the housemate's note on the TV from Saturday."""
    return evals.ask_case(evals.settings())


def focus(house_, script, said, *, before="", about=""):
    cfg, t = house_
    brain = Llm(t.base.app, 1, cfg.tz, cfg.tiers, cfg.budget, script, clock=lambda: evals.SUNDAY)
    return context.focus(t, said, before=before, about=about, llm=brain, run_id="ask:test")


def pick(*devices):
    return [use("pick", {"devices": list(devices)})]


@pytest.mark.parametrize(
    ("said", "found"),
    [("Why didn't the LG TV come on?", ["LG TV"]),
     ("is the lgtv on", ["LG TV"]),
     ("desk 2 and the peotv box?", ["Desk 2", "PeoTV box"]),
     ("What about the 3D Printer", ["3D printer"]),
     ("Is the TV on?", []),
     ("desk 22 is new", [])],
)  # fmt: skip
def test_a_name_counts_as_written_whatever_its_case_or_spaces(said, found):
    assert words.named(said, NAMES) == found


def test_a_short_name_is_not_found_inside_a_longer_word():
    assert words.named("What a fantastic day", ["Fan"]) == []
    assert words.named("Is the fan on?", ["Fan"]) == ["Fan"]


def test_a_device_named_in_the_message_needs_no_model_call(house_):
    script = Script()  # any call would fail: it has nothing to send
    assert focus(house_, script, "Why didn't the LG TV come on?") == ["LG TV"]
    assert script.seen == []


def test_with_no_name_a_small_model_picks_from_each_devices_room_and_what(house_):
    script = Script(pick("LG TV"))
    got = focus(house_, script, "Why didn't the telly come on?", before="Desk 2 is on.")
    assert got == ["LG TV"]
    seen = script.seen[0]
    assert (seen["tier"], seen["tools"], seen["force"]) == ("claude-haiku-5-5", ["pick"], "pick")
    asked = seen["messages"][0]["content"]
    assert "- LG TV: media, in the living room, LG TV" in asked
    assert "- 3D printer: printer, in the workshop, 3D printer and its Raspberry Pi" in asked
    assert "Your reply before: Desk 2 is on." in asked
    assert asked.endswith("The owner says: Why didn't the telly come on?")


def test_a_pick_not_in_the_list_is_dropped_and_two_devices_are_the_most(house_):
    assert focus(house_, Script(pick("The fridge", "LG TV")), "the fridge and the TV") == ["LG TV"]
    many = Script(pick("LG TV", "PeoTV box", "Desk 2"))
    assert focus(house_, many, "everything in the house") == ["LG TV", "PeoTV box"]


def test_with_nothing_picked_the_chats_own_device_stays(house_):
    assert focus(house_, Script(pick()), "Is it on now?", about="PeoTV box") == ["PeoTV box"]
    assert focus(house_, Script(say("No device.")), "Hello", about="") == []


def test_the_pack_has_every_device_in_one_line(house_):
    _, t = house_
    p = context.pack(t, [])
    assert p.text.startswith("Now: Sun 15 Nov 2026 02:30 (this week began Monday 09 Nov 2026;")
    assert "\nGoal: November:" in p.text
    assert "- LG TV (living room; LG TV; you can let me change it)" in p.text
    assert "- Desk 2 (desk 2; monitor and speakers; advice only)" in p.text
    assert "Timer 1" not in p.text  # timers only for the device the owner means
    assert p.used == ("the time", "the goal", "every device")


def test_the_pack_reads_the_goal_kept_for_every_page(house_):
    """A status from the last 15 minutes is read, not worked out again (1 s on the hub), so
    the chat and the pages give the same numbers."""
    _, t = house_
    b = t.base
    assert b.cfg.goal
    made = goal.Status("2026-11", 1.0, 0.42, 2.0, 0.84, b.cfg.goal.month_kg, "on track",
                       (b.now - timedelta(minutes=3)).isoformat())  # fmt: skip
    store.set_setting(b.app, site_id=b.site_id, key=goal.KEY, value=made.to_json())
    assert f"\nGoal: {made.text(tz=b.cfg.tz)}\n" in context.pack(t, []).text


def test_the_pack_adds_the_focus_devices_card_and_its_last_7_days(house_):
    _, t = house_
    p = context.pack(t, ["LG TV"], about="LG TV")
    assert "About LG TV:\nLG TV: media. Where: living room." in p.text
    assert "Timer 1: On at 06:00, every day." in p.text
    assert "Since Sun 08 Nov 02:30, newest first:" in p.text
    assert f"Sat 14 Nov 09:30 · LG TV · Housemate noted: {evals.TIMER_MISS}" in p.text
    assert 'The owner opened this chat about LG TV: "it" and "this" mean LG TV.' in p.text
    assert p.used == ("the time", "the goal", "every device", "LG TV: its details",
                      "LG TV: 1 thing from the last 7 days",
                      "LG TV: 1 change in this week's plan")  # fmt: skip


def test_the_pack_keeps_only_the_newest_lines(house_):
    _, t = house_
    for h in range(context.LINES + 2):
        store.add_notice(t.base.app, site_id=1, at=evals.SUNDAY - evals.timedelta(hours=h + 1),
                         kind="note", agent="housemate", ref=f"audit:{h + 10}",
                         text=f"Note {h}.", mac=evals.TV[1])  # fmt: skip
    p = context.pack(t, ["LG TV"])
    assert "Note 0." in p.text and f"Note {context.LINES - 1}." in p.text
    assert f"Note {context.LINES}." not in p.text
    assert f"LG TV: {context.LINES} things from the last 7 days" in p.used


def test_the_pack_stays_under_its_cap(house_):
    _, t = house_
    long = house.Card("media", "living room", "LG TV", "x" * 3000)
    store.save_card(t.base.app, site_id=1, mac=evals.TV[1], card=long, now=evals.SUNDAY)
    p = context.pack(t, ["LG TV", "PeoTV box"])
    assert len(p.text) <= context.PACK_MAX
    assert "About PeoTV box:" in p.text  # a long card does not push the other device out


def test_the_pack_has_the_focus_devices_open_changes_in_this_weeks_plan(house_):
    """FM-16: asked why the plan would switch the PeoTV box off earlier, the Assistant said
    it had proposed no such thing. The plan was only behind a tool it did not call."""
    _, t = house_
    p = context.pack(t, ["LG TV"])
    assert ("\nIn this week's plan, item 2: Off at 01:00, every day to Off at 23:30, every day."
            " It idles late. Saves about 0.06 kWh. In use in the new off time on 3 of 14 days."
            " Only to talk over.\n") in p.text  # fmt: skip
    assert "item 1:" not in p.text  # another device's
    assert "LG TV: 1 change in this week's plan" in p.used
    box = context.pack(t, ["PeoTV box"]).text
    assert "item 1: On at 06:00, every day to On at 09:30, every day." in box
    assert "Ready for the owner's Do it." in box
    assert (
        f"item 3: {evals.planner_agent.ACTION}. It idles." in context.pack(t, ["3D printer"]).text
    )


def test_a_decided_change_leaves_the_pack(house_):
    _, t = house_
    store.decide_item(t.base.app, item_id=2, status="not_now", now=evals.SUNDAY)
    p = context.pack(t, ["LG TV"])
    assert "In this week's plan" not in p.text and not any("change" in u for u in p.used)


def test_a_long_history_never_pushes_the_plan_out_of_the_pack(house_):
    _, t = house_
    for h in range(context.LINES):
        store.add_notice(t.base.app, site_id=1, at=evals.SUNDAY - timedelta(hours=h + 1),
                         kind="note", agent="housemate", ref=f"audit:{h + 10}",
                         text="n" * 600, mac=evals.TV[1])  # fmt: skip
    assert "In this week's plan, item 2:" in context.pack(t, ["LG TV"]).text
