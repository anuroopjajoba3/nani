// The page for recording a test. It talks only to record.py on this Mac, and never to Sarvam.
import { app, clock, date, h, icon, notice, sound, sure } from "/static/common.js";
import { startRecording } from "/static/recorder.js";

// The keyboard that comes with a Mac, how to type a word on it, and that word with an ending.
const TYPING = {
  "te-IN": ["Telugu", "Telugu – Transliteration", "rolu", "రోలు", "రోట్లో"],
  "hi-IN": ["Hindi", "Hindi – Transliteration", "silbatta", "सिलबट्टा", "सिलबट्टे"],
  "ta-IN": ["Tamil", "Tamil – Transliteration", "muram", "முறம்", "முறத்தில்"],
  "bn-IN": ["Bangla", "Bangla – Transliteration", "dhenki", "ঢেঁকি", "ঢেঁকিতে"],
};
const LONGEST = 29; // seconds, just under what one request to Sarvam may have
const QUIET = 0.05; // a level that speech always gets above

let state, who, refresh = () => {}, queue = Promise.resolve();
const pilot = () => state.test === "pilot";
const mine = (table) => state[table].filter((row) => row.speaker === who);
const language = () => mine("speakers")[0]?.language || "te-IN";
const pieces = (text) => text.split(/[;,]/).map((x) => x.trim()).filter(Boolean);

async function call(method, path, body) {
  const file = body instanceof Blob;
  let response;
  try {
    response = await fetch(path, { method, body: file || body === undefined ? body : JSON.stringify(body),
      headers: file || body === undefined ? {} : { "Content-Type": "application/json" } });
  } catch {
    throw new Error("The recording page has stopped. Start it again with the same command, then try once more. Keep this tab open.");
  }
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof answer.detail === "string" ? answer.detail : "That didn't work. Reload the page and try again.");
  return answer;
}

// One change at a time, so that an older one can't arrive after a newer one.
function change(method, path, body) {
  const turn = queue.then(() => call(method, path, body)).then((answer) => { state = answer; refresh(); return answer; });
  queue = turn.catch(() => {});
  return turn;
}

const part = (title, status, open, ...rest) => h("details", { class: "part", open }, h("summary", {}, title, status), h("div", {}, rest));

// ---- Who is speaking ----

function speaking() {
  const now = mine("speakers")[0], status = h("span");
  const choose = h("select", { disabled: state.answered || state.frozen && !pilot(), onchange: async () => { await save(); draw(); } }, h("option", { value: "" }, "Choose…"),
    Object.entries(state.languages).map(([code, [name, own]]) => h("option", { value: code, selected: code === now?.language }, `${name} (${own})`)));
  const agree = h("input", { type: "checkbox", checked: Boolean(now?.consent), onchange: async () => {
    if (agree.checked || !mine("words").length && !mine("sentences").length) return save();
    // Taking back a yes must work at any time, also when everything else on this page is locked.
    if (await sure("Take back your yes? Every recording, word and sentence of yours is then deleted from this Mac, with what Sarvam wrote. They can't be brought back.",
      "Delete everything of mine", "Keep it")) await change("DELETE", `/api/speakers/${who}`).catch((e) => notice(e.message));
    draw();
  } });
  const save = () => change("PUT", "/api/speakers", state.people.map((speaker) => {
    const s = state.speakers.find((x) => x.speaker === speaker);
    return speaker === who ? { speaker, language: choose.value, agreed: agree.checked } : { speaker, language: s?.language ?? "", agreed: Boolean(s?.consent) };
  })).catch((e) => notice(e.message));
  const update = () => {
    const s = mine("speakers")[0];
    status.textContent = s?.language && s.consent ? `${state.languages[s.language][0]}, agreed on ${date(`${s.consent}T12:00`)}` : "Choose a language and agree";
  };
  return [update, part("1. Who is speaking", status, !(now?.language && now.consent),
    h("label", { class: "language" }, "Which language?", choose),
    h("p", {}, "Before the first recording, the speaker agrees to this:"),
    h("ul", {},
      h("li", {}, "Sarvam gets my recordings and my words, so that its computer can write down what I say. We have set it not to keep them and not to learn from them, but we can't check that ourselves."),
      h("li", {}, "Nobody else gets them. We won't post them or use them in our video."),
      h("li", {}, "I can stop at any time by unticking the box. Then everything of mine is deleted from this Mac.")),
    h("label", { class: "tick" }, agree, "I'm the one speaking, and I agree."),
    h("p", { class: "from" }, "Only the speaker can say yes. If they're somewhere else, ask for their yes in a message or a voice note first, and keep it."))];
}

// ---- The words ----

