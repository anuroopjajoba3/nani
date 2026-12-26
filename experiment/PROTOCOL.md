# Does the AI learn Nani's words?

Written on 2026-12-25, before any recording for this test was made. The rules below do not change once results are seen. Any correction goes in the change log at the end, with its date and reason.

## The question

After someone teaches a word, does sending their approved words along with a recording help Saaras v4 write that word in a sentence it has never heard? And does it do so without writing the word where nobody said it, or getting other words wrong?

This is contextual speech recognition: each request carries a short list. The model is not trained or fine-tuned, and nothing stays in it afterwards.

## Who speaks

The two of us who built the app, each with words from our own family. The app is made for elders, but we have none who can record before the deadline. So this test can show whether the list works for two real adult voices. It can't show that it works for a grandparent, whose speech may be harder to hear. Wherever we give a result, we say whose voices it comes from.

We also know what the test is for, and that could help the list without our meaning it to. So:

- One of us asks a question, and the other answers in their own words. Nobody reads a sentence aloud.
- The one who didn't speak writes down what was said. If they can't, the speaker does it, listening to the recording.
- A recording is deleted or done again only for a noise, a slip of the tongue, because nobody can tell what was said, or because it has two taught words or an ending that isn't on the list. We count how often.
- Nobody looks at a transcript until every sentence of that test has been recorded and written down. After that, no recording or sentence changes.

## Three kinds of recording, never mixed

| Kind | Used for | Counts as a result? |
|---|---|---|
| Teaching | Finding words, spellings and forms | No. Hearing a word in the recording it came from proves nothing |
| Pilot, Saturday | Deciding whether to go on, and which script to send | No |
| Held-out, Sunday | The result | Yes |

No recording is used twice. No word from the pilot is used in the held-out test, so words cannot be picked because the list happened to fix them. `run.py` refuses to start if either rule is broken.

## Saturday: the pilot

One of us records 20 short sentences, each with one family word. Every recording is heard three times: without a list, with the speaker's words in their own script, and with them in Roman letters.

- **Go on** if at least one list recovers 3 or more words that plain listening missed.
- **Use the script** that recovers more. If they tie, use the speaker's own script.
- **Too easy:** if plain listening misses fewer than 6 of the 20, choose harder words (nicknames, village names, words made up at home) and run a new pilot.
- **Stop** otherwise. Build on the fallback in the last table.

Five more sentences have no family word, only a common one that sounds like one. They don't count towards this decision. They show whether the list also makes Saaras write a family word that nobody said, while the app can still be changed. In the check with computer voices it did so in 3 of 12 such sentences.

The pilot sends exactly the words that were said, so it shows the best the list can do. It is never quoted as a result.

## Freezing

`python -m experiment.run heldout --freeze` records a fingerprint (SHA-256) of this file, the code that runs and scores the test, the word lists, the chosen script, the number of sentences for each word and both speakers' taught words. That file is committed before anyone records a test sentence. The words themselves stay private, because nicknames are personal. `run.py` will not send held-out recordings if anything has changed since.

## Sunday: the held-out test

Both of us, 10 taught words each.

- **With a taught word:** two or three new sentences for each word, so 40 or 60 in all. The freeze fixes which of the two. Half use the word with an ending, such as రోట్లో for రోలు.
- **Without one:** 40 new sentences. At least 10 contain a common word that sounds like a taught one, such as రోజు for రోలు.

What was said is written down before anyone sees a transcript. Whether a taught word is in a sentence comes from what was written down, not from the plan.

| Arm | What is sent | What it tells us |
|---|---|---|
| Standard | No list | Where Saaras starts |
| Regional | 50 old household words, the same for everyone, in `lists/` | Whether any sensible list would do |
| Family | The speaker's own 10 words, two forms each at most | The claim itself |
| Decoy | As many unrelated words as the family list has | The harm a list does by itself |
| Dictate | Dictate with the family words, and the mishearings seen while teaching | The backup method |

All Saaras arms use `saaras:v4`, `transcribe` and the speaker's language. Dictate uses `dictate-v1-2026-11-04` with the `light` preset, which keeps every word. Requests go out in a shuffled order (seed 2026), so a slow minute affects every arm alike.

## Scoring

- **Heard:** the word is in the transcript, in the form that was said or in another spelling listed for that form before the freeze. Spaces and punctuation are ignored, and two spellings of the same sounds, such as పెళ్ళి and పెళ్లి, count as one (`lexicon.py`). A different ending does not count unless it was listed.
- **Recall:** sentences where the taught word was heard, out of those where it was said.
- **False insertion:** a taught word written in a sentence where nobody said it.
- **Precision:** correct uses of taught words, out of all the times one was written.
- **Other-word error rate:** word errors on everything except the taught word, so fixing that word cannot hide harm to the rest. Not compared for Dictate, which rewrites its text.
- **Extra wait:** how much later the answer with the list arrives. The app asks both ways at once, so this is the larger of zero and the difference.
- **Cost:** seconds of audio at Sarvam's published price, before GST. The real credits used are read from the dashboard before and after.

