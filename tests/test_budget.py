"""What may be spent, and that nothing gets past it. Sarvam is a stand-in on this computer, so nothing here costs money.

The app uses its real client and its real counters. The stand-in notes what arrives, and the tests work out from that,
on their own, what it would have cost.
"""
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest

import audio
import budget
import sarvam
from sarvam import Sarvam, SarvamError
from standin import OX, StandIn
from test_app import app, client, family, finished, record, speech  # noqa: F401
from test_live import LOUD, QUIET, Page

PUBLISHED = {"minute": 0.49, "letter": {"bulbul:v4-flash": 0.002, "bulbul:v3": 0.003}, "text": 0.002, "in": 10 / 1e6, "out": 25 / 1e6}


@pytest.fixture
def sarvam_(app, monkeypatch):  # noqa: F811
    """The app with its real Sarvam client, which reaches the stand-in."""
    with StandIn() as there:
        monkeypatch.setattr(app, "ai", Sarvam("not-a-real-key", app.purse, there.environment))
        monkeypatch.setattr(app, "ACCOUNT_READY", True)
        monkeypatch.setattr(sarvam, "time", SimpleNamespace(sleep=lambda seconds: None, monotonic=time.monotonic, perf_counter=time.perf_counter))
        monkeypatch.setattr(sarvam, "HURRY", 1000)  # the tests send minutes of sound at once
        yield there


def limit(app, **rupees):  # noqa: F811
    for name, amount in rupees.items():
        app.purse.rupees[f"NANI_RUPEES_{name.upper()}"] = amount


def counted(app, what, period=None):  # noqa: F811
    with app.db() as con:
        row = con.execute("SELECT amount FROM counters WHERE what=? AND period=?", (what, period or budget.today())).fetchone()
    return row[0] if row else 0


def spent(app, who="all", period=None):  # noqa: F811
    return counted(app, f"rupees/{who}", period) / 1e6


def bill(there):
    """What all that arrived would cost, worked out from the price list and not by the app."""
    rupees = 0
    for path, fields, seconds in there.asked:
        if seconds is not None:
            rupees += math.ceil(seconds) / 60 * PUBLISHED["minute"]
        elif path == "/text-to-speech":
            rupees += len(fields["text"]) * PUBLISHED["letter"][fields["model"]]
        elif "chat" in path:
            rupees += there.usage["prompt_tokens"] * PUBLISHED["in"] + there.usage["completion_tokens"] * PUBLISHED["out"]
        else:
            rupees += len(fields["input"]) * PUBLISHED["text"]
    return (rupees + sum(math.ceil(line["sound"]) / 60 * PUBLISHED["minute"] for line in there.lines)) * 1.18


def wav(seconds=2):
    return audio.write_wav(speech(seconds))


# ---- Counting ----

def test_two_who_ask_at_once_cannot_both_have_the_last_rupee(app):  # noqa: F811
    limit(app, total=100, a_day=10.5, family=1000, visitor=1000)

    def ask(number):
        budget.family.set(number % 3 + 1)
        try:
            app.purse.set_aside(1 / budget.GST)
            return 1
        except budget.OverBudget:
            return 0
    with ThreadPoolExecutor(20) as pool:
        assert sum(pool.map(ask, range(60))) == 10
    # All or nothing: what was refused is not counted anywhere.
    assert spent(app) == spent(app, period="total") == 10 and counted(app, "requests/all") == 10
    assert sum(spent(app, f"family {n}") for n in (1, 2, 3)) == 10


def test_the_first_request_of_a_day_is_held_to_the_limit_too(app):  # noqa: F811
    limit(app, a_day=1)
    with pytest.raises(budget.OverBudget):
        app.purse.set_aside(5)
    assert spent(app) == 0


