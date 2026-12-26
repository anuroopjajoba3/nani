"""Scores a finished test by the rules in PROTOCOL.md.

    python -m experiment.score pilot
    python -m experiment.score heldout

Prints a report, writes the counts to experiment/results/, and keeps the sentence-by-sentence table in data/.
"""
import argparse
import csv
import json
import math
import os
import random
import sys
from datetime import datetime, timezone

import lexicon
from experiment import run
from experiment.power import two_sided
from experiment.run import ARMS, SEED, Problem, Test, answers, fingerprint, listed

DRAWS = 10_000
VOICES = "two people from our own team, not elders"  # PROTOCOL.md says why, under "Who speaks"


# ---- Statistics ----

def wilson(k, n, z=1.96):
    """A 95% interval for a share."""
    if not n:
        return None
    p, d = k / n, 1 + z * z / n
    middle, half = p + z * z / (2 * n), z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return [round(max(0.0, (middle - half) / d), 3), round(min(1.0, (middle + half) / d), 3)]


def upper_limit(k, n):
    """The highest rate that would still give k or fewer in n at least 5% of the time (exact, one-sided 95%)."""
    if not n or k >= n:
        return 1.0
    low, high = k / n, 1.0
    for _ in range(50):
        p = (low + high) / 2
        chance = sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))
        low, high = (p, high) if chance > 0.05 else (low, p)
    return round(high, 3)


def interval(groups, statistic):
    """A 95% interval from drawing whole groups again and again, because sentences about one word go together."""
    draw, groups, values = random.Random(SEED), list(groups), []
    for _ in range(DRAWS if groups else 0):
        value = statistic([row for _ in groups for row in draw.choice(groups)])
        if value is not None:
            values.append(value)
    values.sort()
    return [round(values[int(len(values) * q)], 3) for q in (0.025, 0.975)] if values else None


def percentile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, math.ceil(q * len(values)) - 1)] if values else None


def other_errors(reference, transcript, accepted=()):
    """Word errors on everything except the taught word, and how many words that is."""
    ref, hyp = lexicon.tokens(reference), lexicon.tokens(transcript)
    target = set()
    for spelling in accepted:  # the taught word becomes one item on both sides, however it was spaced
        if not target and (at := lexicon.find(spelling, ref, endings=False)):
            ref[at[0]:at[1]], target = ["*"], {at[0]}
    for spelling in accepted:
        if target and "*" not in hyp and (at := lexicon.find(spelling, hyp, endings=False)):
            hyp[at[0]:at[1]] = ["*"]
    # The usual edit distance, but nothing that happens to the taught word itself is counted.
    row = list(range(len(hyp) + 1))
    for i, word in enumerate(ref):
        new = [row[0] + (i not in target)]
        for j, said in enumerate(hyp):
            new.append(min(row[j] + (word != said and i not in target), row[j + 1] + (i not in target), new[j] + 1))
        row = new
    return row[-1], len(ref) - len(target)


# ---- Scoring ----

def judge(test, sentence, answer):
    """What one transcript got right and wrong about the taught words."""
    said, speaker, text = sentence["said"], sentence["speaker"], answer["transcript"]
    accepted = test.accepted(speaker, said) if said else []
    word = next((w["word"] for w in test.mine(speaker) if said and lexicon.key(w["spelling"]) == lexicon.key(said)), None)
    # A word must be heard in the form that was said, but it is wrong wherever nobody said it, whatever its ending.
    inserted = {w["word"] for w in test.mine(speaker) if w["word"] != word
                and lexicon.heard([w["spelling"], *listed(w["accept"])], text)
                and not lexicon.heard([w["spelling"], *listed(w["accept"])], sentence["reference"])}
    errors, words = other_errors(sentence["reference"], text, accepted)
    return {"file": sentence["file"], "speaker": speaker, "word": word, "said": said,
            "ending": bool(said) and lexicon.key(said) != lexicon.key(word),
            "heard": lexicon.heard(accepted, text, endings=False) if said else None,
            "inserted": sorted(inserted), "errors": errors, "words": words, "ms": answer["ms"],
            "rupees": answer["rupees"], "transcript": text}


def groups(rows):
    """Sentences about one word belong together. A sentence without one stands alone."""
    together = {}
    for r in rows:
        together.setdefault((r["speaker"], r["word"]) if r["word"] else r["file"], []).append(r)
    return together


