"""One chat look for all three chats (UI v2 S5): who answered, what it checked, its run,
typing dots, Why? from Home, and the device an Ask chat is about."""

import json
import re
from datetime import timedelta

from tests.test_app import ASK, KEY, NOW, events, old_plan_chat, speaks
from wattsitter import app as web
from wattsitter import notify, store
from wattsitter.signals import Event
from wattsitter.web import chat as webchat

TOK = notify.token(KEY, "ask")


def use(name, n, **args):
    return {"type": "tool_use", "id": f"t{n}", "name": name, "input": args}


def said(text):
    return [{"type": "text", "text": text}]


def ask(c, *steps, text="What is on?"):
    """One Ask message and its streamed answer, from these model steps."""
    c.get("/ask")
    c.post("/ask/say", data={"text": text, "tok": TOK})
    web.app.dependency_overrides[web.stepper] = lambda: speaks(*steps)
    return events(c.get(f"/ask/reply?tok={TOK}").text)[-1][1]


def flat(html):
    return " ".join(html.split())


def test_an_answer_says_who_checked_what_and_keeps_it_after_a_reload(home):
    c, db, _, _ = home
    done = flat(ask(c, [use("power", 1, device="Desk 2", hours=6),
                        use("power", 2, device="Desk 2", hours=24)],
                    [use("usual", 3, device="Desk 2")], said("Desk 2 is on.")))  # fmt: skip
    assert 'data-who="assistant"' in done and "<b>Wattsitter</b>" in done
    assert "checked 3 things" in done
    assert "its power ×2" in done and "usual week" in done
    assert done.count('href="/activity/runs/ask:1:2"') == 3  # two tool chips and the steps chip
    assert re.search(r"steps · \d+\.\d s", done)
    assert store.chat_log(db, chat_id=1)[-1].steps == ("power", "power", "usual")
    page = flat(c.get("/ask").text)
    assert "checked 3 things" in page and "its power ×2" in page and "Desk 2 is on." in page


def test_one_thing_checked_and_none_checked(home):
    c, _, _, _ = home
    assert "checked 1 thing<" in flat(ask(c, [use("usual", 1, device="Desk 2")], said("Ok.")))
    plain = flat(ask(c, said("Hello."), text="Hi"))
    assert "<b>Wattsitter</b>" in plain and "checked" not in plain


def test_no_run_links_for_a_run_with_no_calls(home):
    c, db, _, _ = home
    c.get("/ask")
    store.add_turn(db, chat_id=1, site_id=1, role="owner", text="x", now=NOW)
    store.add_turn(db, chat_id=1, site_id=1, role="agent", text="y", now=NOW, steps=("usual",),
                   run_id="ask:1:9")  # fmt: skip
    page = flat(c.get("/ask").text)
    page = page[page.index('id="chat"') :]  # the open chat, under the Timeline's feed
    assert "usual week" in page and "/activity/runs/" not in page and "steps ·" not in page


def test_the_planner_joins_ask_only_for_the_plan(home):
    c, _, _, _ = home
    joined = flat(ask(c, [use("month", 1)], said("You are over the goal.")))
    assert "joined to check this week" in joined
    assert 'data-who="planner"' in joined and "the month" in joined
    plain = flat(ask(c, [use("usual", 2, device="Desk 2")], said("Normal."), text="And now?"))
    assert "Planner joined" not in plain


def test_the_setup_chat_shows_wattsitter(home):
    c, _, _, _ = home
    teach = flat(c.get("/setup/Plug-1").text)
    assert "<b>Wattsitter</b>" in teach


def test_the_typing_dots_name_the_agent(home):
    c, _, _, _ = home
    c.get("/ask")
    r = flat(c.post("/ask/say", data={"text": "Hi", "tok": TOK}).text)
    assert 'aria-busy="true"' in r and "Wattsitter is typing" in r and 'class="dots"' in r
    assert "typing" not in r.split('class="bubble agent ')[1][:12]  # not the shared dot rule


