"""Nani: grandparents tell stories in their language, grandchildren answer in English."""
import hashlib
import json
import os
import secrets
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from audio import BadAudio, caption_lines, read_wav, split_on_pauses, write_wav
from guide import GUIDE
from languages import LANGUAGES, SPEECH
from questions import QUESTIONS, WORD_QUESTION

ROOT = Path(__file__).parent


def load_env():
    """Read .env beside the app, or one folder up. Real environment variables win."""
    for path in (ROOT / ".env", ROOT.parent / ".env"):
        if path.exists():
            for line in path.read_text().splitlines():
                name, sep, value = line.strip().partition("=")
                if sep and not name.startswith("#"):
                    os.environ.setdefault(name.strip(), value.strip().strip("'\""))


load_env()
from sarvam import Practice, SarvamError, connect  # noqa: E402  (needs the key loaded first)

DATA = Path(os.environ.get("NANI_DATA", ROOT / "data"))
AUDIO = DATA / "audio"
AUDIO.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = 7 * 1024 * 1024  # 3 minutes of 16 kHz mono is under 6 MB
INDIA = timezone(timedelta(hours=5, minutes=30))
# Every request below costs credits, so a leaked link cannot drain the account.
DAILY_LIMIT = int(os.environ.get("NANI_DAILY_LIMIT", "300"))

ai = connect()
background = ThreadPoolExecutor(max_workers=2)
pieces_pool = ThreadPoolExecutor(max_workers=6)
daily_lock = threading.Lock()
usage_lock = threading.Lock()
usage = {"day": "", "count": 0}


