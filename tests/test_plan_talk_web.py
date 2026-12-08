"""Plan talk now lives in the Timeline chat (ADR-014): the Plan page's Talk buttons post
there, old /plan/talk links open it, and a kept reason reaches next week's plan."""

import pytest

from tests.test_app import KEY, NOW
from wattsitter import app as web
from wattsitter import notify, planner, store
from wattsitter.agents import planner as planner_agent


def tok(scope):
    return notify.token(KEY, "review", scope)


MOVE = planner.Change("move_timer", slot=2, time="07:30", from_time="06:00")


def test_each_plan_item_talks_in_the_timeline_chat(home):
    c, _, _, _ = home
    page = c.get("/plan").text
    assert page.count('action="/ask/talk"') == 3 and 'href="/plan/talk/' not in page
    assert 'value="Talk over the Desk 2 change."' in page and "Talk about the plan" not in page


def test_week_notes_carry_the_reason_to_the_next_plan(home):
    _, db, _, _ = home
    store.decide_item(db, item_id=1, status="not_now", now=NOW, reason="I wake at 6.")
    from wattsitter import config

    cfg = web.app.dependency_overrides[web.settings]()
    from wattsitter.agents.tools import Tools

    t = planner_agent.PlanTools(Tools(db, None, cfg, 1, NOW), NOW)  # pyright: ignore[reportArgumentType]
    assert f"Not now: Desk 2: {MOVE.to_json()} (you said: I wake at 6.)" in t.week_notes()
    assert config.device(cfg, "Plug-1").name == "Desk 2"


@pytest.mark.parametrize("scope", ["3", "all", "9"])
def test_an_old_plan_talk_link_opens_the_timeline_chat(home, scope):
    """Plan talk is in the Timeline chat now: a saved link or an old Logs link still works."""
    c, db, _, _ = home
    r = c.get(f"/plan/talk/{scope}", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/timeline#chat")
    assert db.execute("SELECT count(*) FROM chats").fetchone()[0] == 0  # none opened
    for act in ("say", "act", "drop", "restart"):  # the old page's own forms are gone
        assert c.post(f"/plan/talk/{scope}/{act}", data={"tok": tok(scope)}).status_code == 404
