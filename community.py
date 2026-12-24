"""Products that people add for everyone, one entry per barcode and country.

Recipes and labels of one barcode can differ between countries, so each country keeps its own
values. An entry is "new" until the owner checks it, then "approved" or "hidden". Every change
is written to a history that keeps the earlier version.
"""

import json
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from threading import RLock
from uuid import uuid4

from pydantic import Field, field_validator
from rapidfuzz import fuzz

from library import PHOTOS, Conflict, Label
from nutrients import NUTRIENTS, audit, mentions
from places import COUNTRIES, name as country_name
from textnorm import normalize

STATES = ("new", "approved", "hidden")
# Entries one person may add in 24 hours. The owner has no limit.
DAILY = 100
CANDIDATES = 400
SORTS = {
    "newest": "e.updated DESC",
    "oldest": "e.updated",
    "name": "e.name COLLATE NOCASE",
    "country": "e.country, e.updated DESC",
}


class Entry(Label):
    """A reviewed label plus the country where the package was bought."""

    country: str
    serving: str = Field(default="", max_length=40)

    @field_validator("country")
    @classmethod
    def known(cls, value):
        if value not in COUNTRIES:
            raise ValueError("Choose the country where you bought it.")
        return value


class Community:
    def __init__(self, folder, clock=time.time):
        self.folder = Path(folder)
        self.clock = clock
        self.lock = RLock()
        self.photos = self.folder / "photos"
        self.photos.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "community.sqlite3"
        with closing(self.open()) as db, db:
            db.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS entries(
                    id INTEGER PRIMARY KEY, gtin TEXT NOT NULL, country TEXT NOT NULL,
                    state TEXT NOT NULL, person TEXT NOT NULL, contributor TEXT NOT NULL,
                    created REAL NOT NULL, updated REAL NOT NULL, revision TEXT NOT NULL,
                    name TEXT NOT NULL, brand TEXT NOT NULL, category TEXT NOT NULL,
                    flags TEXT NOT NULL, record TEXT NOT NULL, UNIQUE(gtin, country));
                CREATE INDEX IF NOT EXISTS by_country ON entries(country, state);
                CREATE INDEX IF NOT EXISTS by_person ON entries(person, created);
                CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(name, brand, category, aliases);
                CREATE TABLE IF NOT EXISTS history(
                    id INTEGER PRIMARY KEY, gtin TEXT NOT NULL, country TEXT NOT NULL,
                    at REAL NOT NULL, person TEXT NOT NULL, action TEXT NOT NULL, before TEXT);
                CREATE INDEX IF NOT EXISTS by_entry ON history(gtin, country);
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                """
            )

    def open(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def rows(self, sql, values=()):
        with closing(self.open()) as db:
            return db.execute(sql, values).fetchall()

    # Settings ----------------------------------------------------------------

    @property
    def hold(self):
        """Whether new entries stay out of everyone's search until the owner approves them."""
        found = self.rows("SELECT value FROM settings WHERE key='hold'")
        return bool(found) and found[0][0] == "1"

    @hold.setter
    def hold(self, on):
        with closing(self.open()) as db, db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('hold',?)", ("1" if on else "0",))

    def _visible(self):
        return "e.state='approved'" if self.hold else "e.state!='hidden'"

    # Records -----------------------------------------------------------------

    def photo(self, gtin, country, kind):
        return self.photos / country / f"{gtin}-{kind}.jpg"

    def shape(self, raw, private=False):
        """The record the rest of the application uses. Only the owner sees who added it."""
        row = json.loads(raw["record"])
        row.update(
            id=f"{row['barcode']}@{raw['country']}",
            community=raw["state"],
            country=raw["country"],
            countries=[country_name(raw["country"])],
            flags=[f for f in raw["flags"].split(",") if f],
            revision=raw["revision"],
            created=raw["created"],
            modified=int(raw["updated"]),
            photos={k: "own" for k in PHOTOS if self.photo(raw["gtin"], raw["country"], k).exists()},
            source="",
            traces=[], additives=[], labels=[], nutriscore="", nova=None, generic=False,
            basis_inferred=False,
        )
        if private:
            row.update(person=raw["person"], contributor=raw["contributor"])
        return row

    def get(self, code, country, private=False):
        found = self.rows(
            "SELECT * FROM entries WHERE gtin=? AND country=?", (code.zfill(14), country)
        )
        return self.shape(found[0], private) if found else None

    def lookup(self, code, home=None):
        """The entry for this barcode, from the person's own country when there is one."""
        found = self.rows(
            f"SELECT * FROM entries e WHERE gtin=? AND {self._visible()}"
            " ORDER BY country=? DESC, state='approved' DESC, updated DESC",
            (code.zfill(14), home or ""),
        )
        if not found:
            return None
        elsewhere = [{"country": r["country"], "name": country_name(r["country"])} for r in found]
        return dict(self.shape(found[0]), elsewhere=elsewhere[1:])

    def find(self, identifier):
        """An identifier is barcode@country."""
        code, _, country = identifier.partition("@")
        if not (code.isdigit() and country in COUNTRIES):
            return None
        row = self.lookup(code, country)
        return row if row and row["country"] == country else None

    def mine(self, person):
        return [
            self.shape(r)
            for r in self.rows(
                "SELECT * FROM entries WHERE person=? ORDER BY updated DESC LIMIT 500", (person,)
            )
        ]

    def shared(self):
        """All visible entries, newest first. Limited so that a phone can hold them."""
        return [
            self.shape(r)
            for r in self.rows(
                f"SELECT * FROM entries e WHERE {self._visible()} ORDER BY updated DESC LIMIT 20000"
            )
        ]

    @property
    def count(self):
        return self.rows(
            f"SELECT count(DISTINCT gtin) FROM entries e WHERE {self._visible()}"
        )[0][0]

    # Changes -----------------------------------------------------------------

    def save(self, entry, person, photos=None, revision=None, owner=False):
        """Add an entry, or change one when its current revision is given."""
        photos = photos or {}
        gtin, now = entry.barcode.zfill(14), self.clock()
        record = entry.model_dump(exclude={"country", "reviewed"})
        flags = ",".join(audit(record)[1])
        with self.lock, closing(self.open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT * FROM entries WHERE gtin=? AND country=?", (gtin, entry.country)
            ).fetchone()
            if revision is None:
                if old:
                    raise Conflict(
                        f"Someone already added this product for {country_name(entry.country)}."
                    )
                recent = db.execute(
                    "SELECT count(*) FROM entries WHERE person=? AND created>?",
                    (person["id"], now - 86400),
                ).fetchone()[0]
                if recent >= DAILY and not owner:
                    raise Conflict("You reached today's limit. Please continue tomorrow.")
            else:
                self._check(old, person, revision, owner)
            # A changed entry needs a new check, unless the owner made the change.
            state = old["state"] if old and owner else "approved" if owner else "new"
            if old and old["state"] == "hidden":
                state = "hidden"
            values = (
                state, now, uuid4().hex, record["name"], record["brand"], record["category"],
                flags, json.dumps(record, ensure_ascii=False),
            )  # fmt: skip
            if old:
                key = old["id"]
                db.execute(
                    "UPDATE entries SET state=?,updated=?,revision=?,name=?,brand=?,category=?,"
                    "flags=?,record=? WHERE id=?",
                    (*values, key),
                )
                db.execute("DELETE FROM docs WHERE rowid=?", (key,))
            else:
                key = db.execute(
                    "INSERT INTO entries(state,updated,revision,name,brand,category,flags,record,"
                    "gtin,country,person,contributor,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (*values, gtin, entry.country, person["id"], person["name"], now),
                ).lastrowid
            db.execute(
                "INSERT INTO docs(rowid,name,brand,category,aliases) VALUES(?,?,?,?,?)",
                (key, *(normalize(record[k]) for k in ("name", "brand", "category")),
                 normalize(" ".join(record["aliases"]))),
            )  # fmt: skip
            self._note(db, old, gtin, entry.country, person, "changed" if old else "added", now)
            # Inside the transaction: a photo that cannot be written also cancels the entry.
            for kind, data in photos.items():
                path = self.photo(gtin, entry.country, kind)
                path.parent.mkdir(exist_ok=True)
                partial = path.with_suffix(f".{secrets.token_hex(4)}.part")
                partial.write_bytes(data)
                partial.replace(path)
        return self.get(entry.barcode, entry.country, private=owner)

    @staticmethod
    def _check(old, person, revision, owner):
        if not old:
            raise Conflict("This entry no longer exists.")
        if not owner and old["person"] != person["id"]:
            raise PermissionError("Only the person who added this entry can change it.")
        if old["revision"] != revision:
            raise Conflict("The entry changed. Open it again to see the latest version.")

    @staticmethod
    def _note(db, old, gtin, country, person, action, now):
        db.execute(
            "INSERT INTO history(gtin,country,at,person,action,before) VALUES(?,?,?,?,?,?)",
            (gtin, country, now, person["name"], action, old["record"] if old else None),
        )

    def decide(self, code, country, state, person, revision):
        """The owner approves or hides an entry."""
        with self.lock, closing(self.open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT * FROM entries WHERE gtin=? AND country=?", (code.zfill(14), country)
            ).fetchone()
            self._check(old, person, revision, True)
            db.execute(
                "UPDATE entries SET state=?, revision=? WHERE id=?", (state, uuid4().hex, old["id"])
            )
            self._note(db, old, old["gtin"], country, person, state, self.clock())
        return self.get(code, country, private=True)

    def delete(self, code, country, person, revision, owner=False):
        with self.lock, closing(self.open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT * FROM entries WHERE gtin=? AND country=?", (code.zfill(14), country)
            ).fetchone()
            self._check(old, person, revision, owner)
            db.execute("DELETE FROM entries WHERE id=?", (old["id"],))
            db.execute("DELETE FROM docs WHERE rowid=?", (old["id"],))
            self._note(db, old, old["gtin"], country, person, "deleted", self.clock())
        for kind in PHOTOS:
            self.photo(old["gtin"], country, kind).unlink(missing_ok=True)

    def history(self, code, country):
        return [
            {"at": r["at"], "person": r["person"], "action": r["action"],
             "before": json.loads(r["before"]) if r["before"] else None}
            for r in self.rows(
                "SELECT * FROM history WHERE gtin=? AND country=? ORDER BY id DESC LIMIT 50",
                (code.zfill(14), country),
            )
        ]  # fmt: skip

    # Search ------------------------------------------------------------------

    @staticmethod
    def _expression(query):
        return " AND ".join(f'"{t}"*' for t in query.split()[:12])

    def search(self, query, filters=None, home=None, k=10):
        """Visible entries with scores on the same scale as the public catalog's ranking."""
        filters = filters or {}
        where, values = [self._visible()], []
        if filters.get("country"):
            where.append("e.country=?")
            values.append(filters["country"])
        for key, field, sign in (
            ("max_sugar", "sugar", "<="), ("min_protein", "protein", ">="), ("max_kcal", "kcal", "<="),
        ):  # fmt: skip
            if filters.get(key) is not None:
                where.append(f"json_extract(e.record,'$.{field}'){sign}?")
                values.append(filters[key])
        expression = self._expression(query)
        if query and not expression:
            return []
        match = "JOIN docs ON docs.rowid=e.id" if expression else ""
        if expression:
            where.append("docs MATCH ?")
            values.append(expression)
        order = "bm25(docs,5,3,2,1)" if expression else "e.updated DESC"
        found = self.rows(
            f"SELECT e.* FROM entries e {match} WHERE {' AND '.join(where)}"
            f" ORDER BY {order} LIMIT {CANDIDATES}",
            values,
        )
        best = {}
        for raw in found:
            row = self.shape(raw)
            if not self._passes(row, filters):
                continue
            row["score"] = self._score(query, row) if query else 0.0
            # One result per barcode: the person's own country, then the first match.
            kept = best.get(raw["gtin"])
            if kept is None or (row["country"] == home != kept["country"]):
                best[raw["gtin"]] = row
        return sorted(best.values(), key=lambda r: -r["score"])[:k]

    @staticmethod
    def _passes(row, filters):
        if normalize(filters.get("brand") or "") not in normalize(row["brand"]):
            return False
        if normalize(filters.get("category") or "") not in normalize(row["category"]):
            return False
        terms = [t for t in (filters.get("exclude") or "").split(",") if normalize(t)]
        if terms:
            text = normalize(row["ingredients"] + " " + " ".join(row["allergens"]))
            if not row["ingredients"].strip():
                return False
            return not any(normalize(t) in text or mentions(t, row["ingredients"]) for t in terms)
        return True

    @staticmethod
    def _score(query, row):
        title = normalize(row["name"])
        brand = normalize(row["brand"])
        both = f"{brand} {title}".strip()
        weight = {"name": (title + " " + normalize(" ".join(row["aliases"])), 1.0),
                  "brand": (brand, 0.9), "category": (row["category"], 0.45)}  # fmt: skip
        words = query.split()
        covered = sum(
            max((w for text, w in weight.values() if any(t.startswith(q) for t in text.split())),
                default=0)
            for q in words
        ) / len(words)  # fmt: skip
        score = covered + 0.55 * max(fuzz.ratio(query, title), fuzz.ratio(query, both)) / 100
        return round(score + (0.6 if query in (title, both) else 0), 6)

    # The owner's view --------------------------------------------------------

    def listing(self, *, country="", state="", person="", category="", text="", issue="",
                sort="newest", offset=0, limit=50):  # fmt: skip
        """Every entry, hidden ones included, with the total number that match."""
        where, values, join = ["1"], [], ""
        for column, value in (("country", country), ("state", state), ("person", person)):
            if value:
                where.append(f"e.{column}=?")
                values.append(value)
        if category:
            where.append("e.category=?")
            values.append(normalize(category))
        if issue == "flags":
            where.append("e.flags!=''")
        elif issue == "ingredients":
            where.append("json_extract(e.record,'$.ingredients')=''")
        elif issue == "nutrition":
            missing = " OR ".join(
                f"json_extract(e.record,'$.{k}') IS NULL" for k in NUTRIENTS if k != "fiber"
            )
            where.append(f"({missing})")
        digits = text.replace(" ", "")
        if digits.isdigit():
            where.append("e.gtin LIKE ?")
            values.append(f"%{digits}%")
        elif text:
            expression = self._expression(normalize(text))
            if not expression:
                return {"total": 0, "items": []}
            join = "JOIN docs ON docs.rowid=e.id"
            where.append("docs MATCH ?")
            values.append(expression)
        rest = f"FROM entries e {join} WHERE {' AND '.join(where)}"
        total = self.rows(f"SELECT count(*) {rest}", values)[0][0]
        found = self.rows(
            f"SELECT e.* {rest} ORDER BY {SORTS[sort]}, e.id LIMIT ? OFFSET ?",
            [*values, limit, offset],
        )
        return {"total": total, "items": [self.shape(r, True) for r in found]}

    def summary(self):
        states = "sum(state='new') new, sum(state='approved') approved, sum(state='hidden') hidden"
        totals = self.rows(
            f"SELECT count(*) entries, {states}, sum(flags!='') flagged FROM entries"
        )[0]
        week = self.rows(
            "SELECT count(*) FROM entries WHERE created>?", (self.clock() - 7 * 86400,)
        )[0][0]
        size = sum(f.stat().st_size for f in self.photos.rglob("*.jpg"))
        return {
            "totals": {**{k: totals[k] or 0 for k in totals.keys()}, "week": week, "photo_bytes": size},
            "countries": [
                dict(r) for r in self.rows(
                    f"SELECT country, count(*) entries, {states} FROM entries GROUP BY country"
                )
            ],
            "people": [
                dict(r) for r in self.rows(
                    f"SELECT person id, max(contributor) name, count(*) entries, {states},"
                    " max(updated) last FROM entries GROUP BY person ORDER BY entries DESC LIMIT 200"
                )
            ],
            "categories": [
                r[0] for r in self.rows(
                    "SELECT category FROM entries GROUP BY category ORDER BY count(*) DESC LIMIT 200"
                )
            ],
            "hold": self.hold,
        }  # fmt: skip
