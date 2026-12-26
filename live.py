"""A phone call with live translation. The elder is on an ordinary phone, on speaker, beside the grandchild's laptop.

The page sends what its microphone hears. Sarvam writes it down while they talk. What the elder says is shown in
English, what the grandchild says is spoken aloud in the elder's language, and an old word can be asked about at once.
Only the elder's own sentences are kept, as a story. The grandchild's voice is never saved.

Both of them are heard by one microphone, and nothing here tries to recognise a voice. So they take turns, and the page
says whose turn it is. The language only decides which way to translate. If somebody seems to have spoken out of turn,
the grandchild is asked who it was.
"""
import array
import asyncio
import base64
import json
import re
import time

from anyio import CancelScope
from fastapi import HTTPException, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool as thread

import lexicon
from answers import yes_or_no
from audio import RATE, write_wav
from questions import WORD_QUESTION
from sarvam import SarvamError

NEXT_AFTER = 260  # seconds. Vercel ends a connection after 300, so the page moves to a new one before that
MOST_AUDIO = 310 * RATE * 2  # bytes
SCRIPTS = {"te-IN": "\u0c00\u0c7f", "hi-IN": "\u0900\u097f", "ta-IN": "\u0b80\u0bff", "bn-IN": "\u0980\u09ff"}  # first, last
STORY = 125  # seconds, the longest recording that is kept as one story
PAUSE = 0.8  # seconds of silence between two turns. Sarvam ends a sentence after 0.7, so it never runs into the next turn
LOOK_EVERY = 2  # seconds between two looks at whether both of them still agree to be recorded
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


