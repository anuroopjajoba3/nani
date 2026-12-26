"""Where the database and the recordings are kept.

On a normal computer: a SQLite file and a folder. With DATABASE_URL set, as on Vercel: Postgres, which also holds the
recordings, because a Vercel server forgets its files and doesn't share them with the other copies of the app.
"""
import math
import os
import re
import sqlite3
import threading
from contextlib import contextmanager, suppress
from pathlib import Path

import store


def setting(name, usual):
    """A number from the settings. One that is empty or misspelt does not keep the app from starting."""
    with suppress(ValueError):
        number = float(os.environ.get(name, "").strip() or usual)
        if math.isfinite(number):
            return max(0, number)
    print(f"{name} is not a number, so it is {usual}.")
    return usual


ON_VERCEL = bool(os.environ.get("VERCEL"))
STORAGE = int(setting("NANI_STORAGE_MB", 700) * 1_000_000)  # bytes of sound. Neon's free database holds 1 GB
SAMPLE = Path(__file__).parent / "sample"  # the sample family's recordings are part of the app, and never deleted


class NoDatabase(Exception):
    pass


def connect(folder):
    if url := os.environ.get("DATABASE_URL", "").strip():
        return Postgres(url)
    return Missing() if ON_VERCEL else Folder(folder)


class Folder:
    def __init__(self, folder):
        self.file, self.audio = folder / "nani.db", folder / "audio"
        self.audio.mkdir(parents=True, exist_ok=True)
        store.keep_out_of_icloud(folder)
        with self.db() as con:
            store.prepare(con)
            # Anything still in progress when the server stopped can be retried from the app.
            con.execute("UPDATE stories SET status='failed', error='The app restarted while working on this.' "
                        "WHERE status='working'")

    @contextmanager
    def db(self):
        con = sqlite3.connect(self.file, timeout=20)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA secure_delete = ON")  # what a family deletes is overwritten, not just forgotten
        try:
            with con:
                yield con
        finally:
            con.close()

    def save(self, name, data):
        partial = self.audio / f"{name}.{threading.get_ident()}"
        partial.write_bytes(data)
        partial.replace(self.audio / name)

    def read(self, name):
        path = SAMPLE / name if name.startswith("sample-") else self.audio / name
        return path.read_bytes() if path.exists() else None

    def remove(self, names):
        for name in names:
            (self.audio / name).unlink(missing_ok=True)

    def remove_all(self, start):
        """Everything whose name begins like this."""
        self.remove([path.name for path in self.audio.glob(f"{start}*")])

    def room(self, size):
        """The computer's own disk is not ours to count."""
        return True


class Missing:
    """On Vercel before a database is connected. The pages open, and everything else says what to do."""

    def db(self):
        raise NoDatabase("Nani has no database yet. In Vercel, add one under Storage, then deploy again.")

    save = read = remove = remove_all = room = lambda self, *args: self.db()


class Row(tuple):
    """Read by position or by name, like a row from SQLite."""

    def keys(self):
        return self.names

    def __getitem__(self, at):
        return tuple.__getitem__(self, self.names.index(at) if isinstance(at, str) else at)


def rows(cursor):
    return type("Row", (Row,), {"names": [column.name for column in cursor.description or ()]})


class Added:
    """What SQLite says after adding a row: its number."""

    def __init__(self, row, count):
        self.lastrowid, self.rowcount = row and row[0], count


class Connection:
    """Lets the app write its queries once, in SQLite's words."""

    def __init__(self, con):
        self.con = con

    def execute(self, sql, values=()):
        if sql == "BEGIN IMMEDIATE":  # one at a time, until this connection is done
            return self.con.execute("SELECT pg_advisory_xact_lock(1)")
        sql = sql.replace("IS NOT ?", "IS DISTINCT FROM ?").replace("IS ?", "IS NOT DISTINCT FROM ?").replace("?", "%s")
        values = [int(v) if isinstance(v, bool) else v for v in values]
        if sql.startswith("INSERT"):
            added = self.con.execute(sql + " RETURNING id", values)
            return Added(added.fetchone(), added.rowcount)
        return self.con.execute(sql, values)


class Postgres:
    def __init__(self, url):
        self.url, self.pool, self.lock = url, None, threading.Lock()

    def start(self):
        from psycopg_pool import ConnectionPool
        # Hosted Postgres often shares its connections between clients, which rules out prepared statements.
        pool = ConnectionPool(self.url, min_size=0, max_size=8, check=ConnectionPool.check_connection, open=True,
                              kwargs={"row_factory": rows, "prepare_threshold": None})
        try:
            with pool.connection() as con:
                con.execute("SELECT pg_advisory_xact_lock(2)")  # two copies of the app may start at once
                con.execute(translate(store.SCHEMA + store.COUNTERS))
                for table, columns in store.ADDED.items():
                    for name, kind in columns.items():
                        con.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {translate(kind)}")
                for repair in store.REPAIRS:
                    con.execute(repair)
                con.execute("CREATE TABLE IF NOT EXISTS audio (name TEXT PRIMARY KEY, data BYTEA NOT NULL)")
        except Exception:
            pool.close()
            raise
        self.pool = pool

    @contextmanager
    def connection(self):
        with self.lock:
            if not self.pool:
                self.start()
        with self.pool.connection() as con:
            yield con

    @contextmanager
    def db(self):
        with self.connection() as con:
            yield Connection(con)

    def save(self, name, data):
        with self.connection() as con:
            con.execute("INSERT INTO audio (name, data) VALUES (%s, %s) ON CONFLICT DO NOTHING", (name, data))

    def read(self, name):
        if name.startswith("sample-"):
            path = SAMPLE / name
            return path.read_bytes() if path.exists() else None
        with self.connection() as con:
            row = con.execute("SELECT data FROM audio WHERE name=%s", (name,)).fetchone()
        return bytes(row[0]) if row else None

    def remove(self, names):
        with self.connection() as con:
            con.execute("DELETE FROM audio WHERE name = ANY(%s)", (list(names),))

    def remove_all(self, start):
        with self.connection() as con:
            con.execute("DELETE FROM audio WHERE starts_with(name, %s)", (start,))

    def room(self, size):
        """Whether this many more bytes of sound still fit. A full database would stop the app for everybody."""
        with self.connection() as con:
            kept = con.execute("SELECT coalesce(sum(octet_length(data)), 0) FROM audio").fetchone()[0]
        return kept + size <= STORAGE


def translate(sql):
    return re.sub(r"\bREAL\b", "DOUBLE PRECISION", sql.replace("id INTEGER PRIMARY KEY", "id SERIAL PRIMARY KEY"))
