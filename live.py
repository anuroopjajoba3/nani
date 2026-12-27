"""A phone call with live translation. The elder is on an ordinary phone, on speaker, beside the grandchild's laptop.

The page sends what its microphone hears. Sarvam writes it down while they talk. What the elder says is shown in
English, what the grandchild says is spoken aloud in the elder's language, and an old word can be asked about at once.
Only the elder's own sentences are kept, as a story. The grandchild's voice is never saved.

Both of them are heard by one microphone, and nothing here tries to recognise a voice. So they take turns, and the page
says whose turn it is. The language only decides which way to translate. If somebody seems to have spoken out of turn,
the grandchild is asked who it was.

A connection can break at any moment, and on Vercel it lasts five minutes at most. So everything she says is kept sentence
by sentence, see calls.py, and the page opens another connection and goes on.
"""
import array
import asyncio
import base64
import json
import re
import time
from contextlib import suppress

from anyio import CancelScope
from fastapi import HTTPException, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool as thread

import calls
import lexicon
from answers import yes_or_no
from audio import RATE, write_wav
from budget import OverBudget
from questions import WORD_QUESTION
from sarvam import BROKE, SarvamError
from storage import NoDatabase

# All in seconds. Vercel cuts a connection off after 300, so the page moves to a new one before that: from the first of
# these on as soon as there is a pause, and at the second one in any case. If it does not, this one ends by itself.
MOVE_AFTER, CLOSE_AFTER = (200, 255), 285
GONE_AFTER = 15  # the page sends sound all the time, silence too, so without any it is gone
LAST_WORDS, LAST_WORK = 8, 20  # at the end: until the last sentence is written down, and then until all is translated
QUIET_TOO_LONG = 180  # listening costs money, and somebody may have forgotten the page
WARN_BEFORE = 120  # the end of a call that has lasted as long as it may
MOST_AUDIO = 310 * RATE * 2  # bytes
PART = 60_000  # characters of a recording in one message, because Vercel does not say how long a message may be
SCRIPTS = {"te-IN": "\u0c00\u0c7f", "hi-IN": "\u0900\u097f", "ta-IN": "\u0b80\u0bff", "bn-IN": "\u0980\u09ff"}  # first, last
PAUSE = 0.8  # seconds of silence between two turns. Sarvam ends a sentence after 0.7, so it never runs into the next turn
LOOK_EVERY = 2  # seconds between two looks at whether the call may go on
ANSWER_WITHIN = 30  # seconds after a question was played. What she says later is about something else
AIR = 0.2, 0.25  # seconds that are kept before and after each of her sentences
LATIN = re.compile("[A-Za-z]")
INDIAN = re.compile("[\u0900-\u0d7f]")


def moved(words, by):
    """The same words, that many seconds later. Now and then Sarvam can't say when a word was said."""
    return [w | {k: None if w[k] is None else round(w[k] + by, 2) for k in ("start", "end")} for w in words]


def order_from(text):
    """What the page asks for. Anything else is ignored, so a broken message cannot end a call."""
    try:
        order = json.loads(text)
    except ValueError:
        return {}
    return order if isinstance(order, dict) else {}


def reason(error):
    """Why a connection ended, in words for the page, and whether the page may try again by itself."""
    known = isinstance(error, (HTTPException, SarvamError, NoDatabase))
    if not known:
        print(f"Live call: {error!r}")
    for_good = isinstance(error, (HTTPException, OverBudget, NoDatabase)) or getattr(error, "status", None) in (400, 401, 402, 403, 422)
    return {"type": "stopped", "text": getattr(error, "detail", None) or (str(error) if known else "The connection was lost."),
            "who": getattr(error, "who", None), "again": not for_good}


