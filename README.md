# Hello Nani

**Every family speaks a language of its own.** One teacher. Two students.

![A word card. On top, Ammamma's word with her voice, its meaning and her stamp of approval. Below, a notebook with a page for each student: Anu, who says it, and Sarvam's AI, which listens for it. At the bottom, a question to ask on the next phone call.](docs/word-card.png)

*Sample data, in practice mode.*

A grandmother uses an old word in a story. She explains it by talking, hears the spelling and the meaning read aloud, and presses green when they are right. Then two students learn it from her:

- **Her grandchild** practises saying it. Only she can say when it's right.
- **Sarvam's AI** is told to listen for it. The app keeps what the AI heard in each new recording, with the family's words and without them, and the family marks it.

Every word also comes with a question to ask on the next phone call, about something she really said.

She never has to read or type. Every step is spoken in Telugu, Hindi, Tamil or Bengali, and she answers by talking or by pressing a green or yellow button.

## Nani only picks up the phone

Many grandmothers can't open an app, so ours doesn't have to. Her grandchild rings her the usual way, puts the call on speaker beside a computer, and presses **Call Nani** in the app. Then they just talk:

- What she says in Telugu comes up in English a moment later.
- What the grandchild says in English is spoken aloud in Telugu, so she hears it on the phone.
- When she uses an old word, it comes up at once, with a button that asks her about it in Telugu.
- She confirms a spelling or a meaning by saying yes or no. She presses nothing.
- Her side of the call is kept as a story. The grandchild's voice is not.

They take turns, as with an interpreter, because each sentence is translated once it is finished.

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
| Tried with the real Sarvam APIs, with computer voices | The word list, word times, suggested spellings, written meanings and reading them back, call questions, captions and speech |
| Not tried well enough | Call questions in Hindi, Tamil and Bengali. A mistake in our prompt spoiled the first ones, and they haven't been sent again since we fixed it |
| Not done yet | Recording a real elder, testing whether the list helps, a call with a real elder, and ringing her phone from the app itself. For now the grandchild rings her |

The Telugu, Hindi, Tamil and Bengali lines that the app speaks still need a fluent speaker to check them.

## What the live check found

On 25 December we sent Sarvam 207 requests in four languages, about ₹4.13 at its published prices before GST. Every voice was a computer's, so this shows how the APIs behave. It doesn't show how well they hear a grandmother.

| We asked | What came back |
|---|---|
| Does a list of the family's words help? | Of 24 old and made-up words, 16 were written right without it, and 23 with it |
| Does it write words that nobody said? | **Yes.** In 12 sentences with a common word that sounds like a family word, the list put the family word into 3. Without the list, into none. With the list, it even wrote రోలో for two seconds of hiss |
| Can her word be cut out of her own recording? | 209 of 211 words were whole when cut at Sarvam's times, with a little air around them |
| Does the chat model know how a misheard word is really written? | In 12 of 12, once we had fixed our prompt (6 of 12 before). Its form in the sentence was right in 8 |
| Does it make up a meaning if she doesn't give one? | Not in the one case we tried |
| How long does she wait? | Usually a third of a second for speech to text. The slowest took 2.2 seconds |

It also changed the app:

- **The caption goes back** to what the AI heard without the list as soon as the family says she didn't say the word.
- **A word waits for its place on the list** until she has said how it sounds in a sentence. On its own, రోలు made Saaras write రోలులో where it had correctly heard రోట్లో.
- **She hears exactly what her grandchild reads.** We had given the chat model her own sentences to make the meaning sound natural. It repeated those, and hid a mistake in the English that she should have heard.
- **A spelling in English letters must sound like the word.** For the Tamil word muram, Sarvam answered "Method".

