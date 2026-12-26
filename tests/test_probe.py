"""The live check and its spending limit, against a pretend Sarvam. Nothing leaves this computer and nothing is spent."""
import base64
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import audio  # noqa: E402
from experiment import meter, probe, run  # noqa: E402
from sarvam import SarvamError  # noqa: E402

KEY = "a-key-that-must-never-be-written-down"
ANSWERS = {  # what the chat model says, by the name of the form it has to fill in
    "story_card": {"title": "A mortar", "topics": ["food"], "follow_ups": ["Who made it?"]},
    "rare_words": {"words": [{"word": "రోడ్డులో", "line": 0, "guess": "on the road"}]},
    "meaning": {"explained": True, "meaning": "A big stone with a hollow."},
    "spellings": {"words": ["రోలు", "రోడ్డు"], "sentence": "మా అమ్మ రోట్లో పచ్చడి నూరేది."},
    "call_question": {"line": 0, "quote": "big stone", "question": "Who made it?"},
}


@pytest.fixture
def sarvam(monkeypatch, tmp_path):
    """A pretend Sarvam that hears రోడ్డులో for రోట్లో unless the word is on the list. With the list, it hears రోలులో for
    రోడ్డులో too, as the real one did. Returns everything it was sent."""
    said, asked = {}, []
    monkeypatch.setenv("NANI_DATA", str(tmp_path))
    monkeypatch.setenv("SARVAM_API_KEY", KEY)
    monkeypatch.setattr(probe, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(probe.shutil, "which", lambda name: None)  # no ffmpeg needed

    def speak(language, text, path):  # each sentence is a chime of its own length, with a word every third of a second
        path.write_bytes(audio.tone(len(text) / 15 + len(said) / 1000))
        words = [{"text": w, "start": i / 3} for i, w in enumerate(text.split())]
        path.with_suffix(".json").write_text(json.dumps({"said": text, "words": words}), encoding="utf-8")
        said[audio.read_wav(path.read_bytes()).tobytes()] = text

    def reply(request):
        path, (fields, wav) = request.url.path, meter.unpack(request)
        asked.append((path, fields))
        error = lambda status, message: httpx.Response(status, json={"error": {"message": message, "code": "x"}})
        if request.headers["api-subscription-key"] != KEY:
            return error(403, "wrong key")
        if path == "/text-to-speech":
            return httpx.Response(200, json={"audios": [base64.b64encode(audio.tone(1)).decode()]})
        if path in ("/translate", "/transliterate"):
            return httpx.Response(200, json={"translated_text": "யார் செய்தார்கள்?", "transliterated_text": "rolu", "source_language_code": "te-IN"})
        if path == "/v2/dictate":
            return httpx.Response(200, json={"request_id": "d", "model": "m", "transcript": "a", "text": "b", "corrections": [],
                                             "usage": {"audio_duration_s": 2, "words": 1, "llm_input_tokens": 1, "llm_output_tokens": 1}})
        if path.endswith("/chat/completions"):
            form = (fields.get("response_format") or {}).get("json_schema", {}).get("name")
            text = json.dumps(ANSWERS[form], ensure_ascii=False) if form else "ఎవరు చేశారు?"
            return httpx.Response(200, json={"id": "c", "object": "chat.completion", "created": 1, "model": "m", "choices": [
                {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
                "usage": {"prompt_tokens": 400, "completion_tokens": 60, "total_tokens": 460}})
        terms = json.loads(fields["keyterms"]) or []
        if len(terms) > 50 or any(len(t) > 64 for t in terms) or fields["mode"] == "translate" and "timestamp_granularity" in fields:
            return error(400, "not allowed")
        text = said.get(audio.read_wav(wav).tobytes(), "")
        text = text.replace("రోడ్డులో", "రోలులో") if "రోట్లో" in terms else text.replace("రోట్లో", "రోడ్డులో")
        return httpx.Response(200, json={"request_id": "r", "transcript": text, "words": [
            {"text": w, "start": i / 3, "end": (i + 1) / 3} for i, w in enumerate(text.split())]})

    monkeypatch.setattr(probe, "speak", speak)
    return httpx.MockTransport(reply), asked


def test_every_stage_runs_and_the_key_is_never_written_down(sarvam, monkeypatch, tmp_path, capsys):
    pretend, asked = sarvam
    with pytest.raises(SystemExit):
        probe.main([], pretend)
    assert not asked  # without --go it only explains itself
    monkeypatch.delitem(sys.modules, "app", raising=False)
    probe.main(["--go"], pretend)
    saved = json.loads((tmp_path / "results" / "capabilities.json").read_text(encoding="utf-8"))
    found = {(c["stage"], c["question"]): c["answer"] for c in saved["checks"]}
    assert found["speech", "How many of the listed words are written right without the list?"] == "23 of 24"
    assert found["speech", "How many of the listed words are written right with the list?"] == "24 of 24"
    assert found["speech", "How many listed words are written though nobody said them, with the list?"] == "1"
    assert found["limits", "What happens with 51 words?"] == "Refused, 400: not allowed"
    assert found["limits", "What happens with a wrong key?"].startswith("Refused, 403")
    assert found["words", "Is the meaning in English, from what she said?"] == "12 of 12"
    assert found["app", "Approved"] == "రోలు (rolu)" and found["app", "Read to her: spelling"] == "రోలు"
    assert found["app", "Did the AI write her word there, though she didn't say it?"] == "Yes"
    assert found["app", "After Anu listens and says it isn't there"] == probe.CASES["te-IN"]["none of them"]
    assert saved["voice"] == "computer voices" and 0 < saved["most_with_gst"] < probe.BUDGET
    written = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(written) > 20 and not any(KEY.encode() in p.read_bytes() for p in written) and KEY not in capsys.readouterr().out


def test_the_limit_is_five_rupees_unless_someone_types_another(sarvam):
    pretend, asked = sarvam
    for typed, limit in (([], "of ₹5,"), (["--budget", "7.5"], "of ₹7.5,")):
        with pytest.raises(SystemExit) as told:
            probe.main(typed, pretend)
        assert limit in str(told.value)
    with pytest.raises(SystemExit) as told:
        probe.main(["--go", "--budget", "0.001", "speech"], pretend)
    assert "Stopped before passing" in str(told.value) and not asked  # a tenth of a paisa buys nothing


def test_the_meter_stops_before_the_limit_and_remembers_earlier_runs(tmp_path):
    sent = []
    pretend = httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200, json={"transcript": "మాట"}))
    path, wav = tmp_path / "calls.jsonl", audio.write_wav(audio.array.array("h", [0] * 16000 * 10))
    one = 10 / 60 * 0.49 * meter.GST  # ten seconds, with GST
    ai = meter.metered(KEY, meter.Meter(path, 2.5 * one, pretend))
    assert ai.listen(wav, "te-IN") == "మాట" and ai.listen(wav, "te-IN") == "మాట"
    with pytest.raises(meter.OverLimit):
        ai.listen(wav, "te-IN")
    again = meter.Meter(path, 2.5 * one, pretend)  # a new run knows what the last one spent
    assert again.spent == pytest.approx(2 * one) and again.answered == pytest.approx(2 * one / meter.GST)
    with pytest.raises(meter.OverLimit):
        meter.metered(KEY, again).listen(wav, "te-IN")
    assert len(sent) == 2 and KEY not in path.read_text(encoding="utf-8") and path.stat().st_mode & 0o077 == 0


def test_an_answer_can_be_used_again_but_only_for_the_same_request(tmp_path, monkeypatch):
    monkeypatch.setattr(meter.time, "sleep", lambda s: None)
    sent = []

    def reply(request):
        sent.append(request.url.path)
        if request.url.path == "/text-to-speech":
            return httpx.Response(200, json={"audios": [base64.b64encode(audio.tone(1)).decode()]})
        return httpx.Response(200, json={"request_id": "r", "transcript": f"మాట {len(sent)}", "words": []})

    counter = meter.Meter(tmp_path / "calls.jsonl", 5, httpx.MockTransport(reply))
    ai, wav = meter.metered(KEY, counter), audio.write_wav(audio.array.array("h", [0] * 16000))
    assert ai.listen(wav, "te-IN") == "మాట 1" and ai.listen(wav, "te-IN") == "మాట 2"  # asked again unless told otherwise
    counter.reuse, before = True, counter.spent
    assert ai.listen(wav, "te-IN") == "మాట 1" and counter.spent == before and counter.reused == 1
    assert ai.listen(wav, "hi-IN") == "మాట 3" and ai.listen(wav, "te-IN", terms=["రోలు"]) == "మాట 4"
    longer = wav + b"\0\0"  # another file, but the same sound
    counter.same_sound[run.sha(longer)] = run.sha(wav)
    assert ai.listen(longer, "te-IN") == "మాట 1"
    ai.speak("రోలు", "te-IN", "Female"), ai.speak("రోలు", "te-IN", "Female")
    assert sent[-2:] == ["/text-to-speech"] * 2  # speech is not kept, so it cannot be used again


def test_a_listed_word_with_another_ending_counts_as_inserted():
    listed = probe.CASES["te-IN"]["list"]
    assert probe.grade("మా మామయ్య రోడ్డులో", "మా మామయ్య రోలులో", listed)["inserted"] == ["రోలు"]
    assert probe.grade("మా అమ్మ రోట్లో నూరేది", "మా అమ్మ రోలులో నూరేది", listed)["inserted"] == []  # the right word, wrongly ended
    assert probe.rivals("মা উরি বাবা বলে", "মা টুংরিবাবা বলে", ["টুংরিবাবা"]) == ["উরি বাবা"]


def test_requests_that_are_repeated_or_refused_count_towards_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("sarvam.time.sleep", lambda s: None)
    busy = meter.Meter(tmp_path / "calls.jsonl", 5, httpx.MockTransport(lambda r: httpx.Response(429, json={"error": {"message": "busy"}})))
    with pytest.raises(SarvamError):
        meter.metered(KEY, busy).listen(audio.write_wav(audio.array.array("h", [0] * 16000)), "te-IN")
    assert len(busy.calls) == 4 and busy.answered == 0 and busy.spent == pytest.approx(4 * 1 / 60 * 0.49 * meter.GST)


@pytest.mark.parametrize("path, fields, seconds, rupees", [
    ("/speech-to-text", {"model": "saaras:v4"}, 2.1, 3 / 60 * 0.49),  # billed by the second
    ("/v2/dictate", {}, 4, 4 / 60 * 0.50),
    ("/text-to-speech", {"model": "bulbul:v4-flash", "text": "అ" * 100}, None, 0.2),
    ("/text-to-speech", {"model": "bulbul:v3", "text": "அ" * 100}, None, 0.3),
    ("/translate", {"input": "a" * 50}, None, 0.1)])
def test_prices_are_the_published_ones(path, fields, seconds, rupees):
    wav = seconds and audio.write_wav(audio.array.array("h", [0] * int(16000 * seconds)))
    assert meter.price(path, fields, wav)[0] == pytest.approx(rupees)


def test_a_request_with_no_known_price_is_not_sent():
    with pytest.raises(meter.OverLimit):
        meter.price("/voice-cloning", {}, None)


def test_word_times_are_compared_with_the_truth():
    samples = audio.read_wav(audio.write_wav(audio.array.array("h", [1000] * 16000 + [0] * 8000)))
    truth = [{"text": "మా", "start": 0.0}, {"text": "అమ్మ", "start": 0.5}]
    heard = [{"text": "మా", "start": 0.1, "end": 0.4}, {"text": "అమ్మ", "start": 0.8, "end": 1.0}]
    first, second = probe.timing(heard, truth, samples)
    assert (first["start"], first["end"], first["whole"]) == (0.1, -0.1, True)
    assert second["start"] == 0.3 and second["whole"] is False  # the clip would begin after the word does
    assert probe.timing(heard[:1], truth, samples) == []
