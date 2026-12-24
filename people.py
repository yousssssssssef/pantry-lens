"""People, pairing links and phone sessions.

The Mac itself needs no sign-in. A phone gets in only through a one-use link that the owner
creates on the Mac. Links and session tokens are stored as hashes, so a copy of the database
cannot be used to sign in.
"""

import hashlib
import secrets
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from threading import RLock

from library import Library

OWNER = "owner"
INVITE_SECONDS = 600
IDLE_SECONDS = 90 * 86400
TOUCH_SECONDS = 3600
MAX_PEOPLE = 20


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def device(agent):
    """A short name for the list of phones. It has no security meaning."""
    for word, name in (
        ("iPhone", "iPhone"),
        ("iPad", "iPad"),
        ("Android", "Android phone"),
        ("Macintosh", "Mac"),
        ("Windows", "Windows computer"),
    ):
        if word in (agent or ""):
            return name
    return "Browser"


class People:
    def __init__(self, folder, owner, clock=time.time):
        self.folder = Path(folder)
        self.clock = clock
        self.lock = RLock()
        self.base = owner.base
        self.libraries = {}
        self.folder.mkdir(parents=True, exist_ok=True)
        self.folder.chmod(0o700)
        self.path = self.folder / "people.sqlite3"
        with self.open() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS people(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS invites(
                    hash TEXT PRIMARY KEY, person TEXT NOT NULL, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions(
                    hash TEXT PRIMARY KEY, id TEXT NOT NULL, person TEXT NOT NULL,
                    device TEXT NOT NULL, created REAL NOT NULL, seen REAL NOT NULL);
                """
            )
            db.execute(
                "INSERT OR IGNORE INTO people VALUES(?,?,?)", (OWNER, "You", self.clock())
            )
        self.path.chmod(0o600)

    def open(self):
        """One short transaction. The connection closes when the block ends."""
        return _Transaction(self.path)

    def folder_of(self, person):
        return self.folder / person

    def library(self, person, owner):
        """Each person has their own database and photos. The owner keeps the original one."""
        if person == OWNER:
            return owner
        with self.lock:
            if person not in self.libraries:
                # A request may arrive just after its person was removed.
                with self.open() as db:
                    if not db.execute("SELECT 1 FROM people WHERE id=?", (person,)).fetchone():
                        raise KeyError(person)
                self.libraries[person] = Library(
                    self.folder_of(person) / "products.sqlite3", self.base
                )
            return self.libraries[person]

    def list(self):
        with self.open() as db:
            people = db.execute("SELECT id, name FROM people ORDER BY created, rowid").fetchall()
            sessions = db.execute(
                "SELECT id, person, device, seen FROM sessions WHERE seen > ? ORDER BY created",
                (self.clock() - IDLE_SECONDS,),
            ).fetchall()
        return [
            {
                "id": i,
                "name": name,
                "owner": i == OWNER,
                "phones": [
                    {"id": s, "device": d, "seen": seen} for s, p, d, seen in sessions if p == i
                ],
            }
            for i, name in people
        ]

    def add(self, name):
        name = " ".join(name.split())
        if not name:
            raise ValueError("Enter a name.")
        with self.lock, self.open() as db:
            names = [n.casefold() for (n,) in db.execute("SELECT name FROM people")]
            if name.casefold() in names:
                raise ValueError("That name is already in the list.")
            if len(names) >= MAX_PEOPLE:
                raise ValueError(f"The list is limited to {MAX_PEOPLE} people.")
            person = secrets.token_hex(8)
            db.execute("INSERT INTO people VALUES(?,?,?)", (person, name, self.clock()))
        return person

    def remove(self, person):
        """Revoke every phone first, then delete the person's products and photos."""
        if person == OWNER:
            raise ValueError("The owner cannot be removed.")
        with self.lock:
            with self.open() as db:
                if not db.execute("DELETE FROM people WHERE id=?", (person,)).rowcount:
                    raise KeyError(person)
                db.execute("DELETE FROM sessions WHERE person=?", (person,))
                db.execute("DELETE FROM invites WHERE person=?", (person,))
            self.libraries.pop(person, None)
            shutil.rmtree(self.folder_of(person), ignore_errors=True)

    def invite(self, person):
        """A new link replaces the person's previous unused link."""
        token = secrets.token_urlsafe(32)
        expires = self.clock() + INVITE_SECONDS
        with self.lock, self.open() as db:
            if not db.execute("SELECT 1 FROM people WHERE id=?", (person,)).fetchone():
                raise KeyError(person)
            db.execute(
                "DELETE FROM invites WHERE person=? OR expires<?", (person, self.clock())
            )
            db.execute("INSERT INTO invites VALUES(?,?,?)", (digest(token), person, expires))
        return token, expires

    def join(self, token, agent=""):
        """Exchange an unused link for a session. Returns None if the link is not valid."""
        now = self.clock()
        with self.lock, self.open() as db:
            # Deleting is the claim, so two phones cannot use one link.
            row = db.execute(
                "DELETE FROM invites WHERE hash=? RETURNING person, expires", (digest(token),)
            ).fetchone()
            if not row or row[1] < now:
                return None
            session = secrets.token_urlsafe(32)
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?,?,?)",
                (digest(session), secrets.token_hex(8), row[0], device(agent), now, now),
            )
        return session

    def who(self, session):
        """Return the person behind a session token, or None."""
        if not session or len(session) > 100:
            return None
        now, key = self.clock(), digest(session)
        with self.open() as db:
            row = db.execute(
                "SELECT p.id, p.name, s.seen FROM sessions s JOIN people p ON p.id=s.person"
                " WHERE s.hash=? AND s.seen>?",
                (key, now - IDLE_SECONDS),
            ).fetchone()
            if not row:
                return None
            if now - row[2] > TOUCH_SECONDS:
                db.execute("UPDATE sessions SET seen=? WHERE hash=?", (now, key))
        return {"id": row[0], "name": row[1]}

    def leave(self, session):
        with self.open() as db:
            db.execute("DELETE FROM sessions WHERE hash=?", (digest(session),))

    def disconnect(self, phone):
        with self.open() as db:
            if not db.execute("DELETE FROM sessions WHERE id=?", (phone,)).rowcount:
                raise KeyError(phone)


class _Transaction:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.db = sqlite3.connect(self.path, timeout=5)
        self.db.execute("PRAGMA secure_delete=ON")
        return self.db

    def __exit__(self, kind, *_):
        with closing(self.db):
            if kind:
                self.db.rollback()
            else:
                self.db.commit()
