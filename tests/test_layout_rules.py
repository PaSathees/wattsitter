"""One layout everywhere. A row's text never gets squeezed by its buttons; a chart's
i button sits beside its title; every Back link looks the same; the Log tab has a log icon."""

import json
import re
import shutil
import subprocess  # noqa: S404 (runs node on our own file)
from pathlib import Path

import pytest

from tests import test_plan_web as plan_t
from tests.test_activity import flat
from tests.test_patterns_web import fill
from wattsitter import voice
from wattsitter.web import deps, icons

WEB = Path(deps.__file__).parent
CSS = (WEB / "static" / "app.css").read_text()
COMPONENTS = (WEB / "static" / "components.css").read_text()
CHAT_JS = (WEB / "static" / "chat.js").read_text()


def test_logs_have_a_log_icon_not_a_pulse(client):
    c, _, _ = client
    page = flat(c.get("/insights").text)
    top = page.split('<a class="tab" href="/activity"')[1].split("</a>")[0]
    side = page.split('class="nav nav-end"')[1].split("</a>")[0]
    for link in (top, side):
        assert icons.PATHS["log"] in link and icons.PATHS["activity"] not in link


def test_a_rows_text_keeps_a_minimum_width_and_its_buttons_wrap_below():
    rule = CSS.split("/* F13 rows")[1].split("}")[0]
    for row in (".row", ".done-row", ".trow", ".hrow", ".notice", ".change-row"):
        assert f"{row} > .main" in rule, row
    assert "flex: 1 1 var(--text-min)" in rule
    assert re.search(r"--text-min:\s*\d+px", CSS)
    wrap = CSS.split("/* F13 wrap")[1].split("}")[0]
    assert "flex-wrap: wrap" in wrap and ".done-row" in wrap and ".rows .row" in wrap


def test_each_chart_head_keeps_its_i_button_beside_the_title(client):
    c, _, _ = client
    fill()
    page = flat(c.get("/patterns").text)
    assert page.count('<div class="pt-head"><h3>') == 6
    assert page.count('</h3><span class="pt-tools">') == 6  # the i and the table, after it
    assert page.count('<details class="pt-info pt-nums">') == 6


def test_every_back_link_looks_the_same():
    for page in sorted((WEB / "templates").glob("*.html")):
        for link in re.findall(r"<a [^>]*>[^<]*(?:<span[^>]*>‹</span>)?\s*Back</a>",
                               page.read_text()):  # fmt: skip
            assert link.startswith('<a class="back" '), (page.name, link)
            assert '<span aria-hidden="true">‹</span> Back</a>' in link, (page.name, link)
    rules = [r for r in re.findall(r"([^{}]*\.back\b[^{]*)\{", CSS) if ".back" in r]
    assert len(rules) == 1, rules  # one rule styles every Back link


def test_a_done_timer_move_says_what_and_when_on_their_own_lines(home):
    c, *_ = home
    plan_t.tap(c, 1, "do")
    p = flat(plan_t.page(c))
    row = p[p.index('<p class="grp" id="earlier">Earlier</p>') :].split("</section>")[0]
    caption = row.split('<span class="caption lines">', 1)[1].split("</span></span>")[0]
    assert "→" not in caption and "·" not in caption
    assert '<span class="said">On at 07:30, was 06:00</span>' in caption
    assert caption.endswith("<span>Done 02 Nov")  # no undo line: the button goes when it ends
    assert 'aria-label="Undo, until Tue 03 Nov 07:00"' in row  # a screen reader still hears it


def test_phone_rows_keep_their_right_side_in_one_piece():
    """At 320 px: a device row keeps one line for the name (watts over the switch), a
    setting's value keeps its lock, and a choice's label never breaks."""
    assert re.search(r"\.devlist \.row \{[^}]*flex-wrap: nowrap", CSS)
    assert re.search(r"\.devlist \.row > \.end \{[^}]*flex-direction: column", CSS)
    assert re.search(r"\.row > \.end \{[^}]*display: flex", CSS)
    pick = CSS.split(".seg.pick label {")[1].split("}")[0]
    assert "white-space: nowrap" in pick and "padding: 0 8px" in pick


