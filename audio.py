"""WAV helpers. Uses only the standard library, so nobody has to install ffmpeg."""
import array
import io
import math
import re
import sys
import wave

import lexicon

RATE = 16000
MAX_SECONDS = 180
MIN_SECONDS = 0.6
# Sarvam's speech-to-text takes at most 30 seconds per request. Pieces are kept long because
# people pause in the middle of sentences too, and half a sentence translates badly.
MIN_PIECE = 12
MAX_PIECE = 28
FRAME = RATE // 50  # 20 ms


class BadAudio(ValueError):
    pass


def read_wav(data: bytes) -> array.array:
    """Return the samples of a 16 kHz mono 16-bit WAV, or raise BadAudio."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
                raise BadAudio("Audio must be 16 kHz mono 16-bit WAV.")
            samples = array.array("h", w.readframes(w.getnframes()))
    except (wave.Error, EOFError, ValueError) as e:
        if isinstance(e, BadAudio):
            raise
        raise BadAudio("That file is not a readable WAV recording.") from e
    if sys.byteorder == "big":
        samples.byteswap()
    seconds = len(samples) / RATE
    if seconds < MIN_SECONDS:
        raise BadAudio("That recording is too short.")
    if seconds > MAX_SECONDS + 2:
        raise BadAudio("That recording is longer than 3 minutes.")
    return samples


def write_wav(samples: array.array) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    return out.getvalue()


def _loudness(samples, start):
    frame = samples[start:start + FRAME]
    return math.sqrt(sum(s * s for s in frame) / max(1, len(frame)))


def split_on_pauses(samples: array.array) -> list[tuple[int, int]]:
    """Cut a recording into pieces, each cut placed at the quietest moment available."""
    pieces, start, end = [], 0, len(samples)
    while end - start > MAX_PIECE * RATE:
        lo = start + MIN_PIECE * RATE
        # Leave enough behind that the last piece is never a tiny fragment.
        hi = min(start + MAX_PIECE * RATE, end - 2 * RATE)
        levels = [_loudness(samples, i) for i in range(lo, hi, FRAME)]
        # Average over half a second, so the pause after a sentence beats the gap between two words.
        window = 25
        best = min(
            range(max(1, len(levels) - window)),
            key=lambda i: sum(levels[i:i + window]),
        )
        cut = min(lo + (best + window // 2) * FRAME, hi)
        pieces.append((start, cut))
        start = cut
    pieces.append((start, end))
    return pieces


def split_sentences(text):
    return [s.strip() for s in re.findall(r"[^.?!।…]+[.?!।…]*", text) if s.strip()]


def pair_up(longer, shorter):
    """Spread the longer list over the shorter one, matching by how far through the text each part is."""
    groups = [[] for _ in shorter]
    ends, total = [], sum(map(len, shorter))
    for s in shorter:
        ends.append((ends[-1] if ends else 0) + len(s) / total)
    done, whole = 0, sum(map(len, longer))
    for s in longer:
        middle = (done + len(s) / 2) / whole
        groups[next(i for i, end in enumerate(ends) if middle <= end + 1e-9)].append(s)
        done += len(s)
    return [" ".join(g) for g in groups]


def caption_lines(start, end, native, english):
    """Turn one transcribed piece into caption lines of about a sentence each.

    Sarvam gives no matching sentence times for both languages, so each line gets a share of the
    time in proportion to its length.
    """
    natives, englishes = split_sentences(native), split_sentences(english)
    if natives and englishes:
        if len(natives) > len(englishes):
            natives = pair_up(natives, englishes)
        elif len(englishes) > len(natives):
            englishes = pair_up(englishes, natives)
    pairs = list(zip(natives, englishes))
    if not pairs or not all(n and e for n, e in pairs):
        pairs = [(native, english)]
    total = sum(len(n) for n, _ in pairs) or 1
    lines = []
    for n, e in pairs:
        stop = start + (end - start) * len(n) / total if n else end
        lines.append({"start": round(start, 2), "end": round(stop, 2), "native": n, "english": e})
        start, total = stop, max(1, total - len(n))
    return lines


def time_words(lines, words, offset=0.0):
    """Give each caption line its own words and their real times, from Sarvam's word times for the whole piece.

    A line that cannot be matched keeps its estimated time, and its words have none.
    """
    waiting = list(words)
    for line in lines:
        target, mine = lexicon.key(line["native"]), []
        while waiting and len(lexicon.key("".join(w["text"] for w in mine))) < len(target):
            mine.append(waiting.pop(0))
        if lexicon.key("".join(w["text"] for w in mine)) != target:
            waiting, mine = [], [{"text": t, "start": None, "end": None} for t in line["native"].split()]
        line["words"] = [{"text": w["text"], **{k: None if w[k] is None else round(w[k] + offset, 2) for k in ("start", "end")}}
                         for w in mine]
    for before, line in zip([None, *lines], lines):  # a line runs until the next one starts
        if line["words"] and line["words"][0]["start"] is not None:
            start = max(line["words"][0]["start"] - 0.1, before["start"] if before else offset)
            line["start"] = round(start, 2)
            if before:
                before["end"] = line["start"]
    return lines


def cut(samples, start, end, around=0.2) -> bytes:
    """A moment of a recording, with a little air on both sides so that no sound is clipped."""
    return write_wav(samples[max(0, int((start - around) * RATE)):int((end + around) * RATE)])


def tone(seconds=1.2) -> bytes:
    """A soft chime that stands in for a spoken voice in practice mode."""
    n = int(seconds * RATE)
    return write_wav(array.array("h", (
        int(5000 * math.exp(-3 * i / RATE) * math.sin(2 * math.pi * (523 if i < n // 3 else 659) * i / RATE))
        for i in range(n)
    )))
