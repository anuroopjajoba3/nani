import { startRecording } from "./recorder.js";

const app = document.getElementById("app");
const [, side, token] = location.pathname.split("/");
const base = `/api/f/${token}`;

// ---- Small helpers ----

// Text always goes in as text, never as HTML, because names and stories come from people.
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...children.flat().filter((c) => c != null && c !== false));
  return el;
}

const ICONS = {
  play: "M8 5v14l11-7z", pause: "M6 5h4v14H6zM14 5h4v14h-4z", stop: "M6 6h12v12H6z",
  mic: "M12 15a4 4 0 0 0 4-4V6a4 4 0 0 0-8 0v5a4 4 0 0 0 4 4zm7-4a7 7 0 0 1-6 6.9V21h-2v-3.1A7 7 0 0 1 5 11h2a5 5 0 0 0 10 0z",
  phone: "M6.600 10.800a15 15 0 0 0 6.600 6.600l2.200-2.200a1 1 0 0 1 1-.25 11.500 11.500 0 0 0 3.600.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.500a1 1 0 0 1 1 1c0 1.250.2 2.450.57 3.570a1 1 0 0 1-.25 1z",
  next: "M5 5v14l9-7zM16 5h3v14h-3z", send: "M3 20v-6l9-2-9-2V4l19 8z",
  again: "M12 5V1L6 6.500l6 5.500V8a5 5 0 1 1-5 5H4a8 8 0 1 0 8-8z",
  check: "m9.5 17.5-5-5L6 11l3.5 3.5L18 6l1.5 1.5z",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

async function api(path, options) {
  let response;
  try { response = await fetch(path, options); }
  catch { throw new Error("Could not reach Nani. Check your connection and try again."); }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof body.detail === "string" ? body.detail : "Something went wrong. Please try again.");
  }
  return body;
}
const post = (path, data) => api(path, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data ?? {}),
});
function postAudio(path, blob, fields = {}) {
  const form = new FormData();
  form.append("audio", blob, "voice.wav");
  for (const [k, v] of Object.entries(fields)) if (v != null) form.append(k, v);
  return api(path, { method: "POST", body: form });
}

let noticeTimer;
function notice(text) {
  const el = document.getElementById("notice");
  el.textContent = text;
  el.classList.add("show");
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => el.classList.remove("show"), 6000);
}

const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const date = (iso) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const practiceBar = () => h("p", { class: "practice" },
  "Practice mode: no Sarvam key found, so captions are samples and voices are a chime.");

// ---- Setup ----

async function setup() {
  const config = await api("/api/config");
  const button = h("button", { class: "primary" }, "Start our family archive");
  const form = h("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      button.disabled = true;
      try {
        const { kid_link } = await post("/api/families", Object.fromEntries(new FormData(form)));
        location.href = kid_link;
      } catch (error) { notice(error.message); button.disabled = false; }
    },
  },
    h("label", {}, "What do you call them?",
      h("input", { name: "elder_name", required: true, maxlength: 40, placeholder: "Nani, Ammamma, Thatha…", autocomplete: "off" })),
    h("fieldset", {}, h("legend", {}, "They are your"),
      h("div", { class: "choices" }, [["Female", "Grandmother"], ["Male", "Grandfather"]].map(([v, text], i) =>
        h("label", {}, h("input", { type: "radio", name: "elder_gender", value: v, checked: i === 0 }), h("span", {}, text))))),
    h("label", {}, "Your name",
      h("input", { name: "kid_name", required: true, maxlength: 40, autocomplete: "given-name" })),
    h("fieldset", {}, h("legend", {}, "The language they speak"),
      h("div", { class: "choices" }, config.languages.map((l, i) => h("label", {},
        h("input", { type: "radio", name: "language", value: l.code, checked: i === 0 }),
        h("span", {}, h("b", { lang: l.code }, l.own_name), l.name))))),
    h("fieldset", {}, h("legend", {}, "The voice that speaks your replies"),
      h("div", { class: "choices" }, [["Female", "A woman's voice"], ["Male", "A man's voice"]].map(([v, text], i) =>
        h("label", {}, h("input", { type: "radio", name: "voice", value: v, checked: i === 0 }), h("span", {}, text))))),
    button);
  app.replaceChildren(...[config.practice && practiceBar(), h("main", { class: "setup" },
    h("section", { class: "pitch" },
      h("h1", {}, "Hear their stories. In their own voice."),
      h("p", {}, "They talk in Telugu, Hindi, Tamil or Bengali. You read along in English, answer in English, and they hear you in their language.")),
    h("section", { class: "letter" }, form))].filter(Boolean));
}

