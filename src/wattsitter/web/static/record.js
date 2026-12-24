// The mic, when the hub turns speech into text (ADR-016): records one clip, sends it to
// /hear and gives the words back. chat.js shows what happens. It asks for the mic on the
// tap and lets go of it at the stop, so the phone never shows the mic on in between.
//
// token: the form's token for /hear. on(what, more): "listening" (it records now),
// "writing" (the hub has the clip), "words" with the text, or "failed" with why: the
// browser's name for a mic error, "NoWords", "OldPage" or "NoAnswer".
window.wattsitterRecord = (token, on) => {
  const LONGEST_MS = 59000;  // it stops by itself: the hub hears the first 60 seconds only
  const START_MS = 3000;     // Safari can open the mic and never record (WebKit 325916)
  const WAIT_MS = 25000;     // for the words: longer than the hub waits for them itself
  let turn = null;  // this recording, from the tap to its words; null when there is none

  const end = (t, what, more) => {  // it is over: say how, once
    if (turn !== t) return;
    drop();
    on(what, more);
  };
  const quiet = (t) => {  // let go of the mic
    clearTimeout(t.timer);
    if (t.stream) t.stream.getTracks().forEach((track) => track.stop());
  };
  const drop = () => {  // end it here, with nothing sent or said
    const t = turn;
    turn = null;
    if (!t) return;
    quiet(t);
    if (t.call) t.call.abort();
  };

  const write = async (t, clip) => {
    if (!clip.size) { end(t, "failed", "NoWords"); return; }
    t.call = new AbortController();
    t.timer = setTimeout(() => t.call.abort(), WAIT_MS);
    try {
      const r = await fetch("/hear", { method: "POST", headers: { "X-Tok": token },
                                       body: clip, signal: t.call.signal });
      if (r.status === 401 || r.status === 403) { end(t, "failed", "OldPage"); return; }
      if (r.status === 422) { end(t, "failed", "NoWords"); return; }  // not a clip it can read
      if (!r.ok) throw new Error(String(r.status));
      const { text } = await r.json();
      if (text) end(t, "words", text); else end(t, "failed", "NoWords");
    } catch (_) { end(t, "failed", "NoAnswer"); }
  };

  const start = async () => {
    const t = { stream: null, rec: null, timer: null, call: null, stopped: false };
    turn = t;
    try {
      t.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (turn !== t) { quiet(t); return; }  // left while the phone asked for the mic
      const parts = [];
      t.rec = new MediaRecorder(t.stream);
      t.rec.ondataavailable = (e) => parts.push(e.data);
      t.rec.onstart = () => {
        if (turn !== t || t.stopped) return;
        clearTimeout(t.timer);
        t.timer = setTimeout(stop, LONGEST_MS);
        on("listening");
      };
      t.rec.onstop = () => {  // by a tap, by the time limit, or by the phone (a call came)
        quiet(t);
        if (turn !== t) return;
        if (!t.stopped) on("writing");
        t.stopped = true;
        write(t, new Blob(parts, { type: t.rec.mimeType }));
      };
      t.timer = setTimeout(() => end(t, "failed", "NotReadableError"), START_MS);
      t.rec.start();
    } catch (err) { end(t, "failed", err.name); }
  };
  const stop = () => {
    const t = turn;
    if (!t || !t.rec || t.rec.state === "inactive") return;
    t.stopped = true;
    on("writing");
    t.rec.stop();
  };
  return { start, stop, drop, busy: () => Boolean(turn) };
};
