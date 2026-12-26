"""The database: its tables, how an older file is brought up to date, and what is read back about a family's words."""
import json
import subprocess
import sys
from collections import defaultdict

import lexicon


def keep_out_of_icloud(folder):
    """A Mac can copy everything on its Desktop to iCloud. With this label on a folder, it leaves out all that is inside."""
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/xattr", "-w", "com.apple.fileprovider.ignore#P", "1", str(folder)])


SCHEMA = """
    CREATE TABLE IF NOT EXISTS families (
        id INTEGER PRIMARY KEY, elder_name TEXT NOT NULL, elder_gender TEXT NOT NULL, kid_name TEXT NOT NULL,
        language TEXT NOT NULL, voice TEXT NOT NULL,
        elder_token TEXT UNIQUE NOT NULL, kid_token TEXT UNIQUE NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS prompts (
        id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
        kind TEXT NOT NULL,              -- 'daily' from the question list, 'kid' from the grandchild, 'word' about a word,
                                         -- 'use' it again, 'spelling', 'form', 'meaning' and 'try' for a yes or no,
                                         -- or 'call' for the grandchild to ask on the phone
        day TEXT,                        -- set for daily questions only
        english TEXT NOT NULL, native TEXT NOT NULL, audio TEXT NOT NULL,
        story_id INTEGER,                -- the story a grandchild is replying to
        done INTEGER NOT NULL DEFAULT 0, -- 1 once answered, 2 while it waits for an earlier question to be answered
        created TEXT NOT NULL,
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

    -- Every way a word may be written that was read aloud to the elder, and their answer.
    CREATE TABLE IF NOT EXISTS spellings (
        id INTEGER PRIMARY KEY, word_id INTEGER NOT NULL REFERENCES words(id), text TEXT NOT NULL,
        kind TEXT NOT NULL,              -- the 'word' itself, or a 'form' it takes in a sentence
        source TEXT NOT NULL,            -- 'heard' in a transcript, 'suggested' by the AI, or 'typed' by the family
        verdict TEXT, verdict_at TEXT,   -- 'yes' or 'no', and only the elder can say it
        created TEXT NOT NULL);
    -- The list sent with each recording. A change makes a new version, so every result can name the list behind it.
    CREATE TABLE IF NOT EXISTS vocabularies (
        id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
        version INTEGER NOT NULL, terms TEXT NOT NULL, created TEXT NOT NULL, UNIQUE (family_id, version));
    -- Every answer from speech recognition, as it came back.
    CREATE TABLE IF NOT EXISTS listens (
        id INTEGER PRIMARY KEY, story_id INTEGER NOT NULL REFERENCES stories(id),
        start REAL NOT NULL, "end" REAL NOT NULL,  -- the part of the recording that was sent
        mode TEXT NOT NULL,              -- 'plain', 'taught' with the family's list, or 'english'
        vocabulary_id INTEGER REFERENCES vocabularies(id),
        model TEXT,                      -- 'practice' marks a sample, never a real result
        transcript TEXT NOT NULL, ms INTEGER NOT NULL, request TEXT, error TEXT, created TEXT NOT NULL);
    -- One row each time a student tries a word: the grandchild by saying it, the AI by listening for it. The AI is only
    -- tried on speech recorded after the word was approved, never on the recordings it was taught from.
    CREATE TABLE IF NOT EXISTS tries (
        id INTEGER PRIMARY KEY, word_id INTEGER NOT NULL REFERENCES words(id),
        student TEXT NOT NULL,           -- 'grandchild' or 'ai'
        audio TEXT, sent_at TEXT,        -- the grandchild's voice, and when it went to the elder
        story_id INTEGER REFERENCES stories(id), start REAL, "end" REAL,  -- where the AI wrote the word, if it did
        plain INTEGER, taught INTEGER,   -- did the AI write the word without the list, and with it? NULL: not tried
        vocabulary_id INTEGER REFERENCES vocabularies(id),
        verdict TEXT,                    -- the elder's 'yes' or 'again', or what a person heard: 'said' or 'not said'
        verdict_by TEXT, verdict_at TEXT, created TEXT NOT NULL);
    -- One row for each connection of a live call. A call can take several of them. See calls.py. This table and the next go
    -- with their family by themselves, because the version of the app before them does not know that they are there.
    CREATE TABLE IF NOT EXISTS calls (
        id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id) ON DELETE CASCADE,
        visitor TEXT,                    -- stands for an internet address, for one day only. See budget.py
        began TEXT NOT NULL,             -- when the call began, which may be on an earlier connection
        opened TEXT NOT NULL, seen TEXT NOT NULL, ended TEXT,  -- this connection: its beginning, last sign of life and end
        until REAL,                      -- the second of the page's sound at which the last sentence that was kept ended
        used INTEGER NOT NULL DEFAULT 0, -- 1: the page has gone over to this connection
        void_after REAL,                 -- what is said after this second counts on the next connection
        asking TEXT);                    -- the old word that she is being asked about
    -- What she says on a call, each sentence with its own sound. It moves into a story, at the latest when the call ends.
    CREATE TABLE IF NOT EXISTS call_lines (
        id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id) ON DELETE CASCADE,
        call_id INTEGER NOT NULL REFERENCES calls(id) ON DELETE CASCADE, audio TEXT NOT NULL, native TEXT NOT NULL, words TEXT NOT NULL,
        english TEXT, found TEXT,        -- its translation, and the old words in it. NULL until that was tried
        about TEXT, question TEXT,       -- the word that she is explaining, and the sound of the question
        until REAL NOT NULL,             -- the second of the page's sound at which it ended
        created TEXT NOT NULL);
"""