def test_everything_that_is_sent_is_counted_and_for_the_right_family(app, client, family, sarvam_):  # noqa: F811
    (kid, elder), (other, theirs) = family("te-IN"), family("te-IN")
    record(client, elder, seconds=40)
    assert finished(client, kid)["status"] == "ready"
    until(lambda: sarvam_.count("chat") >= 2)
    client.post(f"{kid}/messages", json={"text": "How are you, Nani?"})
    client.get(theirs)  # today's question is read aloud for the other family
    first, second = (len(sarvam_.asked) - 1, 1)
    assert counted(app, "requests/all") == len(sarvam_.asked) and first > 5
    assert (counted(app, "requests/family 1"), counted(app, "requests/family 2")) == (first, second)
    assert spent(app) == spent(app, period="total") == pytest.approx(bill(sarvam_), abs=0.0001)
    assert spent(app, "family 1") + spent(app, "family 2") == pytest.approx(spent(app))


def until(check, seconds=5):
    for _ in range(seconds * 50):
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("it did not happen")


def test_every_repeat_is_counted(app, family, sarvam_):  # noqa: F811
    sarvam_.trouble["/text-to-speech"].extend([429, 503, 500])
    assert app.ai.speak("నమస్కారం", "te-IN", "Female")[:4] == b"RIFF"
    assert sarvam_.count() == counted(app, "requests/all") == 4 and spent(app) == pytest.approx(bill(sarvam_))


def test_a_line_that_breaks_is_tried_only_once_more_and_counted_both_times(app, sarvam_):  # noqa: F811
    sarvam_.trouble["/text-to-speech"].extend(["drop"] * 5)
    with pytest.raises(SarvamError, match="Could not reach"):
        app.ai.speak("నమస్కారం", "te-IN", "Female")
    assert sarvam_.count() == counted(app, "requests/all") == 2 and spent(app) == pytest.approx(bill(sarvam_))


def test_a_refusal_is_not_repeated(app, sarvam_):  # noqa: F811
    sarvam_.trouble["/text-to-speech"].extend([402] * 5)
    with pytest.raises(SarvamError, match="credits have run out"):
        app.ai.speak("నమస్కారం", "te-IN", "Female")
    assert sarvam_.count() == 1


def test_what_never_left_costs_nothing(app, sarvam_, monkeypatch):  # noqa: F811
    nowhere = sarvam.SarvamAIEnvironment(base="http://127.0.0.1:9", creative="http://127.0.0.1:9", production="ws://127.0.0.1:9")
    with pytest.raises(SarvamError):
        Sarvam("not-a-real-key", app.purse, nowhere).speak("నమస్కారం", "te-IN", "Female")
    assert spent(app) == 0 and counted(app, "requests/all") == 2


def test_a_request_that_takes_for_ever_is_given_up(app, sarvam_, monkeypatch):  # noqa: F811
    clock = iter([0, 100, 200, 300])
    monkeypatch.setattr(sarvam.time, "monotonic", lambda: next(clock))
    sarvam_.trouble["/text-to-speech"].extend([503] * 5)
    with pytest.raises(SarvamError):
        app.ai.speak("నమస్కారం", "te-IN", "Female")
    assert sarvam_.count() == 1  # it had taken 100 seconds by then


# ---- When a limit is reached ----

@pytest.mark.parametrize("which, says", [("total", "used up"), ("a_day", "come back tomorrow"), ("family", "This family"), ("visitor", "internet connection")])
def test_nothing_is_sent_once_a_limit_is_reached(app, client, family, sarvam_, which, says):  # noqa: F811
    kid, elder = family("te-IN")
    limit(app, **{which: 0.01})
    answer = client.post(f"{kid}/messages", json={"text": "How are you, Nani?"})
    assert answer.status_code == 429 and says in answer.json()["detail"] and not sarvam_.asked
    assert says in client.get(kid).json()["paused"]