def test_the_setup_chat_keeps_its_steps_and_run(home):
    c, db, _, _ = home
    tok = notify.token(KEY, "setup", "Plug-1")
    c.post("/setup/Plug-1/say", data={"text": "A desk lamp", "tok": tok})
    web.app.dependency_overrides[web.stepper] = lambda: speaks(
        [use("device", 1, device="Desk 2")], said("Which room?")
    )
    done = flat(events(c.get(f"/setup/Plug-1/reply?tok={tok}").text)[-1][1])
    assert "<b>Wattsitter</b>" in done and "checked 1 thing" in done and "device info" in done
    assert store.chat_log(db, chat_id=1)[-1].run_id == "setup:1:2"


def why(c, question=1, tok=TOK):
    return c.post(f"/ask/why/{question}", data={"tok": tok}, follow_redirects=False)


def test_why_shows_the_housemates_own_reason_once(home):
    c, db, _, _ = home
    page = c.get("/timeline").text
    assert 'action="/ask/why/1"' in page and f'value="{TOK}"' in page
    r = why(c)
    assert (r.status_code, r.headers["location"]) == (303, "/timeline#why-1")
    log = store.chat_log(db, chat_id=1)
    assert [t.role for t in log] == ["agent", "owner", "agent"]
    assert log[1].text == "Why did you ask about Desk 2?"
    assert "left on since" in log[2].text and log[2].run_id == "event:1"
    assert store.chat(db, chat_id=1).plug_mac == "AA"  # pyright: ignore[reportOptionalMemberAccess]
    page = flat(c.get("/ask").text)
    assert 'data-who="housemate"' in page and "<b>Housemate</b>" in page
    assert 'placeholder="Ask about it"' in page
    why(c)
    assert len(store.chat_log(db, chat_id=1)) == 3  # a second tap writes nothing


def second_question(db):
    """A question about a second plug, with its own event: question 2, event 2."""
    store.plug_seen(db, site_id=1, mac="BB", name="Plug-2", ip="192.0.2.12", timers_on=True,
                    now=NOW)  # fmt: skip
    e = Event("left_on", "BB", NOW - timedelta(hours=3), {"minutes": 40, "peak_w": 5.0})
    store.add_event(db, site_id=1, event=e, dedupe="e2")
    assert store.add_question(db, site_id=1, event_id=2, mac="BB", decision=ASK, send_at=NOW,
                              now=NOW) == 2  # fmt: skip


def test_why_on_an_earlier_question_opens_at_its_answer_and_writes_nothing(client):
    """Only the last message was checked, so Why on question 1, then 2, then 1 again wrote
    the same two messages twice."""
    c, db, _ = client
    second_question(db)
    assert why(c, 1).headers["location"] == "/timeline#why-1"
    assert why(c, 2).headers["location"] == "/timeline#why-2"  # new: at it, not the chat's top
    assert store.chat(db, chat_id=1).plug_mac == "BB"  # pyright: ignore[reportOptionalMemberAccess]
    assert why(c, 1).headers["location"] == "/timeline#why-1"
    runs = [t.run_id for t in store.chat_log(db, chat_id=1) if t.run_id]
    assert runs == ["event:1", "event:2"]
    assert store.chat(db, chat_id=1).plug_mac == "AA"  # pyright: ignore[reportOptionalMemberAccess]
    page = c.get("/timeline").text
    assert page.count('id="why-1"') == 1 and page.count('id="why-2"') == 1


def test_why_answers_after_a_reply_that_failed(home):
    """A failed reply is said, not saved, so the owner's message stayed the last one and
    Why? wrote nothing. Code writes this answer, so it needs no model."""
    c, db, _, _ = home
    c.get("/ask")
    c.post("/ask/say", data={"text": "Hi", "tok": TOK})
    web.app.dependency_overrides[web.stepper] = lambda: None  # no API key
    assert "No ANTHROPIC_API_KEY" in events(c.get(f"/ask/reply?tok={TOK}").text)[-1][1]
    assert 1 in webchat.FAILED
    why(c)
    log = store.chat_log(db, chat_id=1)
    assert [t.role for t in log] == ["agent", "owner", "owner", "agent"]
    assert log[-1].run_id == "event:1"


