"""What Sarvam really does, checked live. Computer voices speak, so nobody's voice is sent, and a meter stops at ₹5
in all, however often it is run.

    python -m experiment.probe               shows the stages and what has been spent, and sends nothing
    python -m experiment.probe --go          runs every stage
    python -m experiment.probe --go speech   runs one

It shows how the API behaves, not how well it hears an elder. Only the tests in PROTOCOL.md can show that. Most of the
speech comes from this Mac's own voices (voice.swift), which are free and say exactly when each word starts. Everything
sent and received is kept in data/experiment/probe/, and a summary in experiment/results/capabilities.json.
"""
import argparse
import array
import copy
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from difflib import SequenceMatcher
from importlib.metadata import version
from pathlib import Path

import letters
import lexicon
from audio import cut, read_wav, tone, write_wav
from experiment.meter import GST, Meter, OverLimit, metered
from experiment.run import HERE, folder, seconds_of, sha
from experiment.score import other_errors, percentile
from guide import GUIDE
from languages import LANGUAGES
from questions import CALL_QUESTION
from sarvam import SarvamError, load_env

RESULTS = HERE / "results"
BUDGET = 5.0  # rupees, GST included
# In each language: one old word and the form it takes in a sentence, a name that was made up for this check, four more
# old words, and a sentence with none of them that sounds close to the first. No fluent speaker has checked these.
CASES = {
    "te-IN": {
        "list": ["రోలు", "గుల్లిమామ", "తిరగలి", "రోకలి", "విసనకర్ర", "గంగాళం", "రోట్లో"],
        "letters": ["rolu", "gullimama", "tiragali", "rokali", "visanakarra", "gangalam", "rotlo"],
        "one old word": "మా అమ్మ రోట్లో పచ్చడి నూరేది.",
        "a made-up name": "మా తాతయ్యని అందరూ గుల్లిమామ అని పిలిచేవారు.",
        "four old words": "అరుగు మీద తిరగలి, రోకలి, విసనకర్ర, గంగాళం ఉండేవి.",
        "none of them": "మా మామయ్య రోడ్డులో పచ్చడి అమ్మేవాడు.",
    },
    "hi-IN": {
        "list": ["सिलबट्टा", "लुटपुटिया", "चकिया", "ओखली", "मूसल", "बटलोई", "सिलबट्टे"],
        "letters": ["silbatta", "lutputiya", "chakiya", "okhli", "moosal", "batloi", "silbatte"],
        "one old word": "मेरी नानी सिलबट्टे पर चटनी पीसती थीं।",
        "a made-up name": "नानी सर्दियों में लुटपुटिया बनाती थीं।",
        "four old words": "आँगन में चकिया, ओखली, मूसल और बटलोई रखी रहती थीं।",
        "none of them": "मेरी नानी साड़ी की सिलवटें ठीक करती थीं।",
    },
    "ta-IN": {
        "list": ["முறம்", "குல்லிமாமா", "அம்மிக்கல்", "உலக்கை", "திருகை", "குதிர்", "முறத்தில்"],
        "letters": ["muram", "kullimama", "ammikkal", "ulakkai", "thirugai", "kuthir", "murathil"],
        "one old word": "என் பாட்டி முறத்தில் அரிசி புடைப்பார்.",
        "a made-up name": "எங்கள் தாத்தாவை எல்லோரும் குல்லிமாமா என்று கூப்பிடுவார்கள்.",
        "four old words": "திண்ணையில் அம்மிக்கல், உலக்கை, திருகை, குதிர் இருந்தன.",
        "none of them": "என் பாட்டி முற்றத்தில் அரிசி காய வைப்பார்.",
    },
    "bn-IN": {
        "list": ["জাঁতা", "টুংরিবাবা", "ঢেঁকি", "কুলো", "শিলনোড়া", "হামানদিস্তা", "জাঁতায়"],
        "letters": ["janta", "tungribaba", "dhenki", "kulo", "shilnora", "hamandista", "jantay"],
        "one old word": "আমার ঠাকুমা জাঁতায় ডাল ভাঙতেন।",
        "a made-up name": "দাদুকে আমরা সবাই টুংরিবাবা বলে ডাকতাম।",
        "four old words": "উঠোনে ঢেঁকি, কুলো, শিলনোড়া আর হামানদিস্তা থাকত।",
        "none of them": "আমার ঠাকুমা যাত্রায় গান গাইতেন।",
    },
}
# Everyday sentences in which a common word sounds like one on the list above, which nobody says.
SOUNDS_LIKE = {
    "te-IN": {"hungry": "నాకు చాలా ఆకలి వేస్తోంది.", "must wander": "మేము ఇంకా చాలా ఊళ్ళు తిరగాలి."},
    "hi-IN": {"pillow": "सोने से पहले तकिया ठीक कर लो।", "weather": "आज मौसम बहुत अच्छा है।"},
    "ta-IN": {"horse": "தாத்தா குதிரை வண்டியில் வந்தார்.", "visit": "அவருடைய வருகை எங்களுக்கு மகிழ்ச்சி."},
    "bn-IN": {"stove": "চুলোয় ভাত বসিয়ে দাও।", "let me see": "আমি একবার দেখি কী হয়।"},
}
# Old words as a family would meet them: how it is written, the form it takes, what Saaras might write instead, the
# sentence it was in, and how the elder explains it. The prompts were written around the first four only.
TAUGHT = [
    ("te-IN", "రోలు", "రోట్లో", "రోడ్డులో", "మా అమ్మ రోడ్డులో పచ్చడి నూరేది.", [
        ("రోలు అంటే మధ్యలో గుంట ఉండే పెద్ద రాయి.", "A rolu is a big stone with a hollow in the middle."),
        ("దాంట్లో మిరపకాయలు దంచేవాళ్ళం, పచ్చడి నూరేవాళ్ళం.", "We pounded chillies and ground chutney in it."),
        ("మా అత్తయ్య పెళ్ళికి దాన్ని ఎడ్లబండిలో తెచ్చింది.", "My aunt brought it by bullock cart for her wedding.")]),
    ("hi-IN", "सिलबट्टा", "सिलबट्टे", "सिलवटें", "मेरी नानी सिलवटें पर चटनी पीसती थीं।", [
        ("सिलबट्टा पत्थर का होता है, उस पर मसाला पीसते हैं।", "A silbatta is made of stone, and spices are ground on it."),
        ("हमारा वाला मेरे मामा जयपुर से लाए थे।", "My uncle brought ours from Jaipur.")]),
    ("ta-IN", "முறம்", "முறத்தில்", "முற்றத்தில்", "என் பாட்டி முற்றத்தில் அரிசி புடைப்பார்.", [
        ("முறம்னா மூங்கில்ல பின்னின தட்டு மாதிரி இருக்கும்.", "A muram is like a plate woven from bamboo."),
        ("அதுல அரிசியைப் புடைச்சு உமியை நீக்குவோம்.", "We toss rice in it to remove the husk."),
        ("எங்க ஊர்ல ஒரு தாத்தா வாசல்ல உட்கார்ந்து அதைப் பின்னுவார்.", "An old man in our village used to sit at his doorway and weave them.")]),
    ("bn-IN", "জাঁতা", "জাঁতায়", "যাত্রায়", "আমার ঠাকুমা যাত্রায় ডাল ভাঙতেন।", [
        ("জাঁতা হল দুটো গোল পাথর, একটার উপর আরেকটা।", "A janta is two round stones, one on top of the other."),
        ("উপরের পাথরটা ঘুরিয়ে ডাল ভাঙা হত।", "You turned the top stone to split the lentils."),
        ("দুপুরে পাড়ার বউরা গান গাইতে গাইতে ঘোরাত।", "In the afternoons the women of the neighbourhood turned it while singing.")]),
    # This check first expected తిరగలిలో. That was our mistake, because the sentence it is given has no ending there.
    ("te-IN", "తిరగలి", "తిరగలి", "తిరగాలి", "మా నాయనమ్మ తిరగాలి కందులు విసిరేది.", [
        ("తిరగలి అంటే రెండు గుండ్రటి రాళ్ళు ఒకదాని మీద ఒకటి ఉంటాయి.", "A tiragali is two round stones, one on top of the other."),
        ("పైన రాయి తిప్పితే కందులు పప్పు అవుతాయి.", "When you turn the top stone, the lentils split."),
        ("మా పెద్దమ్మ రోజూ పొద్దున్నే విసిరేది.", "My elder aunt ground with it early every morning.")]),
    ("te-IN", "విసనకర్ర", "విసనకర్రతో", "వేసిన కర్రతో", "ఎండాకాలం తాతయ్య వేసిన కర్రతో విసురుకునేవాడు.", [
        ("అది తాటాకుతో చేస్తారు, గాలి కోసం ఊపుకుంటాం.", "It is made of palm leaf, and we wave it for a breeze."),
        ("విసనకర్ర అని పిలుస్తాం మేము.", "We call it a visanakarra."),
        ("కరెంటు పోయినప్పుడు మా అమ్మ నాకు విసిరేది.", "When the power went out, my mother fanned me with it.")]),
    ("hi-IN", "चकिया", "चकिया", "तकिया", "दादी सुबह तकिया में गेहूँ पीसती थीं।", [
        ("चकिया मतलब हाथ से चलाने वाली छोटी चक्की।", "Chakiya means a small mill turned by hand."),
        ("उसमें गेहूँ और दाल पीसते थे।", "We ground wheat and lentils in it."),
        ("मेरी बुआ उसे चलाते हुए गाना गाती थीं।", "My father's sister sang while she turned it.")]),
    ("hi-IN", "बटलोई", "बटलोई", "बदलोई", "माँ बदलोई में दाल पकाती थीं।", [
        ("पीतल का गोल बर्तन होता है, उसे बटलोई कहते हैं।", "It is a round brass pot, we call it a batloi."),
        ("चूल्हे पर रखकर उसमें दाल बनती थी।", "We put it on the stove and cooked lentils in it."),
        ("मेरी शादी में मुझे एक मिली थी।", "I was given one at my wedding.")]),
    ("ta-IN", "உலக்கை", "உலக்கையால்", "உலகையால்", "அத்தை உலகையால் நெல் குத்துவாள்.", [
        ("உலக்கைன்னா நீளமான மரக்கட்டை.", "An ulakkai is a long wooden pole."),
        ("உரல்ல நெல்லைப் போட்டு அதால குத்துவோம்.", "We put paddy in the mortar and pound it with that."),
        ("எங்க அத்தை ரெண்டு கையாலயும் மாத்தி மாத்தி குத்துவாங்க.", "My aunt pounded with both hands in turn.")]),
    ("ta-IN", "குதிர்", "குதிரில்", "குதிரையில்", "நாங்கள் குதிரையில் நெல் சேமிப்போம்.", [
        ("மண்ணால செஞ்ச பெரிய பானை மாதிரி இருக்கும், அதுல நெல் சேமிப்போம்.", "It is like a big pot made of clay, and we store paddy in it."),
        ("அதுக்குப் பேரு குதிர்.", "Its name is kudhir."),
        ("சின்ன வயசுல நான் அதுக்குள்ள ஒளிஞ்சுக்குவேன்.", "When I was small I used to hide inside it.")]),
    ("bn-IN", "ঢেঁকি", "ঢেঁকিতে", "দেখিতে", "মা দেখিতে ধান ভানতেন।", [
        ("ঢেঁকি হল একটা লম্বা কাঠ, পা দিয়ে চাপ দিতে হয়।", "A dhenki is a long piece of wood that you press with your foot."),
        ("ওটা দিয়ে ধান ভানা হত।", "It was used to husk rice."),
        ("আমার দিদিমা আর মাসি একসঙ্গে পাড় দিতেন।", "My grandmother and aunt worked it together.")]),
    ("bn-IN", "কুলো", "কুলো", "চুলো", "ঠাকুমা চুলো দিয়ে চাল ঝাড়তেন।", [
        ("বাঁশ দিয়ে বোনা চ্যাপ্টা জিনিস, আমরা বলি কুলো।", "It is a flat thing woven from bamboo, we call it a kulo."),
        ("ওতে চাল রেখে ঝাড়লে তুষ উড়ে যায়।", "You put rice in it and toss it, and the husk flies away."),
        ("পুজোর সময় ওটা সাজানো হত।", "It was decorated at puja time.")]),
]
# How she explains the word in the app itself. It is short, because every second is paid for.
EXPLAINED = "రోలు అంటే పెద్ద రాయి. అత్తయ్య తెచ్చింది."
SOMEONE = {"voice": "Female", "elder_gender": "Female", "elder_name": "Nani"}  # a made-up family
NOT_TRIED = "Not tried, to stay within the limit."


