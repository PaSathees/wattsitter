"""Hand-offs (T3, ADR-014): Wattsitter, the front agent, gives a message to the setup agent
or plan talk, and its reply is the answer; plan again makes a new plan now; and a change can
go on the plan. Each runs under the front's run id: one cap bounds the whole answer."""

from dataclasses import replace
from datetime import timedelta

import pytest

from tests.test_review import Script, say, use
from wattsitter import evals, planner, store
from wattsitter.agents import assistant, review, setup
from wattsitter.agents import planner as planner_agent
from wattsitter.config import Budget
from wattsitter.llm import Llm, OverBudget


@pytest.fixture
def house_():
    """The review house: a plan of three items, the LG TV's (item 2) open."""
    return evals.review_case(evals.settings())


def ask(house_, script, said="Hi", budget: Budget | None = None):
    cfg, t = house_
    brain = Llm(t.base.app, 1, cfg.tz, cfg.tiers, budget or cfg.budget, script,
                clock=lambda: evals.SUNDAY)  # fmt: skip
    talk = [("agent", assistant.GREETING), ("owner", said)]
    return assistant.reply(talk, tools=t, llm=brain, run_id="ask:test")


CARD = {"kind": "media", "room": "living room", "what": "LG TV", "notes": "", "must_run": "no",
        "habits": [], "message": "Here is its card. Save it?"}  # fmt: skip


def runs(house_):
    return {r for (r,) in house_[1].base.app.execute("SELECT DISTINCT run_id FROM llm_calls")}


def test_setup_answers_for_the_front_under_its_run(house_):
    script = Script([use("setup", {"device": "LG TV"})], [use("propose_card", CARD, 2)])
    r = ask(house_, script, "It's the living room TV")
    assert r.text == "Here is its card. Save it?" and r.tools == ("setup",)
    assert isinstance(r.draft, assistant.Handed) and r.draft.by == "setup"
    assert (r.draft.plug, r.draft.device, r.draft.draft.card.room) == (
        evals.TV[0], "LG TV", "living room")  # fmt: skip
    assert "propose_card" in script.seen[1]["tools"]  # the setup agent's own tools
    assert "The owner says: It's the living room TV" in script.seen[1]["messages"][0]["content"]
    assert runs(house_) == {"ask:test"}  # one run: one cap
    back = assistant.handed(r.draft.to_json(), setup.house.Card())
    assert back == r.draft


def test_a_hand_off_to_a_device_not_in_the_home_goes_back_to_the_model(house_):
    script = Script([use("setup", {"device": "Fridge"})], say("There is no fridge here."))
    r = ask(house_, script)
    assert r.text == "There is no fridge here." and r.draft is None
    out = script.seen[1]["messages"][-1]["content"][0]
    assert out["is_error"] and "no device named 'Fridge'" in out["content"]


def test_plan_talk_gets_the_item_and_the_plans_cap(house_):
    """A cap the front's next step would hit: plan talk runs under plan_usd, setup does not."""
    tight = Budget(month_usd=3.0, run_usd=0.0001, plan_usd=0.25)
    keep = {"action": "keep", "item": 2, **{k: v for k, v in review_args().items()},
            "reason": "We watch late.", "message": "Keep it as it is?"}  # fmt: skip
    script = Script([use("plan_talk", {"item": 2})], [use("propose", keep, 2)])
    r = ask(house_, script, "Leave the TV, we watch late", budget=tight)
    assert r.tools == ("plan_talk",) and r.draft.by == "review"
    assert (r.draft.plan_id, r.draft.item_id, r.draft.draft.reason) == (1, 2, "We watch late.")
    assert script.seen[1]["tier"] == "claude-haiku-5-5"  # one item: the small model
    assert "Let's talk over LG TV" in script.seen[1]["messages"][0]["content"]
    with pytest.raises(OverBudget):  # setup keeps the front's cap
        ask(house_, Script([use("setup", {"device": "LG TV"})], [use("propose_card", CARD, 2)]),
            budget=tight)  # fmt: skip


def review_args():
    return {"device": "LG TV", "kind": "move_timer", "timer": 0, "time": "", "off": "", "on": "",
            "days": []}  # fmt: skip


