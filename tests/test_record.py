"""The recording page. What it writes must be exactly what run.py accepts, and nothing may change once it counts."""
import json
import struct
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import audio  # noqa: E402
from experiment import record, run, score  # noqa: E402
from test_app import speech  # noqa: E402
from test_experiment import FakeSarvam, lab  # noqa: E402, F401


def voice(n):
    return audio.write_wav(speech(1 + n / 1000))


@pytest.fixture
def desk(lab):  # noqa: F811
    """Opens the page of a test, with everything it writes kept out of the repository."""
    def open_page(name="pilot"):
        run.prepare(name)
        return Page(TestClient(record.make(name), base_url="http://localhost"))
    return open_page


class Page:
    """The page's own requests, in few words."""

    def __init__(self, web):
        self.web, self.voices = web, 0

    def state(self):
        return self.web.get("/api/state").json()

    def agree(self, agreed=True, language="te-IN"):
        return self.web.put("/api/speakers", json=[{"speaker": p, "language": language, "agreed": agreed} for p in self.state()["people"]])

    def teach(self, *rows, speaker="p1"):
        return self.web.put(f"/api/words/{speaker}", json=[dict(zip(("word", "spelling", "accept", "roman"), row)) for row in rows])

    def record(self, speaker="p1", data=None):
        self.voices += 1
        return self.web.post(f"/api/recordings?speaker={speaker}", content=data or voice(self.voices))

    def write(self, file, reference, other=""):
        return self.web.put(f"/api/recordings/{file}", json={"reference": reference, "other": other})

    def say(self, reference, speaker="p1"):
        """Records a sentence, writes it down, and gives back what the page then knows about it."""
        file = self.record(speaker).json()["added"]
        return next(s for s in self.write(file, reference).json()["sentences"] if s["file"] == file)


def test_a_pilot_recorded_on_the_page_runs_from_start_to_finish(desk):
    page = desk()
    assert page.state()["answer"] == "Whoever speaks has to choose a language and agree first."
    page.agree()
    assert page.state()["answer"] == "Nothing has been recorded yet."
    assert page.teach(*[(f"పదం{i}", f"పదం{i}{'లో' * k}") for i in range(20) for k in range(1 + i % 2)]).status_code == 200
    for i in range(20):
        said = f"పదం{i}{'లో' * (i % 2)}"
        assert page.say(f"మా అమ్మ, {said} పచ్చడి నూరేది.")["said"] == said  # a comma does no harm here
        assert not page.state()["ready"]
    for i in range(5):
        assert page.state()["answer"].endswith(f"Still missing, by PROTOCOL.md: {5 - i} without one.")
        file = page.record().json()["added"]
        assert page.state()["answer"] == f"{file}: write down what was said first."
        page.write(file, f"నిన్న రోజు {i} వాన పడింది")
    state = page.state()
    assert state["ready"] and state["answer"].startswith("25 recordings: 20 with a taught word, 5 without.")
    # What the page wrote is what the runner sends.
    files = {(run.folder("pilot") / "audio" / s["file"]).read_bytes(): s for s in state["sentences"]}
    run.main(["pilot", "--go"], ai=FakeSarvam(files, lambda s, terms: any(s["said"] == t for t in terms)))
    result = score.main(["pilot"])
    assert (result["decision"], result["recovered"]["native"], result["done_again"]) == ("go on", 20, 0)
    # From now on every sentence could be made to fit its transcript, so none of it can change.
    assert page.state()["answered"]
    for attempt in (page.agree(), page.teach(("వేరే", "వేరే")), page.record(), page.write("001.wav", "వేరే"),
                    page.web.delete("/api/recordings/001.wav")):
        assert attempt.status_code == 409 and "already answered" in attempt.json()["detail"]
    assert page.state()["sentences"] == state["sentences"]