def test_one_family_cannot_use_up_what_others_may_spend(app, client, family, sarvam_):  # noqa: F811
    (kid, _), (other, _) = family("te-IN"), family("te-IN")
    with app.db() as con:
        con.execute("INSERT INTO counters (what, period, amount, most) VALUES ('rupees/family 1', ?, 40000000, 40000000)", (budget.today(),))
    assert client.post(f"{kid}/messages", json={"text": "Hello"}).status_code == 429
    assert client.post(f"{other}/messages", json={"text": "Hello"}).status_code == 200


def test_her_recording_is_kept_and_written_down_another_day(app, client, family, sarvam_, monkeypatch):  # noqa: F811
    kid, elder = family("te-IN")
    limit(app, a_day=0.6)  # not enough for 40 seconds, so none of it is begun
    assert record(client, elder, seconds=40).status_code == 200
    story = finished(client, kid)
    assert story["status"] == "failed" and "come back tomorrow" in story["error"] and not sarvam_.asked
    assert client.get(f"{kid}/audio/story/{story['id']}").status_code == 200
    limit(app, a_day=100)
    assert client.post(f"{kid}/stories/{story['id']}/retry").status_code == 200
    assert finished(client, kid)["status"] == "ready"


def test_a_new_day_starts_at_nothing_and_the_total_goes_on(app, monkeypatch):  # noqa: F811
    limit(app, total=2.5, a_day=1)
    app.purse.set_aside(1 / budget.GST)
    with pytest.raises(budget.OverBudget, match="tomorrow"):
        app.purse.set_aside(1 / budget.GST)
    monkeypatch.setattr(budget, "today", lambda: "2027-01-01")
    app.purse.set_aside(1 / budget.GST)
    monkeypatch.setattr(budget, "today", lambda: "2027-01-02")
    with pytest.raises(budget.OverBudget, match="used up"):
        app.purse.set_aside(1 / budget.GST)
    assert spent(app, period="total") == 2


def test_nothing_is_sent_if_it_cannot_be_counted(app, sarvam_, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.purse, "db", None)
    with pytest.raises(budget.OverBudget, match="could not look up"):
        app.ai.speak("నమస్కారం", "te-IN", "Female")
    assert not sarvam_.asked


def test_a_request_without_a_known_price_is_not_sent(app, sarvam_):  # noqa: F811
    till = budget.Till(app.purse, httpx.MockTransport(lambda r: 1 / 0))
    with pytest.raises(budget.OverBudget, match="not known"):
        httpx.Client(transport=till).post("https://api.sarvam.ai/voice-cloning", json={"x": 1})
    with pytest.raises(budget.OverBudget, match="not known"):
        app.ai.listen(b"OggS" + bytes(5000), "te-IN")
    assert not sarvam_.asked


def test_a_story_that_never_gets_done_is_not_tried_for_ever(app, client, family, sarvam_, monkeypatch):  # noqa: F811
    """On Vercel a server can be stopped in the middle, and then the page asks for the work again."""
    kid, elder = family("te-IN")
    monkeypatch.setattr(app, "later", lambda *a: None)
    story = record(client, elder, seconds=2).json()["id"]
    monkeypatch.setattr(app, "process", lambda number: tried.append(number))
    tried = []
    for _ in range(6):
        client.post(f"{kid}/stories/{story}/work")
        with app.db() as con:
            con.execute("UPDATE stories SET claimed_at='2026-12-01T00:00:00+00:00'")
    seen = client.get(kid).json()["stories"][0]
    assert tried == [story] * 3 and seen["status"] == "failed" and "Try again later" in seen["error"]
    assert client.post(f"{kid}/stories/{story}/retry").status_code == 200  # a person can start it again


