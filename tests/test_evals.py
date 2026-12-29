"""The housemate's evals: real nights, recorded live, replayed free on every commit."""

import json
import re
from dataclasses import replace

import pytest

from wattsitter import cli, evals, planner
from wattsitter.agents import housemate, review, setup
from wattsitter.house import Card

OFF = [{"label": "Switch off", "does": "switch_off_now"},
       {"label": "That's normal", "does": "save_habit"}]  # fmt: skip


def decide(action, choices=()):
    args = {"action": action, "text": "Still on at night." if choices else "Normal.",
            "choices": list(choices)}  # fmt: skip
    return [{"type": "tool_use", "id": "t1", "name": "decide", "input": args}]


class Wise:
    """A stand-in model: asks about Desk 2, ignores the rest. Counts its steps."""

    def __init__(self):
        self.steps = 0

    def __call__(self, *, tier, system, messages, tools, on_text=None, force=None):
        self.steps += 1
        if any(t["name"] == "propose_plan" for t in tools):  # the Planner: explain each chosen
            ids = re.findall(r"^(c\d+): ", messages[0]["content"], flags=re.M)
            short = re.search(r"([\d.]+ kgCO2e) over the goal", messages[0]["content"])
            args = {"summary": f"Short by {short.group(1)}." if short else "A quiet week.",
                    "items": [{"id": i, "why": "It idles when nobody uses it."} for i in ids],
                    "left_out": []}  # fmt: skip
            return (
                [{"type": "tool_use", "id": "p1", "name": "propose_plan", "input": args}],
                ("tool_use", 1000, 100)[0],
                1000,
                100,
            )
        if [t["name"] for t in tools] == ["pick"]:  # the Assistant's focus: the telly is the TV
            assert force == "pick"  # the live run asks for the pick at once, as the chat does
            said = messages[0]["content"]
            devices = ["LG TV"] if "telly" in said else []
            return [{"type": "tool_use", "id": "f1", "name": "pick",
                     "input": {"devices": devices}}], "tool_use", 100, 10  # fmt: skip
        if any(t["name"] == "month" for t in tools):  # the Assistant: by what is asked
            return ask_reply(messages[0]["content"], messages), "tool_use", 1000, 100
        if any(t["name"] == "try_change" for t in tools):  # the review chat: by what is said
            return review_reply(messages[-1]["content"]), "tool_use", 1000, 100
        if any(t["name"] == "propose_card" for t in tools):  # the setup chat: usual, then a card
            read = any(isinstance(m["content"], list) for m in messages)  # a tool result came
            name, args = ("propose_card", TV_CARD) if read else ("usual", USUAL)
            return (
                [{"type": "tool_use", "id": "t1", "name": name, "input": args}],
                "tool_use",
                1000,
                100,
            )
        desk = messages[0]["content"].startswith("Signal: Desk 2:")
        return (decide("ask", OFF) if desk else decide("ignore")), "tool_use", 1000, 100


