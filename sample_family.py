"""A ready-made family, so a visitor can try the app without recording anything. The app and Sarvam really produced all
of it, from recordings of a Sarvam voice. See sample/make.py."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

FILE = Path(__file__).parent / "sample" / "family.json"
# Which table each number points to. A copy gets new numbers, so these have to follow.
LINKS = {
    "prompts": {}, "stories": {"prompt_id": "prompts"},
    "words": {"story_id": "stories", "prompt_id": "prompts", "answer_id": "stories"},
    "spellings": {"word_id": "words"}, "vocabularies": {},
    "listens": {"story_id": "stories", "vocabulary_id": "vocabularies"},
    "tries": {"word_id": "words", "story_id": "stories", "vocabulary_id": "vocabularies"},
}
ABOUT = {"spelling": "spellings", "form": "spellings", "try": "tries"}  # any other prompt is about a word


def fill(con, family_id):
    """Copy the sample into a new family, as if its last story was told an hour ago."""
    rows = json.loads(FILE.read_text(encoding="utf-8"))
    last = max(datetime.fromisoformat(s["created"]) for s in rows["stories"])
    wait = datetime.now(timezone.utc) - timedelta(hours=1) - last
    new = {table: {} for table in LINKS}

    def moved(row):
        return {k: (datetime.fromisoformat(v) + wait).isoformat(timespec="seconds")
                if v and (k == "created" or k.endswith("_at")) else v for k, v in row.items()}

    # Nobody has agreed to anything yet: a visitor who only looks around has not agreed to be recorded.
    con.execute("UPDATE families SET sample=1 WHERE id=?", (family_id,))
    for table, links in LINKS.items():
        for row in map(moved, rows[table]):
            old = row.pop("id")
            row |= {column: new[to][row[column]] for column, to in links.items() if row[column]}
            if "family_id" in row:
                row["family_id"] = family_id
            if table == "prompts":  # these point forward, to rows that are not copied yet
                row |= {"about": None, "story_id": None}
            if row.get("question"):
                question = json.loads(row["question"])
                row["question"] = json.dumps(question | {"prompt_id": new["prompts"][question["prompt_id"]]}, ensure_ascii=False)
            new[table][old] = con.execute(
                f"INSERT INTO {table} ({', '.join(json.dumps(c) for c in row)}) VALUES ({','.join('?' * len(row))})",
                tuple(row.values())).lastrowid
    for prompt in rows["prompts"]:
        if prompt["about"]:
            con.execute("UPDATE prompts SET about=? WHERE id=?",
                        (new[ABOUT.get(prompt["kind"], "words")].get(prompt["about"]), new["prompts"][prompt["id"]]))
