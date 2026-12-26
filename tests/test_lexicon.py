"""The rules for spelling, matching, choosing the list and reading the evidence. No server, no Sarvam."""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import lexicon  # noqa: E402


def word(id, *spellings, known=0):
    return {"id": id, "spellings": list(spellings), "known": known}


@pytest.mark.parametrize("a, b", [
    ("పెళ్ళి", "పెళ్లి"), ("हिन्दी", "हिंदी"), ("गाँव", "गांव"), ("सन्दूक", "संदूक"), ("मेज़", "मेज"),
    ("రోలు", "రోలు."), ("బండి\u200cలో", "బండిలో"), ("Rolu", "rolu"), ("ఎడ్ల బండి", "ఎడ్లబండి")])
def test_spellings_of_one_word_are_one_word(a, b):
    assert lexicon.key(a) == lexicon.key(b)


@pytest.mark.parametrize("a, b", [
    ("రోలు", "రోజు"), ("रोटी", "रोती"), ("ড়", "র"), ("উনুন", "উনান"), ("உரல்", "உரை"), ("अन्न", "अंन")])
def test_different_words_stay_different(a, b):
    assert lexicon.key(a) != lexicon.key(b)


def test_a_word_is_found_however_it_is_spaced_or_ended():
    assert lexicon.find("రోలు", "అమ్మ రోలులో దంచేది.".split()) == (1, 2)
    assert lexicon.find("ఎడ్లబండి", "పెళ్ళివారు ఎడ్ల బండిలో వచ్చారు.".split()) == (1, 3)
    assert lexicon.find("மாட்டு வண்டி", "அவர் மாட்டுவண்டியில் வந்தார்".split()) == (1, 2)
    assert lexicon.find("రోలు", "నిన్న రోజు వాన పడింది".split()) is None
    assert lexicon.find("రోలు", "అమ్మ రోలులో దంచేది.".split(), endings=False) is None
    assert lexicon.find("", ["రోలు"]) is None and lexicon.find("రోలు", []) is None and lexicon.find("ఊ", ["ఊరు"]) is None


def test_the_list_never_breaks_sarvams_limits_or_repeats_a_word():
    words = [word(i, f"మాట{i}", f"మాటలో{i}") for i in range(1, 40)] + [word(99, "అ" * 65, "పెళ్ళి"), word(98, "పెళ్లి", " ")]
    terms = lexicon.choose_terms(words)
    assert len(terms) == 50 and all(0 < len(t) <= 64 for t in terms)
    assert len({lexicon.key(t) for t in terms}) == 50 and sum("పెళ్" in t for t in terms) == 1
    assert all(f"మాట{i}" in terms for i in range(1, 40))  # every word before anyone's second form
    assert lexicon.choose_terms([]) == []


def test_the_same_words_always_give_the_same_list():
    words = [word(i, f"మాట{i}", f"మాటలో{i}", known=i % 3) for i in range(1, 60)]
    first = lexicon.choose_terms(words)
    for seed in range(5):
        random.Random(seed).shuffle(words)
        assert lexicon.choose_terms(words) == first


def test_a_word_the_ai_knows_gives_up_its_place():
    assert lexicon.choose_terms([word(1, "రోలు", known=3), word(2, "చాట", known=2), word(3, "ఉట్టి")]) == ["ఉట్టి", "చాట"]
    assert lexicon.known(["plain", "plain", "waiting", "plain"]) == 3
    assert lexicon.known(["plain", "plain", "missed", "plain"]) == 1  # and takes it back after a miss


@pytest.mark.parametrize("plain, taught, said, result", [
    (1, 1, True, "plain"), (0, 1, True, "taught"), (0, 0, True, "missed"), (1, 0, True, "regressed"),
    (0, 1, False, "inserted"), (1, 1, False, "inserted"), (0, 0, False, "absent"),
    (1, None, True, "plain"), (0, None, True, "missed"), (1, 1, None, "waiting"), (0, 1, None, "waiting")])
def test_what_one_recording_shows(plain, taught, said, result):
    assert lexicon.outcome(plain, taught, said) == result


def test_the_ai_has_no_state_until_a_person_has_checked_something():
    assert lexicon.ai_state([]) == lexicon.ai_state(["waiting", "absent"]) == "none"
    assert lexicon.ai_state(["missed", "taught", "waiting"]) == "taught"
    assert lexicon.ai_state(["plain", "inserted"]) == "inserted"


def test_the_grandchilds_state_follows_their_tries():
    unsent, sent = {"sent_at": None, "verdict": None}, {"sent_at": "now", "verdict": None}
    again, yes = {"sent_at": "now", "verdict": "again"}, {"sent_at": "now", "verdict": "yes"}
    for tries, state in (([], "none"), ([unsent], "practiced"), ([unsent, sent], "waiting"), ([sent, unsent], "waiting"),
                         ([again], "again"), ([again, unsent], "practiced"), ([again, sent], "waiting"),
                         ([again, yes], "approved"), ([yes, unsent], "approved")):
        assert lexicon.grandchild_state(tries) == state


def test_what_was_heard_without_the_list_is_kept_beside_each_change():
    words = lambda text: [{"text": w, "start": float(i), "end": i + 1.0} for i, w in enumerate(text.split())]
    changed = lambda taught, plain: [(w["text"], w["alone"]) for w in lexicon.beside(words(taught), words(plain)) if "alone" in w]
    assert changed("মা জাঁতা ঘোরাত", "মা যাতা ঘোরাত") == [("জাঁতা", "যাতা")]
    assert changed("সবাই টুংরিবাবা বলে", "সবাই উরি বাবা বলে") == [("টুংরিবাবা", "উরি বাবা")]
    assert changed("ఒక మాట వండి ఉంది", "ఒక బండి ఉంది") == [("మాట", "బండి"), ("వండి", "")]
    assert changed("ఒక రోలు ఉంది", "ఒక ఉంది") == [("రోలు", "")] and changed("ఒక పెళ్లి.", "ఒక పెళ్ళి") == []


def test_only_the_word_she_did_not_say_goes_back():
    words = lexicon.beside([{"text": t, "start": float(i), "end": i + 1.0} for i, t in enumerate("రోలు పక్కన రోకలి".split())],
                           [{"text": t} for t in "రోడ్డు పక్కన రోజు".split()])
    line = {"native": "రోలు పక్కన రోకలి", "words": words}
    assert lexicon.settled([line], [(2.0, 3.0)])[0]["native"] == "రోలు పక్కన రోజు"
    gone = {"native": "ఒక రోలు ఉంది", "words": [{"text": "ఒక", "start": 0.0, "end": 1.0}, {"text": "రోలు", "start": 1.0, "end": 2.0, "alone": ""}]}
    assert lexicon.settled([gone], [(1.0, 2.0)])[0]["native"] == "ఒక" and len(gone["words"]) == 2  # the others keep their places
    assert lexicon.settled([{"native": "పాత కథ"}], [(0, 1)]) == [{"native": "పాత కథ"}]
