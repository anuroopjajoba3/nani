// The test of the family's list, for anyone who wants to check the claim. It shows only what experiment/score.py saved,
// and says so when there is nothing yet.
import { api, app, date, h, icon } from "./common.js";

const SENT = {
  standard: "Nothing: Saaras on its own", regional: "50 common old household words", family: "The speaker's own family words",
  decoy: "As many unrelated words", dictate: "Dictate, with the same words",
};
const number = (x) => (x * 100).toFixed(1).replace(/\.0$/, "").replace("-", "\u2212");
const points = (x, r) => `${x > 0 ? "+" : ""}${number(x)}\u00a0points${r ? ` (likely ${number(r[0])} to ${number(r[1])})` : ""}`;
const chance = (p) => p < 0.001 ? "p\u00a0<\u00a00.001" : `p\u00a0=\u00a0${p.toFixed(3)}`;
const wait = (ms) => ms == null ? "Not measured" : `${(ms / 1000).toFixed(1)}\u00a0seconds`;

function headline(r) {
  if (!r) return "We don't know yet. The test hasn't been run.";
  const { standard, family, dictate } = r.arms, heard = (arm) => `${arm.recall.heard} of ${arm.recall.of}`;
  // PROTOCOL.md fixed these sentences before the test, and that each one says whose voices they are.
  const ours = r.voices.startsWith("synthetic") ? "With a computer's voice" : "In recordings of ourselves", but = "No elder has been tested yet.";
  return {
    "the list works": `${ours}, Saaras heard ${heard(family)} family words with the speaker's list, and ${standard.recall.heard} without it. ${but}`,
    "no room to improve": `${ours}, Saaras already heard ${heard(standard)} family words without help, so there was little left to improve. ${but}`,
    "only Dictate works": `${ours}, Dictate spelled ${heard(dictate)} family words right, and Saaras on its own ${standard.recall.heard}. The list missed its marks. ${but}`,
    "neither works": `The list didn't pass. ${ours}, Saaras heard ${heard(family)} family words with it, and ${standard.recall.heard} without it.`,
    "no claim": "Too many recordings are missing or got no answer, so we make no claim.",
  }[r.conclusion.split(":")[0]];
}

// Each pass mark, exactly as the protocol states it, with what happened beside it.
function marks(r) {
  const c = r?.comparisons.family_against_standard, wide = r?.comparisons.family_against_regional, slips = r?.arms.family.false_insertions;
  return [
    ["Taught words heard in new sentences", "At least 20 points more with the speaker's list, and p < 0.05", r?.marks.recall,
      () => `${points(c.recall.rise, c.recall.range)}, ${chance(c.recall.p)}`],
    ["The same, counted word by word", "More words get better than worse, and p < 0.05", r?.marks.by_word,
      () => `${c.by_word.better} of ${c.by_word.words} words better, ${c.by_word.worse} worse, ${chance(c.by_word.p)}`],
    ["Taught words written when nobody said them", "At most 1 in the 40 sentences without one", r?.marks.false_insertions,
      () => `${slips.sentences} of ${slips.of}`],
    ["Mistakes in all the other words", "At most 1 point more", r?.marks.other_word_errors,
      () => points(c.other_word_errors.rise, c.other_word_errors.range)],
    ["Extra wait", "Under 1 second for 9 in 10 recordings", r?.marks.extra_wait, () => wait(c.extra_wait_ms)],
    ["The family's words against common old words", "At least 10 points more, or we don't call it family-specific", r?.family_specific,
      () => points(wide.recall.rise, wide.recall.range)],
  ];
}

// What Sarvam really wrote for a computer's voice, without the family's words and with them. It is never called a result.
function tried(probe) {
  const said = new Map();
  for (const e of probe.examples) said.set(e.said, { ...said.get(e.said), [e.arm]: e });
  const pairs = [...said.values()].filter((s) => s["no list"] && s["her list"]).map((s) => [s["no list"], s["her list"]]);
  const taught = pairs.filter(([a]) => a.there.length), others = pairs.filter(([a]) => !a.there.length);
  const words = (key, i) => taught.reduce((n, pair) => n + pair[i][key].length, 0);
  const slips = (i) => others.filter((pair) => pair[i].inserted.length).length;
  const change = ([a, b]) => b.inserted.length > a.inserted.length ? ["missed", "cross", "Worse. Nobody said that word."]
    : b.found.length > a.found.length ? ["passed", "check", "Better"] : ["missed", "cross", "Still wrong"];
  const text = (head, e, other) => {  // the words that differ are marked, for readers who don't know the script
    const known = new Set(other.heard.split(" "));
    return h("span", { "data-head": head }, h("span", { lang: e.language },
      e.heard.split(" ").flatMap((word) => [known.has(word) ? word : h("mark", {}, word), " "])));
  };
  return [
    h("p", {}, h("b", {}, "This is not a result, because the voice was a computer's. "),
      `On ${date(probe.at)} we sent Sarvam ${pairs.length} sentences in four languages, spoken by a computer. Saaras heard each one twice, without a list and with a list of the family's words.`),
    h("p", {}, `${taught.length} of the sentences have old or made-up words in them, ${words("there", 0)} words in all. Saaras wrote ${words("found", 0)} of those right without the list, and ${words("found", 1)} with it.`),
    h("p", {}, `The other ${others.length} have only common words that sound like one of them. Without the list, Saaras wrote a family word in ${slips(0) || "none"} of these. With it, in ${slips(1)}. So the app doesn't count anything the AI heard until the family has listened, and if the word isn't there, the caption goes back to what it was.`),
    table("The sentences where the list changed something", ["What was said", "Without the list", "With the list", "What the list did"],
      pairs.filter(([a, b]) => a.heard !== b.heard).map((pair) => {
        const [cls, sign, words] = change(pair);
        return [h("span", { lang: pair[0].language }, pair[0].said), text("Without the list: ", ...pair), text("With the list: ", pair[1], pair[0]),
          h("span", { class: cls }, icon(sign), h("b", {}, words))];
      }), "stack"),
    h("details", {}, h("summary", {}, `Everything we asked, and what came back (${probe.checks.length})`),
      table("Checks", ["Question", "Answer"], probe.checks.map((x) => [x.question, x.answer]), "stack")),
  ];
}