function wordList() {
  const [name, keyboard, typed, word, ending] = TYPING[language()], lang = language().slice(0, 2);
  const status = h("span"), wrong = h("p", { class: "wrong", role: "alert" }), body = h("tbody"), lines = [];

  // words.csv has a row for each form. Here a word and its form with an ending share one line.
  function line(row = {}) {
    // A word that is corrected loses its old spelling in English letters, and gets a new one when it is saved.
    const field = (label, value, letters) => h("input", { value: value ?? "", "aria-label": label, autocomplete: "off", spellcheck: "false",
      lang: letters ? lang : "en", disabled: state.answered || state.frozen && !pilot(), oninput: grow,
      onchange: () => { if (letters) l[letters].value = ""; save(); } });
    const l = { word: field("Word", row.word, "roman"), roman: field("The word in English letters", row.roman),
      form: field("With an ending", row.form, "formRoman"), formRoman: field("That form in English letters", row.formRoman) };
    l.el = h("tr", {}, [l.word, l.roman, l.form, l.formRoman].map((x) => h("td", {}, x)), h("td", {},
      h("button", { class: "link", "aria-label": "Remove this word", onclick: () => { lines.splice(lines.indexOf(l), 1); l.el.remove(); grow(); save(); } }, icon("cross"))));
    lines.push(l);
    body.append(l.el);
  }
  const grow = () => { if (!lines.length || lines.at(-1).word.value.trim()) line(); }; // there is always an empty line to type in
  const rows = () => lines.flatMap((l) => {
    const [first, ...others] = pieces(l.word.value), [form, ...more] = pieces(l.form.value);
    return first ? [{ word: first, spelling: first, accept: others.join("; "), roman: l.roman.value },
      ...(form ? [{ word: first, spelling: form, accept: more.join("; "), roman: l.formRoman.value }] : [])] : [];
  });
  async function save() {
    try {
      await change("PUT", `/api/words/${who}`, rows());
      wrong.textContent = "";
      const roman = new Map(mine("words").map((w) => [w.spelling, w.roman]));
      for (const l of lines) { // the server spells what was left empty by rule, and the family can correct it
        l.roman.value ||= roman.get(pieces(l.word.value)[0]) ?? "";
        l.formRoman.value ||= roman.get(pieces(l.form.value)[0]) ?? "";
      }
    } catch (e) { wrong.textContent = `Not saved: ${e.message}`; }
  }

  const known = new Map();
  for (const w of mine("words")) {
    const row = known.get(w.word) ?? known.set(w.word, { word: w.word }).get(w.word), text = [w.spelling, w.accept].filter(Boolean).join("; ");
    Object.assign(row, w.spelling === w.word ? { word: text, roman: w.roman } : { form: text, formRoman: w.roman });
  }
  for (const row of known.values()) line(row);
  grow();

  const count = () => new Set(mine("words").map((w) => w.word)).size;
  const update = () => { status.textContent = `${count()} of ${state.wanted.words}`; };
  return [update, part("2. The family's words", status, count() < state.wanted.words,
    h("p", {}, pilot() ? "Twenty words that your family uses and strangers wouldn't know: pet names, places, words made up at home, old tools, food or games. Hard ones are best."
      : "Ten words that your family uses and strangers wouldn't know. None of them can come from the pilot."),
    h("p", {}, "If you'll say a word with an ending, write that form too, such as ", h("span", { lang }, ending), " for ", h("span", { lang }, word),
      ". If something can be spelled in two right ways, write both with a semicolon between them."),
    h("p", {}, "The words go to Sarvam, so leave out surnames, addresses and anything embarrassing."),
    h("details", {}, h("summary", {}, `How to type in ${name} on this Mac`),
      h("ol", {}, h("li", {}, "Open System Settings and choose Keyboard."),
        h("li", {}, "Under Text Input, press Edit beside Input Sources, and then +."),
        h("li", {}, `Choose ${name}, pick “${keyboard}”, and press Add.`),
        h("li", {}, `Pick it from the menu bar at the top of the screen. Now type ${typed} and choose `, h("span", { lang }, word), "."))),
    h("div", { class: "scroll", tabindex: 0, role: "region", "aria-label": "The family's words" }, h("table", { class: "words" },
      h("thead", {}, h("tr", {}, ["Word", "In English letters", "With an ending", "In English letters", ""].map((x) => h("th", { scope: "col" }, x)))), body)),
    wrong)];
}

// ---- One sentence ----

