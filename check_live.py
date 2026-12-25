"""Runs the whole exchange against the real Sarvam APIs, in every language.

    python check_live.py            all languages, costs a few rupees of credits
    python check_live.py ta-IN      one language

A Sarvam voice plays the grandparent, so no microphone is needed. Audio is saved in data/check/
for you to listen to. Nothing is added to your family archive.
"""
import base64
import sys

from app import DATA, ai
from audio import caption_lines, read_wav, split_on_pauses, write_wav
from languages import LANGUAGES
from sarvam import Practice

STORY = ("When I was small, our house had a big mango tree. Every summer my brother and I climbed it at noon, "
         "when everyone was asleep. One day the branch broke and I fell into the cow shed. My mother was very "
         "angry, but my grandmother only laughed and gave me a mango. I still remember how sweet it was.")
QUESTION = "Tell me about some childhood mischief that still makes you laugh."
REPLIES = [
    "I can't believe you fell into the cow shed! Did you ever climb the tree again?",
    "You were so brave, Nani. I wish I had been there with you.",
    "Did you cry when you left your village?",
]

if isinstance(ai, Practice):
    sys.exit("No SARVAM_API_KEY found. Add it to .env first.")
out = DATA / "check"
out.mkdir(exist_ok=True)
failed = False

for language in sys.argv[1:] or LANGUAGES:
    print(f"\n== {LANGUAGES[language]['name']} ==")
    try:
        model, speaker = LANGUAGES[language]["voices"]["Female"]
        spoken = ai._call(ai.client.text_to_speech.convert, text=ai.translate(STORY, {
            "language": language, "voice": "Female", "elder_gender": "Female", "elder_name": "Nani"}),
                          language_code=language, model=model, speaker=speaker,
                          speech_sample_rate=16000, output_audio_codec="wav")
        recording = base64.b64decode(spoken.audios[0])
        (out / f"{language}-story.wav").write_bytes(recording)
        samples = read_wav(recording)
        captions = []
        for a, b in split_on_pauses(samples):
            piece = write_wav(samples[a:b])
            captions += caption_lines(a / 16000, b / 16000, ai.listen(piece, language),
                                      ai.listen(piece, language, english=True))
        for c in captions:
            print(f"[{c['start']:.1f}-{c['end']:.1f}s] {c['native']}\n    {c['english']}")
        english = [c["english"] for c in captions]
        print("Card:  ", ai.describe(QUESTION, " ".join(english)))
        found = ai.find_words([c["native"] for c in captions], language)
        print("Words: ", found)
        # One word all the way round, as if she had explained it by telling this story. Have a fluent speaker read these.
        word, line = (found[0]["word"], found[0]["line"]) if found else (captions[0]["native"].split()[0], 0)
        nani = {"language": language, "voice": "Female", "elder_gender": "Female", "elder_name": "Nani"}
        print("One word:", word, "| in English letters:", ai.roman(word, language))
        print("Spellings:", ai.spellings(word, captions[line]["native"], captions, language))
        meaning = ai.explain(word, captions[line]["native"], captions) or "An old word from the story."
        print("Meaning:", meaning, "| read back to her as:", ai.read_back(meaning, nani))
        print("Call question:", ai.question(word, meaning, captions))
        taught = ai.listen(piece, language, terms=[word])
        timed = sum(w["start"] is not None for w in taught.words)
        print(f"With the word on the list: {taught}\n    {timed} of {len(taught.words)} words have times, {taught.ms} ms")
        for elder, voice in (("Female", "Female"), ("Male", "Male")):
            family = {"language": language, "voice": voice, "elder_gender": elder, "elder_name": "Nani"}
            for i, reply in enumerate(REPLIES):
                native = ai.translate(reply, family)
                print(f"To a {elder.lower()} elder: {native}")
                if i == 0:
                    (out / f"{language}-reply-{voice.lower()}.wav").write_bytes(ai.speak(native, language, voice))
    except Exception as e:
        failed = True
        print(f"FAILED: {type(e).__name__}: {e}")

sys.exit(1 if failed else 0)
