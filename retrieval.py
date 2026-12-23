"""Local sparse and dense retrieval. No network calls or mutable session state."""

import hashlib
from copy import copy
from threading import Lock
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

import numpy as np
import onnxruntime as ort
from rapidfuzz import fuzz, process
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
    "soda": "soft drink",
    "porridge": "oats",
    "yoghurt": "yogurt",
    "crisps": "chips",
    "cocoa spread": "chocolate spread",
}


def normalize(text):
    text = unicodedata.normalize("NFKD", text.casefold()).translate(
        str.maketrans("ةى", "هي")
    )
    return " ".join(
        re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c)))
    )


def expand(q):
    for phrase, english in EXPANSIONS.items():
        q = re.sub(r"\b" + normalize(phrase) + r"\b", english, q)
    return q


class Index:
    def __init__(self, subset=None):
        self.rows = json.loads((ROOT / "data/products.json").read_bytes())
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
        if not path.exists():
            vectors = np.vstack(
                [self.encode(corpus[i : i + 32]) for i in range(0, len(corpus), 32)]
            )
            np.save(path, vectors)
        self.vectors = np.load(path, allow_pickle=False)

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
            if f.get("exclude"):
                if not r["ingredients"].strip():
                    return False
                haystack = normalize(r["ingredients"] + " " + " ".join(r["allergens"]))
                if any(
                    normalize(term) in haystack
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
