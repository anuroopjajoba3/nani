"""Runs in practice mode, so it never calls Sarvam. From this folder: python -m pytest"""
import array
import importlib
import math
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import audio  # noqa: E402

# The same tests run on Postgres when this names a throwaway database. Everything in it is erased.
TEST_DATABASE = os.environ.get("NANI_TEST_DATABASE")


def speech(seconds, quiet=()):
    """A tone with silent gaps at the given (start, end) seconds."""
    return array.array("h", (
        0 if any(a <= i / 16000 < b for a, b in quiet) else int(8000 * math.sin(i / 8))
        for i in range(int(seconds * 16000))))


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setenv("NANI_DATA", str(tmp_path))
    monkeypatch.setenv("SARVAM_API_KEY", "")  # an empty value also stops .env from being used
    sys.modules.pop("app", None)
    if TEST_DATABASE:  # start each test with an empty database
        import psycopg
        with psycopg.connect(TEST_DATABASE, autocommit=True) as con:
            con.execute("DROP SCHEMA public CASCADE")
            con.execute("CREATE SCHEMA public")
        monkeypatch.setenv("DATABASE_URL", TEST_DATABASE)
    else:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    module = importlib.import_module("app")
    yield module
    if TEST_DATABASE and module.kept.pool:
        module.kept.pool.close()


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient
    return TestClient(app.app)


@pytest.fixture
def family(client):
    def make(language="hi-IN"):
        link = client.post("/api/families", json={"elder_name": "Nani", "elder_gender": "Female", "kid_name": "Aarav",
                                                  "language": language, "voice": "Male"}).json()["kid_link"]
        kid = "/api/f/" + link.split("/")[-1]
        elder = "/api/f/" + client.get(kid).json()["elder_link"].split("/")[-1]
        client.post(f"{elder}/consent", json={"yes": True})  # nothing can be recorded before the elder agrees
        client.post(f"{kid}/consent/mine", json={"yes": True})  # nor the grandchild
        return kid, elder
    return make


def record(client, elder, seconds=40, **data):
    return client.post(f"{elder}/stories", files={"audio": audio.write_wav(speech(seconds))}, data=data)


def finished(client, kid):
    for _ in range(100):
        story = client.get(kid).json()["stories"][0]
        if story["status"] != "working":
            return story
        time.sleep(0.05)
    raise AssertionError("still working")


def test_pieces_fit_the_limit_and_cut_in_the_pause():
    samples = speech(60, quiet=[(5.0, 5.8), (15.0, 15.6), (20.0, 20.2), (35.0, 35.6)])
    pieces = audio.split_on_pauses(samples)
    assert pieces[0][0] == 0 and pieces[-1][1] == len(samples)
    assert all(a[1] == b[0] for a, b in zip(pieces, pieces[1:]))
    assert all(1 <= (b - a) / 16000 <= 28 for a, b in pieces)
    assert 15.0 <= pieces[0][1] / 16000 <= 15.6
    assert 35.0 <= pieces[1][1] / 16000 <= 35.6


def test_captions_pair_up_sentence_by_sentence():
    lines = audio.caption_lines(10, 20, "एक दो। तीन चार।", "One two. Three four.")
    assert [(c["native"], c["english"]) for c in lines] == [("एक दो।", "One two."), ("तीन चार।", "Three four.")]
    assert lines[0]["start"] == 10 and lines[0]["end"] == lines[1]["start"] and lines[1]["end"] == 20
    assert len(audio.caption_lines(0, 9, "एक। दो।", "Only one.")) == 1
    uneven = audio.caption_lines(0, 20, "Aaaa. Bb. Bb. Cccc.", "Aaaa. Bbbbbb. Cccc.")
    assert [(c["native"], c["english"]) for c in uneven] == [
        ("Aaaa.", "Aaaa."), ("Bb. Bb.", "Bbbbbb."), ("Cccc.", "Cccc.")]
    assert audio.caption_lines(0, 9, "", "Heard.")[0]["end"] == 9


