// The call screen. The elder is on an ordinary phone, on speaker, beside this computer. They only pick up and talk.
// This page listens, shows what they say in English, and says the grandchild's words aloud in the elder's language.
import { api, app, base, finish, h, icon, notice, post, practiceBar, sampleBar, token } from "./common.js";

const PIECE = 1600; // samples sent at a time, a tenth of a second

export async function live() {
  const state = await api(base);
  const elder = state.elder_name, language = state.language_name;
  document.title = `Call ${elder}`;
  let mic = null, socket = null, on = false, asked = null;
  const waiting = new Set(); // words whose explanation is being written down

  const talk = h("div", { class: "talk", role: "log", "aria-live": "polite" });
  const hint = h("p", { class: "hint" });
  const words = h("div", {}), checks = h("div", {});
  const status = h("p", { class: "status", role: "status" });
  const main = h("main", { class: "phonecall" });
  app.replaceChildren(...[state.practice && practiceBar(), state.sample && sampleBar(),
    h("header", {}, h("a", { class: "brand", href: `/k/${token}` }, "Hello Nani"),
      h("div", { class: "actions" }, h("a", { class: "secondary", href: `/k/${token}` }, `${elder}'s words and stories`))),
    main].filter(Boolean));

  // ---- Sound out: one voice at a time, and the microphone hears silence meanwhile ----

  const voice = new Audio();
  const queue = [];
  let speaking = false;
  async function speak(urls) {
    queue.push(...urls);
    if (speaking) return;
    speaking = true;
    document.body.classList.add("speaking");
    say(`Speaking ${language} to ${elder}…`);
    while (queue.length) {
      const url = queue.shift();
      try {
        voice.src = url;
        await voice.play();
        await new Promise((done) => { voice.onended = voice.onerror = voice.onpause = done; });
      } catch (error) { console.warn("Could not play", error); }
      if (url.startsWith("blob:")) URL.revokeObjectURL(url);
    }
    await new Promise((r) => setTimeout(r, 250)); // the room rings a little after the voice stops
    speaking = false;
    document.body.classList.remove("speaking");
    if (on) say("Listening. Just talk.");
  }
  const say = (text) => { status.textContent = text; };
  const blob = (data) => URL.createObjectURL(new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], { type: "audio/wav" }));

  // ---- Before the call ----

  function before() {
    if (!state.ready) {
      return main.replaceChildren(h("section", { class: "prepare" }, h("h1", {}, "Not ready yet"),
        h("p", {}, "In the Sarvam account, switch off Model training and set Model APIs to No retention. Then add SARVAM_TRAINING_OFF=yes and SARVAM_NO_RETENTION=yes to the app's settings and restart it.")));
    }
    const begin = h("button", { class: "primary", onclick: () => start(begin) }, icon("mic"), "Start live translation");
    main.replaceChildren(h("section", { class: "prepare" },
      h("h1", {}, `Call ${elder} the way you always do`),
      h("ol", {},
        h("li", {}, `Ring ${elder} from your phone. An ordinary call or WhatsApp both work.`),
        h("li", {}, "Put the call on speaker, and lay the phone beside this computer."),
        h("li", {}, "Turn this computer's sound up, then start.")),
      h("p", {}, `${elder} only picks up and talks. You read English, and ${elder} hears ${language}.`),
      state.consent_at ? begin : agree()));
  }

  // The elder has to agree first. They hear the question on the phone and answer aloud, and nothing is sent anywhere.
  function agree() {
    const answer = async (yes) => {
      try {
        if (yes) await post(`${base}/consent`, { yes: true, on_call: true });
        else return notice(`Then nothing is recorded. You can ask ${elder} another day.`);
        state.consent_at = true;
        before();
      } catch (error) { notice(error.message); }
    };
    const answers = h("div", { class: "actions", hidden: true },
      h("button", { class: "primary", onclick: () => answer(true) }, `${elder} said yes`),
      h("button", { class: "secondary", onclick: () => answer(false) }, `${elder} said no`));
    return h("div", { class: "agree" },
      h("p", {}, `The first time, ${elder} has to agree. Once ${elder} has picked up, play this. It says in ${language} that the talk is kept for you and sent to Sarvam to be written down, and asks for a yes or no.`),
      h("button", { class: "secondary", onclick: async () => { await speak([`${base}/guide/consent_call`]); answers.hidden = false; } }, icon("play"), `Ask ${elder}`),
      answers);
  }

  // ---- The microphone ----

  async function openMic() {
    // Noise suppression would take the phone's loudspeaker for noise. Echo cancellation removes our own voice.
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: false, autoGainControl: true } });
    const context = new AudioContext({ sampleRate: 16000 });
    await context.audioWorklet.addModule("/static/recorder-worklet.js");
    await context.resume();
    const tap = new AudioWorkletNode(context, "tap"), silent = new GainNode(context, { gain: 0 });
    context.createMediaStreamSource(stream).connect(tap).connect(silent).connect(context.destination);
    let piece = new Int16Array(PIECE), at = 0;
    tap.port.onmessage = ({ data }) => {
      for (const s of data) {
        piece[at++] = speaking ? 0 : Math.max(-1, Math.min(1, s)) * 32767;
        if (at < PIECE) continue;
        if (socket?.readyState === WebSocket.OPEN && socket.heard) socket.send(piece.buffer);
        piece = new Int16Array(PIECE);
        at = 0;
      }
    };
    return { close() { stream.getTracks().forEach((t) => t.stop()); context.close(); } };
  }

  // ---- The call ----

  const lines = new Map(); // by connection and number
  let partial = null, connection = 0;

  function connect() {
    const me = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${base}/live`);
    const number = ++connection;
    return new Promise((ready, failed) => {
      let ended = false;
      me.onmessage = ({ data }) => {
        const m = JSON.parse(data);
        if (m.type === "ready") { me.heard = true; ready(me); }
        if (m.type === "ended") ended = true;
        if (m.type === "stopped") { ended = true; notice(m.text); failed(new Error(m.text)); if (socket === me) after(); }
        receive(m, number);
      };
      me.onclose = () => {
        failed(new Error("Could not connect. Try again."));
        if (on && socket === me && !ended) swap(); // the line dropped, so carry on with a new one
      };
    });
  }

  // A connection lasts a few minutes. The next one is opened first, so nothing that is said gets lost.
  async function swap() {
    const old = socket;
    for (let attempt = 0; on && attempt < 3; attempt++) {
      try {
        const fresh = await connect();
        if (!on) return fresh.close();
        socket = fresh;
        if (old.readyState === WebSocket.OPEN) old.send('{"end":true}');
        return;
      } catch { await new Promise((r) => setTimeout(r, 1000)); }
    }
    if (on && old.readyState !== WebSocket.OPEN) { notice("The connection was lost. What was saved so far is in the stories."); after(); }
  }

  async function start(button) {
    button.disabled = true;
    try {
      mic = await openMic();
    } catch (error) {
      console.warn("Microphone", error);
      button.disabled = false;
      return notice("The microphone is off. Allow it in your browser's site settings.");
    }
    try { socket = await connect(); } catch (error) { mic.close(); button.disabled = false; return notice(error.message); }
    on = true;
    hint.textContent = `Say hello. Speak English, and pause after a sentence. When ${elder} talks, the English comes up here.`;
    talk.replaceChildren(hint);
    main.replaceChildren(
      h("section", { class: "stage" }, h("div", { class: "bar" }, status,
        h("button", { class: "danger", onclick: hangUp }, icon("phone"), "End")), talk),
      h("aside", {}, h("h2", {}, `Old words ${elder} just used`), words, checks));
    words.replaceChildren(h("p", { class: "hint" }, "They appear here as they come up, and you can ask at once."));
    say("Listening. Just talk.");
  }

  function bubble(key, who, text) {
    let line = lines.get(key);
    if (!line) {
      line = { native: h("p", { class: "native" }), english: h("p", { class: "english" }), known: h("div", { class: "known" }) };
      line.box = h("div", { class: `line ${who}` }, h("b", {}, who === "elder" ? elder : "You"), line.english, line.native, line.known);
      lines.set(key, line);
      hint.remove();
      talk.append(line.box);
    }
    (who === "elder" ? line.native : line.english).textContent = text;
    talk.scrollTop = talk.scrollHeight;
    return line;
  }

  function receive(m, number) {
    const key = `${number}/${m.id}`;
    if (m.type === "partial") {
      partial ??= h("p", { class: "partial" });
      // Until a sentence is finished, English may be spelled in Telugu letters. That would help nobody.
      partial.textContent = /[^\u0000-\u024f\u2000-\u206f]/.test(m.text) ? "Listening…" : m.text;
      hint.remove();
      talk.append(partial);
      talk.scrollTop = talk.scrollHeight;
    } else if (m.type === "line") {
      partial?.remove();
      const line = bubble(key, m.who, m.text);
      line.who = m.who;
      if (m.who === "elder") line.english.textContent = "…";
    } else if (m.type === "translated") {
      const line = lines.get(key);
      if (!line) return;
      (line.who === "elder" ? line.english : line.native).textContent = m.text;
      line.known.replaceChildren(...(m.known ?? []).map((w) => h("p", {}, h("b", { lang: state.language }, w.word), ` ${w.meaning ?? ""}`)));
      if (m.about && asked?.word === m.about) answered(m.text);
      talk.scrollTop = talk.scrollHeight;
    } else if (m.type === "voice") speak(m.clips.map(blob));
    else if (m.type === "word") oldWord(m, number);
    else if (m.type === "checks") drawChecks(m.checks);
    else if (m.type === "answer") {
      lines.get(key)?.box.append(h("p", { class: "verdict" }, m.yes ? `Counted as yes` : `Counted as no`));
      if (m.approved) finish("words", m.approved);
    } else if (m.type === "saved") m.stories.forEach((id) => finish("stories", id).then(askChecks));
    else if (m.type === "problem") notice(m.text);
    else if (m.type === "next" && on) swap();
  }
  const tell = (order) => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(order)); };
  const askChecks = () => tell({ checks: true });

  function oldWord(m, number) {
    if (words.querySelector(".hint")) words.replaceChildren();
    const note = h("p", {}, `The AI's guess: ${m.guess}`);
    const button = h("button", { class: "primary", onclick: () => {
      if (number !== connection) return notice("That part of the call is already saved. You can ask from the words page.");
      asked = { word: m.word, note, card };
      button.disabled = true;
      note.textContent = `Asking ${elder}… The next thing ${elder} says is kept as the meaning.`;
      tell({ ask: m.word });
    } }, `Ask ${elder} what it means`);
    const card = h("div", { class: "found" }, h("h3", { lang: state.language }, m.word), note, button);
    words.prepend(card);
  }
  function answered(text) {
    const { word, note, card } = asked;
    note.textContent = `${elder}: “${[card.said, text].filter(Boolean).join(" ")}”`;
    card.said = [card.said, text].filter(Boolean).join(" ");
    if (waiting.has(word)) return;
    waiting.add(word);
    const save = h("button", { class: "primary", onclick: () => { save.replaceWith(h("p", {}, "Writing it down…")); asked = null; tell({ answered: true }); } }, "That's the meaning, keep it");
    card.querySelector("button").replaceWith(save);
  }

  // What the elder has to confirm is read aloud too, and a spoken yes or no is enough.
  const ABOUT = { spelling: "Is this the word?", form: "Is it also said like this?", meaning: "Is this what it means?", try: "Did you say it right?" };
  function drawChecks(list) {
    checks.replaceChildren(...(list.length ? [h("h2", {}, `Check with ${elder}`), ...list.map((c) => {
      const button = h("button", { class: "secondary", onclick: () => { button.disabled = true; setTimeout(() => { button.disabled = false; }, 8000); tell({ check: c.id }); } }, icon("play"), `Ask ${elder}`);
      return h("div", { class: "found" }, h("p", {}, h("b", {}, ABOUT[c.kind])), h("p", {}, c.english), button);
    }), h("p", { class: "hint" }, `${elder} hears it and just says yes or no.`)] : []));
  }

  function hangUp() {
    say("Saving…");
    on = false;
    queue.length = 0;
    voice.pause();
    const last = socket;
    if (last?.readyState !== WebSocket.OPEN) return after();
    last.send('{"end":true}');
    const done = setTimeout(after, 40000);
    last.addEventListener("close", () => { clearTimeout(done); after(); });
  }
  function after() {
    if (!mic) return;
    on = false;
    mic.close();
    mic = null;
    main.replaceChildren(h("section", { class: "prepare" }, h("h1", {}, "Call ended"),
      h("p", {}, `What ${elder} said is being written down now. It will be in the stories in about a minute. Your own voice was not kept.`),
      h("div", { class: "actions" }, h("a", { class: "primary", href: `/k/${token}#stories` }, `Open ${elder}'s stories`),
        h("button", { class: "secondary", onclick: () => location.reload() }, "Back to the call"))), h("section", { class: "stage" }, talk));
  }
  addEventListener("pagehide", () => { if (socket?.readyState === WebSocket.OPEN) socket.send('{"end":true}'); });

  before();
}
