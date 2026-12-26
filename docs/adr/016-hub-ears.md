# ADR-016: Speech to text, made on the hub

Status: accepted, built 2026-12-24
Date: 2026-12-24
Serves: J-06

## Context

The mic uses the browser's own speech to text. Since iOS 27, Safari hears only the first recording after it is opened; later ones stay empty, with no error ([WebKit bug 321436](https://bugs.webkit.org/show_bug.cgi?id=321436), open). Reloading the page does not help. On Android, Chrome's needs the Google app.

It also gets the words that matter wrong. On the first 7 lines of the mic test (EV-48), an iPhone got 1 of 4 numbers and times right, and the app found 2 of 7 devices.

Plain recording still works: 3 clips in a row on the same iPhone.

## Options
1. Keep the browser's speech to text, and say when nothing is heard. Cheap, but the mic still works once.
2. A cloud speech service. Accurate, but every recording leaves the home, and it costs money.
3. Whisper on the hub, in its own container. Offline and free. The words come after you stop, not while you talk.

## Decision

Option 3, with [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 1.2.1 and the **base.en** model (both MIT).

- **base.en, not small.en.** One owner read the 30 lines of EV-48 once, in a quiet room. Both models, on a Mac M1, before the time rule below:

  | | Numbers and times | Devices | A line |
  |---|---|---|---|
  | base.en, no hint | 12 of 17 | 17 of 28 | 0.5 s |
  | base.en, names as a hint | 12 of 17 | 27 of 28 | 0.5 s |
  | small.en, no hint | 11 of 17 | 21 of 28 | 1.6 s |
  | small.en, names as a hint | 13 of 17 | 27 of 28 | 1.3 s |

- **The home's device names are the hint** (`hotwords`), from its own config, so it works for any home.
- **A time gets its colon** (`hear.times`): "at 940" becomes 9:40, only after at, until, till, from, before or after, and never before a unit ("at 940 watts"). With it, base.en got 15 of 17 numbers.
- **Silence gives no words.** Whisper makes words up for silence, so a filter drops the silent parts first.
- **Its own container**, like the voice (ADR-015): its own network, its port on the hub's 127.0.0.1 only, no folder, no key, read-only. It opens files from outside, so whatever a bad one breaks stays there.
- **Nothing is kept.** The clip lives in memory while it is heard. `POST /hear` is behind the login, needs its own token, and stops reading at 4 MB. Only the first 60 seconds are heard.
- **The page records, the hub writes** (`record.js`). Tap to talk, tap to stop, and the words land in the box to check. The mic is on only between the two taps, and goes off when you lock the phone or leave the page. It stops by itself after 59 seconds. From the tap until it records, the page says "Starting the mic". When no words come, a note says why.
- **A home without ears keeps the browser's own speech to text.** With ears, that is never started: it can leave the mic muted for a recording after it.
- **Pinned to the byte**, like the voice: the base image, every package and the model, with checksums.
- **No reports.** ONNX Runtime, which finds the silence, sends usage reports to Microsoft unless told not to. `ORT_DISABLE_TELEMETRY=1` turns this off, and CI checks for connections to the outside after use.

## Consequences

- The mic works the same on every phone, and no recording leaves the home.
- On the phones, 30 lines each, read once (EV-48): iPhone, 17 of 17 numbers and 28 of 28 devices; an older Android phone (Galaxy S9+), 17 of 17 and 24 of 28.
- The owner still checks the words before Send: "Torch" came out once as "to which", and "6:30 tonight" as "6:30 to 9".
- One more service: an image of about 600 MB, and about 0.5 GB of memory.
- A line takes about 1.1 s on the hub (Intel i5-8250U), in its container. 8 threads were slower than 4.
- The words come after you stop, not while you talk, so the page says "Writing down what you said."
- English only. Another language needs another model.
- `WATTSITTER_EARS=` (empty) in `.env` turns it off.
