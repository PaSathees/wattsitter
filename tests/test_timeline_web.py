"""The Timeline page (T1, ADR-014): what every agent did and what the owner did, newest
last, by day. Built from rows the hub keeps already; read only for now."""

from datetime import timedelta

from tests.test_app import NOW
from wattsitter import store

DAY = timedelta(days=1)


def note(db, text, at, ref="event:1", action="note"):
    store.add_audit(db, site_id=1, at=at, actor="agent", action=action, ref=ref,
                    detail={"text": text})  # fmt: skip


def page(c, url="/timeline"):
    return " ".join(c.get(url).text.split())


def test_days_have_dividers_and_the_newest_is_last(client):
    c, db, _ = client
    note(db, "From yesterday.", NOW - DAY)
    got = page(c)
    assert got.index("Yesterday, Sun 1 Nov") < got.index("From yesterday.")
    assert got.index("From yesterday.") < got.index("Today, Mon 2 Nov")
    assert got.index("Desk 1 ran &lt;late&gt;.") < got.index("Desk 2 is still on.")  # escaped
    assert got.rindex('id="newest"') > got.index("Desk 2 is still on.")


def test_quiet_notes_fold_into_one_line_a_day(client):
    c, db, _ = client
    note(db, "Fridge drew more.", NOW - timedelta(hours=3), action="ignore")
    note(db, "Router steady.", NOW - timedelta(hours=1), action="ignore")
    got = page(c)
    assert got.count('<details class="tl-quiet">') == 1 and "2 quiet notes" in got
    assert "Fridge drew more." in got and 'href="/activity/runs/event:1"' in got


def test_a_chat_is_one_group_with_its_log(client):
    c, db, _ = client
    chat = store.open_assistant(db, site_id=1, now=NOW - timedelta(minutes=9))
    store.add_turn(db, chat_id=chat, site_id=1, role="owner", text="What is on?",
                   now=NOW - timedelta(minutes=8))  # fmt: skip
    store.add_turn(db, chat_id=chat, site_id=1, role="agent", text="**Desk 2**, 25 W.",
                   now=NOW - timedelta(minutes=7))  # fmt: skip
    got = page(c)
    group = got[got.index('<section class="tl-chat"') :]
    group = group[: group.index("</section>")]
    assert "What is on?" in group and "<strong>Desk 2</strong>, 25 W." in group
    assert f'href="/activity/chats/{chat}"' in group and "Wattsitter" in group


def test_each_post_opens_its_log_or_its_page(client):
    c, db, _ = client
    store.add_notice(db, site_id=1, at=NOW - timedelta(hours=1), kind="plan", agent="planner",
                     ref="plan:1", text="Three changes.", link="/plan")  # fmt: skip
    got = page(c)
    assert 'href="/plan">Open the plan' in got
    assert 'href="/ask/why/1"' in got  # the question: why it asked
    assert 'href="/activity/runs/event:1"' in got  # the housemate's note: its run


def test_the_filter_shows_one_agents_posts(client):
    c, db, _ = client
    store.add_notice(db, site_id=1, at=NOW - timedelta(hours=1), kind="plan", agent="planner",
                     ref="plan:1", text="Three changes.", link="/plan")  # fmt: skip
    mine = page(c, "/timeline?who=housemate")
    assert "Desk 1 ran" in mine and "Three changes." not in mine
    assert 'href="/timeline?who=housemate" aria-current="true"' in mine
    plans = page(c, "/timeline?who=planner")
    assert "Three changes." in plans and "Desk 1 ran" not in plans
    every = page(c, "/timeline?who=nobody")
    assert "Three changes." in every and "Desk 1 ran" in every


def test_a_plug_not_set_up_asks_to_be_set_up(client):
    c, _, _ = client
    assert 'href="/setup/Plug-1">Set it up' in page(c)
    assert "/setup/Plug-1" not in page(c, "/timeline?who=housemate")


def test_earlier_loads_a_week_more_and_no_more_than_eight(client):
    c, db, _ = client
    note(db, "Ten days back.", NOW - 10 * DAY)
    assert "Ten days back." not in page(c)
    assert 'href="/timeline?days=14">Earlier' in page(c)
    assert "Ten days back." in page(c, "/timeline?days=14")
    assert 'href="/timeline?days=56' not in page(c, "/timeline?days=999")  # 56 is the most
    assert "Ten days back." not in page(c, "/timeline?days=0")


def test_home_links_to_the_timeline(client):
    c, _, _ = client
    assert 'href="/timeline"' in c.get("/").text
