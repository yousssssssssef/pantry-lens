"""Read-only access to the multi-million product catalog.

Three ideas keep a query in milliseconds on one core:
1. Rows are stored in popularity order, so FTS5 can stop at the first few hundred
   matches (a static-rank ordered index with early termination).
2. Only light columns are read for candidates. Full records load for the final page.
3. Dense vectors cover the most scanned products only.
"""

import json
import math
import sqlite3
import threading
from bisect import bisect_left
from functools import cached_property, lru_cache
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz, process

import places
from nutrients import NUTRIENTS, mentions, named_allergens

CANDIDATES = 400
FIELD_WEIGHT = {"name": 1.0, "brand": 0.9, "category": 0.45}
LIGHT = "p.id,p.name,p.brand,p.category,p.categories,p.scans,p.completeness,p.kcal,p.source,p.aliases"
LISTS = ("allergens", "traces", "additives", "labels", "countries")
GENERIC = {"", "unknown", "other", "uncategorized", "undefined"}
STOP = set("a an and at by for from in of on or the to with de la le du des et".split())
IMAGE_ROOT = "https://images.openfoodfacts.org/images/products/"


def photo_url(code, revision):
    """Remote address of a contributor photo, built only from validated parts."""
    c = code.zfill(13)
    return f"{IMAGE_ROOT}{c[:3]}/{c[3:6]}/{c[6:9]}/{c[9:]}/{revision}.400.jpg"


def like_forms(token):
    """Cheap English number variants. A stemmer would also conflate brand names."""
    forms = [token]
    if len(token) > 3 and token.isascii() and token.isalpha():
        if token.endswith("ies"):
            forms.append(token[:-3] + "y")
        elif token.endswith("es"):
            forms += [token[:-1], token[:-2]]
        elif token.endswith("s"):
            forms.append(token[:-1])
        else:
            forms.append(token + ("es" if token.endswith(("ch", "sh", "x")) else "s"))
    return forms


