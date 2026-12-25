"""How a word in an Indian script sounds, spelled in English letters by rule.

Sarvam's spelling is more natural, so that is the one shown. But it once gave the Tamil word முறம், muram, as "Method",
and a grandchild would have said that to their grandmother. So its answer must have the same consonants as the word.
"""
import re
import unicodedata
from difflib import SequenceMatcher

SCRIPTS = {0x900: "Hindi", 0x980: "Bengali", 0xB80: "Tamil", 0xC00: "Telugu"}
# Unicode lays out these four alike, so one table reads them all, counting from where each script starts.
VOWELS = dict(enumerate("a a i i u u ri li e e e ai o o o au".split(), 0x05))
CONSONANTS = dict(enumerate(("k kh g gh ng ch chh j jh ny t th d dh n t th d dh n n p ph b bh m y r r l l zh v sh sh s "
                             "h").split(), 0x15))
SIGNS = dict(enumerate("a i i u u ri ri e e e ai o o o au".split(), 0x3E))
OTHERS = {0x01: "n", 0x02: "~", 0x4E: "t"}  # ँ, then the dot whose sound depends on what comes next, then ৎ
NUKTA, VIRAMA = 0x3C, 0x4D
SWAPPED = str.maketrans("gqcxjzdmbfvw", "kkkksstnpppp")  # letters that different spellers use for one sound


def by_rule(text):
    out, bare, script = [], False, None  # bare: the last letter is a consonant that still carries its own "a"
    for c in unicodedata.normalize("NFC", text) + " ":
        start = ord(c) & ~0x7F
        at = ord(c) - start if start in SCRIPTS else None
        if at == NUKTA and out:  # ड़ and ড় are said with an r
            out[-1] = {"d": "r", "dh": "rh"}.get(out[-1], out[-1])
            continue
        if bare and at not in SIGNS and at != VIRAMA and (at is not None or script in ("Tamil", "Telugu")):
            out.append("a")  # Hindi and Bengali drop it at the end of a word
        letter = next((t[at] for t in (VOWELS, CONSONANTS, SIGNS, OTHERS) if at in t), "" if at is not None else c)
        out.append(letter)
        bare, script = at in CONSONANTS, SCRIPTS.get(start, script)
    last = {"Telugu": "m", "Bengali": "ng"}.get(script, "n")
    text = re.sub("~(?=[pbm])", "m", "".join(out).strip())
    return re.sub(r"~(?![a-z])", last, text).replace("~", "n")


def bones(spelling):
    """The consonants of a spelling, with the ones that spellers mix up made alike."""
    text = spelling.lower().replace("zh", "l").replace("ch", "s").replace("sh", "s").translate(SWAPPED)
    return re.sub(r"(.)\1+", r"\1", re.sub("[^kstnprl]", "", text))


def sounds_like(spelling, text):
    """Whether a spelling in English letters could be this text read aloud."""
    return SequenceMatcher(None, bones(spelling), bones(by_rule(text)), autojunk=False).ratio() >= 0.6