@pytest.mark.parametrize("seconds", [1, 27.9, 28.1, 29, 57, 180])
def test_every_length_splits_cleanly(seconds):
    pieces = audio.split_on_pauses(speech(seconds))
    assert all(0 < b - a <= 28 * 16000 for a, b in pieces)
    assert pieces[-1][1] == int(seconds * 16000)


@pytest.mark.parametrize("language", ["te-IN", "hi-IN", "ta-IN", "bn-IN"])
def test_story_reply_and_archive(client, family, language):
    kid, elder = family(language)
    daily = client.get(elder).json()["prompts"]
    assert [p["kind"] for p in daily] == ["daily"]
    assert len(client.get(elder).json()["prompts"]) == 1  # asking twice does not add another

    assert record(client, elder, prompt_id=daily[0]["id"]).status_code == 200
    story = finished(client, kid)
    assert story["status"] == "ready" and story["question"] and len(story["captions"]) == 2
    assert client.get(elder).json()["prompts"] == []

    assert client.post(f"{kid}/hear", files={"audio": audio.write_wav(speech(3))}).json()["text"]
    sent = client.post(f"{kid}/messages", json={"text": "Who drove?", "story_id": story["id"]}).json()["id"]
    assert client.get(elder).json()["prompts"][0]["id"] == sent
    assert client.get(f"{elder}/audio/prompt/{sent}").content[:4] == b"RIFF"
    part = client.get(f"{kid}/audio/story/{story['id']}", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206  # needed for seeking, and by Safari


def test_every_step_can_be_spoken(app, client, family, monkeypatch):
    from guide import GUIDE
    from languages import LANGUAGES
    keys = set(GUIDE["te-IN"])
    assert set(GUIDE) == set(LANGUAGES) and all(set(lines) == keys for lines in GUIDE.values())

    said = []
    speak = app.ai.speak
    monkeypatch.setattr(app.ai, "speak", lambda text, *a: said.append(text) or speak(text, *a))
    kid, elder = family("te-IN")
    for _ in range(2):  # the second time comes from the saved copy
        for key in keys:
            assert client.get(f"{elder}/guide/{key}").content[:4] == b"RIFF"
    assert len(said) == len(keys) and not any("{kid}" in text for text in said)
    assert client.get(f"{elder}/guide/nonsense").status_code == 404
    assert client.get(f"{kid}/guide/sent").status_code == 403


@pytest.mark.parametrize("language, reply, polite", [
    ("hi-IN", "क्या आप रोई थीं?", True), ("hi-IN", "क्या तुम रोई थीं?", False),
    ("hi-IN", "तू कहाँ है?", False), ("hi-IN", "आपने तूफ़ान देखा?", True),
    ("ta-IN", "நீங்க அழுதீங்களா?", True), ("ta-IN", "நீ அழுதியா?", False),
    ("te-IN", "మీరు నీళ్ళు తాగారా?", True), ("te-IN", "నీ ఊరు ఏది?", False),
])
def test_familiar_words_never_reach_an_elder(language, reply, polite):
    from types import SimpleNamespace as Obj
    from sarvam import Sarvam
    ai = Sarvam("test")
    ai._call = lambda *a, **k: Obj(choices=[Obj(message=Obj(content=reply), finish_reason="stop")])
    family = {"language": language, "voice": "Female", "elder_gender": "Female", "elder_name": "Nani"}
    if polite:
        assert ai.chat_translate("x", family) == reply
    else:
        with pytest.raises(ValueError):
            ai.chat_translate("x", family)


def test_every_question_is_written_in_every_language():
    from languages import LANGUAGES
    from questions import QUESTIONS
    assert all(set(q) == {"en", *LANGUAGES} and all(q.values()) for q in QUESTIONS)


def test_families_cannot_reach_each_other(client, family):
    kid, elder = family()
    record(client, elder)
    story = finished(client, kid)["id"]
    other_kid, other_elder = family()
    prompt = client.get(elder).json()["prompts"][0]["id"]
    assert client.get(f"{other_kid}/audio/story/{story}").status_code == 404
    assert client.get(f"{other_elder}/audio/prompt/{prompt}").status_code == 404
    assert record(client, other_elder, prompt_id=prompt).status_code == 404
    assert client.post(f"{other_kid}/messages", json={"text": "x", "story_id": story}).status_code == 404
    assert client.get("/api/f/nonsense").status_code == 404


def test_each_link_only_does_its_own_job(client, family):
    kid, elder = family()
    assert record(client, kid).status_code == 403
    assert client.post(f"{elder}/messages", json={"text": "hi"}).status_code == 403
    assert "elder_link" not in client.get(elder).json()
    assert kid.split("/")[-1] not in client.get(elder).text


def test_bad_recordings_are_refused(client, family):
    _, elder = family()
    for data in (b"", b"not audio", audio.write_wav(speech(0.2)), audio.write_wav(speech(200))):
        assert client.post(f"{elder}/stories", files={"audio": data}).status_code == 400


def test_a_failure_keeps_the_recording_and_can_be_retried(app, client, family, monkeypatch):
    kid, elder = family()

    def broken(*args):
        raise app.SarvamError("Your Sarvam credits have run out.")

    monkeypatch.setattr(app.ai, "listen", broken)
    record(client, elder)
    story = finished(client, kid)
    assert story["status"] == "failed" and "credits" in story["error"]
    assert client.get(f"{kid}/audio/story/{story['id']}").status_code == 200
    monkeypatch.undo()
    assert client.post(f"{kid}/stories/{story['id']}/retry").status_code == 200
    assert finished(client, kid)["status"] == "ready"


def test_a_missing_title_does_not_lose_the_story(app, client, family, monkeypatch):
    kid, elder = family()
    monkeypatch.setattr(app.ai, "describe", lambda *a: 1 / 0)
    record(client, elder)
    assert finished(client, kid)["status"] == "ready"


def test_daily_limit(app, client, family, monkeypatch):
    kid, _ = family()
    monkeypatch.setattr(app, "DAILY_LIMIT", 1)
    assert client.post(f"{kid}/messages", json={"text": "one"}).status_code == 200
    assert client.post(f"{kid}/messages", json={"text": "two"}).status_code == 429


def word_when(client, kid, status):
    for _ in range(100):
        words = client.get(kid).json()["words"]
        if words and words[0]["status"] == status:
            return words[0]
        time.sleep(0.05)
    raise AssertionError(f"no word became {status}")


@pytest.mark.parametrize("language", ["te-IN", "hi-IN", "ta-IN", "bn-IN"])
def test_a_word_is_found_asked_and_explained(client, family, language):
    kid, elder = family(language)
    record(client, elder)
    word = word_when(client, kid, "found")
    assert word["word"] in word["line"] and word["end"] > word["start"] and word["meaning"] is None

    assert client.post(f"{kid}/words/{word['id']}/ask", json={"word": word["word"]}).status_code == 200
    assert client.post(f"{kid}/words/{word['id']}/ask", json={"word": word["word"]}).status_code == 409
    prompt = client.get(elder).json()["prompts"][0]
    assert prompt["kind"] == "word" and word["word"] in prompt["native"]
    record(client, elder, prompt_id=prompt["id"])
    word = word_when(client, kid, "explained")
    assert word["meaning"] and word["answer_id"] != word["story_id"]
    assert len(client.get(kid).json()["words"]) == 1  # an explanation is not searched for more words


def test_an_unclear_or_skipped_answer_can_be_asked_again(app, client, family, monkeypatch):
    kid, elder = family()
    record(client, elder)
    word = word_when(client, kid, "found")
    ask = lambda: client.post(f"{kid}/words/{word['id']}/ask", json={"word": word["word"]})
    ask()
    client.post(f"{elder}/prompts/{client.get(elder).json()['prompts'][0]['id']}/done")
    assert word_when(client, kid, "found")
    monkeypatch.setattr(app.ai, "explain", lambda *a: None)
    ask()
    record(client, elder, prompt_id=client.get(elder).json()["prompts"][0]["id"])
    assert word_when(client, kid, "found")["answer_id"]


def test_a_failed_question_leaves_the_word_waiting(app, client, family, monkeypatch):
    kid, elder = family()
    record(client, elder)
    word = word_when(client, kid, "found")

    def broken(*args):
        raise app.SarvamError("busy")

    monkeypatch.setattr(app.ai, "speak", broken)
    assert client.post(f"{kid}/words/{word['id']}/ask", json={"word": "x"}).status_code == 502
    assert word_when(client, kid, "found")


def test_a_misheard_word_can_be_added_by_hand(client, family):
    kid, elder = family()
    record(client, elder)
    story = finished(client, kid)
    new = {"story_id": story["id"], "line": 0, "word": "गाँव"}
    assert client.post(f"{kid}/words", json=new).status_code == 200
    assert client.post(f"{kid}/words", json=new | {"line": 99}).status_code == 404
    assert client.post(f"{elder}/words", json=new).status_code == 403
    other_kid, _ = family()
    assert client.post(f"{other_kid}/words", json=new).status_code == 404
    word = client.get(kid).json()["words"][0]["id"]
    assert client.post(f"{other_kid}/words/{word}/ask", json={"word": "x"}).status_code == 409
    client.post(f"{kid}/words/{word}/dismiss")
    assert word not in [w["id"] for w in client.get(kid).json()["words"]]


def test_made_up_words_are_dropped():
    from sarvam import Sarvam
    ai = Sarvam("test")
    ai._json = lambda *a: {"words": [{"word": "రోలు", "line": 0, "guess": "a stone"},
                                     {"word": "తిరగలి", "line": 0, "guess": "not in the line"},
                                     {"word": "రోలు", "line": 7, "guess": "no such line"}]}
    assert [w["word"] for w in ai.find_words(["రోలు లో దంచేది."], "te-IN")] == ["రోలు"]


def test_a_story_waits_for_the_page_on_vercel(app, client, family, monkeypatch):
    monkeypatch.setattr(app.storage, "ON_VERCEL", True)
    kid, elder = family()
    story = record(client, elder).json()["id"]
    time.sleep(0.3)
    assert client.get(kid).json()["stories"][0]["status"] == "working"
    assert client.post(f"{family()[0]}/stories/{story}/work").status_code == 404
    assert client.post(f"{kid}/stories/{story}/work").status_code == 200
    assert client.get(kid).json()["stories"][0]["status"] == "ready"


def test_a_story_is_only_worked_on_once(app, client, family, monkeypatch):
    monkeypatch.setattr(app.storage, "ON_VERCEL", True)
    kid, elder = family()
    story = record(client, elder).json()["id"]
    runs = []
    monkeypatch.setattr(app, "process", runs.append)
    for _ in range(2):
        client.post(f"{elder}/stories/{story}/work")
    assert runs == [story]
    with app.db() as con:  # the server died half way, a while ago
        con.execute("UPDATE stories SET claimed_at='2020-01-01T00:00:00+00:00' WHERE id=?", (story,))
    client.post(f"{kid}/stories/{story}/work")
    assert runs == [story, story]


def test_the_longest_recording_fits_through_vercel(client, family):
    _, elder = family()
    recording = audio.write_wav(speech(audio.MAX_SECONDS + 1))
    assert len(recording) + 2000 < 4_500_000
    assert client.post(f"{elder}/stories", files={"audio": recording}).status_code == 200


def test_without_a_database_vercel_says_what_to_do(app, client, monkeypatch):
    monkeypatch.setattr(app, "db", app.storage.Missing().db)
    assert client.get("/").status_code == 200
    answer = client.post("/api/sample")
    assert answer.status_code == 503 and "Storage" in answer.json()["detail"]
