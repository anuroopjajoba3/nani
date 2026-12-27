"""Who may be recorded, and by whose word. The pages only ask. What the server does on its own is tested here, by calling
it directly, as somebody could who wants to get round a page. Nothing leaves this computer."""
import re
import threading

import pytest

import audio
import live
from sarvam import Practice
from test_app import app, client, family, finished, record, speech  # noqa: F401
from test_live import QUIET, STORY, call  # noqa: F401
from test_two_students import nani  # noqa: F401


@pytest.fixture
def new_family(client):  # noqa: F811
    """A family in which nobody has agreed to anything yet."""
    def make(language="te-IN"):
        kid = "/api/f" + client.post("/api/families", json={
            "elder_name": "Nani", "elder_gender": "Female", "kid_name": "Ammu", "language": language, "voice": "Female"}).json()["kid_link"][2:]
        return kid, elder_of(client, kid)
    return make


def elder_of(client, kid):  # noqa: F811
    return "/api/f" + client.get(kid).json()["elder_link"][2:]


def says(client, link, yes, on_call=False):  # noqa: F811
    return client.post(f"{link}/consent", json={"yes": yes, "on_call": on_call}).status_code


def asked_on_a_call(client, kid):  # noqa: F811
    return client.get(f"{kid}/guide/consent_call").status_code


def browser(app):  # noqa: F811
    """Another phone or computer, with cookies of its own."""
    from fastapi.testclient import TestClient
    return TestClient(app.app)


# ---- Every request the app answers, and whose agreement it needs ----

NOBODY, ELDER, KID, BOTH = (), ("consent_at",), ("kid_consent_at",), ("consent_at", "kid_consent_at")
RULES = {
    # Pages, and what does not touch a voice
    "GET /": NOBODY, "GET /k/{token}": NOBODY, "GET /n/{token}": NOBODY, "GET /c/{token}": NOBODY, "GET /call/{token}": NOBODY,
    "GET /test": NOBODY, "GET /api/config": NOBODY, "GET /api/results": NOBODY, "POST /api/families": NOBODY, "POST /api/sample": NOBODY,
    "GET /api/f/{token}": NOBODY, "POST /api/f/{token}/consent": NOBODY, "POST /api/f/{token}/consent/mine": NOBODY,
    "GET /api/f/{token}/guide/{key}": NOBODY,  # she has to hear the question before she can agree
    # New sound
    "POST /api/f/{token}/stories": ELDER, "WS /api/f/{token}/live": BOTH, "POST /api/f/{token}/hear": KID,
    "POST /api/f/{token}/words/{word_id}/tries": KID,
    # What she said goes to Sarvam once more, or she is asked for more
    "POST /api/f/{token}/stories/{story_id}/work": ELDER, "POST /api/f/{token}/stories/{story_id}/retry": ELDER,
    "POST /api/f/{token}/words/{word_id}/work": ELDER, "POST /api/f/{token}/words/{word_id}/ask": ELDER,
    "POST /api/f/{token}/words/{word_id}/check": ELDER, "POST /api/f/{token}/words/{word_id}/use": ELDER,
    "POST /api/f/{token}/words/{word_id}/question": ELDER,
    # Only what is already kept
    "POST /api/f/{token}/messages": NOBODY,  # what the grandchild typed
    "POST /api/f/{token}/prompts/{prompt_id}/done": NOBODY, "POST /api/f/{token}/prompts/{prompt_id}/answer": NOBODY,
    "POST /api/f/{token}/words": NOBODY, "POST /api/f/{token}/words/{word_id}/dismiss": NOBODY,
    "POST /api/f/{token}/words/{word_id}/list": NOBODY, "POST /api/f/{token}/words/{word_id}/asked": NOBODY,
    "POST /api/f/{token}/words/{word_id}/missed": NOBODY, "POST /api/f/{token}/tries/{try_id}/send": NOBODY,
    "POST /api/f/{token}/tries/{try_id}/verdict": NOBODY, "GET /api/f/{token}/stories/{story_id}/report": NOBODY,
    "GET /api/f/{token}/stories/{story_id}/clip": NOBODY, "GET /api/f/{token}/audio/{kind}/{item_id}": NOBODY,
    # Deleting must always work
    "DELETE /api/f/{token}/stories/{story_id}": NOBODY, "DELETE /api/f/{token}/words/{word_id}": NOBODY,
    "DELETE /api/f/{token}/tries/{try_id}": NOBODY, "DELETE /api/f/{token}": NOBODY,
}


