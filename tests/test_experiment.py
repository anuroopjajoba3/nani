"""The evaluation, with a stand-in for Sarvam. Proves the test is run and scored as PROTOCOL.md says."""
import base64
import csv
import json
import re
import struct
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import audio  # noqa: E402
from experiment import power, probe, run, score  # noqa: E402
from sarvam import Heard, Sarvam, SarvamError  # noqa: E402
from test_app import speech  # noqa: E402

PLACES = ["ఇంట్లో", "ఊళ్ళో", "పెరట్లో", "తోటలో", "గుడిలో", "బడిలో"]
TELUGU = re.compile("[\u0c00-\u0c7f]")


class FakeSarvam:
    """Writes down the reference, but misses a taught word unless it is told to hear it."""

    def __init__(self, sentences, hears):
        self.sentences, self.hears, self.calls, self.broken = sentences, hears, [], set()

    def listen(self, wav, language, english=False, piece=0, terms=()):
        s = self.sentences[wav]
        self.calls.append((s["file"], tuple(terms)))
        if s["file"] in self.broken:
            raise SarvamError("Sarvam is busy right now.", 503)
        text = s["reference"]
        if s["said"] and not self.hears(s, terms):
            text = text.replace(s["said"], "రోజు")
        return Heard.of(text, model="saaras:v4", ms=400 + 5 * len(terms), request="r", raw={"transcript": text})

    def _call(self, fn, **request):
        class Answer:
            model, request_id, text = "dictate", "d", self.sentences[request["file"][1]]["reference"]
            model_dump = staticmethod(lambda mode: {"text": "x"})
        self.calls.append(("dictate", json.dumps(request["vocabulary"], ensure_ascii=False)))
        return Answer

    class client:
        class dictate:
            transcribe = None