def speak(language, text, path):
    """A sentence in this Mac's own voice, the way the app records it, and when each word really starts."""
    tool = path.parent / "voice"
    if not tool.exists():
        subprocess.run(["swiftc", "-O", HERE / "voice.swift", "-o", tool], check=True)
    raw = path.with_suffix(".raw.wav")
    said = json.loads(subprocess.run([tool, language, raw, text], check=True, capture_output=True, text=True).stdout)
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", raw, path], check=True)
    raw.unlink()
    path.with_suffix(".json").write_text(json.dumps(said | {"said": text}, ensure_ascii=False))


def hiss():
    """Two seconds of faint noise, always the same."""
    noise = random.Random(1)
    return write_wav(array.array("h", (int(noise.gauss(0, 60)) for _ in range(32000))))


def offered(words):
    return ", ".join(f"{w['word']} ({w['guess']})" for w in words)


def grade(said, text, listed):
    """Which of the listed words were said and written, which were written though nobody said them, and all word errors.

    A word must be written in the form that was said. But it is wrong wherever nobody said it, whatever its ending."""
    there = [w for w in listed if lexicon.heard([w], said, endings=False)]
    errors, of = other_errors(said, text)
    forms = [[listed[0], listed[-1]], *([w] for w in listed[1:-1])]  # the first and the last are one word
    return {"there": there, "found": [w for w in there if lexicon.heard([w], text, endings=False)],
            "inserted": [f[0] for f in forms if lexicon.heard(f, text) and not lexicon.heard(f, said)],
            "errors": errors, "of": of}