// ---- Elder ----

// Made for someone who does not read. Every step is spoken, buttons differ by colour and picture,
// and there is one way forward at a time. The words on screen only help a family member beside them.
async function elder() {
  let state, recorder, recording, turn = 0;
  document.body.classList.add("elder");

  // One audio element throughout: once a tap has allowed it to play, phones let it keep playing.
  const voice = new Audio();
  const clips = new Map(); // fetched ahead, so instructions still play if the connection drops
  const guide = (key) => `${base}/guide/${key}`;
  const clip = (url) => {
    if (!clips.has(url)) {
      const loading = fetch(url).then((r) => { if (!r.ok) throw new Error(r.status); return r.blob(); })
        .then((blob) => URL.createObjectURL(blob));
      loading.catch(() => clips.delete(url));
      clips.set(url, loading);
    }
    return clips.get(url);
  };

  function hush() {
    turn++;
    voice.pause();
    document.body.classList.remove("speaking");
  }

  // Plays clips one after another. Resolves to false if something interrupted them.
  async function speak(...urls) {
    hush();
    const mine = turn;
    document.body.classList.add("speaking");
    for (const url of urls) {
      try {
        const source = await clip(url);
        if (mine !== turn) return false;
        voice.src = source;
        await voice.play();
        await new Promise((done) => {
          voice.onended = voice.onerror = done;
          voice.onpause = () => { if (!voice.ended) done(); };
        });
      } catch (error) { console.warn("Could not play", url, error); }
      if (mine !== turn) return false;
    }
    document.body.classList.remove("speaking");
    return true;
  }

  const show = (...children) => {
    app.replaceChildren(...[state?.practice && practiceBar(), h("main", {}, children)].filter(Boolean));
  };
  const button = (name, cls, label, onclick) =>
    h("button", { class: `big ${cls}`, "aria-label": label, onclick }, h("span", { class: "disc" }, icon(name)));

  async function load() {
    state = await api(base);
    document.documentElement.lang = state.language;
    const prompt = state.prompts[0];
    ["from", "daily", "howto", "free", "sent", "fail", "short", "mic"].forEach((key) => clip(guide(key)).catch(() => {}));
    if (prompt) clip(`${base}/audio/prompt/${prompt.id}`).catch(() => {});
  }

  function tellPrompt() {
    const prompt = state.prompts[0];
    return prompt
      ? speak(guide(prompt.kind === "daily" ? "daily" : "from"), `${base}/audio/prompt/${prompt.id}`, guide("howto"))
      : speak(guide("free"));
  }

  // Phones stay silent until the screen is touched, so the first screen is one button and nothing else.
  function welcome() {
    show(button("play", "start", state.guide.daily, () => { home(); }));
  }

  function home() {
    const prompt = state.prompts[0];
    recording = null;
    if (state.problem) console.warn(state.problem);
    show(
      h("p", { class: "words" }, prompt ? prompt.native : state.guide.free),
      button("play", "listen", state.guide.daily, () => {
        if (document.body.classList.contains("speaking")) hush(); else tellPrompt();
      }),
      button("mic", "record", state.guide.howto, () => record(prompt)),
      state.prompts.length > 1 && button("next", "skip", "Next", () => skip(prompt)));
    tellPrompt();
  }

  async function skip(prompt) {
    hush();
    state.prompts = state.prompts.filter((p) => p !== prompt);
    home();
    post(`${base}/prompts/${prompt.id}/done`).catch(() => {});
  }

  async function record(prompt) {
    hush();
    const time = h("p", { class: "time" }, "0:00");
    const stop = button("stop", "record live", state.guide.howto, () => finish(prompt));
    try {
      recorder = await startRecording({
        onLevel: (v) => stop.style.setProperty("--level", v.toFixed(2)),
        onTime: (s) => { time.textContent = clock(s); },
        onLimit: () => finish(prompt),
      });
    } catch (error) {
      console.warn("Microphone", error);
      notice("Allow the microphone for this page in the phone's settings.");
      speak(guide("mic"));
      return;
    }
    show(stop, time);
  }

  async function finish(prompt) {
    if (!recorder) return;
    const current = recorder;
    recorder = null;
    recording = await current.stop();
    if (recording.seconds < 0.8) {
      recording = null;
      speak(guide("short"));
      show(button("mic", "record", state.guide.short, () => record(prompt)));
      return;
    }
    send(prompt);
  }

  // Sends by itself, so there is no "send" step to understand. The recording is kept until it arrives.
  async function send(prompt) {
    hush();
    show(h("span", { class: "disc sending" }, icon("send")));
    for (let attempt = 1; ; attempt++) {
      try {
        await postAudio(`${base}/stories`, recording.blob, { prompt_id: prompt?.id });
        break;
      } catch (error) {
        console.warn("Sending", error);
        if (attempt < 3) { await new Promise((r) => setTimeout(r, 1500 * attempt)); continue; }
        show(button("again", "retry", state.guide.fail, () => send(prompt)));
        speak(guide("fail"));
        return;
      }
    }
    recording = null;
    show(h("span", { class: "disc done" }, icon("check")));
    state.prompts = state.prompts.filter((p) => p !== prompt);
    const said = speak(guide("sent"));
    await load().catch(() => {});
    const finished = await said;
    await new Promise((r) => setTimeout(r, finished ? 800 : 2500));
    if (!recorder && !recording) home();
  }

  show(h("span", { class: "disc sending" }, icon("play")));
  await load();
  welcome();
  // When she comes back to the page, look for new messages, but never while she is speaking.
  document.addEventListener("visibilitychange", async () => {
    if (document.hidden) { if (!recorder) hush(); return; }
    if (recorder || recording) return;
    await load().catch(() => {});
    if (!recorder && !recording) welcome();
  });
}

