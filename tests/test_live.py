"""The live call: a page that sends sound, and what comes back. Nothing leaves this computer.

Room stands in for Sarvam's realtime line. It writes down the sentences that a test says, at the times when their sound
really came, and ends a sentence at 0.7 seconds of silence, as Sarvam does.
"""
import asyncio
import base64
import json
import time
from collections import deque
from contextlib import asynccontextmanager, contextmanager

import anyio
import pytest

import live
from live import yes_or_no
from sarvam import Heard
from test_app import app, client, family  # noqa: F401

LOUD, QUIET = b"\x10\x27" * 1600, bytes(3200)  # a tenth of a second each
STORY = "ఎంత వాన పడిందంటే, పెళ్ళివారు ఎడ్లబండిలో వచ్చారు."
EXPLAINED = "ఎద్దులు లాగే బండి అది."


class Room:
    """One live line to speech recognition. The sentences come from the test."""

    def __init__(self, sentences):
        self.sentences, self.at, self.began, self.stopped, self.said = sentences, 0, None, 0, asyncio.Queue()

    async def send(self, pcm):
        for i in range(0, len(pcm), 3200):
            piece = pcm[i:i + 3200]
            if any(piece[:200]) and self.began is None:
                self.began = self.at
            self.at += len(piece) / 32000
            if any(piece[:200]):
                self.stopped = self.at
            elif self.began is not None and self.at - self.stopped > 0.69:
                await self.finish()

    async def finish(self):
        text, start, length = self.sentences.popleft(), self.began, self.stopped - self.began
        words = text.split()
        await self.said.put({"final": True, "text": text, "start": start, "end": self.stopped, "words": [
            {"text": w, "start": start + length * i / len(words), "end": start + length * (i + 1) / len(words)}
            for i, w in enumerate(words)]})
        self.began = None

    pause = send

    async def turn(self, who, asked=False):
        pass

    async def end(self):
        if self.began is not None:
            await self.finish()
        await self.said.put(None)

    async def __aiter__(self):
        while said := await self.said.get():
            yield said


async def within(seconds, wait):
    with anyio.fail_after(seconds):
        return await wait()


class Page:
    """The call page. It plays what it is told to, and says whose turn it is, as static/live.js does."""

    def __init__(self, socket, sentences):
        self.socket, self.sentences, self.seen, self.sounds = socket, sentences, [], [""]

    def hear(self, seconds=5):
        message = self.socket.portal.call(within, seconds, self.socket._send_rx.receive)
        self.socket._raise_on_close(message)
        m = json.loads(message["text"])
        if m["type"] == "sound":  # a recording comes in parts, and what it is for comes last
            assert len(message["text"]) < live.PART + 100
            self.sounds[-1] += m["data"]
            self.sounds += [""] * m["last"]
            return self.hear(seconds)
        if m["type"] == "voice":
            m["clips"], self.sounds = [base64.b64decode(s) for s in self.sounds[:-1]], [""]
        self.seen.append(m)
        return m

    def until(self, *kinds, **what):
        """The next message of one of these kinds, or fail."""
        for _ in range(60):
            m = self.hear()
            assert m["type"] not in ("problem", "stopped") or m["type"] in kinds, m
            if m["type"] in kinds and all(m.get(k) == v for k, v in what.items()):
                return m
        raise AssertionError(self.seen)

    def tell(self, **order):
        self.socket.send_text(json.dumps(order))

    def say(self, text, seconds=2, more=False):
        """Somebody says something, and then there is a pause, unless they go on."""
        self.sentences.append(text)
        self.socket.send_bytes(LOUD * int(seconds * 10))
        if not more:
            self.socket.send_bytes(QUIET * 8)

    def turn(self, who):
        self.tell(turn=who)

    def play(self, m):
        """Play a question to her. Then it is her turn."""
        assert m["clips"] and m["question"]
        self.socket.send_bytes(QUIET * 20)
        self.tell(turn="elder", played=m["question"])

    def ask(self, word):
        self.tell(ask=word)
        self.play(self.until("voice"))

    def check(self, prompt_id):
        self.tell(check=prompt_id)
        self.play(self.until("voice"))

    def end(self):
        self.tell(end=True)
        return self.until("ended")


@pytest.fixture
def call(app, client, family, monkeypatch):  # noqa: F811
    class Call:
        kid, elder = family("te-IN")
        sentences = deque()

        @contextmanager
        def __call__(self):
            with client.websocket_connect(f"{self.kid}/live") as socket:
                yield Page(socket, self.sentences)

        def words(self):
            return client.get(self.kid).json()["words"]

        def word(self, stage):
            """Her word, once it has come this far."""
            for _ in range(100):
                word = self.words()[0]
                if word["stage"] == stage:
                    return word
                time.sleep(0.05)
            raise AssertionError(word)

    it = Call()

    @asynccontextmanager
    async def line(language, terms=()):
        yield Room(it.sentences)
    monkeypatch.setattr(app.ai, "live", line)
    return it