def test_plan_talk_for_the_whole_plan_and_its_wrong_inputs(house_):
    whole = Script([use("plan_talk", {"item": 0})], say("Three changes."))
    assert ask(house_, whole).text == "Three changes."
    assert whole.seen[1]["tier"] == "claude-sonnet-5-5"  # the whole plan: the mid model
    shut = Script([use("plan_talk", {"item": 99})], say("No such item."))
    ask(house_, shut)
    assert "item 99 is not an open item" in shut.seen[1]["messages"][-1]["content"][0]["content"]
    house_[1].base.app.execute("DELETE FROM plan_items")
    house_[1].base.app.execute("DELETE FROM plans")
    none = Script([use("plan_talk", {"item": 0})], say("No plan yet."))
    ask(house_, none)
    assert "there is no plan yet" in none.seen[1]["messages"][-1]["content"][0]["content"]


def test_plan_again_saves_a_new_plan_beside_the_weeks_first(house_, monkeypatch):
    item = planner_agent.Item(evals.BOX[0], evals.BOX[1], evals.BOX_MOVE, "Later start.",
                              "Saves about 0.08 kWh.", "On at 06:00", "On at 09:30", wh=80,
                              draws="about 2 W")  # fmt: skip
    made = planner_agent.Plan("One change.", (item,), ("options",))
    monkeypatch.setattr(planner_agent, "plan", lambda *_a, **_k: made)
    r = ask(house_, Script([use("plan_again", {})]), "Plan again now")
    assert r.text == "This week's plan again: 1 change. One change." and r.draft is None
    app = house_[1].base.app
    latest = store.latest_plan(app, site_id=1)
    assert latest is not None and latest[1] == "2026-11-09 02:30"  # after the first one
    assert [i.status for i in store.plan_items(app, plan_id=1)] == ["expired"] * 3
    notes = [n for n in store.notices(app, site_id=1, now=evals.SUNDAY,
                                      since=evals.SUNDAY - timedelta(minutes=1))]  # fmt: skip
    assert notes[-1].title == "This week's plan again: 1 change" and notes[-1].kind == "plan"
    monkeypatch.setattr(planner_agent, "plan", lambda *_a, **_k: replace(made, done=False))
    assert ask(house_, Script([use("plan_again", {})])).text.startswith("I could not finish")


def test_add_puts_a_change_on_the_plan_as_a_draft(house_):
    add = {"action": "add", "device": "PeoTV box", "kind": "move_timer", "timer": 1,
           "time": "09:30", "off": "", "on": "", "days": [], "start": "", "end": "", "text": "",
           "message": "Add it to the plan?"}  # fmt: skip
    r = ask(house_, Script([use("propose", add)]), "Add a later start to the plan")
    d = r.draft
    assert (d.action, d.device, d.was, d.becomes) == ("add", "PeoTV box", "On at 06:00, every day",
                                                      "On at 09:30, every day")  # fmt: skip
    assert d.wh is not None and d.draws and d.what == f"{d.was}\u00a0→ {d.becomes}"
    assert assistant.Draft.from_json(d.to_json()) == d
    app = house_[1].base.app
    app.execute("DELETE FROM plan_items")
    app.execute("DELETE FROM plans")
    with pytest.raises(ValueError, match="there is no plan yet"):
        assistant.parse(add, house_[1])


def test_the_front_names_its_helpers_and_the_plans_items():
    names = [t["name"] for t in assistant.TOOLS]
    assert {"setup", "plan_talk", "plan_again"} <= set(names) and names[-1] == "propose"
    assert "add" in assistant.ACTIONS and 'never "a housemate"' in assistant.SYSTEM
    assert planner.Change  # the changes plan talk and add send are the Planner's


def test_a_second_plan_in_a_week_sorts_after_the_first():
    assert "2026-11-09 02:30" > "2026-11-09"
    assert review.Scope(1, None).tier == "mid"


def test_a_repeated_recall_in_one_reply_is_not_run_again(house_):
    """Lesson 2: recall gives the same answer to the same input, so a repeat is told so;
    try_change stays free to repeat (new numbers each try)."""
    again = {"device": "LG TV", "since": ""}
    script = Script([use("recall", again)], [use("recall", again, 2)], say("Nothing new."))
    ask(house_, script)
    out = script.seen[2]["messages"][-1]["content"][0]["content"]
    assert out == "You have this already in this reply. Use that result."
