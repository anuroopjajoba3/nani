import { live } from "./live.js";
import { startRecording } from "./recorder.js";
import { aiState, didSheSayIt, grandchildState, stageText, tour, wordCard } from "./card.js";
import { evidence } from "./evidence.js";
import { reportCard } from "./report.js";
import { api, app, base, clip, clock, date, finish, h, hush, icon, mayRecordMe, notice, post, postAudio, practiceBar, remove, sampleBar, sampleMark, side, sound, sure, token } from "./common.js";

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
  const sample = h("button", { class: "secondary", onclick: async () => {
    sample.disabled = true;
    try { location.href = (await post("/api/sample")).kid_link; }
    catch (error) { notice(error.message); sample.disabled = false; }
  } }, "Try a sample family");
  app.replaceChildren(...[config.practice && practiceBar(), h("main", { class: "setup" },
    h("section", { class: "pitch" },
      h("h1", {}, "Every family speaks a language of its own."),
      h("p", { class: "motto" }, "One teacher. Two students."),
      h("p", {}, "Your grandmother says an old word in a story. She explains it in her own voice. Then you learn to say it, and the AI is told to listen for it."),
      h("p", {}, "She only listens, talks and presses coloured buttons, in Telugu, Hindi, Tamil or Bengali."),
      sample, h("p", { class: "small" }, "It takes a minute. Your voice isn't recorded unless you agree."),
      h("p", {}, h("a", { href: "/test" }, "How we test whether the AI learns"))),
    h("section", { class: "letter" }, form))].filter(Boolean));
}

// ---- Elder ----

