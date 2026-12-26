"""What a live call leaves in the database while it goes on, so that its connection can break at any moment.

On Vercel a connection lasts five minutes at most, and the next one may reach another server, which knows only what is
written here. So each of her sentences is kept as soon as it is written down, together with its own sound. It becomes part
of a story when she has finished explaining something, or when the call ends. If a server dies before that, the next one
that looks does it instead: the next connection's, or the one that shows the grandchild's page.
"""
import array
import json
from contextlib import suppress
from datetime import datetime, timedelta

from fastapi import HTTPException

import budget
import lexicon
from audio import RATE, BadAudio, read_wav, write_wav
from questions import WORD_QUESTION

AT_ONCE, AT_ONCE_FROM_ONE_PLACE = 5, 2  # families on a live call at the same time
CALL_MINUTES = 20
SAME_CALL = 60  # seconds. A connection that begins within this time after another one goes on with the same call
DEAD_AFTER = 15  # seconds without a sign of life
STORY = 125  # seconds, the longest recording that is kept as one story
TOO_LONG = f"This call was translated for {CALL_MINUTES} minutes, and that is the limit. In a minute you can start again."


class TakenAlready(Exception):
    """Another server has made a story of the same sentences, or they were deleted."""


class SaidAgain(Exception):
    """The next connection has heard the same sentence, and there it counts."""


class Elsewhere(HTTPException):
    """Another connection has taken over. What this one heard after second void_after of its sound counts there."""

    def __init__(self, void_after):
        super().__init__(409, "The call goes on in another window.")
        self.void_after = float("inf") if void_after is None else void_after


def before(now, seconds):
    return (datetime.fromisoformat(now) - timedelta(seconds=seconds)).isoformat(timespec="seconds")


def begin(nani, family):
    """A new connection. Gives back its number, how many seconds the call has lasted, what she was being asked, and for
    each earlier connection of the same call up to which second of its sound everything she said is kept."""
    now, place = nani.now(), budget.visitor.get()
    with nani.db() as con:
        con.execute("BEGIN IMMEDIATE")  # of two that begin at the same moment, the second one sees the first
        con.execute("DELETE FROM calls WHERE family_id=? AND seen<? AND id NOT IN (SELECT call_id FROM call_lines)", (family["id"], before(now, 86400)))
        last = con.execute("SELECT * FROM calls WHERE family_id=? ORDER BY id DESC LIMIT 1", (family["id"],)).fetchone()
        goes_on = bool(last) and last["seen"] >= before(now, SAME_CALL)
        if not goes_on:
            others = {r["family_id"]: r["visitor"] for r in con.execute(
                "SELECT family_id, visitor FROM calls WHERE ended IS NULL AND seen>=? AND family_id!=?", (before(now, DEAD_AFTER), family["id"]))}
            if len(others) >= AT_ONCE or place and list(others.values()).count(place) >= AT_ONCE_FROM_ONE_PLACE:
                raise HTTPException(429, "Other families are on a live call right now. Try again in a few minutes.")
        began = last["began"] if goes_on else now
        lasted = (datetime.fromisoformat(now) - datetime.fromisoformat(began)).total_seconds()
        if lasted >= CALL_MINUTES * 60:
            raise HTTPException(429, TOO_LONG)
        asking = last["asking"] if goes_on else None
        kept = {r["id"]: r["until"] for r in con.execute(
            "SELECT id, until FROM calls WHERE family_id=? AND began=? AND until IS NOT NULL", (family["id"], began))} if goes_on else {}
        number = con.execute("INSERT INTO calls (family_id, visitor, began, opened, seen, asking) VALUES (?,?,?,?,?,?)",
                             (family["id"], place, began, now, now, asking)).lastrowid
    return number, lasted, json.loads(asking) if asking else None, kept


def leave_to_the_next(con, family, number, after):
    """What connection number heard after that second of its sound counts on the next one. Gives back the sounds to remove."""
    con.execute("UPDATE calls SET void_after=? WHERE id=? AND family_id=?", (after, number, family["id"]))
    rows = con.execute("SELECT id, audio FROM call_lines WHERE call_id=? AND family_id=? AND until>?", (number, family["id"], after)).fetchall()
    for row in rows:
        con.execute("DELETE FROM call_lines WHERE id=?", (row["id"],))
    return [row["audio"] for row in rows]


