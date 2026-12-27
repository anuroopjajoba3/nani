"""What becomes of a call, and of a recording, when something breaks. Sarvam is a stand-in on this computer.

The lines are really cut, refused, repeated or silent here, between the app's own code and a real server. The page is played
by the test: static/live.js does the same in a browser.
"""
import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

import budget
import calls
import live
import sarvam
from sarvam import Ear, SarvamError
from standin import OX
from test_app import app, client, family, finished, record  # noqa: F401
from test_budget import ring, sarvam_, until  # noqa: F401
from test_live import EXPLAINED, LOUD, QUIET, Page

FIRST, SECOND = "మా ఊరి జాతర పెద్దది.", "అందరూ బండ్లు కట్టుకుని వచ్చేవారు."


@pytest.fixture
def told(monkeypatch):
    """What went into her stories, sentence by sentence."""
    stories, to_story = [], calls.to_story

    def noted(nani, family, sound, lines):  # noqa: F811
        number = to_story(nani, family, sound, lines)
        stories.append([line["native"] for line in lines])
        return number
    monkeypatch.setattr(calls, "to_story", noted)
    return stories


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(live, "LOOK_EVERY", 0.05)


def look(app, query, *values):  # noqa: F811
    with app.db() as con:
        return [tuple(r) for r in con.execute(query, values)]


def sounds(app):  # noqa: F811
    """The names of the recordings that are kept for the first family."""
    if hasattr(app.kept, "audio"):
        return [path.name for path in app.kept.audio.glob("1-*")]
    return [name for name, in look(app, "SELECT name FROM audio WHERE starts_with(name, '1-')")]


def begun(socket, there, who="elder"):
    page = Page(socket, there.sentences)
    page.ready = page.until("ready")
    page.turn(who)
    return page


def stopped(page):
    return page.until("stopped")


# ---- A line that breaks ----

def test_a_sentence_that_was_cut_in_two_is_said_again_and_nothing_is_kept_twice(sarvam_, ring, told):  # noqa: F811
    sarvam_.cut_after = 5.5
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        end = page.until("line")["until"]
        page.until("translated")
        socket.send_bytes(LOUD * 40)  # the line is cut in the middle of this sentence
        why = stopped(page)
        assert why["again"] and "broke off" in why["text"]
    sarvam_.cut_after = None
    with ring() as socket:
        again = begun(socket, sarvam_)
        # What was already kept, so that the page says only the rest again.
        assert again.ready["kept"] == {str(page.ready["call"]): end} and end == pytest.approx(2, abs=0.15)
        again.say(SECOND, seconds=5)
        again.until("translated")
        again.end()
    assert told == [[FIRST], [SECOND]]


def test_a_sentence_that_the_page_was_never_told_about_is_still_known_to_be_kept(app, sarvam_, ring, told):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        until(lambda: look(app, "SELECT 1 FROM call_lines"))  # it is kept, but the page has not read the message yet
        socket.close(1006)
    until(lambda: told)
    with ring() as socket:
        again = begun(socket, sarvam_)
        assert again.ready["kept"][str(page.ready["call"])] == pytest.approx(2, abs=0.15)
        again.end()
    assert told == [[FIRST]]


@pytest.mark.parametrize("arrives", ["before the next line is used", "and the old line ends", "after that"])
def test_a_line_that_comes_back_to_life_does_not_double_what_was_said_again(app, client, sarvam_, ring, told, arrives, monkeypatch):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        end = page.until("line")["until"]
        with ring() as second:
            again = Page(second, sarvam_.sentences)
            again.until("ready")
            if arrives != "after that":  # what was stuck in the old line
                page.say(SECOND)
                until(lambda: len(look(app, "SELECT 1 FROM call_lines")) == 2)
            if arrives == "and the old line ends":
                socket.close(1006)
                until(lambda: look(app, "SELECT ended FROM calls WHERE id=? AND ended IS NOT NULL", page.ready["call"]))
                assert not told  # it is not known yet which of them count here
            again.tell(follows=page.ready["call"], after=end)
            again.turn("elder")
            until(lambda: look(app, "SELECT 1 FROM calls WHERE void_after IS NOT NULL"))
            if arrives == "after that":
                page.say(SECOND)
                page.until("line", text=SECOND)
            again.say(SECOND)
            again.until("translated")
            again.end()
    monkeypatch.setattr(calls, "DEAD_AFTER", -1)  # some time later, somebody opens the stories
    client.get(client.kid)
    until(lambda: len(told) == 2)
    assert sorted(told) == sorted([[FIRST], [SECOND]]) and not look(app, "SELECT 1 FROM call_lines")
    assert len(sounds(app)) == 2


