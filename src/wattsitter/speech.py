"""Speech to text, measured (EV-48). The owner reads set lines into the app's own mic, and
code scores what the phone heard, so a change to the mic can be judged by numbers.

The lines are built from the house's own device names, with times and amounts in them, as
the owner would ask. Three scores: words right (1 minus the word error rate: swaps, drops
and adds per word said), numbers and times right (each must come through whole), and
devices found (as the app finds them: by the name as written). Words as said and digits as
written score the same: "six thirty" is "6:30". Each phone's lines are kept as one JSON
line each in the data folder, on the hub only.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from wattsitter.words import named

TIMES = ("6:30", "11:45", "7:15", "9:40", "5:50", "10:25", "8:05")
AMOUNTS = ("1.2", "0.35", "2.5", "3.75")
DEVICE_LINES = (  # {d}: a device; {t}: a time; {x}: an amount
    "Is the {d} on right now?",
    "How much did the {d} use this week?",
    "Switch the {d} off at {t}.",
    "Turn the {d} on at {t} on weekdays.",
    "Why did the {d} use {x} kilowatt hours yesterday?",
    "What does the {d} cost me a month?",
    "Keep the {d} on until {t} tonight.",
)
OTHER_LINES = ("Did I save {x} kilograms of carbon this month?",
               "Which device used the most this week?")  # fmt: skip
COUNT = 30  # lines in a set: about 5 minutes of reading
HEARD_MAX = 1000  # characters: the message box holds no more (_msgbar.html)
SAME_SEND = timedelta(seconds=10)  # the same words again this soon: a double tap, not a line
WORST = 5  # lines shown under the scores

ONES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split())}  # fmt: skip
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
UNITS = {"kwh": ["kilowatt", "hours"], "kg": ["kilograms"]}  # as written -> as said


@dataclass(frozen=True)
class Line:
    text: str  # what the owner reads
    device: str  # the device it names; "" for none
    keys: tuple[str, ...]  # the times and amounts that must come through: "6:30", "1.2"


@dataclass(frozen=True)
class Row:
    line: Line
    heard: str  # what the phone typed


@dataclass(frozen=True)
class Summary:
    lines: int
    wer: float  # word errors per word said, over all lines; 0 is perfect
    keys: tuple[int, int]  # lines with every time and amount right, of lines that have any
    devices: tuple[int, int]  # lines whose device the app found, of lines that name one
    worst: list[Row]  # up to WORST lines with a miss, the most words wrong first


def lines(names: Sequence[str]) -> list[Line]:
    """The set to read: each device in several lines, then two about the house. Every line
    is new, so a set of one or two devices is shorter than COUNT."""
    out: list[Line] = []
    for i in range(len(DEVICE_LINES) * 20 if names else 0):
        tpl, d = DEVICE_LINES[i % len(DEVICE_LINES)], names[i % len(names)]
        t, x = TIMES[(i // len(DEVICE_LINES) + i) % len(TIMES)], AMOUNTS[i // 7 % len(AMOUNTS)]
        line = Line(tpl.format(d=d, t=t, x=x), d,
                    tuple(v for k, v in (("{t}", t), ("{x}", x)) if k in tpl))  # fmt: skip
        if line.text not in {o.text for o in out}:
            out.append(line)
        if len(out) == COUNT - len(OTHER_LINES):
            break
    x = AMOUNTS[0]
    return out + [Line(o.format(x=x), "", (x,) if "{x}" in o else ()) for o in OTHER_LINES]


def normal(text: str) -> list[str]:
    """The words of text, made comparable: lower case, no marks, numbers as digits ("two"
    and "2", "point three five" and ".35"), a time's hour and minute as two words."""
    t = re.sub(r"(?<![\d.])\.(\d)", r"0.\1", text.lower())  # .35 -> 0.35
    t = re.sub(r"(\d{1,2}):(\d{2})", r"\1 \2", t)  # 6:30 -> 6 30
    raw = re.findall(r"\d+(?:\.\d+)?|[a-z]+(?:'[a-z]+)?", t)
    out: list[str] = []
    i = 0
    while i < len(raw):
        w = raw[i]
        if w in UNITS:
            out += UNITS[w]
        elif w == "point" and i + 1 < len(raw) and raw[i + 1] in ONES:  # "point three five"
            digits = []
            while i + 1 < len(raw) and ONES.get(raw[i + 1], 10) < 10:
                i += 1
                digits.append(str(ONES[raw[i]]))
            whole = out.pop() if out and out[-1].isdigit() else "0"
            out.append(f"{whole}.{''.join(digits)}")
        elif w == "oh" and out and out[-1].isdigit() and i + 1 < len(raw) and raw[i + 1] in ONES:
            pass  # "eight oh five": the oh is a zero in a time, which digits drop
        elif w in TENS:
            unit = ONES.get(raw[i + 1], 10) if i + 1 < len(raw) else 10
            out.append(str(TENS[w] + unit) if 0 < unit < 10 else str(TENS[w]))
            i += 1 if 0 < unit < 10 else 0
        elif w in ONES:
            out.append(str(ONES[w]))
        elif w.isdigit():
            out.append(str(int(w)))
        elif w != "o'clock":
            out.append(w)
        i += 1
    return out


