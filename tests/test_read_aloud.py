"""What the page shows while a reply is read aloud: that the voice is on its way, that it is
speaking, and a Stop for this one reading. The page's own scripts run in Node, on the small
fake page of the mic's tests (mic_page.js)."""

from tests.test_mic import needs_node, run

READY, SPEAKING = "Getting the voice ready.", "Speaking."


@needs_node
def test_a_reply_in_the_hubs_voice_shows_it_is_coming_then_speaking_then_nothing():
    assert run("""
        const p = open({ voice: true }); const out = [[p.sign(), p.waves()]];
        const see = () => out.push([p.sign(), p.waves()]);
        p.reply("It is on."); see(); await p.give(); see(); await p.player.end(); see();
        return out;""") == [["", False], [READY, False], [SPEAKING, True], ["", False]]


@needs_node
def test_it_goes_on_saying_it_speaks_through_a_long_piece():
    assert (
        run("""
        const p = open({ voice: true }); p.reply("It is on."); await p.give();
        await p.wait(9000); return p.sign();""")
        == SPEAKING
    )


@needs_node
def test_the_sign_never_covers_the_newest_message_or_moves_an_older_one():
    """The line takes room from the chat. Scrolled up to read something, nothing moves."""
    assert run("""
        const at = (up) => {
          const p = open({ voice: true }); p.main.scrollHeight = 900; p.main.scrollTop = up;
          p.main.fire("scroll"); p.reply("It is on."); return p.main.scrollTop;
        };
        return [at(400), at(100)];""") == [900, 100]


@needs_node
def test_a_long_reply_says_so_when_the_next_piece_is_late():
    """The next piece is mostly there already. When it is not, the bars must not move over
    silence; a wait too short to see changes nothing."""
    assert run("""
        const p = open({ voice: true }); p.reply("One. Two."); await p.give();
        await p.player.end(); const out = [p.sign()]; await p.wait(1000); out.push(p.sign());
        await p.give(); out.push(p.sign()); await p.wait(1000); out.push(p.sign());
        await p.player.end(); out.push(p.sign()); await p.wait(1000);
        return [...out, p.sign()];""") == [SPEAKING, READY, SPEAKING, SPEAKING, "", ""]


@needs_node
def test_stop_ends_this_reading_and_the_next_reply_is_still_read():
    """The speaker button turns read aloud off for good; Stop does not."""
    said, paused, cancelled, after, following, on = run("""
        const p = open({ voice: true }); p.reply("One. Two."); await p.give();
        p.halt.fire("click"); await p.wait(1000);
        const out = [p.sign(), p.player.paused, p.cancelled]; await p.wait(1000);
        out.push(p.sign()); p.reply("Three."); out.push(p.sign());
        return [...out, p.speak.getAttribute("aria-pressed")];""")
    assert said == after == "" and paused and cancelled == 1  # the piece being made
    assert following == READY and on == "true"


@needs_node
def test_stop_also_works_while_the_voice_is_on_its_way():
    assert run("""
        const p = open({ voice: true }); p.reply("One."); p.halt.fire("click");
        await p.wait(0); return [p.sign(), p.cancelled, p.said];""") == ["", 1, []]


@needs_node
def test_a_tap_on_stop_keeps_the_box_in_focus_and_the_keyboard_is_never_left_nowhere():
    """A focus that left the box brought the tab bar back under the finger. A Stop reached
    by keyboard goes when it is pressed: the focus goes to the speaker button."""
    kept, moved = run("""
        const p = open({ voice: true }); p.reply("One.");
        const kept = !p.halt.fire("mousedown"); p.document.activeElement = p.halt;
        p.halt.fire("click"); return [kept, Boolean(p.speak.focused)];""")
    assert kept and moved


@needs_node
def test_when_the_hubs_voice_fails_it_shows_speaking_only_once_the_phone_speaks():
    """An iPhone that had no tap yet stays silent: then nothing must say it speaks."""
    assert run("""
        const p = open({ voice: true }); p.reply("One. Two."); await p.give(false);
        const out = [p.sign()]; p.lines[0].onstart(); out.push(p.sign());
        p.lines[1].onstart(); p.lines[1].onend(); return [...out, p.sign(), p.said];
        """) == ["", SPEAKING, "", ["One.", "Two."]]


@needs_node
def test_the_phones_own_voice_shows_the_same():
    """A reading cut off reports its end late: that must not end the sign of the next one."""
    assert run("""
        const p = open(); p.reply("One."); p.lines[0].onstart(); const out = [p.sign()];
        p.reply("Two."); p.lines[1].onstart(); p.lines[0].onerror(); out.push(p.sign());
        p.lines[1].onerror(); return [...out, p.sign()];""") == [SPEAKING, SPEAKING, ""]


@needs_node
def test_a_call_that_pauses_the_voice_stops_the_sign_until_it_goes_on():
    assert run("""
        const p = open({ voice: true }); p.reply("One."); await p.give(); p.player.pause();
        await p.wait(0); const out = [p.sign()]; await p.player.play(); out.push(p.sign());
        p.player.pause(); p.reply("Two."); await p.wait(0);  // its pause is told late
        return [...out, p.sign()];""") == ["", SPEAKING, READY]


@needs_node
def test_the_mic_takes_over_from_a_reading():
    assert run("""
        const p = open({ voice: true }); p.reply("One."); await p.give(); const a = p.sign();
        await p.tap(); return [a, p.sign(), p.state().note];""") == [SPEAKING, "", "Listening."]


def test_the_message_bar_has_the_sign_hidden_with_its_stop(client):
    c, _, _ = client
    for page in ("/timeline", "/setup/Plug-1"):
        bar = c.get(page).text.split('<footer class="msgbar">')[1]
        row = bar[bar.index('id="reading"') :].split("</p>")[0]
        assert row.startswith('id="reading" hidden>') and 'class="words"' in row, page
        assert 'type="button"' in row and ">Stop</button>" in row, page
