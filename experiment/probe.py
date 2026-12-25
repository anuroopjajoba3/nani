"""A small live check of what Sarvam really does with a word list. A computer voice speaks, so nobody's voice is sent.

    python -m experiment.probe         shows what it will ask, and sends nothing
    python -m experiment.probe --go    asks, and saves the answers in experiment/results/capabilities.json

It proves how the API behaves, not how well it hears an elder. Only the tests in PROTOCOL.md can show that.
"""
import argparse
import base64
import json
import sys
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from audio import read_wav
from languages import LANGUAGES
from lexicon import heard
from sarvam import RUPEES_A_MINUTE, Practice, SarvamError, connect, load_env

RESULTS = Path(__file__).parent / "results"
LANGUAGE = "te-IN"
WITH = "మా అమ్మ రోట్లో పచ్చడి నూరేది."  # My mother used to grind chutney in the mortar.
WITHOUT = "నిన్న రోజంతా వాన పడింది."  # It rained all day yesterday.
WORDS, ROMAN = ["రోలు", "రోట్లో"], ["rolu", "rotlo"]
BUDGET = 5.0  # rupees


class Probe:
    def __init__(self, ai):
        self.ai, self.spent, self.checks = ai, 0.0, []

    def pay(self, rupees):
        if self.spent + rupees > BUDGET:
            sys.exit(f"Stopped before spending more than ₹{BUDGET:.0f}.")
        self.spent += rupees

    def say(self, text):
        """The sentence in a computer voice, as a 16 kHz WAV."""
        model, speaker = LANGUAGES[LANGUAGE]["voices"]["Female"]
        self.pay(len(text) * 2 / 1000)
        r = self.ai._call(self.ai.client.text_to_speech.convert, text=text, language_code=LANGUAGE, model=model,
                          speaker=speaker, speech_sample_rate=16000, output_audio_codec="wav")
        return base64.b64decode(r.audios[0])

    def ask(self, wav, model="saaras:v4", **request):
        """One request exactly as given. Returns the answer, or the error Sarvam gave."""
        self.pay(len(read_wav(wav)) / 16000 / 60 * RUPEES_A_MINUTE[model])
        try:
            return self.ai._call(self.ai.client.speech_to_text.transcribe, file=("speech.wav", wav, "audio/wav"),
                                 model=model, language_code=LANGUAGE, **request)
        except SarvamError as e:
            return e

    def note(self, question, answer, detail="", ms=None):
        self.checks.append({"question": question, "answer": answer, "detail": str(detail)[:300], "ms": ms})
        print(f"{answer:8} {question}" + (f"  [{ms} ms]" if ms else "") + (f"\n         {detail}" if detail else ""))

    def run(self):
        there, absent = self.say(WITH), self.say(WITHOUT)
        length = len(read_wav(there)) / 16000
        listen = self.ai.listen

        def hear(wav, terms=()):
            self.pay(len(read_wav(wav)) / 16000 / 60 * RUPEES_A_MINUTE["saaras:v4"])
            return listen(wav, LANGUAGE, False, 0, terms)

        plain, taught, other = hear(there), hear(there, WORDS), hear(absent, WORDS)
        self.note("Does ordinary listening work?", "yes" if plain else "no", plain, plain.ms)
        self.note("Is a word list accepted?", "yes" if taught else "no", taught, taught.ms)
        self.note("Does the taught word come through without the list?", "yes" if heard(WORDS, plain) else "no")
        self.note("Does it come through with the list?", "yes" if heard(WORDS, taught) else "no")
        self.note("Does the list put the word where nobody said it?", "yes" if heard(WORDS, other) else "no", other)
        roman = hear(there, ROMAN)
        self.note("Does a list in English letters work?", "yes" if heard(WORDS, roman) else "no", roman, roman.ms)

        times = [(w["text"], w["start"], w["end"]) for w in taught.words]
        timed = [t for t in times if t[1] is not None and t[2] is not None]
        fits = all(0 <= a <= b <= length + 0.1 for _, a, b in timed) and all(x[1] <= y[1] for x, y in zip(timed, timed[1:]))
        self.note("Do word times come back together with a list?", "yes" if timed else "no",
                  f"{len(timed)} of {len(times)} words timed, {'in order and inside' if fits else 'NOT all inside'} the recording")
        self.note("Do the timed words match the transcript?",
                  "yes" if "".join(w for w, _, _ in times) == "".join(taught.split()) else "no", times)

        for question, request in (
                ("Can a translation use the list?", {"mode": "translate", "keyterms": WORDS}),
                ("Does a translation give word times?", {"mode": "translate", "timestamp_granularity": "word"}),
                ("Are 51 words refused?", {"mode": "transcribe", "keyterms": [f"మాట{i}" for i in range(51)]}),
                ("Is a word of 65 letters refused?", {"mode": "transcribe", "keyterms": ["అ" * 65]})):
            answer = self.ask(there, **request)
            refused = isinstance(answer, SarvamError)
            expected_refusal = "refused" in question
            self.note(question, "yes" if refused == expected_refusal else "no",
                      f"HTTP {answer.status}" if refused else answer.transcript)

        for name, terms, first in (("without a list", (), plain), ("with a list", WORDS, taught)):
            same = [hear(there, terms) == first for _ in range(2)]
            self.note(f"Does the same request {name} give the same text three times?", "yes" if all(same) else "no")

        self.pay(0.1)
        try:
            self.note("Can it write her word in English letters?", "yes", self.ai.roman(WORDS[0], LANGUAGE))
        except SarvamError as e:
            self.note("Can it write her word in English letters?", "no", e)
        self.pay(length / 60 * RUPEES_A_MINUTE["dictate-v1"])
        try:
            r = self.ai._call(self.ai.client.dictate.transcribe, file=("speech.wav", there, "audio/wav"),
                              language_code=LANGUAGE, style={"preset": "light"},
                              vocabulary=[{"word": w} for w in WORDS])
            self.note("Does Dictate accept a vocabulary?", "yes" if not r.degraded else "unclear",
                      f"heard: {r.transcript} | wrote: {r.text} | changes: {[(c.heard, c.wrote) for c in r.corrections]}")
        except SarvamError as e:
            self.note("Does Dictate accept a vocabulary?", "no", e)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--go", action="store_true", help="send the requests")
    args = parser.parse_args()
    load_env()
    ai = connect()
    if isinstance(ai, Practice):
        sys.exit("No SARVAM_API_KEY found. Add it to .env first.")
    if not args.go:
        sys.exit(f"Ready: about 15 short requests with a computer voice, at most ₹{BUDGET:.0f}. Add --go to send them.")
    probe = Probe(ai)
    try:
        probe.run()
    finally:
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / "capabilities.json").write_text(json.dumps({
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sdk": version("sarvamai"),
            "voice": "synthetic (Bulbul)", "said": [WITH, WITHOUT], "list": WORDS,
            "rupees_at_published_prices": round(probe.spent, 2), "checks": probe.checks,
        }, ensure_ascii=False, indent=1) + "\n")
        print(f"\nSpent about ₹{probe.spent:.2f} at published prices.")


if __name__ == "__main__":
    main()
