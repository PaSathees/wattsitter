"""The Timeline page (T1, ADR-014): what every agent did and what the owner did, newest
last, by day. Built from rows the hub keeps already. One message box at the foot asks
Wattsitter (T2), and that chat shows there, under the feed."""

from dataclasses import replace
from datetime import timedelta

from tests.test_app import KEY, NOW
from tests.test_home import STATUS, cfg_of
from wattsitter import app as web
from wattsitter import notify, store
from wattsitter.agents import assistant
from wattsitter.config import Goal
from wattsitter.web import chat as webchat

TOK = notify.token(KEY, "ask")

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
    assert got.index('id="chat"') > got.index("Desk 2 is still on.")  # the newest, then the chat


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
    store.close_chat(db, chat_id=chat, status="closed")  # a past chat: the open one is below
    got = page(c)
    group = got[got.index('<section class="tl-chat"') :]
    group = group[: group.index("</section>")]
    assert "What is on?" in group and "<strong>Desk 2</strong>, 25 W." in group
    assert f'href="/activity/chats/{chat}" aria-label="Open the log"' in group
    assert "Wattsitter" in group


def test_each_chat_message_shows_who_said_it_like_a_post(client):
    """The owner's words wear a person on the right, Wattsitter's wear its logo on the left,
    both at post size, so a chat lines up with the posts around it."""
    c, db, _ = client
    chat_at(db, [("owner", "Is it on?", 9), ("agent", "Yes.", 9)])
    got = page(c)
    group = got[got.index('<section class="tl-chat"') :]
    you = group.split('<div class="turn you">')[1]
    it = group.split('<div class="turn">')[1]
    assert you.startswith('<span class="tl-you">') and "<b>You</b>" in you
    assert 'width="32"' in it and 'data-who="assistant"' in it and "<b>Wattsitter</b>" in it


def test_each_post_opens_its_log_or_its_page(client):
    c, db, _ = client
    store.add_notice(db, site_id=1, at=NOW - timedelta(hours=1), kind="plan", agent="planner",
                     ref="plan:1", text="Three changes.", link="/plan")  # fmt: skip
    got = page(c)
    assert 'href="/plan" aria-label="Open the plan" title="Open the plan"><svg' in got
    assert 'action="/ask/why/1"' in got and ">Why?</span>" in got  # the question
    assert 'href="/activity/runs/event:1" aria-label="Open the log"' in got  # the note: its run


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


def test_a_plug_not_set_up_asks_to_be_set_up_in_the_chat_below(client):
    c, _, _ = client
    got = page(c)
    setup = got[got.index("is not set up yet") :]
    assert 'hx-post="/ask/say"' in setup and 'name="text" value="Set up Desk 2."' in setup
    assert "is not set up yet" not in page(c, "/timeline?who=housemate")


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
    assert 'href="/timeline"' in c.get("/insights").text


def test_one_message_box_asks_wattsitter(client):
    c, _, _ = client
    got = page(c)
    bar = got[got.index('<footer class="msgbar">') :]
    assert 'hx-post="/ask/say" hx-target="#chat"' in bar and f'value="{TOK}"' in bar
    assert 'placeholder="Ask Wattsitter"' in bar and "/static/chat.js" in got
    # read aloud sits by the mic: it was only on the old chat page's top bar
    assert '<button type="button" class="round" id="speak" aria-pressed="false"' in bar
    assert '<body class="chat-page tl-page">' in got


def test_the_open_chat_shows_once_at_the_foot(client):
    c, db, _ = client
    assert '<div class="chat" id="chat"> </div>' in page(c)
    chat = store.open_assistant(db, site_id=1, now=NOW - timedelta(minutes=9))
    store.add_turn(db, chat_id=chat, site_id=1, role="owner", text="Is the fan on?",
                   now=NOW - timedelta(minutes=8))  # fmt: skip
    store.add_turn(db, chat_id=chat, site_id=1, role="agent", text="It is off.",
                   now=NOW - timedelta(minutes=7))  # fmt: skip
    got = page(c)
    assert got.count("Is the fan on?") == 1 and '<section class="tl-chat"' not in got
    assert got.index('id="chat"') < got.index("Is the fan on?") < got.index("It is off.")
    assert "Ask me about your home" not in got  # the greeting, which code wrote: Ask's own


def test_ask_about_this_sets_what_the_chat_is_about(client):
    c, db, _ = client
    got = page(c)
    assert 'href="/timeline?plug=Plug-1" aria-label="Ask about this"' in got  # Desk 2's note
    about = page(c, "/timeline?plug=Plug-1")
    assert 'placeholder="Ask about it"' in about and 'href="/timeline?plug="' in about
    assert store.chat(db, chat_id=1).plug_mac == "AA"  # pyright: ignore[reportOptionalMemberAccess]
    c.get("/timeline?plug=", headers={"sec-fetch-site": "cross-site"})  # from another site
    assert store.chat(db, chat_id=1).plug_mac == "AA"  # pyright: ignore[reportOptionalMemberAccess]
    assert 'placeholder="Ask Wattsitter"' in page(c, "/timeline?plug=")


