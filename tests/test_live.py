"""The live call: a page that sends sound, and what comes back, with the sample sentences of practice mode."""
import json
import time
from contextlib import asynccontextmanager

import pytest

from live import yes_or_no
from sarvam import PracticeEar
from test_app import app, client, family  # noqa: F401

SECOND = bytes(32000)


def until(page, kind):
    seen = []
    for _ in range(40):
        seen.append(page.receive_json())
        assert seen[-1]["type"] not in ("problem", "stopped"), seen[-1]
        if seen[-1]["type"] == kind:
            return seen[-1]
    raise AssertionError(seen)


def talk(page, seconds=3):
    for _ in range(seconds):
        page.send_bytes(SECOND)


@pytest.fixture
def call(app, client, family, monkeypatch):  # noqa: F811
    def make(sentences):
        @asynccontextmanager
        async def live(language, terms=()):
            yield PracticeEar(sentences)
        monkeypatch.setattr(app.ai, "live", live)
        return client.websocket_connect(f"{kid}/live")
    kid, elder = family("te-IN")
    make.kid, make.elder = kid, elder
    return make


STORY = "ఎంత వాన పడిందంటే, పెళ్ళివారు ఎడ్లబండిలో వచ్చారు."


def test_a_whole_lesson_happens_on_one_call(app, client, call):  # noqa: F811
    with call([STORY, "ఎద్దులు లాగే బండి అది.", "How lovely!", "అవును.", "అవునండి.", "ఆ, అవును."]) as page:
        until(page, "ready")
        talk(page)
        assert until(page, "line")["who"] == "elder"
        assert until(page, "translated")["text"].startswith("It rained so hard")
        assert until(page, "word")["word"] == "ఎడ్లబండి"
        page.send_text(json.dumps({"ask": "ఎడ్లబండి"}))
        assert until(page, "voice")["clips"]
        talk(page)
        assert until(page, "translated")["about"] == "ఎడ్లబండి"
        talk(page)  # the grandchild talks: Nani hears it in Telugu, and her explanation is kept
        assert until(page, "line")["who"] == "kid"
        stories = until(page, "saved")["stories"]
        assert len(stories) == 2
        for _ in range(50):
            word = client.get(call.kid).json()["words"][0]
            if word["stage"] == "checking":
                break
            time.sleep(0.05)
        assert word["status"] == "explained" and word["meaning"] and word["clip_start"] is not None

        for kind in ("spelling", "form", "meaning"):  # she says yes, and presses nothing
            page.send_text('{"checks":true}')
            while not (waiting := until(page, "checks")["checks"]) or waiting[0]["kind"] != kind:
                pass
            page.send_text(json.dumps({"check": waiting[0]["id"]}))
            while len(until(page, "voice")["clips"]) != 3:
                pass
            talk(page)
            assert until(page, "answer")["yes"] is True
        page.send_text('{"end":true}')
        until(page, "ended")
    word = client.get(call.kid).json()["words"][0]
    assert word["approved_at"] and word["meaning_ok_at"]
    heard = client.get(f"{call.kid}/audio/story/{stories[0]}")
    assert heard.status_code == 200 and 90_000 < len(heard.content) < 130_000  # her sentence, and nothing else


def test_hanging_up_keeps_her_story_but_not_the_grandchild(client, call):  # noqa: F811
    with call(["How are you?", STORY]) as page:
        until(page, "ready")
        talk(page, 6)
        until(page, "word")
    for _ in range(50):
        stories = client.get(call.kid).json()["stories"]
        if stories:
            break
        time.sleep(0.05)
    assert len(stories) == 1 and stories[0]["seconds"] < 4.5


def test_nobody_is_heard_before_she_agrees(client, call):  # noqa: F811
    client.post(f"{call.kid}/consent", json={"yes": False})
    with call([STORY]) as page:
        assert "not agreed" in page.receive_json()["text"]
    assert client.get(f"{call.kid}/guide/consent_call").content[:4] == b"RIFF"
    assert client.post(f"{call.kid}/consent", json={"yes": True}).status_code == 403
    assert client.post(f"{call.kid}/consent", json={"yes": True, "on_call": True}).status_code == 200
    with call([STORY]) as page:
        until(page, "ready")


def test_only_the_grandchilds_link_opens_a_call(client, call):  # noqa: F811
    with client.websocket_connect(f"{call.elder}/live") as page:
        assert page.receive_json()["type"] == "stopped"


@pytest.mark.parametrize("language, text, meant", [
    ("te-IN", "అవును.", True), ("te-IN", "ఆ, సరిగ్గా అదే", True), ("te-IN", "కాదు కాదు", False),
    ("te-IN", "అవును, కాదు", None), ("te-IN", "మా ఇంట్లో ఉండేది", None),
    ("hi-IN", "हाँ बेटा", True), ("hi-IN", "नहीं", False), ("ta-IN", "ஆமாம்", True), ("ta-IN", "இல்லை", False),
    ("bn-IN", "হ্যাঁ, ঠিক", True), ("bn-IN", "না", False),
])
def test_a_spoken_yes_or_no(language, text, meant):
    assert yes_or_no(text, language) is meant
