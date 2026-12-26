"""Sends the recordings of a test to Sarvam, the way PROTOCOL.md describes.

    python -m experiment.record pilot                           record on this Mac, on a page that fills in the tables
    python -m experiment.run pilot --init                       or only make the empty tables, to fill in by hand
    python -m experiment.run pilot                              check everything and show the cost; nothing is sent
    python -m experiment.run pilot --go                         send the pilot recordings
    python -m experiment.run pilot --again                      put this pilot aside and start one with other words
    python -m experiment.run heldout --freeze --script native   fix the words and rules, before anyone records
    python -m experiment.run heldout --go                       send the held-out recordings

Everything private stays in data/experiment/, which git ignores: recordings, sentences, words and raw answers.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import random
import re
import struct
import sys
import threading
import wave
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path

import lexicon
from languages import LANGUAGES
from sarvam import ACCOUNT_FIRST, RUPEES_A_MINUTE, Practice, SarvamError, account_ready, connect, load_env
from store import keep_out_of_icloud

HERE = Path(__file__).parent
FROZEN, RESULTS = HERE / "frozen.json", HERE / "results"
SEED = 2026
ARMS = {"pilot": ("standard", "native", "roman"), "heldout": ("standard", "regional", "family", "decoy", "dictate")}
REPEATED, REPEATS = ("standard", "family"), 10
TABLES = {
    # consent is the date the speaker agreed, or "synthetic" for a computer voice
    "speakers.csv": ("speaker", "language", "consent"),
    # one row for each spelling that is sent: the word itself, then the form it takes in a sentence.
    # accept lists other right ways to write the same form, separated by semicolons
    "words.csv": ("speaker", "word", "spelling", "accept", "roman", "sounds_like"),
    # said is the spelling from words.csv that is in the sentence, or empty. reference is what was said, word for word
    "sentences.csv": ("file", "speaker", "said", "reference"),
}
HER_WORDS = {"word", "spelling", "said", "reference"}  # columns that must have letters in them
# What PROTOCOL.md asks for: the pilot's sentences with a taught word and without one, then the held-out test's words and
# its sentences without one.
PILOT, WORDS, WITHOUT = (20, 5), 20, 40


class Problem(Exception):
    """Something in the test's own files breaks the protocol."""


def folder(name):
    return Path(os.environ.get("NANI_DATA", HERE.parent / "data")) / "experiment" / name


class Row(dict):
    """A row of a table. Messages point to it by its number in the spreadsheet, so that they never show her words."""
    number = 0


def read_table(path):
    if not path.exists():
        raise Problem(f"{path} is missing. Open the recording page first: python -m experiment.record {path.parent.name}")
    lost = ("letters were lost when this was saved. In Excel, choose Save As and the format “CSV UTF-8 (Comma delimited)”, "
            "then type in again what is missing.")
    rows = []
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            table = csv.reader(f)
            columns = [name.strip() for name in next(table, [])]
            if missing := [name for name in TABLES[path.name] if name not in columns]:
                raise Problem(f"{path.name} needs these columns, with commas between them: {', '.join(missing)}.")
            for cells in table:
                pairs = [(name, cell.strip()) for name, cell in zip_longest(columns, cells, fillvalue="")]
                row = Row((name, cell) for name, cell in pairs if name)
                row.number = table.line_num
                # A comma inside a sentence would otherwise cut the rest of it off without a word.
                if len(cells) > len(columns) or any(cell for name, cell in pairs if not name):
                    raise Problem(f"{path.name}, row {row.number}: there is a comma too many. Leave commas out of the "
                                  "sentences, and put semicolons between spellings.")
                if any(row[name] and not lexicon.key(row[name]) for name in HER_WORDS & row.keys()):
                    raise Problem(f"{path.name}, row {row.number}: {lost}")
                rows.append(row)
    except UnicodeDecodeError:
        raise Problem(f"{path.name}: {lost}") from None
    return [row for row in rows if any(row.values())]


def write_table(path, rows):
    """Replaces a table in one step, so that a crash can't leave half of one."""
    out = io.StringIO()
    table = csv.DictWriter(out, TABLES[path.name], extrasaction="ignore")
    table.writeheader()
    table.writerows(rows)
    fresh = path.with_suffix(".new")
    fresh.write_text(out.getvalue(), encoding="utf-8-sig", newline="")  # the mark that Excel knows UTF-8 by
    fresh.replace(path)


