"""The chat model may suggest, but nothing it makes up can reach the family. Uses canned answers, never Sarvam."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import sarvam  # noqa: E402
from sarvam import Sarvam, SarvamError  # noqa: E402

FAMILY = {"language": "te-IN", "voice": "Male", "elder_gender": "Female", "elder_name": "Nani"}
SAID = [{"native": "రోలు అంటే రాయి.", "english": "Rolu is a stone. My aunt ground chutney in it."},
        {"native": "మా ఊళ్ళో ఉండేది.", "english": "We had one in our village."}]


def answering(reply):
    ai = Sarvam("test")
    ai._json = lambda *a: reply(*a) if callable(reply) else reply
    ai.plain_translate = lambda text, family: "సాదా అనువాదం"
    return ai


def test_suggested_spellings_are_cleaned_and_kept_few():
    ai = answering({"words": ["రోలు.", "rolu", "రొలు"], "form": "రోట్లో,"})
    assert ai.spellings("రోజు", "రోజుల్లో దంచేది", SAID, "te-IN") == {"words": ["రోలు"], "form": "రోట్లో"}
    assert answering({"words": [], "form": ""}).spellings("రోలు", "", SAID, "te-IN") == {"words": [], "form": None}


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
    assert answering({"meaning": "దంచడానికి వాడే రాయి."}).read_back("A stone for pounding", FAMILY) == "దంచడానికి వాడే రాయి."
    assert answering({"meaning": "A stone రాయి"}).read_back("A stone for pounding", FAMILY) == "సాదా అనువాదం"

    def broken(*a):
        raise SarvamError("busy", 429)
    assert answering(broken).read_back("A stone for pounding", FAMILY) == "సాదా అనువాదం"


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
