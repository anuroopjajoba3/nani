"""Who agreed to be recorded. The elder decides about the elder's voice and the grandchild about their own.

The pages only ask. What counts is kept here, and every request that hears someone, or sends on what they said, is
checked against it. Either of them can stop the elder's recordings, but only the elder can start them again:

- on their own page, or
- aloud on a call, after the question was played there. The grandchild then passes the answer on.

The grandchild knows the link to the elder's page too, and is the only witness of what is said on a call. So:

- if the elder stopped it on their own page, only that same browser can start it again,
- if the elder said no on a call, that no holds for the rest of the day, whoever asks and however it is answered.
"""
import hashlib
import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException

COOKIE = "nani_browser"
ASKED_WITHIN = timedelta(minutes=10)  # a spoken answer belongs to a question that was played just before
NO_HOLDS = timedelta(hours=12)


class NotAgreed(HTTPException):
    """who has not agreed: the "elder" or the grandchild ("kid")."""

    def __init__(self, who, text):
        super().__init__(403, text)
        self.who = who


def family_now(con, family_id):
    """It is read anew each time, because somebody may have changed their mind while a recording was on its way."""
    family = con.execute("SELECT * FROM families WHERE id=?", (family_id,)).fetchone()
    if not family:
        raise HTTPException(404, "This family no longer exists.")
    return family


def check(con, family_id, *who):
    """Goes on only if each of them agrees now."""
    family = family_now(con, family_id)
    elder = family["elder_name"]
    if "elder" in who and not family["consent_at"]:
        raise NotAgreed("elder", f"Recording {elder} was stopped, and {elder} has not agreed to it again." if family["stopped_by"]
                        else f"Nobody has agreed to be recorded in this sample family. To try it with your own voice, press Call {elder} "
                             "and play both sides." if family["sample"]
                        else f"{elder} has not agreed to be recorded yet.")
    if "kid" in who and not family["kid_consent_at"]:
        raise NotAgreed("kid", "You have not agreed to your own voice being recorded yet.")


def ago(then, now):
    return datetime.fromisoformat(now) - datetime.fromisoformat(then)


def mark(browser):
    return hashlib.sha256(browser.encode()).hexdigest() if browser else None


def obstacle(family, is_elder, browser, now):
    """Why recording the elder cannot start again here and now, whatever anybody answers. None if it can."""
    elder, more = family["elder_name"], " To go on trying, open a new sample family on the first page." if family["sample"] else ""
    if family["stopped_by"] == "page" and not is_elder:
        return f"{elder} stopped the recording on their own page. Only {elder} can start it again, on that same page and phone.{more}"
    if family["stopped_by"] == "page" and mark(browser) != family["stopped_browser"]:
        return f"{elder} stopped the recording on another phone or browser. It can only be started again there.{more}"
    if family["stopped_by"] == "call" and ago(family["stopped_at"], now) < NO_HOLDS:
        return f"{elder} said no on a call. That holds for the rest of the day, so ask again another day.{more}"
    return None


def asked(con, family_id, now):
    """The question was just played on a call."""
    con.execute("UPDATE families SET consent_asked_at=? WHERE id=?", (now, family_id))


def answer(con, family, yes, on_call, browser, now):
    """Keep a yes or no to recording the elder. family says whose link was used. Gives back a new mark for the browser
    in which the elder stopped it, or None."""
    con.execute("BEGIN IMMEDIATE")  # so a recording that is being saved comes either before this or after it
    is_elder, elder = family["role"] == "elder", family["elder_name"]
    family = family_now(con, family["id"])
    if yes:
        if not is_elder and not on_call:
            raise HTTPException(403, f"Only {elder} can agree to be recorded.")
        if reason := obstacle(family, is_elder, browser, now):
            raise HTTPException(403, reason)
        if not is_elder and not (family["consent_asked_at"] and ago(family["consent_asked_at"], now) < ASKED_WITHIN):
            raise HTTPException(403, f"First play the question to {elder}, so that {elder} can answer it.")
        con.execute("UPDATE families SET consent_at=?, consent_how=?, consent_asked_at=NULL, stopped_at=NULL, stopped_by=NULL, "
                    "stopped_browser=NULL WHERE id=?", (now, "page" if is_elder else "call", family["id"]))
        return None
    by = "page" if is_elder else "call" if on_call else "grandchild"
    if family["stopped_by"] == "page" or family["stopped_by"] == "call" and by == "grandchild":
        return None  # a no of the elder's own is never replaced by a weaker one
    fresh = None
    if is_elder and not browser:
        fresh = browser = secrets.token_urlsafe(16)
    con.execute("UPDATE families SET consent_at=NULL, consent_how=NULL, consent_asked_at=NULL, stopped_at=?, stopped_by=?, "
                "stopped_browser=? WHERE id=?", (now, by, mark(browser) if is_elder else None, family["id"]))
    return fresh


def for_myself(con, family, yes, now):
    """The grandchild's yes or no to their own voice being recorded."""
    con.execute("UPDATE families SET kid_consent_at=? WHERE id=?", (now if yes else None, family["id"]))