def test_a_page_cannot_reach_into_the_call_of_another_family(client, family, sarvam_, ring, told):  # noqa: F811
    with ring() as socket, client.websocket_connect(f"{family('te-IN')[0]}/live") as other:
        page, stranger = begun(socket, sarvam_), Page(other, sarvam_.sentences)
        page.say(FIRST)
        page.until("translated")
        stranger.until("ready")
        stranger.tell(follows=page.ready["call"], after=0)  # neither what is kept already
        stranger.end()
        page.say(SECOND)  # nor what comes afterwards
        page.until("translated")
        page.end()
    assert told == [[FIRST, SECOND]]


def test_the_times_that_the_page_gets_are_those_of_its_own_sound(sarvam_, ring):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_, "kid")
        for turn in ("elder", "kid", "elder"):  # a pause is put in at each change, and the page does not know of it
            socket.send_bytes(QUIET * 10)
            page.turn(turn)
        page.say(FIRST)
        assert page.until("line")["until"] == pytest.approx(5, abs=0.15)
        page.end()


def test_a_page_that_is_gone_leaves_what_was_finished(app, client, sarvam_, ring, told):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        page.say(SECOND, more=True)
        socket.close(1006)
    until(lambda: told)
    assert told == [[FIRST]]  # the other one is said again if the page comes back
    assert look(app, "SELECT count(*) FROM call_lines") == [(0,)] and look(app, "SELECT count(*) FROM calls WHERE ended IS NULL") == [(0,)]


def test_a_server_that_gives_up_a_call_does_not_keep_half_a_sentence(sarvam_, ring, told, monkeypatch):  # noqa: F811
    """Some servers cancel everything when the page is gone, before the app has heard that it is."""
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        monkeypatch.setattr(sarvam, "HURRY", 1)  # so that the rest of the next one is still on its way
        before = sarvam_.lines[0]["sound"]
        page.say(SECOND, more=True)
        until(lambda: sarvam_.lines[0]["sound"] > before)
    until(lambda: told)
    assert told == [[FIRST]]


def test_a_page_that_goes_silent_is_gone(sarvam_, ring, told, monkeypatch):  # noqa: F811
    monkeypatch.setattr(live, "GONE_AFTER", 0.3)  # a dead line, with nobody to say so
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        until(lambda: told)
    assert told == [[FIRST]] and sarvam_.lines[0]["over"]


@pytest.mark.parametrize("at_once", [1, 4])
def test_what_she_said_on_a_server_that_died_is_saved_by_the_next_one_that_looks(app, client, sarvam_, ring, told, monkeypatch, at_once):  # noqa: F811
    async def dies(*_):
        pass
    monkeypatch.setattr(live.LiveCall, "finish", dies)
    monkeypatch.setattr(calls, "end", lambda *_: None)
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        page.say(SECOND)
        page.until("translated")
        page.tell(end=True)
    assert client.get(client.kid).json()["stories"] == [] == told  # it may still be alive
    with app.db() as con:
        con.execute("UPDATE calls SET seen=?", (calls.before(app.now(), calls.DEAD_AFTER + 1),))
    with ThreadPoolExecutor(at_once) as pool:
        list(pool.map(lambda _: client.get(client.kid), range(at_once)))
    assert told == [[FIRST, SECOND]]
    story = finished(client, client.kid)
    assert story["status"] == "ready" and story["seconds"] == pytest.approx(5.5, abs=1)
    assert client.get(f"{client.kid}/audio/story/{story['id']}").status_code == 200
    assert not look(app, "SELECT 1 FROM call_lines") and len(client.get(client.kid).json()["stories"]) == 1