Every question and answer is on the app's `/test` page and in [capabilities.json](experiment/results/capabilities.json).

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
| `SARVAM_TRAINING_OFF` | Write `yes` once you have switched off Model training in the Sarvam account. Until then the app records nobody |
| `SARVAM_NO_RETENTION` | Write `yes` once you have set Model APIs to No retention there. Otherwise Sarvam [keeps what it is sent](https://docs.sarvam.ai/api/platform/data-retention). Until then the app records nobody |
| `NANI_DAILY_LIMIT` | How many recordings and messages the server takes in a day, 300 unless you change it, so a leaked link can't use up your credits |
| `NANI_DATA` | Where recordings and the database are kept, `data/` unless you change it |

Phones allow the microphone only on `https://` addresses, so to use it on a phone, put it online as below.

"Try a sample family" on the first page opens a private copy of a ready-made family, so anyone can look around without recording. Its Nani is a Sarvam voice. The app and Sarvam really produced its captions, words and report cards. `sample/make.py` made it. We changed one thing by hand: చేతితో came back in English letters as "hathitho", so we wrote "chetitho".

## Put it online with Vercel

1. On [vercel.com/new](https://vercel.com/new), import this repository. Under Environment Variables, add `SARVAM_API_KEY`, and the other names from the table above that you want. Deploy.
2. In the project, open Storage, create a **Neon** Postgres database and connect it to the project. Keep the credentials on "Long-lived secrets". This adds `DATABASE_URL`.
3. Under Deployments, choose Redeploy, so the app starts with the database.

A Vercel server keeps no files and stops once it has answered. So with `DATABASE_URL` set, families and recordings are both kept in Postgres, and the pages ask for the captions in a request of their own. Vercel takes at most 4.5 MB at a time, so a recording can be 2 minutes 15 seconds long.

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
.venv/bin/python -m experiment.probe --go    # everything in the table above. It stops at ₹5 in all, however often you run it
.venv/bin/python check_live.py te-IN         # the whole exchange in one language, a few rupees
```

## Test whether the list helps

The rules are in [experiment/PROTOCOL.md](experiment/PROTOCOL.md), and [experiment/PILOT.md](experiment/PILOT.md) explains how to collect the recordings. The app is made for elders, but we have none who can record before the deadline, so we record ourselves, and every result says so. The rules were written before any recording for the test, and are frozen before the final one. The app shows the outcome at `/test`, which says so if the test hasn't been run.

```
.venv/bin/python -m experiment.record pilot                             # a page on this Mac for recording and writing down
.venv/bin/python -m experiment.run pilot --go
.venv/bin/python -m experiment.score pilot                              # go on or stop, and which script to use

.venv/bin/python -m experiment.record heldout                           # first the words of both speakers
.venv/bin/python -m experiment.run heldout --freeze --script native     # commit experiment/frozen.json, then record
.venv/bin/python -m experiment.run heldout --go
.venv/bin/python -m experiment.score heldout
```

Leave out `--go` to see the cost without sending anything. The recording page never sends anything, and it is not part of the app that families use.

## How Sarvam is used

| Step | API | Model |
|---|---|---|
| What she said, without the family's list and with it, and when each word was said | Speech to text (`transcribe`, `keyterms`, word times) | `saaras:v4` |
| English captions | Speech to text (`translate`) | `saaras:v4` |
| The grandchild's spoken reply | Speech to text | `saaras:v4` |
| Writing down a live call, in both languages | Realtime speech to text | `saaras:v4` |
| Her sentences into English during a live call, with the old words left as she said them | Chat, with translation if that fails | `sarvam-105b-conversations`, `mayura:v1` |
| Replies and call questions into Telugu or Hindi | Chat | `sarvam-105b-conversations` |
| Replies and call questions into Tamil or Bengali | Translation | `mayura:v1` |
| Reading a meaning back to her | Chat, with translation if that fails | `sarvam-105b-conversations`, `mayura:v1` |
| Finding unusual words, suggesting spellings, writing down her meaning, and the call question | Chat with a JSON schema | `sarvam-105b-conversations` |
| Story title, topics and follow-up questions | Chat with a JSON schema | `sarvam-105b-conversations` |
| Her words in English letters | Transliteration, checked against our own letter rules | |
| Everything spoken aloud | Text to speech | `bulbul:v4-flash`, and `bulbul:v3` for the female Tamil voice |

Recordings longer than 28 seconds are cut at natural pauses, because Sarvam takes at most 30 seconds per request.

## Files

- `app.py`: the web server, and the steps a story and a word go through
- `live.py`, `static/live.js`: the phone call with live translation
- `storage.py`: where things are kept: SQLite and a folder on a computer, Postgres on Vercel
- `sample_family.py`, `sample/`: the ready-made family
- `store.py`: the tables, and how each student's standing is worked out from what happened
- `lexicon.py`: which spellings go on the list, when two spellings are the same word, and what a try shows
- `sarvam.py`: every Sarvam call, and the stand-in for practice mode
- `letters.py`: how a word sounds, letter by letter, in all four scripts
- `languages.py`, `questions.py`, `guide.py`: voices, daily questions, and every line spoken to the elder
- `audio.py`: reading, cutting and timing recordings
- `static/`: the screens. `card.js` is the word card, `report.js` the report card, `evidence.js` the test's results
- `experiment/`: the protocol, the live probe, the recording page, the runner and the scorer
- `check_live.py`: the whole exchange against the real APIs

## Tests

```
.venv/bin/pip install pytest httpx
.venv/bin/python -m pytest
```

To run the same tests on Postgres, set `NANI_TEST_DATABASE` to the address of a throwaway database. They erase everything in it.

## Privacy

- Nobody is recorded until the elder has heard, in their own language, what happens to the recordings, and agreed: by pressing green on their own phone, or by saying yes on a call, which the grandchild confirms. Nothing from a call is sent to Sarvam before that. Either of them can stop it. Only the elder can start it again.
- Recordings stay in `data/`, or in your own Postgres database if the app is online, and are sent to Sarvam to be written down and translated. The grandchild's recordings of a practised word are never sent.
- Deleting a recording, a word or the whole family removes it from the disk and the database. It can't reach copies that Sarvam may keep, or the backups a database host keeps for a while.
- A Mac may copy everything on its Desktop to iCloud. The app tells it to leave `data/` out.
- `data/`, `.env` and audio files stay out of git. The experiment writes only counts and fingerprints outside `data/`.
- Each family gets two secret links, one for each person. Anyone who has a link can use it.

The font is Anek by Ek Type, under the SIL Open Font License.