// Made for someone who does not read. Every step is spoken, buttons differ by colour and picture,
// and there is one way forward at a time. The words on screen only help a family member beside them.
async function elder() {
  let state, recorder, recording, turn = 0, screens = 0, resting = false, quietSince = 0;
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
    quietSince = Date.now();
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
    quietSince = Date.now();
    document.body.classList.remove("speaking");
    return true;
  }

  const show = (...children) => {
    resting = false;
    screens++;
    app.replaceChildren(...[state?.practice && practiceBar(), state?.sample && sampleBar(), h("main", {}, children)].filter(Boolean));
  };
  const button = (name, cls, label, onclick) =>
    h("button", { class: `big ${cls}`, "aria-label": label, onclick }, h("span", { class: "disc" }, icon(name)));

  async function load() {
    state = await api(base);
    document.documentElement.lang = state.language;
    const lines = state.consent_at ? ["free", "sent", "fail", "short", "mic", "noted"] : ["consent", "no_consent"];
    for (const prompt of state.prompts.slice(0, 2)) {
      lines.push(...prompt.before, ...prompt.after);
      clip(`${base}/audio/prompt/${prompt.id}`).catch(() => {});
    }
    new Set(lines).forEach((key) => clip(guide(key)).catch(() => {}));
  }

  function tellPrompt() {
    const prompt = state.prompts[0];
    return prompt
      ? speak(...prompt.before.map(guide), `${base}/audio/prompt/${prompt.id}`, ...prompt.after.map(guide))
      : speak(guide("free"));
  }
  const again = (tell) => button("play", "listen", state.guide.daily, () => {
    if (document.body.classList.contains("speaking")) hush(); else tell();
  });
  const yesOrNo = (answer) => h("div", { class: "choice" },
    button("check", "yes", state.guide.yes_no, () => answer(true)), button("cross", "no", state.guide.yes_no, () => answer(false)));

  // Phones stay silent until the screen is touched, so the first screen is one button and nothing else.
  function welcome() {
    if (!state.ready) {
      return show(h("p", {}, "For the family: this isn't ready yet. In the Sarvam account, switch off Model training and set Model APIs to No retention. Then add SARVAM_TRAINING_OFF=yes and SARVAM_NO_RETENTION=yes to the app's settings (.env on a computer, Environment Variables on Vercel) and restart it. Nothing is recorded before that."));
    }
    show(button("play", "start", state.guide.daily, () => { home(); }));
  }

  // Nothing is recorded until she has heard what happens to her voice and said yes. She can come back to this question
  // whenever she likes, and a no stops everything.
  async function askConsent() {
    const tell = () => speak(guide("consent"));
    show(h("span", { class: "disc sending" }, icon("play")));
    // She may not be able to read it. So if it can't be heard, there is no question and no answer.
    try { await clip(guide("consent")); } catch {
      await load().catch(() => {});
      return show(h("p", {}, `For the family: ${state.elder_name} can't be asked just now, because the question can't be read aloud. ${state.paused ?? "Check the connection, then try again."}`),
        button("again", "retry", state.guide.fail, askConsent));
    }
    show(state.sample && h("p", { class: "visitor" }, `For visitors: this is ${state.elder_name}'s page, and it speaks ${state.language_name}. It asks if what you say here may be kept in this sample family and sent to Sarvam to be written down. Green is yes, and then your own voice is recorded. Yellow is no.`),
      h("p", {}, state.guide.consent), again(tell), yesOrNo(async (yes) => {
        if (!await deliver(() => post(`${base}/consent`, { yes }).then(load))) return;
        if (yes) return home();
        show(h("p", { class: "words" }, state.guide.no_consent), button("play", "listen", state.guide.consent, askConsent));
        speak(guide("no_consent"));
      }));
    tell();
  }

  function home() {
    if (!state.consent_at && state.obstacle) return show(h("p", {}, `For the family: ${state.obstacle} Nothing is recorded here.`));
    if (!state.consent_at) return askConsent();
    const prompt = state.prompts[0];
    recording = null;
    if (state.problem) console.warn(state.problem);
    show(
      h("p", { class: "words" }, prompt ? prompt.native : state.guide.free),
      again(tellPrompt),
      prompt?.answer === "yes_no" ? yesOrNo((yes) => answer(prompt, yes))
        : button("mic", "record", state.guide.howto, () => record(prompt)),
      state.prompts.length > 1 && button("next", "skip", "Next", () => skip(prompt)),
      h("button", { class: "mute", "aria-label": state.guide.consent, title: "Hear again what happens to your voice, or stop it", onclick: askConsent }, icon("mute")));
    tellPrompt();
    resting = true;
  }

  async function answer(prompt, yes) {
    const sent = await deliver(() => post(`${base}/prompts/${prompt.id}/answer`, { yes }));
    if (!sent) return;
    state.prompts = sent.prompts;
    if (sent.approved) finish("words", sent.approved);
    if (prompt.kind === "try") {
      show(h("span", { class: "disc done" }, icon("check")));
      await speak(guide("noted"));
    }
    home();
    load().catch(() => {});
  }

  // Tries three times, then lets her try again with one button. Resolves when it has arrived. If it may not be sent, because
  // the recording was stopped in the meantime, it shows where things stand and resolves to nothing.
  async function deliver(job) {
    hush();
    show(h("span", { class: "disc sending" }, icon("send")));
    for (let attempt = 1; ; attempt++) {
      try { return await job() ?? true; } catch (error) {
        console.warn("Sending", error);
        if (error.status === 403) {
          await load().catch(() => {});
          home();
          return;
        }
        if (error.status === 400) throw error; // sending the same again would not help
        if (attempt < 3) { await new Promise((r) => setTimeout(r, 1500 * attempt)); continue; }
        await new Promise((retry) => {
          show(button("again", "retry", state.guide.fail, retry));
          speak(guide("fail"));
        });
        return deliver(job);
      }
    }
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
    const stop = button("stop", "record live", state.guide.howto, () => stopRecording(prompt));
    try {
      recorder = await startRecording({
        onLevel: (v) => stop.style.setProperty("--level", v.toFixed(2)),
        onTime: (s) => { time.textContent = clock(s); },
        onLimit: () => stopRecording(prompt),
      });
      recorder.prompt = prompt;
    } catch (error) {
      console.warn("Microphone", error);
      notice("Allow the microphone for this page in the phone's settings.");
      speak(guide("mic"));
      return;
    }
    show(stop, time);
  }

  async function stopRecording(prompt) {
    if (!recorder) return;
    const current = recorder;
    recorder = null;
    recording = await current.stop();
    if (recording.seconds < 0.8) return onceMore(prompt);
    send(prompt);
  }

  function onceMore(prompt) {
    recording = null;
    show(button("mic", "record", state.guide.short, () => record(prompt)));
    speak(guide("short"));
  }

  // Sends by itself, so there is no "send" step to understand. The recording is kept until it arrives.
  async function send(prompt) {
    const story = (prompt_id) => postAudio(`${base}/stories`, recording.blob, { prompt_id, upload: recording.number });
    let sent;
    try {
      // If the family deleted the question meanwhile, what she said is still a story.
      sent = await deliver(() => story(prompt?.id).catch((e) => { if (e.status === 404 && prompt) return story(); throw e; }));
    } catch { return onceMore(prompt); }
    recording = null;
    if (!sent) return;
    finish("stories", sent.id);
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
    // The phone rang, or somebody locked it. The microphone may be cut off now, so what she has said so far is sent.
    if (document.hidden) { if (recorder) stopRecording(recorder.prompt); else hush(); return; }
    if (recorder || recording) return;
    const before = screens;
    await load().catch(() => {});
    if (screens === before) welcome(); // unless she has already tapped
  });
  // What she says can lead to a new question a few seconds later. Look for it, but only once she has been left in
  // peace for a while, so that nothing changes under her finger.
  setInterval(async () => {
    const idle = () => resting && !document.hidden && !document.body.classList.contains("speaking") && Date.now() - quietSince > 6000;
    if (!idle()) return;
    const before = state.prompts[0]?.id;
    await load().catch(() => {});
    if (idle() && state.prompts[0]?.id !== before) home();
  }, 4000);
}

