"""A page on this Mac for recording a test and writing down what was said. It fills in the tables that run.py reads.

    python -m experiment.record pilot
    python -m experiment.record heldout

It opens in your browser. It sends nothing to anyone, and shows no transcript. Each sentence is typed beside its own
recording, because nothing could notice later that two of them had been swapped. The page stops by itself after eight
hours without use, and the same command opens it again.
"""
import argparse
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave
import webbrowser
from datetime import date
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

import letters
import lexicon
from experiment import run
from experiment.probe import CASES
from languages import LANGUAGES

HERE = Path(__file__).parent
PORTS = {"pilot": 8010, "heldout": 8011}
PEOPLE = {"pilot": ["p1"], "heldout": ["p1", "p2"]}
IDLE = 8 * 3600  # seconds
MOST = 30 * 1024 * 1024  # bytes in one recording
TRIED = {lexicon.key(word) for case in CASES.values() for word in case["list"]}  # the live check showed how Saaras writes these
MARKS = " .,;:!?।॥…\"'“”‘’()"


class Person(BaseModel):
    speaker: str
    language: str = ""
    agreed: bool = False


class Word(BaseModel):
    word: str
    spelling: str
    accept: str = ""
    roman: str = ""


class Sentence(BaseModel):
    reference: str
    other: str = ""  # a word in it that only looks like the family's


def tidy(text):
    return " ".join(text.split())


def sent_as_is(data):
    """Whether run.py can send a recording just as it came."""
    if data[:4] == b"OggS":
        return True
    try:
        with wave.open(io.BytesIO(data)) as w:
            return (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
    except (wave.Error, EOFError):
        return False


def as_wav(data):
    """Any other recording as WAV. A Mac can do this by itself."""
    with tempfile.TemporaryDirectory() as place:
        old, new = Path(place) / "old", Path(place) / "new.wav"
        old.write_bytes(data)
        try:
            subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(old), str(new)],
                           check=True, capture_output=True, timeout=30)
            return run.ordinary(new.read_bytes())
        except (OSError, subprocess.SubprocessError) as e:
            raise HTTPException(400, "This Mac can't read that file as a recording.") from e


def in_words(words, speaker, sentence):
    """The family's words in a sentence, each in the form that words.csv lists."""
    found = {}
    for w in words:
        if w["speaker"] == speaker and lexicon.heard([w["spelling"], *run.listed(w["accept"])], sentence, endings=False):
            found.setdefault(lexicon.key(w["word"]), w["spelling"])
    return list(found.values())


def question(words, row, others):
    """What has to be settled before this sentence can count, if anything."""
    found = in_words(words, row["speaker"], row["reference"])
    if len(found) > 1:
        return {"two": found}
    said = row["reference"].split()
    for w in words if not found else ():
        if w["speaker"] == row["speaker"] and (at := lexicon.find(w["spelling"], said)):
            alike = " ".join(said[at[0]:at[1]]).strip(MARKS)  # it starts like the family's word, so it may be that, with a new ending
            if lexicon.key(alike) not in others:
                return {"alike": alike, "word": w["word"]}
    return None