class LiveCall:
    def __init__(self, nani, family, page):
        self.nani, self.family, self.page = nani, family, page
        self.language = family["language"]
        self.number = None  # of this connection, see calls.py
        self.sound = bytearray()  # everything heard on this connection, dropped when it ends
        self.words, self.jobs = {}, set()  # words: the old ones that came up, by their key
        self.turns = [(0.0, "kid")]  # from which second on it was whose turn. The grandchild begins
        self.heard = {}  # every finished sentence by its number, so the grandchild can still say who said it
        self.until = 0.0  # the second at which the last finished sentence ended
        self.void_after = float("inf")  # the second after which everything counts on the next connection
        self.talking, self.last_said = False, time.monotonic()
        self.questions, self.recorded = 0, []  # recorded: the sounds of questions about words
        self.asking = self.checking = None  # the word, or the yes or no question, that she is being asked
        self.answer = None  # her yes or no, until the grandchild confirms that it was hers
        self.open = True
        self.saving, self.speaking = asyncio.Lock(), asyncio.Lock()
        self.over, self.hung_up = asyncio.Event(), False
        self.stopped = None  # why the call may not go on: somebody no longer agrees, for example, or the limit is reached

    async def send(self, kind, **data):
        if self.open:
            try:
                await self.page.send_text(json.dumps({"type": kind, **data}, ensure_ascii=False))
            except (RuntimeError, WebSocketDisconnect):
                self.open = False

    def job(self, work):
        """Do something beside the conversation, so nobody waits for it before they are heard."""
        async def careful():
            try:
                await work
            except (SarvamError, HTTPException) as e:
                if isinstance(e, OverBudget) or getattr(e, "status", None) in (401, 402, 403) or getattr(e, "status_code", None) in (403, 404, 507):
                    self.stop(e)  # it would be the same with every other sentence
                else:
                    await self.send("problem", text=getattr(e, "detail", None) or str(e))
            except Exception as e:
                print(f"Live call: {e!r}")
                await self.send("problem", text="Something went wrong with that sentence.")
        task = asyncio.create_task(careful())
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)

    def stop(self, why):
        self.stopped = self.stopped or why
        self.over.set()

    def look_up(self):
        with self.nani.db() as con:
            words = self.nani.store.approved_words(con, self.family["id"])
            meanings = {r["id"]: r["meaning"] for r in con.execute(
                "SELECT id, meaning FROM words WHERE family_id=? AND approved_at IS NOT NULL", (self.family["id"],))}
        self.known = [(w["spellings"], meanings[w["id"]]) for w in words]
        return lexicon.choose_terms(words)

    async def run(self):
        self.number, self.lasted, asking, kept = await thread(calls.begin, self.nani, self.family)
        self.started = time.monotonic()
        if asking:  # the last connection broke while she was being asked about a word
            self.asking = asking | {"since": 0 if asking["played"] else None}
        try:
            async with self.nani.ai.live(self.language, await thread(self.look_up)) as ear:
                await self.send("ready", call=self.number, kept=kept)
                await self.send_checks()
                await self.talk(ear)
        finally:
            with CancelScope(shield=True):
                await thread(calls.end, self.nani, self.number)
        if self.stopped:
            raise self.stopped
        if self.hung_up:  # otherwise the page goes on with a new connection
            await self.send("ended")

    async def talk(self, ear):
        written, watching = asyncio.create_task(self.write_down(ear)), asyncio.create_task(self.watch())
        try:
            await self.listen(ear, written)
        except SarvamError as e:
            self.stop(e)
        except WebSocketDisconnect:
            self.open = False
        except asyncio.CancelledError:  # a server may cancel everything the moment the page is gone, or when it is shut down
            self.open = False
            raise
        finally:
            with CancelScope(shield=True):
                await self.finish(ear, written)
                watching.cancel()

    async def finish(self, ear, written):
        """Hear the last sentence out, and save what she said."""
        with suppress(Exception):
            await self.look()  # she may have stopped the recording in this very moment
        refused = isinstance(self.stopped, HTTPException) and self.stopped.status_code in (403, 404)
        # If the page is gone, it says the unfinished sentence again on its next connection.
        if self.open and not refused and not written.done():
            try:
                await ear.end()
                await asyncio.wait([written], timeout=LAST_WORDS)
            except SarvamError as e:
                print(f"Live call: {e}")
        written.cancel()
        if refused:  # what is already at Sarvam cannot be called back, but nothing more is sent
            for job in self.jobs:
                job.cancel()
        ends = time.monotonic() + LAST_WORK
        while self.jobs and time.monotonic() < ends:
            await asyncio.wait(set(self.jobs), timeout=ends - time.monotonic())
        try:
            if self.hung_up and self.void_after < float("inf"):
                await thread(calls.hand_over, self.nani, self.family, self.number, self.void_after)
            await self.save(everything=True)
            if self.hung_up:
                await thread(calls.note_question, self.nani, self.number, None)
            await thread(calls.drop_questions, self.nani, self.recorded)
        except Exception as e:  # it is still in the database, and is saved when somebody looks at the stories
            print(f"Live call: could not save yet: {e!r}")

    async def look(self):
        """A sign of life, and whether the call may go on."""
        try:
            await thread(calls.alive, self.nani, self.family, self.number)
        except HTTPException as e:
            if isinstance(e, calls.Elsewhere):  # the page says so too, but this may come first
                self.void_after = min(self.void_after, e.void_after)
            self.stop(e)

    async def watch(self):
        """Every two seconds: a sign of life, whether the call may go on, and whether it is time for a new connection."""
        missed, told, warned = 0, False, False
        while True:  # also while everything is being saved at the end, so that nobody takes this call for dead
            await asyncio.sleep(LOOK_EVERY)
            try:
                await self.look()
                missed = 0
            except Exception as e:
                print(f"Live call: the database did not answer: {e!r}")
                missed += 1
                if missed == 5:  # so nobody knows any more whether both of them still agree
                    self.stop(SarvamError("The connection to the database was lost."))
            if self.over.is_set():
                continue
            # The page's own sign of life. A line can go dead without a word, and then the page has to notice by itself.
            await self.send("alive", heard=self.on_page(self.seconds))
            age, left = time.monotonic() - self.started, calls.CALL_MINUTES * 60 - self.lasted - time.monotonic() + self.started
            if left <= 0:
                self.stop(HTTPException(429, calls.TOO_LONG))
            if time.monotonic() - self.last_said > QUIET_TOO_LONG:
                self.stop(HTTPException(408, f"Nobody said anything for {QUIET_TOO_LONG // 60} minutes, so the translation was switched off."))
            if left <= WARN_BEFORE and not warned:
                warned, minutes = True, max(1, round(left / 60))
                await self.send("problem", text=f"The translation ends in {minutes} minute{'s' * (minutes > 1)}, because it lasts {calls.CALL_MINUTES} minutes at most.")
            in_between = not (self.talking or self.jobs or self.asking or self.checking or self.answer)
            if not told and (age > MOVE_AFTER[1] or age > MOVE_AFTER[0] and in_between):
                told = True
                await self.send("next")
            if age > CLOSE_AFTER:
                self.over.set()

    async def listen(self, ear, written):
        """Pass on the microphone, and do what is pressed on the page, until the call ends."""
        over, mine = asyncio.create_task(self.over.wait()), False
        try:
            while True:
                message = asyncio.create_task(self.page.receive())
                done, _ = await asyncio.wait({message, written, over}, timeout=GONE_AFTER, return_when=asyncio.FIRST_COMPLETED)
                if self.over.is_set() or message not in done:
                    message.cancel()
                    break
                message = message.result()
                if message["type"] == "websocket.disconnect":
                    raise WebSocketDisconnect()
                text = message.get("text")
                order = order_from(text) if text else {}
                if not mine:  # the page has really gone over to this connection, so an older one can end
                    mine = True
                    await thread(calls.take_over, self.nani, self.family, self.number, order.get("follows"), order.get("after"))
                if data := message.get("bytes"):
                    if len(self.sound) + len(data) > MOST_AUDIO:
                        return
                    self.sound += data
                    await ear.send(data)
                elif "end" in order:
                    self.hung_up = True
                    if type(order.get("after")) in (int, float):
                        self.void_after = order["after"]
                    return
                elif order.get("turn") in ("kid", "elder"):
                    await self.take_turn(ear, order["turn"], order.get("played"))
                elif "ask" in order:
                    self.job(self.ask(str(order["ask"])))
                elif "check" in order:
                    self.job(self.check(order["check"]))
                elif "confirm" in order:
                    self.job(self.confirm(order["confirm"], order.get("yes"), order.get("hers") is True))
                elif "whose" in order:
                    self.job(self.belongs_to(order["whose"], order.get("who")))
                elif "answered" in order:
                    self.job(self.save())
                elif "checks" in order:
                    self.job(self.send_checks())
        finally:
            over.cancel()
        if self.over.is_set():
            return
        if written.done():
            raise written.exception() or SarvamError(BROKE)
        raise WebSocketDisconnect()  # not a sound for a while, so the page is gone

    # ---- Whose turn it is ----

    @property
    def seconds(self):
        return len(self.sound) / RATE / 2

    async def take_turn(self, ear, who, played=None):
        """played is the number of a question that she has just heard to the end. Only what she says from now on answers it."""
        if who != self.turns[-1][1]:
            pause = bytes(int(PAUSE * RATE) * 2)
            self.turns.append((self.seconds + PAUSE / 2, who))
            self.sound += pause
            await ear.pause(pause)
        if who == "kid":  # the grandchild goes on talking, so what she says next may answer them and not the question
            self.checking = None
        for question in (self.asking, self.checking):
            if question and question["number"] == played and question["since"] is None:
                question["since"] = self.seconds
                if question is self.asking:
                    self.job(self.note_question())
        await ear.turn(who, asked=self.checking is not None)

    def whose(self, line):
        """Whose turn it was while a sentence was said. None if it began in one turn and went on in the next."""
        times = [w[k] for w in line["words"] for k in ("start", "end") if w[k] is not None] or [line["start"], line["end"]]
        first, last = min(times), max(times)
        slack = min(0.3, (last - first) / 2)  # speech recognition is not exact about when a word begins and ends
        ends = [at for at, _ in self.turns[1:]] + [float("inf")]
        turns = {who for (at, who), end in zip(self.turns, ends) if at <= last - slack and end > first + slack}
        return turns.pop() if len(turns) == 1 else None

    def answers(self, question, line):
        """Whether a sentence may be her answer: it was her turn, and she had heard the whole question."""
        return bool(question and question["since"] is not None and line["who"] == "elder" and line["start"] > question["since"] - 0.3)

    def on_page(self, at):
        """The same moment in the page's own sound, which is without the pauses that were put in here."""
        return round(at - PAUSE * sum(since < at for since, _ in self.turns[1:]), 2)

    async def write_down(self, ear):
        async for said in ear:
            text = said["text"].strip()
            self.talking = bool(text) and not said["final"]
            if not text:
                continue
            self.last_said = time.monotonic()
            if self.talking:  # Sarvam knows the language only once the sentence is finished
                await self.send("partial", text=text)
                continue
            start, end = (other if at is None else at for at, other in ((said["start"], self.until), (said["end"], self.seconds)))
            line = {"id": len(self.heard) + 1, "native": text, "start": start, "end": end, "words": said["words"]}
            self.until = end
            if self.on_page(end) > self.void_after:
                continue
            line["who"] = self.whose(line)
            line["check"] = self.checking if self.answers(self.checking, line) else None
            fits = {"kid": LATIN, "elder": INDIAN}.get(line["who"])
            if fits and not fits.search(text) and not line["check"]:
                line["who"] = None  # English in her turn, or her language in the grandchild's. The page asks who it was
            self.heard[line["id"]] = line
            if line["check"]:
                self.checking = None  # only the first thing that she says can answer it
            elif line["who"] == "elder":
                await self.take_back(line)
            await self.send("line", id=line["id"], who=line["who"], text=text, until=self.on_page(end))
            self.go_on(line)

    def go_on(self, line):
        if line["who"] == "kid":
            self.job(self.from_kid(line))
        elif line["who"] == "elder":
            self.job(self.from_elder(line))

    async def belongs_to(self, number, who):
        """The grandchild says who it was. What was not hers is not kept, and it answers nothing."""
        line = self.heard.get(number) if isinstance(number, int) else None
        if not line or who not in ("kid", "elder") or line["who"] == who:
            return
        if line["who"] == "elder":
            if self.answer and self.answer["line"] == line["id"]:
                await self.drop_answer("whose")
            if line.get("row") and not await thread(calls.forget, self.nani, line["row"]):
                return await self.send("problem", text="That part is already saved in the stories. You can delete it there.")
            self.words = {k: w for k, w in self.words.items() if w["line"] is not line}
        line |= {"who": who, "check": None}  # it never answers a question once there was doubt about who said it
        await self.send("line", id=line["id"], who=who, text=line["native"])
        self.go_on(line)

    async def from_kid(self, line):
        if self.asking and self.asking.get("explained"):  # and now the talk goes on
            self.job(self.save())
        if not LATIN.search(line["native"]):
            return  # said in her language, and she heard it on the phone
        try:
            native = await thread(self.nani.ai.translate, line["native"], self.family,
                                  [s[0] for s, _ in self.known] + [w["word"] for w in self.words.values()])
            await self.send("translated", id=line["id"], text=native)
            sound = await thread(self.nani.ai.speak, native, self.language, self.family["voice"])
        except SarvamError:
            await self.send("untranslated", id=line["id"])  # and she did not hear it
            raise
        await self.say(line["id"], sound)

    def in_her_script(self, text):
        first, last = SCRIPTS[self.language]
        return any(first <= c <= last for c in text)

    async def listen_again(self, line):
        """Sarvam took it for another language, as can happen on a phone line. The family's language is known."""
        heard = await thread(self.nani.ai.listen, write_wav(self.piece(line)), self.language)
        line |= {"native": str(heard), "words": moved(heard.words, max(0, line["start"] - AIR[0]))}
        await self.send("line", id=line["id"], who="elder", text=line["native"])

    async def from_elder(self, line):
        asked = self.asking if self.answers(self.asking, line) else None
        if line["check"]:  # a yes or no is not a story
            await self.hear_answer(line)
        else:  # it is kept at once, so that nothing which goes wrong from here on can lose it
            try:
                row = await thread(calls.keep, self.nani, self.family, self.number, line["native"], self.in_piece(line),
                                   self.piece(line), self.on_page(line["end"]), asked)
            except calls.SaidAgain:
                return
            if line["who"] != "elder":  # the grandchild has said meanwhile that it wasn't her
                return await thread(calls.forget, self.nani, row)
            line["row"] = row
            if INDIAN.search(line["native"]) and not self.in_her_script(line["native"]):
                await self.listen_again(line)
        tokens = line["native"].split()
        known = [{"word": s[0], "meaning": m} for s, m in self.known if any(lexicon.find(x, tokens) for x in s)]
        # First the old words, so that the English can leave them as she said them.
        words, english = [], ""
        if not asked and not line["check"] and len(tokens) >= 3:
            try:
                words = await thread(self.nani.ai.find_words, [line["native"]], self.language)
            except (SarvamError, ValueError) as e:  # The English matters more than the word cards
                print(f"Could not look for old words: {e!r}")
        keep = {w["word"]: 1 for w in known} | {w["word"]: 1 for w in words} | ({asked["word"]: 1} if asked else {})
        try:
            english = await thread(self.nani.ai.to_english, line["native"], self.family, list(keep))
        except SarvamError:
            await self.send("untranslated", id=line["id"])
            raise
        finally:
            if line.get("row"):
                await thread(calls.understood, self.nani, line["row"], line["native"], self.in_piece(line), english,
                             [{k: w[k] for k in ("word", "guess")} for w in words])
        if line["who"] != "elder":
            return
        if asked:
            asked["explained"] = True
        await self.send("translated", id=line["id"], text=english, known=known, about=asked and asked["word"])
        for found in words:
            key = lexicon.key(found["word"])
            if key in self.words or await thread(self.already, found["word"]):
                continue
            self.words[key] = {"word": found["word"], "guess": found["guess"], "line": line}
            await self.send("word", word=found["word"], guess=found["guess"], id=line["id"])

    # ---- Her yes or no ----

    async def hear_answer(self, line):
        """Read her answer. Only a clear yes or no goes on, and it still counts for nothing until it is confirmed."""
        prompt = line["check"]["prompt"]

        def read():
            return yes_or_no(line["native"], self.language, prompt["native"] if prompt["kind"] != "meaning" else "")

        yes = read()
        if yes is None and not self.in_her_script(line["native"]):
            await self.listen_again(line)
            yes = read()
        late = line["start"] > line["check"]["since"] + ANSWER_WITHIN
        if yes is None or late or line["who"] != "elder":
            return await self.send("unsure", check=prompt["id"], id=line["id"], text=line["native"], why="late" if late else "unclear")
        self.answer = {"check": prompt["id"], "yes": yes, "line": line["id"], "text": line["native"]}
        await self.send("heard", check=prompt["id"], id=line["id"], text=line["native"], yes=yes)

    async def take_back(self, line):
        """She went on talking before her answer was confirmed. Unless she only says it again, she may be taking it back."""
        if self.answer and yes_or_no(line["native"], self.language) is not self.answer["yes"]:
            await self.drop_answer("more", line["native"])

    async def drop_answer(self, why, text=""):
        answer, self.answer = self.answer, None
        await self.send("unsure", check=answer["check"], id=answer["line"], text=text, why=why)

    async def confirm(self, prompt_id, yes, hers):
        """The grandchild was there and says whether that was her own answer. Without an answer there is nothing to confirm."""
        answer = self.answer
        if not answer or (answer["check"], answer["yes"]) != (prompt_id, yes):  # it was heard on a connection that broke
            await self.send("unsure", check=prompt_id, id=None, text="", why="lost")
            return await self.send_checks()
        self.answer = None
        if hers:
            approved = await thread(self.nani.record_answer, self.family, prompt_id, yes, "call", answer["text"])
            await self.send("answer", check=prompt_id, id=answer["line"], yes=yes, approved=approved)
        await self.send_checks()

    def already(self, word):
        with self.nani.db() as con:
            return self.nani.store.same_word(con, self.family["id"], word)

    async def say(self, line, *clips, question=None):
        """Something for the page to play to her. Once it has played a question to the end, it says so with its number."""
        async with self.speaking:  # so that the parts of two recordings never mix
            for clip in clips:
                sound = base64.b64encode(clip).decode()
                for i in range(0, len(sound), PART):
                    await self.send("sound", data=sound[i:i + PART], last=i + PART >= len(sound))
            await self.send("voice", id=line, question=question)

    def next_question(self):
        self.questions += 1  # no other connection uses the same number, so a late answer cannot meet the wrong question
        return {"number": self.number * 1000 + self.questions, "since": None}  # since: the second from which she can answer

    async def ask(self, word):
        """Ask her about a word she has just used. What she says next is her explanation."""
        key = lexicon.key(word)
        item = self.words.get(key) or await thread(self.from_before, word)
        if not item and INDIAN.search(word):  # its connection may have broken off before it could save anything
            await self.tell_saved(await thread(calls.to_stories, self.nani, self.family))
            item = await thread(self.from_before, word)
        if not item:
            if INDIAN.search(word):
                await self.send("problem", text="That part of the call is still being saved. Ask again in a moment.")
            return
        self.words[key] = item
        if not item.get("voice"):
            text = WORD_QUESTION[self.language].format(word=item["word"])
            item["voice"] = await thread(self.nani.ai.speak, text, self.language, self.family["voice"])
            item["question"] = await thread(self.nani.save_audio, self.family["id"], item["voice"])
            self.recorded.append(item["question"])
        item |= self.next_question()
        self.asking, self.checking = item, None
        await self.note_question()
        await self.say(None, item["voice"], question=item["number"])

    def from_before(self, word):
        """A word from an earlier connection. It is with the family's other words by now."""
        with self.nani.db() as con:
            row = con.execute("SELECT word, guess FROM words WHERE id=? AND status='found'",
                              (self.nani.store.same_word(con, self.family["id"], word) or 0,)).fetchone()
        return row and {"word": row["word"], "guess": row["guess"], "line": None}

    async def note_question(self):
        a = self.asking
        await thread(calls.note_question, self.nani, self.number,
                     a and {k: a[k] for k in ("word", "guess", "question", "number")} | {"played": a["since"] is not None})

    def waiting(self):
        """The yes or no questions that are ready for her."""
        with self.nani.db() as con:
            rows = con.execute("SELECT id, kind, english, native, audio FROM prompts WHERE family_id=? AND done=0 AND kind IN "
                               "('spelling','form','meaning','try') ORDER BY id", (self.family["id"],)).fetchall()
        return [dict(r) for r in rows]

    async def send_checks(self):
        await self.send("checks", checks=[{k: p[k] for k in ("id", "kind", "english", "native")}
                                          for p in await thread(self.waiting)])

    async def check(self, prompt_id):
        """Read one of those questions aloud. She answers by saying yes or no, so she never needs a button."""
        prompt = next((p for p in await thread(self.waiting) if p["id"] == prompt_id), None)
        if not prompt:
            return await self.send_checks()
        before, after = (await asyncio.gather(*(thread(self.nani.guide_audio, self.family, k) for k in (prompt["kind"], "say_yes_no"))))
        question = self.next_question() | {"prompt": prompt}
        self.asking, self.checking, self.answer = None, question, None
        await self.note_question()
        await self.say(None, before, await thread(self.nani.kept.read, prompt["audio"]), after, question=question["number"])

    # ---- Keeping what she said ----

    def piece(self, line):
        """Her sentence, with a little air around it."""
        a, b = (max(0, int(t * RATE)) for t in (line["start"] - AIR[0], line["end"] + AIR[1]))
        return array.array("h", bytes(self.sound[a * 2:b * 2]))

    def in_piece(self, line):
        """Its words, with their times in that piece."""
        return moved(line["words"], -max(0, line["start"] - AIR[0]))

    async def save(self, everything=False):
        """What she has said so far becomes a story, or the explanation of the word that she was asked about."""
        async with self.saving:
            if not everything:
                self.asking = None
                await self.note_question()
            await self.tell_saved(await thread(calls.to_stories, self.nani, self.family, self.number, everything, self.hung_up))

    async def tell_saved(self, stories):
        if stories:
            await self.send("saved", stories=stories)
