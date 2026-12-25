# Hello Nani

**A talking family dictionary of the old words our grandparents use, explained in their own voice.**

![Nani tells a story in Telugu. The app finds a word the family doesn't know, she explains it, and her voice becomes the entry.](docs/nanis-words-story.jpg)

**[Watch the demo (77 seconds)](docs/hello-nani-demo.mp4)** The drawings show how it works in a family, and the end shows the real app with sample data. Sarvam computer voices play everyone.

**Nani's words.** The app looks through each story for old and regional words, and gives the AI's guess at each meaning. A family member listens, fixes the spelling, and asks. The grandparent hears the question and explains it by talking, and the entry in the family's dictionary comes from that explanation, with the recording beside it.

![The dictionary page, shown with sample data](docs/nanis-words-dictionary.png)

The words sit inside a family story archive. Grandparents tell stories in Telugu, Hindi, Tamil or Bengali. Grandchildren hear the original voice with English captions, reply in English, and the grandparent hears that reply in their own language. Every story goes into a searchable family archive.

The grandparent never has to read or type. One tap starts it, every step is spoken in their language, and a recording sends itself when they stop.

Built for the Sarvam year-end hackathon, Call Family More track.

## Where it stands

Working with sample data and covered by tests: finding words, asking, explaining and the dictionary. Story captions, translation and speech have also been run against the real Sarvam APIs in all four languages. Not done yet: testing the word finding on real recordings of elders, a public link, and ringing an ordinary phone. The Practice call button only plays such a call out in the browser.

## Run it

You need Python 3.10 or newer.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app:app
```

Open http://localhost:8000. The key is read from `SARVAM_API_KEY` in `.env`, in this folder or the one above it. Without a key the app runs in practice mode, with sample captions and a chime for the voice.

Phones allow the microphone only on `https://` addresses, so to use Nani on a phone, put it on a host with HTTPS.

## How Sarvam is used

| Step | API | Model |
|---|---|---|
| The grandparent's words, and their English captions | Speech to text (`transcribe`, `translate`) | `saaras:v4` |
| The grandchild's spoken reply | Speech to text | `saaras:v4` |
| The grandchild's replies, into Tamil or Bengali | Translation | `mayura:v1` |
| The grandchild's replies, into Telugu or Hindi | Chat | `sarvam-105b-conversations` |
| Speaking the questions, replies and every instruction | Text to speech | `bulbul:v4-flash`, and `bulbul:v3` for the female Tamil voice |
| Story title, topics and follow-up questions | Chat with a JSON schema | `sarvam-105b-conversations` |
| Finding unusual words, and writing down the meaning they gave | Chat with a JSON schema | `sarvam-105b-conversations` |

Recordings longer than 28 seconds are cut at natural pauses, because Sarvam takes at most 30 seconds per request. Caption times inside a piece are estimated from the length of each sentence.

## Files

- `app.py`: web server, database and the steps a story goes through
- `sarvam.py`: every Sarvam call
- `languages.py`: languages and voices
- `questions.py`: the daily questions, written out in each language
- `guide.py`: the instructions spoken to the grandparent
- `audio.py`: reading and splitting recordings
- `static/`: the grandparent's and grandchild's screens
- `/c/…`, the Practice call button: plays out the phone call an elder would get, and ends when they go quiet
- `check_live.py`: tries the full exchange against the real APIs

## Tests

```
.venv/bin/pip install pytest httpx
.venv/bin/python -m pytest
```

## Privacy

Each family gets two secret links, one per person. Anyone with a link can use it, so share it only with that person. Recordings are stored in `data/` and sent to Sarvam for processing. `data/` and `.env` stay out of git. `NANI_DAILY_LIMIT` (default 300) caps how many recordings and messages the server handles each day, so a leaked link can't use up your credits.

The font is Anek by Ek Type, under the SIL Open Font License.