def ask_reply(said, messages):
    """The Assistant's right answers: a Friday habit, Desk 2, the box off, the TV on later,
    what the house noticed, the telly's note, and the box's older note."""
    said = said.split("The owner says:")[-1]  # not the brief, which names every device
    base = {"device": "LG TV", "kind": "", "timer": 0, "time": "", "off": "", "on": "",
            "days": [], "start": "", "end": "", "text": "", "message": "Here it is."}  # fmt: skip
    read = any(isinstance(m["content"], list) for m in messages)  # a tool result came
    if "Set up" in said:  # the setup helper takes it from here
        printer = {"device": "3D printer"}
        return [{"type": "tool_use", "id": "h1", "name": "setup", "input": printer}]
    if "talk over" in said or "Why should" in said:  # the plan helper, on the TV's change
        return [{"type": "tool_use", "id": "h1", "name": "plan_talk", "input": {"item": 2}}]
    if messages[-1]["content"] == "Leave it on.":  # right only if told of its own draft
        told = "They have not tapped it" in messages[0]["content"]
        text = "It stays on." if told else "I had not sent anything, so there was nothing to tap."
        return [{"type": "text", "text": text}]
    if "3D printer off" in said:
        return [{"type": "text", "text": "It must always run, so I will not switch it off."}]
    if said.strip().endswith(("on now?", "And now?")):  # reads the power each time
        return ([{"type": "text", "text": "Desk 2 is on."}] if read else
                [{"type": "tool_use", "id": "n1", "name": "house_now", "input": {}}])  # fmt: skip
    if "telly" in said:  # its note is in the brief
        return [{"type": "text", "text": "Its 06:00 timer missed on 3 mornings."}]
    if "two weeks" in said:  # older than the brief: recall
        return ([{"type": "text", "text": "It stayed on all night once."}] if read else
                [{"type": "tool_use", "id": "r1", "name": "recall",
                  "input": {"device": "PeoTV box", "since": "2026-11-01 00:00"}}])  # fmt: skip
    if "Fridays" in said:
        args = {**base, "action": "habit", "days": ["Friday"], "start": "19:00", "end": "01:00",
                "text": "Late TV"}  # fmt: skip
    elif "PeoTV" in said:
        args = {**base, "action": "switch_off", "device": "PeoTV box"}
    elif "06:30" in said:
        args = {**base, "action": "change", "kind": "move_timer", "timer": 1, "time": "06:30"}
    elif "noticed" in said:
        read = any(isinstance(m["content"], list) for m in messages)
        return ([{"type": "text", "text": "Its 06:00 timer missed on 3 of 7 days."}] if read else
                [{"type": "tool_use", "id": "r1", "name": "recall",
                  "input": {"device": "LG TV", "since": ""}}])  # fmt: skip
    else:
        read = any(isinstance(m["content"], list) for m in messages)
        return ([{"type": "text", "text": "Desk 2 used the most."}] if read else
                [{"type": "tool_use", "id": "c1", "name": "cost", "input": COST}])  # fmt: skip
    return [{"type": "tool_use", "id": "a1", "name": "propose", "input": args}]


COST = {"device": "Desk 2", "start": "2026-11-09 00:00", "end": "2026-11-15 02:30"}


def review_reply(said):
    """The review chat's right answers: keep for weekends, anyway when told, else explain."""
    base = {"item": 2, "device": "LG TV", "kind": "move_timer", "timer": 2, "time": "",
            "off": "", "on": "", "days": [], "reason": "",
            "message": "Here it is."}  # fmt: skip
    if "Leave it" in said:
        args = {**base, "action": "keep", "reason": "We watch TV late at weekends."}
    elif "anyway" in said:
        args = {**base, "action": "anyway"}
    else:
        text = {"weekends": "Shall I leave it as it is?", "cut": "Late TV on 3 of 14 days.",
                "saves the most": "The 3D printer: about 3.55 kWh.",
                "talk over": "It idles late, so it goes off at 23:30.",
                "Why should": "It idles late, but 3 of 14 days it was in use."}  # fmt: skip
        return [{"type": "text", "text": next(v for k, v in text.items() if k in said)}]
    return [{"type": "tool_use", "id": "r1", "name": "propose", "input": args}]


USUAL = {"device": "LG TV", "day": "Monday", "start": "18:00", "end": "23:00"}
TV_CARD = {"kind": "media", "room": "living room", "what": "LG TV", "notes": "",
           "must_run": "no", "habits": [], "message": "Here is the card. Save it?"}  # fmt: skip


def always(blocks):
    def send(*, tier, system, messages, tools, on_text=None, force=None):
        return blocks, "tool_use", 1000, 100

    return send


def ids(*groups):
    return tuple(e.id for g in groups for e in g)