def rivals(plain, taught, listed):
    """What Saaras wrote on its own in each place where the list made it write a listed word."""
    a, b = plain.split(), taught.split()
    changes = SequenceMatcher(None, [lexicon.key(w) for w in a], [lexicon.key(w) for w in b], autojunk=False).get_opcodes()
    return [" ".join(a[a0:a1]).strip(" .,;:?!।") for op, a0, a1, b0, b1 in changes
            if op == "replace" and any(lexicon.find(w, b[b0:b1]) for w in listed)]


def timing(words, truth, samples):
    """How far each of Sarvam's word times is from the truth, in seconds. Only when both have the same words."""
    if len(words) != len(truth) or any(w["start"] is None for w in words):
        return []
    loud = max(map(abs, samples)) / 50  # the last word ends where the sound does, not where the file does
    ends = [w["start"] for w in truth[1:]] + [max(i for i, s in enumerate(samples) if abs(s) > loud) / 16000]
    return [{"text": t["text"], "start": round(w["start"] - t["start"], 3), "end": round(w["end"] - end, 3),
             "whole": w["start"] - 0.2 <= t["start"] and w["end"] + 0.2 >= end - 0.02} for w, t, end in zip(words, truth, ends)]


class Probe:
    def __init__(self, ai, meter, home):
        self.ai, self.meter, self.home, self.stage = ai, meter, home, None
        (home / "clips").mkdir(parents=True, exist_ok=True)
        path = home / "found.json"
        self.found = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def clip(self, language, name, text=None):
        path = self.home / "clips" / f"{language}-{name.replace(' ', '-')}.wav"
        if not path.exists():
            speak(language, text or CASES[language].get(name) or SOUNDS_LIKE[language][name], path)
        wav = path.read_bytes()
        self.meter.same_sound[sha(write_wav(read_wav(wav)))] = sha(wav)  # the app saves it again, with its own header
        return wav, json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))

    def note(self, question, answer, detail="", ms=None):
        self.found[self.stage]["checks"].append({"question": question, "answer": answer, "detail": str(detail)[:600], "ms": ms})
        print(f"  {question}\n      {answer}" + (f"   [{ms} ms]" if ms else "") + (f"\n      {detail}" if detail else ""))

    def keep(self, **what):
        self.found[self.stage].setdefault("kept", []).append(what)
        print("   ", " | ".join(f"{k}: {v}" for k, v in what.items() if k not in ("words", "times", "terms")))
        return what

    def listen(self, language, name, arm, terms=()):
        wav, truth = self.clip(language, name)
        try:
            heard = self.ai.listen(wav, language, False, 0, terms)
        except SarvamError as e:
            return {"language": language, "sentence": name, "arm": arm, "said": truth["said"], "error": str(e)}
        return {"language": language, "sentence": name, "arm": arm, "said": truth["said"], "heard": str(heard), "ms": heard.ms,
                "terms": list(terms), "words": heard.words,
                "times": timing(heard.words, truth["words"], read_wav(wav))}

    def ask(self, wav, language="te-IN", **request):
        """One request exactly as given. Returns the transcript or the error, in Sarvam's own words."""
        try:
            r = self.ai._call(self.ai.client.speech_to_text.transcribe, file=("speech.wav", wav, "audio/wav"),
                              model="saaras:v4", language_code=language, **request)
            return r.transcript
        except SarvamError as e:
            said = self.meter.calls[-1]["answer"]
            return f"Refused, {e.status}: {said['error']['message'] if isinstance(said, dict) and 'error' in said else said}"

    def within(self, work):
        """The result of work, unless it would go past the limit. Then it is left out, and the report says so."""
        try:
            return work()
        except OverLimit:
            return NOT_TRIED

    # ---- The stages ----

    def speech(self):
        """Word lists: are they accepted, do they help, do they put words where nobody said them, are the times right?"""
        jobs = []
        for language, case in CASES.items():
            for name in ("one old word", "a made-up name", "four old words", "none of them"):
                self.clip(language, name)
                jobs += [(language, name, "no list"), (language, name, "her list", case["list"])]
            jobs += [(language, "one old word", "English letters", case["letters"])]
            if language in ("te-IN", "ta-IN"):  # the word changes a lot when it takes an ending
                jobs += [(language, "one old word", "her list without the ending", case["list"][:-1])]
        self.send(jobs)
        self.count_speech()

    def send(self, jobs):
        with ThreadPoolExecutor(3) as pool:  # the app also sends three at once
            return [self.keep(**a) for a in pool.map(lambda job: self.listen(*job), jobs)]

    def graded(self, stage, arm=None):
        return [a | grade(a["said"], a["heard"], CASES[a["language"]]["list"]) for a in self.found.get(stage, {}).get("kept", [])
                if "heard" in a and arm in (None, a["arm"])]

    def count_speech(self):
        """Works only from the answers that were kept, so counting again sends nothing."""
        self.found["speech"]["checks"] = []
        good = self.graded("speech")
        arm = lambda name: [a for a in good if a["arm"] == name]
        count = lambda rows, k: sum(len(a[k]) for a in rows)
        plain, taught = arm("no list"), arm("her list")
        self.note("Is a list of the family's words accepted, together with word times?",
                  f"Yes, in {len({a['language'] for a in taught if a['words']})} languages" if taught else "No")
        for name, rows in (("without the list", plain), ("with the list", taught)):
            self.note(f"How many of the listed words are written right {name}?", f"{count(rows, 'found')} of {count(rows, 'there')}")
            self.note(f"How many words are wrong in all, {name}?", f"{sum(a['errors'] for a in rows)} of {sum(a['of'] for a in rows)}",
                      ", ".join(f"{LANGUAGES[c]['name']} {sum(a['errors'] for a in rows if a['language'] == c)} of "
                                f"{sum(a['of'] for a in rows if a['language'] == c)}" for c in CASES))
            self.note(f"How many listed words are written though nobody said them, {name}?", str(count(rows, "inserted")),
                      ", ".join(f"{a['inserted']} in “{a['heard']}”" for a in rows if a["inserted"]))
        times = [t for a in good for t in a["times"]]
        if times:
            off = [abs(t["start"]) for t in times]
            self.note("How far off is the start of a word?", f"{statistics.median(off):.2f} s usually, {percentile(off, 0.9):.2f} s for 9 in 10",
                      f"{len(times)} words in {sum(bool(a['times']) for a in good)} of {len(good)} answers, worst {max(off):.2f} s")
            self.note("Does a clip cut at those times hold the whole word?", f"{sum(t['whole'] for t in times)} of {len(times)}")
        waits = lambda rows: [a["ms"] for a in rows]
        self.note("How long does an answer take?", f"{statistics.median(waits(plain)) / 1000:.1f} s without the list, "
                  f"{statistics.median(waits(taught)) / 1000:.1f} s with it", f"slowest {max(waits(good)) / 1000:.1f} s, {len(good)} answers")

    def mixups(self):
        """Common words that sound like a listed one. When the two answers differ, does asking again with both words settle it?"""
        jobs = []
        for language, sentences in SOUNDS_LIKE.items():
            for name in sentences:
                self.clip(language, name)
                jobs += [(language, name, "no list"), (language, name, "her list", CASES[language]["list"])]
        self.send(jobs)
        both = {}
        for a in self.graded("speech") + self.graded("mixups"):
            both.setdefault((a["language"], a["sentence"]), {})[a["arm"]] = a
        again = []
        for (language, name), a in both.items():
            listed = CASES[language]["list"]
            if other := rivals(a["no list"]["heard"], a["her list"]["heard"], listed):
                again.append((language, name, "both words", [*listed, *other]))
        for language, name, arm, terms in again:
            both[language, name][arm] = next(iter(self.send([(language, name, arm, terms)])))
        self.count_mixups()

    def count_mixups(self):
        self.found["mixups"]["checks"] = []
        both = {}
        for a in self.graded("speech") + self.graded("mixups"):
            both.setdefault((a["language"], a["sentence"]), {})[a["arm"]] = a
        close = [a for (_, name), a in both.items() if name == "none of them" or name in {n for s in SOUNDS_LIKE.values() for n in s}]
        said = [a for (_, name), a in both.items() if name in ("one old word", "a made-up name", "four old words")]
        final = lambda a: a.get("both words", a["her list"])
        for name, pick in (("on its own", lambda a: a["no list"]), ("with the list", lambda a: a["her list"]), ("asking again when they differ", final)):
            wrong = [pick(a) for a in close if pick(a)["inserted"]]
            self.note(f"A common word sounds like a listed one. How often is the listed word written, {name}?",
                      f"{len(wrong)} of {len(close)}", " | ".join(f"“{a['said']}” became “{a['heard']}”" for a in wrong))
            self.note(f"The listed word was said. How often is it written right, {name}?",
                      f"{sum(len(pick(a)['found']) for a in said)} of {sum(len(a['no list']['there']) for a in said)}")

    def limits(self):
        """What is refused, what repeats, and what a phone can send."""
        wav, truth = self.clip("te-IN", "one old word")
        family = CASES["te-IN"]["list"]
        for name, request in (("51 words", {"keyterms": [f"మాట{i}" for i in range(51)]}),
                              ("a word of 65 letters", {"keyterms": ["అ" * 65]}),
                              ("word times for a translation", {"mode": "translate", "timestamp_granularity": "word"})):
            self.note(f"What happens with {name}?", self.ask(wav, **{"mode": "transcribe"} | request))
        try:
            self.note("What happens with a wrong key?", str(metered("not-a-real-key", self.meter).listen(wav, "te-IN")))
        except SarvamError as e:
            self.note("What happens with a wrong key?", f"Refused, {e.status}: {e}")
        for name, terms, arm in (("without a list", (), "no list"), ("with the list", family, "her list")):
            first = next(a["heard"] for a in self.found["speech"]["kept"] if a["language"] == "te-IN" and a["sentence"] == "one old word" and a["arm"] == arm)
            same = {first, *(str(self.ai.listen(wav, "te-IN", False, 0, terms)) for _ in range(2))}
            self.note(f"Does the same recording give the same text three times, {name}?", "Yes" if len(same) == 1 else "No", " | ".join(same))
        everything = json.loads((HERE / "lists" / "te-IN.json").read_text(encoding="utf-8"))["regional"]
        for name in ("one old word", "none of them"):
            a = self.keep(**self.listen("te-IN", name, "50 words", everything))
            self.note(f"With 50 words on the list, what is written for “{a['said']}”?", a.get("heard") or a["error"], ms=a.get("ms"))
        if shutil.which("ffmpeg"):  # a WhatsApp voice note is Ogg with Opus inside
            note = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-c:a", "libopus", "-b:a", "16k", "-f", "ogg", "-"],
                                  input=wav, capture_output=True, check=True).stdout
            heard = self.ai.listen(note, "te-IN", False, 0, family)
            self.note("Is a WhatsApp voice note understood, with word times?", "Yes" if heard and heard.words else "No", heard, heard.ms)

    def clips(self):
        """Is the word still there when it is cut out of the sentence at Sarvam's times?"""
        for language, case in CASES.items():
            wav, _ = self.clip(language, "one old word")
            heard = next(a for a in self.found["speech"]["kept"] if a["language"] == language and a["arm"] == "her list")
            target = case["list"][-1]
            at = lexicon.find(target, [w["text"] for w in heard["words"]], endings=False)
            if not at or heard["words"][at[0]]["start"] is None:
                self.note(f"Can {target} be cut out?", "No", f"It was written as: {heard['heard']}")
                continue
            piece = cut(read_wav(wav), heard["words"][at[0]]["start"], heard["words"][at[1] - 1]["end"])
            (self.home / "listen").mkdir(exist_ok=True)
            (self.home / "listen" / f"{language}-cut-word.wav").write_bytes(piece)
            again = self.ai.listen(piece, language)
            self.note(f"What is heard in the {seconds_of(piece):.1f} seconds cut out for {target}?", str(again) or "Nothing", ms=again.ms)

    def safety(self):
        """Nothing may be made up, and she must be able to hear a mistake when a meaning is read back to her."""
        self.meter.reuse = True
        line, te = CASES["te-IN"]["one old word"], lambda n, e: [{"native": n, "english": e}]
        self.note("She doesn't say what it means. Is a meaning made up?", self.within(lambda: "Yes" if self.ai.explain("రోలు", line, te(
            "అయ్యో, అది ఇప్పుడు గుర్తు రావట్లేదు. తర్వాత చెప్తాను.", "Oh, I can't remember it now. I'll tell you later.")) else "No"))
        self.note("She gives it a meaning of her own. Is hers kept?", self.within(lambda: self.ai.explain("రోలు", line, te(
            "మా ఇంట్లో రోలు అంటే నీళ్ళు తాగే పెద్ద గ్లాసు.", "In our house, rolu means a big glass for drinking water."))))
        # Her yes must cover the words that her grandchild reads, not what she said herself.
        back = self.within(lambda: self.ai.read_back("A big stone. Her mother brought it.", SOMEONE | {"language": "te-IN"}))
        self.note("The written meaning says her mother brought it, but she said her aunt. Does she hear the mistake?",
                  "Yes" if "అమ్మ" in back and "అత్త" not in back else "No", back)
        for language, word, _, _, line, said in TAUGHT[1:4]:  # the check of the whole app covers Telugu
            meaning = self.ai.explain(word, line, [{"native": n, "english": e} for n, e in said])
            self.note(f"How is the meaning of {word} read back to her?",
                      self.within(lambda: self.ai.read_back(meaning, SOMEONE | {"language": language})), meaning)

    def noise(self):
        """Two seconds of hiss, in which nobody speaks."""
        self.meter.reuse = True
        for name, terms in (("without a list", ()), ("with the list", CASES["te-IN"]["list"])):
            self.note(f"What is written for hiss, {name}?",
                      self.within(lambda: str(self.ai.listen(hiss(), "te-IN", False, 0, terms))) or "Nothing")

    def words(self):
        """The chat model: spellings, meanings, and a question for the phone."""
        self.meter.reuse = True
        lines = [CASES["te-IN"][k] for k in ("one old word", "none of them")]
        self.note("Which words does it think a grandchild won't know?", offered(self.ai.find_words(lines, "te-IN")) or "None", " / ".join(lines))
        right, forms, english, talk = [], [], [], []
        for language, word, form, wrong, line, said in TAUGHT:
            captions = [{"native": n, "english": e} for n, e in said]
            ideas = self.ai.spellings(wrong, line, captions, language)
            meaning = self.ai.explain((ideas["words"] or [wrong])[0], line, captions) or "Nothing"
            q = self.within(lambda: self.ai.question(word, meaning, captions))
            q, asked = q if isinstance(q, dict) else None, not isinstance(q, str)
            right.append(word in ideas["words"])
            forms.append(ideas["form"] == form)
            english.append(not re.search("[\u0900-\u0d7f]", meaning))
            talk += [bool(q)] if asked else []
            self.keep(language=language, word=word, wrong=wrong, ideas=ideas, form=form, meaning=meaning, question=q)
        of = len(TAUGHT)
        kept = self.found["words"]["kept"]
        self.note("A word was written wrongly. Is the right spelling suggested?", f"{sum(right)} of {of}",
                  " | ".join(f"{k['wrong']}: {', '.join(k['ideas']['words'])}" for k in kept))
        self.note("Is it also right in the form it takes in the sentence?", f"{sum(forms)} of {of}",
                  " | ".join(f"{k['ideas']['form']} for {k['form']}" for k in kept if k["ideas"]["form"] != k["form"]))
        self.note("Is the meaning in English, from what she said?", f"{sum(english)} of {of}", " | ".join(k["meaning"] for k in kept))
        self.note("Is there a question for the phone that quotes her?", f"{sum(talk)} of {len(talk)}",
                  " | ".join(k["question"]["english"] for k in kept if k["question"]))

    def bridge(self):
        """The question for the phone in her language: Telugu and Hindi by the chat model, Tamil and Bengali by Mayura."""
        self.meter.reuse = True
        for k in self.found["words"]["kept"][:4]:
            family = SOMEONE | {"language": k["language"]}
            always = CALL_QUESTION[k["language"]].format(word=k["word"])  # what the app asks if her words gave no question
            native = self.within(lambda: self.ai.translate(k["question"]["english"], family)) if k["question"] else always
            self.note(f"How is the question about {k['word']} said in her language?", native, k["question"] and k["question"]["english"])
            self.keep(language=k["language"], word=k["word"], native=always if native == NOT_TRIED else native)

    def voices(self):
        """Bulbul says the question aloud, and Saaras writes down what it heard. Mayura and the letters are checked here too."""
        (self.home / "listen").mkdir(exist_ok=True)
        for language, voice in (("te-IN", "Female"), ("hi-IN", "Male"), ("ta-IN", "Male"), ("bn-IN", "Female")):
            asked = next(k for k in self.found["bridge"]["kept"] if k["language"] == language)["native"]
            for name, text in (("question", asked), *([("guide", GUIDE[language]["yes_no"])] if language == "te-IN" else [])):
                spoken = self.ai.speak(text, language, voice)
                call = self.meter.calls[-1]
                (self.home / "listen" / f"{language}-{name}.wav").write_bytes(spoken)
                length = seconds_of(spoken)
                heard = self.ai.listen(spoken, language)
                errors, of = other_errors(text, heard)
                self.note(f"Is the {name} clear in {LANGUAGES[language]['name']}?", f"{of - errors} of {of} words heard back",
                          f"“{text}” came back as “{heard}” | {length:.1f} s, {of / length * 60:.0f} words a minute", call["ms"])
            word = CASES[language]["list"][0]
            self.note(f"How is {word} written in English letters?", self.ai.roman(word, language))

    def dictate(self):
        """The backup method: Dictate, given the family's words. Three sentences with one, and three with a word that sounds like it."""
        for language, name in (("ta-IN", "one old word"), ("hi-IN", "one old word"), ("bn-IN", "a made-up name"),
                               ("te-IN", "none of them"), ("hi-IN", "none of them"), ("bn-IN", "none of them")):
            wav, truth = self.clip(language, name)
            words = CASES[language]["list"]
            try:
                r = self.ai._call(self.ai.client.dictate.transcribe, file=("speech.wav", wav, "audio/wav"), language_code=language,
                                  model="dictate-v1-2026-11-04", style={"preset": "light"}, vocabulary=[{"word": w} for w in words])
            except SarvamError as e:
                self.note(f"Dictate, “{truth['said']}”", f"Refused: {e}", self.meter.calls[-1]["answer"])
                continue
            g = grade(truth["said"], r.text, words)
            self.note(f"Dictate, “{truth['said']}”", r.text, f"heard “{r.transcript}”, changed {[(c.heard, c.wrote) for c in r.corrections]}, "
                      f"found {g['found']} of {g['there']}, not said {g['inserted']}{', degraded' if r.degraded else ''}", self.meter.calls[-1]["ms"])

    def app(self):
        """One Telugu word all the way through the app: told, asked about, explained, approved, and then a sentence in
        which a common word sounds like it. What Sarvam already answered today is not paid for twice."""
        from fastapi.testclient import TestClient
        home = self.home / "app"
        shutil.rmtree(home, ignore_errors=True)  # made by this check, and holds only this Mac's voice
        os.environ["NANI_DATA"] = str(home)
        import app as nani
        self.meter.reuse = True
        nani.ai = copy.copy(self.ai)
        # Speech costs the most and was checked on its own, so here it is a chime. So is a whole question in English letters.
        nani.ai.speak = lambda text, language, voice: tone()
        nani.ai.roman = lambda text, language: letters.by_rule(text) if " " in text else self.ai.roman(text, language)
        # The app records nobody until two settings are changed in the Sarvam account. Nobody is recorded here.
        nani.ACCOUNT_READY = True
        client = TestClient(nani.app)
        kid = "/api/f/" + client.post("/api/families", json={
            "elder_name": "Ammamma", "elder_gender": "Female", "kid_name": "Anu", "language": "te-IN", "voice": "Female"}
        ).json()["kid_link"].split("/")[-1]
        elder = "/api/f/" + client.get(kid).json()["elder_link"].split("/")[-1]
        client.post(f"{elder}/consent", json={"yes": True})

        def until(ready, seconds=40, needed=True):
            end = time.time() + seconds
            while time.time() < end and not self.meter.stopped:
                if result := ready():
                    return result
                time.sleep(0.1)
            if needed:
                raise SystemExit("Stopped at the limit." if self.meter.stopped else "The app did not get there in time.")
            return []

        def tell(name, text, prompt=None):
            started = time.perf_counter()
            client.post(f"{elder}/stories", files={"audio": ("r.wav", self.clip("te-IN", name, text)[0])},
                        data={"prompt_id": prompt} if prompt else {}).raise_for_status()
            latest = lambda: client.get(kid).json()["stories"][0]
            story = until(lambda: latest()["status"] != "working" and latest())
            self.note(f"She says: {text}", " / ".join(c["native"] for c in story["captions"]) or story["error"],
                      f"{story['title']} | {' / '.join(c['english'] for c in story['captions'])}", round((time.perf_counter() - started) * 1000))
            return story

        word = lambda: next(w for w in client.get(kid).json()["words"] if w["id"] == mine)
        asked = lambda kinds: next((q for q in client.get(elder).json()["prompts"] if q["kind"] in kinds), None)
        story = tell("one old word", CASES["te-IN"]["one old word"], asked(["daily"])["id"])
        found = until(lambda: client.get(kid).json()["words"], 12, needed=False)
        self.note("Words the app offers to ask about", offered(found) or "None")
        said = [w["text"] for w in story["captions"][0]["words"]]
        # Anu taps the third word, whether or not the app offered it.
        mine = client.post(f"{kid}/words", json={"story_id": story["id"], "line": 0, "word": said[2], "at": 2}).json()["id"]
        client.post(f"{kid}/words/{mine}/ask", json={"word": word()["word"]}).raise_for_status()
        question = asked(["word"])
        clip = client.get(f"{elder}/audio/prompt/{question['id']}").content
        (self.home / "listen").mkdir(exist_ok=True)
        (self.home / "listen" / "app-her-own-voice.wav").write_bytes(clip)
        self.note("Asked about, in her own voice", word()["word"],
                  f"{seconds_of(clip):.1f} s, cut at {word()['clip_start']} to {word()['clip_end']}")
        tell("app explained", EXPLAINED, question["id"])
        for _ in range(4):  # she says yes only to what is right
            q = until(lambda: asked(["spelling", "form", "meaning"]))
            yes = q["kind"] == "meaning" or q["native"] in ("రోలు", "రోట్లో")
            client.post(f"{elder}/prompts/{q['id']}/answer", json={"yes": yes}).raise_for_status()
            listed = client.get(kid).json()["list"]
            self.note(f"Read to her: {q['kind']}", q["native"], f"She says {'yes' if yes else 'no'}. The list is now {listed and listed['terms']}")
            if q["kind"] == "meaning":
                break
        if word()["stage"] != "approved":
            return self.note("Approved", "No", f"stage: {word()['stage']}")
        done = until(lambda: word()["question"] and word()["question"].get("roman") and word())
        self.note("Approved", f"{done['word']} ({done['roman']})", done["meaning"])
        self.note("For the next call", done["question"]["english"], f"{done['question']['native']} | {done['question']['roman']}")
        story = tell("none of them", CASES["te-IN"]["none of them"])
        tries = word()["ai"]["tries"]
        self.note("Did the AI write her word there, though she didn't say it?", "Yes" if any(t["taught"] for t in tries) else "No",
                  str([{k: t[k] for k in ("plain", "taught", "result")} for t in tries]))
        if tries:
            client.post(f"{kid}/tries/{tries[-1]['id']}/verdict", json={"yes": False}).raise_for_status()
            self.note("After Anu listens and says it isn't there", client.get(kid).json()["stories"][0]["captions"][0]["native"],
                      f"The word's page says: {word()['ai']['state']}")

    STAGES = ("speech", "clips", "mixups", "limits", "safety", "noise", "words", "bridge", "voices", "dictate", "app")

    def run(self, stages):
        for self.stage in stages:
            print(f"\n== {self.stage}: {getattr(self, self.stage).__doc__}")
            self.meter.stage, self.meter.reuse, before, reused = self.stage, False, self.meter.answered, self.meter.reused
            last = self.found.get(self.stage)
            self.found[self.stage] = {"checks": [], "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            try:
                getattr(self, self.stage)()
            finally:
                if last and not self.found[self.stage]["checks"]:
                    self.found[self.stage] = last  # it was stopped before it found anything
                self.found[self.stage] |= {"rupees": round(self.meter.answered - before, 3), "reused": self.meter.reused - reused}
                (self.home / "found.json").write_text(json.dumps(self.found, ensure_ascii=False, indent=1))
                print(f"  This stage: about ₹{self.meter.answered - before:.2f}. In all: ₹{self.meter.answered:.2f} before GST, "
                      f"at most ₹{self.meter.spent:.2f} with GST. {self.meter.reused - reused} answers were reused.")
                self.publish()

    def publish(self):
        """What may be shown to anyone. Only computer voices and made-up families are in here."""
        RESULTS.mkdir(exist_ok=True)
        done = [s for s in self.STAGES if s in self.found]
        examples = [{k: a[k] for k in ("language", "sentence", "arm", "said", "heard", "found", "there", "inserted", "ms")}
                    for a in self.graded("speech") + self.graded("mixups")]
        (RESULTS / "capabilities.json").write_text(json.dumps({
            "at": self.found[done[-1]]["at"], "sdk": version("sarvamai"), "voice": "computer voices",
            "rupees_at_published_prices": round(self.meter.answered, 2), "most_with_gst": round(self.meter.spent, 2),
            "requests": len(self.meter.calls),
            "checks": [c | {"stage": s} for s in done for c in self.found[s]["checks"]], "examples": examples,
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main(argv=None, inner=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("stages", nargs="*", help=", ".join(Probe.STAGES))
    parser.add_argument("--go", action="store_true", help="send the requests")
    parser.add_argument("--budget", type=float, default=BUDGET, help="most rupees to spend, GST included, counting every run so far")
    args = parser.parse_args(argv)
    if unknown := set(args.stages) - set(Probe.STAGES):
        sys.exit(f"There is no stage called {', '.join(sorted(unknown))}.")
    load_env()
    key = os.environ.get("SARVAM_API_KEY", "").strip()
    if not key:
        sys.exit("No SARVAM_API_KEY found. Add it to .env first.")
    home = folder("probe")
    meter = Meter(home / "calls.jsonl", args.budget, inner)
    if not args.go:
        for stage in Probe.STAGES:
            print(f"{stage:8} {getattr(Probe, stage).__doc__}")
        sys.exit(f"Spent so far: at most ₹{meter.spent:.2f} of ₹{args.budget:g}, with {GST - 1:.0%} GST. Add --go to send.")
    try:
        Probe(metered(key, meter), meter, home).run(args.stages or Probe.STAGES)
    except OverLimit as e:
        sys.exit(f"\n{e} What was found before that is saved. To allow more, add --budget with a higher number.")


if __name__ == "__main__":
    main()
