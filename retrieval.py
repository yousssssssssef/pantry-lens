"""Local sparse and dense retrieval. No network calls or mutable session state."""

import hashlib
from copy import copy
from threading import Lock
import json
import re
import sqlite3
from pathlib import Path

import numpy as np
import onnxruntime as ort
from rapidfuzz import fuzz, process
from nutrients import NUTRIENTS, mentions
from places import codes as country_codes
from store import Store
from textnorm import normalize
from tokenizers import Padding, Tokenizer, Truncation

ROOT = Path(__file__).resolve().parent
EXPANSIONS = {
    "نوتيلا": "nutella",
    "نوتيلاا": "nutella",
    "لبن": "milk",
    "حليب": "milk",
    "زبادي": "yogurt",
    "شوكولاته": "chocolate",
    "جبنه": "cheese",
    "عصير": "juice",
    "بسكويت": "biscuits",
    "شوفان": "oats",
    "شيبسي": "chips",
    "قهوه": "coffee",
    "زبدة الفول السوداني": "peanut butter",
    "زبدة فول سوداني": "peanut butter",
    "زيت زيتون": "olive oil",
    "زيت": "oil",
    "زبدة": "butter",
    "خبز": "bread",
    "عيش": "bread",
    "أرز": "rice",
    "رز": "rice",
    "مكرونة": "pasta",
    "معكرونة": "pasta",
    "تونة": "tuna",
    "سمك": "fish",
    "دجاج": "chicken",
    "فراخ": "chicken",
    "لحم": "beef",
    "بيض": "egg",
    "عسل": "honey",
    "مربى": "jam",
    "شاي": "tea",
    "ماء": "water",
    "مياه": "water",
    "سكر": "sugar",
    "ملح": "salt",
    "حمص": "hummus",
    "فول": "fava beans",
    "عدس": "lentils",
    "طحينة": "tahini",
    "حلاوة": "halva",
    "تمر": "dates",
    "بلح": "dates",
    "تفاح": "apple",
    "موز": "banana",
    "برتقال": "orange",
    "مانجو": "mango",
    "طماطم": "tomato",
    "بطاطس": "potato",
    "كاتشب": "ketchup",
    "مايونيز": "mayonnaise",
    "مستردة": "mustard",
    "كولا": "cola",
    "كوكاكولا": "coca cola",
    "بيبسي": "pepsi",
    "حبوب الإفطار": "breakfast cereal",
    "كورن فليكس": "corn flakes",
    "آيس كريم": "ice cream",
    "شوكولاتة": "chocolate",
    "شكولاتة": "chocolate",
    "قشطة": "cream",
    "بروتين": "protein",
    "soda": "soft drink",
    "porridge": "oats",
    "yoghurt": "yogurt",
    "crisps": "chips",
    "cocoa spread": "chocolate spread",
}


_ARABIC = {normalize(k): v for k, v in EXPANSIONS.items()}
_PHRASES = re.compile(
    r"\b(?:ال)?(" + "|".join(sorted(map(re.escape, _ARABIC), key=len, reverse=True)) + r")\b"
)


def expand(q):
    """Map known food words to English, longest phrase first, in a single pass."""
    return _PHRASES.sub(lambda m: _ARABIC[m[1]], q)


def complete(row):
    """Give snapshot and older local records the fields introduced in version 3."""
    blank = dict(quantity="", serving="", nutriscore="", nova=None, modified=0, generic=False)
    lists = {k: [] for k in ("traces", "additives", "labels", "countries", "flags")}
    return {**dict.fromkeys(NUTRIENTS), **blank, **lists, "photos": {}, **row}