@pytest.fixture
def asked(call):
    """A call on which she has taught a word, up to the point where she is asked whether its spelling is right."""
    @contextmanager
    def ready(played=True):
        with call() as page:
            page.until("ready")
            page.turn("elder")
            page.say(STORY)
            page.until("word")
            page.ask("ఎడ్లబండి")
            page.say(EXPLAINED)
            page.until("translated", about="ఎడ్లబండి")
            page.tell(answered=True)
            page.until("saved")
            call.word("checking")
            page.tell(checks=True)
            while not (waiting := page.until("checks")["checks"]):
                pass
            page.question = waiting[0]
            assert page.question["kind"] == "spelling" and page.question["native"] == "ఎడ్లబండి"
            if played:
                page.check(page.question["id"])
            yield page
    return ready


def approved(call):
    return bool(call.words()[0]["approved_at"])


# ---- The conversation ----

def test_a_whole_lesson_happens_on_one_call(app, client, call):  # noqa: F811
    with call() as page:
        page.until("ready")
        page.turn("elder")
        page.say(STORY)
        assert page.until("line")["who"] == "elder"
        assert page.until("translated")["text"].startswith("It rained so hard")
        assert page.until("word")["word"] == "ఎడ్లబండి"
        page.ask("ఎడ్లబండి")
        page.say(EXPLAINED)
        assert page.until("translated")["about"] == "ఎడ్లబండి"
        page.turn("kid")
        page.say("How lovely!")  # the grandchild talks: Nani hears it in Telugu, and her explanation is kept
        assert page.until("line")["who"] == "kid"
        stories = page.until("saved")["stories"]
        assert len(stories) == 2
        word = call.word("checking")
        assert word["status"] == "explained" and word["meaning"] and word["clip_start"] is not None

        for kind, said in ("spelling", "అవును."), ("form", "అవునండి."), ("meaning", "ఆ, అవును."):  # she presses nothing
            page.tell(checks=True)
            while not (waiting := page.until("checks")["checks"]) or waiting[0]["kind"] != kind:
                pass
            page.tell(check=waiting[0]["id"])
            m = page.until("voice", id=None)
            assert len(m["clips"]) == 3
            page.play(m)
            page.say(said)
            assert page.until("heard") | {"id": 0} == {"type": "heard", "check": waiting[0]["id"], "id": 0, "text": said, "yes": True}
            page.tell(confirm=waiting[0]["id"], yes=True, hers=True)
            assert page.until("answer")["yes"] is True
        page.end()
    word = call.words()[0]
    assert word["approved_at"] and word["meaning_ok_at"]
    heard = client.get(f"{call.kid}/audio/story/{stories[0]}")
    assert heard.status_code == 200 and 60_000 < len(heard.content) < 100_000  # her sentence, and nothing else


def test_a_word_without_a_time_does_not_lose_her_story(app, client, call, monkeypatch):  # noqa: F811
    whole = Room.finish

    async def finish(room):
        await whole(room)
        said = room.said._queue[-1]
        said["words"][0] |= {"start": None, "end": None}
    monkeypatch.setattr(Room, "finish", finish)
    with call() as page:
        page.until("ready")
        page.turn("elder")
        page.say(STORY)
        page.until("word")
        page.end()
        assert page.seen[-2]["type"] == "saved"
    assert call.words()[0]["word"] == "ఎడ్లబండి"


def test_hanging_up_keeps_her_story_but_not_the_grandchild(client, call):  # noqa: F811
    with call() as page:
        page.until("ready")
        page.say("How are you?", 3)
        page.turn("elder")
        page.say(STORY, 3)
        page.until("word")
    for _ in range(50):
        stories = client.get(call.kid).json()["stories"]
        if stories:
            break
        time.sleep(0.05)
    assert len(stories) == 1 and stories[0]["seconds"] < 4.5


def test_nobody_is_heard_before_she_agrees(client, call):  # noqa: F811
    client.post(f"{call.kid}/consent", json={"yes": False})
    with call() as page:
        assert "not agreed" in page.hear()["text"]
    assert client.get(f"{call.kid}/guide/consent_call").content[:4] == b"RIFF"
    assert client.post(f"{call.kid}/consent", json={"yes": True}).status_code == 403
    assert client.post(f"{call.kid}/consent", json={"yes": True, "on_call": True}).status_code == 200
    with call() as page:
        page.until("ready")


def test_only_the_grandchilds_link_opens_a_call(client, call):  # noqa: F811
    with client.websocket_connect(f"{call.elder}/live") as socket:
        assert Page(socket, None).hear()["type"] == "stopped"