def test_a_story_that_cannot_be_saved_at_the_end_of_a_call_is_saved_later(app, client, sarvam_, ring, told, monkeypatch):  # noqa: F811
    to_stories = calls.to_stories

    def fails(*_):
        raise RuntimeError("the database is away")
    monkeypatch.setattr(calls, "to_stories", fails)
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        page.end()
    monkeypatch.setattr(calls, "to_stories", to_stories)
    with app.db() as con:
        con.execute("UPDATE calls SET seen=?", (calls.before(app.now(), calls.DEAD_AFTER + 1),))
    client.get(client.kid)
    assert told == [[FIRST]]


def test_the_version_before_this_one_can_still_delete_a_family(app, client, sarvam_, ring, told, monkeypatch):  # noqa: F811
    """It knows nothing of these two tables. If the app has to go back to it, everything about a family must still go."""
    monkeypatch.setattr(calls, "to_stories", lambda *_: None)
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        page.end()
    assert look(app, "SELECT count(*) FROM call_lines") == look(app, "SELECT count(*) FROM calls") == [(1,)]
    with app.db() as con:
        con.execute("DELETE FROM families WHERE id=1")
    assert look(app, "SELECT count(*) FROM call_lines") == look(app, "SELECT count(*) FROM calls") == [(0,)]


# ---- Going on where the last connection stopped ----

def test_a_question_goes_on_after_the_line_broke(app, client, sarvam_, ring, told):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(f"పెళ్ళివారు {OX} వచ్చారు.")
        page.until("word")
        page.ask(OX)
        until(lambda: json.loads(look(app, "SELECT asking FROM calls")[0][0] or "{}").get("played"))
        socket.close(1006)
    until(lambda: told)
    with ring() as socket:
        again = begun(socket, sarvam_)
        again.say(EXPLAINED)
        assert again.until("translated")["about"] == OX
        again.tell(answered=True)
        again.until("saved")
        again.end()
    word = client.get(client.kid).json()["words"][0]
    assert word["word"] == OX and told[1] == [EXPLAINED]
    (question,), = look(app, "SELECT audio FROM prompts WHERE kind='word'")
    assert app.kept.read(question)[:4] == b"RIFF"  # the first connection did not throw away what the second one needed


def test_an_answer_whose_confirmation_got_lost_approves_nothing(app, client, sarvam_, ring):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.tell(confirm=7, yes=True, hers=True)  # the page still shows an answer from the connection before
        assert page.until("unsure")["why"] == "lost"
        page.end()
    assert not look(app, "SELECT 1 FROM words WHERE approved_at IS NOT NULL")


def test_nothing_comes_back_after_she_stopped_the_recording(app, client, sarvam_, ring, told):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        page.say(SECOND, more=True)
        client.post(f"{client.kid}/consent", json={"yes": False, "on_call": True})
        socket.close(1006)  # in the same moment
    until(lambda: sarvam_.lines[0]["over"])
    with ring() as socket:
        why = stopped(Page(socket, sarvam_.sentences))
        assert why["who"] == "elder" and not why["again"]
    with app.db() as con:
        con.execute("UPDATE calls SET seen=?", (calls.before(app.now(), calls.DEAD_AFTER + 1),))
    assert client.get(client.kid).json()["stories"] == [] == told and len(sarvam_.lines) == 1
    assert not look(app, "SELECT 1 FROM call_lines") and not sounds(app)


# ---- The five minutes that a connection may last on Vercel ----

def test_the_page_is_told_in_time_to_open_the_next_connection(sarvam_, ring, quick, monkeypatch):  # noqa: F811
    monkeypatch.setattr(live, "MOVE_AFTER", (0.2, 60))
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.until("next")
        with ring() as second:
            fresh = begun(second, sarvam_)
            fresh.say(FIRST)
            fresh.until("translated")
            fresh.end()