function sentence(first, addForm) {
  const url = `/api/recordings/${first.file}`, lang = language().slice(0, 2), below = h("div");
  let saved = first.reference, timer;
  const text = h("textarea", { rows: 2, lang, "aria-label": `What was said in ${first.file}`, placeholder: "What was said, word for word",
    oninput: () => { clearTimeout(timer); timer = setTimeout(save, 900); }, onchange: () => save() });
  text.value = saved;
  const save = async (other = "") => {
    clearTimeout(timer);
    if (text.value === saved && !other) return;
    const before = saved;
    saved = text.value;
    try { await change("PUT", url, { reference: text.value, other }); } catch (e) { saved = before; notice(e.message); }
  };
  const erase = h("button", { class: "link", onclick: async () => {
    if (await sure(`Delete ${first.file}? It can't be brought back. Delete a recording only for a noise, a slip of the tongue, two family words, an ending that isn't listed, or because nobody can tell what was said.`, "Delete")) {
      clearTimeout(timer);
      change("DELETE", url).catch((e) => notice(e.message));
    }
  } }, "Delete");
  const el = h("div", { class: "sentence" }, h("div", { class: "bar" }, sound(first.file, url), erase), text, below);

  const update = (s) => {
    for (const x of [text, erase]) x.disabled = state.answered;
    const q = s.question, own = (word) => h("b", { lang }, word);
    below.replaceChildren(...[
      q?.two && h("div", { class: "ask" }, "This has two family words, ", own(q.two[0]), " and ", own(q.two[1]), ". Each needs a sentence of its own, so delete this one and record another."),
      q?.alike && h("div", { class: "ask" }, h("p", {}, "Is ", own(q.alike), " the family's word ", own(q.word), ", with an ending that isn't in the list?",
        !pilot() && " The list is frozen, so if it is, delete this recording and record another."),
        h("div", { class: "actions" }, pilot() && h("button", { class: "secondary", onclick: () => addForm(q.word, q.alike) }, "Yes, add it to the list"),
          h("button", { class: "secondary", onclick: () => save(q.alike) }, "No, it's another word"))),
      !q && s.said && h("p", { class: "checked" }, icon("check"), "Family word: ", h("span", { lang }, s.said)),
      !q && !s.said && s.reference && h("p", { class: "from" }, "No family word in it. If there is one, write it in the list above the way it was said here."),
    ].filter(Boolean));
  };
  return { el, update };
}

// ---- Recording ----

