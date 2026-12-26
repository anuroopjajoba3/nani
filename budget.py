"""What the app may ask of Sarvam, however many people use it, and from however many servers.

Every request to Sarvam goes through here just before it leaves, a repeated one too. The most it can cost is set aside
first, in the app's own database, and every ceiling is checked in that same step. So two servers that ask at the same
moment cannot both have the last rupee. Once a ceiling is reached nothing more is sent, and everything that is already
there can still be opened.

    python budget.py    shows what has been spent
"""
import hashlib
import hmac
import io
import ipaddress
import json
import math
import os
import re
import wave
from contextlib import suppress
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

import httpx

from sarvam import RUPEES_A_MINUTE, SarvamError

GST = 1.18
# Sarvam's other published prices, in rupees before GST. Checked on 2026-12-26.
A_THOUSAND_LETTERS = {"bulbul:v4-flash": 2.0, "bulbul:v3": 3.0, "/translate": 2.0, "/transliterate": 2.0}
A_MILLION_TOKENS = {"in": 10.0, "out": 25.0}
CHAT = "sarvam-105b-conversations"
INDIA = timezone(timedelta(hours=5, minutes=30))

# In rupees, GST included. Each can be changed in the app's settings, under the name on the left.
RUPEES = {"NANI_RUPEES_TOTAL": 500, "NANI_RUPEES_A_DAY": 150, "NANI_RUPEES_FAMILY": 40, "NANI_RUPEES_VISITOR": 50}
REQUESTS_A_DAY, REQUESTS_A_FAMILY = 5000, 800  # to Sarvam, repeats included
ACTIONS_EACH = 150  # what one family, or one internet address, can ask the app to do with Sarvam in a day
MINUTES_A_FAMILY, MINUTES_A_VISITOR = 45, 60  # of sound in a day, recorded or live
NEW_FAMILIES, NEW_FAMILIES_A_VISITOR = 2000, 30  # in a day. Every look at the sample makes one
BLOCK = 30  # seconds. A live call pays for its sound in advance, this much at a time

# For whom something is asked. Set once for each request, and handed on to the threads that work for it.
family = ContextVar("family", default=None)  # its number
visitor = ContextVar("visitor", default=None)  # a mark that stands for an internet address


class OverBudget(SarvamError):
    """A ceiling is reached, so nothing was sent. Asking again at once would not help."""


THERE = "Everything that is already here can still be opened."
FULL = {
    "total": f"Nani has used up what it may spend at Sarvam. {THERE}",
    "all": f"Nani has reached its limit for today. {THERE} Please come back tomorrow.",
    "family": f"This family has reached its limit for today. {THERE} Please come back tomorrow.",
    "visitor": f"This internet connection has reached its limit for today. {THERE} Please come back tomorrow.",
    "minute": "That was too often. Wait a minute, then try again.",
    "paused": f"Sarvam is switched off in this app at the moment. {THERE}",
    "unknown": "The app could not look up its limit, so nothing was sent. Try again in a minute.",
}


def today():
    return datetime.now(INDIA).date().isoformat()


def this_minute():
    return datetime.now(INDIA).strftime("%Y-%m-%dT%H:%M")


# ---- What a request costs ----

def unpack(request):
    """The fields of a request, and the recording in it if there is one."""
    body, kind = request.read(), request.headers.get("content-type", "")
    if "boundary=" not in kind:
        return json.loads(body or b"{}"), None
    fields, audio = {}, None
    for part in body.split(b"--" + kind.split("boundary=")[1].encode())[1:-1]:
        head, _, value = part.partition(b"\r\n\r\n")
        name, value = re.search(rb'name="([^"]+)"', head)[1].decode(), value[:-2]
        if b"filename=" in head:
            audio = value
        else:
            fields[name] = value.decode()
    return fields, audio


def seconds_of(audio):
    """How long a recording is. The app only ever sends WAV files, and of anything else the length can't be seen."""
    try:
        with wave.open(io.BytesIO(audio)) as w:
            return w.getnframes() / w.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError) as e:
        raise OverBudget("The length of that recording is not known, so it was not sent.") from e