def test_the_date_is_the_day_the_speaker_agreed(desk):
    page = desk()
    table = run.folder("pilot") / "speakers.csv"
    assert page.agree(agreed=False).status_code == 200 and run.read_table(table)[0]["consent"] == ""
    page.agree()
    assert run.read_table(table) == [{"speaker": "p1", "language": "te-IN", "consent": date.today().isoformat()}]
    table.write_text(table.read_text(encoding="utf-8").replace(date.today().isoformat(), "2026-12-01"), encoding="utf-8")
    page.agree(language="hi-IN")  # choosing another language doesn't move the date
    assert run.read_table(table)[0] == {"speaker": "p1", "language": "hi-IN", "consent": "2026-12-01"}
    page.agree(agreed=False)  # taking it back stops everything
    assert run.read_table(table)[0]["consent"] == "" and not page.state()["ready"]
    assert page.agree(language="Telugu").status_code == 400


def test_the_words_are_saved_the_way_the_runner_needs_them(desk):
    page = desk()
    words = page.teach(("మాట", "మాట", "మాటా"), ("మాట", "మాటలో", "", "maatalo")).json()["words"]
    assert [(w["spelling"], w["accept"], w["roman"]) for w in words] == [("మాట", "మాటా", "mata"), ("మాటలో", "", "maatalo")]
    for rows, reason in (
            ([("మాట", "మాట"), ("మాట", "మాట")], "is there twice"),
            ([("మాట", "మాట"), ("మాట", "మాటలో"), ("మాట", "మాటకి")], "already has two forms"),
            ([("రోలు", "రోలు")], "was in the live check"),
            ([("...", "...")], "Write the word itself first")):
        answer = page.teach(*rows)
        assert answer.status_code == 400 and reason in answer.json()["detail"]
    assert page.state()["words"] == words  # a list that was refused changes nothing


def test_the_page_finds_the_familys_word_in_a_sentence(desk):
    page = desk()
    page.agree()
    page.teach(("మాట", "మాట", "మాటా"), ("గంప", "గంప"))
    assert page.say("మా మాట వినండి")["said"] == "మాట"
    assert page.say("మా మాటా వినండి")["said"] == "మాట"  # another right spelling of the same form
    none = page.say("నిన్న వాన పడింది")
    assert (none["said"], none["question"]) == ("", None)
    both = page.say("మా గంప మాట వినండి")
    assert both["question"] == {"two": ["మాట", "గంప"]}
    assert page.state()["answer"] == f"{both['file']}: answer the question about it first."
    page.web.delete(f"/api/recordings/{both['file']}")

    # An ending that nobody listed is asked about, because the runner would take the sentence for one without the word.
    new = page.say("ఆ గంపలో, పువ్వులు ఉన్నాయి")
    assert (new["said"], new["question"]) == ("", {"alike": "గంపలో", "word": "గంప"})
    added = page.teach(("మాట", "మాట", "మాటా"), ("గంప", "గంప"), ("గంప", "గంపలో")).json()["sentences"][-1]
    assert (added["said"], added["question"]) == ("గంపలో", None)
    other = page.say("మాటలు చాలా ఉన్నాయి")
    assert other["question"]["alike"] == "మాటలు"
    page.write(other["file"], "మాటలు చాలా ఉన్నాయి", other="మాటలు")
    assert page.state()["sentences"][-1]["question"] is None
    page.write(other["file"], "మాటకారి చాలా మంచివాడు")  # that answer was about one word, not about the recording
    assert page.state()["sentences"][-1]["question"] == {"alike": "మాటకారి", "word": "మాట"}


def test_a_word_listed_later_is_found_in_earlier_sentences(desk):
    page = desk()
    page.agree()
    file = page.say("మా గంప ఇక్కడ ఉంది")["file"]
    assert page.teach(("గంప", "గంప")).json()["sentences"] == [
        {"file": file, "speaker": "p1", "said": "గంప", "reference": "మా గంప ఇక్కడ ఉంది", "question": None}]