// ---- Practice phone call ----

// Plays out the call an elder would get on an ordinary phone: answer, listen, talk, done.
// It ends by itself when they go quiet, so there is nothing to press after answering.
const QUIET_AFTER_TALK = 5;   // seconds of silence that mean they have finished
const WAIT_FOR_TALK = 9;    // seconds to wait before asking again

async function call() {
  document.body.classList.add("elder", "calling");
  const state = await api(base);
  const prompt = state.prompts[0];
  const caller = h("h1", {}, state.kid_name);
  const status = h("p", { class: "time" }, "Calling…");
  const voice = new Audio();
  let live = true, recorder = null, stopWaiting = null;

  const clips = {};
  const load = (key, url) => {
    clips[key] = fetch(url).then((r) => { if (!r.ok) throw new Error(r.status); return r.blob(); }).then((b) => URL.createObjectURL(b));
    clips[key].catch(() => {});
  };
  ["hello", "free", "talk", "still", "bye", "bye_empty"].forEach((key) => load(key, `${base}/guide/${key}`));
  if (prompt) {
    load("intro", `${base}/guide/${prompt.kind === "daily" ? "daily" : "from"}`);
    load("prompt", `${base}/audio/prompt/${prompt.id}`);
  }

  async function say(...keys) {
    for (const key of keys) {
      if (!live) return;
      try {
        voice.src = await clips[key];
        await voice.play();
        await new Promise((done) => { voice.onended = voice.onerror = voice.onpause = done; });
      } catch (error) { console.warn("Could not play", key, error); }
    }
  }

  // Records until they have talked and then gone quiet. Resolves to null if they never spoke.
  async function listen(patience) {
    let level = 0, loudFor = 0, quietFor = 0, talked = false, last = 0, finish;
    const quietest = []; // the lowest level in each of the last 10 seconds
    const ended = new Promise((resolve) => { finish = resolve; });
    recorder = await startRecording({
      onLevel: (v) => { level += (v - level) * 0.05; }, // smoothed over about a tenth of a second
      onTime: (s) => {
        const step = s - last;
        last = s;
        status.textContent = clock(s);
        // Speech always has gaps, so the quietest recent moment is the noise of the room.
        // Comparing with that keeps a fan or a street from counting as talking.
        const second = Math.floor(s) % 10;
        if (Math.floor(s) !== Math.floor(s - step)) quietest[second] = level;
        quietest[second] = Math.min(quietest[second] ?? level, level);
        const room = Math.min(...quietest.filter((v) => v !== undefined));
        if (level > Math.max(0.04, Math.min(0.25, room * 2.5))) { loudFor += step; quietFor = 0; } else quietFor += step;
        if (loudFor > 0.4) talked = true;
        if (talked ? quietFor > QUIET_AFTER_TALK : s > patience) finish();
      },
      onLimit: () => finish(),
    });
    stopWaiting = finish;
    await ended;
    const current = recorder;
    recorder = null;
    const recording = await current.stop();
    return talked ? recording : null;
  }

  function hangUp(text) {
    live = false;
    voice.pause();
    app.replaceChildren(h("main", {}, caller, h("p", { class: "words" }, text),
      h("button", { class: "quiet", onclick: () => location.reload() }, "Call again")));
  }

  async function answer() {
    app.replaceChildren(h("main", {}, caller, status,
      h("button", { class: "big record", "aria-label": "Hang up", onclick: () => { live = false; voice.pause(); stopWaiting?.(); } },
        h("span", { class: "disc hang" }, icon("phone")))));
    status.textContent = "0:00";
    let recording = null;
    try {
      await say("hello", ...(prompt ? ["intro", "prompt"] : []), "talk");
      if (live) recording = await listen(WAIT_FOR_TALK);
      if (live && !recording) { await say("still"); if (live) recording = await listen(WAIT_FOR_TALK); }
    } catch (error) {
      console.warn("Microphone", error);
      return hangUp("The microphone is off. Allow it in the browser's site settings, then call again.");
    }
    if (!recording) { await say("bye_empty"); return hangUp("Call ended. Nothing was recorded."); }
    // Hanging up is a normal way to finish, so what was said is still sent.
    const sending = postAudio(`${base}/stories`, recording.blob, { prompt_id: prompt?.id });
    sending.catch(() => {});
    await say("bye");
    try { await sending; hangUp(`Call ended. ${state.kid_name} can hear the story now.`); }
    catch (error) {
      live = false;
      const retry = h("button", { class: "quiet", onclick: async () => {
        try { await postAudio(`${base}/stories`, recording.blob, { prompt_id: prompt?.id }); hangUp("The story is saved now."); }
        catch (e) { notice(e.message); }
      } }, "Save again");
      app.replaceChildren(h("main", {}, caller, h("p", { class: "words" }, `The call was recorded but not saved. ${error.message}`), retry));
    }
  }

  app.replaceChildren(...[state.practice && practiceBar(), h("main", {}, caller, status,
    h("button", { class: "big start answer", "aria-label": "Answer", onclick: answer }, h("span", { class: "disc" }, icon("phone"))),
    h("p", {}, "Practice call. On a real phone, they would only hear it ring and pick up."))].filter(Boolean));
}