def tokens(read, written):
    return (read * A_MILLION_TOKENS["in"] + written * A_MILLION_TOKENS["out"]) / 1e6


def price(path, fields, seconds=None):
    """The most a request can cost, in rupees before GST. One whose price is not known here is not sent."""
    model = "dictate-v1" if path == "/v2/dictate" else fields.get("model")
    if path in ("/speech-to-text", "/v2/dictate") and seconds is not None and model in RUPEES_A_MINUTE:
        return math.ceil(seconds) / 60 * RUPEES_A_MINUTE[model]
    if path == "/text-to-speech" and model in A_THOUSAND_LETTERS:
        return len(fields["text"]) * A_THOUSAND_LETTERS[model] / 1000
    if path in ("/translate", "/transliterate"):
        return len(fields["input"]) * A_THOUSAND_LETTERS[path] / 1000
    if path.endswith("/chat/completions") and model == CHAT and fields.get("max_tokens"):
        # A token is never less than a byte, and the model's own frame around the messages comes on top.
        return tokens(len(json.dumps(fields, ensure_ascii=False).encode()) + 300, fields["max_tokens"])
    raise OverBudget(f"The price of {path} is not known, so it was not sent.")


def micro(rupees):
    """In whole millionths of a rupee, with GST. Sums of fractions would drift."""
    return math.ceil(round(rupees * GST * 1e6, 3))


# ---- Who asks ----

def mark(address):
    """Stands for an internet address for one day, so that the address itself is never written down. A home with the
    newer kind (IPv6) has billions of them, so those count as one."""
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return "unknown"
    if ip.version == 6:
        ip = ip.ipv4_mapped or ipaddress.ip_network((ip, 64), strict=False).network_address
    secret = os.environ.get("SARVAM_API_KEY") or os.environ.get("DATABASE_URL") or "practice"
    return hmac.new(secret.encode(), f"{today()}|{ip}".encode(), hashlib.sha256).hexdigest()[:16]


class WhoAsks:
    """Notes where each request comes from. On Vercel that is in a header which Vercel writes itself, so a visitor
    cannot make one up. Anywhere else such a header proves nothing, and the connection itself is looked at."""

    def __init__(self, app, on_vercel=False):
        self.app, self.on_vercel = app, on_vercel

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            told = dict(scope["headers"]).get(b"x-real-ip", b"").decode("latin-1")
            visitor.set(mark(told if self.on_vercel else (scope.get("client") or [""])[0]))
        await self.app(scope, receive, send)


# ---- The counters ----

