"""What an elder answered when she said it aloud: yes, no, or not clear.

Her yes is final. It makes a spelling or a meaning the family's own. So a yes only counts if there is nothing else in
what she said: every word has to be on the lists below. "అవును" (yes) counts. "ఆ మాట నేను అనలేదు" (I didn't say that word)
begins with a sound that can mean yes, and does not count. When it isn't clear, she is asked again and nothing is kept.

The answers are read by these lists and not by a model, so the same words always mean the same thing. A fluent speaker
should check them, like the lines in guide.py.
"""
import re

import lexicon

# Each list has whole answers, set apart by commas. Spaces inside them don't matter, because speech recognition splits
# and joins words freely.
YES = {
    "te-IN": """అవును, అవునండి, అవునండీ, అవునమ్మా, అవునమ్మ, అవునురా, అవునే, అవునులే, అవునవును, ఔను, ఔనండి, ఔనమ్మా,
        అదే, అదేనండి, అదేనమ్మా, అదే మాట, అదే అర్థం, ఆ మాటే, ఇదే, ఇదేనండి, ఇదేనమ్మా, ఇదే మాట, ఈ మాటే,
        సరిగ్గా అదే, సరిగ్గా ఇదే, సరైనదే, సరైనది, సరిగ్గా ఉంది, సరిగ్గానే ఉంది, సరిగానే ఉంది,
        నిజమే, నిజమేనండి, అలా అంటాం, అలాగే అంటాం, అలానే అంటాం, అలా అంటారు, అలాగే అంటారు, అలానే అంటారు, అలా కూడా అంటాం,
        అలా కూడా అంటారు, కరెక్ట్, కరెక్టు, కరెక్టే, కరెక్ట్ గా ఉంది, కరెక్టుగా ఉంది, యస్, ఎస్, యెస్""",
    "hi-IN": """हाँ, हाँ जी, जी हाँ, सही, सही है, यह सही है, ये सही है, एकदम सही, एकदम सही है, बिल्कुल सही, बिल्कुल सही है,
        बिल्कुल, बिलकुल, बिलकुल सही, बिलकुल सही है, यही, यही है, यही शब्द है, यही मतलब है, वही है, यही कहते हैं, यही बोलते हैं,
        ऐसे ही कहते हैं, ऐसे ही बोलते हैं, ऐसा ही कहते हैं, ऐसा ही बोलते हैं, ऐसे भी कहते हैं, ऐसे भी बोलते हैं, ऐसा भी कहते हैं,
        ऐसा भी बोलते हैं, करेक्ट, करेक्ट है, यस, येस""",
    "ta-IN": """ஆமா, ஆமாம், ஆம், ஆமாங்க, ஆமாம்ங்க, ஆமாம்மா, ஆமாப்பா, ஆமாம்பா, சரிதான், சரிதாங்க, சரியா இருக்கு, சரியாத்தான் இருக்கு,
        சரியா தான் இருக்கு, சரியாக இருக்கு, சரியாக இருக்கிறது, அதேதான், அதுதான், அதுதாங்க, இதுதான், இதேதான், அந்த வார்த்தைதான்,
        இந்த வார்த்தைதான், அப்படித்தான், அப்படித்தான் சொல்வோம், அப்படித்தான் சொல்லுவோம், அப்படியும் சொல்வோம், அப்படியும் சொல்லுவோம்,
        இப்படியும் சொல்வோம், இப்படியும் சொல்லுவோம், கரெக்ட், கரெக்ட்தான், கரெக்டா இருக்கு, எஸ், யெஸ்""",
    "bn-IN": """হ্যাঁ, হ্যা, হাঁ, জি হ্যাঁ, ঠিক, ঠিকই, ঠিকই আছে, এটা ঠিক, এটা ঠিক আছে, একদম ঠিক, একদম ঠিক আছে, একেবারে ঠিক,
        ঠিক বলেছ, ঠিক বলেছো, ঠিক বলেছেন, ঠিক বলেছিস, ঠিকই বলেছ, এটাই, এটাই ঠিক, সেটাই, ওটাই, এই কথাটাই, ওই কথাটাই, এভাবেই বলি,
        এরকমই বলি, এভাবেও বলি, এরকমও বলি, কারেক্ট, ইয়েস""",
    "en-IN": """yes, yeah, yep, yes it is, correct, that's right, that is right, that's correct, that is correct, it's right,
        it is right, it's correct, it is correct, exactly""",
}
NO = {
    "te-IN": """కాదు, కాదండి, కాదండీ, కాదమ్మా, కాదమ్మ, కాదురా, కాదే, లేదు, లేదండి, లేదమ్మా, తప్పు, తప్పే, తప్పుగా ఉంది, సరి కాదు,
        సరైనది కాదు, సరిగ్గా లేదు, సరిగా లేదు, అది కాదు, ఇది కాదు, అలా కాదు, ఇలా కాదు, ఆ మాట కాదు, ఈ మాట కాదు, ఆ అర్థం కాదు,
        ఈ అర్థం కాదు, అర్థం అది కాదు, అర్థం ఇది కాదు, అనరు, అనం, అనము, అలా అనరు, అలా అనం, అలా అనము, ఇలా అనరు, ఇలా అనం,
        కరెక్ట్ కాదు, కరెక్టు కాదు, రాంగ్, నో""",
    "hi-IN": """नहीं, नही, ना, नहीं जी, जी नहीं, ग़लत, ग़लत है, यह ग़लत है, ये ग़लत है, एकदम ग़लत, एकदम ग़लत है, सही नहीं,
        सही नहीं है, यह सही नहीं है, ये सही नहीं है, ठीक नहीं, ठीक नहीं है, यह नहीं, ये नहीं, यह नहीं है, ये नहीं है, वो नहीं, वह नहीं,
        ऐसा नहीं, ऐसे नहीं, ऐसा नहीं है, ऐसा नहीं कहते, ऐसे नहीं कहते, ऐसा नहीं बोलते, ऐसे नहीं बोलते, ऐसा कोई नहीं कहता,
        ऐसे कोई नहीं कहता, ऐसा कोई नहीं बोलता, ऐसे कोई नहीं बोलता, यह शब्द नहीं, यह शब्द नहीं है, ये शब्द नहीं है, यह मतलब नहीं है,
        ये मतलब नहीं है, बिल्कुल नहीं, बिलकुल नहीं, एकदम नहीं, नो""",
    "ta-IN": """இல்ல, இல்லை, இல்லே, இல்லங்க, இல்லைங்க, இல்லீங்க, இல்லம்மா, இல்லப்பா, இல்லைப்பா, இல்லைம்மா, தப்பு, தப்புதான், தப்பா இருக்கு,
        சரியில்ல, சரியில்லை, சரியா இல்ல, சரியா இல்லை, சரியாக இல்லை, அது இல்ல, அது இல்லை, இது இல்ல, இது இல்லை, கிடையாது, அது கிடையாது,
        இது கிடையாது, அப்படி இல்ல, அப்படி இல்லை, அப்படி கிடையாது, அந்த வார்த்தை இல்ல, அந்த வார்த்தை இல்லை, இந்த வார்த்தை இல்ல,
        இந்த வார்த்தை இல்லை, அப்படி சொல்ல மாட்டோம், அப்படி சொல்ல மாட்டாங்க, அப்படிச் சொல்ல மாட்டோம், இப்படி சொல்ல மாட்டோம்,
        அப்படி சொல்றதில்ல, அப்படி சொல்றதில்லை, நோ""",
    "bn-IN": """না, নাহ, না তো, নয়, এটা না, এটা নয়, ওটা না, ওটা নয়, সেটা না, সেটা নয়, তা না, তা নয়, এই কথাটা না, এই কথাটা নয়,
        ভুল, ভুল আছে, এটা ভুল, একদম ভুল, ঠিক না, ঠিক নয়, ঠিক নেই, ঠিক হয়নি, এটা ঠিক না, এটা ঠিক নয়, একদম না, একদমই না,
        একেবারেই না, মোটেই না, এরকম না, এরকম নয়, এভাবে বলি না, এরকম বলি না, এভাবে বলে না, এরকম বলে না, নো""",
    "en-IN": """no, nope, wrong, incorrect, not right, not correct, that's wrong, that is wrong, it's wrong, it is wrong,
        that's not right, that is not right, it's not right, it is not right, no it isn't, no it is not, not that, not this""",
}
# What may stand beside a yes or a no without changing it, and is neither on its own: a sound that people make while they
# listen, "okay", politeness, and what she calls the child.
BESIDE = {
    "te-IN": """ఆ, ఆఁ, ఆహ, హా, హాఁ, ఊ, ఊఁ, హూ, ఉఁ, మ్, సరే, సరేనండి, సరేనమ్మా, అలాగే, అంతే, సరిగ్గా, అంటాం, అంటాము, అంటారు, ఉంది, అండి, అమ్మా, అమ్మ,
        నాన్నా, నాన్న, బాబు, బంగారం, కన్నా, తల్లీ, తల్లి, చిన్నా, రా, ఓకే, రైట్""",
    "hi-IN": """जी, हा, हूँ, हुं, हम्म, ठीक, ठीक है, अच्छा, कहते हैं, बोलते हैं, बेटा, बेटे, बेटी, बिटिया, बच्चे, बाबू, अरे, तो, ओके, राइट""",
    "ta-IN": """ம், ம்ம், உம், ஆ, ஓ, சரி, சரிங்க, சரிம்மா, சரிப்பா, சொல்வோம், சொல்லுவோம், கண்ணா, கண்ணு, தங்கம், செல்லம், ராஜா, அம்மா, மா, பா,
        ஓகே, ரைட்""",
    "bn-IN": """হুঁ, হুম, হুম্ম, উঁ, আ, জি, ঠিক আছে, আচ্ছা, একদম, বলি, তো, গো, রে, বাবা, মা, সোনা, বাবু, দিদিভাই, দাদুভাই, ওকে, রাইট""",
    "en-IN": "ok, okay, right, hmm, hm, mm, um, uh, ah, oh, ha, dear, ma",
}
CLAUSE = re.compile(r"[.,;:!|।॥\n]+")
UNFINISHED = re.compile(r"[?？]|\.\.|…|[-–—]\s*$")  # a question, or she was still speaking


