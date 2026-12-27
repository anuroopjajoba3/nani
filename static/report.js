// What speech recognition wrote for one recording, without the family's list and with it. Every figure was saved when
// it ran, and nothing is filled in when it is missing.
import { api, base, date, h, sound, story } from "./common.js";
import { aiResult } from "./card.js";

const bare = (w) => w.replace(/[\s.,;:?!।"'“”]/g, "");

// The words of each text that are not in the other, by the longest run of words they share.
function differences(a, b) {
  const length = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      length[i][j] = bare(a[i]) === bare(b[j]) ? length[i + 1][j + 1] + 1 : Math.max(length[i + 1][j], length[i][j + 1]);
    }
  }
  const only = [new Set(a.keys()), new Set(b.keys())];
  for (let i = 0, j = 0; i < a.length && j < b.length;) {
    if (bare(a[i]) === bare(b[j])) { only[0].delete(i++); only[1].delete(j++); }
    else if (length[i + 1][j] >= length[i][j + 1]) i++; else j++;
  }
  return only;
}

const CHANGES = {
  taught: "Improved", regressed: "Got worse", missed: "Unchanged", plain: "Unchanged", inserted: "Wrote a word that wasn't said",
  absent: "Not said", waiting: "Not checked yet",
};

export async function reportCard(s, state) {
  const r = await api(`${base}/stories/${s.id}/report`);
  if (!r.plain) return h("p", { class: "from" }, "This recording is from before report cards, so there is nothing to compare.");
  const texts = [r.plain, r.taught].map((x) => (x?.text ?? "").split(/\s+/).filter(Boolean));
  const only = r.taught?.text ? differences(...texts) : [new Set(), new Set()];
  const transcript = (i) => h("p", { lang: state.language, class: "transcript" },
    texts[i].flatMap((word, n) => [only[i].has(n) ? h("mark", {}, word) : word, " "]));
  const figures = (x) => h("dl", {},
    h("div", {}, h("dt", {}, "Time to answer"), h("dd", {}, x.ms == null ? "Not measured" : `${(x.ms / 1000).toFixed(1)} seconds`)),
    h("div", {}, h("dt", {}, "Cost at Sarvam's published price"), h("dd", {}, x.rupees == null ? "None" : `₹${x.rupees.toFixed(2)}`)));

  const tried = state.words.flatMap((w) => w.ai.tries.filter((t) => t.story_id === s.id).map((t) => [w, t]));
  const lesson = state.words.filter((w) => w.approved_at && [w.story_id, w.answer_id].includes(s.id));
  return h("div", { class: "report" },
    r.sample ? h("p", { class: "sample" }, "Sample, not a real result. This was made in practice mode, without Sarvam.")
      : state.sample && h("p", { class: "sample" }, "Sample. Sarvam really wrote this, but for a computer's voice, so it is not a result."),
    h("p", {}, r.consent_at && `${state.elder_name} agreed to be recorded on ${date(r.consent_at)}. `,
      r.sample ? "A stand-in wrote the text below, so it only shows how a report card works."
        : `Sarvam's ${r.model} wrote this recording down ${r.taught ? "twice, without the family's list and with it" : "once"}. The model was not trained or changed.`),
    sound("Hear the recording", story(s.id)),
    h("div", { class: "sides" },
      h("section", {}, h("h4", {}, "Without the family's list"), transcript(0), figures(r.plain)),
      h("section", {}, h("h4", {}, r.taught ? `With the list, version ${r.taught.version}` : "With the family's list"),
        !r.taught ? h("p", { class: "from" }, `No list was sent, because ${state.elder_name} had no approved words on it that day.`)
          : r.taught.error ? h("p", { class: "from" }, `The list could not be used this time, so the ordinary captions were kept. ${r.taught.error}`)
          : [transcript(1), figures(r.taught)],
        r.taught && h("details", {}, h("summary", {}, r.taught.terms.length === 1 ? "The spelling that was sent" : `The ${r.taught.terms.length} spellings that were sent`),
          h("p", { lang: state.language }, r.taught.terms.join(", "))))),
    only[0].size + only[1].size > 0 && h("p", { class: "from" }, "Words that differ are marked."),
    h("ul", { class: "results" },
      lesson.map((w) => h("li", {}, h("b", { lang: state.language }, w.word), h("strong", {}, "Lesson"),
        h("span", {}, `${state.elder_name} taught the word in this recording, so it isn't a test.`))),
      tried.map(([w, t]) => h("li", {}, h("b", { lang: state.language }, w.word), h("strong", { class: t.result }, CHANGES[t.result]),
        h("span", {}, aiResult(t, state.elder_name), t.verdict && ` ${state.kid_name} listened and checked.`)))),
    !lesson.length && !tried.length && h("p", { class: "from" }, "None of the family's approved words came up in this recording."));
}
