// A page just real enough to run the app's own chat scripts in Node: the message bar, a
// microphone, the hub's /hear and /voice, a player, the phone's own voice, and a clock the
// test moves. test_mic.py and test_read_aloud.py run it:
//   node mic_page.js <static folder> <what the test does>
const fs = require("fs");
const path = require("path");
const vm = require("vm");

class El {  // an element, or the document: listeners, attributes and a few fields
  constructor(props = {}) {
    Object.assign(this, { hidden: false, textContent: "", value: "", style: {
      setProperty() {} }, dataset: {}, attrs: {}, on: {}, isConnected: true }, props);
    const classes = new Set();
    this.classList = {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), has: (c) => classes.has(c),
      toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
    };
  }
  get innerHTML() { return this.textContent; }  // one text, set either way
  set innerHTML(v) { this.textContent = v; }
  addEventListener(type, run, opts = {}) {
    const one = { run, first: Boolean(opts.capture) };
    (this.on[type] = this.on[type] || []).push(one);
    if (opts.signal) opts.signal.addEventListener("abort", () => {
      this.on[type] = this.on[type].filter((x) => x !== one);
    });
  }
  fire(type, more = {}) {  // true if nothing stopped it
    const e = { target: this, stopped: false, ...more };
    e.preventDefault = () => { e.stopped = true; };
    e.stopImmediatePropagation = () => { e.ended = true; };
    const all = [...(this.on[type] || [])].sort((a, b) => b.first - a.first);
    for (const { run } of all) { if (e.ended) break; run(e); }
    return !e.stopped;
  }
  setAttribute(name, v) { this.attrs[name] = v; }
  getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }
  removeAttribute(name) { delete this.attrs[name]; }
  querySelector(q) { return (this.inside || {})[q] || null; }
  querySelectorAll(q) { return (this.all || {})[q] || []; }
  matches() { return false; }
  focus() { this.focused = true; }
  reset() { this.inside.textarea.value = ""; }
}

const flush = async () => { for (let i = 0; i < 5; i += 1) await new Promise(setImmediate); };