const table = (name, heads, rows, cls = "scroll") => h("div", { class: cls, tabindex: 0, role: "region", "aria-label": name }, h("table", {},
  h("caption", {}, name), h("thead", {}, h("tr", {}, heads.map((x) => h("th", { scope: "col" }, x)))),
  h("tbody", {}, rows.map(([first, ...rest]) => h("tr", {}, h("th", { scope: "row" }, first), rest.map((x) => h("td", {}, x)))))));

export async function evidence() {
  const { frozen_at: frozen, heldout: r, api: probe } = await api("/api/results");
  document.title = "Does the AI learn Nani's words?";
  const computer = r?.voices.startsWith("synthetic");
  const section = (title, ...rest) => h("section", {}, h("h2", {}, title), rest);
  app.replaceChildren(h("header", { class: "narrow" }, h("a", { href: "/", class: "brand" }, h("b", {}, "Hello Nani"))),
    h("main", { class: "evidence" },
      h("h1", {}, "Does the AI learn Nani's words?"),
      computer && h("p", { class: "sample" }, "Computer voices, so this is not a result."),
      r && !r.as_frozen && h("p", { class: "sample" }, "The rules or the code changed after they were frozen, so this doesn't count."),
      h("p", { class: "headline" }, headline(r)),
      h("p", {}, "The rules were written on 25 December 2026, before any recording for this test was made. ",
        frozen ? `They were frozen on ${date(frozen)}, before anyone recorded a test sentence. ` : "",
        "If the AI fails, this page will say so."),
      section("What we test",
        h("p", {}, "The app is made for elders, but we have none who can record before the deadline. So the two of us who built it each teach 10 words from our own family. Then we say 80 or 100 new sentences the AI has never heard, and 40 of those contain no taught word. What was said is written down before anyone sees what the AI wrote."),
        h("p", {}, "Sarvam's Saaras model hears every recording several times, each time with a different list of words to listen for. The model is not trained or changed. The recording a word was taught in never counts.")),
      section("What counts as a pass",
        table("Pass marks", ["Measure", "Mark", ...(r ? ["What happened"] : [])], marks(r).map(([what, mark, passed, happened]) => [what, mark,
          ...(r ? [h("span", { class: passed ? "passed" : "missed" }, icon(passed ? "check" : "cross"), h("span", {}, h("b", {}, passed ? "Passed. " : "Missed. "), happened()))] : [])]), "stack")),
      r && section("Every way of listening", table("The same recordings, heard five ways",
        ["What was sent with each recording", "Taught words heard", "Written when not said", "Other words wrong", "Usual wait", "Cost"],
        Object.entries(r.arms).map(([arm, a]) => [SENT[arm], `${a.recall.heard} of ${a.recall.of}`,
          `${a.false_insertions.sentences} of ${a.false_insertions.of}`,
          arm === "dictate" ? "Not compared, because it tidies its text" : `${a.other_word_errors.errors} of ${a.other_word_errors.words}`,
          wait(a.ms.middle), `₹${a.rupees.toFixed(2)}`])),
        r.left_out > 0 && h("p", {}, `${r.left_out} recordings were left out because Sarvam never answered.`),
        r.missing > 0 && h("p", {}, `${r.missing} sentences that the rules ask for are missing.`),
        r.done_again != null && h("p", {}, `Recordings deleted or done again before anyone saw a transcript: ${r.done_again}.`)),
      probe && section("What we've seen so far, with computer voices", tried(probe)),
      section("What this can't show",
        h("p", {}, "We are two people, and neither of us is an elder. A pass would describe our own recordings, not every family, and a grandparent's speech may be harder to hear. We also know what the test is for, which could help the list without our meaning it to. And a real improvement can still miss these marks by chance."))));
}
