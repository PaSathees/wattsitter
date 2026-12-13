"""The mic test page (EV-48): the app's own message bar and mic, a set line to read, and
each line scored as it comes in. The owner reads; code scores; nothing leaves the hub."""

from tests.test_app import KEY, NOW
from wattsitter import app as web
from wattsitter import notify, speech

TOK = notify.token(KEY, "speech")
IPHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X)"}


def page(c, **kw):
    return " ".join(c.get("/speech-test", headers=IPHONE, **kw).text.split())


def say(c, text, tok=TOK):
    return c.post("/speech-test/say", data={"text": text, "tok": tok}, headers=IPHONE)


def test_the_page_gives_the_first_line_and_the_apps_own_mic(client):
    c, _, _ = client
    got = page(c)
    first = speech.lines(["Desk 2", "3D printer"])[0]
    assert "Line 1 of 30" in got and first.text in got
    assert 'hx-post="/speech-test/say"' in got and 'id="mic"' in got  # the app's message bar
    assert '<script src="/static/chat.js' in got  # and its mic code, as in every chat


def test_a_line_read_is_saved_scored_and_the_next_one_shown(client, tmp_path):
    c, _, _ = client
    first, second = speech.lines(["Desk 2", "3D printer"])[:2]
    r = say(c, "is the desk two on right now")
    got = " ".join(r.text.split())
    assert r.status_code == 200 and "is the desk two on right now" in got
    assert "Device missed" in got  # "desk two": the app looks for "Desk 2" as written
    assert "Line 2 of 30" in got and second.text in got
    assert speech.saved(tmp_path / "speech", "iphone") == [
        speech.Row(first, "is the desk two on right now")]  # fmt: skip
    assert first.text in page(c) and "Line 2 of 30" in page(c)  # a reload goes on from there


def test_after_the_last_line_the_page_shows_the_scores(client):
    c, _, _ = client
    said = [say(c, line.text) for line in speech.lines(["Desk 2", "3D printer"])]
    r = said[-1]
    assert "All 30 lines read" in r.text and "Line 31" not in r.text
    got = page(c)
    assert "Words right 100%" in got and "Numbers and times right 100%" in got
    assert "Devices found 100%" in got
    assert say(c, "one more").status_code == 409  # the set is done: Start again for more


def test_a_line_needs_the_pages_token(client):
    c, _, _ = client
    assert say(c, "hi", tok="forged").status_code == 403
    assert c.post("/speech-test/again", data={"tok": "forged"}).status_code == 403


def test_start_again_keeps_the_old_set_and_begins_at_line_1(client, tmp_path):
    c, _, _ = client
    say(c, "hi")
    r = c.post("/speech-test/again", data={"tok": TOK}, headers=IPHONE, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/speech-test"
    assert "Line 1 of 30" in page(c)
    assert len(list((tmp_path / "speech").glob("iphone-*.jsonl"))) == 1


def test_settings_links_to_the_mic_test(client):
    c, _, _ = client
    assert 'href="/speech-test"' in c.get("/settings").text


def test_a_double_tap_saves_the_line_once(client, tmp_path):
    """A second tap on Send while the first was saving sent the same words again, and they
    were saved as the next line: scored against the wrong sentence."""
    c, _, _ = client
    assert say(c, "is the desk 2 on").status_code == 200
    again = say(c, "is the desk 2 on")
    assert again.status_code == 204 and not again.text  # nothing to show
    assert len(speech.saved(tmp_path / "speech", "iphone")) == 1
    web.app.dependency_overrides[web.clock] = lambda: NOW + speech.SAME_SEND
    assert say(c, "is the desk 2 on").status_code == 200  # later: a new line, said the same
    assert len(speech.saved(tmp_path / "speech", "iphone")) == 2


def test_a_line_longer_than_the_box_allows_is_refused(client, tmp_path):
    c, _, _ = client
    assert say(c, "x" * (speech.HEARD_MAX + 1)).status_code == 422
    assert speech.saved(tmp_path / "speech", "iphone") == []
    assert say(c, "x" * speech.HEARD_MAX).status_code == 200