def test_when_sarvam_is_switched_off_all_that_is_there_still_opens(app, client, sarvam_):  # noqa: F811
    app.purse.paused = True
    kid = "/api/f" + client.post("/api/sample").json()["kid_link"][2:]
    state = client.get(kid).json()
    elder = "/api/f" + state["elder_link"][2:]
    assert "switched off" in state["paused"] and all(s["status"] == "ready" for s in state["stories"])
    taught = next(w for w in state["words"] if w["stage"] == "approved")
    for path in (*(f"/audio/story/{s['id']}" for s in state["stories"]), *(f"/stories/{s['id']}/report" for s in state["stories"]),
                 f"/audio/prompt/{taught['question']['prompt_id']}", f"/stories/{state['stories'][0]['id']}/clip?start=0&end=1"):
        assert client.get(kid + path).status_code == 200, path
    client.post(f"{elder}/consent", json={"yes": True}), client.post(f"{kid}/consent/mine", json={"yes": True})
    assert client.get(elder).status_code == 200 and "switched off" in client.get(elder).json()["problem"]
    assert client.post(f"{kid}/messages", json={"text": "Hello"}).status_code == 429
    assert client.post(f"{kid}/hear", files={"audio": wav()}).status_code == 429
    with client.websocket_connect(f"{kid}/live") as page:
        assert "switched off" in page.receive_json()["text"]
    with pytest.raises(SarvamError, match="switched off"):  # code that forgets to ask first is stopped here
        app.ai.speak("నమస్కారం", "te-IN", "Female")
    assert not sarvam_.asked and not sarvam_.lines


# ---- The live line ----

@pytest.fixture
def ring(app, client, family, sarvam_):  # noqa: F811
    kid, elder = family("te-IN")
    client.kid = kid
    return lambda: client.websocket_connect(f"{kid}/live")


def test_a_call_pays_for_its_sound_in_advance_and_gets_back_the_rest(app, client, sarvam_, ring):  # noqa: F811
    with ring() as socket:
        page = Page(socket, sarvam_.sentences)
        page.until("ready")
        assert spent(app) == 0  # nothing has been heard yet
        socket.send_bytes(QUIET * 10)
        until(lambda: spent(app) == pytest.approx(30 / 60 * 0.49 * 1.18, abs=1e-5))
        socket.send_bytes(QUIET * 310)
        until(lambda: spent(app) == pytest.approx(60 / 60 * 0.49 * 1.18, abs=1e-5))
        page.end()
    assert sarvam_.lines[0]["sound"] == pytest.approx(32)
    until(lambda: spent(app) == pytest.approx(32 / 60 * 0.49 * 1.18, abs=1e-5))
    assert spent(app) == pytest.approx(bill(sarvam_), abs=1e-5) and counted(app, "seconds/family 1") == 60


@pytest.mark.parametrize("rupees, translated", [(0.4, True), (0.3, False)])
def test_a_call_ends_kindly_when_the_money_runs_out_and_keeps_what_she_said(app, client, sarvam_, ring, monkeypatch, rupees, translated):  # noqa: F811
    monkeypatch.setattr(app, "A_CALL", 0)
    limit(app, family=rupees)  # half a minute of sound costs 0.29, so there is something left for a sentence or not
    with ring() as socket:
        page = Page(socket, sarvam_.sentences)
        page.until("ready")
        page.turn("elder")
        page.say(f"పెళ్ళివారు {OX} వచ్చారు.")
        if translated:
            page.until("translated")
            socket.send_bytes(QUIET * 300)
        m = page.until("stopped")
        assert "This family has reached its limit" in m["text"] and not m["again"]
        kinds = [x["type"] for x in page.seen]
        assert "saved" in kinds and ("untranslated" in kinds) != translated and "problem" not in kinds
    assert sarvam_.lines[0]["sound"] <= 30 and spent(app, "family 1") <= rupees
    story = finished(client, client.kid)
    assert client.get(f"{client.kid}/audio/story/{story['id']}").status_code == 200
    if translated or story["status"] == "failed":  # it can be written down on another day
        assert "come back tomorrow" in story["error"]
    # Otherwise the sound that was paid for and not used went back in time, and that was enough for it.
    assert spent(app, "family 1") <= rupees