def test_why_links_the_housemates_run_when_it_has_one(home):
    c, db, _, _ = home
    store.add_llm_call(db, site_id=1, at=NOW, run_id="event:1", agent="housemate", model="m",
                       prompt_version="v", prompt="{}", output="{}", tokens_in=1,
                       tokens_out=1, usd=0.0, latency_ms=2500)  # fmt: skip
    why(c)
    assert 'href="/activity/runs/event:1"' in c.get("/ask").text


def test_why_needs_the_token_a_known_question_and_no_reply_due(home):
    c, db, _, _ = home
    assert why(c, tok="forged").status_code == 403
    assert why(c, question=99).status_code == 404
    c.get("/ask")
    c.post("/ask/say", data={"text": "Hi", "tok": TOK})
    r = why(c)
    assert (r.status_code, r.headers["location"]) == (303, "/timeline")  # no answer yet
    assert [t.role for t in store.chat_log(db, chat_id=1)] == ["agent", "owner"]
    assert store.chat(db, chat_id=1).plug_mac == ""  # pyright: ignore[reportOptionalMemberAccess]


def test_an_ask_chat_about_one_device(home):
    c, db, _, _ = home
    assert 'href="/ask?plug=Plug-1"' in c.get("/devices/Plug-1").text
    page = flat(c.get("/ask?plug=Plug-1").text)
    assert 'placeholder="Ask about it"' in page
    assert 'href="/timeline?plug="' in page  # back to any device
    c.post("/ask/say", data={"text": "Is it on?", "tok": TOK})
    seen = []

    def send(*, tier, system, messages, tools, on_text=None, force=None):
        seen.append(json.dumps(messages))
        return said("Yes."), "end_turn", 10, 10

    web.app.dependency_overrides[web.stepper] = lambda: send
    c.get(f"/ask/reply?tok={TOK}")
    assert "The owner opened this chat about Desk 2" in seen[-1]
    page = flat(c.get("/ask?plug=").text)
    assert 'placeholder="Ask Wattsitter"' in page
    assert store.chat(db, chat_id=1).plug_mac == ""  # pyright: ignore[reportOptionalMemberAccess]
    assert c.get("/ask?plug=Plug-99").status_code == 404


def test_each_message_bar_has_its_hint_the_mic_and_its_own_class(home):
    c, _, _, _ = home
    for url, hint in [("/ask", "Ask Wattsitter"), ("/setup/Plug-1", "Describe it")]:
        page = c.get(url).text
        assert f'placeholder="{hint}"' in page and 'id="mic"' in page
        assert '<footer class="msgbar">' in page and 'class="wave"' in page
    css = c.get("/static/app.css").text
    assert "footer.msgbar {" in css and "footer.say" not in css


def test_an_answer_shows_its_bold_and_lists_and_the_owners_text_stays_as_typed(home):
    c, _, _, _ = home
    done = flat(ask(c, said("On now:\n- **Desk 2:** on"), text="List **all**"))
    assert "<p>On now:</p><ul><li><strong>Desk 2:</strong> on</li></ul>" in done
    page = flat(c.get("/ask").text)
    assert "<strong>Desk 2:</strong>" in page
    assert '<div class="bubble agent rich" data-say="On now: Desk 2: on.">' in page  # read aloud
    assert "List **all**" in page  # the owner's own words: never turned into HTML


def test_the_header_links_the_chats_log_once_a_reply_came(home):
    c, _, _, _ = home
    fresh = flat(c.get("/setup/Plug-1").text)
    assert 'id="chat-log" href="/activity/chats/1" aria-label="This chat\'s log" hidden' in fresh
    tok = notify.token(KEY, "setup", "Plug-1")
    c.post("/setup/Plug-1/say", data={"text": "A desk lamp", "tok": tok})
    web.app.dependency_overrides[web.stepper] = lambda: speaks(said("Which room?"))
    c.get(f"/setup/Plug-1/reply?tok={tok}")
    page = flat(c.get("/setup/Plug-1").text)
    assert 'id="chat-log" href="/activity/chats/1" aria-label="This chat\'s log">' in page


