# Hello Nani

**Every family speaks a language of its own.** One teacher. Two students.

**Try it: [nani-wheat-mu.vercel.app](https://nani-wheat-mu.vercel.app).** Press "Try a sample family". It takes a minute, and your voice isn't recorded unless you agree.

![A word card. On top, Ammamma's word with her voice, its meaning and her stamp of approval. Below, a notebook with a page for each student: Anu, who says it, and Sarvam's AI, which listens for it. At the bottom, a question to ask on the next phone call.](docs/word-card.png)

*Sample data, in practice mode.*

## One teacher, two students

A grandmother uses an old word in a story, or on the phone. She explains it by talking, hears the spelling and the meaning read aloud, and says yes when they are right. Then two students learn it from her:

| | Her grandchild | Sarvam's AI |
|---|---|---|
| Learns to | say the word | hear the word |
| How | Listens to her voice, then records a try | Gets the spellings she approved with each new recording |
| Marked by | Nani, and nobody else | The family, who listen before they see what the AI wrote |
| Can also fail | "Nani says once more" | "Still doesn't hear it", or "Wrote it when it wasn't said" |

Then the word comes back as a question to ask her on the next phone call, about something she really said.

She never has to read or type. Every step is spoken in Telugu, Hindi, Tamil or Bengali, and she answers by talking or by pressing a green or yellow button.

Built for the Sarvam Year-End Hackathon, Call Family More track.

| Her screen | The AI's report card |
|---|---|
| <img src="docs/nani-screen.png" width="220" alt="One word, a button to hear it, a green yes, a yellow no, and a button for later."> | ![What the AI wrote for one recording without the family's list and with it, marked as a sample.](docs/report-card.png) |

## The lesson also works on an ordinary phone call

Many grandmothers can't open an app, so ours doesn't have to. Her grandchild rings her the usual way, puts the call on speaker beside a computer, and presses **Call Nani** in the app. Then they just talk:

![A live call. What Ammamma said in Telugu stands there in English, with the Telugu below. Beside it is an old word she just used, and a button that asks her what it means. At the bottom, a switch shows whose turn it is.](docs/live-call.png)

*Sample sentences, in practice mode.*

- What she says in Telugu comes up in English a moment later. What the grandchild says in English is spoken aloud in Telugu, so she hears it on the phone.
- When she uses an old word, it comes up at once, with a button that asks her about it in Telugu.
- She approves a spelling or a meaning by saying yes, and her grandchild confirms that it was her who said it. "Yes, but", a maybe or a silence approves nothing.
- Her side of the call is kept as a story. The grandchild's is not, except where both talk at once.

They take turns, as with an interpreter, because each sentence is translated once it is finished. A call can last 20 minutes. [This checklist](docs/family-call.md) helps to prepare the first one.

## How it fits together

![Nani teaches a word on an ordinary phone call or on her own page. Hello Nani, an app on Vercel, checks that she agreed, that her yes was clear and hers, and that there is money left. Her grandchild practises the word, and she marks it. Sarvam's AI is told to listen for it when she talks again, and the family marks what it heard. The word comes back as a question for the next call. Everything is kept in Postgres.](docs/architecture.svg)

## What "the AI learns" means

The model is not trained or fine-tuned. With each recording, the app sends Saaras a short list of spellings that this family's elder approved, so it knows what to listen for. This is called contextual speech recognition.

- Only words the elder approved go on the list, 50 spellings at most, and one family's words never reach another family.
- The list is chosen by fixed rules, and every version is kept, so each result points to the exact list behind it.
- If a request with the list fails, the family still gets ordinary captions.
- The recording she taught a word in never counts as a test, and no result counts until a person has listened.

## Where it stands on 26 December 2026

| | |
|---|---|
| Works with sample data, and covered by tests | Consent, teaching, approval, practice, marking, the word list, report cards, call questions, live calls, spending limits and deleting |
| Tried with the real Sarvam APIs, with computer voices | The word list, word times, suggested spellings, written meanings and reading them back, call questions, captions and speech |
| Tried only with a stand-in for Sarvam | The live call as it is now: nine minutes over three connections, a server that crashes, a line that hangs and then comes back. Every sentence was kept once |
| Not tried well enough | Call questions in Hindi, Tamil and Bengali. A mistake in our prompt spoiled the first ones, and they haven't been sent again since we fixed it |
| Not done yet | A call with a real elder, recording one, testing whether the list helps, and ringing her phone from the app itself. For now the grandchild rings her |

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
| `NANI_RUPEES_TOTAL`, `NANI_RUPEES_A_DAY`, `NANI_RUPEES_FAMILY`, `NANI_RUPEES_VISITOR` | What the app may spend at Sarvam. See [below](#what-it-can-cost) |
| `NANI_PAUSED` | Write `yes` to switch Sarvam off. Everything that is already there can still be opened |
| `NANI_DAILY_LIMIT` | How often in a day the app may be asked for something that needs Sarvam, 1000 unless you change it |
| `NANI_STORAGE_MB` | How much sound the online database may hold, 700 unless you change it. Neon's free one has room for 1,000 |
| `NANI_DATA` | Where recordings and the database are kept on a computer, `data/` unless you change it |

Phones allow the microphone only on `https://` addresses, so to use it on a phone, put it online as below.

"Try a sample family" on the first page opens a private copy of a ready-made family, so anyone can look around without recording. Its Nani is a Sarvam voice. The app and Sarvam really produced its captions, words and report cards. `sample/make.py` made it. We changed one thing by hand: చేతితో came back in English letters as "hathitho", so we wrote "chetitho".

## What it can cost

Each request to Sarvam is priced before it leaves, and set aside in the app's own database. That includes repeated requests and every half minute of a live call. When a limit is reached, nothing more is sent. The sample family and everything already kept can still be opened.

| Limit | Rupees, with GST | Setting |
|---|---|---|
| All together, until you raise it | 500 | `NANI_RUPEES_TOTAL` |
| In a day | 150 | `NANI_RUPEES_A_DAY` |
| One family in a day | 40 | `NANI_RUPEES_FAMILY` |
| One internet connection in a day | 50 | `NANI_RUPEES_VISITOR` |

By our count a live call costs ₹1.50 to ₹2 a minute, and a story of 40 seconds about the same. There are also limits on requests, on minutes of sound, on new families, and on calls at the same time. They are at the top of [budget.py](budget.py) and [calls.py](calls.py). `python budget.py` shows what has been spent. If the app is online, run this in Neon's SQL editor instead:

```sql
SELECT period, what, amount / 1e6 AS rupees, most / 1e6 AS ceiling FROM counters WHERE what LIKE 'rupees/%' ORDER BY period DESC, what;
```

## Put it online with Vercel

1. On [vercel.com/new](https://vercel.com/new), import this repository. Under Environment Variables, add `SARVAM_API_KEY`, `SARVAM_TRAINING_OFF` and `SARVAM_NO_RETENTION`, and the other names from the table above that you want. Deploy.
2. In the project, open Storage, create a **Neon** Postgres database and connect it to the project. Keep the credentials on "Long-lived secrets". This adds `DATABASE_URL`.
3. Under Deployments, choose Redeploy, so the app starts with the database.

A Vercel server keeps no files and stops once it has answered. So with `DATABASE_URL` set, families and recordings are both kept in Postgres, and the pages ask for the captions in a request of their own. Vercel takes at most 4.5 MB at a time, so a recording can be 2 minutes 15 seconds long.

A live call runs over a WebSocket, and [Vercel ends each one](https://vercel.com/docs/functions/websockets) when the function reaches its longest running time, which is 5 minutes here. So the page goes over to a new connection by itself every 3½ to 4 minutes, in a pause if there is one. If a connection breaks, the page sends the last sentence again on the next one. What she said is kept in the database after each sentence, because the next connection may reach another server.

## Upgrade, and go back

This version adds tables and columns when it starts. It leaves every recording alone, and the older versions can still use the same database. On a computer, stop the app and make a copy first:

```
cp -R data data-before
```

Online, make a branch of the database in Neon first, which is a copy.

What changes for families that are already there:

- An elder who agreed to be recorded still agrees. The grandchild is asked once for their own voice.
- In a sample family nobody has agreed any more, because no visitor was ever asked.

To go back, stop the app and check out the older version, or choose the older deployment in Vercel. Wait a minute after the last call, so that everything said on it has become a story. A version from before the live calls can't ask a yes or no question, so close the ones still waiting:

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
- `consent.py`: who agreed to be recorded, and who can start or stop it
- `answers.py`: whether something she said was a clear yes, a clear no, or neither
- `budget.py`: what the app may ask of Sarvam, and what it has asked
- `live.py`, `static/live.js`: the phone call with live translation
- `calls.py`: what a call keeps while it goes on, so that its connection can break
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

- **Each of them agrees only for themselves.** The elder hears in their own language what happens to the recordings, then presses green on their own page or says yes on a call. The grandchild is asked before their own voice is recorded. Looking at the sample family is not agreeing to anything.
- **The elder's no is stronger than the grandchild's yes.** Either of them can stop the recording. If the elder stops it on their own page, only they can start it again, in the same browser. A no on a call holds for 12 hours. A live call ends within seconds, and what was said on it and is not saved yet is deleted.
- **The server holds to this, not only the pages.** Every request that takes a voice, or sends one to Sarvam, looks up first whether they still agree.
- Recordings stay in `data/`, or in your own Postgres database if the app is online, and are sent to Sarvam to be written down and translated. The grandchild's recordings of a practised word are never sent.
- Deleting a recording, a word or the whole family removes it from the disk and the database. It can't reach copies that Sarvam may keep, or the backups a database host keeps for a while.
- The app doesn't recognise voices. On a call, the grandchild says who spoke, so an approval is as honest as they are.
- Each family gets two secret links, one for each person. Anyone who has a link can use it, and the grandchild's page shows the elder's link too.
- To limit what one visitor can use up, the app counts by a mark that stands for the internet address and changes every day. The address itself is not kept.
- A Mac may copy everything on its Desktop to iCloud. The app tells it to leave `data/` out.
- `data/`, `.env` and audio files stay out of git. The experiment writes only counts and fingerprints outside `data/`.

The font is Anek by Ek Type, under the SIL Open Font License.