@pytest.mark.parametrize("first", ["the page", "the database"])
def test_a_sentence_in_the_middle_of_a_move_counts_only_on_the_next_connection(app, sarvam_, ring, told, monkeypatch, first):  # noqa: F811
    """The old connection may learn from either of them that it is over."""
    if first == "the database":
        monkeypatch.setattr(live, "LOOK_EVERY", 0.05)
    with ring() as socket:
        old = begun(socket, sarvam_)
        old.say(FIRST)
        end = old.until("line")["until"]
        old.until("translated")
        socket.send_bytes(LOUD * 5)  # she has just begun
        with ring() as second:
            new = Page(second, sarvam_.sentences)
            new.until("ready")
            new.tell(follows=old.ready["call"], after=end)
            new.turn("elder")
            if first == "the page":
                old.tell(end=True, after=end)
            old.until("ended", "stopped")
            new.say(SECOND)  # from its beginning
            new.until("translated")
            new.end()
    assert [m["text"] for m in old.seen if m["type"] == "line"] == [FIRST]
    assert told == [[FIRST], [SECOND]] and len(sounds(app)) == 2


def test_a_connection_that_ends_before_the_next_one_has_taken_over_saves_what_it_heard(app, sarvam_, ring, told):  # noqa: F811
    """The page tells both at the same moment, and nobody knows which of them hears it first."""
    with ring() as socket:
        old = begun(socket, sarvam_)
        old.say(FIRST)
        end = old.until("line")["until"]
        old.until("translated")
        old.say(SECOND)
        old.until("translated")  # the page has not been told yet that this one is finished too, so it says it again
        with ring() as second:
            new = Page(second, sarvam_.sentences)
            new.until("ready")
            old.tell(end=True, after=end)
            old.until("ended")
            assert told == [[FIRST]]
            new.tell(follows=old.ready["call"], after=end)
            new.turn("elder")
            new.say(SECOND)
            new.until("translated")
            new.end()
    assert told == [[FIRST], [SECOND]] and len(sounds(app)) == 2 and look(app, "SELECT count(*) FROM call_lines") == [(0,)]


def test_a_word_from_a_connection_that_broke_can_soon_be_asked_about(app, sarvam_, ring, monkeypatch):  # noqa: F811
    async def dies(*_):
        pass
    with monkeypatch.context() as broken:
        broken.setattr(live.LiveCall, "finish", dies)
        broken.setattr(calls, "end", lambda *_: None)
        with ring() as socket:
            page = begun(socket, sarvam_)
            page.say(f"మా పెళ్ళికి {OX} వచ్చింది.")
            page.until("word")
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.tell(ask=OX)
        assert "still being saved" in page.until("problem")["text"]  # its server may be alive
        with app.db() as con:
            con.execute("UPDATE calls SET seen=? WHERE id=?", (calls.before(app.now(), calls.DEAD_AFTER + 1), page.ready["call"] - 1))
        page.tell(ask=OX)
        assert page.until("saved")["stories"] and page.until("voice")["question"]
        page.end()


def test_nobody_is_interrupted_for_it_unless_time_is_running_out(sarvam_, ring, quick, monkeypatch):  # noqa: F811
    monkeypatch.setattr(live, "MOVE_AFTER", (0.1, 0.8))
    began = time.monotonic()
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(f"పెళ్ళివారు {OX} వచ్చారు.")
        page.until("word")
        page.ask(OX)  # she has a question to answer now
        page.until("next")
        assert time.monotonic() - began > 0.7
        page.end()


def test_a_connection_ends_by_itself_before_vercel_cuts_it_off(sarvam_, ring, told, quick, monkeypatch):  # noqa: F811
    monkeypatch.setattr(live, "CLOSE_AFTER", 1)
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        page.say(SECOND, more=True)  # even in the middle of a sentence
        assert page.until("line")["text"] == SECOND
        page.until("saved")
        message = socket.receive()
    assert message["type"] == "websocket.close" and not {"stopped", "ended"} & {m["type"] for m in page.seen}
    assert told == [[FIRST, SECOND]]  # and the page, which was not told that the call is over, opens another one


# ---- Two at a time ----

