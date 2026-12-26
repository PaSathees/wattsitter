# ADR-015: Read aloud in one voice, made on the hub

Status: accepted (built 2026-12-12)
Date: 2026-12-12
Serves: J-06

## Context

The chat reads replies aloud with the browser's own speech (speechSynthesis). How that sounds depends on the phone. An iPhone with an Enhanced or Siri voice sounds good. Many Android phones have only a flat, robotic voice, and the owner must find and download a better one in the system settings. So the same reply sounds good on one phone and poor on another.

The hub has spare power: 8 threads and about 15 GB of free memory. Small text-to-speech (TTS) models now run fast on a CPU.

## Options
1. Keep the phone's voice. Write a short guide on how to install a better voice on Android.
2. A cloud TTS service (such as a paid speech API). Good voices, but every reply's text leaves the home, it costs money, and it fails without internet.
3. A local TTS model on the hub, in its own container. One voice on every phone, offline, free. The phone's voice stays as the fallback.

## Decision

Option 3, with [Piper](https://github.com/OHF-Voice/piper1-gpl) (version 1.9.1) and its British voice **Cori (high)**.

- **The voice.** Cori is trained on LibriVox readings, which are in the public domain, so it is free to use and share. Voices with "no commercial use" or unclear terms were left out (Alan, Semaine, Jenny, Lessac, HFC).
- **Its own container.** Piper is GPL-3.0, while this app is Apache-2.0. So Piper runs as its own program in its own image (`voice/Dockerfile`), and the app only sends it text over HTTP. The app never imports it.
- **Pinned to the byte.** The image pins the base image by digest, Piper and every package under it with their checksums (`voice/requirements.txt`, made from `requirements.in` by `uv pip compile --generate-hashes`), and the voice files to one commit of `rhasspy/piper-voices` with their SHA-256 checksums. Dependabot proposes updates to each. The voice is inside the image, so the container downloads nothing and its file system is read-only. `ADD --checksum` needs Docker Engine 25 or newer. The `/voices` folder is made first, open to all: made by `ADD`, only root could open it, and the service runs as the owner's user.
- **Only the hub can reach it.** Like ntfy (SECURITY.md S17) it has its own network, never the hub's. Its port is on the hub's own 127.0.0.1 only. The web app reaches it there; the home network and the phone cannot. Piper also has a `/download` route, which is why it must never be reachable.
- **The page asks a sentence at a time.** `POST /voice` (behind the login, with a signed token) sends one sentence of at most 400 characters and gets WAV audio back. The page plays each sentence while it fetches the next, so the first words start in about half a second.
- **One audio player, woken by the first tap.** An iPhone plays sound only after a tap. The first tap on the page plays a moment of silence through the one player; every reply then plays through that same player.
- **The phone's voice as the fallback.** If the hub's voice is off, fails, or takes over 6 seconds for a piece, the phone's own voice reads the rest, and the speaker button's tip says so. The hub gives up after 5 seconds, so the page hears "not now" first. `WATTSITTER_VOICE=` (empty) in `.env` turns the hub's voice off.
- **One copy of the page's code.** A tap on a boosted form redraws the page, and htmx runs `chat.js` again. The copy before stops itself (its player, the pieces being made, its page-wide listeners), so a reply never plays twice.
- **The page shows it.** The line above the message box says "Getting the voice ready", then "Speaking", with a Stop for that one reading. It shows only what is so: nothing while a call holds the voice, or while a phone that had no tap yet stays silent.
- **Long lines are cut to fit.** A piece over 300 characters is cut at a comma, else a space, so the hub takes every piece and a reply keeps one voice.

## Consequences

- Replies sound the same on every phone, with nothing to set up.
- No reply text leaves the home for speech. Nothing is paid per word.
- Measured on a Mac M1: a short sentence (2 s of speech) is made in 0.7 s; a long one (9 s of speech) in 1.7 s. The hub's CPU is slower, but still faster than speech.
- ONNX Runtime, which Piper uses, sends usage reports to Microsoft unless told not to. The image did not turn this off until 2026-12-24. It does now (`ORT_DISABLE_TELEMETRY=1`), and CI fails if the container has a connection to the outside after it speaks. What the reports held was not looked at.
- One more service to run: about 120 MB for the voice and up to 512 MB of memory.
- The page's security policy now lets audio play from memory (`media-src 'self' blob:`).
- Other voices: change the two `ADD` lines and the `CMD` in `voice/Dockerfile`, with their checksums. Check each voice's licence in its `MODEL_CARD` first.
