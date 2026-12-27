# Handover, 27 December 2026

Delete this file before the final submission.

**Deadline: Tuesday 29 December, 1:30 PM US Eastern (midnight in India, as 30 December begins).**

The branch `fix/release-blockers` starts from the last commit on `main` (`4bf03a7`). It keeps everything that was built there: Vercel, Postgres, the sample family and the live call. It changes how safe they are.

| Part | What is different now | Where |
|---|---|---|
| Her yes | Only a clear yes counts, and on a call the grandchild confirms that it was hers | `answers.py`, `live.py` |
| Permission | Nobody is recorded before they are asked, not in the sample family either. Her no can't be undone by the grandchild, and it ends a call that is going on | `consent.py`, `app.py` |
| Money | Every request to Sarvam is priced and counted before it leaves, and stops at a limit | `budget.py`, `sarvam.py` |
| Broken connections | A call goes over to a new connection before Vercel ends the old one. If a line breaks, no finished sentence is lost or doubled | `calls.py`, `live.py`, `static/live.js` |
| First look | The sample family leads through the idea in three steps. New README and diagram | `static/card.js`, `docs/` |

## First of all, before this branch is pushed

Vercel watches this repo. It builds a test copy of every branch that is pushed, and puts `main` online by itself.

1. **Switch Sarvam off on the version that is online.** In Vercel, set `NANI_DAILY_LIMIT` to `0` for Production and redeploy. Nothing is recorded or sent any more, and the sample family can still be read. We tried this with that version on our own computer.
2. **Copy the database.** In Neon, make a branch of it, as a copy to go back to. The test copy may use the same database as the version online, and it adds our new tables and columns when it starts. The version online can live with them. We tried that too.
3. **Say what isn't pushed yet.** The branch changes `app.py`, `live.py`, `sarvam.py`, `storage.py`, `store.py`, `sample_family.py`, most of `static/`, the tests, the README and `.env.example`. If you have work in any of them, push it to a branch of its own, and we'll put the two together.

## Put it online

1. In the Sarvam account, Model training has to be off and Model APIs on No retention. Then set `SARVAM_TRAINING_OFF` and `SARVAM_NO_RETENTION` to `yes` in Vercel.
2. Look at the test copy. Vercel writes its address into the pull request, and unless you changed that, only you can open it. Look at the first page, the sample family, `/test`, and that the call page asks for Nani's permission and then for yours.
3. Remove `NANI_DAILY_LIMIT` again, or the new version refuses everything too. Without other settings, it spends at most ₹150 a day and ₹500 in all. The README lists the settings.
4. Merge. That puts it online at once. Do it soon after the push, because the commits and tests show what is wrong with the version that is online now, and the repo is public.
5. Have one call of five minutes between the two of us, for about ₹7 to ₹10. **The new call has never met the real Sarvam, only a stand-in.** Watch for three things:
   - after 3½ to 4 minutes the page changes its connection, and nobody notices
   - every sentence is in the story afterwards, once
   - "Nani wants to stop being recorded" ends the call at once
6. Compare what the app counted with Sarvam's own dashboard. The README has the query, under "What it can cost".

If something is wrong, choose the older deployment in Vercel and set `NANI_DAILY_LIMIT` to `0` again. It works with the same database. We tried going there and back, with SQLite and with Postgres.

## Until Tuesday

- **One real family call.** [docs/family-call.md](docs/family-call.md) goes through it. If no elder can do it, one of us plays her, and we say so.
- **The spoken lines.** Nobody fluent has checked the Telugu, Hindi, Tamil and Bengali in `guide.py`. Check at least the language of the video.
- **The test of the word list,** if there are voices for it. The pilot needs one voice, 25 sentences and about ₹3.61. [PILOT.md](experiment/PILOT.md) explains it. The final test needs two voices, 40 to 50 sentences each, and ₹21 to ₹26. If there is no second voice by Sunday evening, skip it. `/test` already says that it hasn't been run.
- **The video.** The one in `docs/` shows an old version. The storyboard for the new one is not in this public repo, so ask me for it.
- **Submit.** The way to do it will be announced on the hackathon's Discord. For the leaderboard, commit to the public repo every day, send an update after each step, and fill in the product feedback form.

## What we don't do

- We don't call it training or fine-tuning. Each request carries a short list, and the model never changes.
- We don't present computer voices as a result, and we don't say that an elder has tried it until one has.
- We don't change the pass marks in PROTOCOL.md, whatever comes out.
- We don't send anyone's voice to Sarvam before they have agreed to it themselves.
- Keys, recordings and family words stay out of git and out of AI chats.

## Traps

- With the real key in `.env`, the app on your computer spends real money too. For a look around, start it with `SARVAM_API_KEY="" .venv/bin/uvicorn app:app`.
- Once Sarvam has answered, nothing in that pilot or final test can change. Run the command without `--go` first, which sends nothing and says what is missing.
- After the freeze, leave PROTOCOL.md, `run.py`, `score.py`, `lexicon.py` and `experiment/lists/` alone until the final test has been scored. If they change, the result no longer counts.
- If anyone but the two of us speaks in the test, change "Who speaks" in PROTOCOL.md and add a line to its change log **before** the freeze.