def _edits(ref: list[str], hyp: list[str]) -> int:
    """Swaps, drops and adds that turn ref into hyp (Levenshtein distance, by word)."""
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[-1]


def wer(said: str, heard: str) -> float:
    """Word error rate: the edits from what was said to what was heard, per word said."""
    ref = normal(said)
    return _edits(ref, normal(heard)) / len(ref) if ref else 0.0


def keys_right(line: Line, heard: str) -> bool:
    """Did every time and amount come through whole? A time may come as 6:30, 6.30, six
    thirty or 18:30; an amount only as itself ("1.2", not "12")."""
    got = normal(heard)
    for key in line.keys:
        if ":" not in key:
            if normal(key)[0] not in got:
                return False
            continue
        h, mm = key.split(":")
        hours = {str(int(h)), str(int(h) + 12)}
        pairs = zip(got, got[1:], strict=False)
        if not (any(a in hours and b == str(int(mm)) for a, b in pairs)
                or any(f"{hh}.{mm}" in got for hh in hours)):  # fmt: skip
            return False
    return True


def found(line: Line, heard: str, names: Sequence[str]) -> bool | None:
    """Did the app find the line's device in what was heard (words.named, as a chat does)?
    None: the line names none."""
    return line.device in named(heard, names) if line.device else None


def summary(rows: Sequence[Row], names: Sequence[str]) -> Summary:
    said = sum(len(normal(r.line.text)) for r in rows)
    edits = sum(_edits(normal(r.line.text), normal(r.heard)) for r in rows)
    keyed = [keys_right(r.line, r.heard) for r in rows if r.line.keys]
    devs = [f for r in rows if (f := found(r.line, r.heard, names)) is not None]
    missed = [r for r in rows if wer(r.line.text, r.heard) or not keys_right(r.line, r.heard)
              or found(r.line, r.heard, names) is False]  # fmt: skip
    worst = sorted(missed, key=lambda r: -wer(r.line.text, r.heard))[:WORST]
    return Summary(len(rows), edits / said if said else 0.0, (sum(keyed), len(keyed)),
                   (sum(devs), len(devs)), worst)  # fmt: skip


def phone(user_agent: str) -> str:
    """Which kind of phone read the lines, from the browser's name: iphone, android or
    desktop. Each keeps its own set."""
    if "iPhone" in user_agent or "iPad" in user_agent:
        return "iphone"
    return "android" if "Android" in user_agent else "desktop"


def _file(folder: Path, phone: str) -> Path:
    return folder / f"{phone}.jsonl"


def saved(folder: Path, phone: str) -> list[Row]:
    """The phone's lines read so far, in order."""
    f = _file(folder, phone)
    rows = [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []
    return [Row(Line(r["said"], r["device"], tuple(r["keys"])), r["heard"]) for r in rows]


def save(folder: Path, phone: str, line: Line, heard: str, now: datetime) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    row = {"said": line.text, "device": line.device, "keys": list(line.keys), "heard": heard,
           "at": now.isoformat()}  # fmt: skip
    with _file(folder, phone).open("a") as f:
        f.write(json.dumps(row) + "\n")


def just_saved(folder: Path, phone: str, heard: str, now: datetime) -> bool:
    """Were these words the last saved, under SAME_SEND ago? Then this is a second tap on
    Send, not a new line."""
    f = _file(folder, phone)
    last = f.read_text().splitlines()[-1] if f.exists() else ""
    if not last:
        return False
    row = json.loads(last)
    return row["heard"] == heard and now - datetime.fromisoformat(row["at"]) < SAME_SEND


def start_again(folder: Path, phone: str, now: datetime) -> None:
    """A new set: the old one is kept under its end time, never deleted."""
    if (f := _file(folder, phone)).exists():
        f.rename(folder / f"{phone}-{now:%Y%m%d-%H%M%S}.jsonl")