class Purse:
    db = None  # the app's own database. Without it nothing can be counted, so nothing is sent

    def __init__(self):
        self.rupees = {}
        for name, usual in RUPEES.items():
            try:
                self.rupees[name] = max(0.0, float(os.environ.get(name, "").strip() or usual))
            except ValueError:
                print(f"{name} is not a number, so it is {usual}.")
                self.rupees[name] = usual
        self.paused = os.environ.get("NANI_PAUSED", "").strip().lower() == "yes"

    def take(self, *rows):
        """Count all of these, or none of them if one would pass its ceiling. Each is (what, period, amount, ceiling).

        It is one statement, which the database carries out for one asker after the other. What is counted for everybody
        always comes first, so two askers can never wait for each other in a circle.
        """
        full = next((row for row in rows if row[2] > row[3]), None)
        try:
            if not full:
                with self.db() as con:
                    counted = con.execute(
                        f"INSERT INTO counters (what, period, amount, most) VALUES {', '.join(['(?,?,?,?)'] * len(rows))} "
                        "ON CONFLICT (what, period) DO UPDATE SET amount = counters.amount + excluded.amount, most = excluded.most "
                        "WHERE counters.amount + excluded.amount <= excluded.most", [v for row in rows for v in row]).rowcount
                    if counted == len(rows):
                        return
                    raise OverBudget("full")  # takes back the ones that were counted
        except OverBudget:
            full = self.fullest(rows)
        except Exception as e:
            print(f"Could not count a request, so it was not sent: {e!r}")
            raise OverBudget(FULL["unknown"], 429) from e
        raise OverBudget(why(full), 429)

    def fullest(self, rows):
        """Which ceiling it was, for the message. Something may have been given back in the meantime."""
        def share(row):
            what, period, amount, most = row
            so_far = con.execute("SELECT amount FROM counters WHERE what=? AND period=?", (what, period)).fetchone()
            return ((so_far[0] if so_far else 0) + amount) / max(most, 1)
        with self.db() as con:
            return max(rows, key=share)

    def ceilings(self, micro_rupees, requests=1):
        """All that one request to Sarvam counts towards."""
        most = {name: int(rupees * 1e6) for name, rupees in self.rupees.items()}
        day = today()
        return [("rupees/all", "total", micro_rupees, most["NANI_RUPEES_TOTAL"]),
                ("rupees/all", day, micro_rupees, most["NANI_RUPEES_A_DAY"]),
                ("requests/all", day, requests, REQUESTS_A_DAY),
                *each("rupees", day, micro_rupees, most["NANI_RUPEES_FAMILY"], most["NANI_RUPEES_VISITOR"]),
                *each("requests", day, requests, REQUESTS_A_FAMILY)]

    def set_aside(self, rupees):
        """Before a request leaves: the most it can cost, before GST. Gives back what is needed to settle it later."""
        if self.paused:
            raise OverBudget(FULL["paused"], 429)
        rows = self.ceilings(micro(rupees))
        self.take(*rows)
        return Ticket(self, [row[:2] for row in rows if row[0].startswith("rupees")], micro(rupees))

    def till(self):
        return Till(self)

    def hearing(self):
        return Hearing(self)

    # ---- Limits that are not about money ----

    def action(self, most):
        """Somebody asks the app to do something with Sarvam. most is for everybody together, in a day."""
        if self.paused:
            raise OverBudget(FULL["paused"], 429)
        self.take(("actions/all", today(), 1, most), *each("actions", today(), 1, ACTIONS_EACH, ACTIONS_EACH))

    def often(self, what, most):
        """Something that costs nothing by itself, but must not be done all the time. most is for a minute."""
        self.take(*each(what, this_minute(), 1, most, 2 * most) or [(f"{what}/all", this_minute(), 1, most)])

    def sound(self, seconds):
        """New sound, whether it is recorded or heard live."""
        if rows := each("seconds", today(), math.ceil(seconds), MINUTES_A_FAMILY * 60, MINUTES_A_VISITOR * 60):
            self.take(*rows)

    def new_family(self):
        self.take(("families/all", today(), 1, NEW_FAMILIES),
                  (f"families/visitor {visitor.get()}", today(), 1, NEW_FAMILIES_A_VISITOR))
        self.tidy()

    # ---- Looking without counting ----

    def why_not(self, rupees=0.5):
        """Why Sarvam cannot be used now, if about this much is needed. None if it can. It only looks, so that a page
        can say so in time, and nothing is begun that could not be finished. What counts is set_aside."""
        if self.paused:
            return FULL["paused"]
        rows = self.ceilings(micro(rupees))
        try:
            with self.db() as con:
                so_far = {(r["what"], r["period"]): r["amount"] for r in con.execute(
                    f"SELECT what, period, amount FROM counters WHERE period IN ('total', ?) AND what IN ({','.join('?' * len(rows))})",
                    (today(), *(row[0] for row in rows))).fetchall()}
        except Exception as e:
            print(f"Could not look up the limits: {e!r}")
            return FULL["unknown"]
        return next((why(row) for row in rows if so_far.get(row[:2], 0) + row[2] > row[3]), None)

    def tidy(self):
        """Throw away counters of more than a week ago. The total is kept for ever."""
        with self.db() as con:
            con.execute("DELETE FROM counters WHERE period<?", ((datetime.now(INDIA) - timedelta(days=8)).date().isoformat(),))


def each(what, period, amount, for_family, for_visitor=None):
    """The same thing counted for the family, and for the internet address it was asked from."""
    rows = []
    if family.get():
        rows.append((f"{what}/family {family.get()}", period, amount, for_family))
    if visitor.get() and for_visitor is not None:
        rows.append((f"{what}/visitor {visitor.get()}", period, amount, for_visitor))
    return rows