def test_a_call_that_could_hardly_begin_is_not_begun(app, sarvam_, ring):  # noqa: F811
    limit(app, family=2)
    with ring() as socket:
        assert "reached its limit" in socket.receive_json()["text"]
    assert not sarvam_.lines


def test_a_whole_lesson_on_a_call_is_counted_to_the_last_request(app, client, sarvam_, ring, monkeypatch):  # noqa: F811
    held, take, opened = threading.local(), app.purse.take, app.kept.db

    @contextmanager
    def db():
        held.on = getattr(held, "on", 0) + 1
        try:
            with opened() as con:
                yield con
        finally:
            held.on -= 1

    def careful(*rows):
        assert not getattr(held, "on", 0), "It asks for a second connection while it holds one, so a few at once would wait for ever."
        take(*rows)
    monkeypatch.setattr(app, "db", db)
    monkeypatch.setattr(app.purse, "take", careful)
    with ring() as socket:
        page = Page(socket, sarvam_.sentences)
        page.until("ready")
        page.say("How are you, Nani?")
        page.until("voice")
        page.turn("elder")
        page.say(f"పెళ్ళివారు {OX} వచ్చారు.")
        page.until("word")
        page.ask(OX)
        page.say("ఎద్దులు లాగే బండి అది.")
        page.until("translated", about=OX)
        page.tell(answered=True)
        page.until("saved")
        until(lambda: client.get(client.kid).json()["words"][0]["stage"] == "checking")
        page.tell(checks=True)
        while not (waiting := page.until("checks")["checks"]):
            pass
        page.check(waiting[0]["id"])
        page.say("అవును.")
        page.until("heard")
        page.tell(confirm=waiting[0]["id"], yes=True, hers=True)
        assert page.until("answer")["approved"]
        page.end()
    until(lambda: client.get(client.kid).json()["words"][0]["question"])
    until(lambda: sarvam_.lines[0]["over"])
    time.sleep(0.2)
    assert counted(app, "requests/all") == len(sarvam_.asked) + 1  # and half a minute of the live line
    assert spent(app) == spent(app, "family 1") == pytest.approx(bill(sarvam_), abs=0.0001)
    assert counted(app, "actions/all") < 15 and len(sarvam_.asked) > 25  # what people do is not what Sarvam charges for


# ---- Who asks, and how often ----