// ---- Grandchild ----

async function grandchild() {
  let state = await api(base), openId = state.stories[0]?.id ?? null, query = "", shown = "";
  document.title = `${state.elder_name}'s stories`;

  const story = h("section", { class: "story" });
  const list = h("ol", { class: "archive" });
  const count = h("p", { class: "count" });
  const search = h("input", {
    type: "search", placeholder: "Search their words, topics, questions", "aria-label": "Search stories",
    oninput: () => { query = search.value; drawList(); },
  });

  const share = h("button", {
    class: "secondary",
    onclick: async () => {
      const url = location.origin + state.elder_link;
      try {
        if (navigator.share && matchMedia("(pointer: coarse)").matches) await navigator.share({ url });
        else { await navigator.clipboard.writeText(url); notice(`${state.elder_name}'s link is copied. Send it only to them.`); }
      } catch (e) { if (e.name !== "AbortError") prompt(`${state.elder_name}'s link`, url); }
    },
  }, `Copy ${state.elder_name}'s link`);

  const dictionary = h("section", { class: "dictionary" });
  const tab = h("button", { class: "secondary", onclick: () => showWords(!wordsOpen) }, `${state.elder_name}'s words`);
  let wordsOpen = false;

  app.replaceChildren(...[state.practice && practiceBar(),
    h("header", {}, h("h1", {}, `${state.elder_name}'s stories`),
      h("div", { class: "actions" }, tab, share, h("a", { class: "primary", href: state.call_link, target: "_blank", rel: "noopener" }, icon("phone"), "Practice call"))),
    h("main", { class: "desk" }, story,
      h("aside", {}, h("h2", {}, "All stories"), search, count, list)),
    dictionary].filter(Boolean));
  dictionary.hidden = true;

  // ---- Their words ----

  const clip = new Audio();
  let clipEnd = Infinity;
  clip.addEventListener("timeupdate", () => { if (clip.currentTime >= clipEnd) clip.pause(); });
  // Plays the elder's real recording, from one moment to another.
  const playClip = (id, start = 0, end = Infinity) => {
    story.querySelector("audio")?.pause();
    clip.pause();
    clipEnd = end;
    clip.src = `${base}/audio/story/${id}#t=${start}`;
    clip.play().catch(() => notice("Could not play that recording."));
  };
  const listenTo = (label, ...where) =>
    h("button", { class: "link", onclick: () => playClip(...where) }, icon("play"), label);

  function showWords(open) {
    wordsOpen = open;
    clip.pause();
    story.querySelector("audio")?.pause();
    app.querySelector(".desk").hidden = open;
    dictionary.hidden = !open;
    tab.textContent = open ? "Back to stories" : `${state.elder_name}'s words`;
    if (open) drawWords();
  }

  function drawWords() {
    const known = state.words.filter((w) => w.status === "explained");
    const asked = state.words.filter((w) => w.status === "asked").length;
    const entries = h("dl", {});
    const none = h("p", {});
    const find = h("input", { type: "search", placeholder: "Search a word or a meaning", "aria-label": "Search words", oninput: draw });
    function draw() {
      const q = find.value.trim().toLowerCase();
      const found = known.filter((w) => `${w.word} ${w.meaning}`.toLowerCase().includes(q));
      none.textContent = found.length ? "" : known.length ? `${state.elder_name} hasn't explained that one yet.`
        : `No words yet. Open a story, choose a word, and ask ${state.elder_name} what it means.`;
      entries.replaceChildren(...found.map((w) => h("div", { class: "letter" },
        h("dt", { lang: state.language }, w.word),
        h("dd", {}, h("p", {}, w.meaning),
          w.guess && h("p", { class: "guess" }, `The AI had guessed: ${w.guess}`),
          h("div", { class: "actions" },
            listenTo(`Hear ${state.elder_name} explain it`, w.answer_id),
            listenTo("Hear it in the story", w.story_id, w.start, w.end))))));
    }
    draw();
    dictionary.replaceChildren(h("h2", {}, `${state.elder_name}'s words`),
      h("p", { class: "from" }, `Every meaning here comes from ${state.elder_name}, not from the AI.`,
        asked ? ` ${asked} still to be answered.` : ""), find, none, entries);
  }

  function wordList(s) {
    const mine = state.words.filter((w) => w.story_id === s.id);
    const act = (button, path, data) => {
      button.disabled = true;
      return post(`${base}/words${path}`, data).then(refresh).then(drawStory)
        .catch((e) => { notice(e.message); button.disabled = false; });
    };
    const rows = mine.map((w) => {
      const spelling = h("input", { value: w.word, maxlength: 60, lang: state.language, "aria-label": "The word" });
      return h("li", {},
        w.status === "found" ? spelling : h("b", { lang: state.language }, w.word),
        h("p", {}, w.status === "explained" ? w.meaning : w.status === "asked" ? `Waiting for ${state.elder_name} to explain it.`
          : w.answer_id ? `${state.elder_name} answered, but no meaning came through. You can ask again.`
          : w.guess ? `The AI's guess: ${w.guess}` : "Added by you"),
        h("div", { class: "actions" }, listenTo("Hear it", w.story_id, w.start, w.end),
          w.answer_id && listenTo("Hear the answer", w.answer_id),
          w.status === "found" && h("button", { class: "secondary", onclick: (e) => act(e.currentTarget, `/${w.id}/ask`, { word: spelling.value }) }, `Ask ${state.elder_name}`),
          w.status === "found" && h("button", { class: "link", onclick: (e) => act(e.currentTarget, `/${w.id}/dismiss`) }, "Skip")));
    });
    const line = h("select", { "aria-label": "Where it was said" },
      s.captions.map((c, i) => h("option", { value: i }, `${clock(c.start)}  ${c.english || c.native}`)));
    const word = h("input", { maxlength: 60, placeholder: "The word, as they say it", "aria-label": "Word to add" });
    return h("section", { class: "words-found" }, h("h3", {}, "Words to ask about"),
      h("p", { class: "from" }, "Listen first and fix the spelling if it's wrong. Rare words are the ones AI mishears."),
      rows.length > 0 && h("ul", {}, rows),
      h("details", {}, h("summary", {}, "Add a word you heard"), line, word,
        h("button", { class: "secondary", onclick: (e) => {
          if (!word.value.trim()) { word.focus(); return; }
          act(e.currentTarget, "", { story_id: s.id, line: Number(line.value), word: word.value });
        } }, "Add word")));
  }

  const searchable = (s) => [s.title, s.question, ...s.topics,
    ...s.captions.flatMap((c) => [c.english, c.native])].join(" ").toLowerCase();

  function drawList() {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const found = state.stories.filter((s) => { const text = searchable(s); return words.every((w) => text.includes(w)); });
    count.textContent = !state.stories.length ? "Stories will collect here."
      : words.length ? (found.length ? `${found.length} of ${state.stories.length}` : "No story mentions that yet.") : "";
    list.replaceChildren(...found.map((s) => h("li", {},
      h("button", { "aria-current": s.id === openId ? "true" : null, onclick: () => open(s.id) },
        h("b", {}, s.title || (s.status === "failed" ? "Captions didn't finish" : "Writing captions…")),
        h("span", {}, `${date(s.created)} · ${clock(s.seconds)}`)))));
  }

  const snapshot = (s) => JSON.stringify([s ?? null, state.words.filter((w) => w.story_id === s?.id)]);

  function open(id) {
    openId = id;
    drawStory();
    drawList();
    if (matchMedia("(max-width: 860px)").matches) story.scrollIntoView({ behavior: "smooth" });
  }

  function drawStory() {
    story.querySelector("audio")?.pause();
    const s = state.stories.find((x) => x.id === openId);
    shown = snapshot(s);
    if (!s) {
      story.replaceChildren(h("article", { class: "letter" },
        h("h2", {}, `Ask ${state.elder_name} something`),
        h("p", {}, `Open their link on ${state.elder_name}'s phone, allow the microphone, and add the page to the home screen. After that they tap once, and everything is spoken in ${state.language_name}. You can also ask your own question.`)),
        composer(null, ["What was your wedding day like?", "What games did you play as a child?"]));
      return;
    }
    story.replaceChildren(h("article", { class: "letter" },
      h("div", { class: "postmark", "aria-hidden": "true" }, new Date(s.created).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })),
      s.question && h("p", { class: "from" }, s.question_kind === "kid" ? "You said: " : "Asked: ", s.question),
      h("h2", {}, s.title || `A new story from ${state.elder_name}`),
      player(s),
      s.status === "working" && h("p", { class: "working" }, "Writing the captions. You can listen now."),
      s.status === "failed" && h("div", { class: "failed" }, h("p", {}, s.error, " The recording is safe."),
        h("button", { class: "secondary", onclick: () => post(`${base}/stories/${s.id}/retry`).then(refresh).catch((e) => notice(e.message)) }, "Try captions again")),
      s.topics.length > 0 && h("p", { class: "topics" }, s.topics.map((topic) =>
        h("button", { onclick: () => { search.value = query = topic; drawList(); } }, topic)))),
      s.status === "ready" && s.question_kind !== "word" ? wordList(s) : "",
      composer(s.id, s.follow_ups));
  }

  function player(s) {
    const audio = h("audio", { src: `${base}/audio/story/${s.id}`, preload: "metadata" });
    const toggle = h("button", { class: "disc", "aria-label": "Play", onclick: () => (audio.paused ? audio.play() : audio.pause()) }, icon("play"));
    const bar = h("input", { type: "range", min: 0, max: s.seconds, step: 0.1, value: 0, "aria-label": "Position", oninput: () => { audio.currentTime = bar.value; } });
    const time = h("span", { class: "time" }, clock(s.seconds));
    const lines = s.captions.map((c) => h("button", {
      class: "line", onclick: () => { audio.currentTime = c.start; audio.play(); },
    }, h("span", {}, c.english), h("span", { class: "native", lang: state.language }, c.native)));
    const draw = () => {
      toggle.replaceChildren(icon(audio.paused ? "play" : "pause"));
      toggle.setAttribute("aria-label", audio.paused ? "Play" : "Pause");
      bar.value = audio.currentTime;
      time.textContent = clock(audio.paused && !audio.currentTime ? s.seconds : audio.currentTime);
      const started = audio.currentTime > 0 && !audio.ended;
      s.captions.forEach((c, i) => lines[i].classList.toggle("now", started && audio.currentTime >= c.start && audio.currentTime < c.end));
    };
    for (const e of ["play", "pause", "timeupdate", "ended", "seeked"]) audio.addEventListener(e, draw);
    return h("div", { class: "player" }, audio, h("div", { class: "controls" }, toggle, bar, time), h("div", { class: "captions" }, lines));
  }

  function composer(storyId, ideas) {
    const text = h("textarea", { rows: 3, maxlength: 800, "aria-label": "Your message", placeholder: "Type in English, or record your voice" });
    let recorder = null;
    const voice = h("button", { class: "secondary", onclick: toggleVoice }, icon("mic"), "Record");
    const send = h("button", { class: "primary", onclick: submit }, `Send in ${state.language_name}`);
    const label = (name, words) => voice.replaceChildren(icon(name), words);

    async function toggleVoice() {
      if (!recorder) {
        try {
          recorder = await startRecording({ onTime: (s) => label("stop", `Stop ${clock(s)}`), onLimit: toggleVoice });
          voice.classList.add("live");
        } catch { notice("The microphone is off. Allow it in your browser's site settings."); }
        return;
      }
      const current = recorder;
      recorder = null;
      voice.classList.remove("live");
      voice.disabled = send.disabled = true;
      label("mic", "Writing it down…");
      try {
        const { blob } = await current.stop();
        const heard = (await postAudio(`${base}/hear`, blob)).text;
        text.value = [text.value.trim(), heard].filter(Boolean).join(" ").slice(0, 800);
        text.focus();
      } catch (e) { notice(e.message); }
      voice.disabled = send.disabled = false;
      label("mic", "Record");
    }

    async function submit() {
      if (!text.value.trim()) { text.focus(); return; }
      send.disabled = voice.disabled = true;
      send.textContent = `Translating to ${state.language_name}…`;
      try {
        await post(`${base}/messages`, { text: text.value, story_id: storyId });
        text.value = "";
        notice(`Sent. ${state.elder_name} will hear it in ${state.language_name}.`);
        await refresh();
        drawSent();
      } catch (e) { notice(e.message); }
      send.disabled = voice.disabled = false;
      send.textContent = `Send in ${state.language_name}`;
    }

    const sent = h("div", { class: "sent" });
    function drawSent() {
      sent.replaceChildren(...state.sent.filter((m) => m.story_id === storyId).map((m) => {
        const audio = h("audio", { src: `${base}/audio/prompt/${m.id}`, preload: "none" });
        return h("div", {}, h("p", {}, m.english), h("p", { class: "native", lang: state.language }, m.native), audio,
          h("button", { class: "link", onclick: () => { audio.currentTime = 0; audio.play(); } }, `Hear it in ${state.language_name}`),
          m.done ? h("span", {}, `${state.elder_name} has seen this`) : null);
      }));
    }
    drawSent();
    return h("section", { class: "composer" },
      h("h3", {}, storyId ? `Reply to ${state.elder_name}` : "Your question"), sent,
      ideas.length > 0 && h("div", { class: "ideas" }, ideas.map((q) =>
        h("button", { onclick: () => { text.value = q; text.focus(); } }, q))),
      text, h("div", { class: "actions" }, voice, send));
  }

  async function refresh() {
    const hadNone = !state.stories.length;
    state = await api(base);
    if (hadNone && state.stories.length) openId = state.stories[0].id;
    drawList();
    // Redraw the open story only if it changed and nobody is typing or listening.
    const s = state.stories.find((x) => x.id === openId);
    const busy = story.querySelector("textarea")?.value || story.contains(document.activeElement) && document.activeElement.matches("input, select") || story.querySelector(".live") ||
      [...story.querySelectorAll("audio")].some((a) => !a.paused);
    if (snapshot(s) !== shown && !busy) drawStory();
    if (wordsOpen && !dictionary.querySelector("input")?.value && clip.paused) drawWords();
  }

  drawStory();
  drawList();
  setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 4000);
}

const start = side === "n" ? elder : side === "c" ? call : side === "k" ? grandchild : setup;
start().catch((error) => app.replaceChildren(h("main", { class: "setup" },
  h("section", { class: "letter" }, h("h1", {}, error.message), h("button", { class: "primary", onclick: () => location.reload() }, "Try again")))));