@pytest.mark.parametrize("language, text, meant", [
    ("te-IN", "అవును.", True), ("te-IN", "ఆ, సరిగ్గా అదే", True), ("te-IN", "కాదు కాదు", False),
    ("te-IN", "అవును, కాదు", None), ("te-IN", "మా ఇంట్లో ఉండేది", None),
    ("hi-IN", "हाँ बेटा", True), ("hi-IN", "नहीं", False), ("ta-IN", "ஆமாம்", True), ("ta-IN", "இல்லை", False),
    ("bn-IN", "হ্যাঁ, ঠিক", True), ("bn-IN", "না", False),
])
def test_a_spoken_yes_or_no(language, text, meant):
    assert yes_or_no(text, language) is meant


# ---- Her approval. Each of these is a way in which a word could be approved without her ----

def test_only_a_confirmed_yes_approves_a_word(call, asked):
    with asked() as page:
        page.say("అవును.")
        assert page.until("heard")["yes"] is True
        assert not approved(call)  # heard, but nobody has said yet that it was her
        page.tell(confirm=page.question["id"], yes=True, hers=True)
        assert page.until("answer")["approved"]
        assert approved(call)
    way = next(s for s in call.words()[0]["spellings"] if s["verdict"] == "yes")
    assert way["on_call"] == "అవును."  # and the card can always show what she said


@pytest.mark.parametrize("said, why", [
    ("ఆ మాట నేను అనలేదు.", "I did not say that word"), ("ఆ, ఏమన్నావు?", "eh, what did you say?"), ("ఆ? వినపడలేదు.", "eh? I didn't hear"),
    ("ఆ మాటే వేరే.", "that word is another matter"), ("అవును, కాదు.", "yes, no"), ("అవును, కానీ ఆ మాట కాదు.", "yes, but not that word"),
    ("ఆ.", "ah"), ("సరే.", "okay"), ("అవును...", "yes..."), ("అవును, ఉప్పు వెయ్యి.", "yes, put salt in"), ("Yes, but not that one.", ""),
])
def test_an_unclear_answer_approves_nothing_and_cannot_be_confirmed(app, call, asked, monkeypatch, said, why):  # noqa: F811
    monkeypatch.setattr(app.ai, "listen", lambda *a, **k: Heard.of(said))
    with asked() as page:
        page.say(said)
        assert page.until("heard", "unsure")["type"] == "unsure", why
        page.tell(confirm=page.question["id"], yes=True, hers=True)  # the page never does this, but somebody could
        page.until("checks")
        page.say("అవును.")  # only the first thing she says can answer. After that the question has to be asked again
        page.until("translated")
        assert not any(m["type"] in ("heard", "answer") for m in page.seen)
        assert not approved(call) and call.word("checking")


def test_a_clear_no_turns_the_spelling_down(call, asked):
    with asked() as page:
        page.say("కాదు, అది ఎడ్ల బండి కాదు.")
        assert page.until("heard")["yes"] is False
        page.tell(confirm=page.question["id"], yes=False, hers=True)
        assert page.until("answer")["yes"] is False
    assert [s["verdict"] for s in call.words()[0]["spellings"] if s["text"] == "ఎడ్లబండి"] == ["no"] and not approved(call)


def test_a_yes_in_the_grandchilds_turn_is_not_hers(call, asked):
    with asked() as page:
        page.turn("kid")
        page.say("అవును.")  # in her language, and still not hers
        line = page.until("line")
        assert line["who"] is None  # nobody guesses. The page asks who it was
        page.tell(whose=line["id"], who="elder")  # and even then it is no answer, because it came at the wrong time
        page.until("line", who="elder")
        page.until("translated")
        page.tell(confirm=page.question["id"], yes=True, hers=True)
        page.until("checks")
        assert not any(m["type"] in ("heard", "answer") for m in page.seen) and not approved(call)


def test_the_grandchild_can_say_that_it_was_somebody_else(call, asked):
    with asked() as page:
        page.say("అవును.")
        page.until("heard")
        page.tell(confirm=page.question["id"], yes=True, hers=False)
        assert page.until("checks")["checks"][0]["id"] == page.question["id"]  # still waiting for her
        page.tell(confirm=page.question["id"], yes=True, hers=True)  # too late to change that
        page.until("checks")
        assert not approved(call)


def test_a_yes_from_before_the_question_was_played_does_not_answer_it(call, asked):
    with asked(played=False) as page:
        page.tell(check=page.question["id"])
        m = page.until("voice")
        page.say("అవును.")  # to something else, while the question is on its way
        page.until("translated")
        page.play(m)
        assert not any(x["type"] == "heard" for x in page.seen)
        page.say("కాదు.")
        assert page.until("heard")["yes"] is False