def take_over(nani, family, number, follows=None, after=None):
    """The page uses this connection now, so any older one of the family ends itself.

    follows is the one before, and after a second of its sound. All that came later, the page says again on this one, so
    that no sentence is cut in two. The old one may still hear some of that, even if its line was lost: when a hanging
    line recovers, everything that was stuck in it arrives. So what it hears after that second does not count.
    """
    files = []
    with nani.db() as con:
        con.execute("BEGIN IMMEDIATE")  # a sentence that is being kept comes either before this or after it
        con.execute("UPDATE calls SET ended=? WHERE family_id=? AND id<? AND ended IS NULL", (nani.now(), family["id"], number))
        con.execute("UPDATE calls SET used=1 WHERE id=?", (number,))
        if type(follows) is int and 0 < follows < number and type(after) in (int, float):
            files = leave_to_the_next(con, family, follows, after)
    nani.remove_audio(files)


def hand_over(nani, family, number, after):
    """The same from the other side: the page has told this connection as well from where on the next one counts, and
    nobody knows which of the two hears it first."""
    with nani.db() as con:
        con.execute("BEGIN IMMEDIATE")
        files = leave_to_the_next(con, family, number, after)
    nani.remove_audio(files)


def alive(nani, family, number):
    """A sign of life. Raises if the call may not go on."""
    with nani.db() as con:
        nani.consent.check(con, family["id"], "elder", "kid")
        con.execute("UPDATE calls SET seen=? WHERE id=?", (nani.now(), number))
        call = con.execute("SELECT ended, void_after FROM calls WHERE id=?", (number,)).fetchone()
    if call["ended"]:
        raise Elsewhere(call["void_after"])


def end(nani, number):
    with nani.db() as con:
        con.execute("UPDATE calls SET ended=coalesce(ended, ?), seen=? WHERE id=?", (nani.now(), nani.now(), number))


def note_question(nani, number, asking):
    """What she is being asked, so that a new connection still knows what she is talking about."""
    with nani.db() as con:
        con.execute("UPDATE calls SET asking=? WHERE id=?", (asking and json.dumps(asking, ensure_ascii=False), number))


def drop_questions(nani, names):
    """The sounds of questions that she did not answer. The others belong to a prompt, or may still be answered on the
    next connection."""
    with nani.db() as con:
        names = [n for n in names if not con.execute("SELECT 1 FROM prompts WHERE audio=?", (n,)).fetchone()
                 and not con.execute("SELECT 1 FROM call_lines WHERE question=?", (n,)).fetchone()
                 and not con.execute("SELECT 1 FROM calls WHERE ended IS NULL AND asking LIKE ?", (f'%"{n}"%',)).fetchone()]
    nani.remove_audio(names)


# ---- Her sentences ----

def keep(nani, family, number, native, words, sound, until, asked=None):
    """Keep a sentence. The times of its words are those in its own sound. asked is the question that it answers, and until
    the second of the page's sound at which it ended, so that the page does not say it again to the next connection."""
    sound = sound[:STORY * RATE]  # nobody talks this long without a pause, but a television does
    with nani.recording(family, write_wav(sound), "elder") as (con, name):
        void_after = con.execute("SELECT void_after FROM calls WHERE id=?", (number,)).fetchone()["void_after"]
        if void_after is not None and until > void_after:
            raise SaidAgain
        con.execute("UPDATE calls SET until=? WHERE id=?", (until, number))
        return con.execute("INSERT INTO call_lines (family_id, call_id, audio, native, words, about, question, until, created) VALUES (?,?,?,?,?,?,?,?,?)",
                           (family["id"], number, name, native, json.dumps(words, ensure_ascii=False), asked and asked["word"],
                            asked and asked["question"], until, nani.now())).lastrowid


def understood(nani, line_id, native, words, english, found):
    """What the sentence means, and the old words in it with the AI's guesses. english is empty if that failed."""
    with nani.db() as con:
        con.execute("UPDATE call_lines SET native=?, words=?, english=?, found=? WHERE id=?",
                    (native, json.dumps(words, ensure_ascii=False), english, json.dumps(found, ensure_ascii=False), line_id))


def forget(nani, line_id):
    """It was not her. Gives back whether that came in time, before the sentence was part of a story."""
    with nani.db() as con:
        row = con.execute("SELECT audio FROM call_lines WHERE id=?", (line_id,)).fetchone()
        con.execute("DELETE FROM call_lines WHERE id=?", (line_id,))
    if row:
        nani.remove_audio([row["audio"]])
    return bool(row)


def forget_all(con, family_id):
    """She stopped the recording, so what is not saved yet is not kept. Gives back the sounds to remove."""
    files = [name for row in con.execute("SELECT audio, question FROM call_lines WHERE family_id=?", (family_id,)) for name in row if name]
    con.execute("DELETE FROM call_lines WHERE family_id=?", (family_id,))
    return files