def test_every_route_has_a_rule(app):  # noqa: F811
    """Whoever adds a route has to decide here whose agreement it needs."""
    found = {f"{method} {r.path}" for r in app.app.routes if hasattr(r, "path") and not r.path.startswith("/static")
             for method in ((r.methods - {"HEAD"}) if getattr(r, "methods", None) else ["WS"])}
    assert found == set(RULES)


@pytest.mark.parametrize("route", [r for r, needs in RULES.items() if needs and r.startswith("POST")])
@pytest.mark.parametrize("missing", ["consent_at", "kid_consent_at"])
def test_the_server_refuses_without_agreement_and_sends_nothing(app, client, nani, route, missing):  # noqa: F811
    word, story = nani.teach(), 1
    with app.db() as con:
        con.execute(f"UPDATE families SET {missing}=NULL")
        con.execute("UPDATE stories SET status='failed' WHERE id=1")
        con.execute("UPDATE words SET question=NULL, finished_at=NULL")
    sent = []
    for name in dir(app.ai):
        if not name.startswith("_") and callable(getattr(app.ai, name)):
            setattr(app.ai, name, lambda *a, _name=name, **k: sent.append(_name) or 1 / 0)
    path = route.split(" ")[1].replace("{word_id}", str(word["id"])).replace("{story_id}", str(story))
    link = nani.elder if route.endswith("/stories") else nani.kid
    sound = route.endswith(("/stories", "/hear", "/tries"))
    ask = {"files": {"audio": audio.write_wav(speech(2))}} if sound else {"json": {"word": "రోలు"}}
    kept_before = count(app)
    try:
        answer = client.post(path.replace("/api/f/{token}", link), **ask)
    except ZeroDivisionError:  # it got as far as Sarvam
        answer = None
    if missing in RULES[route]:
        assert answer is not None and answer.status_code == 403 and "agreed" in answer.json()["detail"], answer and answer.text
        assert not sent and count(app) == kept_before
    else:
        assert answer is None or answer.status_code != 403, answer.text


def count(app):  # noqa: F811
    with app.db() as con:
        return [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("stories", "tries", "prompts", "words")]


@pytest.mark.parametrize("missing", ["consent_at", "kid_consent_at"])
def test_a_call_needs_both_of_them(app, client, call, missing):  # noqa: F811
    with app.db() as con:
        con.execute(f"UPDATE families SET {missing}=NULL")
    with call() as page:
        m = page.hear()
        assert m["type"] == "stopped" and "agreed" in m["text"]


# ---- The sample family ----

def test_looking_at_the_sample_is_not_agreeing_to_be_recorded(app, client):  # noqa: F811
    kid = "/api/f" + client.post("/api/sample").json()["kid_link"][2:]
    elder, state = elder_of(client, kid), client.get(kid).json()
    assert state["sample"] and state["consent_at"] is None and state["kid_consent_at"] is None
    assert record(client, elder, seconds=2).status_code == 403
    assert client.post(f"{kid}/hear", files={"audio": audio.write_wav(speech(2))}).status_code == 403
    approved = next(w for w in state["words"] if w["stage"] == "approved")
    assert client.post(f"{kid}/words/{approved['id']}/tries", files={"audio": audio.write_wav(speech(1))}).status_code == 403
    with client.websocket_connect(f"{kid}/live") as page:
        assert page.receive_json()["type"] == "stopped"
    # Everything that is there to look at still opens.
    story = state["stories"][0]["id"]
    for path in (f"/audio/story/{story}", f"/stories/{story}/report", f"/stories/{story}/clip?start=0&end=1"):
        assert client.get(kid + path).status_code == 200
    # Once a visitor agrees for themselves, they can record.
    assert says(client, elder, True) == 200 and record(client, elder, seconds=2).status_code == 200


