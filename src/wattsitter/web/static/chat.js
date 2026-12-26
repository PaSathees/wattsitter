// Every chat in the browser: keep the newest message in view, grow the message box, send
// with Enter on a desktop, talk instead of typing, and hear the replies. The hub turns
// speech into text when it can (ADR-016, record.js), else the browser does; the mic works
// on https pages only. Replies are read in the hub's voice when it has one (ADR-015), else
// in the phone's own.
(() => {
  const main = document.querySelector("main");
  const chat = document.getElementById("chat");
  const form = document.querySelector("footer.msgbar form");
  const box = form && form.querySelector("textarea");
  if (!main || !chat || !box) return;
  // A tap on a boosted form redraws the page in place, and htmx runs this file again.
  // The copy before then stops (retire, below): its voice and its page-wide listeners,
  // which this signal ends. Else a reply would play twice, out of reach of Stop.
  const leave = new AbortController();
  if (window.wattsitterLeave) window.wattsitterLeave();

  // Scrolling: open at the newest message, and follow new words as they arrive,
  // unless the owner has scrolled up to read something older. A link to one post
  // (#n-12, from the bell or a phone push) or to a Why? answer (#why-3) opens there instead.
  const shown = /^#(n|why)-\d+$/.test(location.hash) && document.querySelector(location.hash);
  let follow = !shown;
  const toEnd = () => { main.scrollTop = main.scrollHeight; };
  main.addEventListener("scroll", () => {
    follow = main.scrollHeight - main.scrollTop - main.clientHeight < 80;
  }, { passive: true });
  new MutationObserver(() => { if (follow) toEnd(); })
    .observe(chat, { childList: true, subtree: true, characterData: true });
  if (shown) shown.scrollIntoView({ block: "center" }); else toEnd();
  // A send that cannot go: an empty box, or an answer still on its way (Send is
  // aria-disabled, below). It stops here, before htmx and every other submit step (the
  // starters, read aloud, the mic). The box is not required: emptied after a send,
  // VoiceOver called it "Invalid data". An empty box gets the focus instead.
  const send = form.querySelector("button.primary");
  const blocked = () => send.getAttribute("aria-disabled") === "true" || !box.value.trim();
  let clip = null;  // the hub's mic (record.js), made below. While it works, Send waits:
  const talking = () => Boolean(clip) && clip.busy();  // the words are not in the box yet
  form.addEventListener("submit", (e) => {  // first: a send that cannot go
    if (!blocked() && !talking()) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (talking()) { clip.stop(); return; }
    if (!box.value.trim()) box.focus();
  }, { capture: true });
  form.addEventListener("submit", () => { follow = true; });
  // Empty the box once the message is sent (here, not in an hx-on attribute: those need
  // eval, which the content policy forbids).
  form.addEventListener("htmx:afterRequest", (e) => {
    if (e.target === form && e.detail.successful) form.reset();
  });

  // A starter on a fresh Ask chat asks its question; the starters and the recent chats
  // go once something is asked.
  const gone = () => ["starters", "recent"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.remove();
  });
  form.addEventListener("submit", gone);
  document.querySelectorAll("button.starter").forEach((b) => b.addEventListener("click", () => {
    box.value = b.textContent;
    form.requestSubmit();
  }));

  // iPhone: the keyboard covers the bottom of the screen and pans the page. The chat is
  // held to the part still seen (its top and height), so nothing jumps, and the tab bar
  // hides while typing (body.typing), so the talk keeps its room.
  const view = window.visualViewport;
  if (view) {
    const size = () => {
      document.body.style.setProperty("--seen-h", view.height + "px");
      document.body.style.setProperty("--seen-top", view.offsetTop + "px");
      if (follow) toEnd();
    };
    view.addEventListener("resize", size);
    view.addEventListener("scroll", size);
    size();
  }
  box.addEventListener("focus", () => document.body.classList.add("typing"));
  box.addEventListener("blur", () => {
    document.body.classList.remove("typing");
    setTimeout(() => window.scrollTo(0, 0), 100);
  });
  // A tap on Send or the mic keeps the box in focus. If the focus left first, the tab bar
  // came back and moved the bar up before the tap ended, so the tap missed the button.
  form.querySelectorAll("button").forEach((b) =>
    b.addEventListener("mousedown", (e) => e.preventDefault()));

  // While an answer is on its way: Send waits (a second tap would send twice), and if no
  // answer comes in time, say so with a way to load the chat again. Once an answer with a
  // run has come, the header's link to this chat's log shows.
  const told = document.getElementById("told");
  const log = document.getElementById("chat-log");
  const LATE_MS = 120000;
  let late = null;
  // The status line, for a screen reader. Emptied first, so the same words twice still
  // count as new; said a moment later, with any words that came meanwhile (a reply and
  // its draft); emptied again soon, so a swipe past it does not read it again.
  const TOLD_MS = 5000;
  let toldAt = null;
  let soon = "";
  const tell = (text) => {
    if (!told) return;
    clearTimeout(toldAt);
    soon = soon ? `${soon}\n${text}` : text;
    told.textContent = "";
    toldAt = setTimeout(() => {
      told.textContent = soon;
      soon = "";
      toldAt = setTimeout(() => { told.textContent = ""; }, TOLD_MS);
    }, 100);
  };
  const watch = () => {
    const waiting = chat.querySelector('.reply[aria-busy="true"]');
    // Not disabled: a disabled button drops the focus, and VoiceOver jumps to the top.
    send.setAttribute("aria-disabled", String(Boolean(waiting)));
    if (log && log.hidden && chat.querySelector(".chip.run")) log.hidden = false;
    if (waiting && !late) {  // an answer starts
      late = setTimeout(() => stuck(waiting), LATE_MS);
      tell("Thinking it over.");
    }
    if (!waiting && late) { clearTimeout(late); late = null; }
  };
  const stuck = (reply) => {
    late = null;
    if (!reply.isConnected) return;
    reply.removeAttribute("aria-busy");
    reply.querySelector(".bubble").innerHTML =
      'No answer came. <button type="button" class="btn btn-secondary again">Load the chat again</button>';
    reply.querySelector(".again").addEventListener("click", () => location.reload());
    tell("No answer came.");
    watch();
  };
  new MutationObserver(watch).observe(chat, { childList: true, subtree: true, attributes: true,
                                              attributeFilter: ["aria-busy"] });
  watch();
  form.addEventListener("htmx:beforeRequest", (e) => {  // htmx checks it too
    if (e.target === form && blocked()) e.preventDefault();
  });

  // A screen reader hears each reply once, when it is done. The chat is not a live region:
  // an iPhone read the words as they streamed in, then again (it ignores aria-busy).
  if (told) document.body.addEventListener("htmx:load", (e) => {
    const el = e.detail.elt;
    if (!form.isConnected || el === document.body || !el.querySelector) return;
    const reply = el.matches("[data-fresh]") ? el : el.querySelector("[data-fresh]");
    if (reply) tell(reply.dataset.say || reply.innerText);
    else if (el.matches("#chat section.card")) tell(el.innerText);  // a draft, or a tap's result
  }, { signal: leave.signal });

  // The message box grows with the text, up to a few lines, and shrinks after sending.
  const fit = () => {
    box.style.height = "auto";
    box.style.height = Math.min(box.scrollHeight + 2, 160) + "px";
  };
  box.addEventListener("input", fit);
  form.addEventListener("reset", () => setTimeout(fit));

  // Enter sends where there is a mouse; Shift+Enter adds a line. Phones keep Enter as a
  // new line: their keyboards have no Shift+Enter.
  const desk = window.matchMedia("(hover: hover) and (pointer: fine)");
  box.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || !desk.matches) return;
    e.preventDefault();
    if (box.value.trim()) form.requestSubmit();
  });

  // The "more" menu closes on a tap anywhere else.
  const menu = document.querySelector("details.menu");
  document.addEventListener("click", (e) => {
    if (menu && menu.open && !menu.contains(e.target)) menu.open = false;
  }, { signal: leave.signal });

  // Read aloud, in the hub's voice when it has one (ADR-015), else in the phone's own. An
  // iPhone plays sound only after a tap on the page, so the first tap (the speaker button,
  // Send, or any tap) wakes both once. It must be a whole tap ("click"): an iPhone does not
  // count pointerdown. The phone's voice says a silent space (it may skip an empty line);
  // the hub's player plays a moment of silence, and then every reply plays through it.
  const speak = document.getElementById("speak");
  const voice = "speechSynthesis" in window ? window.speechSynthesis : null;
  const hub = form.dataset.voice || "";  // the token for /voice; "" when the hub has none
  const player = hub ? new Audio() : null;
  const VOICE_WAIT_MS = 6000;  // a piece slower than this, and the phone's voice reads on
  let on = false;
  let woken = false;
  const wake = () => {
    if (woken) return;
    woken = true;
    if (voice) {
      const quiet = new SpeechSynthesisUtterance(" ");
      quiet.volume = 0;
      voice.speak(quiet);
    }
    if (player && player.paused) {  // not over a reply: where sound plays before a tap
      player.src = "/static/hush.wav";
      player.play().catch(() => {});
    }
  };
  // The clearest English voice the device has: a better quality one first (Siri, Enhanced,
  // Premium, Natural), then a British one, then one on the device. Novelty voices
  // (Apple's "speech.synthesis.voice" set) last.
  let best = null;
  const rank = (v) => (/premium|enhanced|siri|natural|neural/i.test(v.name) ? 8 : 0)
    + (/^en[-_]GB/i.test(v.lang) ? 4 : 0) + (v.localService ? 2 : 0) + (v.default ? 1 : 0)
    - (/speech\.synthesis\.voice/.test(v.voiceURI) ? 16 : 0);
  const pick = () => {
    const en = voice.getVoices().filter((v) => /^en([-_]|$)/i.test(v.lang));
    best = en.sort((a, b) => rank(b) - rank(a))[0] || null;
  };
  // A reply in short pieces: a line, or a sentence that ends at ".", "!" or "?" before a
  // space, so "1.2 kg" stays whole. Short, as some browsers stop a long one part way, and
  // the hub's first piece plays while it makes the next. A piece longer than the hub takes
  // (400 characters, voice.TEXT_MAX) is cut at its last comma, else its last space. No
  // lookbehind ("?<"): Safari before 16.4 cannot read it, and then none of this file runs.
  const PIECE_MAX = 300;
  const short = (piece) => {
    const out = [];
    let rest = piece;
    while (rest.length > PIECE_MAX) {
      const head = rest.slice(0, PIECE_MAX);
      let cut = head.lastIndexOf(", ") + 1;  // just after the comma
      if (cut < 1) cut = head.lastIndexOf(" ");
      if (cut < 1) cut = PIECE_MAX;
      out.push(rest.slice(0, cut).trim());
      rest = rest.slice(cut).trim();
    }
    return rest ? [...out, rest] : out;
  };
  const pieces = (text) => (text.match(/[^\n]+?(?:[.!?](?=\s|$)|$)/gm) || [])
    .map((p) => p.trim()).filter(Boolean).flatMap(short);
  // The line above the box while a reply is read aloud: the voice is on its way, or it
  // speaks. Stop ends this one reading; the speaker button turns read aloud off.
  const reading = document.getElementById("reading");
  const halt = reading && reading.querySelector("button");
  const sign = (words) => {  // READY, SPEAKING, or "" for none
    if (!reading) return;
    if (!words && document.activeElement === halt) speak.focus();  // Stop goes: not nowhere
    if (words) reading.querySelector(".words").textContent = words;
    reading.classList.toggle("writing", words === READY);  // grey, and no bars yet
    reading.hidden = !words;
    if (follow) toEnd();  // the line takes room from the chat
  };
  const READY = "Getting the voice ready.";
  const SPEAKING = "Speaking.";
  const GAP_MS = 400;  // a wait between two pieces shorter than this shows nothing
  let run = 0;  // the reading now: a hush, or a new reply, ends the one before
  let lines = [];  // held here: Chrome can drop a line nobody holds, and its end with it
  const phone = (parts) => {  // the phone's own voice
    sign("");  // until it speaks: an iPhone with no tap yet stays silent
    if (!voice) return;
    const mine = run;
    const now = (words) => () => { if (mine === run) sign(words); };
    lines = parts.map((part) => {
      const u = new SpeechSynthesisUtterance(part);
      if (best) { u.voice = best; u.lang = best.lang; }
      u.onstart = now(SPEAKING);
      return u;
    });
    lines.at(-1).onend = now("");
    lines.at(-1).onerror = now("");
    lines.forEach((u) => voice.speak(u));
  };
  const toPhone = (parts) => {  // the hub's voice failed: the phone's reads on, and says so
    if (speak) speak.title = "Reading in this phone's voice: the hub's voice did not answer";
    phone(parts);
  };
  const making = new Set();  // the pieces the hub is making now: a stop cancels them
  const fetchPiece = (part) => {  // one piece's audio from the hub, or an error
    const ctl = new AbortController();
    making.add(ctl);
    const late = setTimeout(() => ctl.abort(), VOICE_WAIT_MS);
    const got = fetch("/voice", { method: "POST", signal: ctl.signal,
                                  body: new URLSearchParams({ tok: hub, text: part }) })
      .then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.blob(); })
      .finally(() => { clearTimeout(late); making.delete(ctl); });
    got.catch(() => {});  // fetched ahead, then hushed: no error left unheard
    return got;
  };
  let stopped = null;  // ends the wait for the piece playing now
  const ended = (mine) => new Promise((ok, no) => {
    stopped = ok;
    // A call pauses it, and the phone's own controls can play it on. It also says "pause"
    // at its end, and late, after a hush.
    player.onpause = () => { if (mine === run && !player.ended) sign(""); };
    player.onplay = () => { if (mine === run) sign(SPEAKING); };
    player.onended = ok;
    player.onerror = no;
  });
  const fromHub = async (parts, mine) => {  // each piece plays while the next is fetched
    let next = fetchPiece(parts[0]);
    for (let i = 0; i < parts.length; i += 1) {
      let audio;
      const slow = setTimeout(() => { if (mine === run) sign(READY); }, GAP_MS);
      try { audio = await next; } catch (_) { if (mine === run) toPhone(parts.slice(i)); return; }
      finally { clearTimeout(slow); }
      if (mine !== run) return;
      if (i + 1 < parts.length) next = fetchPiece(parts[i + 1]);
      const url = URL.createObjectURL(audio);
      try {
        player.src = url;
        await player.play();
        if (speak) speak.removeAttribute("title");  // the hub's voice is back
        if (mine === run) sign(SPEAKING);
        await ended(mine);
      } catch (_) {
        if (mine === run) toPhone(parts.slice(i));  // it would not play: the phone reads on
        return;
      } finally {
        URL.revokeObjectURL(url);
      }
      if (mine !== run) return;
    }
    sign("");
  };
  const hush = () => {  // stop whatever is being read, in either voice
    run += 1;
    sign("");
    making.forEach((c) => c.abort());
    if (player) player.pause();
    if (stopped) stopped();
    if (voice) voice.cancel();
  };
  const retire = () => { leave.abort(); hush(); };  // a newer copy of this file took over
  window.wattsitterLeave = retire;
  const say = (text) => {
    hush();
    const parts = pieces(text);
    if (!parts.length) return;
    if (player) { sign(READY); fromHub(parts, run); } else phone(parts);
  };
  const show = () => { speak.setAttribute("aria-pressed", String(on)); };
  if ((voice || player) && speak) {
    speak.hidden = false;
    if (voice) {
      pick();
      voice.addEventListener("voiceschanged", pick);  // some browsers load voices late
    }
    try { on = localStorage.getItem("wattsitter-speak") === "1"; } catch (_) {}
    show();
    document.addEventListener("click", wake, { capture: true, once: true, signal: leave.signal });
    speak.addEventListener("click", () => {
      on = !on;
      show();
      try { localStorage.setItem("wattsitter-speak", on ? "1" : "0"); } catch (_) {}
      if (on) say("Replies will be read aloud."); else hush();
    });
    if (halt) {
      halt.addEventListener("mousedown", (e) => e.preventDefault());  // the box keeps the focus
      halt.addEventListener("click", hush);
    }
    form.addEventListener("submit", () => { wake(); hush(); });  // a new question
    document.body.addEventListener("htmx:load", (e) => {  // a finished reply arrived
      if (!form.isConnected) { retire(); return; }  // this page is gone, with no chat now
      const el = e.detail.elt;
      if (!on || talking() || el === document.body || !el.querySelector) return;
      // Only a reply just streamed in is marked (data-fresh): a redraw shows replies
      // unmarked, so it reads nothing again, and the same words twice are read twice.
      const said = el.matches("[data-fresh]") ? el : el.querySelector("[data-fresh]");
      if (said) say(said.dataset.say || said.innerText);  // "26 watts", made by the page
    }, { signal: leave.signal });
  }

  // Talk. Tap the mic, speak (pauses are fine), tap stop. The words land in the box
  // to check, then Send. With ears on the hub, record.js records and the hub writes.
  // Without, the browser does both. Browsers end listening after a silence, so it starts
  // again until the owner taps stop. An iPhone will not start again without a tap: then
  // the words stay and the note says to tap the mic to go on.
  const Listen = window.SpeechRecognition || window.webkitSpeechRecognition;
  const mic = document.getElementById("mic");
  const note = document.getElementById("heard");
  const ears = form.dataset.ears || "";  // the token for /hear; "" when the hub has none
  const records = ears && window.MediaRecorder && navigator.mediaDevices;
  if (!(records || Listen) || !window.isSecureContext || !mic) return;
  mic.hidden = false;
  let ear = null;      // the recogniser while listening
  let before = "";     // the box's text before this round of listening
  let again = false;   // this round is the British English retry, which came with no tap
  const HINT = box.placeholder;  // the box's own hint, back after a mic hint
  let heard = "";      // what this round heard
  let began = 0;       // when this round started
  const join = (a, b) => [a.trim(), b.trim()].filter(Boolean).join(" ");
  // The words of one round. An iPhone sends each result with all the words so far, and
  // may send the same words twice: keep the longest, and never add a repeat.
  const words = (results) => {
    let out = "";
    for (const x of results) {
      const t = x[0].transcript.replace(/\s+/g, " ").trim();
      if (!t || out.endsWith(t)) continue;
      out = t.toLowerCase().startsWith(out.toLowerCase()) ? t : join(out, t);
    }
    return out;
  };
  // English as the owner speaks it: their own English if the browser has one, else British.
  // A regional English the recogniser lacks (en-LK) falls back to British once.
  let lang = (navigator.languages || [navigator.language]).find((l) => /^en-/i.test(l)) || "en-GB";
  // Why the mic failed, by the browser's code, in the note above the box (the box's hint
  // has room for about 14 letters).
  const MIC_WHY = {
    "not-allowed": "The mic is blocked for this page. Allow it in the browser's site settings.",
    "service-not-allowed": "Speech to text is off on this phone. Turn on Dictation (iPhone) or Google voice input (Android).",
    "audio-capture": "No mic found, or another app is using it.",
    "network": "Speech to text needs the internet. Type instead.",
    "language-not-supported": "This phone cannot turn English speech into text. Type instead.",
  };
  Object.assign(MIC_WHY, {  // the same for a recording, and what the hub said to it
    NotAllowedError: MIC_WHY["not-allowed"],
    NotFoundError: MIC_WHY["audio-capture"],
    NotReadableError: MIC_WHY["audio-capture"],
    NoWords: "No words heard. Tap the mic and try again.",
    NoAnswer: "The hub did not answer. Tap the mic and try again, or type.",
    OldPage: "This page is too old to use the mic. Load the page again.",
  });
  const LISTENING = note.innerHTML;
  const showNote = () => {
    note.hidden = false;
    if (follow) toEnd();  // the line takes room from the chat
  };
  const busy = (words) => {  // grey: the owner waits. Red is for listening and a failure
    note.textContent = words;
    note.classList.add("writing");
    showNote();
  };
  const listening = () => {
    mic.classList.add("listening");
    mic.setAttribute("aria-label", "Stop listening");
    note.classList.remove("writing");
    note.innerHTML = LISTENING;
    showNote();
  };
  const stop = () => {
    const e = ear;
    ear = null;
    mic.classList.remove("listening");
    mic.setAttribute("aria-label", "Talk");
    note.classList.remove("writing");
    note.hidden = true;
    if (e) e.stop();
    fit();
  };
  const round = () => {
    const e = new Listen();
    e.lang = lang;
    e.continuous = true;
    e.interimResults = true;  // the words appear as you speak
    heard = "";
    e.onresult = (r) => {
      heard = words(Array.from(r.results));
      box.value = join(before, heard);
      fit();
    };
    e.onend = () => {
      if (ear !== e) return;  // stopped by the owner
      before = join(before, heard);  // a silence ended it: keep the words, listen again
      const quick = Date.now() - began < 1500 && !heard;  // it would not start: no loop
      if (quick) { pause(); return; }
      try { round(); } catch (_) { pause(); }
    };
    e.onerror = (err) => {
      if (err.error === "no-speech" || err.error === "aborted") return;
      // a restart or the retry, with no tap: the phone wants one, the mic is not blocked
      if ((before || again) && err.error === "not-allowed") { pause(); return; }
      if (err.error === "language-not-supported" && lang !== "en-GB") {
        lang = "en-GB";
        again = true;
        try { round(); } catch (_) { oops(MIC_WHY[err.error]); }
        return;
      }
      oops(MIC_WHY[err.error] || `Could not use the mic (${err.error}). Type instead.`);
    };
    ear = e;
    began = Date.now();
    e.start();
  };
  const oops = (why) => {  // the mic failed: say why, where it stays until the next try
    stop();
    note.textContent = why;
    showNote();
    tell(why);
  };
  const pause = () => {  // the browser stopped listening on its own
    stop();
    box.placeholder = "Tap the mic to go on.";
  };
  if (records) clip = window.wattsitterRecord(ears, (what, more) => {
    if (what === "listening") { listening(); return; }
    if (what === "failed") {
      oops(MIC_WHY[more] || `Could not use the mic (${more}). Type instead.`);
      return;
    }
    stop();
    if (what === "writing") { busy("Writing down what you said."); return; }
    box.value = join(box.value, more).slice(0, box.maxLength);
    fit();
    tell(`In the box: ${more}`);
  });
  if (clip) {  // the mic goes off when the page does. A lock or another app only stops it
    leave.signal.addEventListener("abort", clip.drop);
    document.addEventListener("visibilitychange", () => { if (document.hidden) clip.stop(); },
                              { signal: leave.signal });
  }
  mic.addEventListener("click", () => {
    wake();
    if (talking()) { clip.stop(); return; }
    if (ear) { stop(); return; }
    hush();  // or the mic hears the reply being read
    box.placeholder = HINT;
    if (clip) {  // "Listening" shows once it records: a phone takes a moment to open the mic
      stop();
      busy("Starting the mic.");
      clip.start();
      return;
    }
    before = box.value;
    again = false;
    listening();
    try { round(); } catch (_) { stop(); }
  });
  // stops listening, and clears a mic failure and a mic hint
  form.addEventListener("submit", () => { stop(); box.placeholder = HINT; });
})();