def test_the_chats_log_lists_each_answer_and_adds_them_up(home):
    c, _, _, _ = home
    ask(c, [use("usual", 1, device="Desk 2")], said("Desk 2 is on."), text="What is on?")
    ask(c, said("Yes."), text="Is that all?")
    page = flat(c.get("/activity/chats/1").text)
    assert "<h1>Chat log</h1>" in page and "What is on?" in page and "Is that all?" in page
    assert (
        'href="/activity/runs/ask%3A1%3A2"' in page and 'href="/activity/runs/ask%3A1%3A4"' in page
    )
    assert '<span class="caption">answers</span><b class="num">2</b>' in page
    assert '<span class="caption">AI calls</span><b class="num">5</b>' in page  # 2 focus picks
    assert 'href="/ask" data-back' in page  # back to the chat


def test_a_chat_with_no_answer_yet_or_another_kind_or_none(home):
    c, db, _, _ = home
    c.get("/ask")
    assert "No answers in this chat yet." in flat(c.get("/activity/chats/1").text)
    assert c.get("/activity/chats/99").status_code == 404
    tok = notify.token(KEY, "setup", "Plug-1")
    c.post("/setup/Plug-1/say", data={"text": "A desk lamp", "tok": tok})
    web.app.dependency_overrides[web.stepper] = lambda: speaks(said("Which room?"))
    events(c.get(f"/setup/Plug-1/reply?tok={tok}").text)
    setup = flat(c.get("/setup/Plug-1").text)
    assert (
        'id="chat-log" href="/activity/chats/2"' in setup
        and "hidden" not in setup.split('id="chat-log"')[1].split(">")[0]
    )
    assert 'href="/setup/Plug-1" data-back' in flat(c.get("/activity/chats/2").text)


def test_a_past_chat_links_its_log_too(home):
    c, _, _, _ = home
    ask(c, said("Desk 2 is on."))
    c.get("/ask/new")
    page = flat(c.get("/ask/chats/1").text)
    assert 'id="chat-log" href="/activity/chats/1" aria-label="This chat\'s log">' in page
    assert 'href="/ask/chats/1" data-back' in flat(c.get("/activity/chats/1").text)


def test_another_sites_chat_has_no_log_here(home):
    c, db, _, _ = home
    store.add_site(db, name="other", tz="UTC")
    other = store.open_assistant(db, site_id=2, now=NOW)
    assert c.get(f"/activity/chats/{other}").status_code == 404


def test_an_old_plan_talks_log_goes_back_to_the_timeline_chat(home):
    c, db, _, _ = home
    old = old_plan_chat(db, item_id=1)
    store.add_turn(db, chat_id=old, site_id=1, role="agent", text="Hi.", now=NOW)
    assert 'href="/timeline" data-back' in flat(c.get(f"/activity/chats/{old}").text)


def test_an_answer_shows_what_i_used_and_keeps_it_after_a_reload(home):
    c, _, _, _ = home
    done = flat(ask(c, said("It is on."), text="Is Desk 2 on?"))
    used = ('<details class="what-used"><summary class="caption">What I used</summary>'
            '<p class="caption">the time, the goal, every device, Desk 2: its details,'
            " Desk 2: 2 things from the last 7 days,"
            " Desk 2: 3 changes in this week&#39;s plan</p></details>")  # fmt: skip
    assert used in done and used in flat(c.get("/ask").text)
    assert used in flat(c.get("/timeline").text)


def test_a_reply_with_no_pack_shows_no_what_i_used(home):
    c, db, _, _ = home
    c.get("/ask")
    store.add_turn(db, chat_id=1, site_id=1, role="agent", text="Written by code.", now=NOW,
                   run_id="ask:1:9")  # fmt: skip
    assert "What I used" not in c.get("/ask").text
