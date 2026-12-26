"""One word's whole journey: she teaches it, her grandchild learns it, and the AI is tried on new speech.

A stand-in plays Sarvam, so nothing is sent. It mishears రోలు, a stone mortar, unless the word is on the list.
"""
import json
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import audio  # noqa: E402
import store  # noqa: E402
from sarvam import Heard, SarvamError  # noqa: E402
from test_app import TEST_DATABASE, app, client, family, finished, record, speech, word_when  # noqa: E402,F401

STORY = "మా అమ్మ రోట్లో పచ్చడి నూరేది."
MISHEARD = "మా అమ్మ రోజుల్లో పచ్చడి నూరేది."
EXPLAINED = "రోలు అంటే దంచడానికి వాడే పెద్ద రాయి. మా పిన్ని అందులో కారం దంచేది."


class Stub:
    """Sarvam as these tests need it. heard is what it writes for the next recordings, without the list and with it."""
    list_error = None

    def __init__(self):
        self.plain, self.taught, self.lists, self.voices = MISHEARD, STORY, [], []

    def listen(self, wav, language, english=False, piece=0, terms=()):
        if english:
            return Heard.of("My mother ground chutney in the mortar.", model="saaras:v4", ms=300, request="en")
        if terms:
            self.lists.append(list(terms))
            if self.list_error:
                raise SarvamError(self.list_error, 400)
        text = self.taught if terms else self.plain
        words = [{"text": w, "start": i * 0.5, "end": i * 0.5 + 0.5} for i, w in enumerate(text.split())]
        return Heard.of(text, model="saaras:v4", ms=900 if terms else 700, request="r1", words=words)

    def explain(self, word, line, captions):
        return "A big stone for pounding."

    def spellings(self, word, line, captions, language):
        return {"words": ["రోలు"], "form": "రోట్లో"}

    def question(self, word, meaning, captions):
        return {"english": "Which aunt pounded chilli in it?", "quote": "ground chutney", "line": 0}

    def speak(self, text, language, voice):
        self.voices.append(text)
        return audio.write_wav(speech(1))

    def read_back(self, meaning, family): return "దంచడానికి వాడే పెద్ద రాయి."
    def translate(self, text, family): return "ఏ పిన్ని అందులో కారం దంచేది?"
    def roman(self, text, language): return {"రోలు": "rolu"}.get(text, "ye pinni?")
    def describe(self, question, story): return {"title": "The mortar", "topics": [], "follow_ups": []}
    def find_words(self, lines, language): return []