def test_no_text_box_is_under_16_px_so_an_iphone_never_zooms_in():
    """iPhone Safari zooms the page into any box with text under 16 px, and the page jumps."""
    for box in (".in {", ".settings .input {", ".field {", ".pt-date {", ".signin-card input {",
                "footer.msgbar textarea {"):  # fmt: skip
        rule = (CSS + COMPONENTS).split(box)[1].split("}")[0]
        size = re.search(r"font: \d+ (\d+)px", rule)
        assert size and int(size[1]) >= 16, box


def test_a_chat_holds_still_while_typing_on_a_phone():
    """The chat is pinned to the part of the screen the keyboard leaves, and the tab bar
    hides while the message box is in use, so nothing jumps."""
    page = CSS.split("body.chat-page {")[1].split("}")[0]
    assert "position: fixed" in page and "top: var(--seen-top, 0)" in page
    assert re.search(r"body\.chat-page\.typing \.tabbar \{[^}]*display: none", CSS)


def test_an_icon_only_filter_or_tab_is_a_round_chip_with_a_full_touch_area():
    """On a phone the Timeline's filters and Insights' tabs show icons, the chosen one with
    its name too. The bell (44 px) must not stretch them into tall ovals: the row centres
    them, an icon-only one is a 36 px circle, and its tap area still reaches 44 px."""
    assert re.search(r"\.icon-row \{[^}]*align-items: center", CSS)
    phone = CSS.split("/* On a phone an icon row shows icons")[1].split("\n}\n")[0]
    one = r"\.icon-row > a:not\(\.row-ic\)"
    assert re.search(one + r":not\(\[aria-current\]\) \{[^}]*width: 36px; height: 36px", phone)
    assert re.search(one + r"::after \{[^}]*inset: -4px", phone)
    assert re.search(r"\.icon-row > a:not\(\[aria-current\]\) \.lbl \{[^}]*clip-path", phone)


def test_an_icon_row_stays_one_line_so_the_bell_never_drops():
    """A chosen filter shows its name, so the row grows. It scrolls sideways instead of
    wrapping, which kept pushing the bell down to a line of its own."""
    assert CSS.count(".chips {") == 1  # one rule, so a later copy cannot undo nowrap
    row = re.search(r"\.icon-row \{[^}]*\}", CSS)
    assert row and "flex-wrap: nowrap" in row.group()


def test_the_timeline_filters_are_bare_icons_with_no_outline():
    chip = re.search(r"\.tl-filters \.chip \{[^}]*\}", CSS)
    assert chip and "border: 0" in chip.group() and "1px solid" not in chip.group()


def test_your_side_of_a_chat_is_on_the_right():
    """Your words sit on the right, the agents' on the left, as in a messages app."""
    you = re.search(r"\.turn\.you \{[^}]*\}", CSS)
    assert you and "flex-direction: row-reverse" in you.group()
    body = re.search(r"\.turn\.you \.turn-body \{[^}]*\}", CSS)
    assert body and "align-items: flex-end" in body.group()
    # every bubble in a chat is set to the left ("align-self", which beats align-items), so
    # your bubble needs its own rule after that one, or it sits left under "You" on the right
    every = CSS.index(".turn-body > .bubble {")
    yours = re.search(r"\.turn-body > \.bubble\.owner \{[^}]*\}", CSS)
    assert yours and yours.start() > every and "align-self: flex-end" in yours.group()


def test_a_tap_on_send_or_the_mic_keeps_the_box_in_focus():
    """While you type on a phone the tab bar hides. A tap on Send took the focus away first,
    so the tab bar came back, the bar moved up, and the tap missed Send."""
    assert 'form.querySelectorAll("button").forEach' in CHAT_JS
    assert '.addEventListener("mousedown", (e) => e.preventDefault())' in CHAT_JS


def _block(start):
    """A handler's body in chat.js, from its first line to its closing line."""
    return CHAT_JS[CHAT_JS.index(start) :].split("\n  });")[0]


def test_read_aloud_keeps_a_number_with_a_point_whole():
    """Splitting at every "." read "1.2 kg" as "1" and "2 kg". Pieces end at a sentence end
    or a line, using the very pattern chat.js uses. No lookbehind: Safari before 16.4 does
    not know it, and the whole of chat.js failed to load there."""
    assert "(?<" not in CHAT_JS
    js = re.search(r"text\.match\(/(.+?)/gm\)", CHAT_JS)
    assert js
    said = "Uses 1.2 kg a month. Off at 23:00!\nOn at 06:00\n\nThat is all."
    parts = [p.strip() for p in re.findall(js.group(1), said, re.M) if p.strip()]
    assert parts == ["Uses 1.2 kg a month.", "Off at 23:00!", "On at 06:00", "That is all."]


