"""The Timeline chat's taps on a helper's draft (T3): Save the setup card, keep a plan item
as it is, add a change to the plan, or drop the card. Each does what its own chat did."""

from tests.test_app import KEY, NOW
from wattsitter import house, notify, planner, store
from wattsitter.agents import assistant, review, setup

TOK = notify.token(KEY, "ask")


def with_draft(c, db, draft):
    c.get("/timeline")  # opens the chat, greeted
    store.set_draft(db, chat_id=1, draft=draft.to_json())


def tap(c, what="act"):
    return " ".join(c.post(f"/ask/{what}", data={"tok": TOK}).text.split())


def test_a_setup_card_from_the_timeline_is_saved_as_in_its_own_chat(home):
    c, db, _, _ = home
    card = house.Card("computer", "study", "Monitor and speakers")
    with_draft(c, db, assistant.Handed("setup", "Plug-1", setup.Draft(card, ()), device="Desk 2"))
    page = c.get("/timeline").text
    assert "Card for Desk 2" in page and 'hx-post="/ask/act"' in page and "Save card" in page
    assert "Saved the card for Desk 2." in tap(c)
    assert store.load_card(db, mac="AA").room == "study"
    assert store.chat(db, chat_id=1).draft is None  # pyright: ignore[reportOptionalMemberAccess]


def test_keep_it_as_it_is_from_the_timeline_closes_the_item(home):
    c, db, _, _ = home
    d = review.Draft("keep", 1, "Plug-1", "Desk 2", None, "On at 06:00 to On at 07:00", "",
                     "I start early.")  # fmt: skip
    with_draft(c, db, assistant.Handed("review", "", d, 1, 1))
    page = " ".join(c.get("/timeline").text.split())
    assert "Keep it as it is" in page and 'hx-post="/ask/drop"' in page
    assert "Kept as it is. Your reason goes into next week&#x27;s plan." in tap(c)
    item = store.plan_item(db, site_id=1, item_id=1)
    assert item is not None and item.status == "not_now"
    assert store.reasons(db, mac="AA", since=NOW) == [(item.change, "I start early.")]


MOVE = planner.Change("move_timer", slot=2, time="07:30", from_time="06:00")


def test_use_this_does_the_change_and_keeps_what_was_done(home):
    c, db, _, plug = home
    d = review.Draft("change", 1, "Plug-1", "Desk 2", MOVE, "On at 06:00 to On at 07:30",
                     "Saves about 0.1 kWh.", wh=400, after="On at 07:30")  # fmt: skip
    with_draft(c, db, assistant.Handed("review", "", d, 1, 1))
    page = c.get("/timeline").text
    assert "On at 06:00 to On at 07:30" in page and "<span>Use this</span>" in page
    assert "<span>Keep the old one</span>" in page and plug.timers[2]["Time"] == "06:00"
    assert "Done: Desk 2&#x27;s timer 2 now runs at 07:30 (was 06:00)." in tap(c)
    assert plug.timers[2]["Time"] == "07:30"
    item = store.plan_item(db, site_id=1, item_id=1)
    assert item is not None and item.status == "done"
    assert (item.wh, item.becomes, item.draws) == (400, "On at 07:30", "")  # what was done
    ((wid, *_),) = store.timer_undoable(db, site_id=1, since=NOW)
    c.post(f"/plan/undo/{wid}", data={"tok": notify.token(KEY, "plan_undo", wid)})
    assert store.plan_item(db, site_id=1, item_id=1).status == "open"  # pyright: ignore[reportOptionalMemberAccess]


def test_use_this_anyway_shows_its_warning(home):
    c, db, _, _ = home
    add = planner.Change("add_pair", off="23:00", on="07:00", days="every_day")
    d = review.Draft("anyway", 3, "Plug-1", "Desk 2", add, "No timer to Off at 23:00",
                     "Saves about 0.4 kWh.")  # fmt: skip
    with_draft(c, db, assistant.Handed("review", "", d, 1, 3))
    page = c.get("/timeline").text
    assert "<span>Use this anyway</span>" in page and "would have got in the way" in page
    assert "now switches off at 23:00" in tap(c)


def test_a_closed_item_or_a_gone_plug_changes_nothing(home):
    c, db, _, plug = home
    d = review.Draft("change", 1, "Plug-1", "Desk 2", MOVE, "x", "")
    with_draft(c, db, assistant.Handed("review", "", d, 1, 1))
    store.decide_item(db, item_id=1, status="not_now", now=NOW)
    assert "Nothing changed: that item is closed already." in tap(c)
    gone = review.Draft("anyway", 3, "Plug-99", "Desk 2", MOVE, "x", "")
    store.set_draft(db, chat_id=1, draft=assistant.Handed("review", "", gone, 1, 3).to_json())
    assert "Not sent: that plug is not in config.toml" in tap(c)
    assert plug.timers[2]["Time"] == "06:00"


def test_add_to_the_plan_puts_the_change_on_this_weeks_plan(home):
    c, db, _, _ = home
    change = planner.Change("move_timer", slot=2, time="07:00", from_time="06:00")
    d = assistant.Draft("add", "Plug-1", "Desk 2", "On at 06:00 to On at 07:00", change,
                        "Saves about 0.05 kWh.", 0, wh=50, was="On at 06:00",
                        becomes="On at 07:00", draws="about 2 W")  # fmt: skip
    with_draft(c, db, d)
    assert "Add to the plan" in c.get("/timeline").text
    assert "Added to this week&#x27;s plan: Desk 2" in tap(c)
    added = store.plan_items(db, plan_id=1)[-1]
    assert (added.status, added.becomes, added.wh, added.why) == (
        "open", "On at 07:00", 50, "You added it in a chat.")  # fmt: skip


def test_drop_closes_the_card_and_changes_nothing(home):
    c, db, _, _ = home
    d = review.Draft("keep", 1, "Plug-1", "Desk 2", None, "x", "", "Later.")
    with_draft(c, db, assistant.Handed("review", "", d, 1, 1))
    assert "Nothing changed." in tap(c, "drop")
    assert store.plan_item(db, site_id=1, item_id=1).status == "open"  # pyright: ignore[reportOptionalMemberAccess]
    assert c.post("/ask/drop", data={"tok": TOK}).status_code == 409  # no card now


def test_an_old_draft_the_page_cannot_read_is_dropped(home):
    c, db, _, _ = home
    c.get("/timeline")
    store.set_draft(db, chat_id=1, draft={"by": "setup"})  # from an older version
    assert c.get("/timeline").status_code == 200
    assert c.post("/ask/act", data={"tok": TOK}).status_code == 409
    assert store.chat(db, chat_id=1).draft is None  # pyright: ignore[reportOptionalMemberAccess]


def test_add_says_so_when_the_plan_or_the_device_is_gone(home):
    c, db, _, _ = home
    change = planner.Change("move_timer", slot=2, time="07:00", from_time="06:00")
    d = assistant.Draft("add", "Plug-1", "Desk 2", "x", change, "", 0)
    with_draft(c, db, d)
    with db:
        db.execute("DELETE FROM plan_items")
        db.execute("DELETE FROM plans")
    assert "Not added: there is no plan" in tap(c)
