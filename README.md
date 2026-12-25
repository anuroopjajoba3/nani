# Hello Nani

**Every family speaks a language of its own.** One teacher. Two students.

![A word card. On top, Ammamma's word with her voice, its meaning and her stamp of approval. Below, a notebook with a page for each student: Anu, who says it, and Sarvam's AI, which listens for it. At the bottom, a question to ask on the next phone call.](docs/word-card.png)

*Sample data, in practice mode.*

A grandmother uses an old word in a story. She explains it by talking, hears the spelling and the meaning read aloud, and presses green when they are right. Then two students learn it from her:

- **Her grandchild** practises saying it. Only she can say when it's right.
- **Sarvam's AI** is told to listen for it. The app keeps what the AI heard in each new recording, with the family's words and without them, and the family marks it.

Every word also comes with a question to ask on the next phone call, about something she really said.

She never has to read or type. Every step is spoken in Telugu, Hindi, Tamil or Bengali, and she answers by talking or by pressing a green or yellow button.

Built for the Sarvam Year-End Hackathon, Call Family More track.

| Her screen | The AI's report card |
|---|---|
| <img src="docs/nani-screen.png" width="220" alt="One word, a button to hear it, a green yes, a yellow no, and a button for later."> | ![What the AI wrote for one recording without the family's list and with it, marked as a sample.](docs/report-card.png) |

## What "the AI learns" means

The model is not trained or fine-tuned. With each recording, the app sends Saaras a short list of spellings that this family's elder approved, so it knows what to listen for. This is called contextual speech recognition.

- Only words the elder approved go on the list, 50 spellings at most, and one family's words never reach another family.
- The list is chosen by fixed rules, and every version is kept, so each result points to the exact list behind it.
- If a request with the list fails, the family still gets ordinary captions.
- The recording she taught a word in never counts as a test, and no result counts until a person has listened.

## Where it stands on 25 December 2026

| | |
|---|---|
| Works with sample data, and covered by tests | Consent, teaching, approval, practice, marking, the word list, report cards, call questions and deleting |
| Tried with the real Sarvam APIs, in the version before this one | Captions, translation and speech, in all four languages |
| Not tried with the real APIs yet | The word list, word times, suggested spellings, reading a meaning back, and call questions |
| Not done yet | Recording a real elder, testing whether the list helps, a public link, and ringing an ordinary phone. The Practice call button only plays such a call out in the browser |

The Telugu, Hindi, Tamil and Bengali lines that the app speaks still need a fluent speaker to check them.

[The first demo video (77 seconds)](docs/hello-nani-demo.mp4) shows the version before the two students.

## Run it

You need Python 3.10 or newer.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp -n .env.example .env
.venv/bin/uvicorn app:app
```

Open http://localhost:8000. Without a key the app runs in practice mode: captions are samples, voices are a chime, and everything stays apart in `data/practice/`.

| In `.env` | What it does |
|---|---|
| `SARVAM_API_KEY` | Your key. The app also looks for `.env` one folder up |
| `SARVAM_TRAINING_OFF` | Write `yes` once you have switched off training on your content in the Sarvam account. Until then the app records nobody |
| `NANI_DAILY_LIMIT` | How many recordings and messages the server takes in a day, 300 unless you change it, so a leaked link can't use up your credits |
| `NANI_DATA` | Where recordings and the database are kept, `data/` unless you change it |

Phones allow the microphone only on `https://` addresses, so to use it on a phone, put it on a host with HTTPS.

## Upgrade, and go back

This version adds tables and columns to `data/nani.db` when it starts. It removes nothing and leaves every recording alone. Stop the app and make a copy first:

```
cp -R data data-before
```

To go back, stop the app and check out the older version. Then either put the copy back, or carry on with the same file. The older version ignores what is new, but it can't ask a yes or no question, so close the ones still waiting:

```
sqlite3 data/nani.db "UPDATE prompts SET done=1 WHERE kind IN ('try', 'spelling', 'form', 'meaning')"
```

## Try the real APIs

Both use a computer voice, so nobody's recording is sent.

```
.venv/bin/python -m experiment.probe --go    # what Sarvam does with a word list, ₹5 at most
.venv/bin/python check_live.py te-IN         # the whole exchange in one language, a few rupees
```

## Test whether the list helps

The rules are in [experiment/PROTOCOL.md](experiment/PROTOCOL.md). They were written before any recording for the test, and are frozen before the final one. The app shows the outcome at `/test`, which says so if the test hasn't been run.

```
.venv/bin/python -m experiment.run pilot --init                         # empty tables to fill in
.venv/bin/python -m experiment.run pilot --go
.venv/bin/python -m experiment.score pilot                              # go on or stop, and which script to use

.venv/bin/python -m experiment.run heldout --init
.venv/bin/python -m experiment.run heldout --freeze --script native     # then commit experiment/frozen.json
.venv/bin/python -m experiment.run heldout --go                         # only after the freeze
.venv/bin/python -m experiment.score heldout
```

Leave out `--go` to see the cost without sending anything.

## How Sarvam is used

| Step | API | Model |
|---|---|---|
| What she said, without the family's list and with it, and when each word was said | Speech to text (`transcribe`, `keyterms`, word times) | `saaras:v4` |
| English captions | Speech to text (`translate`) | `saaras:v4` |
| The grandchild's spoken reply | Speech to text | `saaras:v4` |
| Replies and call questions into Telugu or Hindi | Chat | `sarvam-105b-conversations` |
| Replies and call questions into Tamil or Bengali | Translation | `mayura:v1` |
| Reading a meaning back to her | Chat, with translation if that fails | `sarvam-105b-conversations`, `mayura:v1` |
| Finding unusual words, suggesting spellings, writing down her meaning, and the call question | Chat with a JSON schema | `sarvam-105b-conversations` |
| Story title, topics and follow-up questions | Chat with a JSON schema | `sarvam-105b-conversations` |
| Her words in English letters | Transliteration | |
| Everything spoken aloud | Text to speech | `bulbul:v4-flash`, and `bulbul:v3` for the female Tamil voice |

Recordings longer than 28 seconds are cut at natural pauses, because Sarvam takes at most 30 seconds per request.

## Files

- `app.py`: the web server, and the steps a story and a word go through
- `store.py`: the database, and how each student's standing is worked out from what happened
- `lexicon.py`: which spellings go on the list, when two spellings are the same word, and what a try shows
- `sarvam.py`: every Sarvam call, and the stand-in for practice mode
- `languages.py`, `questions.py`, `guide.py`: voices, daily questions, and every line spoken to the elder
- `audio.py`: reading, cutting and timing recordings
- `static/`: the screens. `card.js` is the word card, `report.js` the report card, `evidence.js` the test's results
- `experiment/`: the protocol, the live probe, the runner and the scorer
- `check_live.py`: the whole exchange against the real APIs

## Tests

```
.venv/bin/pip install pytest httpx
.venv/bin/python -m pytest
```

## Privacy

- Nobody is recorded until the elder has heard, in their own language, what happens to the recordings, and pressed green on their own phone. Either of them can stop it. Only the elder can start it again.
- Recordings stay in `data/` and are sent to Sarvam to be written down and translated. The grandchild's recordings of a practised word are never sent.
- Deleting a recording, a word or the whole family removes it from the disk and the database. It can't reach copies that Sarvam may keep.
- `data/`, `.env` and audio files stay out of git. The experiment writes only counts and fingerprints outside `data/`.
- Each family gets two secret links, one for each person. Anyone who has a link can use it.

The font is Anek by Ek Type, under the SIL Open Font License.
