"""Hello Nani: a grandparent teaches the family's own words to two students, their grandchild and the AI."""
import contextvars
import hashlib
import json
import math
import os
import re
import secrets
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import budget
import calls
import consent
import lexicon
import live
import sample_family
import storage
import store
from audio import BadAudio, caption_lines, cut, read_wav, split_on_pauses, time_words, write_wav
from guide import GUIDE
from languages import LANGUAGES, SPEECH
from questions import CALL_QUESTION, QUESTIONS, USE_QUESTION, WORD_QUESTION
from sarvam import ACCOUNT_FIRST, RUPEES_A_MINUTE, Heard, Practice, SarvamError, account_ready, connect, load_env

ROOT = Path(__file__).parent
load_env()
purse = budget.Purse()  # what may be spent at Sarvam. Every request passes through it
ai = connect(purse)
DATA = Path(os.environ.get("NANI_DATA", ROOT / "data"))
if isinstance(ai, Practice):
    DATA /= "practice"  # sample captions must never end up in a real family's archive
kept = storage.connect(DATA)
db = purse.db = kept.db
EXPERIMENT = ROOT / "experiment"
MAX_UPLOAD = 4_400_000  # 2 min 15 s of 16 kHz mono. Vercel takes nothing over 4.5 MB.
MAX_TRY = 15  # seconds, for one word
ATTEMPTS = 3  # how often the work on a story starts again by itself
A_WORD, A_CALL = 1, 3  # rupees, roughly what is needed once a word is approved, and for a call that is worth beginning
INDIA = timezone(timedelta(hours=5, minutes=30))
# How often everybody together can ask for something that needs Sarvam, in a day. What it may cost is in budget.py.
DAILY_LIMIT = int(os.environ.get("NANI_DAILY_LIMIT", "1000"))
ACCOUNT_READY = account_ready()

background = ThreadPoolExecutor(max_workers=2)
pieces_pool = ThreadPoolExecutor(max_workers=6)
daily_lock = threading.Lock()