def prepare(name):
    """The private folder of one test, with empty tables where there are none yet."""
    for part in ("audio", "consent"):
        (folder(name) / part).mkdir(parents=True, exist_ok=True)
    keep_out_of_icloud(folder(name).parent.parent)
    for table in TABLES:
        if not (folder(name) / table).exists():
            write_table(folder(name) / table, [])


def listed(text):
    return [part.strip() for part in re.split("[;,]", text) if part.strip()]


def plain_date(text):
    """A date as 2026-12-26. Excel writes it as 12/26/26 when it saves a table, or 26/12/26 in other countries."""
    for form in ("%Y-%m-%d", "%m/%d/%y", "%m/%d/%Y", "%d/%m/%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, form).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return text


def ordinary(data):
    """The same sound under the ordinary WAV header. A Mac writes a newer one when it converts an iPhone's voice memo, and
    Python could not read that before 3.12."""
    at = data.find(b"fmt ") + 8
    if data[:4] != b"RIFF" or at < 8 or data[at:at + 2] != b"\xfe\xff":
        return data
    out = io.BytesIO()
    with wave.open(io.BytesIO(data[:at] + data[at + 24:at + 26] + data[at + 2:])) as old, wave.open(out, "wb") as new:
        new.setparams(old.getparams())
        new.writeframes(old.readframes(old.getnframes()))
    return out.getvalue()


def seconds_of(data):
    """The length of a WAV or Ogg Opus recording, without needing any audio software."""
    if data[:4] == b"OggS":
        head = data.find(b"OpusHead")
        last = data.rfind(b"OggS")
        if head < 0:
            raise Problem("Only Ogg files with Opus audio are supported, such as WhatsApp voice notes.")
        skipped = struct.unpack_from("<H", data, head + 10)[0]
        return max(0.0, (struct.unpack_from("<q", data, last + 6)[0] - skipped) / 48000)
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() / w.getframerate()
    except (wave.Error, EOFError) as e:
        raise Problem("Only WAV files and WhatsApp voice notes can be used. The recording page takes most others.") from e


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


class Test:
    """One set of recordings, with its words and sentences, checked against the protocol."""

    def __init__(self, name, recordings=True):
        self.name, self.folder = name, folder(name)
        self.speakers = {s["speaker"]: s for s in read_table(self.folder / "speakers.csv")}
        for s in self.speakers.values():
            s["consent"] = plain_date(s["consent"])
            if s["language"] not in LANGUAGES:
                raise Problem(f"speakers.csv, row {s.number}: the language must be one of {', '.join(LANGUAGES)}.")
        self.words = read_table(self.folder / "words.csv")
        for w in self.words:
            if w["speaker"] not in self.speakers:
                raise Problem(f"words.csv, row {w.number}: its speaker is not in speakers.csv.")
            if not w["word"] or not w["spelling"]:
                raise Problem(f"words.csv, row {w.number}: it needs a word and a spelling.")
            if w["roman"] and not re.search("[a-zA-Z]", w["roman"]):
                raise Problem(f"words.csv, row {w.number}: the roman column is for English letters.")
        self.sentences = read_table(self.folder / "sentences.csv") if recordings else []
        if recordings and not self.sentences:
            raise Problem(f"sentences.csv is still empty. Record on the page first: python -m experiment.record {name}")
        self.audio, self.seen = {}, set()
        for s in self.sentences:
            self.check_sentence(s)

    def mine(self, speaker):
        return [w for w in self.words if w["speaker"] == speaker]

    def accepted(self, speaker, said):
        """Every spelling that counts as this form of the word."""
        rows = [w for w in self.mine(speaker) if lexicon.key(w["spelling"]) == lexicon.key(said)]
        return [spelling for w in rows for spelling in (w["spelling"], *listed(w["accept"]))]

    def check_sentence(self, s):
        path = self.folder / "audio" / s["file"]
        if not s["file"]:
            raise Problem(f"sentences.csv, row {s.number}: the name of its recording is missing.")
        if s["speaker"] not in self.speakers:
            raise Problem(f"{s['file']}: its speaker is not in speakers.csv.")
        if not path.is_file():
            raise Problem(f"No recording called {s['file']} in {path.parent}.")
        try:
            data = ordinary(path.read_bytes())
            seconds = seconds_of(data)
        except (Problem, wave.Error, EOFError) as e:
            raise Problem(f"{s['file']}: {e}") from e
        if sha(data) in self.seen:
            raise Problem(f"{s['file']} is in the test twice.")
        self.seen.add(sha(data))
        if not 0.5 <= seconds <= 30:
            raise Problem(f"{s['file']} must be between half a second and 30 seconds long.")
        self.audio[s["file"]] = data
        if not s["reference"]:
            raise Problem(f"{s['file']}: write down what was said first.")
        if s["said"]:
            accepted = self.accepted(s["speaker"], s["said"])
            if not accepted:
                raise Problem(f"{s['file']}: the word in its said column is not one of this speaker's spellings in words.csv.")
            if not lexicon.heard(accepted, s["reference"], endings=False):
                raise Problem(f"{s['file']}: the written sentence does not contain the word in its said column.")
        else:
            for w in self.mine(s["speaker"]):
                if lexicon.heard([w["spelling"], *listed(w["accept"])], s["reference"], endings=False):
                    raise Problem(f"{s['file']}: the word in row {w.number} of words.csv was said, so it belongs in the said column.")

    def lists(self, speaker, script="native"):
        """The word list each arm sends for this speaker."""
        def family(column):
            rows, words = {}, {}
            for w in self.mine(speaker):  # the word itself, and at most one more form
                rows.setdefault(lexicon.key(w["word"]), []).append(w[column] or None)
            for i, spellings in enumerate(rows.values()):
                if None in spellings:
                    raise Problem(f"words.csv needs the {column} column filled in for every word.")
                words[i] = {"id": -i, "known": 0, "spellings": spellings[:2]}
            return lexicon.choose_terms(words.values())

        if self.name == "pilot":
            return {"standard": [], "native": family("spelling"), "roman": family("roman")}
        language = self.speakers[speaker]["language"]
        path = HERE / "lists" / f"{language}.json"
        if not path.exists():
            raise Problem(f"Write the regional and decoy lists for {language} first: {path}.")
        fixed, own = json.loads(path.read_text(encoding="utf-8")), family("spelling" if script == "native" else "roman")
        if len(fixed["decoy"]) < len(own):
            raise Problem("The decoy list is shorter than the family list.")
        return {"standard": [], "regional": fixed["regional"][:lexicon.MAX_TERMS], "family": own,
                "decoy": fixed["decoy"][:len(own)], "dictate": family("spelling")}

    def jobs(self, script="native"):
        """Every request, in a shuffled order that is the same every time."""
        jobs = [{"file": s["file"], "speaker": s["speaker"], "arm": arm, "run": 1}
                for s in self.sentences for arm in ARMS[self.name]]
        if self.name == "heldout":
            said = sorted(s["file"] for s in self.sentences if s["said"])
            again = set(random.Random(SEED).sample(said, min(REPEATS, len(said))))
            jobs += [{"file": s["file"], "speaker": s["speaker"], "arm": arm, "run": run}
                     for s in self.sentences if s["file"] in again for arm in REPEATED for run in (2, 3)]
        random.Random(SEED).shuffle(jobs)
        lists = {speaker: self.lists(speaker, script) for speaker in {j["speaker"] for j in jobs}}
        for j in jobs:
            j["terms"] = lists[j["speaker"]][j["arm"]]
            j["language"] = self.speakers[j["speaker"]]["language"]
            j["seconds"] = round(seconds_of(self.audio[j["file"]]), 2)
            j["rupees"] = j["seconds"] / 60 * RUPEES_A_MINUTE["dictate-v1" if j["arm"] == "dictate" else "saaras:v4"]
            j["audio"] = sha(self.audio[j["file"]])
            j["id"] = sha(json.dumps([j[k] for k in ("audio", "arm", "run", "language", "terms")], ensure_ascii=False))
        return jobs


def missing(test):
    """How many sentences PROTOCOL.md still asks for: those with a taught word, and those without."""
    said = [(s["speaker"], lexicon.key(w["word"])) for s in test.sentences for w in test.mine(s["speaker"])
            if s["said"] and lexicon.key(w["spelling"]) == lexicon.key(s["said"])]
    without = len(test.sentences) - len(said)
    if test.name == "pilot":
        return max(0, PILOT[0] - len(said)), max(0, PILOT[1] - without)
    each = read_frozen()["each"]  # a word with one sentence too many doesn't make up for a word with one too few
    return each * WORDS - sum(min(each, n) for n in Counter(said).values()), max(0, WITHOUT - without)


def summary(test, jobs):
    """What a test holds and would cost, and what is missing."""
    said = sum(bool(s["said"]) for s in test.sentences)
    text = (f"{len(test.sentences)} recordings: {said} with a taught word, {len(test.sentences) - said} without. "
            f"{len(jobs)} requests, about ₹{sum(j['rupees'] for j in jobs):.2f}.")
    if lacking := [f"{n} {kind}" for n, kind in zip(missing(test), ("with a taught word", "without one")) if n]:
        text += f"\nStill missing, by PROTOCOL.md: {' and '.join(lacking)}."
    return text


def fingerprint(test, script):
    """What must not change once it is frozen. The words are private, so only their fingerprint is written down."""
    rules = [HERE / "PROTOCOL.md", HERE / "run.py", HERE / "score.py", HERE.parent / "lexicon.py",
             *sorted((HERE / "lists").glob("*.json"))]
    return {"script": script, "words": sha(json.dumps([test.speakers, test.words], ensure_ascii=False, sort_keys=True)),
            "files": {str(p.relative_to(HERE.parent)): sha(p.read_bytes()) for p in rules}}


def read_frozen():
    if not FROZEN.exists():
        raise Problem("Freeze the words and rules first, with --freeze.")
    return json.loads(FROZEN.read_text())


def check_ready(test, script):
    """The parts of the protocol that a program can enforce."""
    for s in test.speakers.values():
        if s["consent"] == "synthetic":
            continue
        try:
            datetime.strptime(s["consent"], "%Y-%m-%d")
        except ValueError:
            raise Problem(f"speakers.csv, row {s.number}: there is no consent date. Ask first, then write it as 2026-12-26.") from None
        if not account_ready():
            raise Problem(f"{ACCOUNT_FIRST} Nobody's voice is sent before that.")
    if test.name != "heldout":
        return
    frozen, now = read_frozen(), fingerprint(test, script)
    changed = [k for k in ("script", "words") if frozen[k] != now[k]]
    changed += [f for f, h in now["files"].items() if frozen["files"].get(f) != h]
    if changed:
        raise Problem(f"Changed since the freeze: {', '.join(changed)}.")
    check_apart(test)


def check_apart(test):
    """Nothing from a pilot may come back in the held-out test."""
    pilots = [p.parent for p in sorted(folder("pilot").parent.glob("pilot*/words.csv"))]
    known = {lexicon.key(w["word"]) for place in pilots for w in read_table(place / "words.csv")}
    if both := [str(w.number) for w in test.words if lexicon.key(w["word"]) in known]:
        raise Problem(f"These rows of words.csv were in the pilot, so they cannot be used again: {', '.join(both)}.")
    heard = {sha(ordinary(p.read_bytes())) for place in pilots for p in (place / "audio").glob("*") if p.is_file()}
    if used := [f for f, d in test.audio.items() if sha(d) in heard]:
        raise Problem(f"These recordings were in the pilot: {', '.join(used)}.")


def ask(ai, job, audio, words):
    """Send one request, and return what to keep about it."""
    kept = {k: job[k] for k in ("id", "file", "speaker", "arm", "run", "terms", "seconds", "rupees")}
    kept["at"] = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    if job["arm"] == "dictate":
        misheard = {lexicon.key(w["spelling"]): listed(w["sounds_like"])[:5] for w in words}
        started = datetime.now(timezone.utc)
        r = ai._call(ai.client.dictate.transcribe, language_code=job["language"], model="dictate-v1-2026-11-04",
                     file=("speech.ogg", audio, "audio/ogg") if audio[:4] == b"OggS" else ("speech.wav", audio, "audio/wav"),
                     style={"preset": "light"}, vocabulary=[
                         {"word": t} | ({"sounds_like": misheard[lexicon.key(t)]} if misheard.get(lexicon.key(t)) else {})
                         for t in job["terms"]])
        ms = round((datetime.now(timezone.utc) - started).total_seconds() * 1000)
        return kept | {"model": r.model, "ms": ms, "request": r.request_id, "transcript": r.text,
                       "raw": r.model_dump(mode="json")}
    r = ai.listen(audio, job["language"], False, 0, job["terms"])
    return kept | {"model": r.model, "ms": r.ms, "request": r.request, "transcript": str(r),
                   "raw": r.raw.model_dump(mode="json") if hasattr(r.raw, "model_dump") else r.raw}


def answers(test):
    path = test.folder / "answers.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def send(ai, test, jobs, budget):
    """Send whatever has not been answered yet. Stopping and starting again never pays twice."""
    done = {a["id"] for a in answers(test) if "error" not in a}
    waiting = [j for j in jobs if j["id"] not in done]
    spent, lock = [sum(a["rupees"] for a in answers(test) if "error" not in a)], threading.Lock()
    out = open(os.open(test.folder / "answers.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8")

    def one(job):
        with lock:
            if spent[0] + job["rupees"] > budget:
                return "budget"
            spent[0] += job["rupees"]
        try:
            answer = ask(ai, job, test.audio[job["file"]], test.mine(job["speaker"]))
        except SarvamError as e:
            answer = {k: job[k] for k in ("id", "file", "speaker", "arm", "run", "rupees")} | {"error": str(e)}
        with lock:
            if "error" in answer:
                spent[0] -= job["rupees"]
            out.write(json.dumps(answer, ensure_ascii=False) + "\n")
            out.flush()
        return "error" if "error" in answer else "ok"

    with out, ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, waiting))
    return {k: results.count(k) for k in ("ok", "error", "budget")} | {"rupees": round(spent[0], 2)}