@pytest.fixture
def lab(monkeypatch, tmp_path):
    """Makes a test's files, and keeps everything it writes out of the repository."""
    monkeypatch.setenv("NANI_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("SARVAM_API_KEY", "")
    monkeypatch.setenv("SARVAM_TRAINING_OFF", "yes")
    monkeypatch.setenv("SARVAM_NO_RETENTION", "yes")
    monkeypatch.setattr(run, "FROZEN", tmp_path / "frozen.json")
    monkeypatch.setattr(run, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(score, "DRAWS", 300)
    clip = [0]

    def make(name, words=10, each=2, without=20, speakers=("e1", "e2"), consent="2026-12-26", prefix="పదం"):
        place = run.folder(name)
        (place / "audio").mkdir(parents=True, exist_ok=True)
        rows = {"speakers.csv": [(s, "te-IN", consent) for s in speakers], "words.csv": [], "sentences.csv": []}
        for s in speakers:
            for i in range(words):
                word = f"{prefix}{s}{i}"
                rows["words.csv"] += [(s, word, word, "", f"{word}r", "రోజు"), (s, word, word + "లో", "", f"{word}lo", "")]
                for n in range(each):
                    said = word + "లో" * (n % 2)
                    rows["sentences.csv"].append((s, said, f"మా అమ్మ {said} {PLACES[n]} చేసేది"))
            rows["sentences.csv"] += [(s, "", f"నిన్న రోజు {i} వాన పడింది") for i in range(without)]
        files = {}
        for i, (s, said, reference) in enumerate(rows["sentences.csv"]):
            clip[0] += 1
            wav = audio.write_wav(speech(1 + clip[0] / 1000))
            (place / "audio" / f"{i}.wav").write_bytes(wav)
            files[wav] = {"file": f"{i}.wav", "speaker": s, "said": said, "reference": reference}
        rows["sentences.csv"] = [(f["file"], f["speaker"], f["said"], f["reference"]) for f in files.values()]
        for table, content in rows.items():
            with open(place / table, "w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows([run.TABLES[table], *content])
        return files
    return make


def with_list(s, terms):
    return any(t in s["said"] for t in terms)


@pytest.mark.parametrize("native, roman, decision, script", [
    (3, 0, "go on", "native"), (2, 5, "go on", "roman"), (4, 4, "go on", "native"), (2, 1, "stop", "native")])
def test_the_pilot_follows_its_rule(lab, native, roman, decision, script):
    files = lab("pilot", words=20, each=1, without=5, speakers=("e1",))

    def hears(s, terms):
        n = int(s["file"].split(".")[0])
        return n >= 12 or bool(terms) and n < (roman if terms[0].endswith("r") else native)

    ai = FakeSarvam(files, hears)
    run.main(["pilot", "--go"], ai=ai)
    result = score.main(["pilot"])
    assert (result["missed_without_a_list"], result["recovered"]) == (12, {"native": native, "roman": roman})
    assert (result["decision"], result["script"]) == (decision, script)


def test_a_pilot_that_is_too_easy_says_so(lab):
    ai = FakeSarvam(lab("pilot", words=20, each=1, without=5, speakers=("e1",)), lambda s, terms: True)
    run.main(["pilot", "--go"], ai=ai)
    assert score.main(["pilot"])["decision"].startswith("too easy")


def test_the_held_out_test_from_start_to_finish(lab, tmp_path):
    files = lab("heldout")
    heard_anyway = {s["file"] for s in [f for f in files.values() if f["said"]][::4]}
    ai = FakeSarvam(files, lambda s, terms: s["file"] in heard_anyway or with_list(s, terms))
    run.main(["heldout", "--freeze", "--each", "2"])
    run.main(["heldout", "--go"], ai=ai)
    result = score.main(["heldout"])
    assert result["sentences"] == 80 and result["left_out"] == 0 and result["as_frozen"]
    assert "not elders" in result["voices"]  # the page that shows a result must say whose voices these are
    assert result["arms"]["standard"]["recall"]["heard"] == 10 and result["arms"]["family"]["recall"]["heard"] == 40
    assert result["comparisons"]["family_against_standard"]["recall"] | {"range": 0} == {
        "rise": 0.75, "range": 0, "fixed": 30, "broken": 0, "p": 0.0}
    assert result["conclusion"] == "the list works" and result["family_specific"] and all(result["marks"].values())
    assert result["repeats"]["family"] == {"recordings": 10, "changed": 0}
    # Every arm asked about every recording, and each elder's list held only that elder's words.
    assert len(ai.calls) == 80 * 5 + 10 * 2 * 2
    speaker = {s["file"]: s["speaker"] for s in files.values()}
    lists = [(speaker[f], terms) for f, terms in ai.calls if f in speaker and any("పదం" in t for t in terms)]
    assert lists and all(s in t for s, terms in lists for t in terms) and {len(t) for _, t in lists} == {20}
    # Counts are published. Words, sentences and transcripts are not.
    published = (tmp_path / "results" / "heldout.json").read_text(encoding="utf-8")
    assert "పదం" not in published and "అమ్మ" not in published
    private = run.folder("heldout") / "answers.jsonl"
    assert private.stat().st_mode & 0o077 == 0 and "అమ్మ" in private.read_text(encoding="utf-8")


def test_no_gain_and_harm_are_both_reported(lab):
    files = lab("heldout")
    run.main(["heldout", "--freeze", "--each", "2"])
    ai = FakeSarvam(files, lambda s, terms: False)
    plain = ai.listen

    def inserting(wav, language, english=False, piece=0, terms=()):
        text = plain(wav, language, english, piece, terms)
        extra = f" {terms[0]}తో" if terms and not ai.sentences[wav]["said"] else ""  # an ending that is not on the list
        return Heard.of(str(text) + extra, model="saaras:v4", ms=text.ms, request="r", raw={})

    ai.listen = inserting
    run.main(["heldout", "--go"], ai=ai)
    result = score.main(["heldout"])
    assert result["arms"]["family"]["false_insertions"] == {"sentences": 40, "of": 40, "at_most": 1.0}
    assert not any(result["marks"][k] for k in ("recall", "by_word", "false_insertions", "other_word_errors"))
    assert result["conclusion"] == "only Dictate works" and not result["family_specific"]


def test_nothing_is_claimed_when_there_is_no_room_or_too_much_is_lost(lab):
    files = lab("heldout")
    run.main(["heldout", "--freeze", "--each", "2"])
    ai = FakeSarvam(files, lambda s, terms: True)
    ai.broken = {f"{i}.wav" for i in range(5)}
    run.main(["heldout", "--go"], ai=ai)
    assert score.main(["heldout"])["conclusion"].startswith("no claim")
    ai.broken, before = set(), len(ai.calls)
    run.main(["heldout", "--go"], ai=ai)  # picks up only what failed
    assert len(ai.calls) - before < 40
    assert score.main(["heldout"])["conclusion"].startswith("no room")


def test_the_freeze_holds(lab):
    files = lab("heldout")
    ai = FakeSarvam(files, with_list)
    with pytest.raises(run.Problem, match="Freeze the words"):
        run.main(["heldout", "--go"], ai=ai)
    run.main(["heldout", "--freeze"])
    with open(run.folder("heldout") / "words.csv", "a", encoding="utf-8") as f:
        f.write("e1,కొత్తది,కొత్తది,,kottadi,\n")
    with pytest.raises(run.Problem, match="Changed since the freeze: words"):
        run.main(["heldout", "--go"], ai=ai)
    assert not ai.calls


def test_the_pilot_cannot_leak_into_the_result(lab):
    lab("pilot", words=20, each=1, without=5, speakers=("e1",))
    lab("heldout")
    with pytest.raises(run.Problem, match="rows of words.csv were in the pilot.*: 2, 3") as caught:
        run.main(["heldout", "--freeze"])
    assert not TELUGU.search(str(caught.value))
    files = lab("heldout", prefix="మాట")
    run.main(["heldout", "--freeze"])
    old = next((run.folder("pilot") / "audio").glob("*.wav"))
    (run.folder("heldout") / "audio" / "0.wav").write_bytes(old.read_bytes())
    with pytest.raises(run.Problem, match="recordings were in the pilot"):
        run.main(["heldout", "--go"], ai=FakeSarvam(files, with_list))


@pytest.mark.parametrize("consent, training, retention, reason", [
    ("", "yes", "yes", "no consent date"), ("2026-12-26", "", "yes", "switch off Model training"),
    ("2026-12-26", "yes", "", "to No retention")])
def test_no_voice_is_sent_without_consent_and_the_right_settings(lab, monkeypatch, consent, training, retention, reason):
    ai = FakeSarvam(lab("pilot", words=8, each=1, without=0, consent=consent), with_list)
    monkeypatch.setenv("SARVAM_TRAINING_OFF", training)
    monkeypatch.setenv("SARVAM_NO_RETENTION", retention)
    with pytest.raises(run.Problem, match=reason):
        run.main(["pilot", "--go"], ai=ai)
    assert not ai.calls


def test_a_synthetic_voice_never_becomes_a_result(lab, monkeypatch, tmp_path):
    ai = FakeSarvam(lab("pilot", words=20, each=1, without=5, speakers=("e1",), consent="synthetic"), with_list)
    monkeypatch.setenv("SARVAM_TRAINING_OFF", "")
    run.main(["pilot", "--go"], ai=ai)
    assert "not a result" in score.main(["pilot"])["voices"] and not (tmp_path / "results").exists()


def test_it_stops_at_the_budget_and_never_pays_twice(lab, capsys):
    ai = FakeSarvam(lab("pilot", words=20, each=1, without=5, speakers=("e1",)), with_list)
    run.main(["pilot"], ai=ai)
    assert not ai.calls and "Nothing was sent" in capsys.readouterr().out
    run.main(["pilot", "--go", "--budget", "0.1"], ai=ai)
    assert 0 < len(ai.calls) < 75 and sum(a["rupees"] for a in run.answers(run.Test("pilot"))) <= 0.1
    run.main(["pilot", "--go"], ai=ai)
    run.main(["pilot", "--go"], ai=ai)
    assert len(ai.calls) == 75


@pytest.mark.parametrize("change, reason", [
    (lambda r: r | {"reference": ""}, "write down what was said"),
    (lambda r: r | {"said": "తెలియదు"}, "not one of this speaker's spellings"),
    (lambda r: r | {"reference": "వేరే మాట"}, "does not contain"),
    (lambda r: r | {"said": ""}, "belongs in the said column"),
    (lambda r: r | {"file": "none.wav"}, "No recording called"),
    (lambda r: r | {"file": ""}, "row 2: the name of its recording is missing"),
    (lambda r: r | {"speaker": "అమ్మమ్మ"}, "its speaker is not in speakers.csv")])
def test_mistakes_in_the_tables_are_caught(lab, change, reason):
    lab("pilot", words=3, each=1, without=0)
    path = run.folder("pilot") / "sentences.csv"
    rows = run.read_table(path)
    rows[0] = change(rows[0])
    with open(path, "w", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, run.TABLES["sentences.csv"])
        out.writeheader()
        out.writerows(rows)
    with pytest.raises(run.Problem, match=reason) as caught:
        run.Test("pilot")
    assert not TELUGU.search(str(caught.value))  # what a command prints can end up in a chat, and her words are private


MADE_UP = {  # not from anyone's family
    "speakers.csv": "speaker,language,consent\ne1,te-IN,2026-12-26\n",
    "words.csv": "speaker,word,spelling,accept,roman,sounds_like\ne1,రోలు,రోలు,,rolu,\ne1,రోలు,రోట్లో,,rotlo,\n",
    "sentences.csv": "file,speaker,said,reference\ns01.wav,e1,రోట్లో,మా అమ్మ రోట్లో పచ్చడి నూరేది\n"
                     "x01.wav,e1,,మా మామయ్య రోడ్డులో పచ్చడి అమ్మేవాడు\n"}


@pytest.fixture
def desk(lab):
    """Two made-up sentences, in tables that each test saves again the way some program would."""
    place = run.folder("pilot")
    (place / "audio").mkdir(parents=True)
    for i, name in enumerate(("s01.wav", "x01.wav")):
        (place / "audio" / name).write_bytes(audio.write_wav(speech(1 + i / 10)))

    def save(change=lambda text: text, only=tuple(MADE_UP), encoding="utf-8"):
        for name, text in MADE_UP.items():
            (place / name).write_bytes(change(text).encode(encoding) if name in only else text.encode())
        return run.Test("pilot")
    return save


def test_a_table_saved_by_excel_reads_the_same(desk):
    plain = desk()
    excel = desk(lambda t: t.replace("2026-12-26", "12/26/26").replace("\n", "\r\n"), encoding="utf-8-sig")
    assert excel.speakers["e1"]["consent"] == "2026-12-26"
    assert (excel.speakers, excel.words, excel.sentences) == (plain.speakers, plain.words, plain.sentences)
    assert run.fingerprint(excel, "native") == run.fingerprint(plain, "native")  # or Excel alone would break the freeze


@pytest.mark.parametrize("only, change, encoding, reason", [
    ("words.csv", lambda t: re.sub("[^\n -~]", "_", t), "utf-8", "words.csv, row 2: letters were lost"),
    ("sentences.csv", lambda t: re.sub("[^\n -~]", "?", t), "utf-8", "sentences.csv, row 2: letters were lost"),
    ("words.csv", lambda t: re.sub("[^\n -~]", "’", t), "mac_roman", "letters were lost"),
    ("sentences.csv", lambda t: t, "utf-16", "letters were lost"),
    ("sentences.csv", lambda t: t.replace(" పచ్చడి నూరేది", ", పచ్చడి నూరేది"), "utf-8", "row 2: there is a comma too many"),
    ("sentences.csv", lambda t: t.replace("reference", "reference,").replace(" పచ్చడి నూరేది", ", పచ్చడి నూరేది"), "utf-8",
     "row 2: there is a comma too many"),  # the same comma, once Excel has given it a column
    ("words.csv", lambda t: t.replace("రోట్లో,,", "రోట్లో,రోటిలో,రోలులో,"), "utf-8", "row 3: there is a comma too many"),
    ("words.csv", lambda t: t.replace(",rotlo", ",రోట్లో"), "utf-8", "row 3: the roman column is for English letters"),
    ("words.csv", lambda t: t.replace("e1,రోలు,రోట్లో", "e2,రోలు,రోట్లో"), "utf-8", "row 3: its speaker"),
    ("words.csv", lambda t: t.replace("రోలు,రోట్లో", "రోలు,"), "utf-8", "row 3: it needs a word and a spelling"),
    ("speakers.csv", lambda t: t.replace("te-IN", "Telugu"), "utf-8", "row 2: the language must be one of te-IN"),
    ("speakers.csv", lambda t: t.replace(",", ";"), "utf-8", "commas between them: speaker, language, consent")])
def test_a_table_that_was_damaged_is_never_used(desk, only, change, encoding, reason):
    with pytest.raises(run.Problem, match=reason) as caught:
        desk(change, (only,), encoding)
    assert not TELUGU.search(str(caught.value))


def test_commas_inside_one_cell_are_harmless(desk):
    test = desk(lambda t: t.replace("మా అమ్మ రోట్లో పచ్చడి నూరేది", '"మా అమ్మ రోట్లో, పచ్చడి నూరేది"')
                .replace("రోట్లో,,rotlo", 'రోట్లో,"రోటిలో, రోలులో",rotlo'))
    assert test.sentences[0]["reference"] == "మా అమ్మ రోట్లో, పచ్చడి నూరేది"
    assert test.accepted("e1", "రోట్లో") == ["రోట్లో", "రోటిలో", "రోలులో"]


@pytest.mark.parametrize("written, meant", [
    ("2026-12-26", "2026-12-26"), ("12/26/26", "2026-12-26"), ("12/26/2026", "2026-12-26"), ("26/12/26", "2026-12-26"),
    ("26/12/2026", "2026-12-26"), ("synthetic", "synthetic"), ("yes", "yes"), ("", "")])
def test_a_consent_date_survives_a_spreadsheet(written, meant):
    assert run.plain_date(written) == meant


def test_the_folder_starts_empty_and_is_never_overwritten(lab, tmp_path):
    run.main(["pilot", "--init"])
    place = run.folder("pilot")
    assert {p.name for p in place.iterdir()} == {"audio", "consent", *run.TABLES}
    for program in (run, score):  # an empty pilot used to be priced at nothing, and scored as "too easy"
        with pytest.raises(run.Problem, match="still empty"):
            program.main(["pilot"])
    (place / "words.csv").write_text("hers")
    run.main(["pilot", "--init"])
    assert (place / "words.csv").read_text() == "hers"
    if sys.platform == "darwin":  # everything on a Mac's Desktop may be copied to iCloud
        label = ["xattr", "-p", "com.apple.fileprovider.ignore#P", str(tmp_path / "data")]
        assert subprocess.run(label, capture_output=True, text=True).stdout.strip() == "1"


def test_missing_sentences_are_pointed_out(lab, capsys):
    lab("pilot", words=12, each=1, without=2, speakers=("e1",))
    run.main(["pilot"])
    assert "Still missing, by PROTOCOL.md: 8 with a taught word and 3 without one." in capsys.readouterr().out
    lab("heldout", words=10, each=2, without=18, prefix="మాట")
    run.main(["heldout", "--freeze"])  # which asks for three sentences for each word, unless it is told two
    run.main(["heldout"])
    assert "Still missing, by PROTOCOL.md: 20 with a taught word and 4 without one." in capsys.readouterr().out
    run.main(["heldout", "--freeze", "--each", "2"])
    run.main(["heldout"])
    assert "Still missing, by PROTOCOL.md: 4 without one." in capsys.readouterr().out


def test_nothing_is_sent_while_a_sentence_is_missing(lab):
    """Nothing can be added once Sarvam has answered, so --go typed too early must not end the recording."""
    ai = FakeSarvam(lab("pilot", words=19, each=1, without=5, speakers=("e1",)), with_list)
    with pytest.raises(run.Problem, match="Record the rest first"):
        run.main(["pilot", "--go"], ai=ai)
    assert not ai.calls and not (run.folder("pilot") / "answers.jsonl").exists()
    run.main(["pilot", "--go", "--short"], ai=ai)  # one of 25 may be missing
    result = score.main(["pilot"])
    assert len(ai.calls) == 24 * 3 and (result["decision"], result["missing"]) == ("go on", 1)


def test_half_a_test_makes_no_claim(lab):
    """It used to say that the list works after one of the two speakers had taken back their yes."""
    files = lab("heldout")
    run.main(["heldout", "--freeze", "--each", "2"])
    run.main(["heldout", "--go"], ai=FakeSarvam(files, with_list))
    assert score.main(["heldout"])["conclusion"] == "the list works"
    place = run.folder("heldout")
    for name in ("speakers", "words", "sentences"):
        run.write_table(place / f"{name}.csv", [r for r in run.read_table(place / f"{name}.csv") if r["speaker"] == "e1"])
    result = score.main(["heldout"])
    assert result["conclusion"].startswith("no claim") and not result["family_specific"]
    assert (result["sentences"], result["missing"], result["as_frozen"]) == (40, 40, False)


def test_a_word_said_too_often_does_not_hide_one_said_too_little(lab, capsys):
    lab("heldout", words=10, each=2, without=20)
    table = run.folder("heldout") / "sentences.csv"
    text = table.read_text(encoding="utf-8")
    table.write_text(text.replace("పదంe10,మా అమ్మ పదంe10 ", "పదంe11,మా అమ్మ పదంe11 "), encoding="utf-8")
    run.main(["heldout", "--freeze", "--each", "2"])
    run.main(["heldout"])
    assert "Still missing, by PROTOCOL.md: 1 with a taught word." in capsys.readouterr().out


def test_a_second_pilot_never_loses_the_first(lab, capsys):
    lab("pilot", words=2, each=1, without=1, speakers=("e1",))
    kept = {p.name: p.read_bytes() for p in run.folder("pilot").rglob("*") if p.is_file()}
    run.main(["pilot", "--again"])
    assert {p.name: p.read_bytes() for p in run.folder("pilot-1").rglob("*") if p.is_file()} == kept
    assert run.read_table(run.folder("pilot") / "words.csv") == []
    lab("pilot", words=2, each=1, without=1, speakers=("e1",), prefix="మాట")
    run.main(["pilot", "--again"])
    assert run.folder("pilot-1").exists() and run.folder("pilot-2").exists()
    # The words of every pilot are out of bounds in the held-out test, not only those of the last one.
    for prefix in ("పదం", "మాట"):
        lab("heldout", words=1, prefix=prefix)
        with pytest.raises(run.Problem, match="were in the pilot"):
            run.main(["heldout", "--freeze"])
    with pytest.raises(run.Problem, match="Only the pilot"):
        run.main(["heldout", "--again"])


def test_the_length_of_a_voice_note_is_read_from_the_file():
    page = lambda position, body: b"OggS\x00\x00" + struct.pack("<q", position) + bytes(13) + body
    note = page(0, b"OpusHead\x01\x01" + struct.pack("<H", 312) + bytes(7)) + page(48000 * 6 + 312, b"sound")
    assert run.seconds_of(note) == 6.0 and run.seconds_of(audio.write_wav(speech(2))) == 2.0
    with pytest.raises(run.Problem):
        run.seconds_of(b"something else")


def test_an_unfinished_pilot_gives_no_verdict(lab):
    files = lab("pilot", words=20, each=1, without=5, speakers=("e1",))
    decide = lambda: score.pilot(run.Test("pilot"))["decision"]
    assert decide().startswith("not finished")  # it used to say "too easy" before anything was sent
    ai = FakeSarvam(files, with_list)
    ai.broken = {"3.wav", "7.wav"}
    run.main(["pilot", "--go"], ai=ai)
    assert decide().startswith("not finished")
    ai.broken = {"3.wav"}
    run.main(["pilot", "--go"], ai=ai)
    assert decide() == "go on"  # one in twenty may be missing, as in the held-out test


def test_a_voice_memo_converted_on_a_mac_can_be_used(lab):
    """afconvert writes this newer kind of header for an iPhone's recording. It stopped the first walk through the pilot."""
    sound = audio.write_wav(speech(2))
    samples = sound[44:]
    fmt = struct.pack("<HHIIHHHHI", 0xFFFE, 1, 16000, 32000, 2, 16, 22, 16, 4) + bytes.fromhex("0100000000001000800000aa00389b71")
    body = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(samples)) + samples
    memo = b"RIFF" + struct.pack("<I", len(body)) + body
    assert run.ordinary(memo) == sound and run.ordinary(sound) == sound and run.ordinary(b"OggS") == b"OggS"

    lab("pilot", words=2, each=1, without=0, speakers=("e1",))
    first = next((run.folder("pilot") / "audio").iterdir())
    first.write_bytes(memo)
    assert run.Test("pilot").audio[first.name] == sound
    first.write_bytes(b"\0\0\0\x1cftypM4A ")
    with pytest.raises(run.Problem, match=f"{first.name}: Only WAV files"):
        run.Test("pilot")



def test_the_protocol_quotes_the_real_power_figures():
    text = (Path(run.HERE) / "PROTOCOL.md").read_text(encoding="utf-8")
    rise = power.changes(0.5, 0.7)
    for n, sentences in ((40, 2), (60, 3)):
        figures = [power.chance_of_proof(n, *rise)] + [
            power.chance_of_proof(20, *power.word_changes(*rise, shared, sentences)) for shared in (0, 0.5)]
        rows = " ".join(line for line in text.splitlines() if line.startswith(f"| {n} "))
        assert all(f"{f:.0%}" in rows for f in figures), (n, figures)
    assert power.two_sided(6, 0) < 0.05 < power.two_sided(5, 0)


# ---- What really goes over the wire ----

def server(answer):
    """The real Sarvam SDK, talking to a pretend server in this process."""
    asked = []

    def reply(request):
        request.read()
        body = request.content.decode("utf-8", "replace")
        fields = dict(re.findall(r'name="(\w+)"(?:; filename="[^"]*")?(?:\r\nContent-Type: [^\r]*)?\r\n\r\n(.*?)\r\n--', body, re.S))
        if not fields:
            fields = json.loads(body)
        asked.append((request.url.path, fields))
        status, content = answer(request.url.path, fields)
        return httpx.Response(status, json=content)

    from sarvamai import SarvamAI
    ai = Sarvam("test")
    ai.client = SarvamAI(api_subscription_key="test", httpx_client=httpx.Client(transport=httpx.MockTransport(reply)))
    return ai, asked


def test_a_word_list_is_sent_the_way_sarvam_asks_for_it():
    ai, asked = server(lambda path, f: (200, {"request_id": "r1", "transcript": " రోట్లో దంచేది ", "words": [
        {"text": "రోట్లో", "start": 0.1, "end": 0.6}, {"text": "దంచేది", "start": None, "end": None}]}))
    said = ai.listen(audio.write_wav(speech(1)), "te-IN", False, 0, ["రోలు", "రోట్లో"])
    assert said == "రోట్లో దంచేది" and said.request == "r1" and said.model == "saaras:v4" and said.ms >= 0
    assert said.words[0] == {"text": "రోట్లో", "start": 0.1, "end": 0.6} and said.words[1]["start"] is None
    path, fields = asked[0]
    assert path == "/speech-to-text" and json.loads(fields["keyterms"]) == ["రోలు", "రోట్లో"]
    assert (fields["model"], fields["mode"], fields["language_code"], fields["timestamp_granularity"]) == (
        "saaras:v4", "transcribe", "te-IN", "word")
    ai.listen(audio.write_wav(speech(1)), "te-IN", True)
    # With no list, the SDK itself sends "null". Sarvam takes that as no list.
    assert asked[1][1]["keyterms"] == "null" and "timestamp_granularity" not in asked[1][1] and asked[1][1]["mode"] == "translate"


def test_captions_survive_if_word_times_are_refused():
    ai, asked = server(lambda path, f: (400, {"error": {"message": "no", "code": "x"}}) if "timestamp_granularity" in f
                       else (200, {"transcript": "మాట"}))
    assert ai.listen(audio.write_wav(speech(1)), "te-IN") == "మాట" and len(asked) == 2