def test_the_newest_window_wins_once_it_is_used(sarvam_, ring, told, quick):  # noqa: F811
    with ring() as socket:
        old = begun(socket, sarvam_)
        old.say(FIRST)
        old.until("translated")
        with ring() as second:
            new = Page(second, sarvam_.sentences)
            new.until("ready")
            time.sleep(0.3)
            old.say(SECOND)  # the page has not gone over yet, so the old one still hears them
            old.until("translated")
            new.turn("elder")
            why = stopped(old)
            assert "another window" in why["text"] and not why["again"]
            new.end()
    assert told == [[FIRST, SECOND]]


def test_only_so_many_families_are_on_a_call_at_once(app, client, family, monkeypatch):  # noqa: F811
    families, opened = [app.family_for(family("te-IN")[0].split("/")[-1]) for _ in range(9)], app.db

    class Slow:
        """Time for the others to look, between counting who is there and joining them."""
        def __init__(self, con):
            self.con = con

        def execute(self, sql, values=()):
            if sql.startswith("INSERT INTO calls"):
                time.sleep(0.05)
            return self.con.execute(sql, values)

    @contextmanager
    def db():
        with opened() as con:
            yield Slow(con)
    monkeypatch.setattr(app, "db", db)

    def begin(number, place):
        budget.visitor.set(place)
        try:
            return calls.begin(app, families[number])[0]
        except app.HTTPException as e:
            assert e.status_code == 429
    assert begin(0, "home") and begin(1, "home") and not begin(2, "home")  # two from one place
    with ThreadPoolExecutor(6) as pool:
        others = [n for n in pool.map(lambda n: begin(n, f"place {n}"), range(3, 9)) if n]
    assert len(others) == 3  # and five altogether, also when all of them begin at the same moment
    assert begin(0, "home")  # a family that is on a call can always go on
    calls.end(app, others[0])
    assert begin(2, "elsewhere")
    with app.db() as con:
        con.execute("UPDATE calls SET seen=?", (calls.before(app.now(), calls.DEAD_AFTER + 1),))
    assert begin(3, "place 3")  # a server that died does not keep the others out


def test_a_call_lasts_so_long_and_no_longer_however_often_it_reconnects(app, client, sarvam_, ring, told, quick, monkeypatch):  # noqa: F811
    with ring() as socket:
        begun(socket, sarvam_).end()
    with app.db() as con:  # it began almost twenty minutes ago
        con.execute("UPDATE calls SET began=?", (calls.before(app.now(), calls.CALL_MINUTES * 60 - 2),))
    with ring() as socket:
        page = begun(socket, sarvam_)
        assert "ends in 1 minute," in page.until("problem")["text"]
        page.say(FIRST)
        why = stopped(page)
        assert "20 minutes" in why["text"] and not why["again"]
    assert told == [[FIRST]]
    with ring() as socket:
        assert "limit" in stopped(Page(socket, sarvam_.sentences))["text"]
    with app.db() as con:
        con.execute("UPDATE calls SET seen=?", (calls.before(app.now(), calls.SAME_CALL + 1),))
    with ring() as socket:  # a minute later it is a new call
        begun(socket, sarvam_).end()


# ---- When Sarvam does not do its part ----

@pytest.mark.parametrize("status, says, again", [(429, "busy", True), (503, "Could not start listening", True), (403, "API key", False), (402, "credits", False)])
def test_the_page_knows_whether_it_helps_to_try_again(app, sarvam_, ring, status, says, again):  # noqa: F811
    sarvam_.refuse.append(status)
    with ring() as socket:
        why = stopped(Page(socket, sarvam_.sentences))
    assert says in why["text"] and why["again"] is again
    with ring() as socket:
        begun(socket, sarvam_).end()


def test_a_sentence_that_comes_twice_counts_once(sarvam_, ring, told):  # noqa: F811
    sarvam_.twice = True
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        page.say(SECOND)
        page.until("translated")
        page.end()
        assert [m["text"] for m in page.seen if m["type"] == "line"] == [FIRST, SECOND]
    assert told == [[FIRST, SECOND]]