class LiveCall:
    def __init__(self, nani, family, page):
        self.nani, self.family, self.page = nani, family, page
        self.language = family["language"]
        self.sound = bytearray()  # everything heard on this connection, dropped when it ends
        self.lines, self.words, self.jobs = [], {}, set()  # words: old ones heard on this call, by their key
        self.turns = [(0.0, "kid")]  # from which second on it was whose turn. The grandchild begins
        self.heard = {}  # every finished sentence by its number, so the grandchild can still say who said it
        self.questions = 0
        self.asking = self.checking = None  # the word, or the yes or no question, that she is being asked
        self.answer = None  # her yes or no, until the grandchild confirms that it was hers
        self.open = True
        self.saving = asyncio.Lock()
        self.over = asyncio.Event()
        self.stopped = None  # why the call may not go on: somebody no longer agrees, or the family was deleted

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
                await self.send("problem", text=getattr(e, "detail", None) or str(e))
            except Exception as e:
                print(f"Live call: {e!r}")
                await self.send("problem", text="Something went wrong with that sentence.")
        task = asyncio.create_task(careful())
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)

    async def run(self):
        with self.nani.db() as con:
            known = self.nani.store.approved_words(con, self.family["id"])
            meanings = {r["id"]: r["meaning"] for r in con.execute(
                "SELECT id, meaning FROM words WHERE family_id=? AND approved_at IS NOT NULL", (self.family["id"],))}
        self.known = [(w["spellings"], meanings[w["id"]]) for w in known]
        async with self.nani.ai.live(self.language, lexicon.choose_terms(known)) as ear:
            await self.send("ready")
            await self.send_checks()
            written, watching = asyncio.create_task(self.write_down(ear)), asyncio.create_task(self.watch())
            try:
                await self.listen(ear, written)
                if not self.stopped:
                    await ear.end()
                    await asyncio.wait([written], timeout=8)
            except WebSocketDisconnect:
                self.open = False
            finally:
                with CancelScope(shield=True):  # a server may cancel everything the moment the page is gone
                    written.cancel()
                    watching.cancel()
                    if self.stopped:  # what is already at Sarvam cannot be called back, but nothing more is sent
                        for job in self.jobs:
                            job.cancel()
                    if self.jobs:
                        await asyncio.wait(self.jobs, timeout=20)
                    if self.stopped and getattr(self.stopped, "who", None) != "kid":
                        self.lines = []
                    await self.save()
        if self.stopped:
            raise self.stopped
        await self.send("ended")

    async def watch(self):
        """Either of them can take their agreement back during the call. Then nothing more is heard."""
        while not self.stopped:
            await asyncio.sleep(LOOK_EVERY)
            try:
                await thread(self.still_agreed)
            except HTTPException as e:
                self.stopped = e
                self.over.set()
            except Exception as e:  # the database did not answer this time
                print(f"Live call: could not look up the agreement: {e!r}")

    def still_agreed(self):
        with self.nani.db() as con:
            self.nani.consent.check(con, self.family["id"], "elder", "kid")

    async def listen(self, ear, written):
        """Pass on the microphone, and do what is pressed on the page, until the call ends."""
        started, told = time.monotonic(), False
        over = asyncio.create_task(self.over.wait())
        while True:
            message = asyncio.create_task(self.page.receive())
            await asyncio.wait({message, written, over}, return_when=asyncio.FIRST_COMPLETED)
            if self.stopped or not message.done():
                message.cancel()
                break
            message = message.result()
            if message["type"] == "websocket.disconnect":
                raise WebSocketDisconnect()
            if data := message.get("bytes"):
                if len(self.sound) + len(data) > MOST_AUDIO:
                    return
                self.sound += data
                await ear.send(data)
            elif text := message.get("text"):
                order = order_from(text)
                if "end" in order:
                    return
                if order.get("turn") in ("kid", "elder"):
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
            if not told and time.monotonic() - started > NEXT_AFTER:
                told = True
                await self.send("next")
        if written.done() and (error := written.exception()):
            raise error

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

    async def write_down(self, ear):
        async for said in ear:
            text = said["text"].strip()
            if not text:
                continue
            if not said["final"]:  # Sarvam knows the language only once the sentence is finished
                await self.send("partial", text=text)
                continue
            line = {"id": len(self.heard) + 1, "native": text, "start": said["start"], "end": said["end"], "words": said["words"]}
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
            await self.send("line", id=line["id"], who=line["who"], text=text)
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
            if line.get("kept") == "story":
                return await self.send("problem", text="That part is already saved in the stories. You can delete it there.")
            self.lines = [x for x in self.lines if x is not line]
            self.words = {k: w for k, w in self.words.items() if w["line"] is not line}
        line |= {"who": who, "check": None}  # it never answers a question once there was doubt about who said it
        await self.send("line", id=line["id"], who=who, text=line["native"])
        self.go_on(line)

    async def from_kid(self, line):
        if self.asking and any(x["asked"] for x in self.lines):  # she has explained it, and the talk goes on
            self.job(self.save())
        if not LATIN.search(line["native"]):
            return  # said in her language, and she heard it on the phone
        native = await thread(self.nani.ai.translate, line["native"], self.family,
                              [s[0] for s, _ in self.known] + [w["word"] for w in self.words.values()])
        await self.send("translated", id=line["id"], text=native)
        await self.say(line["id"], await thread(self.nani.ai.speak, native, self.language, self.family["voice"]))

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
        if line["check"]:
            await self.hear_answer(line)
        elif INDIAN.search(line["native"]) and not self.in_her_script(line["native"]):
            await self.listen_again(line)
        tokens = line["native"].split()
        known = [{"word": s[0], "meaning": m} for s, m in self.known if any(lexicon.find(x, tokens) for x in s)]
        # First the old words, so that the English can leave them as she said them.
        words = []
        if not asked and not line["check"] and len(tokens) >= 3:
            try:
                words = await thread(self.nani.ai.find_words, [line["native"]], self.language)
            except (SarvamError, ValueError) as e:  # The English matters more than the word cards
                print(f"Could not look for old words: {e!r}")
        keep = {w["word"]: 1 for w in known} | {w["word"]: 1 for w in words} | ({asked["word"]: 1} if asked else {})
        line |= {"asked": asked, "english": await thread(self.nani.ai.to_english, line["native"], self.family, list(keep))}
        if line["who"] != "elder":
            return  # the grandchild has said meanwhile that it wasn't her
        if not line["check"]:  # a yes or no is not a story
            self.lines.append(line)
        await self.send("translated", id=line["id"], text=line["english"], known=known, about=asked and asked["word"])
        for found in words:
            key = lexicon.key(found["word"])
            if key in self.words or await thread(self.already, found["word"]):
                continue
            self.words[key] = {"word": found["word"], "guess": found["guess"], "line": line, "prompt": None}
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
        if not answer or (answer["check"], answer["yes"]) != (prompt_id, yes):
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
        await self.send("voice", id=line, question=question, clips=[base64.b64encode(c).decode() for c in clips])

    def next_question(self):
        self.questions += 1
        return {"number": self.questions, "since": None}  # since: the second from which she can answer

    async def ask(self, word):
        """Ask her about a word she has just used. What she says next is her explanation."""
        item = self.words.get(lexicon.key(word))
        if not item:
            return
        text = WORD_QUESTION[self.language].format(word=item["word"])
        item["prompt"] = (text, await thread(self.nani.ai.speak, text, self.language, self.family["voice"]))
        item |= self.next_question()
        self.asking, self.checking = item, None
        await self.say(None, item["prompt"][1], question=item["number"])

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
        await self.say(None, before, await thread(self.nani.kept.read, prompt["audio"]), after, question=question["number"])

    # ---- Keeping what she said ----

    def piece(self, line):
        """Her sentence, with a little air around it."""
        a, b = (max(0, int(t * RATE)) for t in (line["start"] - AIR[0], line["end"] + AIR[1]))
        return array.array("h", bytes(self.sound[a * 2:b * 2]))

    def recordings(self, lines):
        """Her sentences one after another, as recordings of about two minutes. Each line gets its new times."""
        sound, held = array.array("h"), []
        for line in lines:
            piece = self.piece(line)
            if held and len(sound) + len(piece) > STORY * RATE:
                yield sound, held
                sound, held = array.array("h"), []
            move = len(sound) / RATE - max(0, line["start"] - AIR[0])
            held.append(line | {"start": line["start"] + move, "end": line["end"] + move, "words": moved(line["words"], move)})
            sound += piece + array.array("h", bytes(RATE // 2))
        if len(sound) > RATE:
            yield sound, held

    async def save(self):
        async with self.saving:
            lines, self.lines, self.asking = sorted(self.lines, key=lambda x: x["id"]), [], None
            for line in lines:
                line["kept"] = "story"
            if lines:
                stories = await thread(self.store, lines)
                await self.send("saved", stories=stories)

    def store(self, lines):
        nani, family, stories = self.nani, self.family, []

        def add(con, name, sound, prompt_id=None):
            stories.append(con.execute(
                "INSERT INTO stories (family_id, prompt_id, audio, seconds, status, created) VALUES (?,?,?,?,'working',?)",
                (family["id"], prompt_id, name, round(len(sound) / RATE, 1), nani.now())).lastrowid)
            return stories[-1]

        for sound, held in self.recordings([x for x in lines if not x["asked"]]):
            with nani.recording(family, write_wav(sound), "elder") as (con, name):
                story_id = add(con, name, sound)
                for line in held:
                    for item in self.words.values():
                        if item["line"]["id"] == line["id"] and not nani.store.same_word(con, family["id"], item["word"]):
                            at = lexicon.find(item["word"], [w["text"] for w in line["words"]])
                            item["row"] = nani.add_word(con, {"id": story_id, "family_id": family["id"]}, line,
                                                        item["word"], item["guess"], at)
        for item in self.words.values():
            for sound, _ in self.recordings([x for x in lines if x["asked"] is item]):
                text, voice = item["prompt"]
                question = nani.save_audio(family["id"], voice)
                with nani.recording(family, write_wav(sound), "elder") as (con, name):
                    prompt_id = None
                    item["row"] = item.get("row") or nani.store.same_word(con, family["id"], item["word"])
                    if item["row"] and not item.get("explained"):  # her first answer is the explanation, the rest is a story
                        item["explained"] = True
                        prompt_id = con.execute(
                            "INSERT INTO prompts (family_id, kind, english, native, audio, about, done, created) VALUES (?,'word',?,?,?,?,1,?)",
                            (family["id"], WORD_QUESTION["en"].format(word=item["word"]), text, question, item["row"], nani.now())).lastrowid
                        con.execute("UPDATE words SET status='asked', prompt_id=? WHERE id=?", (prompt_id, item["row"]))
                    add(con, name, sound, prompt_id)
        for story_id in stories:
            nani.later(nani.work_on, story_id)
        return stories
