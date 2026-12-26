"""The chat model may suggest, but nothing it makes up can reach the family. Uses canned answers, never Sarvam."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import letters  # noqa: E402
import sarvam  # noqa: E402
from sarvam import Sarvam, SarvamError  # noqa: E402

FAMILY = {"language": "te-IN", "voice": "Male", "elder_gender": "Female", "elder_name": "Nani"}
SAID = [{"native": "రోలు అంటే రాయి.", "english": "Rolu is a stone. My aunt ground chutney in it."},
        {"native": "మా ఊళ్ళో ఉండేది.", "english": "We had one in our village."}]


def answering(reply):
    ai = Sarvam("test")
    ai._json = ai._chat = lambda *a, **_: reply(*a) if callable(reply) else reply
    ai.plain_translate = lambda text, family: "సాదా అనువాదం"
    return ai


def test_suggested_spellings_are_cleaned_and_kept_few():
    ai = answering({"words": ["రోలు.", "rolu", "రొలు"], "sentence": "మా అమ్మ రోట్లో, దంచేది"})
    assert ai.spellings("రోజుల్లో", "మా అమ్మ రోజుల్లో దంచేది", SAID, "te-IN") == {"words": ["రోలు"], "form": "రోట్లో"}
    assert answering({"words": [], "sentence": ""}).spellings("రోలు", "", SAID, "te-IN") == {"words": [], "form": None}


@pytest.mark.parametrize("word, line, corrected, form", [
    ("రోట్లో", "మా అమ్మ రోట్లో నూరేది.", "మా అమ్మ రోట్లో నూరేది.", "రోట్లో"),  # it was heard right after all
    ("যাতা আজি", "ঠাকুমা যাতা আজি ডাল ভাঙতেন।", "ঠাকুমা জাঁতায় ডাল ভাঙতেন।", "জাঁতায়"),  # one word heard as two
    ("సారి", "ఒక సారి రోడ్డు", "ఇంకో సారి రోలు", "సారి"),
    ("రోడ్డు", "ఒక సారి వచ్చాం", "ఒక సారి రోలు", "")])  # a word that isn't in the line has no form there
def test_the_form_is_what_stands_in_its_place(word, line, corrected, form):
    assert sarvam.in_place_of(word, line, corrected) == form


def test_the_meaning_is_always_in_english_and_never_names_the_word():
    """All three really came back from the chat model."""
    replies = iter([{"explained": True, "meaning": "জাঁতা হল দুটো গোল পাথর।"}, {"explained": True, "meaning": "Two round stones."}])
    assert answering(lambda *a: next(replies)).explain("জাঁতা", "", SAID) == "Two round stones."
    stubborn = answering({"explained": True, "meaning": "রোলు হল পাথর।"}).explain("రోలు", "", SAID)
    assert stubborn == "Rolu is a stone. My aunt ground chutney in it. We had one in our village."[:400].replace("Rolu is a", "A")
    assert answering({"explained": True, "meaning": "A rolu is a big stone with a hollow."}).explain("రోలు", "", SAID) == "A big stone with a hollow."
    assert answering({"explained": True, "meaning": "The stone is old."}).explain("రోలు", "", SAID) == "The stone is old."
    assert answering({"explained": False, "meaning": "A guess"}).explain("రోలు", "", SAID) is None


def test_an_answer_of_nothing_but_blank_space_is_asked_for_again():
    """2 of 56 answers were a thousand tokens of blank space. Then the meaning went to a model that costs 80 times more."""
    def model(*answers):
        ai, left = Sarvam("test"), list(answers)
        ai._call = lambda fn, **asked: SimpleNamespace(choices=[SimpleNamespace(finish_reason=left[0][0], message=SimpleNamespace(content=left.pop(0)[1]))])
        return ai
    good, blank = ("stop", json.dumps({"explained": True, "meaning": "A stone."})), ("length", "{" + " " * 900)
    assert model(blank, good).explain("రోలు", "", SAID) == "A stone."
    with pytest.raises(ValueError):
        model(blank, blank).explain("రోలు", "", SAID)


def test_a_question_does_not_start_by_calling_her_you():
    reply = {"line": 0, "quote": "My aunt ground chutney", "question": "You, did your aunt sing while she ground it?"}
    assert answering(reply).question("రోలు", "A stone bowl", SAID)["english"] == "Did your aunt sing while she ground it?"


@pytest.mark.parametrize("word, language, sarvam_says, shown", [
    ("முறம்", "ta-IN", "Method", "muram"), ("రోలు", "te-IN", "Rolu", "Rolu"), ("सिलबट्टा", "hi-IN", "Silabatta", "Silabatta"),
    ("জাঁতা", "bn-IN", "Janta", "Janta")])
def test_a_word_in_english_letters_must_sound_like_the_word(word, language, sarvam_says, shown):
    """These four are what Sarvam really answered."""
    ai = Sarvam("test")
    ai._call = lambda fn, **asked: SimpleNamespace(transliterated_text=sarvam_says)
    assert ai.roman(word, language) == shown


@pytest.mark.parametrize("word, spelled", [
    ("గంగాళం", "gangalam"), ("విసనకర్ర", "visanakarra"), ("लुटपुटिया", "lutaputiya"), ("घड़ा", "ghara"), ("அம்மிக்கல்", "ammikkal"),
    ("ঢেঁকি", "dhenki"), ("রং", "rang"), ("కొంప", "kompa")])
def test_the_rule_reads_all_four_scripts(word, spelled):
    assert letters.by_rule(word) == spelled


@pytest.mark.parametrize("reply, kept", [
    ({"line": 0, "quote": "My aunt ground chutney", "question": "Which aunt was that?"}, True),
    ({"line": 0, "quote": "“My uncle”", "question": "Which uncle was that?"}, False),  # not what she said
    ({"line": 1, "quote": "My aunt", "question": "Which aunt?"}, False),  # not in that line
    ({"line": 9, "quote": "My aunt", "question": "Which aunt?"}, False),
    ({"line": 0, "quote": "", "question": "What else?"}, False)])
def test_a_call_question_must_quote_her(reply, kept):
    asked = answering(reply).question("రోలు", "A stone bowl", SAID)
    assert (asked == {"english": "Which aunt was that?", "quote": "My aunt ground chutney", "line": 0}) if kept else asked is None


def test_the_meaning_is_read_back_in_her_script_or_translated_plainly():
    assert answering("దంచడానికి వాడే రాయి.").read_back("A stone for pounding", FAMILY) == "దంచడానికి వాడే రాయి."
    assert answering("A stone రాయి").read_back("A stone for pounding", FAMILY) == "సాదా అనువాదం"

    def broken(*a):
        raise SarvamError("busy", 429)
    assert answering(broken).read_back("A stone for pounding", FAMILY) == "సాదా అనువాదం"


def test_she_hears_exactly_what_the_grandchild_reads():
    """With her own sentences in the request, Sarvam said those again. The entry had her mother in it, she had said her
    aunt, and her aunt is what she would have heard and said yes to."""
    sent = []
    answering(lambda system, user: sent.append(user) or "పెద్ద రాయి.").read_back("A big stone. Her mother brought it.", FAMILY)
    assert sent == ["A big stone. Her mother brought it."]


def test_a_blank_setting_does_not_hide_the_one_a_folder_up(monkeypatch, tmp_path):
    here = tmp_path / "nani"
    here.mkdir()
    (here / ".env").write_text("# a comment\nNANI_TEST_KEY=\nNANI_TEST_LIMIT='7'\n")
    (tmp_path / ".env").write_text("NANI_TEST_KEY=from-above\nNANI_TEST_LIMIT=9\n")
    monkeypatch.setattr(sarvam, "ROOT", here)
    for name in ("NANI_TEST_KEY", "NANI_TEST_LIMIT"):
        monkeypatch.delenv(name, raising=False)
    try:
        sarvam.load_env()
        assert (os.environ["NANI_TEST_KEY"], os.environ["NANI_TEST_LIMIT"]) == ("from-above", "7")
    finally:
        os.environ.pop("NANI_TEST_KEY", None), os.environ.pop("NANI_TEST_LIMIT", None)