app = FastAPI(title="Nani", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(budget.WhoAsks, on_vercel=storage.ON_VERCEL)


@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    # The secret link is in the address, so it must not be passed on to other sites.
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.exception_handler(budget.OverBudget)
def over_budget(request, error):
    return JSONResponse({"detail": str(error)}, status_code=429)


@app.exception_handler(SarvamError)
def sarvam_failed(request, error):
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.exception_handler(storage.NoDatabase)
def no_database(request, error):
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.exception_handler(BadAudio)
def bad_audio(request, error):
    return JSONResponse({"detail": str(error)}, status_code=400)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today():
    return datetime.now(INDIA).date().isoformat()


def spend():
    """Before anything that needs Sarvam. It counts what is asked for. The requests this leads to, and their price, are
    counted one by one as they leave."""
    purse.action(DAILY_LIMIT)


def family_for(token, role=None):
    with db() as con:
        row = con.execute("SELECT * FROM families WHERE elder_token=? OR kid_token=?", (token, token)).fetchone()
    if not row:
        raise HTTPException(404, "This link does not work. Ask your family for a new one.")
    budget.family.set(row["id"])
    family = dict(row, role="elder" if row["elder_token"] == token else "kid")
    if role and family["role"] != role:
        raise HTTPException(403, "This link cannot do that.")
    return family


def ready():
    """Whether an elder's voice may be sent to Sarvam at all. In practice mode nothing leaves this computer."""
    return isinstance(ai, Practice) or ACCOUNT_READY


def check_ready():
    if not ready():
        raise HTTPException(503, ACCOUNT_FIRST)


def check_consent(family, *who):
    """Whoever is heard has to agree first: the "elder", unless it says otherwise, or the grandchild ("kid")."""
    with db() as con:
        consent.check(con, family["id"], *(who or ["elder"]))
    check_ready()


def save_audio(family_id, data: bytes) -> str:
    """The name begins with the family's number, so that deleting a family can never miss a recording."""
    if not kept.room(len(data)):
        raise HTTPException(507, "There is no room for another recording. Delete some first.")
    name = f"{family_id}-{secrets.token_hex(12)}.wav"
    kept.save(name, data)
    return name


def remove_audio(names):
    kept.remove([name for name in names if not name.startswith("sample-")])


def wav_response(wav, wanted):
    """A recording, or the part of it that was asked for. iPhones play nothing unless they can ask for a part."""
    if wav is None:
        raise HTTPException(404)
    part = re.fullmatch(r"bytes=(\d+)-(\d*)", wanted)
    if not part or int(part[1]) >= len(wav):
        return Response(wav, media_type="audio/wav", headers={"Accept-Ranges": "bytes"})
    first, last = int(part[1]), min(int(part[2] or len(wav)), len(wav) - 1)
    return Response(wav[first:last + 1], 206, media_type="audio/wav",
                    headers={"Accept-Ranges": "bytes", "Content-Range": f"bytes {first}-{last}/{len(wav)}"})


async def uploaded_samples(audio: UploadFile):
    data = await audio.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise BadAudio("That recording is longer than 2 minutes 15 seconds.")
    return data, read_wav(data)


def guide_text(family, key):
    return GUIDE[family["language"]][key].replace("{kid}", family["kid_name"])


def guide_name(family, key):
    # Chimes from practice mode are kept apart, so they are not played as speech once there is a key.
    voice = "practice|" * isinstance(ai, Practice) + f"{LANGUAGES[family['language']]['voices'][family['voice']]}|{SPEECH}|{guide_text(family, key)}"
    return f"guide-{hashlib.sha256(voice.encode()).hexdigest()[:24]}.wav"


def guide_audio(family, key):
    """A spoken instruction. Each one is made once, then reused."""
    name = guide_name(family, key)
    data = kept.read(name)
    if data is None:
        spend()
        data = ai.speak(guide_text(family, key), family["language"], family["voice"])
        kept.save(name, data)
    return data


WAITING, DONE, HELD = 0, 1, 2  # a prompt's "done": held ones wait until an earlier question is answered


def add_prompt(family, kind, english, native=None, story_id=None, day=None, about=None, voice=None, done=WAITING):
    """Something for the elder to hear. voice is a recording to play instead of a computer voice reading it."""
    native = native or ai.translate(english, family)
    audio = save_audio(family["id"], voice or ai.speak(native, family["language"], family["voice"]))
    try:
        with db() as con:
            return con.execute(
                "INSERT INTO prompts (family_id, kind, day, english, native, audio, story_id, about, done, created) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (family["id"], kind, day, english, native, audio, story_id, about, done, now())).lastrowid
    except Exception:
        remove_audio([audio])  # the family may have deleted everything in the meantime
        raise


def ensure_daily(family):
    """Prepare today's question the first time the elder opens the app that day."""
    with daily_lock:
        with db() as con:
            if con.execute("SELECT 1 FROM prompts WHERE family_id=? AND day=?", (family["id"], today())).fetchone():
                return
            asked = con.execute("SELECT count(*) FROM prompts WHERE family_id=? AND kind='daily'",
                                (family["id"],)).fetchone()[0]
        spend()
        question = QUESTIONS[asked % len(QUESTIONS)]
        try:
            add_prompt(family, "daily", question["en"], native=question[family["language"]], day=today())
        except Exception:
            with db() as con:  # another copy of the app may have been quicker
                if not con.execute("SELECT 1 FROM prompts WHERE family_id=? AND day=?", (family["id"], today())).fetchone():
                    raise


# ---- What happens after she speaks ----

def find_words(story, captions):
    """List the words worth asking about. The story is already saved, so a failure here only means no list."""
    try:
        found = ai.find_words([c["native"] for c in captions], story["language"])
    except Exception as e:
        print(f"Could not look for words in story {story['id']}: {e!r}")
        return
    with db() as con:
        for item in found:
            if not store.same_word(con, story["family_id"], item["word"]):
                caption = captions[item["line"]]
                at = lexicon.find(item["word"], [w["text"] for w in caption.get("words", [])])
                add_word(con, story, caption, item["word"], item["guess"], at)


def add_word(con, story, caption, word, guess=None, at=None):
    """at is where in the line the word was said, as (first, last + 1), so that it can be played in her own voice."""
    said = caption["words"][slice(*at)] if at else []
    timed = bool(said) and all(w[k] is not None for w in said for k in ("start", "end"))
    return con.execute(
        "INSERT INTO words (family_id, story_id, word, line, line_english, start, \"end\", guess, status, heard_as, "
        "clip_start, clip_end, created) VALUES (?,?,?,?,?,?,?,?,'found',?,?,?,?)",
        (story["family_id"], story["id"], word, caption["native"], caption["english"], caption["start"], caption["end"],
         guess, " ".join(w["text"] for w in said) or None, said[0]["start"] if timed else None,
         said[-1]["end"] if timed else None, now())).lastrowid


def word_and_family(word_id):
    with db() as con:
        word = con.execute("SELECT * FROM words WHERE id=?", (word_id,)).fetchone()
        return dict(word), dict(con.execute("SELECT * FROM families WHERE id=?", (word["family_id"],)).fetchone())


def save_meaning(answer, captions):
    """Write down what the elder said a word means. If they did not say, the word can be asked again."""
    with db() as con:
        word = con.execute("SELECT * FROM words WHERE prompt_id=?", (answer["prompt_id"],)).fetchone()
    if not word:
        return
    # How the word is written comes first, because a meaning built on a misheard word can go wrong too.
    ideas = {"words": [], "form": None} if word["approved_at"] else suggestions(word, captions, answer["language"])
    try:
        meaning = ai.explain((ideas["words"] or [word["word"]])[0], word["line"], captions)
    except Exception as e:
        print(f"Could not write the meaning of word {word['id']}: {e!r}")
        meaning = None
    with db() as con:
        con.execute("UPDATE words SET status=?, meaning=?, meaning_native=NULL, meaning_ok_at=NULL, question=NULL, "
                    "answer_id=? WHERE id=?", ("explained" if meaning else "found", meaning, answer["id"], word["id"]))
    if meaning:
        prepare_checks(word["id"], captions, ideas)
        if word["approved_at"]:
            finish_word(word["id"])


def suggestions(word, captions, language):
    """How a misheard word may really be written. If that fails, she is asked about the spelling the family has."""
    try:
        return ai.spellings(word["word"], word["line"], captions, language)
    except Exception as e:
        print(f"No suggestions for word {word['id']}: {e!r}")
        return {"words": [], "form": None}


def prepare_checks(word_id, captions, ideas):
    """Get ready what the elder must agree to: how the word is written, read aloud, and then its meaning.

    All the questions are made before the first one is asked. So the elder never waits between two of them, and an
    answer never comes too early to let go of the next.
    """
    word, family = word_and_family(word_id)
    if word["approved_at"]:
        read_meaning_back(word_id)
    else:
        said = " ".join([word["line"], *(c["native"] for c in captions)])
        # A spelling the family typed goes first. Otherwise it is only what speech recognition wrote, so it goes last.
        typed = not lexicon.heard([word["word"]], word["heard_as"]) if word["heard_as"] else not word["guess"]
        options = {}
        for option in [word["word"], *ideas["words"]] if typed else [*ideas["words"], word["word"]]:
            options.setdefault(lexicon.key(option), option)
        first, *rest = list(options.values())[:2]
        # The form it takes in her sentence. If she says no to that, she is asked about what Saaras wrote there, because
        # the chat model once "corrected" a right రోట్లో to రోలులో.
        heard = (word["heard_as"] or "").strip(" .,;:?!।\"'")
        forms = [ideas["form"], heard] if ideas["form"] else [heard]
        if lexicon.key(forms[0]) in ("", lexicon.key(first)):
            forms = []  # she said the word just as it is written
        elif len({lexicon.key(f) for f in forms} | {lexicon.key(first)}) < 3:
            forms = forms[:1]
        with db() as con:  # whatever was held since she last explained it is out of date
            con.execute("UPDATE prompts SET done=1 WHERE id IN (SELECT id FROM (" + HELD_FOR_WORD + ") held)", (word_id, word_id))
        for kind, text in [("spelling", o) for o in (first, *rest)] + [("form", f) for f in forms]:
            source = "heard" if lexicon.heard([text], said, endings=False) else "typed" if text == word["word"] else "suggested"
            add_spelling(family, word_id, kind, text, source, HELD)
        read_meaning_back(word_id, HELD)
        with db() as con:
            ask_next(con, word_id)


def add_spelling(family, word_id, kind, text, source, done=WAITING):
    try:
        spend()
        with db() as con:
            spelling_id = con.execute("INSERT INTO spellings (word_id, text, kind, source, created) VALUES (?,?,?,?,?)",
                                      (word_id, text, "word" if kind == "spelling" else "form", source, now())).lastrowid
        add_prompt(family, kind, text, native=text, about=spelling_id, done=done)
    except Exception as e:
        print(f"Could not read a spelling of word {word_id} aloud: {e!r}")


def read_meaning_back(word_id, done=WAITING):
    word, family = word_and_family(word_id)
    try:
        spend()
        native = word["meaning_native"] or ai.read_back(word["meaning"], family)
        with db() as con:
            con.execute("UPDATE words SET meaning_native=? WHERE id=?", (native, word_id))
        add_prompt(family, "meaning", word["meaning"], native=native, about=word_id, done=done)
    except Exception as e:
        print(f"Could not read the meaning of word {word_id} back: {e!r}")


def finish_word(word_id):
    """Once a word is official: how it sounds in English letters, and a question about it for the next phone call."""
    word, family = word_and_family(word_id)
    try:
        spend()
        roman = ai.roman(word["word"], family["language"])
        with db() as con:
            con.execute("UPDATE words SET roman=? WHERE id=?", (roman, word_id))
        make_question(word, family)
    except Exception as e:
        print(f"Could not finish word {word_id}: {e!r}")


def make_question(word, family):
    """A question for the grandchild to ask on the phone, drawn from what she said when she explained the word."""
    if not word["answer_id"]:
        return
    with db() as con:
        answer = con.execute("SELECT * FROM stories WHERE id=?", (word["answer_id"],)).fetchone()
        captions = store.captions(con, answer) if answer else []
    try:
        asked = ai.question(word["word"], word["meaning"], captions) if captions else None
    except Exception as e:
        print(f"No question from her own words about word {word['id']}: {e!r}")
        asked = None
    if asked:
        english, native = asked["english"], ai.translate(asked["english"], family)
        source = {"quote": asked["quote"], "said": captions[asked["line"]]["native"]}
    else:  # one that is always true, written by hand
        english, native = (CALL_QUESTION[k].format(word=word["word"]) for k in ("en", family["language"]))
        source = {}
    prompt_id = add_prompt(family, "call", english, native=native, about=word["id"], done=DONE)
    try:
        source["roman"] = ai.roman(native, family["language"])
    except SarvamError as e:
        print(f"Could not write the question in English letters: {e!r}")
    with db() as con:
        con.execute("UPDATE words SET question=? WHERE id=?", (json.dumps(
            {"prompt_id": prompt_id, "english": english, "native": native, **source}, ensure_ascii=False), word["id"]))


def with_list(job):
    """The answer that used the family's list. If that failed, the ordinary captions are used and the reason is kept."""
    try:
        return job.result()
    except Exception as e:
        print(f"Listening with the family's list failed: {e!r}")
        return Heard.of("", error=str(e) if isinstance(e, SarvamError) else "Something went wrong.")


def note_tries(con, story, words, terms, vocabulary_id, spans, plain, taught):
    """Write down which of the family's words the AI caught in a new recording, without the list and with it."""
    sent = {lexicon.key(t) for t in terms}

    def where(answers, spellings):
        for (a, b), heard in zip(spans, answers):
            said = heard.words or [{"text": t, "start": None, "end": None} for t in heard.split()]
            for spelling in spellings:
                if at := lexicon.find(spelling, [w["text"] for w in said]):
                    times = [w[k] for w in said[slice(*at)] for k in ("start", "end") if w[k] is not None]
                    return [a / 16000 + t for t in (min(times), max(times))] if times else [a / 16000, b / 16000]

    for word in words:
        about_it = word["id"] == story["about"] and story["question_kind"]
        # Speech from before she approved the word, and her own explanation of it, are what it was taught from.
        if word["created"] > story["created"] or about_it == "word":
            continue
        alone = where(plain, word["spellings"])
        listed = any(lexicon.key(s) in sent for s in word["spellings"])
        helped = where(taught, word["spellings"]) if listed else None
        if alone or helped or about_it == "use":
            tried = listed and (helped or not any(h.error for h in taught))
            con.execute("INSERT INTO tries (word_id, student, story_id, start, \"end\", plain, taught, vocabulary_id, created) "
                        "VALUES (?,'ai',?,?,?,?,?,?,?)",
                        (word["id"], story["id"], *(helped or alone or (None, None)), bool(alone),
                         bool(helped) if tried else None, vocabulary_id if tried else None, now()))


def submit(pool, job, *args):
    """Another thread does it. It has to know for whom, because the cost is counted for them."""
    return pool.submit(contextvars.copy_context().run, job, *args)


def later(job, number):
    """Go on with something after answering. Vercel stops the server once it has answered, so there the page asks for
    the work in a request of its own. See work_on_story and work_on_word."""
    if not storage.ON_VERCEL:
        submit(background, job, number)


def work_on(story_id):
    """Process a story, unless someone already is. After 5 minutes that attempt must have died, so it starts again, but
    not for ever, because each time costs money."""
    stale = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
    with db() as con:
        free = "id=? AND status='working' AND (claimed_at IS NULL OR claimed_at<?)"
        con.execute(f"UPDATE stories SET status='failed', error='This took too long, {ATTEMPTS} times. Try again later.' "
                    f"WHERE {free} AND attempts>=?", (story_id, stale, ATTEMPTS))
        mine = con.execute(f"UPDATE stories SET claimed_at=?, attempts=attempts+1 WHERE {free}", (now(), story_id, stale)).rowcount
    if mine:
        process(story_id)


def enough(rupees):
    """Stops before anything is begun that could not be finished today."""
    if reason := purse.why_not(rupees):
        raise budget.OverBudget(reason, 429)


def finish_once(word_id):
    family = word_and_family(word_id)[1]
    budget.family.set(family["id"])
    check_consent(family)
    enough(A_WORD)
    with db() as con:
        mine = con.execute("UPDATE words SET finished_at=? WHERE id=? AND approved_at IS NOT NULL AND question IS NULL "
                           "AND finished_at IS NULL", (now(), word_id)).rowcount
    if mine:
        finish_word(word_id)


def process(story_id):
    """Turn a saved recording into captions, a title, topics and follow-up questions."""
    with db() as con:
        row = con.execute("""SELECT s.*, f.language, p.english AS question, p.kind AS question_kind, p.about FROM stories s
                             JOIN families f ON f.id = s.family_id
                             LEFT JOIN prompts p ON p.id = s.prompt_id WHERE s.id=?""", (story_id,)).fetchone()
    family = {"id": row["family_id"]}
    budget.family.set(family["id"])
    try:
        check_consent(family)
        samples = read_wav(kept.read(row["audio"]))
        spans = split_on_pauses(samples)
        with db() as con:
            con.execute("BEGIN IMMEDIATE")  # two recordings at once must not both save a new version of the list
            words = store.approved_words(con, row["family_id"])
            version = store.current_list(con, row["family_id"], now())
        terms = json.loads(version["terms"]) if version else []
        minutes = sum(math.ceil((b - a) / 16000) for a, b in spans) / 60
        # The title needs a little too, and if she has explained a word, so do the questions about it.
        enough(minutes * RUPEES_A_MINUTE["saaras:v4"] * (3 if terms else 2) + (A_WORD if row["question_kind"] == "word" else 0.1))

        def listen(english=False, terms=()):
            return [submit(pieces_pool, ai.listen, write_wav(samples[a:b]), row["language"], english, i, terms)
                    for i, (a, b) in enumerate(spans)]

        # The same recording goes out without the family's list and with it, so every story shows what the list changed.
        plain, taught, english = listen(), listen(terms=terms) if terms else [], listen(english=True)
        plain, taught, english = [j.result() for j in plain], [with_list(j) for j in taught], [j.result() for j in english]

        captions = []
        for i, (a, b) in enumerate(spans):
            # With a list, Saaras wrote a taught word for two seconds of hiss. So where it hears nothing without the
            # list, nothing was said.
            native = taught[i] if taught and taught[i] and plain[i] else plain[i]
            heard = lexicon.beside(native.words, plain[i].words)
            if native or english[i]:
                captions += time_words(caption_lines(a / 16000, b / 16000, native, english[i]), heard, a / 16000)
        if not captions:
            raise SarvamError("No words could be heard in this recording.")
        check_consent(family)  # she may have changed her mind meanwhile
        try:
            card = ai.describe(row["question"], " ".join(c["english"] for c in captions))
        except Exception as e:  # The story matters more than its title, so carry on without one.
            print(f"Could not describe story {story_id}: {e!r}")
            card = {"title": row["question"] or "A story", "topics": [], "follow_ups": []}
        with db() as con:
            con.execute("UPDATE stories SET status='ready', error=NULL, title=?, topics=?, follow_ups=?, captions=? "
                        "WHERE id=?", (card["title"], json.dumps(card["topics"]), json.dumps(card["follow_ups"]),
                                       json.dumps(captions, ensure_ascii=False), story_id))
            con.execute("DELETE FROM listens WHERE story_id=?", (story_id,))
            for mode, answers in (("plain", plain), ("taught", taught), ("english", english)):
                for (a, b), heard in zip(spans, answers):
                    con.execute("INSERT INTO listens (story_id, start, \"end\", mode, vocabulary_id, model, transcript, ms, "
                                "request, error, created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                (story_id, a / 16000, b / 16000, mode, version["id"] if mode == "taught" else None,
                                 heard.model, str(heard), heard.ms, heard.request, heard.error, now()))
            note_tries(con, row, words, terms, version and version["id"], spans, plain, taught)
    except Exception as e:
        print(f"Could not process story {story_id}: {e!r}")
        message = (str(e) if isinstance(e, SarvamError) else e.detail if isinstance(e, HTTPException)
                   else "Something went wrong while writing the captions.")
        with db() as con:
            con.execute("UPDATE stories SET status='failed', error=? WHERE id=?", (message, story_id))
        return
    try:  # the story is safe by now, whatever happens to its words
        check_consent(family)
        (save_meaning if row["question_kind"] == "word" else find_words)(row, captions)
    except Exception as e:
        print(f"Could not finish the words of story {story_id}: {e!r}")


# ---- Pages ----

@app.get("/")
@app.get("/k/{token}")
@app.get("/n/{token}")
@app.get("/c/{token}")
@app.get("/call/{token}")
@app.get("/test")
def page(token: str = ""):
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


# ---- API ----

@app.get("/api/config")
def config():
    return {"practice": isinstance(ai, Practice),
            "languages": [{"code": c, "name": v["name"], "own_name": v["own_name"]} for c, v in LANGUAGES.items()]}


@app.get("/api/results")
def results():
    """The held-out test exactly as experiment/score.py saved it: counts only, and null until it has really been run."""
    def saved(name):
        path = EXPERIMENT / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    return {"frozen_at": (saved("frozen.json") or {}).get("at"), "heldout": saved("results/heldout.json"),
            "api": saved("results/capabilities.json")}


class NewFamily(BaseModel):
    elder_name: str = Field(min_length=1, max_length=40)
    elder_gender: str = Field(pattern="^(Female|Male)$")
    kid_name: str = Field(min_length=1, max_length=40)
    language: str
    voice: str = Field(pattern="^(Female|Male)$")


@app.post("/api/families")
def create_family(new: NewFamily):
    if new.language not in LANGUAGES:
        raise HTTPException(400, "Nani does not speak that language yet.")
    elder, kid = new.elder_name.strip(), new.kid_name.strip()
    if not elder or not kid:
        raise HTTPException(400, "Please fill in both names.")
    purse.new_family()
    with db() as con:
        return {"kid_link": add_family(con, elder, new.elder_gender, kid, new.language, new.voice)[1]}


def add_family(con, elder, elder_gender, kid, language, voice):
    kid_token = secrets.token_urlsafe(16)
    family_id = con.execute(
        "INSERT INTO families (elder_name, elder_gender, kid_name, language, voice, elder_token, kid_token, created) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (elder, elder_gender, kid, language, voice, secrets.token_urlsafe(16), kid_token, now())).lastrowid
    return family_id, f"/k/{kid_token}"


@app.post("/api/sample")
def sample():
    """Every visitor gets their own copy, so nobody hears what another visitor records."""
    purse.new_family()
    with db() as con:
        family_id, link = add_family(con, "Nani", "Female", "Ammu", "te-IN", "Female")
        sample_family.fill(con, family_id)
    return {"kid_link": link}


# How each kind of question is put to the elder: what is said before it and after it, and how they answer.
ASKED = {
    "daily": (["daily"], ["howto"], "voice"),
    "kid": (["from"], ["howto"], "voice"),
    "use": (["from"], ["howto"], "voice"),
    "word": (["from"], ["howto"], "voice"),
    "spelling": (["spelling"], ["yes_no"], "yes_no"),
    "form": (["form"], ["yes_no"], "yes_no"),
    "meaning": (["meaning"], ["yes_no"], "yes_no"),
    "try": (["try"], ["judge"], "yes_no"),  # around the grandchild's own voice
}
HER_OWN_VOICE = (["said"], ["explain", "howto"], "voice")  # the word as she said it, cut out of the story


def elder_prompts(family):
    with db() as con:
        # What the grandchild said comes before today's question.
        rows = con.execute("""SELECT p.id, p.kind, p.native, w.clip_start FROM prompts p
                              LEFT JOIN words w ON p.kind='word' AND w.id = p.about
                              WHERE p.family_id=? AND p.done=0 AND (p.kind!='daily' OR p.day=?)
                              ORDER BY p.kind='daily', p.id""", (family["id"], today())).fetchall()
    prompts = []
    for row in rows:
        before, after, answer = HER_OWN_VOICE if row["clip_start"] is not None else ASKED[row["kind"]]
        prompts.append({k: row[k] for k in ("id", "kind", "native")} | {"before": before, "after": after, "answer": answer})
    return prompts


@app.get("/api/f/{token}")
def state(token: str, request: Request):
    family = family_for(token)
    shared = {k: family[k] for k in ("role", "elder_name", "kid_name", "language")}
    shared["language_name"] = LANGUAGES[family["language"]]["name"]
    shared |= {"sample": bool(family["sample"]), "practice": isinstance(ai, Practice), "ready": ready(), "consent_at": family["consent_at"],
               "paused": purse.why_not(),  # then everything can still be opened, but nothing new is asked of Sarvam
               "obstacle": consent.obstacle(family, family["role"] == "elder", request.cookies.get(consent.COOKIE), now())}

    if family["role"] == "elder":
        problem = None
        try:
            if family["consent_at"]:
                ensure_daily(family)
        except (SarvamError, HTTPException) as e:
            problem = getattr(e, "detail", None) or str(e)
        lines = {key: guide_text(family, key) for key in GUIDE[family["language"]]}
        return shared | {"guide": lines, "prompts": elder_prompts(family), "problem": problem}

    if family["consent_at"]:
        try:
            calls.to_stories(sys.modules[__name__], family)  # if a call broke off, what she said on it is still there
        except Exception as e:
            print(f"Could not save the rest of a call: {e!r}")
    with db() as con:
        stories = con.execute("""SELECT s.id, s.seconds, s.status, s.error, s.title, s.topics, s.follow_ups,
                                        s.captions, s.created, p.english AS question, p.kind AS question_kind
                                 FROM stories s LEFT JOIN prompts p ON p.id = s.prompt_id
                                 WHERE s.family_id=? ORDER BY s.id DESC""", (family["id"],)).fetchall()
        stories = [dict(s) | {"captions": store.captions(con, s)} for s in stories]
        sent = con.execute("SELECT id, english, native, story_id, done, created FROM prompts "
                           "WHERE family_id=? AND kind='kid' ORDER BY id", (family["id"],)).fetchall()
        words = store.read_words(con, family["id"])
        listed = con.execute("SELECT version, terms, created FROM vocabularies WHERE family_id=? ORDER BY version DESC",
                             (family["id"],)).fetchone()
    return shared | {
        "elder_link": f"/n/{family['elder_token']}",
        "call_link": f"/c/{family['elder_token']}",
        **{k: family[k] for k in ("consent_how", "stopped_at", "stopped_by", "kid_consent_at")},
        "stories": [s | {k: json.loads(s[k] or "[]") for k in ("topics", "follow_ups")} for s in stories],
        "sent": [dict(m) for m in sent],
        "words": words,
        "list": dict(listed) | {"terms": json.loads(listed["terms"])} if listed else None,
    }


class YesNo(BaseModel):
    yes: bool


class Consent(YesNo):
    on_call: bool = False  # she heard the question on the phone, and the grandchild heard her answer


@app.post("/api/f/{token}/consent")
def agree(token: str, answer: Consent, request: Request):
    """Whether the elder may be recorded. Only the elder can agree. Either of them can stop it. See consent.py."""
    family = family_for(token)
    with db() as con:
        browser = consent.answer(con, family, answer.yes, answer.on_call, request.cookies.get(consent.COOKIE), now())
        files = [] if answer.yes else calls.forget_all(con, family["id"])  # what she said on a call just now
    remove_audio(files)
    response = JSONResponse({"ok": True})
    if browser:  # where she stopped it, and so the only place where it can start again
        response.set_cookie(consent.COOKIE, browser, max_age=400 * 86400, path=f"/api/f/{token}", httponly=True,
                            samesite="strict", secure=storage.ON_VERCEL)
    return response


@app.post("/api/f/{token}/consent/mine")
def agree_for_myself(token: str, answer: YesNo):
    """Whether the grandchild's own voice may be recorded. It says nothing about the elder's."""
    family = family_for(token, "kid")
    with db() as con:
        consent.for_myself(con, family, answer.yes, now())
    return {"ok": True}


@contextmanager
def recording(family, data, who):
    """Save a recording together with the row that names it. If whoever is heard on it has stopped the recording
    meanwhile, or anything else goes wrong, neither is kept."""
    name = save_audio(family["id"], data)
    try:
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            consent.check(con, family["id"], who)
            yield con, name
    except BaseException:
        remove_audio([name])
        raise


@app.post("/api/f/{token}/stories")
async def add_story(token: str, audio: UploadFile = File(), prompt_id: int | None = Form(None),
                    upload: str | None = Form(None, max_length=60)):
    """upload is a number that the page makes up for each recording. If the answer gets lost, it sends the same again."""
    family = family_for(token, "elder")
    check_consent(family)

    def arrived(con):
        return upload and con.execute("SELECT id FROM stories WHERE family_id=? AND upload=?", (family["id"], upload)).fetchone()
    with db() as con:
        if before := arrived(con):
            return {"id": before["id"]}
    data, samples = await uploaded_samples(audio)
    purse.often("recordings", 12)
    purse.sound(len(samples) / 16000)
    # The recording is saved before any AI runs, so a failure later never loses it. Nor does a day on which the limit is
    # reached: then it is written down another day.
    with recording(family, data, "elder") as (con, name):
        if arrived(con):  # both at the same moment. The page tries once more, and gets the number of the first
            raise HTTPException(409, "This recording is already being saved.")
        if prompt_id is not None:
            if not con.execute("SELECT 1 FROM prompts WHERE id=? AND family_id=? AND kind IN ('daily','kid','word','use')",
                               (prompt_id, family["id"])).fetchone():
                raise HTTPException(404, "That question no longer exists.")
            con.execute("UPDATE prompts SET done=1 WHERE id=?", (prompt_id,))
        story_id = con.execute(
            "INSERT INTO stories (family_id, prompt_id, audio, seconds, upload, status, created) VALUES (?,?,?,?,?,'working',?)",
            (family["id"], prompt_id, name, round(len(samples) / 16000, 1), upload, now())).lastrowid
    later(work_on, story_id)
    return {"id": story_id}


@app.websocket("/api/f/{token}/live")
async def live_call(page: WebSocket, token: str):
    """A phone call with live translation. See live.py."""
    await page.accept()
    why = None
    try:
        family = await run_in_threadpool(family_for, token, "kid")
        budget.family.set(family["id"])
        await run_in_threadpool(check_consent, family, "elder", "kid")
        await run_in_threadpool(purse.often, "calls", 12)
        await run_in_threadpool(spend)
        await run_in_threadpool(enough, A_CALL)
        await live.LiveCall(sys.modules[__name__], family, page).run()
    except WebSocketDisconnect:
        return
    except Exception as e:
        why = live.reason(e)
    with suppress(RuntimeError, WebSocketDisconnect):  # the page may have gone meanwhile
        if why:
            await page.send_text(json.dumps(why))
        await page.close()


@app.post("/api/f/{token}/stories/{story_id}/work")
def work_on_story(token: str, story_id: int):
    """Write the captions now, if nobody is yet. Asking twice does no harm."""
    family = family_for(token)
    with db() as con:
        family_story(con, family, story_id)
    check_consent(family)
    work_on(story_id)
    return {"ok": True}


@app.post("/api/f/{token}/words/{word_id}/work")
def work_on_word(token: str, word_id: int):
    """Write a word in English letters and draw its question, if nobody has yet. Asking twice does no harm."""
    family = family_for(token)
    with db() as con:
        family_word(con, family, word_id)
    check_consent(family)
    finish_once(word_id)
    return {"ok": True}


@app.post("/api/f/{token}/stories/{story_id}/retry")
def retry(token: str, story_id: int):
    family = family_for(token, "kid")
    check_consent(family)
    spend()
    with db() as con:
        changed = con.execute("UPDATE stories SET status='working', error=NULL, claimed_at=NULL, attempts=0 "
                              "WHERE id=? AND family_id=? AND status='failed'", (story_id, family["id"])).rowcount
    if not changed:
        raise HTTPException(409, "That story is not waiting for a retry.")
    later(work_on, story_id)
    return {"ok": True}


@app.post("/api/f/{token}/prompts/{prompt_id}/done")
def finish_prompt(token: str, prompt_id: int):
    family = family_for(token, "elder")
    with db() as con:
        con.execute("UPDATE prompts SET done=1 WHERE id=? AND family_id=?", (prompt_id, family["id"]))
        # What she skips goes back to the grandchild, so it can be asked another day.
        con.execute("UPDATE words SET status='found' WHERE prompt_id=? AND family_id=? AND status='asked'",
                    (prompt_id, family["id"]))
        con.execute("UPDATE tries SET sent_at=NULL WHERE verdict IS NULL AND id IN "
                    "(SELECT about FROM prompts WHERE id=? AND family_id=? AND kind='try')", (prompt_id, family["id"]))
    return {"ok": True}


@app.post("/api/f/{token}/prompts/{prompt_id}/answer")
def answer_prompt(token: str, prompt_id: int, answer: YesNo):
    """The elder's yes or no, with the green or the yellow button on their own page."""
    family = family_for(token, "elder")
    approved = record_answer(family, prompt_id, answer.yes, "button")
    return {"prompts": elder_prompts(family), "approved": approved}


def record_answer(family, prompt_id, yes, how, heard=None):
    """No spelling, meaning or pronunciation is approved in any other way than this. Gives back the word that was approved.

    how is "button", or "call" if she said it on the phone. Then heard is what she said, and the grandchild has
    confirmed that it was her. See live.py.
    """
    approved = None
    with db() as con:
        # Claimed first, so two taps cannot answer twice.
        if not con.execute("UPDATE prompts SET done=1, answer=?, answer_how=?, answer_heard=?, answered_at=? "
                           "WHERE id=? AND family_id=? AND done=0 AND kind IN ('spelling','form','meaning','try')",
                           ("yes" if yes else "no", how, heard, now(), prompt_id, family["id"])).rowcount:
            raise HTTPException(409, "That question was already answered.")
        kind, about = con.execute("SELECT kind, about FROM prompts WHERE id=?", (prompt_id,)).fetchone()
        if kind == "try":
            con.execute("UPDATE tries SET verdict=?, verdict_by='elder', verdict_at=? WHERE id=?",
                        ("yes" if yes else "again", now(), about))
        elif kind == "meaning" and yes:
            con.execute("UPDATE words SET meaning_ok_at=? WHERE id=?", (now(), about))
        elif kind == "meaning":  # what she turned down is not kept, and the family can ask her again
            con.execute("UPDATE words SET status='found', meaning=NULL, meaning_native=NULL WHERE id=?", (about,))
        else:
            con.execute("UPDATE spellings SET verdict=?, verdict_at=? WHERE id=?", ("yes" if yes else "no", now(), about))
            spelling = con.execute("SELECT * FROM spellings WHERE id=?", (about,)).fetchone()
            if kind == "spelling" and yes:
                approved = approve(con, family, spelling)
            elif kind == "spelling":
                ask_next(con, spelling["word_id"])
            else:
                ask_form(con, spelling["word_id"], found=yes)
            store.current_list(con, family["id"], now())
    if approved:
        later(finish_once, approved)
    return approved


HELD_FOR_WORD = """SELECT p.id, p.kind, s.text FROM prompts p LEFT JOIN spellings s ON p.kind!='meaning' AND s.id = p.about
                   WHERE p.done=2 AND (p.kind='meaning' AND p.about=? OR p.kind IN ('spelling','form') AND s.word_id=?)"""


def approve(con, family, spelling):
    """From now on this is how the family writes the word, both students learn it, and it goes on the AI's list."""
    word_id, target = spelling["word_id"], lexicon.key(spelling["text"])
    if any(target in map(lexicon.key, w["spellings"]) for w in store.approved_words(con, family["id"]) if w["id"] != word_id):
        # She has taught this word before, under another mishearing. The first entry stays.
        con.execute("UPDATE words SET status='dismissed' WHERE id=?", (word_id,))
        con.execute("UPDATE prompts SET done=1 WHERE id IN (SELECT id FROM (" + HELD_FOR_WORD + ") held)", (word_id, word_id))
        return None
    con.execute("UPDATE words SET word=?, approved_at=? WHERE id=?", (spelling["text"], now(), word_id))
    ask_next(con, word_id, spelling["text"])
    return word_id


def ask_next(con, word_id, approved=None):
    """Let go of the questions that are held for a word: the next spelling to try, or else what comes after it."""
    held = con.execute(HELD_FOR_WORD + " ORDER BY p.id", (word_id, word_id)).fetchall()
    spellings = [p for p in held if p["kind"] == "spelling"]
    if not approved and spellings:
        con.execute("UPDATE prompts SET done=0 WHERE id=?", (spellings[0]["id"],))
        return
    for p in held:
        if p["kind"] == "meaning":
            con.execute("UPDATE prompts SET done=0 WHERE id=?", (p["id"],))
        elif approved and (p["kind"] == "spelling" or lexicon.key(p["text"]) == lexicon.key(approved)):
            con.execute("UPDATE prompts SET done=1 WHERE id=?", (p["id"],))
    if approved:
        ask_form(con, word_id)


def ask_form(con, word_id, found=False):
    """Ask how the word sounds in a sentence, one form at a time, until she says yes to one."""
    forms = [p["id"] for p in con.execute(HELD_FOR_WORD + " ORDER BY p.id", (word_id, word_id)) if p["kind"] == "form"]
    for i, prompt_id in enumerate(forms):
        con.execute("UPDATE prompts SET done=? WHERE id=?", (1 if found else 2 if i else 0, prompt_id))


@app.post("/api/f/{token}/hear")
async def hear(token: str, audio: UploadFile = File()):
    """Write down what the grandchild said, so they can check it before it is sent."""
    family = family_for(token, "kid")
    check_consent(family, "kid")
    _, samples = await uploaded_samples(audio)
    purse.often("recordings", 12)
    purse.sound(len(samples) / 16000)
    spend()
    jobs = [submit(pieces_pool, ai.listen, write_wav(samples[a:b]), "en-IN") for a, b in split_on_pauses(samples)]
    words = await run_in_threadpool(lambda: " ".join(j.result() for j in jobs).strip())
    if not words:
        raise BadAudio("No words could be heard. Please try again.")
    return {"text": words}


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=800)
    story_id: int | None = None


@app.post("/api/f/{token}/messages")
def send_message(token: str, message: Message):
    family = family_for(token, "kid")
    text = message.text.strip()
    if not text:
        raise HTTPException(400, "Write or say something first.")
    if message.story_id is not None:
        with db() as con:
            if not con.execute("SELECT 1 FROM stories WHERE id=? AND family_id=?",
                               (message.story_id, family["id"])).fetchone():
                raise HTTPException(404, "That story no longer exists.")
    check_ready()
    spend()
    return {"id": add_prompt(family, "kid", text, story_id=message.story_id)}


class NewWord(BaseModel):
    story_id: int
    line: int = Field(ge=0)
    word: str = Field(min_length=1, max_length=60)
    at: int | None = Field(None, ge=0)  # which word of the line was tapped


def family_word(con, family, word_id, approved=False):
    word = con.execute("SELECT * FROM words WHERE id=? AND family_id=? AND status!='dismissed'",
                       (word_id, family["id"])).fetchone()
    if not word:
        raise HTTPException(404, "That word no longer exists.")
    if approved and not word["approved_at"]:
        raise HTTPException(409, f"{family['elder_name']} has not approved that word yet.")
    return word


def family_story(con, family, story_id):
    story = con.execute("SELECT * FROM stories WHERE id=? AND family_id=?", (story_id, family["id"])).fetchone()
    if not story:
        raise HTTPException(404, "That story no longer exists.")
    return story


def real_word(text):
    if not lexicon.key(text):
        raise HTTPException(400, "Write the word first.")
    return text.strip()


@app.post("/api/f/{token}/words")
def new_word(token: str, new: NewWord):
    """A word the family noticed. It may be missing from the captions, because rare words are often misheard."""
    family, text = family_for(token, "kid"), real_word(new.word)
    with db() as con:
        story = con.execute("SELECT * FROM stories WHERE id=? AND family_id=?", (new.story_id, family["id"])).fetchone()
        captions = store.captions(con, story) if story else []
        if new.line >= len(captions):
            raise HTTPException(404, "That line no longer exists.")
        if known := store.same_word(con, family["id"], text):
            con.execute("UPDATE words SET status='found' WHERE id=? AND status='dismissed'", (known,))
            return {"id": known}
        said = captions[new.line].get("words", [])
        at = (new.at, new.at + 1) if new.at is not None and new.at < len(said) else lexicon.find(text, [w["text"] for w in said])
        return {"id": add_word(con, story, captions[new.line], text, at=at)}


class Ask(BaseModel):
    word: str = Field(min_length=1, max_length=60)


@app.post("/api/f/{token}/words/{word_id}/ask")
def ask_word(token: str, word_id: int, ask: Ask):
    """Ask the elder what a word means. They hear themselves saying it, so a wrong spelling here does no harm."""
    family, text = family_for(token, "kid"), real_word(ask.word)
    check_consent(family)
    with db() as con:
        # Claimed first, so two taps cannot ask twice.
        if not con.execute("UPDATE words SET status='asked', word=CASE WHEN approved_at IS NULL THEN ? ELSE word END "
                           "WHERE id=? AND family_id=? AND status='found'", (text, word_id, family["id"])).rowcount:
            raise HTTPException(409, "That word is not waiting to be asked.")
        word = con.execute("SELECT w.*, s.audio FROM words w JOIN stories s ON s.id = w.story_id WHERE w.id=?",
                           (word_id,)).fetchone()
    try:
        voice = None
        if word["clip_start"] is None:
            spend()
        else:
            voice = cut(read_wav(kept.read(word["audio"])), word["clip_start"], word["clip_end"])
            for key in HER_OWN_VOICE[0] + HER_OWN_VOICE[1]:
                guide_audio(family, key)  # her voice alone would not be a question
        prompt_id = add_prompt(family, "word", WORD_QUESTION["en"].format(word=word["word"]), about=word_id, voice=voice,
                               native=WORD_QUESTION[family["language"]].format(word=word["word"]))
    except Exception:
        with db() as con:
            con.execute("UPDATE words SET status='found' WHERE id=?", (word_id,))
        raise
    with db() as con:
        con.execute("UPDATE words SET prompt_id=? WHERE id=?", (prompt_id, word_id))
    return {"ok": True}


@app.post("/api/f/{token}/words/{word_id}/dismiss")
def dismiss_word(token: str, word_id: int):
    family = family_for(token, "kid")
    with db() as con:
        con.execute("UPDATE words SET status='dismissed' WHERE id=? AND family_id=? AND status='found' "
                    "AND approved_at IS NULL", (word_id, family["id"]))
    return {"ok": True}


class Check(BaseModel):
    word: str | None = Field(None, max_length=60)  # a spelling typed by the family, when none of the others was right


@app.post("/api/f/{token}/words/{word_id}/check")
def check_word(token: str, word_id: int, check: Check):
    """Put a spelling or the meaning to the elder again. Typing it does not make it official. Their yes does."""
    family = family_for(token, "kid")
    check_consent(family)
    with db() as con:
        word = family_word(con, family, word_id)
        if word["status"] != "explained":
            raise HTTPException(409, f"{family['elder_name']} has not explained that word yet.")
        kind = "meaning" if word["approved_at"] else "spelling"
        skipped = con.execute(
            "SELECT p.id FROM prompts p LEFT JOIN spellings s ON s.id = p.about WHERE p.family_id=? AND p.kind=? AND "
            "(p.kind='meaning' AND p.about=? AND p.native=? OR p.kind='spelling' AND s.word_id=? AND s.verdict IS NULL) "
            "ORDER BY p.done=0 DESC, p.id DESC",
            (family["id"], kind, word_id, word["meaning_native"], word_id)).fetchone()
        if skipped and not check.word:
            con.execute("UPDATE prompts SET done=0 WHERE id=?", (skipped["id"],))
            return {"ok": True}
        if kind == "spelling" and check.word:  # the family's own spelling replaces whatever was waiting
            con.execute("UPDATE prompts SET done=1 WHERE kind='spelling' AND about IN "
                        "(SELECT id FROM spellings WHERE word_id=?)", (word_id,))
    if kind == "spelling":
        add_spelling(family, word_id, "spelling", real_word(check.word or word["word"]), "typed")
    elif not word["meaning_ok_at"]:
        read_meaning_back(word_id)
    return {"ok": True}


@app.post("/api/f/{token}/words/{word_id}/use")
def use_word(token: str, word_id: int):
    """Ask the elder for a new sentence with a word they taught, so the AI can be tried on speech it has never heard."""
    family = family_for(token, "kid")
    check_consent(family)
    with db() as con:
        word = family_word(con, family, word_id, approved=True)
        if con.execute("SELECT 1 FROM prompts WHERE kind='use' AND about=? AND done=0", (word_id,)).fetchone():
            raise HTTPException(409, f"{family['elder_name']} has already been asked.")
    spend()
    add_prompt(family, "use", USE_QUESTION["en"].format(word=word["word"]), about=word_id,
               native=USE_QUESTION[family["language"]].format(word=word["word"]))
    return {"ok": True}


@app.post("/api/f/{token}/words/{word_id}/list")
def on_list(token: str, word_id: int, answer: YesNo):
    """Take a word off the AI's list, for example because the AI now writes it where it was not said, or put it back."""
    family = family_for(token, "kid")
    with db() as con:
        family_word(con, family, word_id, approved=True)
        con.execute("UPDATE words SET off_list_at=? WHERE id=?", (None if answer.yes else now(), word_id))
        store.current_list(con, family["id"], now())
    return {"ok": True}


@app.post("/api/f/{token}/words/{word_id}/question")
def call_question(token: str, word_id: int):
    """Make the question for the phone call, if that did not work when the word was approved."""
    family = family_for(token, "kid")
    check_consent(family)
    with db() as con:
        word = family_word(con, family, word_id, approved=True)
    if not word["question"]:
        spend()
        make_question(word, family)
    return {"ok": True}


@app.post("/api/f/{token}/words/{word_id}/asked")
def asked_on_phone(token: str, word_id: int, answer: YesNo):
    """The grandchild says they asked it on a call. Nothing here can know that, so it is only ever their word for it."""
    family = family_for(token, "kid")
    with db() as con:
        family_word(con, family, word_id, approved=True)
        con.execute("UPDATE words SET asked_at=? WHERE id=?", (now() if answer.yes else None, word_id))
    return {"ok": True}


# ---- The first student: the grandchild ----

@app.post("/api/f/{token}/words/{word_id}/tries")
async def practise(token: str, word_id: int, audio: UploadFile = File()):
    """The grandchild says the word. This stays in the family and is never sent to Sarvam."""
    family = family_for(token, "kid")
    with db() as con:
        consent.check(con, family["id"], "kid")
    data, samples = await uploaded_samples(audio)
    if len(samples) > MAX_TRY * 16000:
        raise BadAudio(f"Say just the word. That was longer than {MAX_TRY} seconds.")
    purse.often("recordings", 12)
    purse.sound(len(samples) / 16000)
    with db() as con:
        family_word(con, family, word_id, approved=True)
    with recording(family, data, "kid") as (con, name):
        return {"id": con.execute("INSERT INTO tries (word_id, student, audio, created) VALUES (?,'grandchild',?,?)",
                                  (word_id, name, now())).lastrowid}


def family_try(con, family, try_id, student):
    row = con.execute("SELECT t.*, w.word, w.family_id FROM tries t JOIN words w ON w.id = t.word_id "
                      "WHERE t.id=? AND w.family_id=? AND t.student=?", (try_id, family["id"], student)).fetchone()
    if not row:
        raise HTTPException(404, "That recording no longer exists.")
    return row


@app.post("/api/f/{token}/tries/{try_id}/send")
def send_try(token: str, try_id: int):
    """Let the elder hear the grandchild's own voice saying the word."""
    family = family_for(token, "kid")
    with db() as con:
        mine = family_try(con, family, try_id, "grandchild")
        if not con.execute("UPDATE tries SET sent_at=? WHERE id=? AND sent_at IS NULL", (now(), try_id)).rowcount:
            raise HTTPException(409, f"{family['elder_name']} already has that one.")
    add_prompt(family, "try", mine["word"], native=mine["word"], about=try_id, voice=kept.read(mine["audio"]))
    return {"ok": True}


# ---- The second student: Sarvam's speech recognition ----

@app.post("/api/f/{token}/tries/{try_id}/verdict")
def check_ai(token: str, try_id: int, answer: YesNo):
    """Was the word really said there? A person has to listen, because the AI cannot mark its own work."""
    family = family_for(token, "kid")
    with db() as con:
        family_try(con, family, try_id, "ai")
        con.execute("UPDATE tries SET verdict=?, verdict_by='grandchild', verdict_at=? WHERE id=?",
                    ("said" if answer.yes else "not said", now(), try_id))
        store.current_list(con, family["id"], now())
    return {"ok": True}


class Missed(BaseModel):
    story_id: int
    line: int = Field(ge=0)
    at: int = Field(ge=0)


@app.post("/api/f/{token}/words/{word_id}/missed")
def ai_missed(token: str, word_id: int, missed: Missed):
    """The family heard the word where the AI wrote something else. Without this, only its successes would be counted."""
    family = family_for(token, "kid")
    with db() as con:
        word, story = family_word(con, family, word_id, approved=True), family_story(con, family, missed.story_id)
        captions = store.captions(con, story)
        if missed.line >= len(captions) or missed.at >= len(captions[missed.line].get("words", [])):
            raise HTTPException(404, "That line no longer exists.")
        if word["approved_at"] > story["created"] or story["id"] == word["answer_id"]:
            raise HTTPException(409, "That recording is from before the word was taught, so it is not a test.")
        said = captions[missed.line]["words"][missed.at]
        listened = con.execute("SELECT id FROM tries WHERE student='ai' AND word_id=? AND story_id=?",
                               (word_id, story["id"])).fetchone()
        if not listened:
            used = con.execute("SELECT vocabulary_id FROM listens WHERE story_id=? AND mode='taught' AND error IS NULL",
                               (story["id"],)).fetchone()
            terms = json.loads(con.execute("SELECT terms FROM vocabularies WHERE id=?", (used[0],)).fetchone()[0]) if used else []
            listed = any(lexicon.key(s[0]) in map(lexicon.key, terms) for s in con.execute(
                "SELECT text FROM spellings WHERE word_id=? AND verdict='yes'", (word_id,)))
            listened = {"id": con.execute(
                "INSERT INTO tries (word_id, student, story_id, start, \"end\", plain, taught, vocabulary_id, created) "
                "VALUES (?,'ai',?,?,?,0,?,?,?)", (word_id, story["id"], said["start"], said["end"], 0 if listed else None,
                                                 used[0] if listed else None, now())).lastrowid}
        con.execute("UPDATE tries SET verdict='said', verdict_by='grandchild', verdict_at=? WHERE id=?", (now(), listened["id"]))
        store.current_list(con, family["id"], now())
    return {"ok": True}


@app.get("/api/f/{token}/stories/{story_id}/report")
def report(token: str, story_id: int):
    """What speech recognition wrote for one recording, without the family's list and with it, as it was when it ran."""
    family = family_for(token, "kid")
    with db() as con:
        story = family_story(con, family, story_id)
        rows = con.execute("SELECT l.*, v.version, v.terms FROM listens l LEFT JOIN vocabularies v ON v.id = l.vocabulary_id "
                           "WHERE l.story_id=? ORDER BY l.start", (story_id,)).fetchall()
    sample = any(r["model"] == "practice" for r in rows)

    def side(mode):
        mine = [r for r in rows if r["mode"] == mode]
        if not mine:
            return None
        seconds = sum(r["end"] - r["start"] for r in mine)
        return {"text": " ".join(r["transcript"] for r in mine).strip(), "requests": len(mine),
                "error": next((r["error"] for r in mine if r["error"]), None),
                "version": mine[0]["version"], "terms": json.loads(mine[0]["terms"] or "[]"),
                # A sample took no time and cost nothing, so it has neither.
                "ms": None if sample else max(r["ms"] for r in mine),
                "rupees": None if sample else round(seconds / 60 * RUPEES_A_MINUTE["saaras:v4"], 3)}

    return {"sample": sample, "model": rows[0]["model"] if rows else None, "seconds": story["seconds"], "created": story["created"], "consent_at": family["consent_at"],
            "plain": side("plain"), "taught": side("taught")}


# ---- Deleting ----

@app.delete("/api/f/{token}/stories/{story_id}")
def delete_story(token: str, story_id: int):
    family = family_for(token, "kid")
    with db() as con:
        files = store.delete_story(con, family_story(con, family, story_id))
        store.current_list(con, family["id"], now())
    remove_audio(files)
    return {"ok": True}


@app.delete("/api/f/{token}/words/{word_id}")
def delete_word(token: str, word_id: int):
    family = family_for(token, "kid")
    with db() as con:
        files = store.delete_word(con, family_word(con, family, word_id))
        store.current_list(con, family["id"], now())
    remove_audio(files)
    return {"ok": True}


@app.delete("/api/f/{token}/tries/{try_id}")
def delete_try(token: str, try_id: int):
    family = family_for(token, "kid")
    with db() as con:
        mine = family_try(con, family, try_id, "grandchild")
        files = [mine["audio"], *store.delete_prompts(con, "family_id=? AND kind='try' AND about=?", family["id"], try_id)]
        con.execute("DELETE FROM tries WHERE id=?", (try_id,))
    remove_audio(files)
    return {"ok": True}


@app.delete("/api/f/{token}")
def delete_family(token: str):
    """Everything the family ever recorded or wrote. Sarvam's own copies are not ours to delete."""
    family = family_for(token, "kid")
    with db() as con:
        files = store.delete_family(con, family["id"])
        # The spoken instructions name the grandchild. Another family with the same name uses the same ones.
        shared = family["sample"] or con.execute("SELECT 1 FROM families WHERE kid_name=? AND language=? AND voice=?", (
            family["kid_name"], family["language"], family["voice"])).fetchone()
    remove_audio([*files, *(() if shared else (guide_name(family, key) for key in GUIDE[family["language"]]))])
    kept.remove_all(f"{family['id']}-")
    return {"ok": True}


# ---- Sound ----

@app.get("/api/f/{token}/guide/{key}")
def play_guide(token: str, key: str, wanted: str = Header("", alias="range")):
    family = family_for(token, None if key == "consent_call" else "elder")  # played into the phone by the grandchild
    if key not in GUIDE[family["language"]]:
        raise HTTPException(404)
    sound = guide_audio(family, key)
    if key == "consent_call":
        with db() as con:
            consent.asked(con, family["id"], now())
    return wav_response(sound, wanted)


@app.get("/api/f/{token}/stories/{story_id}/clip")
def clip(token: str, story_id: int, start: float, end: float, wanted: str = Header("", alias="range")):
    """A moment of a recording, such as one word in her own voice."""
    family = family_for(token)
    if not 0 <= start < end <= start + 30:
        raise HTTPException(400, "That is not a moment of this recording.")
    with db() as con:
        story = family_story(con, family, story_id)
    return wav_response(cut(read_wav(kept.read(story["audio"])), start, end), wanted)


@app.get("/api/f/{token}/audio/{kind}/{item_id}")
def play(token: str, kind: str, item_id: int, wanted: str = Header("", alias="range")):
    family = family_for(token)
    query = {"story": "SELECT audio FROM stories WHERE id=? AND family_id=?",
             "prompt": "SELECT audio FROM prompts WHERE id=? AND family_id=?",
             "try": "SELECT t.audio FROM tries t JOIN words w ON w.id = t.word_id "
                    "WHERE t.id=? AND w.family_id=? AND t.audio IS NOT NULL"}.get(kind)
    if not query:
        raise HTTPException(404)
    with db() as con:
        row = con.execute(query, (item_id, family["id"])).fetchone()
    if not row:
        raise HTTPException(404)
    return wav_response(kept.read(row["audio"]), wanted)