def main(argv=None, ai=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("test", choices=ARMS)
    parser.add_argument("--init", action="store_true", help="make the folder and empty tables")
    parser.add_argument("--again", action="store_true", help="put this pilot aside and start another")
    parser.add_argument("--freeze", action="store_true", help="fix the words and rules of the held-out test")
    parser.add_argument("--each", type=int, choices=(2, 3), default=3, help="sentences for each word in the held-out test")
    parser.add_argument("--script", choices=("native", "roman"), default="native", help="the script the pilot chose")
    parser.add_argument("--go", action="store_true", help="send the recordings")
    parser.add_argument("--short", action="store_true", help="send them although a few sentences are missing")
    parser.add_argument("--budget", type=float, default=30, help="most rupees to spend on this test")
    args = parser.parse_args(argv)
    load_env()
    if args.init:
        prepare(args.test)
        return print(f"Fill in the three tables in {folder(args.test)}, and put the recordings in audio/.")
    if args.again:
        if args.test != "pilot":
            raise Problem("Only the pilot can be done again.")
        aside = folder(f"pilot-{1 + len(list(folder('pilot').parent.glob('pilot-*')))}")
        folder("pilot").rename(aside)
        prepare("pilot")
        return print(f"The old pilot is kept in {aside}, and its words can't be used in the held-out test. A new one can start.")
    if args.freeze:
        if args.test != "heldout":
            raise Problem("Only the held-out test is frozen.")
        test = Test("heldout", recordings=False)
        check_apart(test)
        for speaker in test.speakers:
            test.lists(speaker, args.script)
        frozen = fingerprint(test, args.script) | {"each": args.each, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        FROZEN.write_text(json.dumps(frozen, indent=1) + "\n")
        return print("Frozen in experiment/frozen.json. Commit it before anyone records a test sentence.")
    script = read_frozen()["script"] if args.test == "heldout" else args.script
    test = Test(args.test)
    check_ready(test, script)
    jobs = test.jobs(script)
    print(summary(test, jobs))
    if not args.go:
        return print("Nothing was sent. Add --go to send them.")
    if any(missing(test)) and not args.short:
        raise Problem("Nothing was sent. Record the rest first, because nothing can be added once Sarvam has answered. "
                      "If only a few can't be recorded, add --short. With more than 5% missing, there is no result.")
    ai = ai or connect()
    if isinstance(ai, Practice):
        raise Problem("No SARVAM_API_KEY found. Add it to .env first.")
    result = send(ai, test, jobs, args.budget)
    print(f"{result['ok']} answered, {result['error']} failed, {result['budget']} not sent to stay under "
          f"₹{args.budget:.0f}. Spent about ₹{result['rupees']:.2f} at published prices.")
    print(f"Next: python -m experiment.score {args.test}")


if __name__ == "__main__":
    try:
        main()
    except Problem as problem:
        sys.exit(str(problem))
