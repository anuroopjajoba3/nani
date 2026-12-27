"""Whether a spoken answer is a clear yes, a clear no or neither. What each sentence means was written down first, and the
lists in answers.py have to agree with it. True approves, False turns down, and None keeps nothing and asks again."""
import itertools

import pytest

import answers
import lexicon
from answers import BESIDE, NO, YES, yes_or_no
from sarvam import Practice

YES_, NO_, UNCLEAR = True, False, None
ROLU = "రోలు"  # the word she is asked about, where one is given

SAID = {
    "te-IN": [
        # Clear yes
        ("అవును.", "yes", YES_), ("అవునండి.", "yes, politely", YES_), ("అవునమ్మా, అవును.", "yes dear, yes", YES_),
        ("ఆ, అవును.", "ah, yes", YES_), ("ఆ, సరిగ్గా అదే", "ah, exactly that", YES_), ("అదే మాట.", "that very word", YES_),
        ("ఆ మాటే.", "that very word", YES_), ("అవును, అదే.", "yes, that's it", YES_), ("సరిగ్గా ఉంది.", "it is right", YES_),
        ("సరే, అవును.", "okay, yes", YES_), ("అవును బంగారం.", "yes, darling", YES_), ("కరెక్ట్.", "correct", YES_),
        ("అవును, రోలు.", "yes, rolu", YES_), ("రోలు, అవును.", "rolu, yes", YES_),
        # Clear no
        ("కాదు.", "no", NO_), ("కాదు కాదు", "no no", NO_), ("కాదండి.", "no, politely", NO_), ("లేదు.", "no", NO_), ("తప్పు.", "wrong", NO_),
        ("అది కాదు.", "not that", NO_), ("కాదు, ఆ అర్థం కాదు.", "no, not that meaning", NO_), ("అలా అనరు.", "nobody says that", NO_),
        ("సరిగ్గా లేదు.", "it is not right", NO_), ("ఆ, కాదు.", "ah, no", NO_), ("రోలు కాదు.", "not rolu", NO_),
        ("కాదు, అది రోకలి.", "no, it's a pestle", NO_), ("కాదు, మేము రోకలి అంటాం.", "no, we say rokali", NO_),
        # A no inside a longer sentence
        ("ఆ మాట నేను అనలేదు.", "I did not say that word", UNCLEAR), ("ఆ మాట నాకు తెలియదు.", "I don't know that word", UNCLEAR),
        ("అవును అని నేను చెప్పలేదు.", "I did not say yes", UNCLEAR), ("నేను అవును అనను.", "I won't say yes", UNCLEAR),
        ("అది సరైనది అని నేను అనుకోను.", "I don't think that is right", UNCLEAR),
        # Words that only look like a yes
        ("అవునా?", "is that so?", UNCLEAR), ("అవునా", "is that so", UNCLEAR), ("ఆవు.", "a cow", UNCLEAR), ("ఆ మాటే వేరే.", "that word is another matter", UNCLEAR),
        ("ఆ, ఏమన్నావు?", "eh, what did you say?", UNCLEAR), ("ఆ? వినపడలేదు.", "eh? I didn't hear", UNCLEAR),
        ("ఆ రోజుల్లో అలా అనేవాళ్ళం.", "in those days we used to say so", UNCLEAR), ("అవును కదా", "it is, isn't it", UNCLEAR),
        ("అవును అను.", "say yes", UNCLEAR), ("నోరు.", "mouth", UNCLEAR),
        # Two languages at once
        ("Yes అమ్మా.", "yes dear", YES_), ("అవును, correct.", "yes, correct", YES_), ("ఎస్, అవును.", "yes, yes", YES_), ("Yes.", "yes", YES_),
        ("That's right.", "that's right", YES_), ("No, కాదు.", "no, no", NO_), ("నో.", "no", NO_), ("Yes, కాదు.", "yes, no", UNCLEAR),
        ("Okay.", "okay", UNCLEAR), ("అవును, but not that one.", "yes, but not that one", UNCLEAR),
        # Contradictions
        ("అవును, కాదు", "yes, no", UNCLEAR), ("కాదు, అవును.", "no, yes", UNCLEAR), ("అవును కాదు", "yes no", UNCLEAR),
        ("అవును, కానీ ఆ మాట కాదు.", "yes, but not that word", UNCLEAR), ("కాదు కాదు, అవును అవును.", "no no, yes yes", UNCLEAR),
        ("అవునంటే అవును, కాదంటే కాదు.", "yes if yes, no if no", UNCLEAR),
        # Silence, sounds, and sentences that stop halfway
        ("", "silence", UNCLEAR), (".", "silence", UNCLEAR), ("…", "silence", UNCLEAR), ("అవు", "half a yes", UNCLEAR), ("అవును...", "yes...", UNCLEAR),
        ("అవును, ఆ మాట", "yes, that word", UNCLEAR), ("ఆ.", "ah", UNCLEAR), ("ఊ.", "mm", UNCLEAR), ("సరే.", "okay", UNCLEAR), ("సరే, సరే.", "okay, okay", UNCLEAR),
        ("రోలు.", "rolu", UNCLEAR), ("మా ఇంట్లో ఉండేది", "we had one at home", UNCLEAR),
        # Other people in the room, and the grandchild
        ("అవును, నేను రేపు వస్తాను.", "yes, I'm coming tomorrow", UNCLEAR), ("అవును, ఉప్పు వెయ్యి.", "yes, put salt in", UNCLEAR),
        ("వంట అయ్యిందా?", "is the food ready?", UNCLEAR), ("టీవీ కట్టెయ్యి.", "turn off the TV", UNCLEAR),
        ("అమ్మమ్మ అవును అంది.", "Grandma said yes", UNCLEAR), ("She said yes.", "she said yes", UNCLEAR), ("Is this the word?", "", UNCLEAR),
    ],
    "hi-IN": [
        ("हाँ.", "yes", YES_), ("हां", "yes", YES_), ("हाँ बेटा", "yes, child", YES_), ("जी हाँ।", "yes, politely", YES_), ("हाँ जी, बिल्कुल सही।", "yes, quite right", YES_),
        ("सही है।", "it is right", YES_), ("हाँ, यही है।", "yes, this is it", YES_), ("बिल्कुल।", "absolutely", YES_), ("हाँ, ठीक है।", "yes, fine", YES_),
        ("हाँ, ऐसे भी बोलते हैं।", "yes, people say it like this too", YES_), ("अरे हाँ हाँ!", "oh yes yes", YES_),
        ("नहीं", "no", NO_), ("जी नहीं।", "no, politely", NO_), ("नहीं नहीं", "no no", NO_), ("ग़लत है।", "it is wrong", NO_), ("गलत", "wrong", NO_),
        ("सही नहीं है।", "it is not right", NO_), ("ठीक नहीं है।", "it is not right", NO_), ("बिल्कुल नहीं।", "not at all", NO_), ("ऐसा कोई नहीं कहता।", "nobody says that", NO_),
        ("नहीं, हम मूसल कहते हैं।", "no, we say pestle", NO_), ("नहीं बेटा, यह नहीं।", "no child, not this", NO_),
        ("मैंने हाँ नहीं कहा।", "I did not say yes", UNCLEAR), ("यह शब्द मुझे नहीं पता।", "I don't know this word", UNCLEAR), ("मुझे नहीं लगता कि यह सही है।", "I don't think this is right", UNCLEAR),
        ("हाँ, पर यह वह शब्द नहीं है।", "yes, but this isn't that word", UNCLEAR),
        ("हाँ? सुनाई नहीं दिया।", "eh? I couldn't hear", UNCLEAR), ("जी? क्या बोला?", "sorry? what did you say?", UNCLEAR), ("क्या सही है?", "what is right?", UNCLEAR),
        ("क्या सही है", "what is right", UNCLEAR), ("यही है क्या", "is this it", UNCLEAR), ("सही सलामत पहुँच गए।", "we arrived safely", UNCLEAR), ("हाँफ गई।", "I'm out of breath", UNCLEAR),
        ("हाँ बोलो।", "yes, go on", UNCLEAR), ("है ना", "isn't it", UNCLEAR),
        ("Yes बेटा.", "yes, child", YES_), ("हाँ, correct.", "yes, correct", YES_), ("No, नहीं.", "no, no", NO_), ("Yes, नहीं.", "yes, no", UNCLEAR), ("यस।", "yes", YES_),
        ("हाँ, नहीं।", "yes, no", UNCLEAR), ("नहीं, सही है।", "no, it is right", UNCLEAR), ("हाँ ना", "yes, no", UNCLEAR), ("नहीं... हाँ।", "no... yes", UNCLEAR),
        ("", "silence", UNCLEAR), ("हाँ…", "yes…", UNCLEAR), ("जी।", "yes, or pardon", UNCLEAR), ("हूँ।", "mm", UNCLEAR), ("ठीक है।", "okay", UNCLEAR), ("अच्छा।", "I see", UNCLEAR), ("हाँ, यह", "yes, this", UNCLEAR),
        ("हाँ, कल आएंगे।", "yes, we're coming tomorrow", UNCLEAR), ("दूध आ गया क्या?", "has the milk come?", UNCLEAR), ("नानी ने हाँ कहा।", "Nani said yes", UNCLEAR),
    ],
    "ta-IN": [
        ("ஆமாம்", "yes", YES_), ("ஆமா.", "yes", YES_), ("ஆமாங்க.", "yes, politely", YES_), ("ஆமாம், சரிதான்.", "yes, that's right", YES_), ("ம், ஆமாம்.", "mm, yes", YES_),
        ("சரியா இருக்கு.", "it is right", YES_), ("அதுதான்.", "that's it", YES_), ("அது தான்.", "that's it", YES_), ("ஆமா கண்ணா.", "yes, dear", YES_), ("சரி, ஆமாம்.", "okay, yes", YES_),
        ("கரெக்ட்.", "correct", YES_), ("ஆமா, இப்படியும் சொல்வோம்.", "yes, we say this too", YES_),
        ("இல்லை", "no", NO_), ("இல்ல இல்ல.", "no no", NO_), ("இல்லைங்க.", "no, politely", NO_), ("தப்பு.", "wrong", NO_), ("சரியில்லை.", "it is not right", NO_), ("சரி இல்லை.", "it is not right", NO_),
        ("அது இல்ல.", "not that", NO_), ("அப்படி சொல்ல மாட்டாங்க.", "nobody says that", NO_), ("இல்லை, அது உலக்கை.", "no, that is a pestle", NO_), ("இல்லம்மா, அந்த வார்த்தை இல்ல.", "no dear, not that word", NO_),
        ("நான் அந்த வார்த்தையை சொல்லவே இல்லை.", "I never said that word", UNCLEAR), ("எனக்கு அந்த வார்த்தை தெரியாது.", "I don't know that word", UNCLEAR), ("ஆமான்னு நான் சொல்லல.", "I did not say yes", UNCLEAR),
        ("சரின்னு எனக்குத் தோணலை.", "I don't feel it is right", UNCLEAR),
        ("சரியா கேக்கல.", "I couldn't hear well", UNCLEAR), ("ஆமாவா?", "is that so?", UNCLEAR), ("ஆமை.", "a tortoise", UNCLEAR), ("சரியா?", "is it right?", UNCLEAR), ("சரியா", "is it right", UNCLEAR),
        ("சரித்திரம்.", "history", UNCLEAR), ("ஆமா, என்ன சொன்ன?", "yes, what did you say?", UNCLEAR), ("அதுதான் எனக்கும் புரியல.", "that is what I don't understand either", UNCLEAR),
        ("Yes கண்ணா.", "yes, dear", YES_), ("ஆமா, correct.", "yes, correct", YES_), ("No, இல்லை.", "no, no", NO_), ("Yes, இல்லை.", "yes, no", UNCLEAR), ("எஸ்.", "yes", YES_),
        ("ஆமா, இல்ல.", "yes, no", UNCLEAR), ("இல்ல, சரிதான்.", "no, it's right", UNCLEAR), ("ஆமா ஆனா அது இல்ல.", "yes but not that", UNCLEAR),
        ("", "silence", UNCLEAR), ("ம்.", "mm", UNCLEAR), ("சரி.", "okay", UNCLEAR), ("ஆமா...", "yes...", UNCLEAR), ("ஆ", "ah", UNCLEAR), ("ஆமா, அந்த", "yes, that", UNCLEAR),
        ("ஆமா, நாளைக்கு வரேன்.", "yes, I'll come tomorrow", UNCLEAR), ("சாப்பாடு ரெடியா?", "is the food ready?", UNCLEAR), ("பாட்டி ஆமான்னு சொன்னாங்க.", "Grandma said yes", UNCLEAR),
    ],
    "bn-IN": [
        ("হ্যাঁ, ঠিক", "yes, right", YES_), ("হ্যাঁ।", "yes", YES_), ("হ্যাঁ হ্যাঁ।", "yes yes", YES_), ("হ্যাঁ, ঠিক আছে।", "yes, it's fine", YES_), ("একদম ঠিক।", "quite right", YES_), ("এটাই।", "this is it", YES_),
        ("হ্যাঁ গো, ঠিকই।", "yes dear, quite right", YES_), ("ঠিক বলেছ।", "you've said it right", YES_), ("হুঁ, হ্যাঁ।", "mm, yes", YES_), ("হ্যাঁ, এভাবেও বলি।", "yes, we say it like this too", YES_),
        ("না", "no", NO_), ("না না।", "no no", NO_), ("না গো।", "no dear", NO_), ("ভুল।", "wrong", NO_), ("ঠিক না।", "not right", NO_), ("ঠিক নেই।", "it is not right", NO_), ("একদম না।", "not at all", NO_), ("এটা নয়।", "not this", NO_),
        ("না, ওটা নোড়া।", "no, that is a pestle", NO_), ("না, এভাবে বলি না।", "no, we don't say it like this", NO_),
        ("আমি হ্যাঁ বলিনি।", "I did not say yes", UNCLEAR), ("কথাটা আমি জানি না।", "I don't know that word", UNCLEAR), ("আমার ঠিক মনে নেই।", "I don't quite remember", UNCLEAR), ("ঠিক বলে মনে হচ্ছে না।", "it doesn't seem right", UNCLEAR),
        ("ঠিক বুঝলাম না।", "I didn't quite understand", UNCLEAR), ("ঠিকানা।", "address", UNCLEAR), ("হ্যাঁ?", "eh?", UNCLEAR), ("ঠিক কি?", "is it right?", UNCLEAR), ("ঠিক কোনটা", "which one exactly", UNCLEAR),
        ("হ্যাঁ বলো।", "yes, go on", UNCLEAR), ("নাচ।", "dance", UNCLEAR),
        ("Yes সোনা.", "yes, dear", YES_), ("হ্যাঁ, correct.", "yes, correct", YES_), ("No, না.", "no, no", NO_), ("Yes, না.", "yes, no", UNCLEAR), ("ইয়েস।", "yes", YES_),
        ("হ্যাঁ, না।", "yes, no", UNCLEAR), ("না, ঠিকই আছে।", "no, it's right", UNCLEAR), ("হ্যাঁ, কিন্তু ওটা না।", "yes, but not that", UNCLEAR),
        ("", "silence", UNCLEAR), ("হুঁ।", "mm", UNCLEAR), ("ঠিক আছে।", "okay", UNCLEAR), ("আচ্ছা।", "I see", UNCLEAR), ("হ্যাঁ…", "yes…", UNCLEAR), ("একদম", "quite", UNCLEAR),
        ("হ্যাঁ, কাল আসব।", "yes, I'll come tomorrow", UNCLEAR), ("ভাত হয়েছে?", "is the rice ready?", UNCLEAR), ("দিদা হ্যাঁ বলেছে।", "Grandma said yes", UNCLEAR),
    ],
}


