"""The mic on the page (ADR-016): tap to record, tap to stop, and the hub's words land in the
message box. These tests run the page's own scripts in Node, on a small fake page
(mic_page.js), so they check what a tap does, not how the code is written."""

import json
import re
import shutil
import subprocess  # noqa: S404 (runs node on our own files)
from pathlib import Path

import pytest

from tests.test_app import KEY
from wattsitter import hear, notify
from wattsitter.web import deps

STATIC = Path(deps.__file__).parent / "static"
RECORD_JS = STATIC / "record.js"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")


def run(steps):
    """What `steps` returns, on a fresh page: `open({...})` opens one."""
    page = Path(__file__).with_name("mic_page.js")
    done = subprocess.run(["node", str(page), str(STATIC), steps],
                          capture_output=True, text=True, timeout=30)  # fmt: skip
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@needs_node
def test_a_tap_records_a_second_tap_puts_the_words_in_the_box():
    before, on, after, sent, told = run("""
        const p = open(); const before = p.state(); await p.tap(); const on = p.state();
        await p.tap(); await p.wait(200);
        return [before, on, p.state(), p.sent, p.told.textContent];""")
    assert before["live"] == 0 and before["sent"] == 0  # the mic is off until a tap
    assert on["red"] and on["label"] == "Stop listening" and on["live"] == 1
    assert "Listening" in on["note"] and on["sent"] == 0
    assert after == {"box": "Is the fan on?", "note": "", "red": False, "label": "Talk",
                     "live": 0, "sent": 1, "calm": False}  # fmt: skip
    assert sent == [{"url": "/hear", "token": "tok", "size": 9, "type": "audio/mp4"}]
    assert "Is the fan on?" in told  # a screen reader hears what was written


@needs_node
def test_the_mic_works_again_and_again():
    """Safari's own speech to text heard only the first line after it was opened."""
    lines = run("""
        const p = open(); const out = [];
        for (let i = 0; i < 4; i += 1) {
          await p.tap(); await p.tap(); out.push(p.state()); p.box.value = "";
        }
        return out;""")
    assert [x["box"] for x in lines] == ["Is the fan on?"] * 4
    assert [x["sent"] for x in lines] == [1, 2, 3, 4] and lines[-1]["live"] == 0


@needs_node
def test_the_words_go_after_what_is_typed_even_while_talking():
    assert (
        run("""
        const p = open(); p.box.value = "Hello."; await p.tap(); p.box.value = "Hello there. ";
        await p.tap(); return p.box.value;""")
        == "Hello there. Is the fan on?"
    )


@needs_node
def test_the_box_never_holds_more_than_it_may_send():
    assert (
        run("""
        const p = open(); p.box.value = "x".repeat(995); await p.tap(); await p.tap();
        return p.box.value.length;""")
        == 1000
    )


@needs_node
def test_while_the_hub_writes_the_page_says_so_and_a_tap_changes_nothing():
    """A double tap on stop must not throw the words away or start again."""
    writing, still = run("""
        const p = open({ hear: "slow" }); await p.tap(); await p.tap(); const a = p.state();
        await p.tap(); return [a, p.state()];""")
    assert "Writing" in writing["note"] and not writing["red"] and writing["live"] == 0
    assert writing["calm"]  # grey: red is for listening and for what went wrong
    assert still == writing and still["sent"] == 1


@needs_node
def test_send_while_talking_stops_the_mic_and_sends_nothing_yet():
    """The words land in the box first: you check them, then Send."""
    went, box, then = run("""
        const p = open(); p.box.value = "First."; await p.tap();
        const went = await p.submit(); return [went, p.box.value, await p.submit()];""")
    assert went is False and box == "First. Is the fan on?" and then is True


@needs_node
def test_send_waits_while_the_hub_writes():
    assert (
        run("""
        const p = open({ hear: "slow" }); p.box.value = "First."; await p.tap(); await p.tap();
        return p.submit();""")
        is False
    )


@needs_node
@pytest.mark.parametrize(("page", "why"), [
    ("{ hear: { status: 200, text: '' } }", "No words heard"),
    ("{ bytes: 0 }", "No words heard"),
    ("{ hear: { status: 422 } }", "No words heard"),
    ("{ hear: { status: 503 } }", "The hub did not answer"),
    ("{ hear: { status: 404 } }", "The hub did not answer"),
    ("{ hear: { status: 403 } }", "Load the page again"),
    ("{ hear: { status: 401 } }", "Load the page again"),
])  # fmt: skip
def test_when_no_words_come_the_page_says_why_and_keeps_the_box(page, why):
    """Before, a mic that heard nothing left an empty box and no message."""
    got, told, again = run(f"""
        const p = open({page}); p.box.value = "Mine."; await p.tap(); await p.tap();
        const got = p.state(); await p.wait(200); const told = p.told.textContent;
        await p.tap(); return [got, told, p.state()];""")
    assert why in got["note"] and why in told
    assert got["box"] == "Mine." and not got["red"] and not got["calm"] and got["live"] == 0
    assert again["red"] and why not in again["note"]  # the next tap records again


@needs_node
def test_a_hub_that_never_answers_ends_with_a_message():
    waiting, after = run("""
        const p = open({ hear: "slow" }); await p.tap(); await p.tap(); await p.wait(20000);
        const w = p.state(); await p.wait(10000); return [w, p.state()];""")
    assert "Writing" in waiting["note"] and "The hub did not answer" in after["note"]


@needs_node
@pytest.mark.parametrize(("name", "why"), [
    ("NotAllowedError", "The mic is blocked"), ("NotFoundError", "No mic found"),
    ("NotReadableError", "No mic found"), ("OddError", "Could not use the mic (OddError)"),
])  # fmt: skip
def test_a_mic_the_browser_refuses_says_why(name, why):
    got = run(f"const p = open({{ allow: '{name}' }}); await p.tap(); return p.state();")
    assert why in got["note"] and not got["red"] and got["sent"] == 0