class Index:
    store = None
    # Entries that people added for everyone. Shared by every view of the index.
    community = None
    home = None

    def __init__(self, subset=None, store=None):
        self.rows = [
            complete(r) for r in json.loads((ROOT / "data/products.json").read_bytes())
        ]
        if subset is not None:
            lookup = {r["id"]: r for r in self.rows}
            self.rows = [lookup[i] for i in subset]
        docs = self._build()
        self.tokenizer = Tokenizer.from_file(str(ROOT / "model/tokenizer.json"))
        self.tokenizer.padding = Padding()
        self.tokenizer.truncation = Truncation(96)
        self.tokenizer = self.tokenizer.compile()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 3
        opts.inter_op_num_threads = 1
        model = ROOT / "model/model.onnx"
        self.session = ort.InferenceSession(
            str(model), opts, providers=["CPUExecutionProvider"]
        )
        corpus = [" ".join(d) for d in docs]
        digest = hashlib.sha256(
            model.read_bytes()
            + (ROOT / "model/tokenizer.json").read_bytes()
            + json.dumps(corpus).encode()
            + b"pool96-v1"
        ).hexdigest()
        path = ROOT / "data" / f"{digest}.npy"
        if not corpus:
            self.vectors = np.empty((0, 384), dtype=np.float32)
        elif not path.exists():
            vectors = np.vstack(
                [self.encode(corpus[i : i + 32]) for i in range(0, len(corpus), 32)]
            )
            np.save(path, vectors)
        if corpus:
            self.vectors = np.load(path, allow_pickle=False)
        if store:
            self.store = Store(store, self.encode, normalize)

    def at(self, home):
        """The same index for a person in one country, whose entries win for shared barcodes."""
        view = copy(self)
        view.home = home or None
        return view

    def find(self, identifier):
        """A reviewed or live record wins over the public catalog."""
        if "@" in identifier:
            return self.community.find(identifier) if self.community else None
        return self.by_id.get(identifier) or (
            self.store.find(identifier) if self.store else None
        )

    def lookup(self, code):
        """The person's own record, then the community, then public records."""
        own = self.codes.get(code.zfill(14))
        if own and not own.get("live"):
            return own
        shared = self.community.lookup(code, self.home) if self.community else None
        return shared or own or (self.store.lookup(code) if self.store else None)

    @property
    def count(self):
        shared = self.community.count if self.community else 0
        if not self.store:
            return len(self.rows) + shared
        return shared + self.store.count + sum(
            self.store.lookup(r["barcode"]) is None for r in self.rows
        )

    def search(self, q, mode="smart", filters=None, k=10):
        """Merge own products, community entries and the public catalog."""
        filters = filters or {}
        only = filters.get("source") == "community"
        found = [] if only else self._search(q, mode, filters, k)
        query = normalize(q)
        chosen = any(v not in (None, "") for v in filters.values())
        if not self.community or not (query or (chosen and not q.strip())):
            return found
        shared = self.community.search(expand(query), filters, self.home, k)
        own = {r["barcode"].zfill(14) for r in found if r.get("local")}
        shared = [r for r in shared if r["barcode"].zfill(14) not in own]
        codes = {r["barcode"].zfill(14) for r in shared}
        found = [r for r in found if r.get("local") or r["barcode"].zfill(14) not in codes]
        mine = [r for r in found if r.get("local")]
        # Community and catalog scores share one scale. The sort keeps each list's own order.
        public = [r for r in found if not r.get("local")]
        merged = sorted(shared + public, key=lambda r: -r["score"]) if query else shared + public
        return (mine + merged)[:k]

    def _search(self, q, mode, filters, k):
        if not self.store:
            return self.rank(q, mode, filters, k)
        query = normalize(q)
        if not query and (q.strip() or not any(v not in (None, "") for v in filters.values())):
            return []
        mine = self.rank(q, mode, filters, k) if self.rows else []
        exact = self.labels.get(query, set())
        words = set(query.split())
        mine = [
            r
            for r in mine
            if any(self.rows[i]["id"] == r["id"] for i in exact)
            or words & set(normalize(f"{r['name']} {r['brand']} {' '.join(r['aliases'])}").split())
        ]
        ranked = self.store.rank(query, mode, filters, k, expand)
        public = [
            dict(row, score=score)
            for (score, _), row in zip(ranked, self.store.records([i for _, i in ranked]))
        ]
        kept = {r["barcode"].zfill(14) for r in self.rows}
        public = [r for r in public if not r["barcode"] or r["barcode"].zfill(14) not in kept]
        return (mine + public)[:k]

    def _build(self):
        self.by_id = {r["id"]: r for r in self.rows}
        self.codes = {r["barcode"].zfill(14): r for r in self.rows if r["barcode"]}
        self.sql_lock = Lock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute(
            "CREATE VIRTUAL TABLE docs USING fts5(name,brand,category,aliases)"
        )
        docs = [
            tuple(
                map(
                    normalize,
                    [r["name"], r["brand"], r["category"], " ".join(r["aliases"])],
                )
            )
            for r in self.rows
        ]
        self.db.executemany("INSERT INTO docs VALUES (?,?,?,?)", docs)
        self.db.commit()
        self.vocab = sorted(set(" ".join(" ".join(d) for d in docs).split()))
        self.labels = {}
        for i, r in enumerate(self.rows):
            for label in (
                r["name"],
                r["brand"] + " " + r["name"],
                r["name"] + " " + r["brand"],
            ):
                self.labels.setdefault(normalize(label), set()).add(i)
        self.docs = docs
        return docs

    def extend(self, local, previous=None):
        view = copy(self)
        local = [complete(r) for r in local]
        view.rows = self.rows + local
        docs = view._build()
        cache = (
            {}
            if previous is None
            else {
                doc: v
                for doc, v in zip(
                    previous.docs[len(self.rows) :], previous.vectors[len(self.rows) :]
                )
            }
        )
        new = list(
            dict.fromkeys(doc for doc in docs[len(self.rows) :] if doc not in cache)
        )
        for i in range(0, len(new), 32):
            group = new[i : i + 32]
            cache.update(zip(group, self.encode([" ".join(doc) for doc in group])))
        view.vectors = (
            np.vstack([self.vectors] + [cache[d] for d in docs[len(self.rows) :]])
            if local
            else self.vectors
        )
        return view

    def _lexical(self, expr):
        with self.sql_lock:
            return self.db.execute(
                "SELECT rowid-1,bm25(docs,5,3,2,1) FROM docs WHERE docs MATCH ? ORDER BY 2,rowid",
                (expr,),
            ).fetchall()

    def encode(self, texts):
        batch = self.tokenizer.encode_batch(texts)
        mask = np.array([t.attention_mask for t in batch], dtype=np.int64)
        out = self.session.run(
            None,
            {
                "input_ids": np.array([t.ids for t in batch], dtype=np.int64),
                "attention_mask": mask,
                "token_type_ids": np.zeros_like(mask),
            },
        )[0]
        pooled = (out * mask[:, :, None].astype("float32")).sum(axis=1)
        return pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9)

    def rank(self, q, mode="hybrid", filters=None, k=10):
        f = filters or {}

        def allowed(r):
            for field, key, sign in [
                ("sugar", "max_sugar", 1),
                ("protein", "min_protein", -1),
                ("kcal", "max_kcal", 1),
            ]:
                if f.get(key) is not None and (
                    r[field] is None or sign * r[field] > sign * f[key]
                ):
                    return False
            if f.get("brand") and normalize(f["brand"]) not in normalize(r["brand"]):
                return False
            if f.get("category") and normalize(f["category"]) not in normalize(r["category"]):
                return False
            if f.get("nutriscore") and f["nutriscore"] != r["nutriscore"]:
                return False
            if f.get("country") and f["country"] not in country_codes(
                ", ".join(r["countries"]).replace("-", " ")
            ):
                return False
            if f.get("exclude"):
                if not r["ingredients"].strip():
                    return False
                haystack = normalize(r["ingredients"] + " " + " ".join(r["allergens"]))
                if any(
                    normalize(term) in haystack or mentions(term, r["ingredients"])
                    for term in f["exclude"].split(",")
                    if term.strip()
                ):
                    return False
            return True

        ids = {i for i, r in enumerate(self.rows) if allowed(r)}
        query = normalize(q)
        if not query:
            return (
                [dict(self.rows[i], score=0.0) for i in sorted(ids)[:k]]
                if not q.strip() and any(v is not None and v != "" for v in f.values())
                else []
            )
        literal = query
        if mode in ("hybrid", "smart"):
            query = expand(query)
            corrected = []
            for token in query.split():
                hit = (
                    process.extractOne(
                        token, self.vocab, scorer=fuzz.ratio, score_cutoff=84
                    )
                    if len(token) >= 5 and token not in self.vocab
                    else None
                )
                corrected.append(hit[0] if hit else token)
            query = " ".join(corrected)
        sparse, dense = {}, {}
        if mode != "semantic":
            expr = " OR ".join('"' + t + '"' for t in query.split())
            sparse = {i: -score for i, score in self._lexical(expr) if i in ids}
        if mode != "bm25":
            sims = self.vectors @ self.encode([query])[0]
            dense = {
                int(i): float(sims[i])
                for i in np.argsort(-sims, kind="stable")
                if i in ids
            }
        if mode in ("hybrid", "fusion", "smart"):
            scores = {}
            for ranking in (sparse, dense):
                for pos, i in enumerate(list(ranking)[:50], 1):
                    if ranking is dense and dense[i] < 0.32:
                        break
                    scores[i] = scores.get(i, 0) + 1 / (60 + pos)
        else:
            scores = sparse if mode == "bm25" else dense
        if mode == "smart":
            # An exact full name or full brand/name pair outranks partial overlap.
            exact = self.labels.get(literal, set()) & ids
            for i in exact:
                scores[i] = 1 + scores.get(i, 0)
        return [
            dict(self.rows[i], score=round(scores[i], 8))
            for i in sorted(scores, key=lambda i: (-scores[i], i))[:k]
        ]


if __name__ == "__main__":
    print("Indexed", len(Index().rows), "products")
