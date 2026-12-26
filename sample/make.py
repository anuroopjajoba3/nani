"""Makes the sample family with the real app and the real Sarvam APIs, so nothing in it is made up. Costs a few rupees.

    python -m sample.make FOLDER

FOLDER holds story.wav, answer.wav and story2.wav: three recordings of a Sarvam voice, never of a person. The result is
written next to this file: family.json, and the sounds it uses.
"""
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

HERE = Path(__file__).parent
WORD = "తిరగలి"
TABLES = {"families": "id=1", "prompts": "kind!='daily'", "stories": "1=1", "words": "status!='dismissed'",
          "spellings": "1=1", "vocabularies": "1=1", "listens": "1=1", "tries": "1=1"}


def main(folder):
    os.environ["NANI_DATA"] = tempfile.mkdtemp()  # apart from any real family
    os.environ.pop("DATABASE_URL", None)
    import app as nani
    nani.ACCOUNT_READY = True  # only computer voices are sent
    nani.background = ThreadPoolExecutor(max_workers=1)  # one job at a time, so a job of ours runs after all the others
    web = TestClient(nani.app)

    def ok(response):
        assert response.status_code == 200, response.text
        return response.json()

    kid = "/api/f" + ok(web.post("/api/families", json={"elder_name": "Nani", "elder_gender": "Female", "kid_name": "Ammu",
                                                        "language": "te-IN", "voice": "Female"}))["kid_link"][2:]
    elder = "/api/f" + ok(web.get(kid))["elder_link"][2:]
    ok(web.post(f"{elder}/consent", json={"yes": True}))

    def settled():
        nani.background.submit(int).result()
        return ok(web.get(kid))

    def tell(name, prompt_id=None):
        story = ok(web.post(f"{elder}/stories", files={"audio": (Path(folder) / name).read_bytes()},
                            data={} if prompt_id is None else {"prompt_id": str(prompt_id)}))["id"]
        family = settled()
        told = next(s for s in family["stories"] if s["id"] == story)
        assert told["status"] == "ready", told["error"]
        return family, told

    family, story = tell("story.wav")
    word = next((w["id"] for w in family["words"] if w["word"] == WORD), None)
    if not word:
        line = next(i for i, c in enumerate(story["captions"]) if WORD in c["native"])
        word = ok(web.post(f"{kid}/words", json={"story_id": story["id"], "line": line, "word": WORD}))["id"]
    ok(web.post(f"{kid}/words/{word}/ask", json={"word": WORD}))
    tell("answer.wav", next(p["id"] for p in ok(web.get(elder))["prompts"] if p["kind"] == "word"))
    for _ in range(12):
        waiting = [p for p in ok(web.get(elder))["prompts"] if p["kind"] in ("spelling", "form", "meaning")]
        if not waiting:
            break
        yes = waiting[0]["kind"] == "meaning" or waiting[0]["native"].startswith(WORD[:-1])
        print(waiting[0]["kind"], waiting[0]["native"], "yes" if yes else "no")
        ok(web.post(f"{elder}/prompts/{waiting[0]['id']}/answer", json={"yes": yes}))
    taught = next(w for w in settled()["words"] if w["id"] == word)
    assert taught["question"] and taught["meaning_ok_at"], taught
    time.sleep(2)  # the next recording must be later than the lesson, or it is no test
    tell("story2.wav")

    with nani.db() as con:
        rows = {t: [dict(r) for r in con.execute(f"SELECT * FROM {t} WHERE {where} ORDER BY id")]
                for t, where in TABLES.items()}
    for old in HERE.glob("sample-*.wav"):
        old.unlink()
    for table in ("prompts", "stories"):
        for row in rows[table]:
            name = f"sample-{table}-{row['id']}.wav"
            (HERE / name).write_bytes(nani.kept.read(row["audio"]))
            row["audio"] = name
    for row in rows["listens"]:
        row["request"] = None
    rows["families"] = [{"consent_at": rows["families"][0]["consent_at"]}]
    (HERE / "family.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