@contextmanager
def db():
    con = sqlite3.connect(DATA / "nani.db", timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        with con:
            yield con
    finally:
        con.close()


with db() as con:
    con.executescript("""
        CREATE TABLE IF NOT EXISTS families (
            id INTEGER PRIMARY KEY, elder_name TEXT NOT NULL, elder_gender TEXT NOT NULL, kid_name TEXT NOT NULL,
            language TEXT NOT NULL, voice TEXT NOT NULL,
            elder_token TEXT UNIQUE NOT NULL, kid_token TEXT UNIQUE NOT NULL, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS prompts (
            id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
            kind TEXT NOT NULL,              -- 'daily' from the question list, 'kid' from the grandchild, 'word' about a word
            day TEXT,                        -- set for daily questions only
            english TEXT NOT NULL, native TEXT NOT NULL, audio TEXT NOT NULL,
            story_id INTEGER,                -- the story a grandchild is replying to
            done INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL,
            UNIQUE (family_id, day));
        CREATE TABLE IF NOT EXISTS stories (
            id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
            prompt_id INTEGER REFERENCES prompts(id), audio TEXT NOT NULL, seconds REAL NOT NULL,
            status TEXT NOT NULL,            -- 'working', 'ready' or 'failed'
            error TEXT, title TEXT, topics TEXT, follow_ups TEXT, captions TEXT, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS words (
            id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
            story_id INTEGER NOT NULL REFERENCES stories(id), word TEXT NOT NULL,
            line TEXT NOT NULL, line_english TEXT NOT NULL, start REAL NOT NULL, "end" REAL NOT NULL,
            guess TEXT,                      -- what the AI thought it meant, before the elder explained it
            status TEXT NOT NULL,            -- 'found', 'asked', 'explained' or 'dismissed'
            prompt_id INTEGER REFERENCES prompts(id), answer_id INTEGER REFERENCES stories(id),
            meaning TEXT, created TEXT NOT NULL);
    """)
    if "elder_gender" not in [c["name"] for c in con.execute("PRAGMA table_info(families)")]:
        con.execute("ALTER TABLE families ADD COLUMN elder_gender TEXT NOT NULL DEFAULT 'Female'")
    # Anything still in progress when the server stopped can be retried from the app.
    con.execute("UPDATE stories SET status='failed', error='The app restarted while working on this.' "
                "WHERE status='working'")

app = FastAPI(title="Nani", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    # The secret link is in the address, so it must not be passed on to other sites.
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.exception_handler(SarvamError)
def sarvam_failed(request, error):
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.exception_handler(BadAudio)
def bad_audio(request, error):
    return JSONResponse({"detail": str(error)}, status_code=400)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today():
    return datetime.now(INDIA).date().isoformat()


def spend():
    with usage_lock:
        if usage["day"] != today():
            usage.update(day=today(), count=0)
        if usage["count"] >= DAILY_LIMIT:
            raise HTTPException(429, "Nani has reached its limit for today. Please come back tomorrow.")
        usage["count"] += 1


def family_for(token, role=None):
    with db() as con:
        row = con.execute("SELECT * FROM families WHERE elder_token=? OR kid_token=?", (token, token)).fetchone()
    if not row:
        raise HTTPException(404, "This link does not work. Ask your family for a new one.")
    family = dict(row, role="elder" if row["elder_token"] == token else "kid")
    if role and family["role"] != role:
        raise HTTPException(403, "This link cannot do that.")
    return family


def save_audio(data: bytes) -> str:
    name = secrets.token_hex(12) + ".wav"
    (AUDIO / name).write_bytes(data)
    return name


async def uploaded_samples(audio: UploadFile):
    data = await audio.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise BadAudio("That recording is longer than 3 minutes.")
    return data, read_wav(data)


def guide_audio(family, key):
    """The path of a spoken instruction. Each one is made once, then reused."""
    text = GUIDE[family["language"]][key].replace("{kid}", family["kid_name"])
    # Practice chimes are kept apart, so they are not mistaken for real speech once a key is added.
    voice = f"{type(ai).__name__}|{LANGUAGES[family['language']]['voices'][family['voice']]}|{SPEECH}|{text}"
    path = AUDIO / f"guide-{hashlib.sha256(voice.encode()).hexdigest()[:24]}.wav"
    if not path.exists():
        spend()
        data = ai.speak(text, family["language"], family["voice"])
        partial = path.with_suffix(f".{secrets.token_hex(4)}")
        partial.write_bytes(data)
        partial.replace(path)
    return path


def add_prompt(family, kind, english, native=None, story_id=None, day=None):
    native = native or ai.translate(english, family)
    audio = save_audio(ai.speak(native, family["language"], family["voice"]))
    with db() as con:
        return con.execute(
            "INSERT INTO prompts (family_id, kind, day, english, native, audio, story_id, created) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (family["id"], kind, day, english, native, audio, story_id, now())).lastrowid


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
        add_prompt(family, "daily", question["en"], native=question[family["language"]], day=today())


def find_words(story, captions):
    """List the words worth asking about. The story is already saved, so a failure here only means no list."""
    try:
        found = ai.find_words([c["native"] for c in captions], story["language"])
    except Exception as e:
        print(f"Could not look for words in story {story['id']}: {e!r}")
        return
    with db() as con:
        for item in found:
            if con.execute("SELECT 1 FROM words WHERE family_id=? AND word=?",
                           (story["family_id"], item["word"])).fetchone():
                continue
            add_word(con, story, captions[item["line"]], item["word"], item["guess"])


def add_word(con, story, caption, word, guess=None):
    return con.execute(
        "INSERT INTO words (family_id, story_id, word, line, line_english, start, \"end\", guess, status, created) "
        "VALUES (?,?,?,?,?,?,?,?,'found',?)",
        (story["family_id"], story["id"], word, caption["native"], caption["english"],
         caption["start"], caption["end"], guess, now())).lastrowid


def save_meaning(answer, captions):
    """Write down what the elder said a word means. If they did not say, the word can be asked again."""
    with db() as con:
        word = con.execute("SELECT * FROM words WHERE prompt_id=?", (answer["prompt_id"],)).fetchone()
    if not word:
        return
    try:
        meaning = ai.explain(word["word"], word["line"], captions)
    except Exception as e:
        print(f"Could not write the meaning of word {word['id']}: {e!r}")
        meaning = None
    with db() as con:
        con.execute("UPDATE words SET status=?, meaning=?, answer_id=? WHERE id=?",
                    ("explained" if meaning else "found", meaning, answer["id"], word["id"]))


def process(story_id):
    """Turn a saved recording into captions, a title, topics and follow-up questions."""
    with db() as con:
        row = con.execute("""SELECT s.*, f.language, p.english AS question, p.kind AS question_kind FROM stories s
                             JOIN families f ON f.id = s.family_id
                             LEFT JOIN prompts p ON p.id = s.prompt_id WHERE s.id=?""", (story_id,)).fetchone()
    try:
        samples = read_wav((AUDIO / row["audio"]).read_bytes())
        spans = split_on_pauses(samples)

        def listen(english):
            return pieces_pool.map(lambda job: ai.listen(write_wav(samples[slice(*job[1])]), row["language"],
                                                         english, job[0]), enumerate(spans))

        captions = []
        for (a, b), native, english in zip(spans, listen(False), listen(True)):
            if native or english:
                captions += caption_lines(a / 16000, b / 16000, native, english)
        if not captions:
            raise SarvamError("No words could be heard in this recording.")
        try:
            card = ai.describe(row["question"], " ".join(c["english"] for c in captions))
        except Exception as e:  # The story matters more than its title, so carry on without one.
            print(f"Could not describe story {story_id}: {e!r}")
            card = {"title": row["question"] or "A story", "topics": [], "follow_ups": []}
        with db() as con:
            con.execute("UPDATE stories SET status='ready', error=NULL, title=?, topics=?, follow_ups=?, captions=? "
                        "WHERE id=?", (card["title"], json.dumps(card["topics"]), json.dumps(card["follow_ups"]),
                                       json.dumps(captions, ensure_ascii=False), story_id))
        if row["question_kind"] == "word":
            save_meaning(row, captions)
        else:
            find_words(row, captions)
    except Exception as e:
        print(f"Could not process story {story_id}: {e!r}")
        message = str(e) if isinstance(e, SarvamError) else "Something went wrong while writing the captions."
        with db() as con:
            con.execute("UPDATE stories SET status='failed', error=? WHERE id=?", (message, story_id))


# ---- Pages ----

@app.get("/")
@app.get("/k/{token}")
@app.get("/n/{token}")
@app.get("/c/{token}")
def page(token: str = ""):
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


# ---- API ----

@app.get("/api/config")
def config():
    return {"practice": isinstance(ai, Practice),
            "languages": [{"code": c, "name": v["name"], "own_name": v["own_name"]} for c, v in LANGUAGES.items()]}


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
    kid_token = secrets.token_urlsafe(16)
    with db() as con:
        con.execute("INSERT INTO families (elder_name, elder_gender, kid_name, language, voice, elder_token, kid_token, created) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (elder, new.elder_gender, kid, new.language, new.voice, secrets.token_urlsafe(16), kid_token, now()))
    return {"kid_link": f"/k/{kid_token}"}


@app.get("/api/f/{token}")
def state(token: str):
    family = family_for(token)
    shared = {k: family[k] for k in ("role", "elder_name", "kid_name", "language")}
    shared["language_name"] = LANGUAGES[family["language"]]["name"]
    shared["practice"] = isinstance(ai, Practice)

    if family["role"] == "elder":
        problem = None
        try:
            ensure_daily(family)
        except (SarvamError, HTTPException) as e:
            problem = getattr(e, "detail", None) or str(e)
        with db() as con:
            # What the grandchild said comes before today's question.
            prompts = con.execute("SELECT id, kind, native FROM prompts WHERE family_id=? AND done=0 "
                                  "AND (kind!='daily' OR day=?) ORDER BY kind='daily', id",
                                  (family["id"], today())).fetchall()
        lines = {k: v.replace("{kid}", family["kid_name"]) for k, v in GUIDE[family["language"]].items()}
        return shared | {"guide": lines, "prompts": [dict(p) for p in prompts], "problem": problem}

    with db() as con:
        stories = con.execute("""SELECT s.id, s.seconds, s.status, s.error, s.title, s.topics, s.follow_ups,
                                        s.captions, s.created, p.english AS question, p.kind AS question_kind
                                 FROM stories s LEFT JOIN prompts p ON p.id = s.prompt_id
                                 WHERE s.family_id=? ORDER BY s.id DESC""", (family["id"],)).fetchall()
        sent = con.execute("SELECT id, english, native, story_id, done, created FROM prompts "
                           "WHERE family_id=? AND kind='kid' ORDER BY id", (family["id"],)).fetchall()
        words = con.execute("SELECT * FROM words WHERE family_id=? AND status!='dismissed' ORDER BY id DESC",
                            (family["id"],)).fetchall()
    return shared | {
        "elder_link": f"/n/{family['elder_token']}",
        "call_link": f"/c/{family['elder_token']}",
        "stories": [dict(s) | {k: json.loads(s[k] or "[]") for k in ("topics", "follow_ups", "captions")}
                    for s in stories],
        "sent": [dict(m) for m in sent],
        "words": [{k: w[k] for k in w.keys() if k != "family_id"} for w in words],
    }


@app.post("/api/f/{token}/stories")
async def add_story(token: str, audio: UploadFile = File(), prompt_id: int | None = Form(None)):
    family = family_for(token, "elder")
    data, samples = await uploaded_samples(audio)
    spend()
    with db() as con:
        if prompt_id is not None:
            if not con.execute("SELECT 1 FROM prompts WHERE id=? AND family_id=?", (prompt_id, family["id"])).fetchone():
                raise HTTPException(404, "That question no longer exists.")
            con.execute("UPDATE prompts SET done=1 WHERE id=?", (prompt_id,))
        # The recording is on disk before any AI runs, so a failure later never loses it.
        story_id = con.execute(
            "INSERT INTO stories (family_id, prompt_id, audio, seconds, status, created) VALUES (?,?,?,?,'working',?)",
            (family["id"], prompt_id, save_audio(data), round(len(samples) / 16000, 1), now())).lastrowid
    background.submit(process, story_id)
    return {"id": story_id}


@app.post("/api/f/{token}/stories/{story_id}/retry")
def retry(token: str, story_id: int):
    family = family_for(token, "kid")
    spend()
    with db() as con:
        changed = con.execute("UPDATE stories SET status='working', error=NULL "
                              "WHERE id=? AND family_id=? AND status='failed'", (story_id, family["id"])).rowcount
    if not changed:
        raise HTTPException(409, "That story is not waiting for a retry.")
    background.submit(process, story_id)
    return {"ok": True}


@app.post("/api/f/{token}/prompts/{prompt_id}/done")
def finish_prompt(token: str, prompt_id: int):
    family = family_for(token, "elder")
    with db() as con:
        con.execute("UPDATE prompts SET done=1 WHERE id=? AND family_id=?", (prompt_id, family["id"]))
        # A skipped word goes back on the list, so it can be asked another day.
        con.execute("UPDATE words SET status='found' WHERE prompt_id=? AND family_id=? AND status='asked'",
                    (prompt_id, family["id"]))
    return {"ok": True}


@app.post("/api/f/{token}/hear")
async def hear(token: str, audio: UploadFile = File()):
    """Write down what the grandchild said, so they can check it before it is sent."""
    family_for(token, "kid")
    _, samples = await uploaded_samples(audio)
    spend()
    jobs = [pieces_pool.submit(ai.listen, write_wav(samples[a:b]), "en-IN") for a, b in split_on_pauses(samples)]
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
    spend()
    return {"id": add_prompt(family, "kid", text, story_id=message.story_id)}


class NewWord(BaseModel):
    story_id: int
    line: int = Field(ge=0)
    word: str = Field(min_length=1, max_length=60)


@app.post("/api/f/{token}/words")
def new_word(token: str, new: NewWord):
    """A word the family noticed. It may be missing from the captions, because rare words are often misheard."""
    family = family_for(token, "kid")
    if not new.word.strip():
        raise HTTPException(400, "Write the word first.")
    with db() as con:
        story = con.execute("SELECT * FROM stories WHERE id=? AND family_id=?", (new.story_id, family["id"])).fetchone()
        captions = json.loads(story["captions"] or "[]") if story else []
        if new.line >= len(captions):
            raise HTTPException(404, "That line no longer exists.")
        return {"id": add_word(con, story, captions[new.line], new.word.strip())}


class Ask(BaseModel):
    word: str = Field(min_length=1, max_length=60)


@app.post("/api/f/{token}/words/{word_id}/ask")
def ask_word(token: str, word_id: int, ask: Ask):
    """Put the question to the elder, with the spelling the family confirmed."""
    family = family_for(token, "kid")
    word = ask.word.strip()
    if not word:
        raise HTTPException(400, "Write the word first.")
    with db() as con:
        # Claimed first, so two taps cannot ask twice.
        if not con.execute("UPDATE words SET status='asked', word=? WHERE id=? AND family_id=? AND status='found'",
                           (word, word_id, family["id"])).rowcount:
            raise HTTPException(409, "That word is not waiting to be asked.")
    try:
        spend()
        prompt_id = add_prompt(family, "word", WORD_QUESTION["en"].format(word=word),
                               native=WORD_QUESTION[family["language"]].format(word=word))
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
        con.execute("UPDATE words SET status='dismissed' WHERE id=? AND family_id=? AND status='found'",
                    (word_id, family["id"]))
    return {"ok": True}


@app.get("/api/f/{token}/guide/{key}")
def play_guide(token: str, key: str):
    family = family_for(token, "elder")
    if key not in GUIDE[family["language"]]:
        raise HTTPException(404)
    return FileResponse(guide_audio(family, key), media_type="audio/wav")


@app.get("/api/f/{token}/audio/{kind}/{item_id}")
def play(token: str, kind: str, item_id: int):
    family = family_for(token)
    table = {"story": "stories", "prompt": "prompts"}.get(kind)
    if not table:
        raise HTTPException(404)
    with db() as con:
        row = con.execute(f"SELECT audio FROM {table} WHERE id=? AND family_id=?", (item_id, family["id"])).fetchone()
    if not row:
        raise HTTPException(404)
    return FileResponse(AUDIO / row["audio"], media_type="audio/wav")