def test_new_families_are_limited_for_each_address_and_not_for_the_rest(app, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(budget, "NEW_FAMILIES_A_VISITOR", 3)
    monkeypatch.setattr(app.app.user_middleware[-1], "kwargs", {"on_vercel": True})
    from fastapi.testclient import TestClient
    web = TestClient(app.app)

    def sample(address):
        return web.post("/api/sample", headers={"x-real-ip": address}).status_code
    assert [sample("203.0.113.7") for _ in range(5)] == [200, 200, 200, 429, 429]
    assert sample("203.0.113.8") == 200
    assert [sample(f"2001:db8:1:2::{n}") for n in range(1, 5)] == [200, 200, 200, 429]  # one home, however many addresses
    assert sample("2001:db8:1:3::1") == 200
    with app.db() as con:
        assert "203.0.113" not in str([tuple(r) for r in con.execute("SELECT what FROM counters").fetchall()])


def test_an_address_in_a_header_counts_only_where_vercel_writes_it():
    seen = []

    async def end(scope, receive, send):
        seen.append(budget.visitor.get())

    def ask(on_vercel, header):
        scope = {"type": "http", "headers": [(b"x-real-ip", header)], "client": ("198.51.100.1", 5)}
        with pytest.raises(StopIteration):
            budget.WhoAsks(end, on_vercel)(scope, None, None).send(None)
    ask(False, b"203.0.113.7"), ask(False, b"203.0.113.8"), ask(True, b"203.0.113.7"), ask(True, b"203.0.113.8")
    assert seen[0] == seen[1] == budget.mark("198.51.100.1") and len(set(seen)) == 3
    assert budget.mark("nonsense") == budget.mark("") == "unknown" and budget.mark("::ffff:203.0.113.7") == budget.mark("203.0.113.7")


def test_a_mark_means_nothing_the_next_day(monkeypatch):
    before = budget.mark("203.0.113.7")
    monkeypatch.setattr(budget, "today", lambda: "2027-01-01")
    assert budget.mark("203.0.113.7") != before


def test_nobody_can_send_recordings_all_the_time(app, client, family, monkeypatch):  # noqa: F811
    kid, elder = family("te-IN")
    monkeypatch.setattr(budget, "this_minute", lambda: "2026-12-26T10:00")
    answers = [record(client, elder, seconds=1).status_code for _ in range(14)]
    assert answers == [200] * 12 + [429] * 2
    monkeypatch.setattr(budget, "this_minute", lambda: "2026-12-26T10:01")
    assert record(client, elder, seconds=1).status_code == 200


def test_a_family_can_record_only_so_long_in_a_day(app, client, family, monkeypatch):  # noqa: F811
    kid, elder = family("te-IN")
    monkeypatch.setattr(budget, "MINUTES_A_FAMILY", 1)
    assert [record(client, elder, seconds=25).status_code for _ in range(3)] == [200, 200, 429]
    assert len(client.get(kid).json()["stories"]) == 2


def test_a_full_database_takes_no_more_sound(app, client, family, monkeypatch):  # noqa: F811
    kid, elder = family("te-IN")
    monkeypatch.setattr(app.kept, "room", lambda size: False)
    answer = record(client, elder, seconds=2)
    assert answer.status_code == 507 and "no room" in answer.json()["detail"] and client.get(kid).json()["stories"] == []


# ---- The settings ----

def test_the_settings_can_be_changed_and_a_mistake_in_them_is_not_a_hole(monkeypatch, capsys):
    monkeypatch.setenv("NANI_RUPEES_TOTAL", "250")
    monkeypatch.setenv("NANI_RUPEES_A_DAY", "a lot")
    monkeypatch.setenv("NANI_RUPEES_FAMILY", "-3")
    monkeypatch.setenv("NANI_RUPEES_VISITOR", "")
    monkeypatch.setenv("NANI_PAUSED", "yes")
    purse = budget.Purse()
    assert purse.rupees == {"NANI_RUPEES_TOTAL": 250, "NANI_RUPEES_A_DAY": 150, "NANI_RUPEES_FAMILY": 0, "NANI_RUPEES_VISITOR": 50}
    assert purse.paused and "NANI_RUPEES_A_DAY is not a number" in capsys.readouterr().out


@pytest.mark.parametrize("value, limit", [("", 1000), ("  ", 1000), ("many", 1000), ("inf", 1000), ("nan", 1000), ("0", 0), ("250", 250)])
def test_a_setting_that_was_left_empty_does_not_keep_the_app_from_starting(monkeypatch, request, value, limit):
    monkeypatch.setenv("NANI_DAILY_LIMIT", value)
    monkeypatch.setenv("NANI_STORAGE_MB", value)
    monkeypatch.delitem(sys.modules, "storage", raising=False)
    app = request.getfixturevalue("app")  # noqa: F811
    assert app.DAILY_LIMIT == limit
    assert app.storage.STORAGE == (limit if value.strip().isdigit() else 700) * 1_000_000


def test_old_counters_go_and_the_total_stays(app):  # noqa: F811
    with app.db() as con:
        for period in ("2026-11-01", "2026-11-01T10:00", "total", budget.today()):
            con.execute("INSERT INTO counters (what, period, amount, most) VALUES ('rupees/all', ?, 5, 9)", (period,))
    app.purse.tidy()
    with app.db() as con:
        assert {r[0] for r in con.execute("SELECT period FROM counters").fetchall()} == {"total", budget.today()}