def test_a_yes_that_comes_much_later_does_not_count(call, asked, monkeypatch):
    with asked() as page:
        for _ in range(live.ANSWER_WITHIN + 1):
            page.socket.send_bytes(QUIET * 10)
        page.say("అవును.")
        assert page.until("heard", "unsure") | {"id": 0} == {"type": "unsure", "check": page.question["id"], "id": 0, "text": "అవును.", "why": "late"}


def test_silence_answers_nothing(call, asked):
    with asked() as page:
        page.socket.send_bytes(QUIET * 100)
        page.end()
        assert not any(m["type"] in ("heard", "unsure", "answer") for m in page.seen)
    assert call.word("checking")["status"] == "explained" and not approved(call)


@pytest.mark.parametrize("then", ["కాదు, కాదు.", "ఆ మాట కాదు.", "మా అమ్మ అలా అనేది కాదు.", "ఏమన్నావు?"])
def test_she_can_take_it_back_until_it_is_confirmed(call, asked, then):
    with asked() as page:
        page.say("అవును.")
        page.until("heard")
        page.say(then)
        assert page.until("unsure")["why"] == "more"
        page.tell(confirm=page.question["id"], yes=True, hers=True)
        page.until("checks")
        assert not approved(call)


def test_saying_yes_twice_is_still_a_yes(call, asked):
    with asked() as page:
        page.say("అవును.")
        page.until("heard")
        page.say("అవునవును!")
        page.until("translated")
        page.tell(confirm=page.question["id"], yes=True, hers=True)
        assert page.until("answer")["approved"]


def test_a_yes_that_ran_into_the_other_turn_belongs_to_nobody(call, asked, monkeypatch):
    monkeypatch.setattr(live, "PAUSE", 0.2)  # too short to end a sentence
    with asked() as page:
        page.say("అవును", 1, more=True)
        page.turn("kid")
        page.socket.send_bytes(LOUD * 10 + QUIET * 8)
        assert page.until("line")["who"] is None
        assert not any(m["type"] == "heard" for m in page.seen) and not approved(call)


def test_an_english_yes_from_her_counts_like_any_other(call, asked):
    with asked() as page:
        page.say("Yes అమ్మా.")
        assert page.until("heard")["yes"] is True


def test_an_answer_written_down_in_the_wrong_language_is_listened_to_again(app, call, asked, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.ai, "listen", lambda *a, **k: Heard.of("కాదు.", words=[{"text": "కాదు.", "start": 0.2, "end": 1.0}]))
    with asked() as page:
        page.say("Kada.")
        assert page.until("heard") | {"id": 0} == {"type": "heard", "check": page.question["id"], "id": 0, "text": "కాదు.", "yes": False}


def test_confirming_twice_or_the_wrong_thing_changes_nothing(call, asked):
    with asked() as page:
        page.say("అవును.")
        page.until("heard")
        for wrong in ({"yes": False, "hers": True}, {"hers": True}, {"yes": 1.5, "hers": True}):
            page.tell(confirm=page.question["id"], **wrong)
            page.until("checks")
            assert not approved(call)
        before = len(page.seen)
        for _ in range(2):  # a second tap
            page.tell(confirm=page.question["id"], yes=True, hers=True)
        while [m["type"] for m in page.seen[before:]].count("checks") < 2:
            page.hear()
        assert [m["approved"] for m in page.seen if m["type"] == "answer"] == [call.words()[0]["id"]] and approved(call)


# ---- Whose words they are ----

def test_english_in_her_turn_is_not_taken_for_hers(client, call):  # noqa: F811
    with call() as page:
        page.until("ready")
        page.turn("elder")
        page.say("Did you hear that?")  # the grandchild forgot to take the turn
        line = page.until("line")
        assert line["who"] is None
        page.tell(whose=line["id"], who="kid")
        assert page.until("translated")["id"] == line["id"] and page.until("voice")["clips"]
        page.end()
    assert client.get(call.kid).json()["stories"] == []


def test_a_line_that_was_not_hers_is_not_kept(client, call):  # noqa: F811
    with call() as page:
        page.until("ready")
        page.turn("elder")
        page.say(STORY)
        line = page.until("line")
        page.until("word")
        page.tell(whose=line["id"], who="kid")
        page.until("line", who="kid")
        page.end()
        assert not any(m["type"] == "saved" for m in page.seen)
    state = client.get(call.kid).json()
    assert state["stories"] == [] and state["words"] == []


def test_a_broken_message_does_not_end_the_call(call):
    with call() as page:
        page.until("ready")
        for text in ("", "{", "[]", "null", "7", '"end"', '{"turn": 5}', '{"whose": "x", "who": "elder"}', '{"whose": 99, "who": "kid"}',
                     '{"check": "abc"}', '{"check": null}', '{"ask": 5}', '{"confirm": {}}', '{"unknown": true}'):
            page.socket.send_text(text)
        page.turn("elder")
        page.say(STORY)
        assert page.until("line")["who"] == "elder"