def describe(rows):
    """One arm on its own."""
    with_word, without = [r for r in rows if r["said"]], [r for r in rows if not r["said"]]
    right, wrong = sum(r["heard"] for r in with_word), sum(len(r["inserted"]) for r in rows)
    slips = sum(bool(r["inserted"]) for r in without)
    errors, words = sum(r["errors"] for r in rows), sum(r["words"] for r in rows)
    return {
        "recall": {"heard": right, "of": len(with_word), "range": wilson(right, len(with_word))},
        "recall_with_ending": {"heard": sum(r["heard"] for r in with_word if r["ending"]),
                               "of": sum(r["ending"] for r in with_word)},
        "precision": {"right": right, "written": right + wrong, "range": wilson(right, right + wrong)},
        "false_insertions": {"sentences": slips, "of": len(without), "at_most": upper_limit(slips, len(without))},
        "other_word_errors": {"errors": errors, "words": words, "rate": round(errors / words, 4) if words else None},
        "ms": {"middle": percentile([r["ms"] for r in rows], 0.5), "nine_in_ten": percentile([r["ms"] for r in rows], 0.9)},
        "rupees": round(sum(r["rupees"] for r in rows), 2),
    }


def compare(base, other):
    """Two arms on the same recordings."""
    pairs = [{"a": a, "b": b, "speaker": a["speaker"], "word": a["word"], "file": a["file"]} for a, b in zip(base, other)]
    spoken = [p for p in pairs if p["word"]]
    fixed = sum(p["b"]["heard"] and not p["a"]["heard"] for p in spoken)
    broken = sum(p["a"]["heard"] and not p["b"]["heard"] for p in spoken)
    by_word = [sum(p["b"]["heard"] - p["a"]["heard"] for p in g) for g in groups(spoken).values()]
    better, worse = sum(d > 0 for d in by_word), sum(d < 0 for d in by_word)

    def rise(rows):
        rows = [p for p in rows if p["word"]]
        return sum(p["b"]["heard"] - p["a"]["heard"] for p in rows) / len(rows) if rows else None

    def harm(rows):
        words = sum(p["a"]["words"] for p in rows)
        return sum(p["b"]["errors"] - p["a"]["errors"] for p in rows) / words if words else None

    waits = [max(0, p["b"]["ms"] - p["a"]["ms"]) for p in pairs]
    return {
        "recall": {"rise": round(rise(spoken) or 0, 3), "range": interval(groups(spoken).values(), rise),
                   "fixed": fixed, "broken": broken, "p": round(two_sided(fixed, broken), 4)},
        "by_word": {"better": better, "worse": worse, "words": len(by_word), "p": round(two_sided(better, worse), 4)},
        "other_word_errors": {"rise": round(harm(pairs) or 0, 4), "range": interval(groups(pairs).values(), harm)},
        "extra_wait_ms": percentile(waits, 0.9),
    }


def table(test, script="native"):
    """The answers, arm by arm, leaving out any sentence that one of the arms could not answer."""
    known = {j["id"]: j for j in test.jobs(script)}
    given = {(a["file"], a["arm"], a["run"]): a for a in answers(test) if "error" not in a and a["id"] in known}
    sentences = [s for s in test.sentences if all((s["file"], arm, 1) in given for arm in ARMS[test.name])]
    rows = {arm: [judge(test, s, given[s["file"], arm, 1]) for s in sentences] for arm in ARMS[test.name]}
    return rows, given, len(test.sentences) - len(sentences)


def repeats(test, given):
    """How often the taught word came or went between identical requests."""
    result = {}
    by_file = {s["file"]: s for s in test.sentences}
    for arm in ("standard", "family"):
        files = sorted({f for f, a, n in given if a == arm and n == 3})
        runs = [[judge(test, by_file[f], given[f, arm, n])["heard"] for n in (1, 2, 3) if (f, arm, n) in given] for f in files]
        result[arm] = {"recordings": len(files), "changed": sum(len(set(r)) > 1 for r in runs)}
    return result


def too_short(test, lost):
    """More than 5% of what PROTOCOL.md asks for was never recorded, was deleted or got no answer. Nothing follows from it."""
    gone = sum(run.missing(test))
    return lost + gone > 0.05 * (len(test.sentences) + gone)