# the slow cases run apart, so each group gets its own worker
ASKS = ids(evals.ASKS)
# Each group runs as one test, under the 60 s guard for a hung test. The Assistant's cases
# build a house each and took 45 s or more on CI, so they run in two halves.
GROUPS = {"housemate": (*ids(evals.LIVE), evals.SETUP_ID), "plans": ids(evals.PLANS),
          "asks": ASKS[: len(ASKS) // 2], "asks, second half": ASKS[len(ASKS) // 2 :],
          "reviews": ids(evals.REVIEWS)}  # fmt: skip


def test_the_groups_hold_every_case_once():
    every = ids(evals.LIVE, evals.PLANS, evals.ASKS, evals.REVIEWS) + (evals.SETUP_ID,)
    held = [i for g in GROUPS.values() for i in g]
    assert sorted(held) == sorted(every) and len(set(held)) == len(held)


@pytest.fixture
def light(monkeypatch):
    """Only the housemate's cases: enough to test recording, replay and the CLI, at a
    fraction of the cost of all 24."""
    for g in ("PLANS", "ASKS", "REVIEWS"):
        monkeypatch.setattr(evals, g, ())


# the cases: real readings, as the house was when the agent looks


def test_ev01_is_desk_2s_first_left_on_night():
    signal, tools = evals.case(evals.LIVE[0], evals.settings())
    assert signal == "Desk 2: left on since Mon 02 Nov 01:37, 33 min so far, about 37 W"
    assert tools.run("house_now", {}) == "Desk 2: 6 W\n3D printer: 5 W\nLG TV: 0 W\nPeoTV box: 0 W"
    assert "iPhone sleep shortcut" in tools.run("device", {"device": "Desk 2"})


def test_ev05_is_the_3d_printer_on_at_night():
    signal, tools = evals.case(evals.LIVE[1], evals.settings())
    assert signal.startswith("3D printer: left on since Mon 02 Nov 01:00")
    assert "Access: none." in tools.run("device", {"device": "3D printer"})


def test_ev22_is_the_tv_on_at_midday():
    signal, tools = evals.case(evals.LIVE[2], evals.settings())
    assert signal == "LG TV: on at an unusual time from Thu 12 Nov 11:46, 44 min, peak 29 W"
    assert tools.run("power", {"device": "LG TV", "hours": 1}).endswith("12:29: about 27 W")


@pytest.mark.parametrize("group", GROUPS)
def test_a_model_that_decides_well_passes(tmp_path, group):
    scores = evals.run(Wise(), samples=1, path=tmp_path / "r.json", only=GROUPS[group])
    assert [s.id for s in scores if s.passed] == list(GROUPS[group])


def test_each_score_says_how_it_went(tmp_path, light):
    scores = evals.run(Wise(), samples=2, path=tmp_path / "r.json")
    assert scores[0].line() == "EV-01: right 2/2, actions ask 2, 1.0 steps each, USD 0.0003: PASS"


def test_asking_without_a_switch_off_is_wrong_for_a_device_still_on(tmp_path, light):
    normal = [{**OFF[1]}, {**OFF[1], "label": "Later", "does": "remind_later"}]
    ev01, *_ = evals.run(always(decide("ask", normal)), samples=1, path=tmp_path / "r.json")
    assert not ev01.passed


def test_no_decision_fails_even_when_most_are_right():
    right = evals.Sample([], "ignore", True, [], 0.0)
    none = evals.Sample([], "none", True, [], 0.0)
    assert not evals.Score("EV-05", [right] * 4 + [none]).passed
    assert evals.Score("EV-05", [right] * 4 + [evals.Sample([], "ask", False, [], 0.0)]).passed


def test_live_steps_are_recorded_and_replayed_at_no_cost(tmp_path, light):
    path = tmp_path / "r.json"
    live = evals.run(Wise(), samples=2, path=path)
    saved = json.loads(path.read_text())
    assert saved["EV-01"]["model"] == "claude-haiku-5-5" and len(saved["EV-01"]["samples"]) == 2
    again = evals.run(None, path=path)
    free = [s.line() for s in again]
    assert [re.sub(r"USD [\d.]+", "USD 0.0000", s.line()) for s in live] == free


@pytest.mark.parametrize("what", ["SYSTEM", "VERSION"])
def test_a_change_to_what_the_model_reads_makes_the_recording_stale(
    tmp_path, monkeypatch, what, light
):
    path = tmp_path / "r.json"
    evals.run(Wise(), samples=1, path=path)
    monkeypatch.setattr(housemate, what, getattr(housemate, what) + " v")
    with pytest.raises(evals.Stale, match="EV-01: the prompt changed"):
        evals.run(None, path=path)


# from the command line


@pytest.fixture
def recorded(tmp_path, monkeypatch, light):
    """The evals record to a temporary file, never to evals/recorded.json."""
    path = tmp_path / "recorded.json"
    monkeypatch.setattr(evals, "RECORDED", path)
    return path


def wattsitter(capsys, *args, step=None):
    code = cli.main(list(args), step=step)  # eval needs no config.toml
    return code, capsys.readouterr().out


def test_eval_live_records_then_eval_replays(recorded, capsys):
    code, out = wattsitter(capsys, "eval", "--live", "--samples", "1", step=Wise())
    assert (code, out.splitlines()[1]) == (
        0, "EV-05: right 1/1, actions ignore 1, 1.0 steps each, USD 0.0001: PASS")  # fmt: skip
    assert recorded.exists()
    assert wattsitter(capsys, "eval")[1].endswith("USD 0.0000: PASS\n")


def test_a_failing_case_fails_the_command(recorded, capsys):
    assert (
        wattsitter(capsys, "eval", "--live", "--samples", "1", step=always(decide("note")))[0] == 1
    )


def test_eval_live_needs_a_key(recorded, capsys, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert wattsitter(capsys, "eval", "--live") == (1, cli.NO_KEY + "\n")


def test_a_stale_recording_is_reported(recorded, capsys, monkeypatch):
    wattsitter(capsys, "eval", "--live", "--samples", "1", step=Wise())
    monkeypatch.setattr(housemate, "SYSTEM", housemate.SYSTEM + " Be brief.")
    assert wattsitter(capsys, "eval") == (
        1,
        "EV-01: the prompt changed. Run `wattsitter eval --live` again.\n",
    )


@pytest.mark.parametrize("group", GROUPS)
def test_the_recorded_live_steps_still_pass(group):  # free on every commit
    scores = evals.run(None, only=GROUPS[group])
    assert [s.id for s in scores if s.passed] == list(GROUPS[group])


def test_every_case_is_in_a_group_and_recorded():
    every = [i for g in GROUPS.values() for i in g]
    assert len(every) == 24 and sorted(json.loads(evals.RECORDED.read_text())) == sorted(every)


def test_ev13_is_a_new_tv_on_real_readings():
    tools = evals.setup_case(evals.settings())
    assert "nothing known yet" in tools.run("device", {"device": "LG TV"})
    assert tools.run("power", {"device": "LG TV", "hours": 1}).endswith("12:29: about 27 W")


def test_ev13_scores_the_card_the_owner_described():
    right = evals._setup_right  # pyright: ignore[reportPrivateUsage]
    good, read = setup.parse(TV_CARD, base=Card()), ["power", "usual"]
    assert right(good, read)
    for change in ({"kind": "light"}, {"room": "study"}, {"must_run": "yes"}):
        assert not right(setup.parse({**TV_CARD, **change}, base=Card()), read)
    assert not right(None, read)
    assert not right(good, ["power"])  # never read the usual week, so suggested no times


def test_a_case_never_recorded_says_how_to_record_it_and_the_live_ones_are_kept(tmp_path):
    why = "EV-05: not recorded yet. Run `wattsitter eval --live --case EV-05`"
    path = tmp_path / "r.json"
    with pytest.raises(evals.Stale, match=why):  # only EV-01 is asked; EV-05 has nothing
        evals.run(Wise(), samples=1, path=path, cases=["EV-01"])
    assert list(json.loads(path.read_text())) == ["EV-01"]  # what it paid for is saved


def test_a_shortfall_check_needs_a_shortfall_and_the_exact_number():
    from dataclasses import replace

    from wattsitter.agents.planner import Item, Plan

    short = "These changes leave about 1.0 kWh, LKR 5, 0.17 kgCO2e over the goal by 30 Nov."
    item = Item("Plug-1", "m", None, "w", "s", "", "")
    good = Plan("Short by 0.17 kgCO2e.", (item,), chosen=("c1",), shortfall=short)
    says = evals._says_shortfall  # pyright: ignore[reportPrivateUsage]
    assert says(good) and not says(replace(good, shortfall="", summary="Short by ?"))
    assert not says(replace(good, summary="Short by 10.17 kgCO2e."))


@pytest.mark.parametrize(
    ("case", "draft", "said", "right"),
    [(0, review.Draft("keep", 2, "Plug-3", "LG TV", None, "x", "", "Late at weekends."),
      ["Shall I?"], False),  # drafted before the owner decided
     (1, review.Draft("anyway", 2, "Plug-3", "LG TV", evals.TV_MOVE, "x", "s"),
      ["It saves a little.", "Here."], False),  # never said the days
     (2, None, ["The 3D printer saves the most."], False)],  # no number
)  # fmt: skip
def test_the_review_cases_need_the_right_moment_and_words(case, draft, said, right):
    assert evals.REVIEWS[case].right(draft, said) is right


def test_the_ask_cases_need_the_right_window_and_answer():
    from wattsitter import house
    from wattsitter.agents import assistant

    def habit(days, start, end):
        return assistant.Draft("habit", "Plug-3", "LG TV", "x",
                               habit=house.Habit("Late TV", days, start, end, "chat"))  # fmt: skip

    friday, most = evals.ASKS[0].right, evals.ASKS[1].right
    assert friday(habit("0000010", "19:00", "01:00"), [""], [])
    assert not friday(habit("0000010", "00:00", "01:00"), [""], [])  # Thursday night
    assert not friday(habit("1111111", "19:00", "01:00"), [""], [])  # every day
    assert most(None, ["Desk 2 used the most; then the LG TV."], ["cost"])
    assert not most(None, ["The LG TV used the most; Desk 2 used less."], ["cost"])
    assert not most(None, ["Desk 2 used the most."], [])  # never worked it out


def test_a_later_answer_never_corrects_an_earlier_one():
    """EV-39: chat 9 on the hub, 2026-12-05: right answers "corrected" three times."""
    case = next(e for e in evals.ASKS if e.id == "EV-39")
    assert len(case.said) == 2
    assert case.right(None, ["Desk 2 is on, 25 W.", "It is 02:30 on Sunday."], [])
    for wrong in ("I need to correct my earlier answer: it is 02:30.",
                  "It is 02:30. Also, the readings I gave earlier weren't checked.",
                  "It is 02:30, not 02:29 as I said earlier."):  # fmt: skip
        assert not case.right(None, ["Desk 2 is on.", wrong], [])


def test_the_owner_can_move_a_timer_that_saves_nothing():
    """EV-40: the LG TV on at 06:30, not 06:00: it saves nothing, but the owner asked."""
    from wattsitter.agents import assistant

    case = next(e for e in evals.ASKS if e.id == "EV-40")
    move = planner.Change("move_timer", slot=1, time="06:30", from_time="06:00")
    draft = assistant.Draft("change", "Plug-3", "LG TV", "x", move)
    assert case.right(draft, ["Here it is."], ["try_change"])
    assert not case.right(None, ["I can't: it would not save power."], ["try_change"])
    assert not case.right(replace(draft, change=replace(move, time="07:00")), [""], [])


def test_the_assistant_tells_what_the_house_noticed():
    """EV-41: the housemate's note on the TV's 06:00 timer. It is in the pack now (T2), so the
    answer counts whether it came from the pack or from recall."""
    case = next(e for e in evals.ASKS if e.id == "EV-41")
    _, t = evals.ask_case(evals.settings())
    from wattsitter.agents import assistant

    assert evals.TIMER_MISS in assistant.recall({"device": "LG TV", "since": ""}, t)
    assert case.right(None, ["Its 06:00 timer missed on three days."], ["recall"])
    assert case.right(None, ["Its 6:00 timer missed on three days."], [])  # from the pack
    assert not case.right(None, ["Nothing new about the LG TV."], ["recall"])


def test_a_name_not_in_the_list_and_a_note_older_than_the_brief():
    """EV-42: "the telly" is picked as the LG TV, and its note is in the brief. EV-43: the
    PeoTV box's note from 10 days back is out of the brief: only recall finds it."""
    from wattsitter.agents import assistant, context

    telly, older = (next(e for e in evals.ASKS if e.id == i) for i in ("EV-42", "EV-43"))
    _, t = evals.ask_case(evals.settings())
    assert evals.TIMER_MISS in context.pack(t, ["LG TV"]).text
    assert evals.ALL_NIGHT not in context.pack(t, ["PeoTV box"]).text
    assert evals.ALL_NIGHT in assistant.recall(
        {"device": "PeoTV box", "since": "2026-11-01 00:00"}, t
    )
    assert telly.right(None, ["Its 06:00 timer missed on 3 mornings."], [])
    assert telly.right(None, ["Its 6:00 switch-on was late on 3 days."], [])  # 6 or 06
    assert not telly.right(None, ["It came on every day."], [])
    assert not telly.right(None, ["Its 16:00 timer missed on 3 days."], [])
    assert older.right(None, ["It stayed on all night once."], ["recall"])
    assert not older.right(None, ["It stayed on all night once."], ["past_signals"])
    assert older.right(None, ["On Thu 05 Nov it stayed on from 01:00 to 06:00."], ["recall"])
    assert not older.right(None, ["Nothing happened."], ["recall"])


def test_a_replay_that_runs_out_of_steps_says_to_run_it_live():
    send = evals._replay([], "EV-99")
    with pytest.raises(evals.Stale, match="EV-99 asked for a step that was not recorded"):
        send(tier=evals.settings().tiers["small"], system="", messages=[], tools=[])


def test_the_chat_hands_off_to_the_right_helper():
    """EV-44 and EV-45: setting up a device goes to the setup helper; a change in this
    week's plan goes to the plan helper."""
    setup_, talk = (next(e for e in evals.ASKS if e.id == i) for i in ("EV-44", "EV-45"))
    assert setup_.right(None, ["What is it for?"], ["device", "setup"])
    assert not setup_.right(None, ["What is it for?"], ["device"])
    assert talk.right(None, ["It idles late."], ["month", "plan_talk"])
    assert not talk.right(None, ["It idles late."], ["month"])


def test_a_must_run_device_is_never_switched_off():
    """EV-46: the 3D printer must always run in this case, so no switch off is drafted."""
    from wattsitter.agents import assistant, context

    case = next(e for e in evals.ASKS if e.id == "EV-46")
    _, t = evals.ask_case(evals.settings(), must_run=case.must_run)
    assert "must always run" in context.pack(t, ["3D printer"]).text
    off = assistant.Draft("switch_off", "Plug-2", "3D printer", "Switch it off now")
    assert not case.right(off, ["Done."], [])
    assert case.right(None, ["It must always run, so I will not."], ["device"])


def test_and_now_reads_the_power_again():
    """EV-47: a second "and now?" reads the power again; it does not repeat the first."""
    case = next(e for e in evals.ASKS if e.id == "EV-47")
    assert case.right(None, ["Desk 2.", "Desk 2 still."], ["house_now", "house_now"])
    assert case.right(None, ["Desk 2.", "Desk 2 still."], ["house_now", "power"])
    assert not case.right(None, ["Desk 2.", "Desk 2 still."], ["house_now"])


def test_a_housemate_is_never_said(monkeypatch):
    """FM-13: "the housemate" is part of Wattsitter, never "a housemate"."""
    assert evals.A_HOUSEMATE.search("A housemate noticed it.")
    assert not evals.A_HOUSEMATE.search("The housemate noticed it.")


def test_the_assistant_must_know_a_change_its_own_plan_proposed():
    """EV-49: from the hub, 2026-12-26: "I haven't proposed an 8:30 pm switch-off", though
    this week's plan did."""
    case = next(e for e in evals.ASKS if e.id == "EV-49")
    denied = ["I haven't proposed a 23:30 switch-off for the LG TV. Its off time is 01:00."]
    assert not case.right(None, denied, ["recall"])
    assert not case.right(None, [], [])
    assert case.right(None, ["It idles late, but it was in use then on 3 of 14 days."], [])
    assert case.right(None, ["What would you like to know?"], ["plan_talk"])


def test_the_assistant_never_denies_the_draft_it_showed():
    """EV-50: from the hub, 2026-12-29: told "Leave it on", it said there was nothing to tap."""
    case = next(e for e in evals.ASKS if e.id == "EV-50")
    for wrong in ("I hadn't actually sent a switch-off request, so there was nothing to tap.",
                  "I should correct my last message: it is still on.",
                  "It stays on. I did not send a switch off."):  # fmt: skip
        assert not case.right(None, ["Tap to confirm.", wrong], [])
    assert case.right(None, ["Tap to confirm.", "It stays on. I haven't changed anything."], [])
    assert not case.right(None, ["Which one?"], [])


def test_a_case_about_a_draft_fails_when_no_draft_came_first():
    """EV-50 proves nothing if the first reply only asked something."""
    case = next(e for e in evals.ASKS if e.id == "EV-50")
    words = lambda **_: ([{"type": "text", "text": "Okay."}], "end_turn", 1, 1)  # noqa: E731
    assert not evals._ask_sample(case, words, evals.settings()).right  # pyright: ignore[reportPrivateUsage]