## Pass marks

| Measure | Mark |
|---|---|
| Recall, family against standard | At least 20 points higher, with p < 0.05 |
| The same, counted by word | More words improve than get worse, with p < 0.05. With none worse, that takes 6 of the 20 |
| False insertions, family | At most 1 in the 40 sentences without a taught word |
| Other-word error rate, family against standard | At most 1 point worse |
| Extra wait | Under 1 second for 9 in 10 recordings |
| Family against regional | At least 10 points higher, or we do not say "family-specific" |

If standard Saaras already hears 85% of the taught words, there is no room to improve, and we say so instead of claiming anything.

## Statistics

Every recording goes through every arm, so the comparison is paired. Both p-values come from the exact two-sided McNemar test, which looks only at the sentences (or words) where the two arms differ. A word improves if more of its sentences are heard with the list than without.

Uncertainty is reported beside every figure: Wilson 95% intervals for recall and precision, an exact 95% upper limit for false insertions, and 95% intervals for differences from 10,000 bootstrap samples that draw whole words, because sentences about one word are not independent.

**Power, and what it assumes.** `python -m experiment.power` prints these figures. They assume recall really rises from 50% to 70%, that 2% of the words already heard get lost, and:

| Sentences | Check | Every sentence independent | For half the words, all sentences behave alike |
|---|---|---|---|
| 40 (two for each word) | By sentence | 77% | This check assumes independence |
| 40 (two for each word) | By word | 71% | 47% |
| 60 (three for each word) | By sentence | 95% | This check assumes independence |
| 60 (three for each word) | By word | 91% | 67% |

So a true improvement can still fail this test, and three sentences for each word are much better than two. We are two people, and neither of us is an elder: the result describes these recordings, not every family.

**Repeats.** Ten recordings with a taught word, drawn with seed 2026, go through the standard and family arms twice more. The first answer is the one scored. We report how often the taught word changed between identical requests.

## When something goes wrong

- A request gets four attempts. If it still fails, that sentence is left out of every arm.
- A sentence is dropped only if nobody can tell what was said, before any transcript is seen. Dropped sentences are counted in the report.
- Either of us can take back our yes at any time, even after Sarvam has answered. Everything of that speaker is then deleted.
- If more than 5% of the sentences that these rules ask for are missing or got no answer, for whatever reason, the pilot decides nothing and the held-out test makes no claim.

## What we say in each case

| Result | What we say | In the app |
|---|---|---|
| Every mark is met | "In recordings of ourselves, Saaras heard N of M family words with the speaker's list, and K without it. No elder has been tested yet" | Nothing changes |
| The list misses its marks, and Dictate gains 20 points with p < 0.05 and at most 1 false insertion | "In recordings of ourselves, Dictate spelled the family words right. No elder has been tested yet" | Dictate corrects, and the raw transcript stays the record |
| Neither | "The list didn't pass. In recordings of ourselves, Saaras heard N of M family words with it, and K without it" | The AI's side of the card shows the misses, and we publish the table |

## Privacy

- Nobody's recording is sent before they have agreed to it themselves, and before the Sarvam account is set to keep nothing and not to train on it.
- Recordings, sentences, words and raw responses stay in `data/experiment/`, which git ignores. Only counts, percentages and fingerprints are published.
- Synthetic voices may be used to test the code. They are marked as synthetic and never count as results.

## Change log

- 2026-12-25, before the freeze: the first line used to say "before any live recording was sent to Sarvam". The app had already been tried with computer voices, so it now says exactly what is true.
- 2026-12-25, before the freeze: when neither method works, we now give the counts. The old line, "The AI still can't hear these words", would be wrong if the list helped but wrote words that nobody said.
- 2026-12-25, before the freeze and before any real voice was recorded: the speakers are now the two of us. The plan was two elders, but we have none who can record before the deadline. "Who speaks" is new, "elder" became "speaker" wherever it meant the person recorded, and what we say in each case now names whose voices they are. The numbers of words and sentences, the ways of listening, the pass marks and the statistics are the same.
- 2026-12-25, before the freeze: nothing is sent until the Sarvam account is set to keep nothing. Only training was mentioned before.
- 2026-12-25, before the freeze: three gaps closed. The rules didn't say what happens to a sentence with two taught words or with an ending that isn't on the list, so it is now done again. The choice of two or three sentences for each word was to be fixed "before the freeze", and is now written down by it. And if a second pilot is needed, the words of the first one can't be used in the held-out test either.
- 2026-12-25, before any pilot recording: five sentences without a family word were added to the pilot. The rules for going on are the same.
- 2026-12-25, before the freeze: the 5% limit only counted requests that failed, so a test with half its sentences could still have passed. It now counts every sentence that these rules ask for. We also wrote down that either of us can take back our yes at any time. The pass marks are the same.