def test_an_agreement_that_no_visitor_gave_is_taken_out_of_older_samples(app, client, family):  # noqa: F811
    """The app used to give every sample family an agreement. Those families are still in its database."""
    old, agreed = ("/api/f" + client.post("/api/sample").json()["kid_link"][2:] for _ in range(2))
    says(client, elder_of(client, agreed), True)
    real, _ = family()
    with app.db() as con:
        con.execute("UPDATE families SET consent_at='2026-12-26T00:00:00+00:00' WHERE sample=1 AND consent_at IS NULL")
        con.execute("UPDATE families SET consent_how=NULL WHERE sample=0")  # a real family from before this was kept
    if hasattr(app.kept, "pool"):
        app.kept.pool.close()
        app.kept.pool = None  # so that it starts again
    else:
        app.storage.Folder(app.DATA)
    assert [bool(client.get(kid).json()["consent_at"]) for kid in (old, agreed, real)] == [False, True, True]


# ---- Who can agree, and who can take it back ----

def test_each_of_them_agrees_only_for_themselves(client, new_family):  # noqa: F811
    kid, elder = new_family()
    assert says(client, kid, True) == 403
    assert client.post(f"{elder}/consent/mine", json={"yes": True}).status_code == 403
    assert client.post(f"{kid}/consent/mine", json={"yes": True}).status_code == 200
    state = client.get(kid).json()
    assert state["kid_consent_at"] and state["consent_at"] is None  # the one is not the other
    assert says(client, elder, True) == 200
    client.post(f"{kid}/consent/mine", json={"yes": False})
    state = client.get(kid).json()
    assert state["consent_at"] and state["kid_consent_at"] is None


def test_a_spoken_yes_needs_the_question_first_and_counts_once(app, client, new_family):  # noqa: F811
    kid, _ = new_family()
    assert says(client, kid, True, on_call=True) == 403  # nobody has asked her
    assert asked_on_a_call(client, kid) == 200
    assert says(client, kid, True, on_call=True) == 200
    assert client.get(kid).json()["consent_how"] == "call"
    assert says(client, kid, False) == 200
    assert says(client, kid, True, on_call=True) == 403  # that question was answered. She has to be asked again
    asked_on_a_call(client, kid)
    with app.db() as con:
        con.execute("UPDATE families SET consent_asked_at='2026-12-01T00:00:00+00:00'")
    assert says(client, kid, True, on_call=True) == 403  # asked too long ago


def test_a_spoken_no_holds_for_the_rest_of_the_day(app, client, new_family):  # noqa: F811
    kid, elder = new_family()
    says(client, elder, True)
    assert says(client, kid, False, on_call=True) == 200
    state = client.get(kid).json()
    assert state["consent_at"] is None and state["consent_how"] is None and state["stopped_by"] == "call" and "another day" in state["obstacle"]
    assert record(client, elder, seconds=2).status_code == 403
    # The grandchild is the only witness, so asking her once more, or taking her page, cannot turn it into a yes.
    for _ in range(2):
        asked_on_a_call(client, kid)
        assert says(client, kid, True, on_call=True) == says(client, elder, True) == 403
        assert says(client, kid, False) == 200 and client.get(kid).json()["stopped_by"] == "call"  # nor can a stop of their own
    with app.db() as con:
        con.execute("UPDATE families SET stopped_at='2026-12-01T10:00:00+00:00'")
    assert client.get(kid).json()["obstacle"] is None
    asked_on_a_call(client, kid)
    assert says(client, kid, True, on_call=True) == 200 and client.get(kid).json()["consent_how"] == "call"


def test_a_no_in_the_sample_says_how_a_visitor_can_go_on(client, new_family):  # noqa: F811
    for link, sample in ((client.post("/api/sample").json()["kid_link"], True), (new_family()[0], False)):
        kid = f"/api/f/{link.split('/')[-1]}"
        assert says(client, kid, False, on_call=True) == 200
        assert ("open a new sample family" in client.get(kid).json()["obstacle"]) is sample


def test_a_no_on_her_page_is_stronger_than_one_on_a_call(app, client, new_family):  # noqa: F811
    kid, elder = new_family()
    says(client, kid, False, on_call=True)
    hers = browser(app)
    assert says(hers, elder, False) == 200 and client.get(kid).json()["stopped_by"] == "page"
    assert says(client, elder, True) == 403 and says(hers, elder, True) == 200