def pilot(test):
    rows, _, lost = table(test)
    missed = [i for i, r in enumerate(rows["standard"]) if r["said"] and not r["heard"]]
    won = {arm: sum(rows[arm][i]["heard"] for i in missed) for arm in ("native", "roman")}
    script = "roman" if won["roman"] > won["native"] else "native"
    decision = ("not finished: recordings or answers are missing, so run the pilot again with --go" if too_short(test, lost)
                else "too easy: choose harder words and run a new pilot" if len(missed) < 6
                else "go on" if won[script] >= 3 else "stop")
    return {"missed_without_a_list": len(missed), "recovered": won, "script": script, "decision": decision,
            "arms": {arm: describe(r) for arm, r in rows.items()}, "sentences": len(rows["standard"]), "left_out": lost,
            "missing": sum(run.missing(test))}


def heldout(test, script):
    rows, given, lost = table(test, script)
    arms = {arm: describe(r) for arm, r in rows.items()}
    against = {name: compare(rows[a], rows[b]) for name, a, b in (
        ("family_against_standard", "standard", "family"), ("family_against_regional", "regional", "family"),
        ("decoy_against_standard", "standard", "decoy"), ("dictate_against_standard", "standard", "dictate"))}
    main, share = against["family_against_standard"], lambda arm: arms[arm]["recall"]["heard"] / max(1, arms[arm]["recall"]["of"])

    def gains(c):
        return c["recall"]["rise"] >= 0.2 - 1e-9 and c["recall"]["p"] < 0.05

    marks = {
        "recall": gains(main),
        "by_word": main["by_word"]["better"] > main["by_word"]["worse"] and main["by_word"]["p"] < 0.05,
        "false_insertions": arms["family"]["false_insertions"]["sentences"] <= 1,
        "other_word_errors": main["other_word_errors"]["rise"] <= 0.01 + 1e-9,
        "extra_wait": main["extra_wait_ms"] is not None and main["extra_wait_ms"] < 1000,
    }
    enough = not too_short(test, lost) and arms["standard"]["recall"]["of"] > 0
    dictate = gains(against["dictate_against_standard"]) and arms["dictate"]["false_insertions"]["sentences"] <= 1
    conclusion = ("no claim: too many recordings are missing or got no answer" if not enough
                  else "no room to improve: Saaras already hears these words" if share("standard") >= 0.85
                  else "the list works" if all(marks.values())
                  else "only Dictate works" if dictate else "neither works")
    return {"conclusion": conclusion, "marks": marks,
            "family_specific": conclusion == "the list works" and against["family_against_regional"]["recall"]["rise"] >= 0.1 - 1e-9,
            "arms": arms, "comparisons": against, "repeats": repeats(test, given),
            "sentences": len(rows["standard"]), "left_out": lost, "missing": sum(run.missing(test))}, rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("test", choices=ARMS)
    name = parser.parse_args(argv).test
    test = Test(name)
    synthetic = any(s["consent"] == "synthetic" for s in test.speakers.values())
    if name == "pilot":
        result, rows = pilot(test), table(test)[0]
    else:
        frozen = run.read_frozen()
        result, rows = heldout(test, frozen["script"])
        now = fingerprint(test, frozen["script"])
        result["as_frozen"] = all(frozen[k] == now[k] for k in now)
    log = test.folder / "recorder.json"  # kept by the recording page
    result = {"test": name, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "voices": "synthetic, so this is not a result" if synthetic else VOICES,
              "done_again": json.loads(log.read_text())["deleted"] if log.exists() else None, **result}
    path = os.open(test.folder / "sentences_scored.csv", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f)
        out.writerow(["arm", *next(iter(rows.values()))[0]] if any(rows.values()) else ["arm"])
        for arm, scored in rows.items():
            out.writerows([arm, *r.values()] for r in scored)
    text = json.dumps(result, ensure_ascii=False, indent=1)
    where = test.folder if synthetic else run.RESULTS  # a synthetic run must never look like a result
    where.mkdir(exist_ok=True)
    (where / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"\nSaved in {where / f'{name}.json'}. The sentence-by-sentence table stays private in {test.folder}.")
    return result


if __name__ == "__main__":
    try:
        main()
    except Problem as problem:
        sys.exit(str(problem))
