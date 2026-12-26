"""A phone call with live translation. The elder is on an ordinary phone, on speaker, beside the grandchild's laptop.

The page sends what its microphone hears. Sarvam writes it down while they talk. What the elder says is shown in
English, what the grandchild says is spoken aloud in the elder's language, and an old word can be asked about at once.
Only the elder's own sentences are kept, as a story. The grandchild's voice is never saved.
"""
import array
import asyncio
import base64
import json
import time

from fastapi import HTTPException, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool as thread

import lexicon
from audio import RATE, write_wav
from questions import WORD_QUESTION
from sarvam import SarvamError

NEXT_AFTER = 260  # seconds. Vercel ends a connection after 300, so the page moves to a new one before that
MOST_AUDIO = 310 * RATE * 2  # bytes
SCRIPTS = {"te-IN": "\u0c00\u0c7f", "hi-IN": "\u0900\u097f", "ta-IN": "\u0b80\u0bff", "bn-IN": "\u0980\u09ff"}  # first, last
STORY = 125  # seconds, the longest recording that is kept as one story
YES = {
    "te-IN": "అవును ఔను అవునండి అవునమ్మా అవునవును సరే సరిగ్గా సరైనదే కరెక్ట్ కరెక్టే ఆ ఆఁ హా ఊ",
    "hi-IN": "हाँ हां हा जी सही ठीक बिल्कुल",
    "ta-IN": "ஆமா ஆமாம் ஆமாங்க சரி சரிதான் கரெக்ட் ம்",
    "bn-IN": "হ্যাঁ হ্যা হাঁ ঠিক ঠিকই একদম",
}
NO = {
    "te-IN": "కాదు కాదండి కాదమ్మా లేదు తప్పు వద్దు",
    "hi-IN": "नहीं नही ना ग़लत गलत मत",
    "ta-IN": "இல்ல இல்லை இல்லைங்க தப்பு வேண்டாம்",
    "bn-IN": "না নয় ভুল",
}


def yes_or_no(text, language):
    """What the elder answered, or None if it was not clearly one of the two."""
    said = {lexicon.key(w) for w in text.split()}
    yes, no = (bool(said & {lexicon.key(w) for w in words[language].split()}) for words in (YES, NO))
    return None if yes == no else yes