def test_read_aloud_reads_the_spoken_words_of_a_reply():
    """The page gives each reply's words to say (units in words); the shown text is a
    fallback, read with its lines, not as textContent ("26 WTV")."""
    assert "say(said.dataset.say || said.innerText)" in CHAT_JS
    assert "said.textContent" not in CHAT_JS


def test_the_voice_wakes_on_a_tap_an_iphone_counts():
    """An iPhone speaks only after a tap that counts as one: the end of a touch, not
    pointerdown. Woken on pointerdown, read aloud stayed silent after a page load until the
    speaker was toggled. An empty line may not count, so it says a silent space."""
    assert 'addEventListener("click", wake, { capture: true, once: true,' in CHAT_JS
    assert '"pointerdown", wake' not in CHAT_JS
    assert re.search(r'new SpeechSynthesisUtterance\(" "\);\s*\w+\.volume = 0;', CHAT_JS)
    assert re.search(r'form\.addEventListener\("submit", \(\) => \{ wake\(\);', CHAT_JS)


def test_the_mic_and_a_new_message_stop_a_reply_being_read():
    """The mic heard the reply being read; an old reply talked over a new question."""
    assert "hush()" in _block('mic.addEventListener("click"')
    assert re.search(r'form\.addEventListener\("submit", \(\) => \{[^}]*hush\(\)', CHAT_JS)


def test_every_animation_has_its_keyframes():
    """The typing dots used ws-blink after its keyframes were cut (#44), so they stood
    still while the owner waited."""
    css = "\n".join(f.read_text() for f in (WEB / "static").glob("*.css"))
    used = set(re.findall(r"animation:\s*([\w-]+)", css)) - {"none"}
    made = set(re.findall(r"@keyframes\s+([\w-]+)", css))
    assert used and used <= made, used - made


def test_the_wait_shows_each_step_with_the_current_one_moving():
    """Steps pile up as a list in the waiting bubble: the newest turns, the rest are done.
    The whole list comes each time, so a reconnect that sends it again shows it once."""
    reply = (WEB / "templates" / "_reply.html").read_text()
    assert '<ol class="live-steps" sse-swap="step" hx-swap="innerHTML"></ol>' in reply
    assert "note=step" not in reply  # no longer squeezed beside the name
    assert re.search(r"\.live-steps li:last-child::before \{[^}]*animation: ws-spin", CSS)


def test_the_live_steps_leave_the_run_pages_steps_alone():
    """The chat's list was first called .steps, the run page's card's class, and its rule
    took that card's padding away."""
    assert len(re.findall(r"^\.steps \{", CSS, re.M)) == 1  # the run page's own


def test_a_new_step_moves_nothing():
    """The ring was 4 px wider than a done dot (its border outside), so text shifted; the
    dots were 1 px taller than a step line, so the bubble shrank at the first step; the
    ring sits by the first line of a long step."""
    dot = re.search(r"\.live-steps li::before \{[^}]*\}", CSS)
    assert dot and "box-sizing: border-box" in dot.group() and "margin-top: 5px" in dot.group()
    line = re.search(r"\.live-steps li \{[^}]*\}", CSS)
    assert (
        line and "line-height: 20px" in line.group() and "align-items: flex-start" in line.group()
    )
    dots = re.search(r"\.pending \.dots \{[^}]*\}", CSS)  # a block, not on a text line
    assert dots and "display: flex" in dots.group() and "height: 20px" in dots.group()


def test_every_hint_fits_beside_the_speaker_and_the_mic():
    """At 320 px the box has room for about 14 letters ("Ask Wattsitter"); a longer hint,
    like "Ask about MacBook charger", was cut off with no dots."""
    code = "\n".join((WEB / f).read_text() for f in ("chat.py", "timeline.py"))
    hints = re.findall(r'"hint": (?:f?"([^"]*)"(?: if \w+ else "([^"]*)")?)', code)
    found = [h for pair in hints for h in pair if h]
    assert len(found) >= 3 and all(len(h) <= len("Ask Wattsitter") for h in found), found