# ---- Making stories of them ----

def to_stories(nani, family, number=None, everything=True, sure=False):
    """Make stories of what she said on connection number, and on any that broke. Gives back their numbers.

    Each story is saved in one step with taking its sentences away, so none is used twice, whoever else is at it. Without
    everything, those of this connection that are still being translated wait for the next time. And while the page is just
    opening another connection, all of them wait, because some may count there and not here, see take_over. Those of this
    connection need not, if the page has said where it ends, so that we are sure.
    """
    dead = before(nani.now(), DEAD_AFTER)
    with nani.db() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT l.* FROM call_lines l JOIN calls c ON c.id = l.call_id WHERE l.family_id=? AND (l.call_id=? OR (l.call_id=? OR c.seen<?) AND NOT EXISTS "
            "(SELECT 1 FROM calls n WHERE n.family_id=c.family_id AND n.id>c.id AND n.used=0 AND n.ended IS NULL AND n.seen>=?)) ORDER BY l.id",
            (family["id"], number if sure else None, number, dead, dead))]
    rows = [r for r in rows if everything or r["call_id"] != number or r["english"] is not None]
    stories = []
    # First what she told, because a word that she explained afterwards has to be there by then.
    for question in dict.fromkeys([None, *(r["question"] for r in rows)]):
        for sound, lines in recordings(nani, [r for r in rows if r["question"] == question]):
            if sum(line["end"] - line["start"] for line in lines) < 1:  # a cough is not a story
                for line in lines:
                    forget(nani, line["id"])
                continue
            with suppress(TakenAlready):
                stories.append(to_story(nani, family, sound, lines))
                nani.remove_audio([line["audio"] for line in lines])
    for story in stories:
        nani.later(nani.work_on, story)
    return stories


def recordings(nani, rows):
    """Her sentences one after another, as recordings of about two minutes, with the new times of their words."""
    sound, lines = array.array("h"), []
    for row in rows:
        try:
            piece = read_wav(nani.kept.read(row["audio"]) or b"")
        except BadAudio:
            piece = array.array("h")  # deleted meanwhile, or too short to be anything
        if lines and len(sound) + len(piece) > STORY * RATE:
            yield sound, lines
            sound, lines = array.array("h"), []
        at = len(sound) / RATE
        words = [w | {k: None if w[k] is None else round(w[k] + at, 2) for k in ("start", "end")} for w in json.loads(row["words"])]
        lines.append(row | {"start": at, "end": at + len(piece) / RATE, "words": words, "english": row["english"] or ""})
        sound += piece + array.array("h", bytes(RATE // 2 * 2))
    if lines:
        yield sound, lines


def to_story(nani, family, sound, lines):
    with nani.recording(family, write_wav(sound), "elder") as (con, name):
        if con.execute(f"DELETE FROM call_lines WHERE id IN ({','.join('?' * len(lines))})", [line["id"] for line in lines]).rowcount < len(lines):
            raise TakenAlready
        prompt_id = explained(nani, con, family, lines[0])
        story_id = con.execute("INSERT INTO stories (family_id, prompt_id, audio, seconds, status, created) VALUES (?,?,?,?,'working',?)",
                               (family["id"], prompt_id, name, round(len(sound) / RATE, 1), nani.now())).lastrowid
        for line in lines:
            for item in json.loads(line["found"] or "[]"):
                if not nani.store.same_word(con, family["id"], item["word"]):
                    at = lexicon.find(item["word"], [w["text"] for w in line["words"]])
                    nani.add_word(con, {"id": story_id, "family_id": family["id"]}, line, item["word"], item["guess"], at)
    return story_id


def explained(nani, con, family, line):
    """If she was asked about an old word, her first answer is kept as its explanation. What came later is only a story."""
    word_id = line["question"] and nani.store.same_word(con, family["id"], line["about"])
    if not word_id or con.execute("SELECT status FROM words WHERE id=?", (word_id,)).fetchone()["status"] != "found":
        return None
    prompt_id = con.execute("INSERT INTO prompts (family_id, kind, english, native, audio, about, done, created) VALUES (?,'word',?,?,?,?,1,?)",
                            (family["id"], WORD_QUESTION["en"].format(word=line["about"]), WORD_QUESTION[family["language"]].format(word=line["about"]),
                             line["question"], word_id, nani.now())).lastrowid
    con.execute("UPDATE words SET status='asked', prompt_id=? WHERE id=?", (prompt_id, word_id))
    return prompt_id