class LiveCall:
    def __init__(self, nani, family, page):
        self.nani, self.family, self.page = nani, family, page
        self.language = family["language"]
        self.sound = bytearray()  # everything heard on this connection, dropped when it ends
        self.lines, self.words, self.jobs = [], {}, set()  # words: old ones heard on this call, by their key
        self.count = 0
        self.asking = self.checking = None  # the word, or the question, that she is answering
        self.open = True
        self.saving = asyncio.Lock()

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
            written = asyncio.create_task(self.write_down(ear))
            try:
                await self.listen(ear, written)
                await ear.end()
                await asyncio.wait([written], timeout=8)
            except WebSocketDisconnect:
                self.open = False
            finally:
                written.cancel()
                if self.jobs:
                    await asyncio.wait(self.jobs, timeout=20)
                await self.save()
        await self.send("ended")

    async def listen(self, ear, written):
        """Pass on the microphone, and do what is pressed on the page, until the call ends."""
        started, told = time.monotonic(), False
        while not written.done():
            message = await self.page.receive()
            if message["type"] == "websocket.disconnect":
                raise WebSocketDisconnect()
            if data := message.get("bytes"):
                if len(self.sound) + len(data) > MOST_AUDIO:
                    return
                self.sound += data
                await ear.send(data)
            elif text := message.get("text"):
                order = json.loads(text)
                if "end" in order:
                    return
                if "ask" in order:
                    self.job(self.ask(str(order["ask"])))
                elif "check" in order:
                    self.job(self.check(int(order["check"])))
                elif "answered" in order:
                    self.job(self.save())
                elif "checks" in order:
                    self.job(self.send_checks())
            if not told and time.monotonic() - started > NEXT_AFTER:
                told = True
                await self.send("next")
        if error := written.exception():
            raise error

    async def write_down(self, ear):
        async for said in ear:
            text = said["text"].strip()
            if not text:
                continue
            if not said["final"]:  # Sarvam knows the language only once the sentence is finished
                await self.send("partial", text=text)
                continue
            script = SCRIPTS[self.language]
            elder = any(script[0] <= c <= script[1] for c in text)
            self.count += 1
            line = {"id": self.count, "native": text, "start": said["start"], "end": said["end"], "words": said["words"]}
            if not elder and any("\u0900" <= c <= "\u0d7f" for c in text):
                # Taken for another Indian language, as can happen on a phone line. The family's language is known.
                elder = True
                line["again"] = True
            await self.send("line", id=line["id"], who="elder" if elder else "kid", text=text)
            self.job(self.from_elder(line) if elder else self.from_kid(line))

    async def from_kid(self, line):
        self.checking = None
        if self.asking and any(x["asked"] for x in self.lines):  # she has explained it, and the talk goes on
            self.job(self.save())
        native = await thread(self.nani.ai.translate, line["native"], self.family,
                              [s[0] for s, _ in self.known] + [w["word"] for w in self.words.values()])
        await self.send("translated", id=line["id"], text=native)
        await self.say(line["id"], await thread(self.nani.ai.speak, native, self.language, self.family["voice"]))

    async def from_elder(self, line):
        question, asked = self.checking, self.asking
        if line.pop("again", False):
            heard = await thread(self.nani.ai.listen, write_wav(self.piece(line)), self.language)
            line |= {"native": str(heard), "words": [w | {k: w[k] + line["start"] for k in ("start", "end")} for w in heard.words]}
            await self.send("line", id=line["id"], who="elder", text=line["native"])
        if question:
            answer = yes_or_no(line["native"], self.language)
            if answer is not None:
                self.checking = None
                done = await thread(self.nani.answer_prompt, self.family["elder_token"], question, self.nani.YesNo(yes=answer))
                await self.send("answer", id=line["id"], yes=answer, approved=done["approved"])
                return await self.send_checks()
        tokens = line["native"].split()
        known = [{"word": s[0], "meaning": m} for s, m in self.known if any(lexicon.find(x, tokens) for x in s)]
        # First the old words, so that the English can leave them as she said them.
        words = []
        if not asked and len(tokens) >= 3:
            try:
                words = await thread(self.nani.ai.find_words, [line["native"]], self.language)
            except (SarvamError, ValueError) as e:  # The English matters more than the word cards
                print(f"Could not look for old words: {e!r}")
        keep = {w["word"]: 1 for w in known} | {w["word"]: 1 for w in words} | ({asked["word"]: 1} if asked else {})
        line |= {"asked": asked, "english": await thread(self.nani.ai.to_english, line["native"], self.family, list(keep))}
        self.lines.append(line)
        await self.send("translated", id=line["id"], text=line["english"], known=known, about=asked and asked["word"])
        for found in words:
            key = lexicon.key(found["word"])
            if key in self.words or await thread(self.already, found["word"]):
                continue
            self.words[key] = {"word": found["word"], "guess": found["guess"], "line": line, "prompt": None}
            await self.send("word", word=found["word"], guess=found["guess"], id=line["id"])

    def already(self, word):
        with self.nani.db() as con:
            return self.nani.store.same_word(con, self.family["id"], word)

    async def say(self, line, *clips):
        await self.send("voice", id=line, clips=[base64.b64encode(c).decode() for c in clips])

    async def ask(self, word):
        """Ask her about a word she has just used. What she says next is her explanation."""
        item = self.words.get(lexicon.key(word))
        if not item:
            return
        text = WORD_QUESTION[self.language].format(word=item["word"])
        item["prompt"] = (text, await thread(self.nani.ai.speak, text, self.language, self.family["voice"]))
        self.asking, self.checking = item, None
        await self.say(None, item["prompt"][1])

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
        """Read one of those questions aloud. Her next yes or no answers it, so she never needs a button."""
        prompt = next((p for p in await thread(self.waiting) if p["id"] == prompt_id), None)
        if not prompt:
            return await self.send_checks()
        before, after = (await asyncio.gather(*(thread(self.nani.guide_audio, self.family, k) for k in (prompt["kind"], "say_yes_no"))))
        self.asking, self.checking = None, prompt_id
        await self.say(None, before, await thread(self.nani.kept.read, prompt["audio"]), after)

    # ---- Keeping what she said ----

    def piece(self, line):
        """Her sentence, with a little air around it."""
        a, b = (max(0, int(t * RATE)) for t in (line["start"] - 0.2, line["end"] + 0.25))
        return array.array("h", bytes(self.sound[a * 2:b * 2]))

    def recordings(self, lines):
        """Her sentences one after another, as recordings of about two minutes. Each line gets its new times."""
        sound, held = array.array("h"), []
        for line in lines:
            piece = self.piece(line)
            if held and len(sound) + len(piece) > STORY * RATE:
                yield sound, held
                sound, held = array.array("h"), []
            move = len(sound) / RATE - max(0, line["start"] - 0.2)
            held.append(line | {"start": line["start"] + move, "end": line["end"] + move, "words": [
                w | {k: round(w[k] + move, 2) for k in ("start", "end")} for w in line["words"]]})
            sound += piece + array.array("h", bytes(RATE // 2))
        if len(sound) > RATE:
            yield sound, held

    async def save(self):
        async with self.saving:
            lines, self.lines, self.asking = sorted(self.lines, key=lambda x: x["id"]), [], None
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
            name = nani.save_audio(write_wav(sound))
            with nani.db() as con:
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
                name, question = nani.save_audio(write_wav(sound)), nani.save_audio(voice)
                with nani.db() as con:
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