class Desk:
    """The tables and recordings of one test, and the rules for changing them."""

    def __init__(self, name):
        self.name, self.folder, self.lock = name, run.folder(name), threading.Lock()

    def rows(self, table):
        return run.read_table(self.folder / f"{table}.csv")

    def save(self, table, rows):
        run.write_table(self.folder / f"{table}.csv", rows)

    def notes(self, **new):
        """What the tables have no place for: the last number used, how many recordings were deleted, and which words
        only look like the family's."""
        path = self.folder / "recorder.json"
        kept = {"last": 0, "deleted": 0, "others": {}} | (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})
        if new:
            kept |= new
            self.replace("recorder.json", json.dumps(kept, ensure_ascii=False))
        return kept

    def replace(self, name, text):
        """Writes a file in one step, readable only by this Mac's user, so that a crash can't leave half of one."""
        fresh = self.folder / f"{name}.new"
        with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
        fresh.replace(self.folder / name)

    def people(self):
        there = [s["speaker"] for s in self.rows("speakers")]
        return list(dict.fromkeys(there + PEOPLE[self.name]))[:max(len(there), len(PEOPLE[self.name]))]

    def wanted(self):
        """What PROTOCOL.md asks each speaker for."""
        if self.name == "pilot":
            return {"words": run.PILOT[0], "each": 1, "said": run.PILOT[0], "without": run.PILOT[1]}
        each, words = run.read_frozen()["each"] if run.FROZEN.exists() else 3, run.WORDS // 2
        return {"words": words, "each": each, "said": words * each, "without": run.WITHOUT // 2}

    def answered(self):
        return any("transcript" in a for a in run.answers(self))

    def allow(self, what):
        """Once Sarvam has answered nothing may change, or a sentence could be made to fit its transcript."""
        if self.answered():
            raise HTTPException(409, "Sarvam has already answered for this test, so nothing in it can change.")
        frozen = run.FROZEN.exists()
        if self.name == "heldout" and what == "words" and frozen:
            raise HTTPException(409, "The words are frozen, so this can't change any more.")
        if self.name == "heldout" and what == "recordings" and not frozen:
            raise HTTPException(409, "The words have to be frozen before anyone records a sentence for this test.")

    def check(self, sentences):
        """What run.py says to all this. It sends nothing."""
        ready = [s["speaker"] for s in self.rows("speakers") if s["language"] and s["consent"]]
        if ready != self.people():
            return {"ready": False, "answer": "Whoever speaks has to choose a language and agree first."}
        if not sentences:
            return {"ready": False, "answer": "Nothing has been recorded yet."}
        if waiting := [s["file"] for s in sentences if s["question"]]:
            return {"ready": False, "answer": f"{waiting[0]}: answer the question about it first."}
        run.load_env()  # someone may have added the two lines about the Sarvam account since this page opened
        try:
            script = run.read_frozen()["script"] if self.name == "heldout" else "native"
            test = run.Test(self.name)
            run.check_ready(test, script)
            return {"ready": not any(run.missing(test)), "answer": run.summary(test, test.jobs(script))}
        except run.Problem as problem:
            return {"ready": False, "answer": str(problem)}

    def state(self):
        words, sentences, notes = self.rows("words"), self.rows("sentences"), self.notes()
        for s in sentences:
            s["question"] = question(words, s, notes["others"].get(s["file"], []))
        return {"test": self.name, "people": self.people(), "speakers": self.rows("speakers"),
                "words": words, "sentences": sentences, "deleted": notes["deleted"], "frozen": run.FROZEN.exists(),
                "wanted": self.wanted(), "answered": self.answered(),
                "languages": {code: [x["name"], x["own_name"]] for code, x in LANGUAGES.items()}, **self.check(sentences)}


def make(name):
    desk, app = Desk(name), FastAPI()
    app.state.used = time.monotonic()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def only_this_page(request, call_next):
        """Another website that is open in the same browser must not be able to read or change anything here."""
        if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return JSONResponse({"detail": "Only the recording page may do that."}, 403)
        app.state.used = time.monotonic()
        return await call_next(request)

    @app.exception_handler(run.Problem)
    async def damaged(request, problem):
        return JSONResponse({"detail": str(problem)}, 409)

    @app.get("/")
    def page():
        return FileResponse(HERE / "record.html", headers={"Cache-Control": "no-cache"})

    @app.get("/record.js")
    def script():
        return FileResponse(HERE / "record.js", headers={"Cache-Control": "no-cache"})

    @app.get("/api/folder")
    def place():
        return {"folder": str(desk.folder)}

    @app.get("/api/state")
    def state():
        return desk.state()

    @app.put("/api/speakers")
    def save_speakers(people: list[Person]):
        with desk.lock:
            desk.allow("words")  # the freeze covers who speaks, too
            if [p.speaker for p in people] != desk.people() or any(p.language not in ("", *LANGUAGES) for p in people):
                raise HTTPException(400, "Choose one of the four languages.")
            dates = {s["speaker"]: s["consent"] for s in desk.rows("speakers")}
            desk.save("speakers", [{"speaker": p.speaker, "language": p.language, "consent":
                                    (dates.get(p.speaker) or date.today().isoformat()) if p.agreed else ""} for p in people])
        return desk.state()

    @app.delete("/api/speakers/{speaker}")
    def forget(speaker: str):
        """Someone took back their yes. All that is theirs goes, whatever has been frozen, sent or answered."""
        with desk.lock:
            if speaker not in desk.people():
                raise HTTPException(404, "Nobody here has that name.")
            # Everything is read before anything goes, so that a damaged file can't leave this half done.
            tables = {name: desk.rows(name) for name in ("sentences", "words", "speakers")}
            gone = [s["file"] for s in tables["sentences"] if s["speaker"] == speaker]
            others = {file: words for file, words in desk.notes()["others"].items() if file not in gone}
            left = [a for a in run.answers(desk) if a.get("speaker") not in (speaker, None)]
            for file in gone:
                (desk.folder / "audio" / file).unlink(missing_ok=True)
            (desk.folder / "sentences_scored.csv").unlink(missing_ok=True)  # score.py can write it again for the other one
            if left:
                desk.replace("answers.jsonl", "".join(json.dumps(a, ensure_ascii=False) + "\n" for a in left))
            else:
                (desk.folder / "answers.jsonl").unlink(missing_ok=True)
            desk.notes(others=others)
            for name, rows in tables.items():
                desk.save(name, [row for row in rows if row["speaker"] != speaker])
        return desk.state()

    @app.put("/api/words/{speaker}")
    def save_words(speaker: str, words: list[Word]):
        with desk.lock:
            desk.allow("words")
            if speaker not in desk.people():
                raise HTTPException(404, "Nobody here has that name.")
            old = desk.rows("words")
            misheard = {(w["word"], w["spelling"]): w["sounds_like"] for w in old if w["speaker"] == speaker}
            new, seen, forms = [], set(), {}
            for w in words:
                word, spelling = tidy(w.word), tidy(w.spelling)
                if not lexicon.key(word) or not lexicon.key(spelling):
                    raise HTTPException(400, "Write the word itself first.")
                if TRIED & {lexicon.key(word), lexicon.key(spelling)}:
                    raise HTTPException(400, f"{word} was in the live check, so we already know how Saaras writes it. Choose another.")
                if lexicon.key(spelling) in seen:
                    raise HTTPException(400, f"{spelling} is there twice.")
                seen.add(lexicon.key(spelling))
                forms[lexicon.key(word)] = forms.get(lexicon.key(word), 0) + 1
                if forms[lexicon.key(word)] > 2:  # no more than two are sent
                    raise HTTPException(400, f"{word} already has two forms, and it can't have more.")
                new.append({"speaker": speaker, "word": word, "spelling": spelling, "accept": tidy(w.accept),
                            "roman": tidy(w.roman) or letters.by_rule(spelling), "sounds_like": misheard.get((word, spelling), "")})
            everyones = [w for w in old if w["speaker"] != speaker] + new
            sentences = desk.rows("sentences")
            for s in sentences:  # one written down earlier may hold a word that was only listed now
                s["said"] = next(iter(in_words(everyones, s["speaker"], s["reference"])), "")
            desk.save("words", everyones)
            desk.save("sentences", sentences)
        return desk.state()

    def add(speaker, data):
        data = data if sent_as_is(data) else as_wav(data)
        try:
            seconds = run.seconds_of(data)
        except (run.Problem, wave.Error, EOFError, struct.error) as e:
            raise HTTPException(400, "This Mac can't read that file as a recording.") from e
        if not 0.5 <= seconds <= 30:
            raise HTTPException(400, "A recording must be between half a second and 30 seconds long.")
        with desk.lock:
            desk.allow("recordings")
            if speaker not in desk.people():
                raise HTTPException(404, "Nobody here has that name.")
            sentences, audio = desk.rows("sentences"), desk.folder / "audio"
            for s in sentences:
                if (audio / s["file"]).is_file() and run.ordinary((audio / s["file"]).read_bytes()) == data:
                    raise HTTPException(400, f"That recording is here already, as {s['file']}.")
            number = desk.notes()["last"] + 1
            desk.notes(last=number)  # a number is never used twice, even after its recording was deleted
            file = f"{number:03}{'.ogg' if data[:4] == b'OggS' else '.wav'}"
            (audio / file).write_bytes(data)
            desk.save("sentences", [*sentences, {"file": file, "speaker": speaker, "said": "", "reference": ""}])
        return desk.state() | {"added": file}

    @app.post("/api/recordings")
    async def add_recording(request: Request, speaker: str):
        data = await request.body()
        if len(data) > MOST:
            raise HTTPException(413, "That file is too big for one sentence.")
        return await run_in_threadpool(add, speaker, data)

    def find(file):
        rows = desk.rows("sentences")
        row = next((s for s in rows if s["file"] == file), None)
        if not row:
            raise HTTPException(404, "That recording is not here.")
        return rows, row

    @app.get("/api/recordings/{file}")
    def play(file: str):
        find(file)
        return FileResponse(desk.folder / "audio" / file, media_type="audio/ogg" if file.endswith(".ogg") else "audio/wav")

    @app.put("/api/recordings/{file}")
    def write_down(file: str, sentence: Sentence):
        with desk.lock:
            desk.allow("recordings")
            rows, row = find(file)
            text = tidy(sentence.reference)
            row |= {"reference": text, "said": next(iter(in_words(desk.rows("words"), row["speaker"], text)), "")}
            desk.save("sentences", rows)
            if sentence.other:
                others = desk.notes()["others"]
                others.setdefault(file, []).append(lexicon.key(sentence.other))
                desk.notes(others=others)
        return desk.state()

    @app.delete("/api/recordings/{file}")
    def delete(file: str):
        with desk.lock:
            desk.allow("recordings")
            rows, row = find(file)
            desk.save("sentences", [s for s in rows if s is not row])
            (desk.folder / "audio" / file).unlink(missing_ok=True)
            desk.notes(deleted=desk.notes()["deleted"] + 1)
        return desk.state()

    app.mount("/static", StaticFiles(directory=HERE.parent / "static"), name="static")
    return app


def running(name):
    """Whether the page for this very folder is open already."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORTS[name]}/api/folder", timeout=2) as answer:
            return json.load(answer).get("folder") == str(run.folder(name))
    except (OSError, ValueError, AttributeError):
        return False


def serve(name):
    app = make(name)

    def stop_when_idle():
        while time.monotonic() - app.state.used < IDLE:
            time.sleep(30)
        os._exit(0)

    threading.Thread(target=stop_when_idle, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=PORTS[name], log_level="warning")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("test", choices=PORTS)
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    run.load_env()
    run.prepare(args.test)
    if args.serve:
        return serve(args.test)
    if not running(args.test):  # it runs on its own, so closing the window it was started from does no harm
        subprocess.Popen([sys.executable, "-m", "experiment.record", args.test, "--serve"], cwd=HERE.parent, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            if running(args.test):
                break
            time.sleep(0.25)
        else:
            raise run.Problem(f"The page didn't start. Another program may be using port {PORTS[args.test]}.")
    webbrowser.open(f"http://localhost:{PORTS[args.test]}")
    print(f"The recording page is open in your browser: http://localhost:{PORTS[args.test]}")


if __name__ == "__main__":
    try:
        main()
    except run.Problem as problem:
        sys.exit(str(problem))