def chat_at(db, said):
    """A past chat: (role, text, hours back) for each message."""
    chat = store.open_assistant(db, site_id=1, now=NOW - timedelta(hours=10))
    for role, text, back in said:
        store.add_turn(db, chat_id=chat, site_id=1, role=role, text=text,
                       now=NOW - timedelta(hours=back))  # fmt: skip
    store.close_chat(db, chat_id=chat, status="closed")
    return chat


def test_a_chat_with_nothing_between_its_questions_stays_one_group(client):
    c, db, _ = client
    chat_at(db, [("owner", "Is it on?", 9), ("agent", "Yes.", 9),
                 ("owner", "And now?", 8.5), ("agent", "Off now.", 8.5)])  # fmt: skip
    got = page(c)
    assert got.count('<section class="tl-chat"') == 1
    assert got.index("Is it on?") < got.index("And now?") < got.index("Off now.")


def test_a_note_between_two_questions_splits_the_chat_at_its_time(client):
    c, db, _ = client
    chat_at(db, [("owner", "Is it on?", 9), ("agent", "Yes.", 9),
                 ("owner", "And now?", 0.5), ("agent", "Off now.", 0.5)])  # fmt: skip
    got = page(c)
    assert got.count('<section class="tl-chat"') == 2
    assert got.index("Yes.") < got.index("Desk 1 ran") < got.index("And now?")


def test_the_owners_lines_keep_their_breaks(client):
    c, db, _ = client
    chat_at(db, [("owner", "Two things:\n1. the fan\n2. the TV", 9), ("agent", "Both off.", 9)])
    assert (
        '<div class="bubble owner">Two things:\n1. the fan\n2. the TV</div>'
        in c.get("/timeline").text
    )


def test_the_pinned_header_holds_a_short_goal_line_and_the_filters(client):
    c, db, _ = client
    cfg = replace(cfg_of(), goal=Goal(5.5))
    web.app.dependency_overrides[web.settings] = lambda: cfg
    store.set_setting(db, site_id=1, key="goal_status", value=STATUS.to_json())
    got = page(c)
    top = got[got.index('<header class="tl-top">') : got.index("</header>")]
    assert '<a class="tl-goal" href="/plan"' in top and '<nav class="tl-filters icon-row"' in top
    assert top.index('class="tl-filters') < top.index('class="tl-goal"')  # the goal below
    assert '<b class="num">5.0</b> of 5.5 kg CO2e, heading to 6.0' in top  # one short line
    assert '<span class="risk off-track">Off track</span>' in top
    assert "bar-marks" not in top  # the numbers are in the line, not under the bar
    assert "<main>" not in top and got.index("</header>") < got.index('class="tl-feed"')


def test_an_open_question_is_answered_right_on_the_timeline(client):
    c, db, _ = client
    q = store.get_question(db, question_id=1)
    assert q is not None
    got = page(c)
    post = got[got.index(q.decision.text) :]
    post = post[: post.index("</article>")]
    for n, choice in enumerate(q.decision.choices, 1):
        assert f'action="{notify.answer_url("", KEY, 1, n)}"' in post and choice.label in post
    assert 'action="/ask/why/1"' in post and f'value="{TOK}"' in post
    assert f'href="/activity/runs/event:{q.event_id}" aria-label="Open the log"' in got