def test_a_deleted_recording_is_counted_and_its_number_never_comes_back(desk):
    page = desk()
    page.agree()
    kept, gone = page.record().json()["added"], page.record().json()["added"]
    state = page.web.delete(f"/api/recordings/{gone}").json()
    assert state["deleted"] == 1 and [s["file"] for s in state["sentences"]] == [kept] == ["001.wav"]
    assert [p.name for p in (run.folder("pilot") / "audio").iterdir()] == [kept]
    assert page.web.get(f"/api/recordings/{gone}").status_code == 404
    assert page.record().json()["added"] == "003.wav"
    assert page.web.delete("/api/recordings/..%2Fspeakers.csv").status_code == 404 and (run.folder("pilot") / "speakers.csv").exists()


def test_only_a_usable_recording_gets_in(desk):
    page = desk()
    note = b"OggS" + bytes(24) + b"OpusHead\x01\x01" + struct.pack("<H", 312) + bytes(40) + b"OggS\x00\x04" + struct.pack("<q", 48000 * 4) + bytes(8)
    assert page.record(data=note).json()["added"] == "001.ogg"
    assert page.web.get("/api/recordings/001.ogg").content == note  # a voice note stays as it came
    for data, reason in ((note, "here already, as 001.ogg"), (b"hello", "can't read that file"), (note[:20], "can't read that file"), (note[:37], "can't read that file"),
                         (audio.write_wav(speech(0.3)), "between half a second"), (audio.write_wav(speech(31)), "between half a second")):
        answer = page.record(data=data)
        assert answer.status_code == 400 and reason in answer.json()["detail"], answer.json()
    assert page.record(speaker="p2").status_code == 404  # a pilot has one speaker
    assert len(page.state()["sentences"]) == 1


@pytest.mark.skipif(sys.platform != "darwin", reason="only a Mac converts recordings by itself")
def test_a_phones_recording_is_converted(desk, tmp_path):
    (tmp_path / "a.wav").write_bytes(audio.write_wav(speech(2)))
    subprocess.run(["/usr/bin/afconvert", "-f", "m4af", "-d", "aac", str(tmp_path / "a.wav"), str(tmp_path / "a.m4a")], check=True)
    page = desk()
    file = page.record(data=(tmp_path / "a.m4a").read_bytes()).json()["added"]
    seconds = len(audio.read_wav((run.folder("pilot") / "audio" / file).read_bytes())) / audio.RATE
    assert file == "001.wav" and 1.9 < seconds < 2.2


def test_the_final_test_is_frozen_between_the_words_and_the_recordings(desk):
    page = desk("heldout")
    assert page.state()["people"] == ["p1", "p2"]
    page.agree()
    page.teach(("మాట", "మాట"))
    assert page.teach(("గంప", "గంప"), speaker="p2").json()["words"][0]["speaker"] == "p1"  # one list leaves the other alone
    refused = page.record()
    assert refused.status_code == 409 and "have to be frozen before anyone records" in refused.json()["detail"]
    run.main(["heldout", "--freeze", "--each", "2"])
    assert page.state()["frozen"] and page.state()["wanted"]["said"] == 20
    for attempt in (page.teach(("వేరే", "వేరే")), page.agree()):
        assert attempt.status_code == 409 and "frozen" in attempt.json()["detail"]
    assert page.say("ఆ గంప ఇక్కడ ఉంది", speaker="p2")["said"] == "గంప"
    assert page.say("ఆ గంప ఇక్కడ ఉంది", speaker="p1")["said"] == ""  # that is the other family's word
    assert page.state()["answer"].endswith("Still missing, by PROTOCOL.md: 39 with a taught word and 39 without one.")