class Store:
    def __init__(self, path, encode, normalize):
        self.path = Path(path)
        self.encode, self.normalize = encode, normalize
        self._local = threading.local()
        self.meta = {k: json.loads(v) for k, v in self.sql("SELECT key,value FROM meta")}
        self.count = self.meta["products"]
        self.generic_start = self.meta["generic_start"]
        self.max_scans = max(1, self.sql("SELECT scans FROM products WHERE id=1")[0][0])
        self.frequency = dict(self.sql("SELECT term,n FROM vocabulary"))
        # Correction targets must be common enough that they are not typos themselves.
        self.targets = {}
        for term, n in self.frequency.items():
            if n >= 25 and len(term) >= 4 and not term.isdigit():
                self.targets.setdefault(len(term), []).append(term)
        self.correct = lru_cache(4096)(self._correct)
        vectors = self.path.with_name(self.path.stem + "-vectors.npy")
        # Vector n belongs to row n, so vectors older than the catalog describe other products.
        fresh = vectors.exists() and vectors.stat().st_mtime >= self.meta["built"]
        self.vectors = np.load(vectors, mmap_mode="r") if fresh else None
        self.countries = places.ready(self.path, self.meta["built"])

    def prepare(self):
        """Build the country list once per catalog. Takes about 20 seconds."""
        if self.countries is None:
            self.countries = places.build(self.path, self.meta["built"])

    @cached_property
    def categories(self):
        """Common categories for the editor's suggestions."""
        return [
            r[0]
            for r in self.sql(
                "SELECT category FROM (SELECT category FROM products WHERE id<=60000 AND"
                " category!='') GROUP BY category ORDER BY count(*) DESC LIMIT 400"
            )
        ]

    @cached_property
    def _sorted_terms(self):
        return sorted(t for t, n in self.frequency.items() if n >= 25)

    def complete(self, text):
        """Replace an unfinished last word with the most frequent completion."""
        words = self.normalize(text).split()
        if not words or text[-1:].isspace() or self.frequency.get(words[-1], 0) >= 2000:
            return text
        terms, stem = self._sorted_terms, words[-1]
        low, high = bisect_left(terms, stem), bisect_left(terms, stem + "\U0010ffff")
        if low < high:
            words[-1] = max(terms[low:high], key=self.frequency.get)
        return " ".join(words)

    def connection(self):
        db = getattr(self._local, "db", None)
        if db is None:
            db = sqlite3.connect(f"file:{self.path}?mode=ro&immutable=1", uri=True)
            db.executescript("PRAGMA mmap_size=8000000000; PRAGMA cache_size=-20000;")
            self._local.db = db
            self._local.places = False
        if not self._local.places and getattr(self, "countries", None) is not None:
            db.execute("ATTACH ? AS side", (f"file:{places.side_file(self.path)}?mode=ro",))
            self._local.places = True
        return db

    def sql(self, query, values=()):
        return self.connection().execute(query, values).fetchall()

    # Records -----------------------------------------------------------------

    def records(self, ids):
        if not ids:
            return []
        cursor = self.connection().execute(
            f"SELECT * FROM products WHERE id IN ({','.join('?' * len(ids))})", ids
        )
        names = [c[0] for c in cursor.description]
        rows = {r[0]: self.shape(dict(zip(names, r))) for r in cursor}
        return [rows[i] for i in ids]

    @staticmethod
    def shape(raw):
        """Turn a stored row into the record the rest of the application uses."""
        code, generic = raw["code"], raw["source"] == "usda"
        row = {k: raw[k] for k in ("name", "brand", "quantity", "basis", "serving")}
        row.update({k: raw[k] for k in NUTRIENTS})
        row.update({k: [t for t in raw[k].split(", ") if t] for k in LISTS})
        row.update(
            id=code,
            barcode="" if generic else code,
            category=raw["category"] or "uncategorized",
            aliases=[raw["aliases"]] if raw["aliases"] else [],
            ingredients=raw["ingredients"],
            basis_inferred=bool(raw["basis_inferred"]),
            nutriscore=raw["nutriscore"],
            nova=raw["nova"],
            flags=[f for f in raw["flags"].split(",") if f],
            modified=raw["modified"],
            photos={k: raw[k] for k in ("front", "back", "panel") if raw[k]},
            source="https://fdc.nal.usda.gov/food-details/" + code[3:] + "/nutrients"
            if generic
            else "https://world.openfoodfacts.org/product/" + code,
            generic=generic,
        )
        return row

    def find(self, identifier):
        if identifier.startswith("fdc"):
            hit = self.sql(
                "SELECT id FROM products WHERE code=? AND gtin IS NULL", (identifier,)
            )
            return self.records([hit[0][0]])[0] if hit else None
        return self.lookup(identifier) if identifier.isdigit() else None

    def lookup(self, code):
        """GTINs compare as integers, so leading zeros never matter."""
        if len(code) > 14:
            return None
        hit = self.sql("SELECT id FROM products WHERE gtin=?", (int(code),))
        return self.records([hit[0][0]])[0] if hit else None

    # Search ------------------------------------------------------------------

    def _correct(self, token):
        """Noisy-channel spelling: similar and far more frequent than the query token."""
        seen = self.frequency.get(token, 0)
        if len(token) < 4 or token.isdigit() or seen >= 400:
            return None
        pool = [t for n in range(-2, 3) for t in self.targets.get(len(token) + n, ())]
        best = None
        for term, similarity, _ in process.extract(
            token, pool, scorer=fuzz.ratio, score_cutoff=76 if len(token) > 5 else 80, limit=12
        ):
            n = self.frequency[term]
            if term == token or n < 40 * (seen + 1):
                continue
            score = similarity + 4 * math.log10(n) + (3 if term[0] == token[0] else 0)
            if best is None or score > best[0]:
                best = (score, term)
        return best and best[1]

    def _where(self, filters):
        sql, values = "", []
        for key, column, sign in (
            ("max_sugar", "sugar", "<="),
            ("min_protein", "protein", ">="),
            ("max_kcal", "kcal", "<="),
        ):
            if filters.get(key) is not None:
                sql += f" AND p.{column}{sign}?"
                values.append(filters[key])
        if filters.get("exclude"):
            sql += " AND p.ingredients!=''"
        if filters.get("nutriscore"):
            sql += " AND p.nutriscore=?"
            values.append(filters["nutriscore"])
        if filters.get("category"):
            sql += " AND instr(p.category||', '||p.categories,?)>0"
            values.append(self.normalize(filters["category"]))
        if code := filters.get("country"):
            if self.countries is not None:
                sql += " AND EXISTS(SELECT 1 FROM side.sold s WHERE s.country=? AND s.id=p.id)"
                values.append(code)
            else:
                sql += " AND instr(', '||p.countries||', ',?)>0"
                values.append(f", {places.COUNTRIES[code][0]}, ")
        return sql, values

    def _excluded(self, filters):
        terms = [self.normalize(t) for t in (filters.get("exclude") or "").split(",")]
        return [t for t in terms if t]

    def _drop(self, rows, terms):
        """Remove candidates whose recorded text mentions an excluded term."""
        if not terms or not rows:
            return rows
        texts = dict(
            self.sql(
                "SELECT id, ingredients||' '||allergens||' '||traces FROM products"
                f" WHERE id IN ({','.join('?' * len(rows))})",
                [r[0] for r in rows],
            )
        )
        # "milk" must also exclude whey and butter.
        kinds = [t for t in terms if named_allergens(t)]
        return [
            r for r in rows
            if not any(t in self.normalize(texts[r[0]]) for t in terms)
            and not any(mentions(t, texts[r[0]]) for t in kinds)
        ]

    def _match(self, expression, filters, start=0, limit=CANDIDATES):
        brand = self.normalize(filters.get("brand") or "").split()
        if brand:
            expression = f"({expression})" if expression else ""
            named = "brand : (" + " AND ".join(f'"{t}"' for t in brand) + ")"
            expression = f"{expression} AND {named}" if expression else named
        where, values = self._where(filters)
        if not expression and filters.get("country") and self.countries is not None:
            # Walk the country's own list instead of the whole catalog.
            sql = (
                f"SELECT {LIGHT} FROM side.sold o CROSS JOIN products p ON p.id=o.id"
                f" WHERE o.country=? AND o.id>=?{where} ORDER BY o.id LIMIT ?"
            )
            return self.sql(sql, [filters["country"], start, *values, limit])
        if not expression:
            sql = f"SELECT {LIGHT} FROM products p WHERE p.id>=?{where} ORDER BY p.id LIMIT ?"
            return self.sql(sql, [start, *values, limit])
        # CROSS JOIN pins the plan: walk the postings in popularity order, then filter.
        return self.sql(
            f"SELECT {LIGHT} FROM docs CROSS JOIN products p ON p.id=docs.rowid"
            f" WHERE docs MATCH ? AND docs.rowid>=?{where} ORDER BY docs.rowid LIMIT ?",
            [expression, start, *values, limit],
        )

    def candidates(self, groups, filters):
        """All terms first. Relax by one term only when too little matches."""
        def clause(parts):
            return " AND ".join(
                "(" + " OR ".join(f'"{t}"' for t in forms) + ")" for forms in parts
            )

        found = {r[0]: r for r in self._match(clause(groups), filters)}
        if groups and self.generic_start and not filters.get("brand"):
            generic = self._match(clause(groups), filters, self.generic_start, 120)
            found.update((r[0], r) for r in generic)
        if len(found) < 10 and 1 < len(groups) <= 8:
            for skip in range(len(groups)):
                kept = groups[:skip] + groups[skip + 1 :]
                found.update((r[0], r) for r in self._match(clause(kept), filters, 0, 80))
        return list(found.values())

    def browse(self, text, filters, after=0, limit=50):
        """One page of the catalog in popularity order, without ranking."""
        digits = text.replace(" ", "")
        if digits.isdigit():
            row = self.lookup(digits)
            return {"items": [row] if row else [], "next": None}
        words = self.normalize(text).split()[:12]
        if text and not words:
            return {"items": [], "next": None}
        expression = " AND ".join(f'"{w}"' for w in words)
        excluded = self._excluded(filters)
        found = self._match(expression, filters, after + 1, limit)
        ids = [r[0] for r in self._drop(found, excluded)]
        return {"items": self.records(ids), "next": found[-1][0] if len(found) == limit else None}

    def _dense(self, query, limit):
        if self.vectors is None:
            return {}
        similarity = self.vectors @ self.encode([query])[0]
        limit = min(limit, len(similarity) - 1)
        top = np.argpartition(-similarity, limit)[:limit]
        return {
            int(i) + 1: float(similarity[i]) for i in top[np.argsort(-similarity[top])]
        }

    def rank(self, query, mode, filters, k=10, expand=lambda q: q):
        """Return (score, id) pairs, best first."""
        excluded = self._excluded(filters)
        if not query:
            rows = self._drop(self._match("", filters), excluded)
            return [(0.0, r[0]) for r in rows[:k]]
        literal = query
        if mode in ("smart", "hybrid"):
            query = expand(query)
        tokens = list(dict.fromkeys(query.split()))[:12]
        tokens = [t for t in tokens if t not in STOP] or tokens
        groups = []
        for token in tokens:
            forms = like_forms(token)
            if mode in ("smart", "hybrid"):
                other = self.correct(token)
                if other:
                    forms.append(other)
            groups.append(forms)
        idf = [
            math.log(1 + self.count / (1 + max(self.frequency.get(t, 0) for t in forms)))
            for forms in groups
        ]
        known = any(f in self.frequency for forms in groups for f in forms)
        # Subword vectors give nonsense words confident neighbours, so require one real word.
        dense = self._dense(query, 200) if mode != "bm25" and known else {}
        if mode == "semantic":
            rows, scored = self._light(list(dense), filters, excluded), []
            return [(dense[r[0]], r[0]) for r in rows][:k]
        rows = self._drop(self.candidates(groups, filters), excluded)
        have = {r[0] for r in rows}
        if mode != "bm25":
            near = [i for i, s in dense.items() if s >= 0.5 and i not in have][:60]
            rows += self._light(near, filters, excluded)
        total = sum(idf) or 1
        scored, covered = [], 0.0
        for r in rows:
            i, name, brand, category, categories, scans, complete, kcal, source, alias = r
            words = {
                "name": self.normalize(name + " " + alias),
                "brand": self.normalize(brand),
                "category": self.normalize(categories),
            }
            sets = {key: set(text.split()) for key, text in words.items()}
            lexical = 0.0
            for forms, weight in zip(groups, idf):
                lexical += weight * max(
                    (
                        FIELD_WEIGHT[key] * (1 if n == 0 else 0.92)
                        for key, present in sets.items()
                        for n, form in enumerate(forms)
                        if form in present
                    ),
                    default=0,
                )
            score = lexical / total
            covered = max(covered, score)
            if mode == "bm25":
                scored.append((round(score, 6), i))
                continue
            if mode == "smart":
                title = self.normalize(name)
                both = f"{words['brand']} {title}".strip()
                score += 0.55 * max(
                    fuzz.ratio(query, title),
                    fuzz.ratio(query, both),
                    fuzz.ratio(query, f"{title} {words['brand']}"),
                ) / 100
                if literal in (title, both, f"{title} {words['brand']}"):
                    score += 0.6
                # A one-word query that names the head category wants that food.
                if any(f in self.normalize(category).split() for f in groups[-1]):
                    score += 0.12
                if source == "usda":
                    # "apples, raw, with skin": reward the head noun, prefer raw.
                    head = title.split()[:1]
                    if head and any(head[0] == f for f in groups[0]):
                        score += 0.6 + (0.5 if " raw" in title else 0)
                score += 0.3 * math.log1p(scans) / math.log1p(self.max_scans)
                score += 0.05 * complete + (0.05 if kcal is not None else 0)
            scored.append((round(score, 6), i))
        if mode != "bm25":
            # A description such as "yellow condiment" shares few words with its answer.
            weight = 0.5 if covered >= 0.8 else 2.0
            scored = [(round(s + weight * dense.get(i, 0), 6), i) for s, i in scored]
        scored.sort(key=lambda s: (-s[0], s[1]))
        if mode != "smart":
            return scored[:k]
        # Show at most two rows with the same title before other products get a turn.
        titles = {r[0]: self.normalize(r[1]) for r in rows}
        first, rest, seen = [], [], {}
        for item in scored:
            title = titles[item[1]]
            seen[title] = seen.get(title, 0) + 1
            (first if seen[title] <= 2 else rest).append(item)
            if len(first) == k:
                break
        return (first + rest)[:k]

    def _light(self, ids, filters, excluded):
        """Candidate columns for given ids, in the given order, after filters."""
        if not ids:
            return []
        where, values = self._where(filters)
        rows = self.sql(
            f"SELECT {LIGHT} FROM products p WHERE p.id IN ({','.join('?' * len(ids))}){where}",
            [*ids, *values],
        )
        brand = self.normalize(filters.get("brand") or "")
        rows = [r for r in rows if brand in self.normalize(r[2])]
        place = {i: n for n, i in enumerate(ids)}
        return sorted(self._drop(rows, excluded), key=lambda r: place[r[0]])

    # Comparison --------------------------------------------------------------

    def alternatives(self, row, goal, filters=None, k=10):
        """Popular, internally consistent products of the same specific category."""
        filters = filters or {}
        category = row["category"]
        if self.normalize(category) in GENERIC or row.get(goal) in (None, ""):
            return []
        where, values = self._where(filters)
        better, order = {
            "protein": (">", "DESC"),
        }.get(goal, ("<", "ASC"))
        # A saving under ten percent is within normal labelling tolerance.
        bound = row[goal]
        if goal != "nutriscore":
            bound *= 1.1 if goal == "protein" else 0.9
        pool = self.sql(
            f"SELECT p.id,p.{goal},p.brand FROM products p WHERE p.category=? AND p.basis=?"
            f" AND p.code!=? AND p.{goal} IS NOT NULL AND p.{goal}!='' AND p.{goal}{better}?"
            f" AND p.kcal IS NOT NULL AND p.flags='' AND p.scans>0{where} ORDER BY p.id LIMIT 300",
            [category, row["basis"], row["barcode"], bound, *values],
        )
        brand = self.normalize(filters.get("brand") or "")
        pool = [p for p in pool if brand in self.normalize(p[2])]
        pool = self._drop(pool, self._excluded(filters))[:120]
        pool.sort(key=lambda p: ((-p[1] if order == "DESC" else p[1]), p[0]))
        return self.records([p[0] for p in pool[:k]])


def embed(path, encode, normalize, top):
    """Encode the most scanned products. Run once after building the catalog."""
    path = Path(path)
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    rows = db.execute(
        "SELECT name,brand,category FROM products WHERE scans>0 ORDER BY id LIMIT ?", (top,)
    ).fetchall()
    texts = [" ".join(map(normalize, r)) for r in rows]
    # Similar lengths share a batch, which avoids most padding work.
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    vectors = np.empty((len(texts), 384), dtype=np.float32)
    for start in range(0, len(order), 128):
        batch = order[start : start + 128]
        vectors[batch] = encode([texts[i] for i in batch])
    # Replace in one step, because a running server maps the current file.
    partial = path.with_name(path.stem + "-vectors.part.npy")
    np.save(partial, vectors)
    partial.replace(path.with_name(path.stem + "-vectors.npy"))
    return len(texts)
