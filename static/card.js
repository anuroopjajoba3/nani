// One word: the teacher who gave it, and how far each of her two students has got. Everything here is read from what
// really happened. Nothing is scored.
import { startRecording } from "./recorder.js";
import { base, clip, clock, date, day, h, icon, mayRecordMe, notice, post, postAudio, remove, sampleMark, sound, story, sure } from "./common.js";

const PUNCTUATION = /[\s.,;:?!।"'“”]+$/;

export const grandchildState = (w, s) => ({
  none: "Not tried yet", practiced: "Practiced, not sent yet", waiting: `Waiting for ${s.elder_name} to listen`,
  approved: `Approved by ${s.elder_name}`, again: `${s.elder_name} says once more`,
})[w.grandchild.state];

export const aiState = (w) => ({
  none: "Not tested on new speech yet", plain: "Hears it without help", taught: "Hears it with your family's list",
  missed: "Still doesn't hear it", regressed: "Loses it when given the list", inserted: "Wrote it when it wasn't said",
})[w.ai.state];

// Where a word is on its way to being approved, in one line.
export const stageText = (w, s) => ({
  found: w.answer_id ? "No meaning yet" : "Not asked yet", asked: `Waiting for ${s.elder_name} to explain it`,
  checking: `Waiting for ${s.elder_name} to check it`, spell: "Needs a spelling",
})[w.stage];

export function aiResult(t, elder) {
  const listed = t.taught !== null;
  return {
    waiting: `Nobody has checked yet whether ${elder} said it.`,
    plain: listed ? "Heard it, with the list and without it." : "Heard it. It wasn't on the list that day.",
    taught: "Missed it without the list. Heard it with the list.",
    missed: listed ? "Missed it, with the list and without it." : "Missed it. It wasn't on the list that day.",
    regressed: "Heard it without the list. Missed it with the list.",
    inserted: `Wrote it, but ${elder} hadn't said it.`, absent: `${elder} didn't say it that time.`,
  }[t.result];
}

// Asks a person to listen, because the AI cannot mark its own work. What the AI wrote is held back until they answer, so
// that it cannot sway them.
export function didSheSayIt(w, t, { state, act }) {
  const where = t.start == null ? story(t.story_id) : clip(t.story_id, Math.max(0, t.start - 0.6), t.end + 0.6);
  const mark = (yes) => (e) => act(e.currentTarget, `/tries/${t.id}/verdict`, { yes });
  return h("div", { class: "ask-you" },
    h("p", {}, `Did ${state.elder_name} say `, h("b", { lang: state.language }, w.word), ` on ${day(t.created)}? Listen, then answer.`),
    h("div", { class: "actions" }, sound("Listen", where),
      h("button", { class: "secondary", onclick: mark(true) }, "Yes"),
      h("button", { class: "secondary", onclick: mark(false) }, "No")));
}

// The whole idea in a minute, for somebody who looks around in the sample family.
export function tour(w, { state }) {
  const elder = state.elder_name;
  const show = (page) => () => document.querySelector(page)?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  return h("ol", { class: "tour" },
    h("li", {}, h("b", {}, `${elder} teaches a word.`), sound(`Hear ${elder} explain it`, story(w.answer_id))),
    h("li", {}, h("b", {}, "You learn to say it."), h("button", { class: "link", onclick: show(".page") }, "Try it yourself")),
    h("li", {}, h("b", {}, "Sarvam's AI is tested on it."), h("button", { class: "link", onclick: show(".page + .page") }, "Mark what it heard")));
}

export function wordCard(w, ctx) {
  const { state, act } = ctx, elder = state.elder_name, approved = w.stage === "approved";
  return h("div", { class: "lesson" }, teacher(w, ctx),
    approved && h("div", { class: "notebook" }, firstStudent(w, ctx), secondStudent(w, ctx)),
    approved && phoneCall(w, ctx),
    h("p", { class: "tidy" }, h("button", { class: "link", onclick: async (e) => {
      const button = e.currentTarget;
      if (await sure(`Delete “${w.word}”, its meaning and every recording of it by ${state.kid_name}? ${elder}'s stories stay.`, "Delete word")) {
        if (await act(button, `/words/${w.id}`, null, remove)) location.hash = "words";
      }
    } }, "Delete this word")));
}

// ---- The teacher ----

// The word is set as large as its line allows, and what follows sits just under its lowest stroke. Stacked consonants
// are wide and hang low, so the drawn word is measured, once with whatever font is there and again when ours has loaded.
const ruler = document.createElement("canvas").getContext("2d");
function headword(word, language) {
  const el = h("h2", { class: "headword", lang: language }, word), font = "750 100px Anek, system-ui, sans-serif";
  const measure = () => {
    ruler.font = font;
    const m = ruler.measureText(word), line = 130; // the line height in style.css
    const baseline = (line + m.fontBoundingBoxAscent - m.fontBoundingBoxDescent) / 2;
    el.style.setProperty("--ems", (m.width / 100).toFixed(2));
    el.style.marginBlock = `${((m.actualBoundingBoxAscent - baseline) / 100).toFixed(2)}em ${((baseline + m.actualBoundingBoxDescent - line) / 100).toFixed(2)}em`;
  };
  measure();
  document.fonts.load(font, word).then(measure).catch(() => {});
  return el;
}

function teacher(w, ctx) {
  const { state } = ctx, elder = state.elder_name, approved = w.stage === "approved";
  return h("article", { class: "letter word-letter" }, sampleMark(state),
    approved
      ? h("div", { class: `postmark${ctx.justApproved === w.id ? " stamping" : ""}` }, h("span", {}, "Approved"), h("b", {}, day(w.approved_at)))
      : h("div", { class: "no-stamp" }, w.stage === "found" ? "Not taught yet" : `Waiting for ${elder}`),
    headword(w.word, state.language),
    w.roman && h("p", { class: "roman" }, w.roman),
    h("div", { class: "actions" }, w.clip_start != null && sound(`Hear ${elder} say it`, clip(w.story_id, w.clip_start, w.clip_end), "secondary"),
      w.answer_id && sound("Hear the explanation", story(w.answer_id))),
    meaning(w, ctx), sentence(w, ctx), approved ? proof(w, ctx) : steps(w, ctx));
}

function meaning(w, { state, act }) {
  const elder = state.elder_name;
  if (!w.meaning) return null;
  return h("div", { class: "meaning" }, h("p", { class: "gloss" }, w.meaning),
    w.meaning_native && h("p", { class: "native", lang: state.language }, w.meaning_native),
    w.meaning_ok_at ? h("p", { class: "checked" }, icon("check"), `${elder} heard this read back and said it's right.`)
      : h("p", { class: "from" }, w.checking_meaning || w.stage !== "approved" ? `${elder} hasn't confirmed this meaning yet.`
        : [`${elder} hasn't confirmed this meaning. `, h("button", { class: "link", onclick: (e) => act(e.currentTarget, `/words/${w.id}/check`) }, `Read it back to ${elder}`)]));
}

// Her sentence, as she said it. If the AI misheard the word, the form she approved is shown, and what the AI wrote is said.
function sentence(w, { state, openStory }) {
  const form = w.spellings.find((x) => x.kind === "form" && x.verdict === "yes")?.text;
  const [before, after] = w.heard_as ? [w.line.slice(0, w.line.indexOf(w.heard_as)), w.line.slice(w.line.indexOf(w.heard_as) + w.heard_as.length)] : [w.line, ""];
  const fixed = w.first_right === false && form;
  const tail = w.heard_as?.match(PUNCTUATION)?.[0] ?? "";
  return h("blockquote", {}, h("div", {},
    h("p", { lang: state.language }, before, w.heard_as && h("mark", {}, fixed || w.heard_as.replace(PUNCTUATION, "")), w.heard_as && tail, after),
    h("p", { class: "from" }, w.line_english)),
    h("div", { class: "actions" }, sound("Hear the sentence", clip(w.story_id, w.start, w.end)),
      h("button", { class: "link", onclick: () => openStory(w.story_id) }, "Open the story")));
}

// What still has to happen before the word is official.
function steps(w, { state, act }) {
  const elder = state.elder_name;
  const spelling = h("input", { value: w.word, maxlength: 60, lang: state.language, "aria-label": "The word" });
  if (w.stage === "asked") return h("p", { class: "from" }, `${elder} will hear this moment from the story, then be asked what the word means.`);
  if (w.stage === "checking") return h("p", { class: "from" }, `The app reads the spelling aloud to ${elder}. The word is official once ${elder} says yes, with the green button or on a call.`);
  if (w.stage === "spell") {
    return h("div", { class: "fix" }, h("p", {}, `${elder} still has to approve how this word is written. Fix it if you can, and ${elder} will hear it read aloud.`),
      spelling, h("button", { class: "primary", onclick: (e) => act(e.currentTarget, `/words/${w.id}/check`, { word: spelling.value }) }, `Ask ${elder} to check it`));
  }
  return h("div", { class: "fix" },
    h("p", {}, w.answer_id ? `${elder} answered, but there is no meaning that ${elder} agrees with. You can ask again.`
      : w.guess ? `The AI's guess, which nobody has checked: ${w.guess}` : `Ask ${elder} what it means. Don't worry about the spelling, ${elder} will check it.`),
    spelling, h("div", { class: "actions" },
      h("button", { class: "primary", onclick: (e) => act(e.currentTarget, `/words/${w.id}/ask`, { word: spelling.value }) }, `Ask ${elder} what it means`),
      !w.answer_id && h("button", { class: "link", onclick: (e) => act(e.currentTarget, `/words/${w.id}/dismiss`) }, "Skip this word")));
}

function proof(w, { state, act }) {
  const elder = state.elder_name;
  const told = (id) => state.stories.find((s) => s.id === id);
  const source = { heard: "the AI heard it in the recordings", suggested: "the AI suggested it", typed: `${state.kid_name} typed it` };
  const asking = w.status === "found";
  const aloud = (said) => said && [" It was on a call: ", h("b", { lang: state.language }, `“${said}”`), ` ${state.kid_name} confirmed that it was ${elder}.`];
  return h("details", { class: "proof" }, h("summary", {}, `How ${elder} approved it`), h("ul", {},
    told(w.story_id) && h("li", {}, `${elder} said it in “${told(w.story_id).title}” on ${date(told(w.story_id).created)}.`,
      w.first_right === false && w.heard_as && [" The AI wrote ", h("b", { lang: state.language }, w.heard_as.replace(PUNCTUATION, "")), " there."]),
    told(w.answer_id) && h("li", {}, `${elder} explained it on ${date(told(w.answer_id).created)}.`),
    w.spellings.filter((x) => x.verdict).map((x) => h("li", {}, `${elder} heard `, h("b", { lang: state.language }, x.text),
      ` read aloud and said ${x.verdict} on ${date(x.verdict_at)} (${source[x.source]}).`, aloud(x.on_call))),
    w.meaning_ok_at && h("li", {}, `${elder} heard the meaning read back in ${state.language_name} and said yes on ${date(w.meaning_ok_at)}.`, aloud(w.meaning_on_call))),
    asking && h("button", { class: "secondary", onclick: (e) => act(e.currentTarget, `/words/${w.id}/ask`, { word: w.word }) }, `Ask ${elder} to explain it again`));
}

// ---- The students ----

const line = (mark, ...text) => h("li", {}, h("span", { class: "margin" }, mark), h("div", {}, text));

function firstStudent(w, { state, act, refresh }) {
  const elder = state.elder_name, hers = clip(w.story_id, w.clip_start ?? w.start, w.clip_end ?? w.end);
  let recorder = null;
  const button = h("button", { class: "secondary", onclick: practise }, icon("mic"), w.grandchild.tries.length ? "Say it again" : "Say it yourself");
  const label = (name, words) => button.replaceChildren(icon(name), words);

  async function practise() {
    if (!recorder) {
      if (!await mayRecordMe(state)) return;
      try {
        recorder = await startRecording({ onTime: (s) => { label("stop", `Stop ${clock(s)}`); if (s > 14) practise(); } });
        button.classList.add("live");
        label("stop", "Stop 0:00");
      } catch { notice("The microphone is off. Allow it in your browser's site settings."); }
      return;
    }
    const current = recorder;
    recorder = null;
    button.disabled = true;
    try {
      const { blob } = await current.stop();
      await postAudio(`${base}/words/${w.id}/tries`, blob);
    } catch (e) { notice(e.message); }
    button.classList.remove("live");
    await refresh(true);
  }

  const tries = w.grandchild.tries.map((t) => {
    const mine = `${base}/audio/try/${t.id}`;
    if (t.verdict) return line(h("span", { class: "pen", role: "img", "aria-label": `Marked by ${elder}` }, icon(t.verdict === "yes" ? "check" : "again")),
      t.verdict === "yes" ? `${elder} said yes on ${day(t.verdict_at)}. ` : `${elder} asked to hear it once more. `, sound("Hear it", mine));
    if (t.sent_at) return line("", `Sent on ${day(t.sent_at)}. `, sound("Hear it", mine));
    return line("", h("div", { class: "actions" }, sound(`${elder}, then you`, [hers, mine]),
      h("button", { class: "link", onclick: (e) => act(e.currentTarget, `/tries/${t.id}/send`) }, `Send it to ${elder}`),
      h("button", { class: "link", onclick: (e) => act(e.currentTarget, `/tries/${t.id}`, null, remove) }, "Delete")));
  });
  return h("section", { class: "page" }, h("h3", {}, state.kid_name, h("span", {}, " says it")),
    h("p", { class: "standing" }, grandchildState(w, state)),
    h("ul", {}, tries.length ? tries.slice(-5) : line("", `Listen to ${elder} first, then say it. Only ${elder} marks this, and it isn't sent to Sarvam.`)),
    button);
}

function secondStudent(w, ctx) {
  const { state, act, openStory } = ctx, elder = state.elder_name;
  const wrote = w.heard_as?.replace(PUNCTUATION, "");
  const tries = w.ai.tries.map((t) => {
    const told = state.stories.find((s) => s.id === t.story_id);
    if (t.result === "waiting") return line("", didSheSayIt(w, t, ctx));
    const right = ["plain", "taught"].includes(t.result);
    return line(t.result === "absent" ? "" : h("span", { class: "pen yours", role: "img", "aria-label": `Marked by ${state.kid_name}` }, icon(right ? "check" : "cross")),
      `${day(t.created)}: ${aiResult(t, elder)} `, told && h("button", { class: "link", onclick: () => openStory(t.story_id, true) }, "See the report card"), " ",
      h("button", { class: "link", onclick: (e) => act(e.currentTarget, `/tries/${t.id}/verdict`, { yes: t.verdict !== "said" }) }, "Change my answer"));
  });
  const off = !!w.off_list_at;
  return h("section", { class: "page" }, h("h3", {}, "Sarvam's AI", h("span", {}, " hears it")),
    h("p", { class: "standing" }, aiState(w)),
    h("ul", {},
      line(h("span", { class: "lesson-mark" }, "Lesson"), w.first_right ? "It wrote the word correctly in the recording it was taught from."
        : wrote ? [`When ${elder} first said it, the AI wrote `, h("b", { lang: state.language }, wrote), "."] : "It missed the word in the recording it was taught from.",
        " That doesn't count as a test."),
      tries.slice(-5)),
    w.asked_to_use ? h("p", { class: "from" }, `${elder} has been asked for a new sentence with this word.`)
      : h("button", { class: "secondary", onclick: (e) => act(e.currentTarget, `/words/${w.id}/use`) }, `Ask ${elder} to use it again`),
    h("p", { class: "from" }, off ? "Not on the AI's list. " : w.ai.held ? `It goes on the AI's list once ${elder} has said how it sounds in a sentence. ` : w.ai.known >= 3 ? "Heard three times in a row without the list, so it no longer needs a place on it. " : "On the AI's list. ",
      h("button", { class: "link", onclick: (e) => act(e.currentTarget, `/words/${w.id}/list`, { yes: off }) }, off ? "Put it back" : "Take it off")));
}

// ---- The phone call ----

// Kept in this browser only. The server never sees it.
const NUMBER = `number-${base}`;

function phoneCall(w, { state, act }) {
  const elder = state.elder_name, q = w.question;
  if (!q) {
    return h("section", { class: "phone" }, h("h3", {}, `Next time you call ${elder}`), h("p", {}, "There's no question ready for this word yet."),
      h("button", { class: "secondary", onclick: (e) => act(e.currentTarget, `/words/${w.id}/question`) }, "Write a question"));
  }
  const dial = h("div", { class: "actions" });
  const number = () => localStorage.getItem(NUMBER);
  function drawDial(editing = false) {
    if (number() && !editing) {
      dial.replaceChildren(h("a", { class: "call", href: `tel:${number()}` }, icon("phone"), `Call ${elder}`),
        h("button", { class: "link", onclick: () => drawDial(true) }, "Change the number"));
      return;
    }
    const field = h("input", { type: "tel", value: number(), placeholder: `${elder}'s phone number`, "aria-label": `${elder}'s phone number`, autocomplete: "off" });
    dial.replaceChildren(field, h("button", { class: "secondary", onclick: () => {
      const typed = field.value.replace(/[^\d+]/g, "");
      if (typed.length < 5) { field.focus(); return; }
      localStorage.setItem(NUMBER, typed);
      drawDial();
    } }, "Save"), h("p", { class: "from" }, "The number stays in this browser."));
  }
  drawDial();
  return h("section", { class: "phone" }, h("h3", {}, `Next time you call ${elder}, ask`),
    h("p", { class: "question" }, q.english),
    h("p", { lang: state.language, class: "native" }, q.native), q.roman && h("p", { class: "from" }, q.roman),
    sound("Hear how to say it", `${base}/audio/prompt/${q.prompt_id}`),
    q.quote && h("p", { class: "from" }, `Because ${elder} said: “${q.quote}”`),
    dial,
    h("p", { class: "from" }, w.asked_at ? `You said you asked on ${day(w.asked_at)}. ` : `This app can't tell whether you talked. `,
      h("button", { class: "link", onclick: (e) => act(e.currentTarget, `/words/${w.id}/asked`, { yes: !w.asked_at }) }, w.asked_at ? "Undo" : `I asked ${elder}`)));
}