@needs_node
def test_a_recorder_that_never_starts_says_so_and_lets_go_of_the_mic():
    """Safari can open the mic and then record nothing (WebKit bug 325916)."""
    before, after = run("""
        const p = open({ stall: true }); await p.tap(); const a = p.state(); await p.wait(5000);
        return [a, p.state()];""")
    assert not before["red"]  # it must not say "Listening" when it is not
    assert before["note"] == "Starting the mic." and before["calm"]
    assert "No mic found" in after["note"] and after["live"] == 0 and after["sent"] == 0


@needs_node
def test_from_the_tap_until_it_records_the_page_says_the_mic_is_starting():
    """Nothing showed until it recorded, so the first words could be said too early."""
    tapped, on = run("""
        const p = open(); p.mic.fire("click"); const a = p.state(); await p.wait(0);
        return [a, p.state()];""")
    assert tapped["note"] == "Starting the mic." and tapped["calm"] and not tapped["red"]
    assert on["note"] == "Listening." and on["red"] and not on["calm"]


@needs_node
def test_the_mics_line_never_covers_the_newest_message():
    """The line above the box takes room from the chat, whatever it says."""
    assert (
        run("""
        const seen = async (opts) => {
          const p = open(opts); p.main.scrollHeight = 900; const at = [];
          const look = () => { at.push(p.main.scrollTop); p.main.scrollTop = 0; };
          p.mic.fire("click"); look(); await p.wait(0); look(); return at;
        };
        return [await seen({}), await seen({ allow: "NotAllowedError" })];""")
        == [[900, 900]] * 2
    )


@needs_node
def test_a_long_talk_stops_by_itself_before_the_hub_stops_listening():
    on, off = run("""
        const p = open(); await p.tap(); await p.wait(50000); const on = p.state();
        await p.wait(10000); return [on, p.state()];""")
    assert on["red"] and off["box"] == "Is the fan on?" and off["live"] == 0
    js = RECORD_JS.read_text()
    longest = re.search(r"const LONGEST_MS = (\d+);", js)
    server = Path(__file__).parent.parent / "ears" / "server.py"
    heard = re.search(r"LONGEST_S = (\d+)", server.read_text())
    assert longest and heard and int(longest[1]) < int(heard[1]) * 1000
    wait = re.search(r"const WAIT_MS = (\d+);", js)
    assert wait and int(wait[1]) > hear.WAIT_S * 1000  # the hub gives up first, and says why


@needs_node
def test_the_mic_goes_off_when_the_page_goes_away():
    """A lock or another app: what was said is still written. A page left or drawn again:
    the mic goes off, and nothing is sent."""
    locked, left, again, opening = run("""
        const a = open(); await a.tap(); a.document.hidden = true;
        a.document.fire("visibilitychange"); await a.wait(0);
        const b = open(); await b.tap(); b.leave(); await b.wait(0);
        const c = open(); await c.tap(); c.load(); await c.wait(0);
        const d = open(); d.mic.fire("click"); d.leave(); await d.wait(0);
        return [a.state(), b.state(), c.state(), d.state()];""")
    assert locked["box"] == "Is the fan on?" and locked["live"] == 0
    for gone in (left, again, opening):
        assert gone["live"] == 0 and gone["sent"] == 0 and gone["box"] == ""


@needs_node
def test_a_reply_is_not_read_aloud_over_your_talking():
    """The mic would hear the reply, and write it down as yours."""
    assert run("""
        const p = open(); p.reply("One."); await p.tap(); p.reply("Two."); await p.tap();
        p.reply("Three."); return p.said;""") == ["One.", "Three."]


@needs_node
def test_late_words_never_reach_a_page_that_was_left():
    assert run("""
        const p = open({ hear: "slow" }); await p.tap(); await p.tap(); p.leave();
        await p.wait(0); await p.wait(200);
        return [p.box.value, p.told.textContent, p.cancelled];""") == ["", "", 1]


@needs_node
def test_a_hub_without_ears_keeps_the_browsers_own_mic():
    old, neither = run("""
        const p = open({ ears: "", listen: true }); await p.tap();
        const q = open({ ears: "" });
        return [[p.mic.hidden, p.browser, p.asked, p.state().red], q.mic.hidden];""")
    assert old == [False, 1, 0, True]  # it listens itself, and records nothing
    assert neither is True  # no ears, no speech to text: no mic button


@needs_node
def test_with_ears_the_browsers_own_is_never_started():
    """Its bug can leave the mic muted for a recording after it."""
    assert run("""
        const p = open({ listen: true }); await p.tap(); await p.tap();
        return [p.browser, p.asked, p.box.value];""") == [0, 1, "Is the fan on?"]


def test_the_message_bar_says_whether_the_hub_has_ears(client, monkeypatch):
    """On every chat and on the mic test, which must measure the mic the owner uses."""
    c, _, _ = client
    tok = notify.token(KEY, "hear")
    for url in ("http://127.0.0.1:8096", ""):
        monkeypatch.setenv("WATTSITTER_EARS", url)
        for page in ("/timeline", "/setup/Plug-1", "/speech-test"):
            got = c.get(page).text
            bar = got[got.index('<footer class="msgbar">') :]
            assert (f'data-ears="{tok}"' in bar) == bool(url), (page, url)
            assert ('src="/static/record.js?v=' in bar) == bool(url), (page, url)
            if url:  # it must run before chat.js, which uses it
                assert bar.index("/static/record.js") < bar.index("/static/chat.js")