// ears: the hub writes the words. hear: its answer, {status, text}; "slow" never comes.
// allow: "yes", or the name of the error the browser gives. stall: the recorder never
// starts. bytes: the clip's size. listen: the browser has its own speech to text. voice: the
// hub reads aloud; each piece waits until the test gives it, give(), or fails it, give(false).
const open = ({ ears = "tok", hear = { status: 200, text: "Is the fan on?" }, allow = "yes",
                stall = false, bytes = 9, listen = false, voice = false } = {}) => {
  const got = { sent: [], said: [], cancelled: 0, live: 0, asked: 0, browser: 0,
                lines: [], pieces: [] };  // what the test looks at
  let now = 0;
  let timers = [];
  const setTimer = (run, ms = 0) => { timers.push({ run, at: now + ms }); return timers.at(-1); };
  got.wait = async (ms) => {
    now += ms;
    const due = timers.filter((t) => t.at <= now);
    timers = timers.filter((t) => t.at > now);
    due.forEach((t) => t.run());
    await flush();
  };
  class Recorder {
    constructor(stream) { this.stream = stream; this.state = "inactive"; this.mimeType = "audio/mp4"; }
    start() { this.state = "recording"; if (!stall) queueMicrotask(() => this.onstart()); got.rec = this; }
    stop() {
      if (this.state === "inactive") throw new Error("InvalidStateError");
      this.state = "inactive";
      queueMicrotask(() => {
        this.ondataavailable({ data: new Blob(["x".repeat(bytes)]) });
        this.onstop();
      });
    }
  }
  const getUserMedia = async () => {
    got.asked += 1;
    if (allow !== "yes") throw Object.assign(new Error(allow), { name: allow });
    got.live += 1;
    let on = true;
    return { getTracks: () => [{ stop() {
      if (on) got.live -= 1;
      on = false;
      if (got.rec && got.rec.state === "recording") got.rec.stop();  // as a browser does
    } }] };
  };
  const spoken = (opts) => new Promise((ok, no) => {  // /voice: one piece of a reply
    got.pieces.push((good = true) => ok({ ok: good, status: good ? 200 : 503, blob: async () => ({}) }));
    opts.signal.addEventListener("abort", () => { got.cancelled += 1; no(new Error("aborted")); });
  });
  got.give = async (good) => { got.pieces.shift()(good); await flush(); };
  class Player {  // it says "pause" at its end too, just before "ended", as a browser does
    constructor() { this.paused = true; this.ended = false; got.player = this; }
    async play() { this.paused = false; this.ended = false; if (this.onplay) this.onplay(); }
    pause() {
      if (this.paused) return;
      this.paused = true;
      queueMicrotask(() => { if (this.onpause) this.onpause(); });
    }
    async end() { this.ended = true; this.pause(); await flush(); this.onended(); await flush(); }
  }
  const fetched = (url, opts) => (url === "/voice" ? spoken(opts) : new Promise((ok, no) => {
    got.sent.push({ url, token: opts.headers["X-Tok"], size: opts.body.size, type: opts.body.type });
    opts.signal.addEventListener("abort", () => { got.cancelled += 1; no(new Error("aborted")); });
    if (hear === "slow") return;
    ok({ ok: hear.status === 200, status: hear.status, json: async () => ({ text: hear.text }) });
  }));
  const send = new El();
  const box = new El({ placeholder: "Ask Wattsitter", maxLength: 1000, scrollHeight: 20 });
  const form = new El({ dataset: { ...(ears && { ears }), ...(voice && { voice: "v" }) }, inside: { textarea: box, "button.primary": send } });
  const reading = new El({ hidden: true, inside: { ".words": new El(), button: new El() } });
  const ids = { reading, chat: new El(), speak: new El(), mic: new El({ hidden: true }), told: new El(),
                heard: new El({ hidden: true, innerHTML: "Listening." }) };
  const main = new El({ scrollTop: 0, scrollHeight: 500, clientHeight: 500 });
  const document = new El({
    body: new El(), documentElement: new El(), hidden: false,
    getElementById: (id) => ids[id] || null,
    querySelector: (q) => ({ main, "footer.msgbar form": form })[q] || null,
  });
  const speechSynthesis = { speak: (u) => { if (u.text.trim()) { got.said.push(u.text); got.lines.push(u); } },
                            cancel() {}, getVoices: () => [], addEventListener() {} };
  const window = {
    speechSynthesis,
    isSecureContext: true, MediaRecorder: Recorder, addEventListener() {}, scrollTo() {},
    matchMedia: () => ({ matches: false }),
  };
  if (listen) window.webkitSpeechRecognition = class { start() { got.browser += 1; } stop() {} };
  const page = vm.createContext({
    window, document, navigator: { language: "en-GB", mediaDevices: { getUserMedia } },
    location: { hash: "" }, localStorage: { getItem: () => "1", setItem() {} },
    SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } }, MediaRecorder: Recorder, fetch: fetched, Blob, AbortController,
    Audio: Player, URLSearchParams, URL: { createObjectURL: () => "blob:1", revokeObjectURL() {} },
    MutationObserver: class { observe() {} }, setTimeout: setTimer, console,
    clearTimeout: (t) => { timers = timers.filter((x) => x !== t); },
  });
  const run = (name) => vm.runInContext(fs.readFileSync(path.join(process.argv[2], name), "utf8"), page);
  got.load = () => { if (ears) run("record.js"); run("chat.js"); };
  got.load();
  return Object.assign(got, {
    main, box, mic: ids.mic, note: ids.heard, told: ids.told, speak: ids.speak, halt: reading.inside.button, document, form, leave: () => window.wattsitterLeave(),
    reply: (text) => {  // a finished reply arrives, with read aloud on
      const elt = new El({ dataset: { say: text }, matches: (q) => q === "[data-fresh]" });
      document.body.fire("htmx:load", { detail: { elt } });
    },
    sign: () => (reading.hidden ? "" : reading.inside[".words"].textContent),  // read aloud's
    waves: () => !reading.hidden && !reading.classList.has("writing"),  // its bars move
    tap: async () => { ids.mic.fire("click"); await flush(); },
    submit: async () => { const went = form.fire("submit"); await flush(); return went; },
    state: () => ({ box: box.value, note: ids.heard.hidden ? "" : ids.heard.textContent,
                    red: ids.mic.classList.has("listening"), label: ids.mic.getAttribute("aria-label"),
                    live: got.live, sent: got.sent.length, calm: ids.heard.classList.has("writing") }),
  });
};

const AsyncFunction = (async () => {}).constructor;
new AsyncFunction("open", process.argv[3])(open)
  .then((out) => console.log(JSON.stringify(out)))
  .catch((err) => { console.error(err); process.exit(1); });
