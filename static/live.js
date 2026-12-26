// The call screen. The elder is on an ordinary phone, on speaker, beside this computer. They only pick up and talk.
// This page listens, shows what they say in English, and says the grandchild's words aloud in the elder's language.
// One microphone hears both of them, so they take turns, and the switch under the talk says whose turn it is.
import { api, app, base, finish, h, icon, mayRecordMe, notice, post, practiceBar, sampleBar, sure, token } from "./common.js";

const PIECE = 1600; // samples sent at a time, a tenth of a second

export async function live() {
  const state = await api(base);
  const elder = state.elder_name, language = state.language_name;
  document.title = `Call ${elder}`;
  let mic = null, socket = null, on = false, asked = null, turn = "kid";
  const waiting = new Set(); // words that are being explained
  const replies = new Map(); // what the elder answered to each question, until it is settled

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
  // question is the number of a question for the elder. They can answer it only once all of it has been played.
  async function speak(urls, question) {
    queue.push({ urls, question });
    if (speaking) return;
    speaking = true;
    document.body.classList.add("speaking");
    drawTurn();
    let heard;
    while (queue.length) {
      const next = queue.shift();
      let whole = true;
      for (const url of next.urls) {
        try {
          voice.src = url;
          await voice.play();
          await new Promise((done) => { voice.onended = voice.onerror = voice.onpause = done; });
          whole &&= voice.ended;
        } catch (error) { console.warn("Could not play", error); whole = false; }
        if (url.startsWith("blob:")) URL.revokeObjectURL(url);
      }
      if (next.question) heard = whole ? next.question : null;
      if (next.question && !whole && on) notice("The question could not be played. Ask again.");
    }
    await new Promise((r) => setTimeout(r, 250)); // the room rings a little after the voice stops
    speaking = false;
    document.body.classList.remove("speaking");
    if (on) take("elder", heard); // whatever was said aloud was for the elder, so now they answer
  }
  const say = (text) => { status.textContent = text; };
  const blob = (data) => URL.createObjectURL(new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], { type: "audio/wav" }));

  // ---- Whose turn it is ----

  const side = (who, name, text) => h("button", { onclick: () => take(who) }, icon(name), text);
  const sides = { kid: side("kid", "mic", "You talk"), elder: side("elder", "phone", `${elder} talks`) };
  const turns = h("div", { class: "turns" }, h("div", { role: "group", "aria-label": "Whose turn it is" }, sides.kid, sides.elder),
    h("p", { class: "hint" }, "The space bar switches too. ", h("button", { class: "link", onclick: stopHer }, `${elder} wants to stop being recorded`)));

  async function stopHer() {
    if (!await sure(`Stop recording ${elder}? This ends the live translation. What ${elder} said on this call and is not saved yet is deleted.`, "Stop recording", "Go on")) return;
    try { await post(`${base}/consent`, { yes: false, on_call: true }); } catch (error) { return notice(error.message); }
    state.consent_at = null;
    if (socket) socket.heard = false; // not another sound. The server ends the call a moment later, and says so
  }

  function take(who, played) {
    if (speaking) return;
    turn = who;
    tell(played ? { turn, played } : { turn });
    drawTurn();
  }
  function drawTurn() {
    for (const [who, button] of Object.entries(sides)) {
      button.setAttribute("aria-pressed", !speaking && who === turn);
      button.disabled = speaking;
    }
    say(speaking ? `Speaking ${language} to ${elder}…` : turn === "kid" ? "Your turn. Speak English, then stop for a moment."
      : `${elder}'s turn. What ${elder} says comes up in English.`);
  }
  addEventListener("keydown", (e) => {
    if (!on || e.code !== "Space" || e.repeat || document.activeElement !== document.body) return;
    e.preventDefault();
    take(turn === "kid" ? "elder" : "kid");
  });
  // A button that was clicked would keep the space bar for itself.
  addEventListener("click", (e) => { if (e.detail) e.target.closest?.("button")?.blur(); });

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
      state.sample && h("p", { class: "visitor" }, `This is a sample family, so nobody will pick up. To try it, play both sides yourself: speak English as ${state.kid_name}, and ${language} as ${elder}. Your voice is recorded in your own copy of the sample only, after you have agreed as both of them.`),
      state.consent_at ? begin : agree()));
  }

  // The elder has to agree first. They hear the question on the phone and answer aloud, and nothing is sent anywhere.
  function agree() {
    if (state.obstacle) return h("p", { class: "agree" }, state.obstacle);
    const answer = async (yes) => {
      try {
        await post(`${base}/consent`, { yes, on_call: true });
        Object.assign(state, await api(base)); // after a no, it says when they can be asked again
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
        if (m.type === "ready") {
          me.heard = true;
          me.send(JSON.stringify({ turn }));
          ready(me);
        }
        if (m.type === "ended") ended = true;
        if (m.type === "stopped") {
          ended = true;
          if (m.who === "elder") state.consent_at = null;
          failed(new Error(m.text));
          if (socket === me) after(m.text);
        }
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
    if (!await mayRecordMe(state)) return;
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
    hint.textContent = `Say hello in English, then stop for a moment. ${elder} hears it in ${language}, and then it is ${elder}'s turn. Press the space bar when you want to talk again.`;
    talk.replaceChildren(hint);
    main.replaceChildren(
      h("section", { class: "stage" }, h("div", { class: "bar" }, status,
        h("button", { class: "danger", onclick: hangUp }, icon("phone"), "End")), talk, turns),
      h("aside", {}, h("h2", {}, `Old words ${elder} just used`), words, checks));
    words.replaceChildren(h("p", { class: "hint" }, "They appear here as they come up, and you can ask at once."));
    drawTurn();
  }

  // One sentence. If the server can't tell from the turns who said it, the grandchild is asked, and can always correct it.
  function bubble(key, m, number) {
    let line = lines.get(key);
    if (!line) {
      line = { name: h("b", {}), native: h("p", { class: "native" }), english: h("p", { class: "english" }), known: h("div", { class: "known" }), whose: h("div", { class: "whose" }) };
      line.box = h("div", {}, h("div", { class: "who" }, line.name, line.whose), line.english, line.native, line.known);
      lines.set(key, line);
      hint.remove();
      talk.append(line.box);
    }
    line.who = m.who;
    line.box.className = `line ${m.who ?? "unclear"}`;
    line.name.textContent = { elder, kid: "You" }[m.who] ?? "Who said this?";
    const foreign = /[\u0900-\u0d7f]/.test(m.text), hers = m.who === "elder" || !m.who && foreign;
    line.native.textContent = hers ? m.text : "";
    line.english.textContent = hers ? (m.who ? "…" : "") : m.text;
    const correct = (who, text, cls) => h("button", { class: cls, onclick: () => {
      if (number !== connection) return notice("That part of the call is already saved.");
      line.whose.replaceChildren();
      if (who === "kid") for (const card of words.querySelectorAll(`[data-line="${key}"]`)) card.remove();
      tell({ whose: m.id, who });
    } }, text);
    line.whose.replaceChildren(...(m.who === "elder" ? [correct("kid", `Not ${elder}`, "link")]
      : m.who === "kid" ? [correct("elder", `That was ${elder}`, "link")]
      : [correct("kid", "That was me", "secondary"), correct("elder", `That was ${elder}`, "secondary")]));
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
      bubble(key, m, number);
    } else if (m.type === "translated") {
      const line = lines.get(key);
      if (!line) return;
      (line.who === "elder" ? line.english : line.native).textContent = m.text;
      line.known.replaceChildren(...(m.known ?? []).map((w) => h("p", {}, h("b", { lang: state.language }, w.word), ` ${w.meaning ?? ""}`)));
      if (m.about && asked?.word === m.about) answered(m.text);
      talk.scrollTop = talk.scrollHeight;
    } else if (m.type === "voice") speak(m.clips.map(blob), m.question);
    else if (m.type === "word") oldWord(m, number, key);
    else if (m.type === "checks") drawChecks(m.checks);
    else if (m.type === "heard" || m.type === "unsure") {
      replies.set(m.check, m);
      drawChecks();
    } else if (m.type === "answer") {
      replies.delete(m.check);
      lines.get(key)?.box.append(h("p", { class: "verdict" }, m.yes ? `Counted as ${elder}'s yes` : `Counted as ${elder}'s no`));
      talk.scrollTop = talk.scrollHeight;
      if (m.approved) finish("words", m.approved);
    } else if (m.type === "saved") {
      m.stories.forEach((id) => finish("stories", id).then(askChecks));
      lookForChecks();
    }
    else if (m.type === "problem") notice(m.text);
    else if (m.type === "next" && on) swap();
  }
  const tell = (order) => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(order)); };
  const askChecks = () => tell({ checks: true });

  // Her explanation has to be written down and read by Sarvam first, so the questions about it come a little later.
  let looking = 0;
  function lookForChecks() {
    clearInterval(looking);
    let left = 30;
    looking = setInterval(() => { if (on && left--) askChecks(); else clearInterval(looking); }, 3000);
  }

  function oldWord(m, number, key) {
    if (words.querySelector(".hint")) words.replaceChildren();
    const note = h("p", {}, `The AI's guess: ${m.guess}`);
    const button = h("button", { class: "primary", onclick: () => {
      if (number !== connection) return notice("That part of the call is already saved. You can ask from the words page.");
      asked = { word: m.word, note, card };
      button.disabled = true;
      note.textContent = `Asking ${elder}… The next thing ${elder} says is kept as the meaning.`;
      tell({ ask: m.word });
    } }, `Ask ${elder} what it means`);
    const card = h("div", { class: "found", "data-line": key }, h("h3", { lang: state.language }, m.word), note, button);
    words.prepend(card);
  }
  function answered(text) {
    const { word, note, card } = asked;
    note.textContent = `${elder}: “${[card.said, text].filter(Boolean).join(" ")}”`;
    card.said = [card.said, text].filter(Boolean).join(" ");
    if (waiting.has(word)) return;
    waiting.add(word);
    const save = h("button", { class: "primary", onclick: () => { save.replaceWith(h("p", { class: "writing" }, "Writing it down…")); asked = null; tell({ answered: true }); } }, "That's the meaning, keep it");
    card.querySelector("button").replaceWith(save);
  }

  // What the elder has to confirm is read aloud too, and they answer by saying yes or no. This page can't know whose voice
  // it heard, so the grandchild, who was there, says whether that was the elder's own answer. Nothing is saved before that.
  const ABOUT = { spelling: "Is this the word?", form: "Is it also said like this?", meaning: "Is this what it means?", try: "Did you say it right?" };
  let shown = [];
  function drawChecks(list) {
    if (list && JSON.stringify(list) === JSON.stringify(shown)) return;
    if (list?.length) {
      clearInterval(looking);
      words.querySelectorAll(".writing").forEach((p) => { p.textContent = "Written down."; });
    }
    list = shown = list ?? shown;
    checks.replaceChildren(...(list.length ? [h("h2", {}, `Check with ${elder}`),
      ...list.map((c) => h("div", { class: "found" }, h("p", {}, h("b", {}, ABOUT[c.kind])), h("p", {}, c.english), reply(c))),
      h("p", { class: "hint" }, `${elder} hears it and says yes or no.`)] : []));
  }
  function reply(c) {
    const m = replies.get(c.id), said = m && h("b", { lang: state.language }, m.text);
    if (m?.type === "heard") {
      const settle = (hers) => () => { replies.delete(c.id); drawChecks(); tell({ confirm: c.id, yes: m.yes, hers }); };
      return [h("p", {}, "Heard: ", said, m.yes ? " That is a yes." : " That is a no."), h("p", {}, `Was that ${elder}'s own answer?`),
        h("div", { class: "actions" }, h("button", { class: "primary", onclick: settle(true) }, `Yes, ${elder} said it`),
          h("button", { class: "secondary", onclick: settle(false) }, "No"))];
    }
    const button = h("button", { class: "secondary", onclick: () => {
      replies.delete(c.id);
      button.disabled = true;
      setTimeout(() => { button.disabled = false; }, 8000);
      tell({ check: c.id });
    } }, icon("play"), m ? "Ask again" : `Ask ${elder}`);
    return [m && h("p", {}, { unclear: ["Heard: ", said, " That isn't a clear yes or no, so it doesn't count."],
      late: ["Heard: ", said, " That came long after the question, so it doesn't count."],
      more: ["Then heard: ", said, " So the answer isn't clear any more, and doesn't count."],
      whose: `That wasn't ${elder}, so it doesn't count.` }[m.why]), button];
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
  function after(why) {
    if (!mic) return;
    on = false;
    mic.close();
    mic = null;
    const agreed = Boolean(state.consent_at);
    main.replaceChildren(...[h("section", { class: "prepare" }, h("h1", {}, "Call ended"),
      agreed && why && h("p", {}, why),
      h("p", {}, agreed ? `What ${elder} said is being written down now. It will be in the stories in about a minute. Your own voice was not kept.`
        : `Nothing more is recorded, because ${elder} wants to stop. What ${elder} said on this call and was not saved yet is deleted. Older recordings are in the stories, where you can delete them too.`),
      h("div", { class: "actions" }, h("a", { class: "primary", href: `/k/${token}#stories` }, `Open ${elder}'s stories`),
        h("button", { class: "secondary", onclick: () => location.reload() }, "Back to the call"))),
      agreed && h("section", { class: "stage" }, talk)].filter(Boolean)); // what is deleted does not stay on the screen either
  }
  addEventListener("pagehide", () => { if (socket?.readyState === WebSocket.OPEN) socket.send('{"end":true}'); });

  before();
}