def test_the_grandchild_cannot_undo_her_stop(app, client, new_family):  # noqa: F811
    kid, elder = new_family()
    hers, theirs = browser(app), browser(app)
    assert says(hers, elder, True) == says(hers, elder, False) == 200
    # The grandchild has both links. None of these may switch the recording on again.
    assert says(theirs, kid, True) == 403
    asked_on_a_call(theirs, kid)
    assert says(theirs, kid, True, on_call=True) == 403
    assert says(theirs, elder, True) == 403 and says(theirs, elder, True, on_call=True) == 403
    for link in (kid, elder):  # nor can a stop of their own take the place of hers
        assert says(theirs, link, False) == 200
        asked_on_a_call(theirs, kid)
        assert says(theirs, kid, True, on_call=True) == 403 and says(theirs, elder, True) == 403
    assert "another phone" in theirs.get(elder).json()["obstacle"] and "their own page" in theirs.get(kid).json()["obstacle"]
    assert record(theirs, elder, seconds=2).status_code == 403
    # She can, where she stopped it.
    assert hers.get(elder).json()["obstacle"] is None
    assert says(hers, elder, True) == 200 and client.get(kid).json()["consent_at"]


def test_she_can_start_again_after_the_grandchild_stopped_it(client, new_family):  # noqa: F811
    kid, elder = new_family()
    says(client, elder, True), says(client, kid, False)
    assert client.get(kid).json()["stopped_by"] == "grandchild"
    asked_on_a_call(client, kid)
    assert says(client, kid, True, on_call=True) == 200
    says(client, kid, False)
    assert says(client, elder, True) == 200


def test_the_cookie_is_only_for_her_page_and_no_script_can_read_it(app, new_family):  # noqa: F811
    _, elder = new_family()
    answer = browser(app).post(f"{elder}/consent", json={"yes": False}).headers["set-cookie"]
    assert "HttpOnly" in answer and "SameSite=strict" in answer.replace("Strict", "strict") and f"Path={elder}" in answer
    value = re.match(r"nani_browser=([^;]+)", answer)[1]
    with app.db() as con:
        assert value not in str([tuple(r) for r in con.execute("SELECT * FROM families").fetchall()])


# ---- A recording that is already under way ----

def test_a_recording_that_arrives_after_she_stopped_is_not_kept(app, client, family, monkeypatch):  # noqa: F811
    kid, elder = family()
    save = app.save_audio

    def slowly(*args):  # she stops while the recording is still being saved
        name = save(*args)
        assert says(client, elder, False) == 200
        return name
    monkeypatch.setattr(app, "save_audio", slowly)
    assert record(client, elder).status_code == 403
    assert client.get(kid).json()["stories"] == [] and not recordings(app)


def test_a_practice_recording_that_arrives_too_late_is_not_kept(app, client, nani, monkeypatch):  # noqa: F811
    word, before = nani.teach(), len(recordings(app))
    save = app.save_audio

    def slowly(*args):
        name = save(*args)
        client.post(f"{nani.kid}/consent/mine", json={"yes": False})
        return name
    monkeypatch.setattr(app, "save_audio", slowly)
    answer = client.post(f"{nani.kid}/words/{word['id']}/tries", files={"audio": audio.write_wav(speech(1))})
    assert answer.status_code == 403 and len(recordings(app)) == before


def recordings(app):  # noqa: F811
    if hasattr(app.kept, "audio"):
        return [p.name for p in app.kept.audio.iterdir() if not p.name.startswith("guide-")]
    with app.kept.connection() as con:
        return [r[0] for r in con.execute("SELECT name FROM audio WHERE name NOT LIKE 'guide-%'").fetchall()]


def test_nothing_more_goes_to_sarvam_once_she_has_stopped(app, client, family, monkeypatch):  # noqa: F811
    kid, elder = family()
    after = []

    def listen(*args, **kwargs):
        with app.db() as con:
            con.execute("UPDATE families SET consent_at=NULL")
        return Practice.listen(app.ai, *args, **kwargs)
    monkeypatch.setattr(app.ai, "listen", listen)
    for name in ("describe", "find_words", "explain", "spellings", "read_back"):
        monkeypatch.setattr(app.ai, name, lambda *a, _name=name: after.append(_name))
    record(client, elder)
    story = finished(client, kid)
    assert story["status"] == "failed" and "agreed" in story["error"] and after == []
    monkeypatch.undo()
    assert client.post(f"{kid}/stories/{story['id']}/retry").status_code == 403
    assert says(client, elder, True) == 200
    assert client.post(f"{kid}/stories/{story['id']}/retry").status_code == 200  # her recording was safe all along
    assert finished(client, kid)["status"] == "ready"


@pytest.fixture
def quickly(monkeypatch):
    monkeypatch.setattr(live, "LOOK_EVERY", 0.1)