def test_replies_are_read_in_the_hubs_voice_when_it_has_one():
    """ADR-015: each piece is fetched from /voice while the one before plays, through one
    audio player that the first tap unlocks (an iPhone plays only after a tap)."""
    assert "form.dataset.voice" in CHAT_JS and 'fetch("/voice"' in CHAT_JS
    assert "new Audio()" in CHAT_JS and CHAT_JS.count("new Audio(") == 1  # one player
    assert re.search(r'player\.src = "/static/hush\.wav";\s*player\.play\(\)', CHAT_JS)
    assert (WEB / "static" / "hush.wav").read_bytes()[:4] == b"RIFF"


def test_the_phone_voice_reads_on_when_the_hubs_fails_or_is_slow():
    """A piece that fails, or takes over 6 s, and the rest go to the phone's own voice; the
    speaker button's tip says so. The hub gives up first (voice.WAIT_S), with a 503."""
    assert "VOICE_WAIT_MS = 6000" in CHAT_JS and voice.WAIT_S * 1000 < 6000
    assert CHAT_JS.count("toPhone(parts.slice(i))") >= 2  # a failed fetch, a failed play
    to_phone = re.search(r"const toPhone = \(parts\) => \{[^}]*\}", CHAT_JS)
    assert to_phone and "speak.title = " in to_phone.group()
    assert 'await player.play();\n        if (speak) speak.removeAttribute("title");' in CHAT_JS


def test_a_redrawn_page_stops_the_chat_before_it():
    """A tap on a boosted form redraws the page, and htmx runs chat.js again. The copy
    before must stop, or a reply plays twice and Stop cannot reach the old player."""
    assert "if (window.wattsitterLeave) window.wattsitterLeave();" in CHAT_JS
    assert "window.wattsitterLeave = retire;" in CHAT_JS
    page_wide = len(re.findall(r"document(?:\.body)?\.addEventListener\(", CHAT_JS))
    assert page_wide == CHAT_JS.count("signal: leave.signal") == 5  # each ended by retire()
    assert "if (!form.isConnected) { retire(); return; }" in _block("// a finished reply arrived")


def test_the_first_tap_never_cuts_a_reply_short():
    """Where sound plays before any tap (Android, desktop), the first tap must not swap the
    silence in over a reply being read."""
    idle_only = r"if \(player && player\.paused\) \{[^\n]*\n\s*player\.src = \"/static/hush"
    assert re.search(idle_only, CHAT_JS)


def test_a_stop_also_stops_the_pieces_being_made():
    hush = re.search(r"const hush = \(\) => \{[^}]*\}", CHAT_JS)
    assert hush and "making.forEach((c) => c.abort())" in hush.group()


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
@pytest.mark.parametrize(("text", "want"), [
    ("Desk 2 uses 26 watts.\nIt is 1.2 kg a day! Fine?",
     ["Desk 2 uses 26 watts.", "It is 1.2 kg a day!", "Fine?"]),
    ("a, " * 150 + "end", None),  # 455 characters, no full stop: cut at commas
    ("x" * 700, None),  # no comma, no space: cut anyway
])  # fmt: skip
def test_a_reply_is_read_in_pieces_the_hub_will_take(text, want):
    """Each piece fits /voice (voice.TEXT_MAX), so a long line no longer switches voices."""
    code = re.search(r"  const PIECE_MAX.*?\n  const pieces = .*?;\n", CHAT_JS, re.S)
    assert code
    run = f"{code.group()}\nconsole.log(JSON.stringify(pieces({json.dumps(text)})));"
    got = json.loads(subprocess.run(["node", "-e", run], capture_output=True, text=True,
                                    check=True).stdout)  # fmt: skip
    assert all(0 < len(p) <= voice.TEXT_MAX for p in got)
    assert "".join(got).replace(" ", "") == text.replace(" ", "").replace("\n", "")
    if want:
        assert got == want


def test_one_hush_stops_both_voices():
    """The mic, a new message and the speaker button stop the hub's audio and the phone's."""
    hush = re.search(r"const hush = \(\) => \{[^}]*\}", CHAT_JS)
    assert hush and "player.pause()" in hush.group() and "voice.cancel()" in hush.group()
    assert "voice.cancel()" not in CHAT_JS.replace(hush.group(), "")  # only through hush