def phrases(language):
    """Every known answer by its key. Two languages may share a word only if it means the same in both."""
    known = {}
    for meaning, lists in (("", BESIDE), ("yes", YES), ("no", NO)):
        for code in ("en-IN", language):
            known |= {lexicon.key(phrase): meaning for phrase in lists[code].split(",")}
    return known


KNOWN = {language: phrases(language) for language in YES}
LONGEST = 5  # words


def meanings(words, known):
    """What a run of words says: "yes", "no", and None if there is any word in it that is not on the lists."""
    found = set()
    while words:
        size = next((n for n in range(min(len(words), LONGEST), 0, -1) if "".join(words[:n]) in known), 0)
        found.add(known["".join(words[:size])] if size else None)
        words = words[size or 1:]
    return found - {""}


def yes_or_no(text, language, asked=""):
    """What she answered: True, False, or None if that is not clear.

    asked is the word she was asked about, because people say it again: "Yes, rolu".
    A no may be followed by a reason, as in "No, we say rokali". A yes may not, because the rest could take it back.
    """
    if UNFINISHED.search(text):
        return None
    known = KNOWN[language]
    if asked and lexicon.key(asked) not in known:
        known = known | {lexicon.key(asked): ""}
    said = [meanings(lexicon.tokens(clause), known) for clause in CLAUSE.split(text)]
    said = [clause for clause in said if clause]
    if not said or any("yes" in clause for clause in said):
        return True if said and set().union(*said) == {"yes"} else None
    return False if said[0] == {"no"} else None