function recording() {
  const cards = new Map(), list = h("div", { class: "sentences" }), progress = h("p"), left = h("p", { class: "from" });
  const wrong = h("p", { class: "wrong", role: "alert" }), time = h("span", { class: "time" }), level = h("span", { class: "level", hidden: true }, h("i"));
  let live = null, heard = false, loudest = 0, waiting = null;

  const label = (sign, text) => button.replaceChildren(icon(sign), text);
  const again = h("button", { class: "secondary", hidden: true, onclick: () => keep(waiting) }, "Try to save it again");
  const button = h("button", { class: "primary", onclick: () => (live ? stop() : start()) }, icon("mic"), "Record");

  async function start() {
    wrong.textContent = "";
    [heard, loudest] = [false, 0];
    button.disabled = true;
    label("mic", "Starting…");
    try {
      live = await startRecording({
        onLevel: (v) => { loudest = Math.max(loudest, v); level.style.setProperty("--level", v.toFixed(2)); },
        onTime: (s) => {
          if (!heard) { heard = true; button.disabled = false; button.classList.add("live"); label("stop", "Stop"); level.hidden = false; }
          time.textContent = clock(s);
          if (s >= LONGEST) stop();
        },
      });
    } catch (e) {
      button.disabled = false;
      label("mic", "Record");
      const stopped = await call("GET", "/api/folder").then(() => "", (problem) => problem.message); // or has record.py stopped?
      wrong.textContent = stopped || (e.name === "NotAllowedError" ? "The browser may not use the microphone. Allow it for this page, then press Record again."
        : "The microphone didn't start. Check that one is connected, then press Record again.");
    }
  }
  async function stop() {
    if (!live) return;
    const current = live;
    live = null;
    button.disabled = true; // until this one is saved
    button.classList.remove("live");
    label("mic", "Saving…");
    level.hidden = true;
    time.textContent = "";
    await keep((await current.stop()).blob);
  }
  // A recording that couldn't be saved stays here until it is.
  async function keep(blob) {
    try {
      const { added } = await change("POST", `/api/recordings?speaker=${who}`, blob);
      waiting = null;
      wrong.textContent = loudest < QUIET ? `Almost nothing can be heard in ${added}. Listen to it, and check that the right microphone is on.` : "";
    } catch (e) { waiting = blob; wrong.textContent = e.message; }
    again.hidden = !waiting;
    button.disabled = Boolean(waiting);
    label("mic", "Record");
  }
  async function bring(files) {
    const failed = [];
    for (const file of files) await change("POST", `/api/recordings?speaker=${who}`, file).catch((e) => failed.push(`${file.name}: ${e.message}`));
    wrong.textContent = failed.join(" ");
  }
  const addForm = (word, form) => change("PUT", `/api/words/${who}`,
    [...mine("words"), { word, spelling: form }].map(({ word, spelling, accept, roman }) => ({ word, spelling, accept, roman })))
    .then(draw).catch((e) => notice(`${e.message} Delete this recording, and say one of those instead.`));

  const update = () => {
    const sentences = mine("sentences"), closed = state.answered || !pilot() && !state.frozen;
    for (const [file, card] of cards) if (!sentences.some((s) => s.file === file)) { card.el.remove(); cards.delete(file); }
    for (const s of sentences) { // the newest is on top, and nobody is interrupted while typing in another one
      if (!cards.has(s.file)) { cards.set(s.file, sentence(s, addForm)); list.prepend(cards.get(s.file).el); }
      cards.get(s.file).update(s);
    }
    const times = new Map(mine("words").map((w) => [w.word, 0])), base = new Map(mine("words").map((w) => [w.spelling, w.word]));
    for (const s of sentences) if (s.said) times.set(base.get(s.said), (times.get(base.get(s.said)) ?? 0) + 1);
    const said = sentences.filter((s) => s.said).length, without = sentences.filter((s) => s.reference && !s.said && !s.question).length;
    const { each, ...of } = state.wanted, short = pilot() && said >= of.said ? [] : [...times].filter(([, n]) => n < each);
    progress.replaceChildren(h("b", {}, `With a family word: ${said} of ${of.said}. Without one: ${without} of ${of.without}.`));
    left.textContent = !short.length ? "" : `Still to say: ${short.map(([word, n]) => (each > 1 ? `${word} (${each - n} more)` : word)).join(", ")}`;
    tools.hidden = closed;
    before.hidden = !closed;
  };

  const tools = h("div", { class: "bar" }, button, level, time, again,
    h("label", { class: "secondary" }, "Add voice notes", h("input", { type: "file", multiple: true, accept: "audio/*,.ogg,.opus,.m4a,.mp4",
      onchange: async (e) => { await bring([...e.target.files]); e.target.value = ""; } })));
  const before = h("p", { class: "ask" }, state.answered ? "Sarvam has answered, so nothing here can change any more." : "The words have to be frozen before anyone records.");
  return [update, h("section", {}, h("h2", {}, "3. Record"),
    h("ol", {},
      h("li", {}, "The other person asks something that needs the word in the answer, without saying the word. They can be on the phone."),
      h("li", {}, "Press Record, wait a second, answer in your own words, wait a second, and press Stop. Only your voice should be heard."),
      h("li", {}, "Write down exactly what was said, with the endings you really used. The other person does this if they can.")),
    h("p", {}, "Say one family word in each sentence, once. ", pilot() ? "Five sentences have none, but a common word that sounds like one, such as రోడ్డు (road) for రోలు (mortar)."
      : "Some sentences have none. At least ten of those, counting both of you, have a common word that sounds like one."),
    before, tools, wrong, progress, left, list)];
}

// ---- Checking ----

function checking() {
  const answer = h("p", { class: "answer" }), next = h("div", { class: "ready" });
  const update = () => {
    answer.textContent = state.answer;
    next.hidden = !state.ready || state.answered;
  };
  next.append(h("p", {}, h("b", {}, "Everything is here, and nothing has been sent yet. ")),
    h("p", {}, "This sends it to Sarvam and costs money: ", h("code", {}, `.venv/bin/python -m experiment.run ${state.test} --go --budget ${pilot() ? 5 : 30}`)));
  return [update, h("section", {}, h("h2", {}, "4. Check"), answer, next)];
}

// ---- The page ----

function draw() {
  const parts = [speaking(), wordList(), recording(), checking()];
  refresh = () => parts.forEach(([update]) => update());
  document.title = pilot() ? "Record the pilot" : "Record the final test";
  app.replaceChildren(h("main", { class: "evidence" }, h("h1", {}, document.title),
    h("p", {}, "Nothing is sent from this page. Your recordings, words and sentences stay on this Mac."),
    state.people.length > 1 && h("div", { class: "choices", role: "radiogroup", "aria-label": "Who is speaking" }, state.people.map((person, i) =>
      h("label", {}, h("input", { type: "radio", name: "who", checked: person === who, onchange: () => { who = person; draw(); } }),
        h("span", {}, i ? "Second speaker" : "First speaker")))),
    parts.map(([, el]) => el)));
  refresh();
}

try {
  state = await call("GET", "/api/state");
  who = state.people[0];
  draw();
} catch (e) { app.replaceChildren(h("main", { class: "evidence" }, h("h1", {}, "The page can't open the tables"), h("p", {}, e.message))); }
