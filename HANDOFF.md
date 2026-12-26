# Taking over Hello Nani

Written on the night of 25 December 2026, US Eastern time. Delete this file before the final submission.

**Deadline: Tuesday 29 December, 1:30 PM US Eastern (midnight in India, as 30 December begins).**

The version on `main` keeps a grandmother's stories for her grandchild. This branch adds our main idea: she teaches a word, and two students learn it from her, her grandchild and Sarvam's speech recogniser. It is built, and its 214 tests pass. What is missing is real people: nobody has used this version with their own voice, on a phone, or through a public link.

The [README](README.md) says what the app does and what Sarvam answered when we tried it with computer voices. This file says what to do next. If an AI tool helps you, give it both files and [PROTOCOL.md](experiment/PROTOCOL.md) first, and keep it out of `data/`.

## Get it running

Use your own computer, not a cloud workspace, because you'll need its microphone.

```bash
git fetch origin
git switch feat/two-students
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest httpx
cp -n .env.example .env
.venv/bin/python -m pytest
.venv/bin/uvicorn app:app
```

Then open http://localhost:8000. Without a Sarvam key it runs on sample data.

- **If you already have a `.env`,** it stays as it is, and this version will record nobody until you add two lines to it. First change two settings in the Sarvam account that your key belongs to. [PILOT.md](experiment/PILOT.md) shows where they are. Then add `SARVAM_TRAINING_OFF=yes` and `SARVAM_NO_RETENTION=yes`.
- **If you already have recordings in `data/`,** copy that folder first. The README says how to go back.
- We have only run this on a Mac.

## What to do, in this order

If time runs short, drop step 3. A working link and a good video matter more.

### 1. Go through the whole app yourself

Start a family, and open the grandmother's link and the grandchild's link in two windows. Tell a story, ask about a word, explain it, approve the spelling and the meaning, practise it, mark it, and tell a second story that uses it. This is the first time a real voice goes through this version, so expect to find faults.

The call questions in Hindi, Tamil and Bengali need a look too. Our prompt had a mistake, and we haven't sent them again since we fixed it.

### 2. Put it on a public link

Phones allow the microphone only on `https://`, so nobody can record on a phone before this. The host needs a disk that survives a restart, and free plans usually have none. One service with a disk came to about $7.25 a month on Render.

- Build: `pip install -r requirements.txt`
- Start: `uvicorn app:app --host 0.0.0.0 --port $PORT`
- Settings: the key and the two lines from `.env`, and `NANI_DATA` with a folder on the disk. They go in the host's own settings, never in git.

Then do step 1 again on two phones, and ring someone with a call question.

### 3. Test whether the list helps, if there are voices for it

- **The pilot needs one voice.** Yours is fine: 25 short sentences with words from your own family. It costs about ₹3.61 with GST. [PILOT.md](experiment/PILOT.md) goes through it step by step, and this opens the page for recording:

  ```bash
  .venv/bin/python -m experiment.record pilot
  ```

- **The final test needs two voices,** 40 to 50 sentences each, and costs ₹21 to ₹26 with GST. Only run it if the pilot says `go on`. The second person can send WhatsApp voice notes from anywhere.
- The rules say that the speakers are the two of us. If anyone else speaks, change "Who speaks" in PROTOCOL.md and add a line to its change log **before** the freeze.
- The two word lists we compare with exist only in Telugu, and no fluent speaker has checked them. Another language needs its own file in `experiment/lists/`, shaped like `te-IN.json`.
- **If there is no second voice by Sunday evening, skip the final test.** The app works without it. Its `/test` page already says that the test hasn't been run, and shows what happened with computer voices.

### 4. Make a new video

The one in `docs/` shows the old version. Follow one word all the way: she teaches it, the grandchild practises, the AI hears it without the list and with it, and it comes back as a question for the next call. Show something the AI still gets wrong too. If one of us plays the grandmother, say so on the screen.

### 5. Merge and submit

- Judges will open `main`, and it still has the old version. Merge this branch once you have tried it. `main` hasn't changed since the branch began, so nothing will conflict.
- The way to submit, and a form for teams, will be announced on the hackathon's Discord. Look there every day.

## Small jobs for the leaderboard

It is 10% of the score, and the judges' review is the other 90%. This is what the [hackathon page](https://www.sarvam.ai/year-end-hackathon) said on 25 December:

- **Commit to the public repo every day:** 5 points a day, and 15 more for all five days.
- **Send an update** with its form after each step. Our features really use Saaras, Sarvam 105B, Bulbul and Mayura. Don't tick Dictate, which only the test uses.
- **Post about it:** 4 points a post, up to five a day. Tag @SarvamAI and @SarvamForDevs, and add #SarvamYearEndHackathon.
- **Fill in the product feedback form:** 10 points. With computer voices, we found that:
  - with `keyterms`, Saaras wrote a listed word that nobody had said in 3 of 12 sentences with a sound-alike, and in none without the list
  - it also wrote a listed word for two seconds of hiss
  - transliterating the Tamil word முறம் gave "Method"

## What we don't do

- We don't call it training or fine-tuning. Each request carries a short list, and the model never changes.
- We don't present computer voices as a result, and we don't say that an elder has tried it until one has.
- We don't change the pass marks in PROTOCOL.md, whatever comes out.
- We don't send anyone's voice to Sarvam before they have agreed to it themselves.
- Keys, recordings and family words stay out of git and out of AI chats.

## Traps

- Once Sarvam has answered, nothing in that pilot or test can change. Run the command without `--go` first, which sends nothing and says what is missing.
- The pilot's words can't be used again in the final test, so keep ten good ones aside for it.
- After the freeze, leave PROTOCOL.md, `run.py`, `score.py`, `lexicon.py` and `experiment/lists/` alone until the final test has been scored. If they change, the runner refuses to send, and the result no longer counts.
- `experiment.probe --go` would pay for the live check again, up to ₹5, because your computer can't see what we already paid for. The answers are in [capabilities.json](experiment/results/capabilities.json).

## Still undecided

- **Who is the second voice** for the final test.
- **Whether to ask Saaras a third time** when its answers with and without the list differ. In the live check that cut the words nobody said from 3 to 1, but lost 2 of the 23 right ones. Decide before the freeze.
- **Who checks the spoken lines.** The app speaks Telugu, Hindi, Tamil and Bengali from `guide.py`, and no fluent speaker has checked them. Check at least the language in the video.