def test_a_screen_reader_hears_a_reply_once_when_it_is_done():
    """VoiceOver on an iPhone read a reply as it streamed in, then again when done: the chat
    was a live region, and it ignores aria-busy. Now the chat is not live, and the finished
    reply's spoken words go to one status line in the message bar, read aloud or not."""
    for name in ("timeline.html", "chat.html"):
        page = (WEB / "templates" / name).read_text()
        assert '<div class="chat" id="chat">' in page, name
    bar = (WEB / "templates" / "_msgbar.html").read_text()
    assert '<p class="sr" id="told" role="status"></p>' in bar
    heard = _block('if (told) document.body.addEventListener("htmx:load"')
    assert "tell(reply.dataset.say || reply.innerText)" in heard
    assert CHAT_JS.index("const told = ") < CHAT_JS.index("if ((voice || player) && speak)")
    assert 'tell("No answer came.")' in CHAT_JS


def test_a_tap_on_a_draft_and_the_draft_itself_are_heard_too():
    """A draft, and what Do it or Drop did, are cards with no spoken words (data-say). Once
    the chat stopped being live, VoiceOver said nothing after Do it."""
    heard = _block('if (told) document.body.addEventListener("htmx:load"')
    assert 'else if (el.matches("#chat section.card")) tell(el.innerText)' in heard


def test_the_status_line_empties_so_a_swipe_and_a_repeat_work():
    """The hidden line stayed in the reading order with the last reply, so a swipe to the
    message bar read it again; and the same words twice were no change, so not read.
    tell() empties it first, says it a moment later, then empties it again. Words that
    come together (a reply and its draft) are said together."""
    tell = re.search(r"const tell = \(text\) => \{.*?\n  \};", CHAT_JS, re.S)
    assert tell, "tell() is missing"
    body = tell.group()
    assert body.index('told.textContent = "";') < body.index("told.textContent = soon;")
    assert "clearTimeout(toldAt)" in body and "soon = soon ? `${soon}\\n${text}` : text" in body
    assert re.search(r"setTimeout\(\(\) => \{ told\.textContent = \"\"; \}, TOLD_MS\)", body)
    assert re.search(r"const TOLD_MS = \d+;", CHAT_JS)
    assert CHAT_JS.count("told.textContent = ") == 3  # only in tell()


def test_a_screen_reader_hears_when_an_answer_starts():
    """After Send there was silence until the reply (up to 12 s on the hub)."""
    assert re.search(r"if \(waiting && !late\) \{[^}]*tell\(\"Thinking it over\.\"\)", CHAT_JS)


def test_send_keeps_the_focus_while_an_answer_is_on_its_way():
    """A disabled button drops the focus, so after Send VoiceOver jumped to the page's top.
    Send is marked aria-disabled instead, and a tap or Enter while waiting sends nothing."""
    assert "send.disabled" not in CHAT_JS
    assert 'send.setAttribute("aria-disabled", String(Boolean(waiting)))' in CHAT_JS
    wait = _block('form.addEventListener("htmx:beforeRequest"')
    assert "blocked()" in wait and "e.preventDefault()" in wait
    assert 'const blocked = () => send.getAttribute("aria-disabled") === "true"' in CHAT_JS
    assert re.search(r'\.msgbar \.round\[aria-disabled="true"\] \{[^}]*opacity', CSS)


def test_an_emptied_box_is_never_called_invalid():
    """VoiceOver said "Invalid data" after each Send: the box was required, and emptying it
    after a send made it invalid. It also said "Required" on the box. The box is not
    required now; the guard before a request stops an empty one, and the hub says 422."""
    bar = (WEB / "templates" / "_msgbar.html").read_text()
    box = re.search(r"<textarea[^>]*>", bar)
    assert box and "required" not in box.group()
    wait = _block('form.addEventListener("htmx:beforeRequest"')
    assert "blocked()" in wait and "e.preventDefault()" in wait


def test_a_send_that_cannot_go_stops_before_every_other_submit_step():
    """An empty Send, or one while waiting, still fired submit: the starters and the recent
    chats went, and read aloud stopped, though nothing was sent. The required box had
    stopped it before submit. Now one listener, first of all, stops it there, and an
    empty box gets the focus (the keyboard opens; VoiceOver says "Message")."""
    blocked = r"const blocked = \(\) =>[^;]*aria-disabled[^;]*!box\.value\.trim\(\)"
    assert re.search(blocked, CHAT_JS)
    first = 'form.addEventListener("submit", (e) => {  // first: a send that cannot go'
    assert CHAT_JS.index(first) < CHAT_JS.index('form.addEventListener("submit", () => { follow')
    stop = _block(first)
    assert (
        "if (!blocked() && !talking()) return;" in stop and "e.stopImmediatePropagation();" in stop
    )
    assert "box.focus()" in stop and "{ capture: true }" in CHAT_JS[CHAT_JS.index(first) :][:600]
    wait = _block('form.addEventListener("htmx:beforeRequest"')
    assert "blocked()" in wait  # and htmx checks it too