def why(row):
    what, period, *_ = row
    return FULL["minute" if "T" in period else "total" if period == "total" else what.split("/")[1].split()[0]]


class Ticket:
    """Money that is set aside for one request. It stays counted unless Sarvam itself says that it was less."""

    def __init__(self, purse, rows, most):
        self.purse, self.rows, self.most = purse, rows, most

    def settle(self, rupees):
        """What it really cost, before GST."""
        back = micro(rupees) - self.most
        self.most += back
        if not back:
            return
        try:
            with self.purse.db() as con:
                con.execute(f"INSERT INTO counters (what, period, amount, most) VALUES {', '.join(['(?,?,?,0)'] * len(self.rows))} "
                            "ON CONFLICT (what, period) DO UPDATE SET amount = counters.amount + excluded.amount",
                            [v for row in self.rows for v in (*row, back)])
        except Exception as e:  # then too much is counted, which is the safe side
            print(f"Could not settle a request: {e!r}")


# ---- Where requests pass through ----

class Till(httpx.BaseTransport):
    """Sits beneath Sarvam's own library, so it sees exactly what is sent, repeats included."""

    def __init__(self, purse, inner=None):
        self.purse, self.inner = purse, inner or httpx.HTTPTransport()

    def handle_request(self, request):
        path, (fields, audio) = request.url.path, unpack(request)
        ticket = self.purse.set_aside(price(path, fields, None if audio is None else seconds_of(audio)))
        try:
            response = self.inner.handle_request(request)
            response.read()
        except (httpx.ConnectError, httpx.ConnectTimeout):  # it never left this computer
            ticket.settle(0)
            raise
        # After any other failure, or a refusal, nobody here can know whether it was charged. So it stays counted.
        if response.status_code < 400 and path.endswith("/chat/completions"):  # Sarvam says how many tokens it counted
            with suppress(ValueError, KeyError, TypeError):
                used = response.json()["usage"]
                ticket.settle(tokens(used["prompt_tokens"], used["completion_tokens"]))
        return response


class Hearing:
    """The sound of one live connection, paid for in advance, half a minute at a time."""

    def __init__(self, purse, model="saaras:v4"):
        self.purse, self.rate = purse, RUPEES_A_MINUTE[model] / 60
        self.tickets, self.paid, self.sent = [], 0, 0.0

    def enough(self, seconds):
        return self.sent + seconds <= self.paid

    def pay(self):
        """Raises OverBudget if there is nothing left, and then no more may be sent."""
        self.purse.sound(BLOCK)
        self.tickets.append(self.purse.set_aside(BLOCK * self.rate))
        self.paid += BLOCK

    def close(self, reported=None):
        """Give back what was paid and not used. reported is what Sarvam says it heard, in seconds."""
        used = math.ceil(round(max(self.sent, reported or 0), 2))
        while self.tickets:
            mine = min(used, BLOCK) if len(self.tickets) > 1 else used
            self.tickets.pop(0).settle(mine * self.rate)
            used -= mine


if __name__ == "__main__":
    from pathlib import Path

    import storage
    from sarvam import load_env
    load_env()
    purse = Purse()
    purse.db = storage.connect(Path(os.environ.get("NANI_DATA", Path(__file__).parent / "data"))).db
    print("Sarvam is switched off (NANI_PAUSED)." if purse.paused else "Sarvam is switched on.")
    with purse.db() as con:
        rows = con.execute("SELECT what, period, amount, most FROM counters WHERE period IN ('total', ?) ORDER BY what, period DESC", (today(),)).fetchall()
    for what, period, amount, most in rows:
        unit, who = what.split("/")
        print(f"{period:<11} {who.split()[0] + ' ' + who.split()[1][:6] if ' ' in who else who:<15} "
              + (f"₹{amount / 1e6:.2f} of ₹{most / 1e6:.0f}" if unit == "rupees" else f"{amount} of {most} {unit}"))
    print("" if rows else "Nothing has been counted yet.")
