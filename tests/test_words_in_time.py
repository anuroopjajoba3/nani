"""Matching Sarvam's word times to the caption lines, and cutting her voice out of a recording."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import audio  # noqa: E402
from test_app import speech  # noqa: E402


def timed(text, start=0.5, step=0.5):
    return [{"text": w, "start": start + i * step, "end": start + (i + 1) * step} for i, w in enumerate(text.split())]


def test_each_line_gets_its_own_words_and_real_times():
    text = "अम्मा ओखली में कूटती थीं। हम देखते थे।"
    lines = audio.time_words(audio.caption_lines(30, 40, text, "She pounded it. We watched."), timed(text), 30)
    assert [[w["text"] for w in line["words"]] for line in lines] == [["अम्मा", "ओखली", "में", "कूटती", "थीं।"], ["हम", "देखते", "थे।"]]
    assert lines[0]["words"][1] == {"text": "ओखली", "start": 31.0, "end": 31.5}
    assert lines[0]["start"] == 30.4 and lines[0]["end"] == lines[1]["start"] == 32.9 and lines[1]["end"] == 40


def test_punctuation_missing_from_the_word_list_does_not_matter():
    lines = audio.time_words(audio.caption_lines(0, 5, "एक दो। तीन!", "One two. Three!"), timed("एक दो तीन"))
    assert [w["start"] for line in lines for w in line["words"]] == [0.5, 1.0, 1.5]


def test_words_without_times_still_show_and_the_estimate_stays():
    for words in ([], timed("something else entirely"), [{"text": "एक", "start": None, "end": None}, {"text": "दो।", "start": None, "end": None}]):
        line = audio.time_words(audio.caption_lines(2, 9, "एक दो।", "One two."), words, 2)[0]
        assert [w["text"] for w in line["words"]] == ["एक", "दो।"] and line["words"][0]["start"] is None
        assert (line["start"], line["end"]) == (2, 9)


def test_a_clip_has_air_on_both_sides_and_never_runs_past_the_recording():
    samples = speech(5)
    assert len(audio.read_wav(audio.cut(samples, 2, 2.5))) == int(0.9 * 16000)
    assert len(audio.read_wav(audio.cut(samples, 0, 0.6))) == int(0.8 * 16000)
    assert len(audio.read_wav(audio.cut(samples, 4.5, 9))) == int(0.7 * 16000)