# What was asked of Sarvam so far, and the ceiling for it. See budget.py. It says nothing about anybody: a family is only
# a number here, and an internet address a mark that means nothing after a day. So it stays when a family is deleted.
COUNTERS = """
    CREATE TABLE IF NOT EXISTS counters (
        id INTEGER PRIMARY KEY, what TEXT NOT NULL, period TEXT NOT NULL,  -- 'rupees/family 12' on '2026-12-26'
        amount BIGINT NOT NULL, most BIGINT NOT NULL, UNIQUE (what, period));
"""

# Columns that came after a table was first made. Columns are only ever added, so the version of the app before
# them still runs on the same file.
ADDED = {
    "families": {
        "elder_gender": "TEXT NOT NULL DEFAULT 'Female'",
        "sample": "INTEGER NOT NULL DEFAULT 0",  # 1 for a visitor's copy of the sample family
        # When the elder agreed to be recorded, and how: on their own page or on a 'call'. Empty while they don't.
        "consent_at": "TEXT", "consent_how": "TEXT", "consent_asked_at": "TEXT",
        # Who stopped it: the elder on their own 'page', the elder on a 'call', or the 'grandchild'. See consent.py.
        "stopped_at": "TEXT", "stopped_by": "TEXT", "stopped_browser": "TEXT",
        "kid_consent_at": "TEXT",  # when the grandchild agreed to their own voice being recorded
    },
    "stories": {"claimed_at": "TEXT",  # when the work on its captions last began
                "attempts": "INTEGER NOT NULL DEFAULT 0",  # how often it began by itself, because each time costs money
                "upload": "TEXT"},  # the number that the page gave this recording, so that one sent twice is kept once
    "prompts": {
        "about": "INTEGER",  # the word, spelling or try that the question is about
        # Her yes or no to it. On a call, answer_heard is what she said, and the grandchild confirmed that it was her.
        "answer": "TEXT", "answer_how": "TEXT", "answer_heard": "TEXT", "answered_at": "TEXT",  # how: 'button' or 'call'
    },
    "words": {
        "heard_as": "TEXT", "clip_start": "REAL", "clip_end": "REAL",  # what the AI first wrote, and where she says it
        "roman": "TEXT", "meaning_native": "TEXT", "meaning_ok_at": "TEXT",
        "approved_at": "TEXT",  # when the elder said yes to a spelling
        "off_list_at": "TEXT",  # when the family took it off the AI's list
        "question": "TEXT", "asked_at": "TEXT",  # for the phone call, and when the grandchild says they asked it
        "finished_at": "TEXT",  # when the work on that question and the English letters began
    },
}


# Put right at every start. A sample family used to come with an agreement that no visitor had given.
REPAIRS = ["UPDATE families SET consent_at=NULL WHERE sample=1 AND consent_at IS NOT NULL AND consent_how IS NULL"]


