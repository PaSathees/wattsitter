"""A reply as the voice reads it aloud: units in words, no marks, and a short list said
as one sentence, the way a person would say it."""

import pytest

from wattsitter.web.fmt import spoken


@pytest.mark.parametrize(("text", "said"), [
    ("Desk 2 uses 26 W.", "Desk 2 uses 26 watts."),
    ("It drew 1 W.", "It drew 1 watt."),
    ("The heater is 1.5 kW.", "The heater is 1.5 kilowatts."),
    ("That is 0.95 kWh a day.", "That is 0.95 kilowatt hours a day."),
    ("About 0.02 kgCO2e a month.", "About 0.02 kilograms of CO2 a month."),
    ("About 1 kg CO2e.", "About 1 kilogram of CO2."),
    ("The TV uses 1.2 kg a month.", "The TV uses 1.2 kilograms a month."),
    ("It saves LKR 5.1, or LKR 1,240 a year.", "It saves 5.1 rupees, or 1,240 rupees a year."),
    ("It saves LKR 49, about a cup of tea.", "It saves 49 rupees, about a cup of tea."),
    ("Saves LKR 1,240, or 0.95 kWh", "Saves 1,240 rupees, or 0.95 kilowatt hours."),
    ("Took 6.6 s, then 30 min, then 2 h.", "Took 6.6 seconds, then 30 minutes, then 2 hours."),
    ("Off at 01:00 → Off at 23:30", "Off at 01:00, to Off at 23:30."),
    ("Saves −0.40 kg · LKR 49", "Saves minus 0.40 kilograms, 49 rupees."),
    ("Your goal is 5.5 kg of CO2e.", "Your goal is 5.5 kilograms of CO2."),
])  # fmt: skip
def test_units_are_said_in_words(text, said):
    assert spoken(text) == said


@pytest.mark.parametrize("said", [
    "Was it on? Wait, ask Kim. 2 Sundays ago.", "In the 2020s it was 3s.", "Mon−Fri.",
    "Room 2b, bulb A19, 4h left.",
])  # fmt: skip
def test_words_that_only_look_like_units_stay(said):
    assert spoken(said) == said


def test_an_empty_item_is_dropped_and_a_line_never_ends_in_a_comma():
    assert spoken("- \n- b") == "b."
    assert spoken("ok,\nThen this;") == "ok.\nThen this."


def test_marks_go_and_every_line_ends_like_a_sentence():
    assert spoken("## Today\n**Desk 2** was on all night\n\nThat is all!") == (
        "Today.\nDesk 2 was on all night.\nThat is all!"
    )


def test_a_short_list_is_one_sentence():
    assert spoken("On now:\n- **Desk 2** 26 W\n- TV 1.2 kg\n- Fan 40 W") == (
        "On now:\nDesk 2 26 watts, TV 1.2 kilograms, and Fan 40 watts."
    )
    assert spoken("1. Open Plan\n2. Tap Do it.") == "Open Plan and Tap Do it."
    assert spoken("- Just this one") == "Just this one."
    assert spoken("- Desk 2\n- TV\n\nBoth are off") == "Desk 2 and TV.\nBoth are off."


def test_a_list_of_long_points_keeps_a_sentence_each():
    text = ("- Desk 2 was on all night, and it drew power until six.\n"
            "- The TV stayed on standby. It drew 1 W.")  # fmt: skip
    assert spoken(text) == (
        "Desk 2 was on all night, and it drew power until six.\n"
        "The TV stayed on standby. It drew 1 watt."
    )