// ---- Practice phone call ----

// Plays out the call an elder would get on an ordinary phone: answer, listen, talk, done.
// It ends by itself when they go quiet, so there is nothing to press after answering.
const QUIET_AFTER_TALK = 5;   // seconds of silence that mean they have finished
const WAIT_FOR_TALK = 9;    // seconds to wait before asking again

async function call() {
  document.body.classList.add("elder", "calling");
  const state = await api(base);
  const prompt = state.prompts.find((p) => p.answer === "voice"); // a yes or no needs the coloured buttons
  const caller = h("h1", {}, state.kid_name);
  if (!state.consent_at || !state.ready) {
    app.replaceChildren(...[state.sample && sampleBar(), h("main", {}, caller, h("p", {}, `${state.elder_name} hasn't agreed to be recorded yet. Open the link made for ${state.elder_name} first.`))].filter(Boolean));
    return;
  }
  const status = h("p", { class: "time" }, "Calling…");
  const voice = new Audio();
  let live = true, recorder = null, stopWaiting = null;

  const clips = {};
  const load = (key, url) => {
    clips[key] = fetch(url).then((r) => { if (!r.ok) throw new Error(r.status); return r.blob(); }).then((b) => URL.createObjectURL(b));
    clips[key].catch(() => {});
  };
  // On a call there are no buttons to explain, so "talk" takes the place of "howto".
  const question = prompt ? [...prompt.before, "prompt", ...prompt.after.filter((key) => key !== "howto")] : [];
  ["hello", "talk", "still", "bye", "bye_empty", ...question.filter((key) => key !== "prompt")].forEach((key) => load(key, `${base}/guide/${key}`));
  if (prompt) load("prompt", `${base}/audio/prompt/${prompt.id}`);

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
    let level = 0, loudFor = 0, quietFor = 0, talked = false, last = 0, end;
    const quietest = []; // the lowest level in each of the last 10 seconds
    const ended = new Promise((resolve) => { end = resolve; });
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
        if (talked ? quietFor > QUIET_AFTER_TALK : s > patience) end();
      },
      onLimit: () => end(),
    });
    stopWaiting = end;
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
      await say("hello", ...question, "talk");
      if (live) recording = await listen(WAIT_FOR_TALK);
      if (live && !recording) { await say("still"); if (live) recording = await listen(WAIT_FOR_TALK); }
    } catch (error) {
      console.warn("Microphone", error);
      return hangUp("The microphone is off. Allow it in the browser's site settings, then call again.");
    }
    if (!recording) { await say("bye_empty"); return hangUp("Call ended. Nothing was recorded."); }
    // Hanging up is a normal way to finish, so what was said is still sent.
    const send = () => postAudio(`${base}/stories`, recording.blob, { prompt_id: prompt?.id, upload: recording.number });
    const sending = send();
    sending.then((story) => finish("stories", story.id)).catch(() => {});
    await say("bye");
    try { await sending; hangUp(`Call ended. ${state.kid_name} can hear the story now.`); }
    catch (error) {
      live = false;
      const retry = h("button", { class: "quiet", onclick: async () => {
        try { finish("stories", (await send()).id); hangUp("The story is saved now."); }
        catch (e) { notice(e.message); }
      } }, "Save again");
      app.replaceChildren(h("main", {}, caller, h("p", { class: "words" }, `The call was recorded but not saved. ${error.message}`), retry));
    }
  }

  app.replaceChildren(...[state.practice && practiceBar(), state.sample && sampleBar(), h("main", {}, caller, status,
    h("button", { class: "big start answer", "aria-label": "Answer", onclick: answer }, h("span", { class: "disc" }, icon("phone"))),
    h("p", {}, "Practice call. On a real phone, they would only hear it ring and pick up."))].filter(Boolean));
}

