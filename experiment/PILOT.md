# Saturday's pilot: collecting the recordings

This explains how the two of you collect what [PROTOCOL.md](PROTOCOL.md) asks for. It changes none of the rules. If the two ever disagree, the protocol wins.

For the pilot, one of you records 25 short sentences. The other asks the questions, in the same room or on the phone. On Sunday you both record.

Run every command here in the project's folder.

## 1. Change two settings in the Sarvam account

Only its Owner can. They only cover what you send afterwards, so do this first.

- **Settings → Organisation → General:** switch off **Model training** ([Sarvam's FAQ](https://docs.sarvam.ai/api/platform/faq)). Otherwise its [privacy policy](https://www.sarvam.ai/privacy-policy) lets it train on what you send.
- **Settings → Workspace → Data policy:** under Product overrides, turn on **Model APIs** and pick **No retention** ([Sarvam's guide](https://docs.sarvam.ai/api/platform/data-retention)). Until someone picks a period, Sarvam keeps everything.

When both are done, write that down. Nobody's voice is sent before this.

```bash
printf '\nSARVAM_TRAINING_OFF=yes\nSARVAM_NO_RETENTION=yes\n' >> .env
```

## 2. Open the recording page

```bash
.venv/bin/python -m experiment.record pilot
```

It opens in your browser, records with this Mac's microphone, and fills in the tables that the test reads. Nothing is sent from it. If it stops, the same command opens it again with everything still there.

What you record stays in `data/experiment/pilot`. Git ignores that folder, and a Mac leaves it out of iCloud, so there is no other copy of it.

**Keep the words out of AI chats too.** You agree to Sarvam and to nobody else, so don't paste the words or sentences into a chat, or let an AI open that folder. What the commands print is safe to share. It has counts, file names and row numbers, and never a word.

## 3. Agree

The speaker chooses their language, reads what will happen to the recordings, and ticks the box. Each of you can only agree for yourself. If your friend speaks from somewhere else, ask for their yes in a message, and keep it.

Unticking the box later deletes everything of theirs from this Mac.

## 4. Choose 20 words

Take words that the speaker's family uses and strangers wouldn't know:

- pet names and nicknames
- names of villages, fields, wells and houses
- words made up at home
- old names for tools, food and games that only their area uses

Choose hard ones. If Saaras already hears 15 or more of the 20 without help, the pilot doesn't count and has to be done again. In Telugu, pick especially unusual words: with a computer voice, Saaras already wrote every Telugu word right.

- **Each of you keeps ten more words aside for Sunday.** A word from the pilot can't be used again.
- If a word will have an ending in its sentence, write that form too, such as రోట్లో for రోలు. Do this for about half of them.
- If 20 are hard to find, ten words in two sentences each also work: once as the word is, once with an ending.
- The page writes each word in English letters by rule. Correct it to how your family would type it.
- Leave out surnames, addresses, and anything that would embarrass someone. The words are sent to Sarvam.
- The page refuses the words from the live check, such as రోలు and सिलबट्टा, because we already know how Saaras writes them.

The page explains how to type in each language on a Mac.

## 5. Record 25 sentences

**Twenty with a family word.** One family word in each, said once, in a sentence of 4 to 10 words.

**Five without one.** Each has a common word that *sounds like* a family word, such as రోడ్డు (road) for రోలు (mortar). In the live check, the list made Saaras write the family's word in 3 of 12 such sentences.

- Use a quiet room, with the fan and the TV off, and sit close to the Mac.
- The first time, the browser asks for the microphone. Press **Allow**. Play back your first recording before you make the rest.
- The one who isn't speaking asks something that needs the word in the answer, such as "Where did your mother grind the chutney?" They don't say the word themselves, or you may copy them.
- Don't read a sentence aloud, and don't plan it word for word. Reading sounds different from talking.
- Ask first, then press **Record**. Wait a second, answer, wait a second, and press **Stop**. Only the speaker should be heard.
- If it comes out differently than you expected, that's fine. Write down what was really said.
- Delete a recording only for a noise, a slip of the tongue, two family words, an ending that isn't listed, or because nobody can tell what was said. The page counts how many you delete, and the result says so.

**If the speaker is somewhere else,** they answer each question with one WhatsApp voice note. Save the notes on this Mac and press **Add voice notes**. You can add many at once. Recordings from an iPhone's Voice Memos work too.

## 6. Write down what was said

Do this for every sentence **before anything is sent**. The one who didn't speak does it, if they can. Play the recording and type it word for word, with the endings that were really used, and correct nothing. Don't dictate it, because then another computer decides what was said.

The page finds the family word in what you typed. If it sees an ending that isn't in the list, it asks you about it.

## 7. Check, then send

The last part of the page says what is still missing, and then the price. For 25 recordings of five seconds that is about ₹3.06, or ₹3.61 with GST.

This sends each recording three times: without a list, with the words in the speaker's script, and with them in English letters. It refuses while a sentence is missing, because nothing can be added once Sarvam has answered. If it stops halfway, run it again. Nothing is paid for twice.

```bash
.venv/bin/python -m experiment.run pilot --go --budget 5
```

After this, nothing in the pilot can be changed, because a sentence could be made to fit what Sarvam wrote.

```bash
.venv/bin/python -m experiment.score pilot
```

## 8. Read the result

| `decision` | What it means | What to do |
|---|---|---|
| `go on` | A list recovered at least 3 words that Saaras missed without it | Get Sunday's words ready, and freeze them with the `script` it names |
| `too easy` | Saaras missed fewer than 6 of the 20 without a list | Choose harder words, and start a new pilot with `--again` |
| `stop` | The list didn't help enough | Build on the fallback in the protocol |
| `not finished` | Some recordings are missing or have no answer yet | Run it with `--go` again |

This puts a pilot that was too easy aside, so that a new one can start:

```bash
.venv/bin/python -m experiment.run pilot --again
```

Then look at `false_insertions`, once for each way of listening. It says in how many of the five extra sentences a family word was written that nobody said. If the lists have more than `standard`, decide before the freeze whether to change how the app uses the list. The pass marks stay as they are.

`sentences_scored.csv` shows what was written for every sentence. It is private, like everything else in this folder. The pilot is never quoted as a result.

## 9. Afterwards

- Don't send the recordings or the tables to anyone, and don't put them in a shared drive.
- If either of you takes back your yes, untick the box that day. That deletes what is on this Mac. Voice notes in WhatsApp, files in Downloads and backups in Time Machine have to be deleted by hand, and then the Trash emptied. Sarvam's privacy policy says how to ask it to delete anything it still has.
- For Sunday, open the page with `heldout` instead of `pilot`. You each enter ten new words, the words are frozen, and only then does anyone record. Three sentences for each word are much better than two.

## If an elder can record after all

That would be a test of its own, with its own rules written down first. Choose someone who can decide for themselves, and ask in their own language. Say all of this in your own words:

- We're making an app that keeps the words families use. We want to test whether a computer can write yours.
- We'll record some short sentences.
- We send them to a company called Sarvam, whose computer writes down what you say. We have set it not to keep them and not to learn from them, but we can't check that ourselves.
- Apart from Sarvam, only the two of us will have them. We won't post them anywhere or use them in our video.
- You can stop at any time, and we'll delete everything we have if you ask.

Then ask, "Is that all right?" Record your question and their answer. Unless it is a clear yes, stop there.