def test_only_this_mac_and_this_page_get_in(desk):
    page = desk()
    assert page.web.get("/").status_code == 200 and page.web.get("/record.js").status_code == 200
    assert page.web.get("/api/state", headers={"Host": "evil.example"}).status_code == 400
    for method, path in (("GET", "/api/state"), ("POST", "/api/recordings?speaker=p1")):
        assert page.web.request(method, path, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert page.state()["sentences"] == []


def test_a_damaged_table_is_named_and_not_overwritten(desk):
    page = desk()
    table = run.folder("pilot") / "words.csv"
    table.write_text("speaker;word\n", encoding="utf-8")
    for attempt in (page.web.get("/api/state"), page.teach(("మాట", "మాట"))):
        assert attempt.status_code == 409 and "words.csv needs these columns" in attempt.json()["detail"]
    assert table.read_text(encoding="utf-8") == "speaker;word\n"


def test_tables_that_were_begun_by_hand_are_kept(desk):
    place = run.folder("pilot")
    run.prepare("pilot")
    (place / "speakers.csv").write_text("speaker,language,consent\ne1,te-IN,2026-12-26\n", encoding="utf-8")
    (place / "words.csv").write_text("speaker,word,spelling,accept,roman,sounds_like\ne1,గంప,గంప,,gampa,గంట\n", encoding="utf-8")
    page = desk()
    assert page.state()["people"] == ["e1"]
    words = page.teach(("గంప", "గంప", "", "gampa"), ("గంప", "గంపలో"), speaker="e1").json()["words"]
    assert [(w["spelling"], w["sounds_like"]) for w in words] == [("గంప", "గంట"), ("గంపలో", "")]
    assert json.loads((place / "recorder.json").read_text())["last"] == 0 if (place / "recorder.json").exists() else True


def test_taking_back_a_yes_deletes_everything_of_that_speaker(desk):
    page, place = desk("heldout"), run.folder("heldout")
    page.agree()
    page.teach(("మాట", "మాట"))
    page.teach(("గంప", "గంప"), speaker="p2")
    run.main(["heldout", "--freeze"])
    page.say("మా మాట వినండి", speaker="p1")
    page.write(page.say("గంపలు కొన్నారు", speaker="p2")["file"], "గంపలు కొన్నారు", other="గంపలు")
    said = {"p1": "మా మాట", "p2": "ఆ గంపలు"}
    lines = [{"id": f"{who}{n}", "speaker": who, "file": f"00{i}.wav", "transcript": said[who]} for i, who in ((1, "p1"), (2, "p2")) for n in (1, 2)]
    unknown = {"id": "x", "transcript": "ఆ గంప"}  # it doesn't say whose it is, so it can't be kept
    (place / "answers.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [*lines, unknown]), encoding="utf-8")
    (place / "sentences_scored.csv").write_text("ఆ గంపలు", encoding="utf-8")
    assert page.agree(agreed=False).status_code == 409  # nothing else can change now, and still this must work
    # It is all or nothing. When a table can't be read, not even a recording goes.
    good = (place / "words.csv").read_bytes()
    (place / "words.csv").write_text("damaged", encoding="utf-8")
    before = {p: p.read_bytes() for p in place.rglob("*") if p.is_file()}
    assert page.web.delete("/api/speakers/p2").status_code == 409
    assert {p: p.read_bytes() for p in place.rglob("*") if p.is_file()} == before
    (place / "words.csv").write_bytes(good)
    state = page.web.delete("/api/speakers/p2").json()
    assert [s["speaker"] for s in state["speakers"]] == [w["speaker"] for w in state["words"]] == [s["speaker"] for s in state["sentences"]] == ["p1"]
    assert run.answers(run.Test("heldout")) == lines[:2] and (place / "audio" / "001.wav").exists()
    assert (place / "answers.jsonl").stat().st_mode & 0o077 == 0
    for file in place.rglob("*"):  # not a trace of the other one is left, in any file
        assert file.is_dir() or file.name == "001.wav" or "గంప" not in file.read_text(encoding="utf-8"), file
    assert not (place / "audio" / "002.wav").exists()
    page.web.delete("/api/speakers/p1")
    assert not (place / "answers.jsonl").exists() and not page.state()["answered"] and page.state()["people"] == ["p1", "p2"]
    assert page.web.delete("/api/speakers/p3").status_code == 404