def test_the_same_reply_twice_is_read_both_times():
    """Read aloud skipped a reply with the same words as the one before ("Hi" twice): it
    matched text, to keep a redraw from reading a reply again. Now the stream marks each
    new reply (data-fresh), and only marked replies are read and told; a redraw renders
    replies unmarked."""
    assert "text === last" not in CHAT_JS and "let last" not in CHAT_JS
    assert 'querySelector("[data-say]")' not in CHAT_JS
    assert CHAT_JS.count('el.matches("[data-fresh]") ? el : el.querySelector("[data-fresh]")') == 2


def test_a_mic_that_fails_says_why_and_tries_british_english_once():
    """Every mic failure said "Could not use the mic. Type instead.", so a missing speech
    service, a blocked mic and an English the recogniser lacks (en-LK) looked the same.
    Now the note says why, a screen reader hears it, and an English it lacks tries en-GB."""
    err = re.search(r"e\.onerror = \(err\) => \{.*?\n    \};", CHAT_JS, re.S)
    assert err
    body = err.group()
    assert 'err.error === "language-not-supported" && lang !== "en-GB"' in body
    assert 'lang = "en-GB";' in body and "round();" in body
    said = "oops(MIC_WHY[err.error] || `Could not use the mic (${err.error}). Type instead.`)"
    assert said in body
    for code in ("not-allowed", "service-not-allowed", "audio-capture", "network",
                 "language-not-supported"):  # fmt: skip
        assert f'"{code}": "' in CHAT_JS, code
    assert re.search(r"let lang = \(navigator\.languages", CHAT_JS)
    oops = re.search(r"const oops = \(why\) => \{.*?\n  \};", CHAT_JS, re.S)
    assert oops and "tell(why)" in oops.group() and "note.hidden = false" in oops.group()
    assert "Could not use the mic. Type instead." not in CHAT_JS  # cut off at 320 px


def test_a_retry_the_phone_refuses_asks_for_a_tap_not_says_blocked():
    """The British English retry starts with no tap. A phone may refuse that as
    "not-allowed", which then said the mic was blocked: it is not, it needs a tap."""
    err = re.search(r"e\.onerror = \(err\) => \{.*?\n    \};", CHAT_JS, re.S)
    assert err
    assert '(before || again) && err.error === "not-allowed"' in err.group()
    assert "again = true;" in err.group()


def test_a_link_to_a_post_or_a_why_answer_opens_the_page_there():
    """Why? on a question already explained links to its answer, which may be far above."""
    found = re.search(r"const shown = /(.+?)/\.test\(location\.hash\)", CHAT_JS)
    assert found
    for link, there in (("#n-12", True), ("#why-3", True), ("#chat", False), ("#why-", False)):
        assert bool(re.search(found[1], link)) is there, link


def test_no_link_opens_the_timeline_at_the_top_of_its_chat():
    """A link to #chat scrolled to where the chat starts, so in a long one the newest message
    was below the screen. With no # the page opens at the newest message by itself."""
    src = Path(__file__).parent.parent / "src/wattsitter"
    code, pages = list(src.rglob("*.py")), list(src.rglob("*.html"))
    assert code and [f.name for f in code if "#chat" in f.read_text()] == []
    assert pages and [f.name for f in pages if re.search(r'href="[^"]*#chat"', f.read_text())] == []


def test_the_box_gets_its_own_hint_back_after_the_mic():
    """ "Tap the mic to go on." stayed in the empty box for the whole visit."""
    assert "const HINT = box.placeholder;" in CHAT_JS
    tap = re.search(r'mic\.addEventListener\("click", \(\) => \{.*?\n  \}\);', CHAT_JS, re.S)
    assert tap and "box.placeholder = HINT;" in tap.group()
    stop = re.search(r"const stop = \(\) => \{.*?\n  \};", CHAT_JS, re.S)
    assert stop and "box.placeholder = HINT;" not in stop.group()  # pause() sets it after
    assert 'form.addEventListener("submit", () => { stop(); box.placeholder = HINT; });' in CHAT_JS