// ---- Grandchild ----

async function grandchild() {
  let state = await api(base), query = "", shown = "", justApproved = null;
  let view = "stories", storyId = null, wordId = null, openReport = null, showReport = false;
  const elder = state.elder_name;
  document.title = `${elder}'s words`;

  // ---- The page around both views ----

  const main = h("div", { class: "main" }), list = h("ol", { class: "archive" }), count = h("p", { class: "count" });
  const search = h("input", { type: "search", oninput: () => { query = search.value; drawList(); } });
  const heading = h("div", { class: "heading" }), listTitle = h("h2", {}), setup = h("div", { class: "todo" });
  const copyLink = async () => {
    const url = location.origin + state.elder_link;
    try {
      if (navigator.share && matchMedia("(pointer: coarse)").matches) await navigator.share({ url });
      else { await navigator.clipboard.writeText(url); notice(`${elder}'s link is copied. Send it only to them.`); }
    } catch (e) { if (e.name !== "AbortError") prompt(`${elder}'s link`, url); }
  };
  const tabs = ["words", "stories"].map((name) => h("a", { href: `#${name}` }, name === "words" ? "Words" : "Stories"));
  const listInfo = h("details", { class: "told" });
  app.replaceChildren(...[state.practice && practiceBar(), state.sample && sampleBar(),
    h("header", {}, h("b", { class: "brand" }, "Hello Nani"), h("nav", {}, tabs),
      h("div", { class: "actions" }, h("button", { class: "secondary", onclick: copyLink }, `Copy ${elder}'s link`),
        h("a", { class: "primary", href: `/call/${token}` }, icon("phone"), `Call ${elder}`))),
    setup, heading,
    h("main", { class: "desk" }, main, h("aside", {}, listTitle, search, count, list, listInfo)),
    privacy()].filter(Boolean));

  // The address says what is open, so the back button works and a word or a story can be linked to.
  function route() {
    const [name, id] = location.hash.slice(1).split("/");
    const was = view;
    view = ["story", "stories"].includes(name) ? "stories" : ["word", "words"].includes(name) ? "words"
      : state.words.some((w) => w.stage !== "found") ? "words" : "stories";
    if (name === "story") storyId = Number(id);
    if (name === "word") wordId = Number(id);
    hush();
    if (was !== view) search.value = query = "";
    draw();
    if (id && matchMedia("(max-width: 860px)").matches) main.scrollIntoView();
  }
  const openStory = (id, report = false) => { openReport = report ? id : null; showReport = report; location.hash = `story/${id}`; };

  function draw() {
    tabs.forEach((tab, i) => { if ((i === 0) === (view === "words")) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current"); });
    heading.replaceChildren(...(view === "words"
      ? [h("h1", {}, "One teacher. Two students."), state.sample && currentWord()?.stage === "approved" ? tour(currentWord(), context())
        : h("p", {}, `${elder} teaches a word. ${state.kid_name} learns to say it. Sarvam's AI is told to listen for it.`)]
      : [h("h1", {}, `${elder}'s stories`)]));
    listTitle.textContent = view === "words" ? `All of ${elder}'s words` : "All stories";
    search.placeholder = view === "words" ? "Search a word or a meaning" : "Search words, topics, questions";
    search.setAttribute("aria-label", view === "words" ? "Search words" : "Search stories");
    drawTodo();
    drawMain();
    drawList();
    drawListInfo();
  }

  // Why the elder is not being recorded, and who can change that. The server holds to the same rules.
  const notRecorded = () => state.obstacle ?? {
    call: `${elder} said no on a call on ${date(state.stopped_at)}. Nothing is recorded unless ${elder} says yes, on a call or on their own page.`,
    grandchild: `You stopped recording ${elder} on ${date(state.stopped_at)}. ${elder} can start it again by saying yes, on a call or on their own page.`,
  }[state.stopped_by] ?? `${elder} is not being recorded. Only ${elder} can start it, by saying yes on a call or on their own page.`;

  // What still has to be done before anyone can be recorded.
  function drawTodo() {
    setup.replaceChildren(...[
      state.paused && h("p", {}, state.paused),
      state.ready && !state.consent_at && !state.sample && h("p", {}, state.stopped_by ? notRecorded()
        : `${elder} hasn't agreed to be recorded yet. Press Call ${elder}: the app explains it aloud on the phone, and ${elder} just says yes.`),
      !state.ready && h("p", {}, "Nothing is sent to Sarvam yet. First, in the Sarvam account, switch off Model training and set Model APIs to No retention. Then add SARVAM_TRAINING_OFF=yes and SARVAM_NO_RETENTION=yes to the app's settings (.env on a computer, Environment Variables on Vercel) and restart it."),
    ].filter(Boolean));
  }

  // Sends one change, then shows the result.
  async function act(button, path, data, send = post) {
    button.disabled = true;
    try {
      await send(base + path, data);
      await refresh(true);
      return true;
    } catch (e) { notice(e.message); button.disabled = false; }
  }
  const context = () => ({ state, act, refresh, openStory, justApproved });

  const currentWord = () => state.words.find((w) => w.id === wordId) ?? state.words.find((w) => w.stage === "approved") ?? state.words[0];
  const currentStory = () => state.stories.find((s) => s.id === storyId) ?? state.stories[0];
  const snapshot = () => {
    if (view === "words") return JSON.stringify([currentWord() ?? null, state.stories.map((s) => s.title)]);
    const s = currentStory();
    return JSON.stringify([s ?? null, state.words.filter((w) => s && [w.story_id, w.answer_id, ...w.ai.tries.map((t) => t.story_id)].includes(s.id))]);
  };

  function drawMain() {
    shown = snapshot();
    if (view === "words") {
      const w = currentWord();
      main.replaceChildren(w ? wordCard(w, context()) : h("article", { class: "letter" }, h("h2", {}, "No words yet"),
        h("p", {}, `Open one of ${elder}'s stories and tap a word you don't know. ${elder} explains it in the next recording.`),
        h("a", { class: "secondary", href: "#stories" }, "Open the stories")));
      justApproved = null;
    } else drawStory(currentStory());
  }

  function drawList() {
    const typed = query.toLowerCase().split(/\s+/).filter(Boolean);
    const all = view === "words" ? state.words : state.stories;
    const text = view === "words" ? (w) => [w.word, w.roman, w.meaning, w.line_english, ...w.spellings.map((s) => s.text)].join(" ")
      : (s) => [s.title, s.question, ...s.topics, ...s.captions.flatMap((c) => [c.english, c.native])].join(" ");
    const found = all.filter((x) => { const t = text(x).toLowerCase(); return typed.every((q) => t.includes(q)); });
    count.textContent = !all.length ? (view === "words" ? "Words will collect here." : "Stories will collect here.")
      : typed.length ? (found.length ? `${found.length} of ${all.length}` : `Nothing like that yet.`) : "";
    const open = view === "words" ? currentWord()?.id : currentStory()?.id;
    list.replaceChildren(...found.map((x) => h("li", {}, view === "words"
      ? h("a", { href: `#word/${x.id}`, "aria-current": x.id === open && "true" },
        h("b", { lang: state.language, class: "small-word" }, x.word), x.meaning && h("span", {}, x.meaning),
        x.stage === "approved" ? [h("span", { class: "who" }, h("i", {}, state.kid_name), grandchildState(x, state)), h("span", { class: "who" }, h("i", {}, "AI"), aiState(x))]
          : h("span", { class: "from" }, stageText(x, state)))
      : h("a", { href: `#story/${x.id}`, "aria-current": x.id === open && "true" },
        h("b", {}, x.title || (x.status === "failed" ? "Captions didn't finish" : "Writing captions…")),
        h("span", {}, `${date(x.created)}, ${clock(x.seconds)}`)))));
  }

  function drawListInfo() {
    const terms = state.list?.terms ?? [];
    listInfo.hidden = view !== "words" || !state.list;
    const open = listInfo.open;
    listInfo.replaceChildren(h("summary", {}, "What Sarvam is told"),
      h("p", {}, terms.length ? `With each new recording, the app sends ${terms.length === 1 ? "this spelling" : `these ${terms.length} spellings`} that ${elder} approved, so the AI knows what to listen for. The model itself is not trained or changed.`
        : "Nothing. No approved word needs a place on the list right now."),
      h("p", { lang: state.language, class: "terms" }, terms.join(", ")),
      h("p", { class: "from" }, `Version ${state.list?.version} of the list, from ${date(state.list?.created ?? 0)}`),
      h("p", {}, h("a", { href: "/test" }, "How we test whether this helps")));
    listInfo.open = open;
  }

  // ---- One story ----

  function drawStory(s) {
    if (!s) {
      main.replaceChildren(h("article", { class: "letter" },
        h("h2", {}, `Ask ${elder} something`),
        h("p", {}, `Open ${elder}'s link on ${elder}'s phone, allow the microphone, and add the page to the home screen. After that it takes one tap, and everything is spoken in ${state.language_name}. You can also ask your own question.`)),
        composer(null, ["What was your wedding day like?", "What games did you play as a child?"]));
      return;
    }
    const waiting = state.words.flatMap((w) => w.ai.tries.filter((t) => t.story_id === s.id && t.result === "waiting").map((t) => [w, t]));
    const report = h("details", { class: "report-card", ontoggle: async () => {
      openReport = report.open ? s.id : null;
      if (!report.open || report.childElementCount > 1) return;
      try { report.append(await reportCard(s, state)); } catch (e) { notice(e.message); }
    } }, h("summary", {}, "The AI's report card"));
    main.replaceChildren(...[h("article", { class: "letter story" }, sampleMark(state),
      h("div", { class: "postmark", "aria-hidden": "true" }, new Date(s.created).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })),
      s.question && h("p", { class: "from" }, s.question_kind === "kid" ? "You said: " : "Asked: ", s.question),
      h("h2", {}, s.title || `A new story from ${elder}`),
      player(s),
      s.status === "working" && h("p", { class: "working" }, "Writing the captions. You can listen now."),
      s.status === "failed" && h("div", { class: "failed" }, h("p", {}, s.error, " The recording is safe."),
        h("button", { class: "secondary", onclick: (e) => act(e.currentTarget, `/stories/${s.id}/retry`) }, "Try captions again")),
      s.topics.length > 0 && h("p", { class: "topics" }, s.topics.map((topic) =>
        h("button", { onclick: () => { search.value = query = topic; drawList(); } }, topic)))),
    waiting.length > 0 && h("section", { class: "checks" }, h("h3", {}, "Mark the AI"),
      h("p", { class: "from" }, "It can't mark its own work. Say what you heard, then see what the AI wrote."), waiting.map(([w, t]) => didSheSayIt(w, t, context()))),
    s.status === "ready" && wordList(s),
    s.status === "ready" && report,
    composer(s.id, s.follow_ups),
    h("p", { class: "tidy" }, h("button", { class: "link", onclick: (e) => deleteStory(e.currentTarget, s) }, "Delete this recording"))].filter(Boolean));
    report.open = openReport === s.id;
    if (showReport) report.scrollIntoView();
    showReport = false;
  }

  async function deleteStory(button, s) {
    const lost = state.words.filter((w) => [w.story_id, w.answer_id].includes(s.id)).map((w) => `“${w.word}”`);
    const also = lost.length ? ` The word${lost.length > 1 ? "s" : ""} ${lost.join(", ")} came from it and will be deleted too.` : "";
    if (await sure(`Delete “${s.title || "this recording"}”, its captions and your replies to it?${also} This can't be undone, and it can't reach copies that Sarvam may keep.`, "Delete recording")) {
      storyId = null;
      await act(button, `/stories/${s.id}`, null, remove);
      location.hash = "stories";
    }
  }

  // Words that came from this story. The AI finds some, and the family adds the ones it misheard.
  function wordList(s) {
    const mine = state.words.filter((w) => w.story_id === s.id);
    const line = h("select", { "aria-label": "Where it was said" },
      s.captions.map((c, i) => h("option", { value: i }, `${clock(c.start)}  ${c.english || c.native}`)));
    const word = h("input", { maxlength: 60, placeholder: "The word, as they say it", "aria-label": "Word to add" });
    return h("section", { class: "words-found" }, h("h3", {}, "Words from this story"),
      h("p", { class: "from" }, "Tap a word above to hear it or ask about it. Rare words are the ones the AI gets wrong, so trust your ears."),
      mine.length > 0 && h("ul", {}, mine.map((w) => h("li", {}, h("a", { href: `#word/${w.id}` }, h("b", { lang: state.language }, w.word),
        h("span", {}, w.stage === "approved" ? w.meaning : stageText(w, state)))))),
      h("details", {}, h("summary", {}, "Add a word that isn't in the captions"), line, word,
        h("button", { class: "secondary", onclick: (e) => {
          if (!word.value.trim()) { word.focus(); return; }
          pick(e.currentTarget, { story_id: s.id, line: Number(line.value), word: word.value });
        } }, "Add word")));
  }

  async function pick(button, data) {
    button.disabled = true;
    try {
      const { id } = await post(`${base}/words`, data);
      state = await api(base);
      location.hash = `word/${id}`;
    } catch (e) { notice(e.message); button.disabled = false; }
  }

  function player(s) {
    const audio = h("audio", { src: `${base}/audio/story/${s.id}`, preload: "metadata" });
    const toggle = h("button", { class: "disc", "aria-label": "Play", onclick: () => (audio.paused ? audio.play() : audio.pause()) }, icon("play"));
    const bar = h("input", { type: "range", min: 0, max: s.seconds, step: 0.1, value: 0, "aria-label": "Position", oninput: () => { audio.currentTime = bar.value; } });
    const time = h("span", { class: "time" }, clock(s.seconds));
    const tries = state.words.flatMap((w) => w.ai.tries.filter((t) => t.story_id === s.id && t.start != null).map((t) => [w, t]));
    let chosen = null;

    // Tapping a word opens what can be done with it, right under its line.
    function choose(button, i, at, word) {
      const same = chosen?.button === button;
      chosen?.button.removeAttribute("aria-pressed");
      chosen?.panel.remove();
      chosen = null;
      if (same) return;
      const text = word.text.replace(/^[\s"'“]+|[\s.,;:?!।"'”]+$/g, "");
      const taught = state.words.filter((w) => w.stage === "approved");
      const really = h("select", { "aria-label": `Which word ${elder} really said`, onchange: () => act(really, `/words/${really.value}/missed`, { story_id: s.id, line: i, at }) },
        h("option", { value: "" }, `${elder} really said…`), taught.map((w) => h("option", { value: w.id, lang: state.language }, w.word)));
      const panel = h("div", { class: "chosen" }, h("b", { lang: state.language }, text),
        word.start != null && sound("Hear it", clip(s.id, word.start, word.end)),
        h("button", { class: "secondary", onclick: (e) => pick(e.currentTarget, { story_id: s.id, line: i, at, word: text }) }, "Learn this word"),
        taught.length > 0 && really);
      button.setAttribute("aria-pressed", "true");
      lines[i].append(panel);
      chosen = { button, panel };
    }
    // From the keyboard, each line is one stop, and the arrow keys move along its words.
    function walk(e) {
      const step = { ArrowRight: "nextElementSibling", ArrowLeft: "previousElementSibling" }[e.key];
      const next = step && e.target[step];
      if (!next) return;
      e.preventDefault();
      e.target.tabIndex = -1;
      next.tabIndex = 0;
      next.focus();
    }
    const spoken = (c, i) => (c.words ?? c.native.split(" ").map((text) => ({ text, start: null }))).flatMap((word, at, all) => {
      if (!word.text) return [];  // it was written because of the list, and the family says it was not said
      const heard = word.start != null && tries.find(([, t]) => word.start >= t.start - 0.01 && word.end <= t.end + 0.01);
      return [h("button", { tabindex: at === all.findIndex((w) => w.text) ? 0 : -1, lang: state.language, class: heard && heard[1].taught && !heard[1].plain && heard[1].result === "waiting" ? "unsure" : null,
        title: heard ? `${heard[0].word}: ${heard[1].result === "waiting" ? "not checked yet" : "checked"}` : null,
        onclick: (e) => choose(e.currentTarget, i, at, word) }, word.text), " "];
    });
    const lines = s.captions.map((c, i) => h("div", { class: "line" },
      h("button", { class: "english", onclick: () => { audio.currentTime = c.start; audio.play(); } }, c.english || "Play this part"),
      h("p", { class: "native", onkeydown: walk }, spoken(c, i))));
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
        if (!await mayRecordMe(state)) return;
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
        notice(`Sent. ${elder} will hear it in ${state.language_name}.`);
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
          m.done ? h("span", {}, `${elder} has heard this`) : null);
      }));
    }
    drawSent();
    return h("section", { class: "composer" },
      h("h3", {}, storyId ? `Reply to ${elder}` : "Your question"), sent,
      ideas.length > 0 && h("div", { class: "ideas" }, ideas.map((q) =>
        h("button", { onclick: () => { text.value = q; text.focus(); } }, q))),
      text, h("div", { class: "actions" }, voice, send));
  }

  // What a server could not finish after answering: captions, and the question for a word that was just approved.
  const asked = new Set();
  let finishing = false;
  async function finishWaiting() {
    const story = state.stories.find((s) => s.status === "working");
    const word = state.words.find((w) => w.approved_at && !w.question && !w.finished_at && !asked.has(w.id));
    if (finishing || !state.ready || !state.consent_at || !story && !word) return;
    finishing = true;
    if (word) asked.add(word.id);
    await (story ? finish("stories", story.id) : finish("words", word.id));
    finishing = false;
  }

  async function refresh(redraw = false) {
    const approvedBefore = new Set(state.words.filter((w) => w.approved_at).map((w) => w.id));
    state = await api(base);
    finishWaiting();
    justApproved = state.words.find((w) => w.approved_at && !approvedBefore.has(w.id))?.id ?? justApproved;
    drawList();
    drawTodo();
    drawListInfo();
    // Redraw what is open only if it changed and nobody is typing, choosing, listening or recording.
    const busy = main.querySelector("textarea")?.value || main.querySelector(".live, .chosen")
      || main.contains(document.activeElement) && document.activeElement.matches("input, select, textarea")
      || [...document.querySelectorAll("audio")].some((a) => !a.paused);
    if (redraw || snapshot() !== shown && !busy) drawMain();
  }

  // ---- Privacy ----

  function privacy() {
    const consent = h("p", {}), mine = h("p", {});
    const box = h("details", { class: "privacy", ontoggle: draw }, h("summary", {}, "Privacy and deleting"), consent, mine,
      h("p", {}, `Recordings are kept by this app, on its own computer or in its database, and sent to Sarvam to be written down and translated. So is what you type to ${elder}. ${state.kid_name}'s practice recordings stay in the family. Anyone who has a link can use it: whoever opens ${elder}'s link can answer as ${elder}. So share it with nobody else.`),
      h("div", { class: "actions" },
        h("button", { class: "danger", onclick: async (e) => {
          if (await sure(`Delete everything: every recording, word, reply and link for ${elder} and ${state.kid_name}? This can't be undone, and it can't reach copies that Sarvam may keep.`, "Delete everything", "Keep everything")) {
            try { await remove(base); location.href = "/"; } catch (error) { notice(error.message); }
          }
        } }, "Delete everything")));
    function draw() {
      const stop = (path, text) => h("button", { class: "link", onclick: async (e) => { await act(e.currentTarget, path, { yes: false }); draw(); } }, text);
      consent.replaceChildren(...(state.consent_at ? [`${elder} agreed to be recorded on ${date(state.consent_at)}${state.consent_how === "call" ? ", aloud on a call" : ""}. `,
        stop("/consent", `Stop recording ${elder}`)] : [notRecorded()]));
      mine.replaceChildren(...(state.kid_consent_at ? [`You agreed to your own voice being recorded on ${date(state.kid_consent_at)}. `, stop("/consent/mine", "Stop recording me")]
        : ["Your own voice is not recorded. The app asks you before the first time."]));
    }
    return box;
  }

  addEventListener("hashchange", route);
  route();
  setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 4000);
}

const start = { n: elder, c: call, call: live, k: grandchild, test: evidence }[side] ?? setup;
start().catch((error) => app.replaceChildren(h("main", { class: "setup" },
  h("section", { class: "letter" }, h("h1", {}, error.message), h("button", { class: "primary", onclick: () => location.reload() }, "Try again")))));