def test_a_tap_on_the_timeline_comes_back_to_it_with_a_toast(client):
    c, db, _ = client
    here = {"HX-Current-URL": "http://testserver/timeline?who=housemate"}
    r = c.post(f"/answer/1/2/{notify.token(KEY, 1, 2)}", headers=here, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/timeline?said=")
    got = page(c, r.headers["location"])
    assert 'class="toast float"' in got
    q = store.get_question(db, question_id=1)
    assert q is not None
    assert f"You picked {q.decision.choices[1].label}." in got  # the post says it
    assert notify.answer_url("", KEY, 1, 1) not in got  # no buttons left


def test_a_forged_toast_is_not_shown_on_the_timeline(client):
    c, _, _ = client
    assert "Hacked" not in c.get("/timeline?said=Hacked&sig=bad").text


def test_the_timeline_is_the_first_page(client):
    c, _, _ = client
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/timeline"


def test_a_chat_from_an_earlier_day_is_folded_with_its_first_words(client):
    c, db, _ = client
    old = store.open_assistant(db, site_id=1, now=NOW - DAY)
    store.add_turn(db, chat_id=old, site_id=1, role="owner", text="Why is the fan on?",
                   now=NOW - DAY)  # fmt: skip
    store.add_turn(db, chat_id=old, site_id=1, role="agent", text="It is warm.", now=NOW - DAY)
    store.close_chat(db, chat_id=old, status="closed")
    new = store.open_assistant(db, site_id=1, now=NOW - timedelta(minutes=9))
    store.add_turn(db, chat_id=new, site_id=1, role="owner", text="What is on?",
                   now=NOW - timedelta(minutes=8))  # fmt: skip
    store.close_chat(db, chat_id=new, status="closed")
    got = page(c)
    fold = got[got.index('<details class="tl-fold">') :]
    fold = fold[: fold.index("</details>")]
    assert "Why is the fan on?" in fold.split("</summary>")[0] and "2 messages" in fold
    assert "It is warm." in fold  # inside, a tap away
    assert got.count('<details class="tl-fold">') == 1  # today's chat stays open


def asked_at(db, ago):
    """An open Ask chat with one question and its answer, the answer `ago` before NOW."""
    chat = store.open_assistant(db, site_id=1, now=NOW - ago - timedelta(minutes=2))
    store.add_turn(db, chat_id=chat, site_id=1, role="agent", text=assistant.GREETING,
                   now=NOW - ago - timedelta(minutes=2))  # fmt: skip
    store.add_turn(db, chat_id=chat, site_id=1, role="owner", text="Is the fan on?",
                   now=NOW - ago - timedelta(minutes=1))  # fmt: skip
    store.add_turn(db, chat_id=chat, site_id=1, role="agent", text="It is off.", now=NOW - ago)
    return chat


def test_the_chat_at_the_foot_shows_under_all_and_wattsitter_only(client):
    """Under the Housemate or the Planner, the Wattsitter chat still showed at the foot."""
    c, db, _ = client
    asked_at(db, timedelta(minutes=7))
    assert "Is the fan on?" in page(c, "/timeline?who=assistant")
    planner = page(c, "/timeline?who=planner")
    assert "Is the fan on?" not in planner and '<div class="chat" id="chat"> </div>' in planner


def test_a_chat_quiet_for_an_hour_moves_into_the_feed_at_its_time(client):
    """The open chat never ended, so a morning's talk sat under the evening's posts. Quiet
    for an hour, it is closed: it shows in the feed at its time, and a new chat starts."""
    c, db, _ = client
    chat = asked_at(db, timedelta(hours=2))
    got = page(c)
    assert '<section class="tl-chat"' in got
    assert got.index("Is the fan on?") < got.index('id="chat"')  # in the feed, above the foot
    assert '<div class="chat" id="chat"> </div>' in got  # a new chat at the foot
    found = store.chat(db, chat_id=chat)
    assert found and found.status == "closed"


def test_a_chat_stays_open_within_the_hour(client):
    c, db, _ = client
    asked_at(db, timedelta(minutes=50))
    assert page(c).index('id="chat"') < page(c).index("Is the fan on?")  # still at the foot


def test_a_quiet_chat_stays_open_while_its_reply_runs(client):
    c, db, _ = client
    chat = asked_at(db, timedelta(hours=2))
    webchat.RUNS[chat] = webchat.Run()  # a reply is running
    try:
        page(c)
    finally:
        webchat.RUNS.clear()
    found = store.chat(db, chat_id=chat)
    assert found and found.status == "open"


def test_a_message_from_a_page_left_open_stays_in_its_chat(client):
    """The fold ran on every action, so a tap on an hour-old draft found no draft, and a
    message from that page went to a new chat. Now only opening the page folds."""
    c, db, _ = client
    chat = asked_at(db, timedelta(hours=2))
    assert c.post("/ask/say", data={"text": "And the fridge?", "tok": TOK}).status_code < 400
    found = store.chat(db, chat_id=chat)
    assert found and found.status == "open"
    assert store.turns(db, chat_id=chat)[-1][2] == "And the fridge?"


def test_a_filter_still_starts_a_reply_that_is_due(client):
    """Under a filter the chat is hidden, so its reply never started: the page that shows a
    reply also starts it. Now a filtered page starts it unseen; a failed one waits."""
    c, db, _ = client
    chat = asked_at(db, timedelta(minutes=7))
    store.add_turn(db, chat_id=chat, site_id=1, role="owner", text="And the fridge?",
                   now=NOW - timedelta(minutes=1))  # fmt: skip
    planner = page(c, "/timeline?who=planner")
    assert '<div hidden hx-ext="sse" sse-connect="/ask/reply?tok=' in planner
    assert 'class="reply"' not in planner and "And the fridge?" not in planner
    webchat.FAILED.add(chat)
    assert "sse-connect" not in page(c, "/timeline?who=planner")
