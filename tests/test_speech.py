"""Speech to text, measured (EV-48): set lines read into the app's own mic, and code scores
what the phone heard. Words as said and digits as written must score the same."""

import json
from datetime import UTC, datetime, timedelta

from wattsitter import speech

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
NAMES = ["Desk 2", "LG TV", "3D printer"]


def test_number_words_and_digits_read_the_same():
    said = speech.normal("Switch the Desk 2 off at 6:30.")
    assert said == ["switch", "the", "desk", "2", "off", "at", "6", "30"]
    assert speech.normal("switch the desk two off at six thirty") == said
    eleven = speech.normal("keep it on until eleven forty five")
    assert speech.normal("Keep it on until 11:45") == eleven
    assert speech.normal("at 8:05") == speech.normal("at eight oh five") == ["at", "8", "5"]


def test_decimals_said_as_words_match_the_digits():
    assert speech.normal("one point two kilowatt hours") == ["1.2", "kilowatt", "hours"]
    assert speech.normal("point three five kWh") == ["0.35", "kilowatt", "hours"]
    assert speech.normal(".35 kWh") == speech.normal("0.35 kilowatt hours")
    assert speech.normal("2.5 kg") == ["2.5", "kilograms"]
    assert speech.normal("Plug zero") == ["plug", "0"]


def test_word_errors_count_swaps_drops_and_adds_per_word_said():
    assert speech.wer("is the fan on", "is the fan on") == 0
    assert speech.wer("is the fan on", "is a fan") == 0.5  # one swap, one drop, of 4
    assert speech.wer("is the fan on", "is the fan on now now") == 0.5  # two added
    assert speech.wer("", "anything") == 0  # nothing to say: nothing to get wrong


def test_a_time_comes_through_said_any_usual_way():
    line = speech.Line("Switch the Desk 2 off at 6:30.", "Desk 2", ("6:30",))
    for heard in ("switch the desk 2 off at 6:30", "off at 6.30", "off at six thirty",
                  "off at 6:30 PM", "off at 18:30"):  # fmt: skip
        assert speech.keys_right(line, heard), heard
    assert not speech.keys_right(line, "off at 6:13")
    assert not speech.keys_right(line, "off at 6 or 30 minutes")  # not side by side


def test_a_number_must_come_through_whole():
    line = speech.Line("Why did the LG TV use 1.2 kilowatt hours?", "LG TV", ("1.2",))
    assert speech.keys_right(line, "why did the LG TV use one point two kilowatt hours")
    assert not speech.keys_right(line, "why did the LG TV use 12 kilowatt hours")
    assert speech.keys_right(speech.Line("Is it on?", "", ()), "anything")


def test_the_lines_name_every_device_and_hold_their_numbers():
    lines = speech.lines(NAMES)
    assert len(lines) == 30 and len({x.text for x in lines}) == 30
    assert {x.device for x in lines} == {*NAMES, ""}
    assert all(x.device in x.text for x in lines)
    assert all(k in x.text for x in lines for k in x.keys)
    assert sum(bool(x.keys) for x in lines) >= 12  # times and numbers, often
    assert [x.text for x in speech.lines([])] == [x.text for x in lines if not x.device]


def test_the_phone_comes_from_the_browser():
    assert speech.phone("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X)") == "iphone"
    assert speech.phone("Mozilla/5.0 (Linux; Android 10; SM-G965F)") == "android"
    assert speech.phone("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)") == "desktop"


def test_saved_lines_come_back_and_start_again_keeps_the_old_set(tmp_path):
    line = speech.lines(NAMES)[0]
    assert speech.saved(tmp_path, "iphone") == []
    speech.save(tmp_path, "iphone", line, "is the desk two on right now", NOW)
    rows = speech.saved(tmp_path, "iphone")
    assert rows == [speech.Row(line, "is the desk two on right now")]
    assert speech.saved(tmp_path, "android") == []
    speech.start_again(tmp_path, "iphone", NOW)
    assert speech.saved(tmp_path, "iphone") == []
    kept = tmp_path / "iphone-20261214-090000.jsonl"
    assert json.loads(kept.read_text())["heard"] == "is the desk two on right now"
    speech.start_again(tmp_path, "iphone", NOW)  # nothing to keep: no error


def test_the_summary_scores_each_part_and_shows_the_worst_lines():
    names = ["Desk 2"]
    good = speech.Line("Is the Desk 2 on right now?", "Desk 2", ())
    timed = speech.Line("Switch the Desk 2 off at 6:30.", "Desk 2", ("6:30",))
    plain = speech.Line("Which device used the most this week?", "", ())
    rows = [speech.Row(good, "is the desk 2 on right now"),
            speech.Row(timed, "switch the desk to off at 6:13"),
            speech.Row(plain, "which device used the most this week")]  # fmt: skip
    s = speech.summary(rows, names)
    assert (s.lines, s.keys, s.devices) == (3, (0, 1), (1, 2))
    assert 0 < s.wer < 0.1
    assert [r.line for r in s.worst] == [timed]  # the perfect lines are not listed
    assert speech.summary([], names).wer == 0


def test_the_device_is_found_as_the_app_finds_it():
    """The app finds a device only by its name as written; "desk two" for "Desk 2" is
    missed. The score shows it, so the fix can be measured."""
    line = speech.Line("Is the Desk 2 on right now?", "Desk 2", ())
    assert speech.found(line, "is the desk 2 on", ["Desk 2"]) is True
    assert speech.found(line, "is the desk two on", ["Desk 2"]) is False
    assert speech.found(speech.Line("Hi", "", ()), "hi", ["Desk 2"]) is None


def test_the_same_words_just_saved_are_seen(tmp_path):
    line = speech.lines(NAMES)[0]
    assert not speech.just_saved(tmp_path, "iphone", "hi", NOW)  # nothing saved yet
    speech.save(tmp_path, "iphone", line, "hi", NOW)
    soon = NOW + speech.SAME_SEND - timedelta(seconds=1)
    assert speech.just_saved(tmp_path, "iphone", "hi", soon)
    assert not speech.just_saved(tmp_path, "iphone", "hello", soon)
    assert not speech.just_saved(tmp_path, "iphone", "hi", NOW + speech.SAME_SEND)