def prepare(con):
    con.executescript(SCHEMA + COUNTERS)
    for table, columns in ADDED.items():
        existing = {c["name"] for c in con.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in existing:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    for repair in REPAIRS:
        con.execute(repair)


# ---- The family's words ----

def result(attempt):
    """What one of the AI's tries shows. Nothing counts until a person has listened."""
    return lexicon.outcome(attempt["plain"], attempt["taught"],
                           None if attempt["verdict"] is None else attempt["verdict"] == "said")


def by_word(con, table, family_id, where="1=1"):
    rows = defaultdict(list)
    for row in con.execute(f"SELECT x.* FROM {table} x JOIN words w ON w.id = x.word_id "
                           f"WHERE w.family_id=? AND {where} ORDER BY x.id", (family_id,)):
        rows[row["word_id"]].append(dict(row))
    return rows


def approved_words(con, family_id):
    """What is on the AI's list: each word with the spellings the elder agreed to, and how well the AI knows it alone."""
    spellings = by_word(con, "spellings", family_id, "x.verdict='yes'")
    tries = by_word(con, "tries", family_id, "x.student='ai'")
    asking = {row[0] for row in con.execute("SELECT s.word_id FROM prompts p JOIN spellings s ON s.id = p.about "
                                            "WHERE p.family_id=? AND p.kind='form' AND p.done=0", (family_id,))}
    return [{
        "id": w["id"], "created": w["approved_at"], "held": w["id"] in asking,
        "spellings": [s["text"] for s in sorted(spellings[w["id"]], key=lambda s: s["kind"] == "form")],
        "known": lexicon.known(result(t) for t in tries[w["id"]]),
    } for w in con.execute("SELECT id, approved_at FROM words WHERE family_id=? AND approved_at IS NOT NULL "
                           "AND off_list_at IS NULL AND status!='dismissed' ORDER BY id", (family_id,))]


def current_list(con, family_id, when):
    """The family's list as it stands. A change is saved as a new version. None if there has never been one."""
    terms = lexicon.choose_terms(approved_words(con, family_id))
    last = con.execute("SELECT * FROM vocabularies WHERE family_id=? ORDER BY version DESC", (family_id,)).fetchone()
    if terms == (json.loads(last["terms"]) if last else []):
        return last
    version = last["version"] + 1 if last else 1
    con.execute("INSERT INTO vocabularies (family_id, version, terms, created) VALUES (?,?,?,?)",
                (family_id, version, json.dumps(terms, ensure_ascii=False), when))
    return con.execute("SELECT * FROM vocabularies WHERE family_id=? AND version=?", (family_id, version)).fetchone()


def captions(con, story):
    """A story's captions, without the taught words that the family says were not said there."""
    refused = con.execute("SELECT start, \"end\" FROM tries WHERE story_id=? AND student='ai' AND verdict='not said' "
                          "AND taught=1 AND plain=0 AND start IS NOT NULL", (story["id"],)).fetchall()
    return lexicon.settled(json.loads(story["captions"] or "[]"), refused)


def same_word(con, family_id, spelling, but=None):
    """A word the family already has under any spelling, so one word never becomes two."""
    target = lexicon.key(spelling)
    for row in con.execute("SELECT w.id, w.word, s.text FROM words w LEFT JOIN spellings s ON s.word_id = w.id "
                           "AND s.verdict='yes' WHERE w.family_id=? AND w.id IS NOT ? ORDER BY w.id", (family_id, but)):
        if target in (lexicon.key(row["word"]), lexicon.key(row["text"] or "")):
            return row["id"]
    return None


def read_words(con, family_id):
    """Every word with both students' journeys, worked out from what really happened."""
    spellings, tries = by_word(con, "spellings", family_id), by_word(con, "tries", family_id)
    waiting = {(p["kind"], p["about"]) for p in con.execute(
        "SELECT kind, about FROM prompts WHERE family_id=? AND done=0", (family_id,))}
    # What she said to a question on a call, as it was written down.
    on_call = {(p["kind"], p["about"]): p["answer_heard"] for p in con.execute(
        "SELECT kind, about, answer_heard FROM prompts WHERE family_id=? AND answer_how='call' ORDER BY id", (family_id,))}
    words = []
    for row in con.execute("SELECT * FROM words WHERE family_id=? AND status!='dismissed' ORDER BY id DESC", (family_id,)):
        word = {k: row[k] for k in row.keys() if k != "family_id"}
        ways, said = spellings[row["id"]], [t for t in tries[row["id"]] if t["student"] == "grandchild"]
        listened = [t | {"result": result(t)} for t in tries[row["id"]] if t["student"] == "ai"]
        results = [t["result"] for t in listened]
        yes = [s["text"] for s in ways if s["verdict"] == "yes"]
        words.append(word | {
            "question": json.loads(row["question"] or "null"),
            # An explained word still needs the elder's yes to a spelling before anyone learns it.
            "stage": "approved" if row["approved_at"] else row["status"] if row["status"] != "explained"
            else "checking" if any(("spelling", s["id"]) in waiting for s in ways) else "spell",
            # What the AI made of it in the recording it was taught from. This is never counted as a test.
            "first_right": lexicon.heard(yes, row["heard_as"] or row["line"]) if yes else None,
            "checking_meaning": ("meaning", row["id"]) in waiting, "asked_to_use": ("use", row["id"]) in waiting,
            "spellings": [{k: s[k] for k in ("id", "text", "kind", "source", "verdict", "verdict_at")} | {
                "on_call": on_call.get(("spelling" if s["kind"] == "word" else "form", s["id"]))} for s in ways],
            "meaning_on_call": on_call.get(("meaning", row["id"])),
            "grandchild": {"state": lexicon.grandchild_state(said),
                           "tries": [{k: t[k] for k in ("id", "sent_at", "verdict", "verdict_at", "created")} for t in said]},
            "ai": {"state": lexicon.ai_state(results), "known": lexicon.known(results),
                   "held": any(("form", s["id"]) in waiting for s in ways), "tries": [
                {k: t[k] for k in ("id", "story_id", "start", "end", "plain", "taught", "verdict", "result", "created")}
                for t in listened]},
        })
    return words


# ---- Deleting. Each of these returns the audio files to remove once the database has forgotten them ----

def delete_prompts(con, where, *values):
    rows = con.execute(f"SELECT id, audio FROM prompts WHERE {where}", values).fetchall()
    for row in rows:
        con.execute("UPDATE stories SET prompt_id=NULL WHERE prompt_id=?", (row["id"],))
        con.execute("UPDATE words SET prompt_id=NULL WHERE prompt_id=?", (row["id"],))
        con.execute("DELETE FROM prompts WHERE id=?", (row["id"],))
    return [row["audio"] for row in rows]


def delete_word(con, word):
    """Everything made for a word. The recordings it came from stay in the archive."""
    spellings = con.execute("SELECT * FROM spellings WHERE word_id=?", (word["id"],)).fetchall()
    tries = con.execute("SELECT * FROM tries WHERE word_id=?", (word["id"],)).fetchall()
    files = [t["audio"] for t in tries if t["audio"]]
    family = "family_id=? AND "
    files += delete_prompts(con, family + "(kind IN ('word','use','meaning','call') AND about=? OR id IS ?)",
                            word["family_id"], word["id"], word["prompt_id"])
    files += delete_prompts(con, family + "kind IN ('spelling','form') AND about IN "
                            "(SELECT id FROM spellings WHERE word_id=?)", word["family_id"], word["id"])
    files += delete_prompts(con, family + "kind='try' AND about IN (SELECT id FROM tries WHERE word_id=?)",
                            word["family_id"], word["id"])
    for table in ("spellings", "tries"):
        con.execute(f"DELETE FROM {table} WHERE word_id=?", (word["id"],))
    con.execute("DELETE FROM words WHERE id=?", (word["id"],))
    gone = {lexicon.key(s["text"]) for s in spellings}
    for old in con.execute("SELECT id, terms FROM vocabularies WHERE family_id=?", (word["family_id"],)).fetchall():
        terms = [t for t in json.loads(old["terms"]) if lexicon.key(t) not in gone]
        con.execute("UPDATE vocabularies SET terms=? WHERE id=?", (json.dumps(terms, ensure_ascii=False), old["id"]))
    return files


def delete_story(con, story):
    """A recording and everything made from it, including the words it taught or explained."""
    files = [story["audio"]]
    for word in con.execute("SELECT * FROM words WHERE story_id=? OR answer_id=?", (story["id"], story["id"])).fetchall():
        files += delete_word(con, word)
    files += delete_prompts(con, "story_id=?", story["id"])
    for table in ("tries", "listens"):
        con.execute(f"DELETE FROM {table} WHERE story_id=?", (story["id"],))
    con.execute("DELETE FROM stories WHERE id=?", (story["id"],))
    return files


def delete_family(con, family_id):
    files = [r["audio"] for table in ("stories", "prompts", "call_lines") for r in con.execute(
        f"SELECT audio FROM {table} WHERE family_id=?", (family_id,))]
    files += [t["audio"] for rows in by_word(con, "tries", family_id).values() for t in rows if t["audio"]]
    for table in ("spellings", "tries"):
        con.execute(f"DELETE FROM {table} WHERE word_id IN (SELECT id FROM words WHERE family_id=?)", (family_id,))
    con.execute("DELETE FROM listens WHERE story_id IN (SELECT id FROM stories WHERE family_id=?)", (family_id,))
    for table in ("words", "stories", "prompts", "vocabularies", "call_lines", "calls"):
        con.execute(f"DELETE FROM {table} WHERE family_id=?", (family_id,))
    con.execute("DELETE FROM families WHERE id=?", (family_id,))
    return files
