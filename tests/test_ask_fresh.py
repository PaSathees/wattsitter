"""The Assistant's chat is at the foot of the Timeline (T3); /ask/new starts a fresh one,
and a past chat reads back on its own page."""

from datetime import timedelta

from tests.test_app import KEY, NOW
from wattsitter import app as web
from wattsitter import notify, store
from wattsitter.web import assistant as ask
from wattsitter.web import chat

TOK = notify.token(KEY, "ask")


def asked(c, db, text):
    """The owner asks, and the answer is in (written here: no model)."""
    c.get("/ask")
    c.post("/ask/say", data={"text": text, "tok": TOK})
    chat = store.open_assistant(db, site_id=1, now=NOW)
    store.add_turn(db, chat_id=chat, site_id=1, role="agent", text="An answer.", now=NOW)
    return chat


def test_old_ask_links_go_to_the_timelines_chat(home):
    """T3: the chat is at the foot of the Timeline; /ask and /ask?plug=X go there."""
    c, _, _, _ = home
    r = c.get("/ask", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/timeline"
    r = c.get("/ask?plug=Plug-1", follow_redirects=False)
    assert r.headers["location"] == "/timeline?plug=Plug-1"


def test_a_fresh_chat_closes_the_old_one_and_goes_to_the_timeline(home):
    c, db, _, _ = home
    old = asked(c, db, "What is on now?")
    r = c.get("/ask/new", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/timeline#chat"
    assert store.chat(db, chat_id=old).status == "closed"  # pyright: ignore[reportOptionalMemberAccess]
    c.get("/timeline")
    new = store.open_assistant(db, site_id=1, now=NOW)
    assert new != old and [r for _, r, _ in store.turns(db, chat_id=new)] == ["agent"]


def test_a_chat_with_nothing_asked_or_a_reply_running_is_kept(home):
    c, db, _, _ = home
    c.get("/ask")
    c.get("/ask/new")
    assert store.open_assistant(db, site_id=1, now=NOW) == 1  # only the greeting: kept
    c.post("/ask/say", data={"text": "Is the TV on?", "tok": TOK})
    c.get("/ask/new")  # just asked: its reply is about to start
    assert store.open_assistant(db, site_id=1, now=NOW) == 1
    later = NOW + ask.REPLY_DUE + timedelta(seconds=1)
    web.app.dependency_overrides[web.clock] = lambda: later
    chat.RUNS[1] = chat.Run()
    try:
        c.get("/ask/new")
        assert store.open_assistant(db, site_id=1, now=later) == 1  # its reply is running
    finally:
        del chat.RUNS[1]
    c.get("/ask/new")  # no reply came: the question goes under Recent
    assert store.chat(db, chat_id=1).status == "closed"  # pyright: ignore[reportOptionalMemberAccess]


def test_a_past_chat_reads_back_with_no_message_box(home):
    c, db, _, _ = home
    old = asked(c, db, "What is on now?")
    c.get("/ask/new")
    page = c.get(f"/ask/chats/{old}").text
    assert "What is on now?" in page and "An answer." in page
    assert 'hx-post="/ask/say"' not in page and "data-back" in page
    assert c.get(f"/ask/chats/{old + 1}", follow_redirects=False).headers["location"] == (
        "/timeline#chat"
    )
    assert c.get("/ask/chats/99").status_code == 404


def test_ask_has_no_start_again(home):
    c, _, _, _ = home
    assert c.post("/ask/restart", data={"tok": TOK}).status_code in (404, 405)
    assert "Start again" in c.get("/setup/Plug-1").text  # the setup chat keeps its own


def test_past_chats_skip_open_and_unasked_ones(home):
    c, db, _, _ = home
    first = asked(c, db, "One?")
    c.get("/ask/new")
    got = store.past_assistant(db, site_id=1)
    assert [(i, q) for i, _, q in got] == [(first, "One?")]