@pytest.mark.parametrize("language, text, means, expected", [(code, *case) for code, cases in SAID.items() for case in cases])
def test_an_answer_means_what_it_means(language, text, means, expected):
    assert yes_or_no(text, language, asked=ROLU if language == "te-IN" else "") is expected, means


LISTS = [(language, code) for language in SAID for code in (language, "en-IN")]


def whole(lists, code):
    return [" ".join(phrase.split()) for phrase in lists[code].split(",")]


@pytest.mark.parametrize("language, code", LISTS)
def test_every_answer_on_the_lists_counts_alone_but_not_as_a_question_or_beside_its_opposite(language, code):
    for yes in whole(YES, code):
        assert yes_or_no(yes + ".", language) is True, yes
        for spoiled in (yes + "?", yes + "…", yes + "..."):
            assert yes_or_no(spoiled, language) is None, spoiled
    for no in whole(NO, code):
        assert yes_or_no(no + ".", language) is False, no
        assert yes_or_no(no + "?", language) is None, no
    for yes, no in itertools.product(whole(YES, code), whole(NO, code)):
        for both in (f"{yes}. {no}.", f"{no}. {yes}."):
            assert yes_or_no(both, language) is None, both
    for beside in whole(BESIDE, code):
        assert yes_or_no(beside, language) is None, beside


@pytest.mark.parametrize("language", SAID)
def test_a_yes_never_counts_inside_a_longer_sentence(language):
    """Whatever else she says could take it back, and no list can know that."""
    rest = [*Practice.STORY[language], *Practice.STORY["en-IN"], "xyz"]
    for yes, more in itertools.product([*whole(YES, language), *whole(YES, "en-IN")], rest):
        for text in (f"{yes} {more}", f"{more} {yes}", f"{yes}, {more}", f"{more}. {yes}."):
            assert yes_or_no(text, language) is None, text


def test_no_answer_is_on_two_lists():
    for language in SAID:
        keys = [{lexicon.key(p) for code in {language, "en-IN"} for p in whole(lists, code)} for lists in (YES, NO, BESIDE)]
        assert not (keys[0] & keys[1] or keys[0] & keys[2] or keys[1] & keys[2]), language
        assert max(len(lexicon.tokens(p)) for lists in (YES, NO, BESIDE) for p in whole(lists, language)) <= answers.LONGEST


def test_a_word_that_is_itself_a_yes_does_not_turn_into_nothing():
    assert yes_or_no("అవును", "te-IN", asked="అవును") is True and yes_or_no("కాదు", "te-IN", asked="కాదు") is False
