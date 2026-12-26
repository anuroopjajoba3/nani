# Saturday's pilot: collecting the recordings

This explains how to collect what [PROTOCOL.md](PROTOCOL.md) asks for. It changes none of the rules. If the two ever disagree, the protocol wins.

You need one elder, a fluent speaker of their language who can write it, a phone, and this Mac. The elder can be any older relative, yours or a friend's, and doesn't have to be with you. Section 4 says how to do it [from far away](#from-far-away).

## 1. Before anyone records

Do these in order. The runner refuses a real voice until 2 and 4 are done.

1. **Change two settings in the Sarvam account.** Only its Owner can. They only cover what you send afterwards, so do this first.
   - **Settings → Organisation → General:** switch off **Model training** ([Sarvam's FAQ](https://docs.sarvam.ai/api/platform/faq)). Otherwise its [privacy policy](https://www.sarvam.ai/privacy-policy) lets it train on what you send.
   - **Settings → Workspace → Data policy:** under Product overrides, turn on **Model APIs** and pick **No retention** ([Sarvam's guide](https://docs.sarvam.ai/api/platform/data-retention)). Until someone picks a period, Sarvam keeps everything.
2. Write `SARVAM_TRAINING_OFF=yes` and `SARVAM_NO_RETENTION=yes` in `.env`.
3. **Choose an elder who can decide for themselves.** If they might not follow or remember what they agreed to, choose someone else.
4. **Ask them**, in their own language. Say all of this in your own words:
   - We're making an app that keeps the words families use. We want to test whether a computer can write yours.
   - We'll record about 25 short sentences.
   - We send them to a company called Sarvam, whose computer writes down what you say. We have set it not to keep them and not to learn from them, but we can't check that ourselves.
   - Apart from Sarvam, only our team and the person who writes the sentences down will have them. We won't post them anywhere or use them in our video.
   - You can stop at any time, and we'll delete everything we have if you ask.

   Then ask, "Is that all right?" Record your question and their answer. Unless it is a clear yes, stop here. The date goes in `speakers.csv` in step 6.

Make the folder. It is private: git ignores everything in `data/`, and a Mac leaves it out of iCloud.

```bash
.venv/bin/python -m experiment.run pilot --init
```

Keep the recorded yes in `data/experiment/pilot/consent/`. It is never sent.

**Keep their words out of AI chats too.** They agreed to Sarvam and to nobody else, so don't paste the words or sentences into a chat, or let an AI open this folder. What the commands print is safe to share. It has counts, file names and row numbers, and never a word.

## 2. Choose 20 words

Take words that this family uses and strangers wouldn't know:

- pet names and nicknames
- names of villages, fields, wells and houses
- words made up at home
- old names for tools, food and games that only their area uses

Choose hard ones. If Saaras already hears 15 or more of the 20 without help, the pilot doesn't count and has to be done again. With a Telugu elder, pick especially unusual words: with a computer voice, Saaras already wrote every Telugu word right.

- **Keep ten more words aside for Sunday** if this elder records then too. A word from the pilot can't be used again.
- If 20 are hard to find, ten words in two sentences each also work: once as the word is, once with an ending.
- Leave out surnames, addresses, and anything that would embarrass someone. The words are sent to Sarvam.
- Leave out the words from the live check, because we already know how Saaras writes them: రోలు, గుల్లిమామ, తిరగలి, రోకలి, విసనకర్ర, గంగాళం, सिलबट्टा, लुटपुटिया, चकिया, ओखली, मूसल, बटलोई, முறம், குல்லிமாமா, அம்மிக்கல், உலக்கை, திருகை, குதிர், জাঁতা, টুংরিবাবা, ঢেঁকি, কুলো, শিলনোড়া, হামানদিস্তা.

## 3. Plan the sentences

**Twenty with a family word.** One family word in each, said once, in a sentence of 4 to 10 words. In about half of them the word has an ending, such as రోట్లో for రోలు.

**Five without one.** Each has a common word that *sounds like* a family word, such as రోడ్డు (road) for రోలు (mortar). In the live check, the list made Saaras write the family's word in 3 of 12 such sentences. These five don't count towards Saturday's decision. They show whether it also happens with a real voice, while the design can still change.

Don't write lines for the elder to read, because reading sounds different from talking. Ask something that needs the word in the answer, such as "Where did your mother grind the chutney?"

## 4. Record

- Use a quiet room, with the fan and the TV off. Put the phone on a table, about 20 to 30 cm from the elder.
- Make one recording for each sentence. Press record, wait a second, let them speak, wait a second, and stop.
- Only the elder should be heard. Ask your question before you press record, and don't say the word yourself just before, or they may copy you.
- Don't trim or clean the sound. If they say it differently, that's fine: write down what they really said. If you do it over, keep only the new one.
- Anything from half a second to 30 seconds can be used.

Name the files `s01` to `s20`, and `x01` to `x05` for the five without a family word. Never use a real name.

**iPhone, Voice Memos:** AirDrop them to the Mac, put them in `Downloads/pilot`, name them there, and convert them all at once:

```bash
for f in ~/Downloads/pilot/*; do afconvert -f WAVE -d LEI16@16000 -c 1 "$f" "data/experiment/pilot/audio/$(basename "${f%.*}").wav"; done
```

**WhatsApp voice notes:** save them on the Mac and put them in `data/experiment/pilot/audio/` as they are.

### From far away

An elder in another city or country can do all of this with WhatsApp voice notes.

1. **Call them first.** Find the 20 words together, by asking what they say at home that a stranger wouldn't understand.
2. **Ask for their yes.** Send the points from section 1 as a voice note in their own language, ending with "Is that all right?" They answer with a voice note too. Save both in `consent/`.
3. **Send one question at a time**, without saying the word in it. They answer each one with a single voice note, from a quiet room.
4. **Save each note on this Mac** and name it as above. Voice notes don't need converting.

## 5. Write down what was said

The fluent speaker listens to each recording and writes it word for word, **before anyone sees what Sarvam wrote**. Use the elder's script, keep the endings they really used, and correct nothing. If the speaker can't tell what was said, leave that recording out and note that you did.

## 6. Fill in the three tables

They are in `data/experiment/pilot/`, and Excel opens them. Save each one with File → Save As, in the same folder, in the format **CSV UTF-8 (Comma delimited)**. A plain CSV loses the letters. Excel may turn the date into 12/26/26, which is fine. Don't use OneDrive or an online spreadsheet, because the words are private.

**`speakers.csv`** has the date they said yes. Write `e1`, never a name. The languages are `te-IN`, `hi-IN`, `ta-IN` and `bn-IN`.

```
speaker,language,consent
e1,te-IN,2026-12-26
```

**`words.csv`** has a row for the word itself, and a second row if it had an ending in the sentence.

```
speaker,word,spelling,accept,roman,sounds_like
e1,రోలు,రోలు,,rolu,
e1,రోలు,రోట్లో,,rotlo,
```

- `roman` is how the family would type it in English letters. Every row needs it.
- `accept` is for other right ways to write the same form, with semicolons between them. It can be empty.
- `sounds_like` stays empty on Saturday.

**`sentences.csv`** has a row for each recording. `said` is the spelling from `words.csv` that was spoken, letter for letter. It stays empty for the five without a family word. Leave commas out of the sentences.

```
file,speaker,said,reference
s01.wav,e1,రోట్లో,మా అమ్మ రోట్లో పచ్చడి నూరేది
x01.wav,e1,,మా మామయ్య రోడ్డులో పచ్చడి అమ్మేవాడు
```

## 7. Check, then send

This sends nothing. It names the first file or row that is wrong, or else shows the price. For 25 recordings of five seconds that is about ₹3.06, or ₹3.61 with GST.

```bash
.venv/bin/python -m experiment.run pilot
```

This sends each recording three times: without a list, with the words in the elder's script, and with them in English letters. If it stops halfway, run it again. Nothing is paid for twice.

```bash
.venv/bin/python -m experiment.run pilot --go --budget 5
```

```bash
.venv/bin/python -m experiment.score pilot
```

## 8. Read the result

| `decision` | What it means | What to do |
|---|---|---|
| `go on` | A list recovered at least 3 words that Saaras missed without it | Get Sunday's words ready, and freeze them with the `script` it names |
| `too easy` | Saaras missed fewer than 6 of the 20 without a list | Choose harder words and do a new pilot |
| `stop` | The list didn't help enough | Build on the fallback in the protocol |
| `not finished` | Some recordings have no answer yet | Run it with `--go` again |

Then look at `false_insertions`, once for each way of listening. It says in how many of the five extra sentences a family word was written that nobody said. If the lists have more than `standard`, decide before the freeze whether to change how the app uses the list. The pass marks stay as they are.

`sentences_scored.csv` shows what was written for every sentence. It is private, like everything else in this folder. The pilot is never quoted as a result.

## 9. Afterwards

- If the elder changes their mind, delete everything that day: `data/experiment/pilot`, `Downloads/pilot`, the recordings on the phone (Voice Memos also keeps them under Recently Deleted) and any voice notes in WhatsApp. Then empty the Trash. Sarvam's privacy policy says how to ask it to delete anything it still has.
- Don't send the recordings or the tables to anyone, and don't put them in a shared drive.
- For Sunday you need two elders, each with ten new words, and a yes from both. Three sentences for each word are much better than two.