@pytest.mark.parametrize("who", ["elder", "kid"])
def test_a_call_ends_when_either_of_them_stops_it(app, client, call, quickly, who):  # noqa: F811
    with call() as page:
        page.until("ready")
        page.turn("elder")
        page.say(STORY)
        page.until("word")
        link, path = (call.elder, "/consent") if who == "elder" else (call.kid, "/consent/mine")
        assert client.post(link + path, json={"yes": False}).status_code == 200
        page.socket.send_bytes(QUIET)
        assert "agreed" in page.until("stopped")["text"]
    stories = client.get(call.kid).json()["stories"]
    if who == "elder":  # what was not saved yet is gone
        assert stories == [] and not recordings(app)
    else:  # she still agrees, so what she said is kept
        assert len(stories) == 1


def test_nothing_more_of_a_call_goes_to_sarvam_once_she_has_stopped_it(app, client, call, quickly, monkeypatch):  # noqa: F811
    """She stops while the AI is looking for old words. The translation that would come next is not asked for."""
    asked, stopped = [], threading.Event()

    def find_words(*args):
        asked.append("find_words")
        with app.db() as con:
            con.execute("UPDATE families SET consent_at=NULL")
        stopped.wait(1.5)
        return []
    monkeypatch.setattr(app.ai, "find_words", find_words)
    monkeypatch.setattr(app.ai, "to_english", lambda *a, **k: asked.append("to_english") or "x")
    with call() as page:
        page.until("ready")
        page.turn("elder")
        page.say(STORY)
        assert page.until("stopped")["who"] == "elder"
    assert asked == ["find_words"] and client.get(call.kid).json()["stories"] == []


def test_a_silent_page_does_not_keep_a_stopped_call_open(app, client, call, quickly):  # noqa: F811
    with call() as page:
        page.until("ready")
        says(client, call.elder, False)
        page.until("stopped")  # without sending anything at all


# ---- What Sarvam may be sent ----

def test_no_voice_goes_to_sarvam_before_the_account_is_set_up(app, client, family, monkeypatch):  # noqa: F811
    kid, elder = family()
    monkeypatch.setattr(app, "ready", lambda: False)
    sound = {"files": {"audio": audio.write_wav(speech(2))}}
    assert client.post(f"{kid}/hear", **sound).status_code == client.post(f"{elder}/stories", **sound).status_code == 503
    assert client.post(f"{kid}/messages", json={"text": "How are you?"}).status_code == 503
    with client.websocket_connect(f"{kid}/live") as page:
        assert "Sarvam account" in page.receive_json()["text"]


# ---- Deleting ----

def test_deleting_a_family_leaves_no_sound_behind(app, client, nani):  # noqa: F811
    word = nani.teach()
    client.post(f"{nani.kid}/words/{word['id']}/tries", files={"audio": audio.write_wav(speech(1))})
    with app.db() as con:
        family_id = con.execute("SELECT id FROM families").fetchone()[0]
    app.save_audio(family_id, b"RIFF left behind by a server that stopped before it could write this down")
    assert recordings(app) and client.delete(nani.kid).status_code == 200
    assert recordings(app) == []


def test_deleting_one_family_does_not_touch_another(app, client, family):  # noqa: F811
    (kid, elder), (other, theirs) = family(), family()
    for link in (elder, theirs):
        record(client, link, seconds=2)
    finished(client, kid), finished(client, other)
    clip = client.get(f"{theirs}/guide/talk").content
    made = []
    app.ai.speak = lambda *a: made.append(a) or clip
    assert client.delete(kid).status_code == 200
    story = client.get(other).json()["stories"][0]
    assert client.get(f"{other}/audio/story/{story['id']}").status_code == 200
    assert client.get(f"{theirs}/guide/talk").content == clip and not made  # the same spoken lines serve both


def test_deleting_a_sample_keeps_the_spoken_lines_that_all_samples_share(app, client):  # noqa: F811
    kid = "/api/f" + client.post("/api/sample").json()["kid_link"][2:]
    clip = client.get(f"{kid}/guide/consent_call").content
    assert client.delete(kid).status_code == 200
    again = "/api/f" + client.post("/api/sample").json()["kid_link"][2:]
    app.ai.speak = lambda *a: 1 / 0
    assert client.get(f"{again}/guide/consent_call").content == clip