@pytest.fixture
def nani(app, client, family, monkeypatch):  # noqa: F811
    """A family whose grandmother agreed to be recorded, talking to the stand-in."""
    class Home:
        pass
    home = Home()
    home.app, home.client, home.ai = app, client, Stub()
    monkeypatch.setattr(app, "ai", home.ai)
    monkeypatch.setattr(app, "ACCOUNT_READY", True)
    home.kid, home.elder = family("te-IN")

    def until(check, what):
        for _ in range(100):
            if found := check():
                return found
            time.sleep(0.03)
        raise AssertionError(f"never happened: {what}")

    def word():
        return client.get(home.kid).json()["words"][0]

    def asked(kind):
        """The question of this kind that is waiting for her."""
        return until(lambda: next((p for p in client.get(home.elder).json()["prompts"] if p["kind"] == kind), None), kind)

    def tell(plain, taught=None, **data):
        home.ai.plain, home.ai.taught = plain, taught or plain
        record(client, home.elder, seconds=4, **data)
        story = finished(client, home.kid)
        assert story["status"] == "ready", story["error"]
        return story

    def says(kind, yes):
        return client.post(f"{home.elder}/prompts/{asked(kind)['id']}/answer", json={"yes": yes})

    def do(path, **body):
        response = client.post(home.kid + path, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def teach(meaning=True):
        """From a story with a misheard word to an approved one."""
        story = tell(MISHEARD)
        new = do("/words", story_id=story["id"], line=0, word="రోజుల్లో", at=2)
        do(f"/words/{new['id']}/ask", word="రోజుల్లో")
        tell(EXPLAINED, prompt_id=asked("word")["id"])
        says("spelling", True), says("form", True), says("meaning", meaning)
        return until(lambda: word()["question"] and word(), "the word was finished")

    home.until, home.word, home.asked, home.tell, home.says, home.do, home.teach = until, word, asked, tell, says, do, teach
    return home


def test_she_teaches_a_word_that_the_ai_misheard(nani):
    story = nani.tell(MISHEARD)
    assert [w["text"] for w in story["captions"][0]["words"]][2] == "రోజుల్లో"
    word_id = nani.do("/words", story_id=story["id"], line=0, word="రోజుల్లో", at=2)["id"]
    assert (nani.word()["clip_start"], nani.word()["clip_end"], nani.word()["heard_as"]) == (1.0, 1.5, "రోజుల్లో")
    assert nani.do("/words", story_id=story["id"], line=0, word="రోజుల్లో")["id"] == word_id  # never the same word twice

    # She hears herself say it, so a wrong spelling cannot confuse her.
    nani.do(f"/words/{word_id}/ask", word="రోజుల్లో")
    prompt = nani.asked("word")
    assert (prompt["before"], prompt["after"], prompt["answer"]) == (["said"], ["explain", "howto"], "voice")
    heard = nani.client.get(f"{nani.elder}/audio/prompt/{prompt['id']}").content
    assert abs(len(audio.read_wav(heard)) / 16000 - 0.9) < 0.01  # the word, with a little air around it
    assert not any("రోజుల్లో" in v for v in nani.ai.voices)

    # Everything we wrote is read back to her, one question at a time.
    nani.tell(EXPLAINED, prompt_id=prompt["id"])
    spelling = nani.asked("spelling")
    assert (spelling["native"], spelling["answer"], spelling["before"]) == ("రోలు", "yes_no", ["spelling"])
    assert nani.word()["stage"] == "checking" and nani.word()["approved_at"] is None
    assert [p["kind"] for p in nani.client.get(nani.elder).json()["prompts"]][:1] == ["spelling"]
    nani.says("spelling", True)
    assert nani.word()["stage"] == "approved" and nani.word()["word"] == "రోలు"
    # On its own, the word made Saaras write రోలులో where she had said రోట్లో. So it waits for her second answer.
    assert nani.client.get(nani.kid).json()["list"] is None and nani.word()["ai"]["held"]
    nani.says("form", True)
    nani.says("meaning", True)
    word = nani.until(lambda: nani.word()["question"] and nani.word(), "a question for the phone")
    assert word["meaning_ok_at"] and word["roman"] == "rolu" and word["first_right"] is False
    assert [(s["text"], s["source"], s["verdict"]) for s in word["spellings"]] == [
        ("రోలు", "heard", "yes"), ("రోజుల్లో", "heard", None),  # the spellings, and then the forms it takes
        ("రోట్లో", "suggested", "yes"), ("రోజుల్లో", "heard", None)]
    listed = nani.client.get(nani.kid).json()["list"]
    assert listed["terms"] == ["రోలు", "రోట్లో"] and listed["version"] == 1 and not word["ai"]["held"]
    assert word["question"]["english"] == "Which aunt pounded chilli in it?" and word["question"]["quote"]
    assert word["ai"]["state"] == word["grandchild"]["state"] == "none"  # being taught proves nothing yet


def test_a_quick_answer_does_not_lose_the_next_question(nani):
    speak = nani.ai.speak
    nani.ai.speak = lambda *a: time.sleep(0.1) or speak(*a)  # a real voice takes about a second
    assert nani.teach()["meaning_ok_at"]  # answers each question the moment it appears


def test_nothing_is_official_if_she_says_no(nani):
    story = nani.tell(MISHEARD)
    word_id = nani.do("/words", story_id=story["id"], line=0, word="రోజుల్లో", at=2)["id"]
    nani.do(f"/words/{word_id}/ask", word="రోజుల్లో")
    nani.tell(EXPLAINED, prompt_id=nani.asked("word")["id"])
    nani.says("spelling", False)
    assert nani.asked("spelling")["native"] == "రోజుల్లో"  # the other one is offered next
    nani.says("spelling", False)
    word = nani.word()
    assert word["stage"] == "spell" and nani.client.get(nani.kid).json()["list"] is None
    assert "form" not in [p["kind"] for p in nani.client.get(nani.elder).json()["prompts"]]
    nani.says("meaning", False)
    assert nani.word()["meaning"] is None and nani.word()["status"] == "found"
    nani.do(f"/words/{word_id}/ask", word="రోజుల్లో")
    nani.tell(EXPLAINED, prompt_id=nani.asked("word")["id"])
    nani.asked("spelling")
    nani.do(f"/words/{word_id}/check", word="రోలు")  # the family types it, and she still has the last word
    assert nani.asked("spelling")["native"] == "రోలు" and nani.word()["stage"] == "checking"
    nani.says("spelling", True)
    assert nani.word()["stage"] == "approved" and nani.client.get(nani.kid).json()["list"] is None
    nani.says("form", False)  # she never says it that way, nor the way that Saaras wrote it, so the word is listed by itself
    assert nani.asked("form")["native"] == "రోజుల్లో" and nani.client.get(nani.kid).json()["list"] is None
    nani.says("form", False)
    assert "form" not in [p["kind"] for p in nani.client.get(nani.elder).json()["prompts"]]  # asked once, though she explained twice
    assert nani.client.get(nani.kid).json()["list"]["terms"] == ["రోలు"]


def test_the_ai_is_tried_only_on_new_speech_and_marked_by_a_person(nani):
    word = nani.teach()
    assert word["ai"]["tries"] == []  # neither the story nor her explanation counts
    first = nani.tell(MISHEARD, STORY)
    assert nani.ai.lists[-1] == ["రోలు", "రోట్లో"]
    assert first["captions"][0]["native"] == STORY  # the family reads the better one
    attempt = nani.word()["ai"]["tries"][0]
    assert (attempt["plain"], attempt["taught"], attempt["result"], attempt["story_id"]) == (0, 1, "waiting", first["id"])
    assert (attempt["start"], attempt["end"]) == (1.0, 1.5) and nani.word()["ai"]["state"] == "none"
    nani.do(f"/tries/{attempt['id']}/verdict", yes=True)
    assert nani.word()["ai"]["state"] == "taught"

    for plain, taught, yes, state in ((MISHEARD, MISHEARD, None, "taught"), (STORY, MISHEARD, True, "regressed"),
                                      (MISHEARD, STORY, False, "inserted"), (STORY, STORY, True, "plain")):
        story = nani.tell(plain, taught)
        if yes is None:  # neither caught it, so only the family can say that it was there
            assert nani.word()["ai"]["tries"][-1]["story_id"] != story["id"]
            nani.do(f"/words/{word['id']}/missed", story_id=story["id"], line=0, at=2)
            assert nani.word()["ai"]["state"] == "missed"
        else:
            nani.do(f"/tries/{nani.word()['ai']['tries'][-1]['id']}/verdict", yes=yes)
            assert nani.word()["ai"]["state"] == state


def test_a_caption_goes_back_if_she_did_not_say_the_word(nani):
    """Saaras really did this to a computer voice: with the list, "on the road" became "in the mortar"."""
    nani.teach()
    said, written = "మా మామయ్య రోడ్డులో పచ్చడి అమ్మేవాడు.", "మా మామయ్య రోలులో పచ్చడి అమ్మేవాడు."
    nani.tell(said, written)
    line = lambda: nani.client.get(nani.kid).json()["stories"][0]["captions"][0]
    attempt = nani.word()["ai"]["tries"][0]
    assert line()["native"] == written and (attempt["plain"], attempt["taught"], attempt["result"]) == (0, 1, "waiting")
    nani.do(f"/tries/{attempt['id']}/verdict", yes=False)
    assert (line()["native"], line()["words"][2]["text"], nani.word()["ai"]["state"]) == (said, "రోడ్డులో", "inserted")
    # A word picked from the corrected line is the corrected one.
    nani.do("/words", story_id=nani.client.get(nani.kid).json()["stories"][0]["id"], line=0, word="రోడ్డులో", at=2)
    assert (nani.word()["heard_as"], nani.word()["line"]) == ("రోడ్డులో", said)
    nani.do(f"/tries/{attempt['id']}/verdict", yes=True)  # if the family changes its answer, so does the caption
    assert line()["native"] == written


def test_the_list_cannot_make_words_out_of_noise(nani):
    """With the list, Saaras wrote a taught word for two seconds of hiss."""
    nani.teach()
    heard, nani.ai.plain, nani.ai.taught = nani.ai.listen, "", "రోలులో."
    nani.ai.listen = lambda wav, language, english=False, piece=0, terms=(): Heard.of("") if english else heard(wav, language, terms=terms)
    record(nani.client, nani.elder, seconds=2)
    story = finished(nani.client, nani.kid)
    assert (story["status"], story["error"]) == ("failed", "No words could be heard in this recording.")
    assert nani.word()["ai"]["tries"] == []


def test_the_spelling_is_worked_out_before_the_meaning(nani):
    asked = []
    explain, back = nani.ai.explain, nani.ai.read_back
    nani.ai.explain = lambda word, line, captions: asked.append(word) or explain(word, line, captions)
    nani.ai.read_back = lambda meaning, family: asked.append(meaning) or back(meaning, family)
    nani.teach()
    assert asked == ["రోలు", "A big stone for pounding."]  # not రోజుల్లో, which is what Saaras wrote


def test_she_is_asked_about_what_saaras_wrote_if_the_other_form_is_wrong(nani):
    """This happened with real answers. Saaras had heard రోట్లో rightly, and the chat model "corrected" it to రోలులో.
    She said no to that, so only రోలు went on the list, and on its own it makes Saaras write రోలులో."""
    kinds = lambda: [(p["kind"], p["native"]) for p in nani.client.get(nani.elder).json()["prompts"] if p["kind"] == "form"]
    listed = lambda: nani.client.get(nani.kid).json()["list"]
    nani.ai.spellings = lambda *a: {"words": ["రోలు"], "form": "రోలులో"}
    story = nani.tell(STORY)
    word_id = nani.do("/words", story_id=story["id"], line=0, word="రోట్లో", at=2)["id"]
    nani.do(f"/words/{word_id}/ask", word="రోట్లో")
    nani.tell(EXPLAINED, prompt_id=nani.asked("word")["id"])
    nani.says("spelling", True)
    assert kinds() == [("form", "రోలులో")] and listed() is None  # one question at a time
    nani.says("form", False)
    assert kinds() == [("form", "రోట్లో")] and listed() is None and nani.word()["ai"]["held"]
    nani.says("form", True)
    assert kinds() == [] and listed()["terms"] == ["రోలు", "రోట్లో"] and listed()["version"] == 1


@pytest.mark.parametrize("form, answers", [
    ("రోట్లో", ["రోట్లో"]),  # yes to the first, so what Saaras misheard is never played to her
    ("రోలు", []),  # she said the word just as it is written
    (None, ["రోజుల్లో"])])  # the chat model gave nothing, so only what Saaras wrote is left to ask about
def test_she_is_not_asked_about_more_forms_than_needed(nani, form, answers):
    nani.ai.spellings = lambda *a: {"words": ["రోలు"], "form": form}
    story = nani.tell(MISHEARD)
    word_id = nani.do("/words", story_id=story["id"], line=0, word="రోజుల్లో", at=2)["id"]
    nani.do(f"/words/{word_id}/ask", word="రోజుల్లో")
    nani.tell(EXPLAINED, prompt_id=nani.asked("word")["id"])
    nani.says("spelling", True)
    kinds = lambda: [p["native"] for p in nani.client.get(nani.elder).json()["prompts"] if p["kind"] == "form"]
    assert kinds() == answers
    if answers:
        nani.says("form", form is not None)
    assert kinds() == [] and nani.client.get(nani.kid).json()["list"]["terms"] == ["రోలు"] + (answers if form else [])


def test_what_it_was_taught_from_is_never_a_test(nani):
    word = nani.teach(meaning=False)
    nani.do(f"/words/{word['id']}/ask", word=word["word"])
    nani.tell(EXPLAINED, prompt_id=nani.asked("word")["id"])  # she explains it again, and says it while she does
    nani.says("meaning", True)
    assert nani.word()["ai"]["tries"] == [] and nani.word()["meaning_ok_at"]

    early = nani.tell(STORY)
    with nani.app.db() as con:  # a recording from before she approved the word, written down only now
        con.execute("DELETE FROM tries")
        con.execute("UPDATE stories SET created='2026-01-01', status='failed' WHERE id=?", (early["id"],))
    nani.do(f"/stories/{early['id']}/retry")
    assert finished(nani.client, nani.kid)["status"] == "ready" and nani.word()["ai"]["tries"] == []
    for story_id in (early["id"], nani.word()["answer_id"]):
        assert nani.client.post(f"{nani.kid}/words/{word['id']}/missed",
                                json={"story_id": story_id, "line": 0, "at": 2}).status_code == 409


def test_she_can_be_asked_to_use_the_word_again(nani):
    word = nani.teach()
    nani.do(f"/words/{word['id']}/use")
    assert nani.client.post(f"{nani.kid}/words/{word['id']}/use").status_code == 409  # once at a time
    prompt = nani.asked("use")
    assert "రోలు" in prompt["native"] and prompt["answer"] == "voice"
    nani.tell(MISHEARD, MISHEARD, prompt_id=prompt["id"])
    attempt = nani.word()["ai"]["tries"][0]  # she was asked for it, so a miss is noticed too
    assert (attempt["plain"], attempt["taught"], attempt["result"]) == (0, 0, "waiting")
    nani.do(f"/tries/{attempt['id']}/verdict", yes=False)
    assert nani.word()["ai"]["state"] == "none"  # she did not say it after all


def test_a_word_the_ai_knows_gives_up_its_place(nani):
    nani.teach()
    for _ in range(3):
        nani.tell(STORY)
        nani.do(f"/tries/{nani.word()['ai']['tries'][-1]['id']}/verdict", yes=True)
    assert nani.word()["ai"]["known"] == 3 and nani.client.get(nani.kid).json()["list"]["terms"] == []
    asked = len(nani.ai.lists)
    nani.tell(MISHEARD)
    assert len(nani.ai.lists) == asked  # an empty list is not sent
    nani.do(f"/words/{nani.word()['id']}/missed", story_id=finished(nani.client, nani.kid)["id"], line=0, at=2)
    assert nani.client.get(nani.kid).json()["list"]["terms"] == ["రోలు", "రోట్లో"]  # one miss and it is back


def test_if_the_list_fails_the_story_is_written_as_usual(nani):
    nani.teach()
    nani.ai.list_error = "Sarvam returned an error (400)."
    story = nani.tell(MISHEARD, STORY)
    assert story["status"] == "ready" and story["captions"][0]["native"] == MISHEARD and nani.word()["ai"]["tries"] == []
    nani.tell(STORY)
    attempt = nani.word()["ai"]["tries"][0]
    assert attempt["plain"] == 1 and attempt["taught"] is None  # a request that failed says nothing about the list
    seen = nani.client.get(f"{nani.kid}/stories/{story['id']}/report").json()
    assert seen["model"] == "saaras:v4" and seen["sample"] is False  # named from what ran, never assumed
    assert seen["plain"]["text"] == MISHEARD and "400" in seen["taught"]["error"]


def test_the_grandchild_is_marked_by_nani_and_not_by_the_ai(nani):
    word = nani.teach()
    listened = len(nani.ai.voices)

    def say(seconds=1):
        return nani.client.post(f"{nani.kid}/words/{word['id']}/tries", files={"audio": audio.write_wav(speech(seconds))})

    first = say().json()["id"]
    assert nani.word()["grandchild"]["state"] == "practiced"
    nani.do(f"/tries/{first}/send")
    assert nani.word()["grandchild"]["state"] == "waiting"
    prompt = nani.asked("try")
    assert (prompt["before"], prompt["after"], prompt["answer"]) == (["try"], ["judge"], "yes_no")
    mine, hers = (nani.client.get(f"{side}/audio/{kind}/{n}").content
                  for side, kind, n in ((nani.kid, "try", first), (nani.elder, "prompt", prompt["id"])))
    assert mine == hers  # she hears the real voice
    nani.says("try", False)
    assert nani.word()["grandchild"]["state"] == "again"
    second = say().json()["id"]
    nani.do(f"/tries/{second}/send")
    assert nani.client.post(f"{nani.kid}/tries/{second}/send").status_code == 409
    nani.client.post(f"{nani.elder}/prompts/{nani.asked('try')['id']}/done")  # she skipped it, so it can be sent again
    assert nani.word()["grandchild"]["state"] == "practiced"
    nani.do(f"/tries/{second}/send")
    nani.says("try", True)
    assert nani.word()["grandchild"]["state"] == "approved"
    assert len(nani.ai.voices) == listened and say(16).status_code == 400  # Sarvam was never involved


def test_the_report_card_shows_what_really_happened(nani):
    nani.teach()
    story = nani.tell(MISHEARD, STORY)
    seen = nani.client.get(f"{nani.kid}/stories/{story['id']}/report").json()
    assert (seen["plain"]["text"], seen["taught"]["text"], seen["sample"]) == (MISHEARD, STORY, False)
    assert (seen["plain"]["ms"], seen["taught"]["ms"]) == (700, 900)
    assert seen["plain"]["rupees"] == seen["taught"]["rupees"] == 0.033  # 4 seconds at 49 paise a minute
    assert seen["taught"]["version"] == 1 and seen["taught"]["terms"] == ["రోలు", "రోట్లో"] and seen["consent_at"]


def test_practice_mode_never_looks_like_a_result(client, family):  # noqa: F811
    kid, elder = family("te-IN")
    record(client, elder)
    story = finished(client, kid)
    seen = client.get(f"{kid}/stories/{story['id']}/report").json()
    assert seen["sample"] and seen["plain"]["ms"] is None and seen["plain"]["rupees"] is None


def test_the_question_for_the_phone_is_hers_or_a_plain_one(nani):
    nani.ai.question = lambda *a: None  # nothing in her words could be quoted
    word = nani.teach()
    assert "రోలు" in word["question"]["native"] and "quote" not in word["question"]
    assert word["question"]["roman"] and word["asked_at"] is None
    voice = nani.client.get(f"{nani.kid}/audio/prompt/{word['question']['prompt_id']}")
    assert voice.content[:4] == b"RIFF"
    assert "call" not in [p["kind"] for p in nani.client.get(nani.elder).json()["prompts"]]
    nani.do(f"/words/{word['id']}/asked", yes=True)
    assert nani.word()["asked_at"]


def test_an_iphone_can_ask_for_part_of_a_clip(nani):
    story = nani.tell(STORY)
    url = f"{nani.kid}/stories/{story['id']}/clip?start=1&end=1.5"
    whole = nani.client.get(url)
    first = nani.client.get(url, headers={"Range": "bytes=0-1"})
    rest = nani.client.get(url, headers={"Range": "bytes=2-"})
    assert (whole.status_code, first.status_code, first.content) == (200, 206, whole.content[:2])
    assert first.headers["content-range"] == f"bytes 0-1/{len(whole.content)}" and first.content + rest.content == whole.content
    assert nani.client.get(url, headers={"Range": "bytes=9999999-"}).status_code == 200


def test_results_are_only_ever_what_the_scorer_saved(nani, monkeypatch, tmp_path):
    monkeypatch.setattr(nani.app, "EXPERIMENT", tmp_path)
    assert nani.client.get("/api/results").json() == {"frozen_at": None, "heldout": None, "api": None}
    (tmp_path / "results").mkdir()
    (tmp_path / "frozen.json").write_text('{"at": "2026-12-27T09:00:00+00:00", "words": "a fingerprint"}')
    (tmp_path / "results" / "heldout.json").write_text('{"conclusion": "neither works"}')
    assert nani.client.get("/api/results").json() == {
        "frozen_at": "2026-12-27T09:00:00+00:00", "heldout": {"conclusion": "neither works"}, "api": None}
    assert nani.client.get("/test").headers["content-type"].startswith("text/html")


def test_a_question_is_answered_once(nani):
    word = nani.teach(meaning=False)
    nani.do(f"/words/{word['id']}/use")
    done = nani.client.get(nani.elder).json()["prompts"][0]["id"]
    assert nani.client.post(f"{nani.elder}/prompts/{done}/answer", json={"yes": True}).status_code == 409  # not a yes or no
    with nani.app.db() as con:
        spelling = con.execute("SELECT id FROM prompts WHERE kind='spelling' AND native='రోలు'").fetchone()[0]
    assert nani.client.post(f"{nani.elder}/prompts/{spelling}/answer", json={"yes": False}).status_code == 409
    assert nani.word()["spellings"][0]["verdict"] == "yes"


def test_the_same_word_taught_twice_stays_one_word(nani):
    nani.teach()
    story = nani.tell(MISHEARD)
    again = nani.do("/words", story_id=story["id"], line=0, word="రోజుల్లో", at=2)["id"]
    nani.do(f"/words/{again}/ask", word="రోజుల్లో")
    nani.tell(EXPLAINED, prompt_id=nani.asked("word")["id"])
    nani.says("spelling", True)
    words = nani.client.get(nani.kid).json()["words"]
    assert [w["word"] for w in words] == ["రోలు"] and nani.client.get(nani.kid).json()["list"]["version"] == 1


def test_no_family_hears_from_another(nani, client, family):  # noqa: F811
    word = nani.teach()
    attempt = nani.client.post(f"{nani.kid}/words/{word['id']}/tries", files={"audio": audio.write_wav(speech(1))}).json()["id"]
    kid, elder = family("te-IN")
    sent = len(nani.ai.lists)
    record(client, elder, seconds=4)
    assert finished(client, kid)["status"] == "ready" and len(nani.ai.lists) == sent
    for path, body in ((f"/words/{word['id']}/use", {}), (f"/words/{word['id']}/list", {"yes": False}),
                       (f"/words/{word['id']}/check", {}), (f"/words/{word['id']}/question", {}),
                       (f"/words/{word['id']}/asked", {"yes": True}), (f"/tries/{attempt}/send", {}),
                       (f"/words/{word['id']}/missed", {"story_id": 1, "line": 0, "at": 0})):
        assert client.post(kid + path, json=body).status_code == 404, path
    for path in (f"/audio/try/{attempt}", "/stories/1/report", "/stories/1/clip?start=0&end=1"):
        assert client.get(kid + path).status_code == 404, path
    for path in (f"/words/{word['id']}", f"/tries/{attempt}", "/stories/1"):
        assert client.delete(kid + path).status_code == 404, path
    assert client.delete(nani.elder).status_code == 403 and nani.word()["id"] == word["id"]


# ---- Consent, deleting and older files ----

@pytest.mark.skipif(sys.platform != "darwin" or bool(TEST_DATABASE), reason="only a Mac copies its Desktop to iCloud")
def test_a_familys_recordings_stay_out_of_icloud(app):  # noqa: F811
    label = subprocess.run(["xattr", "-p", "com.apple.fileprovider.ignore#P", str(app.DATA)], capture_output=True, text=True)
    assert label.stdout.strip() == "1"


def test_nobody_is_recorded_before_they_agree(nani, app, client, monkeypatch):  # noqa: F811
    assert client.post(f"{nani.kid}/consent", json={"yes": False}).status_code == 200  # either of them can stop it
    assert client.post(f"{nani.kid}/consent", json={"yes": True}).status_code == 403  # only she can agree
    assert client.get(nani.elder).json()["prompts"] == [] and client.get(nani.elder).json()["consent_at"] is None
    refused = record(client, nani.elder)
    assert refused.status_code == 403 and "agreed" in refused.json()["detail"]
    client.post(f"{nani.elder}/consent", json={"yes": True})
    monkeypatch.setattr(app, "ACCOUNT_READY", False)
    assert record(client, nani.elder).status_code == 503 and client.get(nani.kid).json()["ready"] is False
    assert not [f for f in everything(app)[1] if not f.startswith("guide-")][1:]  # only today's question was ever saved


def everything(app):  # noqa: F811
    """All that the database still says, and every sound that is not a shared instruction."""
    with app.db() as con:
        tables = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", store.SCHEMA)
        rows = {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t}")] for t in tables}
        if TEST_DATABASE:
            return rows, {r[0] for r in con.execute("SELECT name FROM audio")}
    return rows, {p.name for p in app.kept.audio.iterdir()}


def test_deleting_a_word_or_a_recording_takes_everything_made_from_it(nani, app):  # noqa: F811
    word = nani.teach()
    nani.client.post(f"{nani.kid}/words/{word['id']}/tries", files={"audio": audio.write_wav(speech(1))})
    nani.tell(STORY)
    assert nani.client.delete(f"{nani.kid}/words/{word['id']}").status_code == 200
    rows, files = everything(app)
    assert rows["words"] == rows["spellings"] == rows["tries"] == []
    assert "రోట్లో" not in json.dumps(rows["vocabularies"] + rows["prompts"], ensure_ascii=False)
    kept = {r[3] for r in rows["stories"]} | {p[6] for p in rows["prompts"]}
    assert {f for f in files if not f.startswith("guide-")} == kept and len(rows["stories"]) == 3

    story = nani.client.get(nani.kid).json()["stories"][0]["id"]
    nani.client.post(f"{nani.kid}/messages", json={"text": "Lovely", "story_id": story})
    assert nani.client.delete(f"{nani.kid}/stories/{story}").status_code == 200
    rows, files = everything(app)
    assert story not in [r[0] for r in rows["stories"]] and story not in [r[1] for r in rows["listens"]]
    assert len([f for f in files if not f.startswith("guide-")]) == len(rows["stories"]) + len(rows["prompts"])


def test_deleting_the_family_leaves_nothing(nani, app):  # noqa: F811
    nani.teach()
    assert nani.client.delete(nani.kid).status_code == 200
    nani.until(lambda: not any(everything(app)[0].values()), "the database was emptied")
    assert not everything(app)[1] and nani.client.get(nani.kid).status_code == 404
    if TEST_DATABASE:
        return
    raw = b"".join(p.read_bytes() for p in app.DATA.glob("nani.db*"))
    assert "రోలు".encode() not in raw and "Aarav".encode() not in raw  # overwritten, not just forgotten


OLD_SCHEMA = """
    CREATE TABLE families (id INTEGER PRIMARY KEY, elder_name TEXT NOT NULL, kid_name TEXT NOT NULL, language TEXT NOT NULL,
        voice TEXT NOT NULL, elder_token TEXT UNIQUE NOT NULL, kid_token TEXT UNIQUE NOT NULL, created TEXT NOT NULL);
    CREATE TABLE prompts (id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id), kind TEXT NOT NULL,
        day TEXT, english TEXT NOT NULL, native TEXT NOT NULL, audio TEXT NOT NULL, story_id INTEGER,
        done INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, UNIQUE (family_id, day));
    CREATE TABLE stories (id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
        prompt_id INTEGER REFERENCES prompts(id), audio TEXT NOT NULL, seconds REAL NOT NULL, status TEXT NOT NULL,
        error TEXT, title TEXT, topics TEXT, follow_ups TEXT, captions TEXT, created TEXT NOT NULL);
    CREATE TABLE words (id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
        story_id INTEGER NOT NULL REFERENCES stories(id), word TEXT NOT NULL, line TEXT NOT NULL, line_english TEXT NOT NULL,
        start REAL NOT NULL, "end" REAL NOT NULL, guess TEXT, status TEXT NOT NULL, prompt_id INTEGER REFERENCES prompts(id),
        answer_id INTEGER REFERENCES stories(id), meaning TEXT, created TEXT NOT NULL);
    INSERT INTO families VALUES (1, 'Ammamma', 'Sita', 'te-IN', 'Female', 'elder', 'kid', '2026-12-20');
    INSERT INTO prompts VALUES (1, 1, 'word', NULL, 'What does it mean?', 'అంటే ఏమిటి?', 'p.wav', NULL, 0, '2026-12-20');
    INSERT INTO stories VALUES (1, 1, NULL, 's.wav', 3.0, 'ready', NULL, 'The mortar', '["food"]', '[]',
        '[{"start": 0, "end": 3, "native": "రోలు ఉంది.", "english": "There is a mortar."}]', '2026-12-20');
    INSERT INTO words VALUES (1, 1, 1, 'రోలు', 'రోలు ఉంది.', 'There is a mortar.', 0, 3, NULL, 'explained', NULL, 1, 'A stone', '2026-12-20');
    INSERT INTO words VALUES (2, 1, 1, 'తిరగలి', 'రోలు ఉంది.', 'There is a mortar.', 0, 3, NULL, 'asked', 1, NULL, NULL, '2026-12-20');
"""


@pytest.mark.skipif(bool(TEST_DATABASE), reason="Files from before are SQLite")
def test_an_older_family_keeps_everything_and_can_carry_on(monkeypatch, tmp_path):
    import importlib
    from fastapi.testclient import TestClient
    (tmp_path / "practice" / "audio").mkdir(parents=True)
    for name in ("s.wav", "p.wav"):
        (tmp_path / "practice" / "audio" / name).write_bytes(audio.write_wav(speech(3)))
    con = sqlite3.connect(tmp_path / "practice" / "nani.db")
    con.executescript(OLD_SCHEMA)
    con.close()
    monkeypatch.setenv("NANI_DATA", str(tmp_path))
    monkeypatch.setenv("SARVAM_API_KEY", "")
    for _ in range(2):  # the second start finds everything in place already
        sys.modules.pop("app", None)
        app = importlib.import_module("app")
    client, kid, elder = TestClient(app.app), "/api/f/kid", "/api/f/elder"
    seen = client.get(kid).json()
    assert seen["stories"][0]["title"] == "The mortar" and seen["consent_at"] is None
    assert [(w["word"], w["meaning"], w["stage"]) for w in seen["words"]] == [("తిరగలి", None, "asked"), ("రోలు", "A stone", "spell")]
    client.post(f"{elder}/consent", json={"yes": True})
    assert client.get(elder).json()["prompts"][0] | {"native": ""} == {
        "id": 1, "kind": "word", "native": "", "before": ["from"], "after": ["howto"], "answer": "voice"}  # still a spoken question
    client.post(f"{kid}/words/1/check", json={"word": "రోలు"})
    waiting = next(p for p in client.get(elder).json()["prompts"] if p["kind"] == "spelling")
    client.post(f"{elder}/prompts/{waiting['id']}/answer", json={"yes": True})
    assert client.get(kid).json()["words"][1]["stage"] == "approved" and client.get(kid).json()["list"]["terms"] == ["రోలు"]


def test_a_change_to_the_list_is_a_new_version_and_the_old_one_is_kept(tmp_path):
    con = sqlite3.connect(tmp_path / "x.db")
    con.row_factory = sqlite3.Row
    con.executescript(OLD_SCHEMA)
    store.prepare(con)
    assert store.current_list(con, 1, "t0") is None
    for word_id in (1, 2):
        con.execute("UPDATE words SET approved_at='t' WHERE id=?", (word_id,))
        con.execute("INSERT INTO spellings (word_id, text, kind, source, verdict, created) "
                    "SELECT id, word, 'word', 'typed', 'yes', 't' FROM words WHERE id=?", (word_id,))
        assert store.current_list(con, 1, "t")["version"] == store.current_list(con, 1, "t")["version"] == word_id
    con.execute("UPDATE words SET off_list_at='t'")
    assert json.loads(store.current_list(con, 1, "t")["terms"]) == []
    assert [json.loads(r["terms"]) for r in con.execute("SELECT terms FROM vocabularies ORDER BY version")] == [
        ["రోలు"], ["తిరగలి", "రోలు"], []]


def test_every_visitor_gets_their_own_sample_family(app, client):
    first, second = ("/api/f" + client.post("/api/sample").json()["kid_link"][2:] for _ in range(2))
    family = client.get(first).json()
    assert family["sample"] and all(s["status"] == "ready" for s in family["stories"])
    taught = next(w for w in family["words"] if w["stage"] == "approved")
    assert taught["word"] == "తిరగలి" and taught["meaning_ok_at"] and taught["grandchild"]["state"] == "none"
    assert [t["story_id"] for t in taught["ai"]["tries"]] == [family["stories"][0]["id"]]
    assert client.get(f"{first}/audio/prompt/{taught['question']['prompt_id']}").status_code == 200
    for story in family["stories"]:
        assert client.get(f"{first}/audio/story/{story['id']}").status_code == 200
    report = client.get(f"{first}/stories/{family['stories'][0]['id']}/report").json()
    assert report["model"] == "saaras:v4" and "తిరగలి" in report["taught"]["terms"]

    # What one visitor does, or deletes, changes nothing for the next.
    assert client.get(f"{second}/audio/story/{family['stories'][0]['id']}").status_code == 404
    assert client.delete(first).status_code == 200
    family = client.get(second).json()
    assert len(family["stories"]) == 3
    assert client.get(f"{second}/audio/story/{family['stories'][0]['id']}").status_code == 200
