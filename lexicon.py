"""What a family has taught, and what each student has shown so far.

Nothing here trains or changes a model. Sarvam gets a short list of the family's approved words along with each
recording. These functions choose that list, look for the words in what comes back, and read the evidence.
"""
import re
import unicodedata
from difflib import SequenceMatcher
from itertools import zip_longest

MAX_TERMS, MAX_CHARS = 50, 64  # Sarvam's limits for one list
KNOWN_AFTER = 3  # heard this many times without the list, a word gives up its place on it

# Hindi writes the same nasal two ways: हिन्दी and हिंदी.
NASAL = re.compile("[ङञणनम]्(?=[क-घच-झट-ढत-धप-भ])")


def fold(text):
    """One form for spellings of the same word, so పెళ్ళి and పెళ్లి, or गाँव and गांव, are not two words."""
    text = unicodedata.normalize("NFC", text).casefold().replace("\u200c", "").replace("\u200d", "")
    text = NASAL.sub("\u0902", text.replace("\u093c", "").replace("\u0901", "\u0902"))
    return text.replace("ళ్ల", "ళ్ళ")


def tokens(text):
    """The words of a text, folded. A regex \\w stops at Indian vowel signs, so this splits on punctuation."""
    return "".join(" " if unicodedata.category(c)[0] in "PSZC" else c for c in fold(text)).split()


def key(text):
    """The same for every spelling of a word, however it is spaced."""
    return "".join(tokens(text))


def find(spelling, words, endings=True):
    """Where a spelling is said in a list of words, as (start, stop), or None.

    Spaces are ignored, because speech recognition splits and joins words freely. With endings, రోలు is also found in
    రోలులో. Very short words must match exactly, or they would be found everywhere.
    """
    target, folded = key(spelling), [key(w) for w in words]
    for start in range(len(folded) if target else 0):
        said = ""
        for stop in range(start, len(folded)):
            said += folded[stop]
            if folded[start] and (said == target or endings and len(target) > 2 and said.startswith(target)):
                return start, stop + 1
            if len(said) >= len(target):
                break
    return None


def heard(spellings, text, endings=True):
    """Whether any of these spellings is in a transcript."""
    words = text.split()
    return any(find(s, words, endings) for s in spellings)


def choose_terms(words):
    """The list to send. The same approved words always give the same list, in the same order.

    Each word is a dict: id, spellings (the elder's approved ones, the word itself first), known (how often it was heard
    without the list) and held (she is still being asked how it sounds in a sentence). A held word waits, because రోలు
    alone made Saaras write రోలులో where she had said రోట్లో. Words the AI knows least come first, then the newest.
    """
    waiting = sorted((w for w in words if w["known"] < KNOWN_AFTER and not w.get("held")), key=lambda w: (w["known"], -w["id"]))
    terms = {}
    for turn in zip_longest(*(w["spellings"] for w in waiting)):  # every word gets a place before any second form
        for spelling in filter(None, turn):
            if len(spelling) <= MAX_CHARS and key(spelling):
                terms.setdefault(key(spelling), spelling)
    return list(terms.values())[:MAX_TERMS]


# ---- Captions ----

def beside(taught, plain):
    """The words heard with the list. Each one that differs also carries what was heard there without it, as "alone"."""
    a, b = ([key(w["text"]) for w in words] for words in (taught, plain))
    words = [dict(w) for w in taught]
    for op, first, last, start, stop in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            other = [w["text"] for w in plain[start:stop]]
            for i in range(first, last):  # one for one, or else all of it beside the first word
                words[i]["alone"] = other[i - first] if last - first == len(other) else " ".join(other) if i == first else ""
    return words


def settled(captions, refused):
    """Captions as the family should read them. refused holds the start and end of every taught word that she did not
    say after all. There they go back to what was heard without the list."""
    for line in captions:
        words = line.get("words", [])
        for start, end in refused:
            at = [i for i, w in enumerate(words) if "alone" in w and w["start"] is not None
                  and w["start"] > start - 0.02 and w["end"] < end + 0.02]
            if at:
                first, last = at[0], at[-1] + 1
                while first and "alone" in words[first - 1]:  # words that changed together go back together
                    first -= 1
                while last < len(words) and "alone" in words[last]:
                    last += 1
                for w in words[first:last]:
                    w["text"] = w["alone"]
                line["native"] = " ".join(w["text"] for w in words if w["text"])
    return captions


# ---- Reading the evidence ----

def outcome(plain, taught, said):
    """What one recording shows about the AI, once a person has said whether the word is really in it.

    plain and taught: did the AI write the word without the list, and with it? None means it was not tried.
    """
    if said is None:
        return "waiting"
    if not said:
        return "inserted" if plain or taught else "absent"
    if plain:
        return "regressed" if taught is not None and not taught else "plain"
    return "taught" if taught else "missed"


def known(results):
    """How many times in a row the AI has heard a word without needing the list. One miss starts the count again."""
    count = 0
    for result in results:
        count = count + 1 if result in ("plain", "regressed") else 0 if result in ("taught", "missed") else count
    return count


def ai_state(results):
    """The AI's state, from checked results on new recordings, oldest first."""
    shown = [r for r in results if r not in ("waiting", "absent")]
    return shown[-1] if shown else "none"


def grandchild_state(tries):
    """The grandchild's state, from their recordings and the elder's answers, oldest first."""
    if any(t["verdict"] == "yes" for t in tries):
        return "approved"
    if any(t["sent_at"] and not t["verdict"] for t in tries):
        return "waiting"
    if not tries:
        return "none"
    return "again" if tries[-1]["verdict"] == "again" else "practiced"
