// The test of the family's list, for anyone who wants to check the claim. It shows only what experiment/score.py saved,
// and says so when there is nothing yet.
import { api, app, date, h, icon } from "./common.js";

const SENT = {
  standard: "Nothing: Saaras on its own", regional: "50 common old household words", family: "Her own approved words",
  decoy: "As many unrelated words", dictate: "Dictate, with her words",
};
const number = (x) => (x * 100).toFixed(1).replace(/\.0$/, "").replace("-", "\u2212");
const points = (x, r) => `${x > 0 ? "+" : ""}${number(x)}\u00a0points${r ? ` (likely ${number(r[0])} to ${number(r[1])})` : ""}`;
const chance = (p) => p < 0.001 ? "p\u00a0<\u00a00.001" : `p\u00a0=\u00a0${p.toFixed(3)}`;
const wait = (ms) => ms == null ? "Not measured" : `${(ms / 1000).toFixed(1)}\u00a0seconds`;

function headline(r) {
  if (!r) return "We don't know yet. The test hasn't been run.";
  const { standard, family, dictate } = r.arms, heard = (arm) => `${arm.recall.heard} of ${arm.recall.of}`;
  return {
    "the list works": `With her list, the AI heard ${heard(family)} of Nani's taught words. Without it, ${standard.recall.heard}.`,
    "no room to improve": `Saaras already heard ${heard(standard)} taught words without help, so there was little left to improve.`,
    "only Dictate works": `The list missed its marks. Sarvam's Dictate got ${heard(dictate)} taught words right. Saaras on its own got ${standard.recall.heard}.`,
    "neither works": `The list didn't pass. With it, the AI heard ${heard(family)} taught words. Without it, ${standard.recall.heard}.`,
    "no claim": "Too many recordings were lost, so we make no claim.",
  }[r.conclusion.split(":")[0]];
}

// Each pass mark, exactly as the protocol states it, with what happened beside it.
function marks(r) {
  const c = r?.comparisons.family_against_standard, wide = r?.comparisons.family_against_regional, slips = r?.arms.family.false_insertions;
  return [
    ["Taught words heard in new sentences", "At least 20 points more with her list, and p < 0.05", r?.marks.recall,
      () => `${points(c.recall.rise, c.recall.range)}, ${chance(c.recall.p)}`],
    ["The same, counted word by word", "More words get better than worse, and p < 0.05", r?.marks.by_word,
      () => `${c.by_word.better} of ${c.by_word.words} words better, ${c.by_word.worse} worse, ${chance(c.by_word.p)}`],
    ["Taught words written when nobody said them", "At most 1 in the 40 sentences without one", r?.marks.false_insertions,
      () => `${slips.sentences} of ${slips.of}`],
    ["Mistakes in all the other words", "At most 1 point more", r?.marks.other_word_errors,
      () => points(c.other_word_errors.rise, c.other_word_errors.range)],
    ["Extra wait", "Under 1 second for 9 in 10 recordings", r?.marks.extra_wait, () => wait(c.extra_wait_ms)],
    ["Her words against common old words", "At least 10 points more, or we don't call it family-specific", r?.family_specific,
      () => points(wide.recall.rise, wide.recall.range)],
  ];
}

const table = (name, heads, rows, cls = "scroll") => h("div", { class: cls, tabindex: 0, role: "region", "aria-label": name }, h("table", {},
  h("caption", {}, name), h("thead", {}, h("tr", {}, heads.map((x) => h("th", { scope: "col" }, x)))),
  h("tbody", {}, rows.map(([first, ...rest]) => h("tr", {}, h("th", { scope: "row" }, first), rest.map((x) => h("td", {}, x)))))));

export async function evidence() {
  const { frozen_at: frozen, heldout: r, api: probe } = await api("/api/results");
  document.title = "Does the AI learn Nani's words?";
  const section = (title, ...rest) => h("section", {}, h("h2", {}, title), rest);
  app.replaceChildren(h("header", { class: "narrow" }, h("a", { href: "/", class: "brand" }, h("b", {}, "Hello Nani"))),
    h("main", { class: "evidence" },
      h("h1", {}, "Does the AI learn Nani's words?"),
      r && r.voices !== "real speakers" && h("p", { class: "sample" }, "Computer voices, so this is not a result."),
      r && !r.as_frozen && h("p", { class: "sample" }, "The rules or the code changed after they were frozen, so this doesn't count."),
      h("p", { class: "headline" }, headline(r)),
      h("p", {}, "The rules were written on 25 December 2026, before any recording for this test was made. ",
        frozen ? `They were frozen on ${date(frozen)}, before anyone recorded a test sentence. ` : "",
        "If the AI fails, this page will say so."),
      section("What we test",
        h("p", {}, "Two elders teach 10 words each. Then they say 80 or 100 new sentences the AI has never heard, and 40 of those contain no taught word. A fluent speaker writes down what was said before seeing what the AI wrote."),
        h("p", {}, "Sarvam's Saaras model hears every recording several times, each time with a different list of words to listen for. The model is not trained or changed. The recording she taught a word in never counts.")),
      section("What counts as a pass",
        table("Pass marks", ["Measure", "Mark", ...(r ? ["What happened"] : [])], marks(r).map(([what, mark, passed, happened]) => [what, mark,
          ...(r ? [h("span", { class: passed ? "passed" : "missed" }, icon(passed ? "check" : "cross"), h("span", {}, h("b", {}, passed ? "Passed. " : "Missed. "), happened()))] : [])]), "stack")),
      r && section("Every way of listening", table("The same recordings, heard five ways",
        ["What was sent with each recording", "Taught words heard", "Written when not said", "Other words wrong", "Usual wait", "Cost"],
        Object.entries(r.arms).map(([arm, a]) => [SENT[arm], `${a.recall.heard} of ${a.recall.of}`,
          `${a.false_insertions.sentences} of ${a.false_insertions.of}`,
          arm === "dictate" ? "Not compared, because it tidies its text" : `${a.other_word_errors.errors} of ${a.other_word_errors.words}`,
          wait(a.ms.middle), `₹${a.rupees.toFixed(2)}`])),
        r.left_out > 0 && h("p", {}, `${r.left_out} recordings were left out because Sarvam never answered.`)),
      probe && section("How the API behaves",
        h("p", {}, `Checked on ${date(probe.at)} with a computer voice. This shows what the API accepts, not how well it hears an elder.`),
        table("Checks", ["Question", "Answer"], probe.checks.map((x) => [x.question, x.answer]))),
      section("What this can't show",
        h("p", {}, "Two elders are two people. A pass would describe their recordings, not every family, and a real improvement can still miss these marks by chance."))));
}
