"""The hub's ears (ADR-016): a clip recorded on the page turned into words by Whisper, with
no audio leaving the home and nothing kept.

Whisper runs in its own container (compose.yaml "ears"), so a bad recording can only break
that one. The app sends the clip and the home's device names, which Whisper takes as a
hint: without them "PeoTV box" came back as "PR2 box". The owner checks the words in the
message box before Send.
"""

import json
import re
import urllib.error
import urllib.request
from collections.abc import Sequence
from urllib.parse import quote

CLIP_MAX = 4_000_000  # bytes: over a minute from any phone, the longest clip heard
HINT_MAX = 2000  # characters of device names
TEXT_MAX = 1000  # characters: the message box holds no more (_msgbar.html)
WAIT_S = 20.0

# A time said after one of these words, heard with a dot or with nothing in the middle. Not
# an amount ("at 940 watts"), nor part of a longer number.
UNITS = (r"%|(?:k?wh?|kilo\w*|watts?|volts?|v|amps?|kg|grams?|rupees?|rs|lkr|percent|degrees?"
         r"|hours?|hrs?|h|minutes?|mins?|seconds?|days?)\b")  # fmt: skip
TIME = re.compile(rf"\b((?:at|until|till|from|before|after)\s+)(\d{{1,2}})(\.?)(\d\d)"
                  rf"(?![\d.]*\d)(?!\s*(?:{UNITS}))", re.IGNORECASE)  # fmt: skip


class Unavailable(Exception):
    """The ears did not answer with words: down, failed, or something else on their port."""


def times(text: str) -> str:
    """The times in text with their colon: "at 940" and "until 8.05" -> 9:40 and 8:05."""

    def colon(m: re.Match[str]) -> str:
        before, hour, dot, minute = m.groups()
        year = not dot and hour == "20"  # "until 2026"; 20:26 with no dot stays as heard
        if year or int(hour) > 23 or int(minute) > 59:
            return m.group()
        return f"{before}{hour}:{minute}"

    return TIME.sub(colon, text)


def listen(base: str, clip: bytes, names: Sequence[str], *, timeout_s: float = WAIT_S) -> str:
    """The words in `clip`, from the ears at `base` (http://127.0.0.1:8096); "" if nobody
    speaks in it. Raises ValueError for a clip it cannot take, Unavailable if the ears give
    no words."""
    if not 0 < len(clip) <= CLIP_MAX:
        raise ValueError(f"Send a clip of 1 to {CLIP_MAX} bytes.")
    hint = quote(", ".join(names)[:HINT_MAX])  # quoted: a header holds plain ASCII only
    req = urllib.request.Request(f"{base}/hear", data=clip, headers={"X-Names": hint})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 (our own URL)
            text = json.loads(resp.read())["text"].strip()
    except urllib.error.HTTPError as err:
        if err.code == 422:
            raise ValueError("The ears could not read that clip.") from None
        raise Unavailable(str(err)) from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
        raise Unavailable(str(err)) from None
    return times(text)[:TEXT_MAX]