def test_a_line_on_which_nothing_is_ever_heard_is_switched_off(sarvam_, ring, quick, monkeypatch):  # noqa: F811
    monkeypatch.setattr(live, "QUIET_TOO_LONG", 0.4)
    monkeypatch.setattr(live, "LAST_WORDS", 0.3)
    sarvam_.deaf = True
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        why = stopped(page)
    assert "Nobody said anything" in why["text"] and not why["again"]


def test_her_sentence_is_kept_when_it_cannot_be_translated(app, client, sarvam_, ring, told):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_)
        for path in ("/v2/chat/completions", "/v1/chat/completions", "/translate"):
            sarvam_.trouble[path].extend([400] * 9)
        page.say(FIRST)
        page.until("untranslated")
        page.until("problem")
        for path in sarvam_.trouble:
            sarvam_.trouble[path].clear()
        page.say(SECOND)
        page.until("translated")
        page.end()
    assert told == [[FIRST, SECOND]] and finished(client, client.kid)["status"] == "ready"


def test_the_grandchild_is_told_if_she_did_not_hear_them(sarvam_, ring):  # noqa: F811
    with ring() as socket:
        page = begun(socket, sarvam_, "kid")
        sarvam_.trouble["/text-to-speech"].append(400)
        page.say("How are you, Nani?")
        page.until("untranslated")
        page.until("problem")
        page.say("How are you, Nani?")
        assert page.until("voice")["clips"]
        page.end()


@pytest.mark.parametrize("breaks, says, again", [(5, "database", True), (3, None, None)])
def test_nobody_is_recorded_if_it_cannot_be_checked_that_they_still_agree(sarvam_, ring, quick, monkeypatch, breaks, says, again):  # noqa: F811
    alive, left = calls.alive, [breaks]

    def away(*args):
        if left[0]:
            left[0] -= 1
            raise RuntimeError("the database is away")
        return alive(*args)
    with ring() as socket:
        page = begun(socket, sarvam_)
        page.say(FIRST)
        page.until("translated")
        monkeypatch.setattr(calls, "alive", away)
        if says:
            why = stopped(page)
            assert says in why["text"] and why["again"] is again
        else:  # a short trouble does not end a call
            until(lambda: not left[0])
            page.say(SECOND)
            page.until("translated")
            page.end()


# ---- What goes out to Sarvam ----

def test_sound_that_piled_up_goes_out_in_small_pieces_and_not_all_at_once(monkeypatch):
    sent, slept = [], []

    class Socket:
        async def send_realtime_audio_input(self, message):
            sent.append(len(message.audio) * 3 // 4)

    async def sleep(seconds):
        slept.append(seconds)
    monkeypatch.setattr(sarvam.asyncio, "sleep", sleep)
    ear = Ear(Socket())
    asyncio.run(ear.send(LOUD * 100))  # ten seconds
    assert max(sent) <= 16_000 and sum(sent) == pytest.approx(320_000, abs=100)
    assert sum(slept) == pytest.approx((10 - sarvam.AHEAD) / sarvam.HURRY, abs=0.2)


def test_nothing_is_said_on_a_line_that_is_gone():
    class Socket:
        async def send_realtime_audio_input(self, message):
            raise sarvam.ConnectionClosed(None, None)
    with pytest.raises(SarvamError, match="broke off"):
        asyncio.run(Ear(Socket()).send(LOUD))


# ---- Her own page ----

def test_a_recording_that_is_sent_twice_is_kept_once(app, client, family):  # noqa: F811
    kid, elder = family("te-IN")
    first = record(client, elder, seconds=3, upload="a1").json()["id"]
    assert record(client, elder, seconds=3, upload="a1").json()["id"] == first  # the first answer got lost on the way
    assert record(client, elder, seconds=3, upload="b2").json()["id"] != first
    other = family("te-IN")[1]
    assert record(client, other, seconds=3, upload="a1").json()["id"] not in (first, None)  # each family has its own
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: record(client, elder, seconds=3, upload="c3"), range(4)))
    assert {a.status_code for a in answers} <= {200, 409} and len({a.json()["id"] for a in answers if a.status_code == 200}) == 1
    assert len(client.get(kid).json()["stories"]) == 3
    assert len(sounds(app)) == 3 + len(look(app, "SELECT 1 FROM prompts WHERE family_id=1"))
