"""Run the fixed classroom collection and check repeatability. No web access."""

import hashlib
import json
import math
import statistics
import time

from retrieval import ROOT, Index, normalize


def metrics(ids, grades):
    values = [grades.get(i, 0) for i in ids[:5]]
    hits = sum(x > 0 for x in values)
    precision, recall = hits / 5, hits / len(grades)

    def dcg(v):
        return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(v[:5]))

    return {
        "P5": precision,
        "R5": recall,
        "F1": 2 * hits / (5 + len(grades)),
        "MRR": next((1 / i for i, v in enumerate(values, 1) if v), 0),
        "nDCG": dcg(values) / dcg(sorted(grades.values(), reverse=True)),
        "Top1": int(bool(values and values[0])),
    }


def run():
    data = ROOT / "data"
    topics = json.loads((data / "topics.json").read_text())
    labels = json.loads((data / "judgments.json").read_text())
    index = Index(labels["ids"])
    result = {
        "size": len(index.rows),
        "topics": len(labels["grades"]),
        "hashes": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(data.glob("*.json"))
        },
        "summary": {},
        "queries": {},
    }
    for mode in ["bm25", "semantic", "fusion", "hybrid", "smart"]:
        index.rank("warm up", mode)
        rows = []
        samples = []
        for group, queries in topics.items():
            for q in queries:
                runs = []
                for rep in range(3):
                    t = time.perf_counter()
                    hits = index.rank(q, mode, k=5)
                    samples.append((time.perf_counter() - t) * 1000)
                    runs.append([h["id"] for h in hits])
                assert runs[0] == runs[1] == runs[2], (mode, q, runs)
                rows.append(
                    dict(
                        group=group,
                        query=q,
                        ids=runs[0],
                        **metrics(runs[0], labels["grades"][q]),
                    )
                )
        result["queries"][mode] = rows
        summary = result["summary"][mode] = {}
        for g in ["all", *topics]:
            summary[g] = {
                k: round(
                    statistics.mean(
                        r[k] for r in rows if g == "all" or r["group"] == g
                    ),
                    4,
                )
                for k in ["P5", "R5", "F1", "MRR", "nDCG", "Top1"]
            }
        summary["ms"] = {
            "median": round(statistics.median(samples), 3),
            "p95": round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 3),
        }
        print(mode, summary["all"], summary["ms"])
    full = Index()
    result["catalog_roundtrip"] = sum(
        full.codes[r["barcode"].zfill(14)]["id"] == r["id"] for r in full.rows
    )
    result["catalog_size"] = len(full.rows)
    keys = {}
    for row in full.rows:
        label = normalize(row["brand"] + " " + row["name"])
        keys.setdefault(label, []).append(row["id"])
    # Exact transcription is deliberately an easier, separate task.
    items = [(label, ids[0]) for label, ids in keys.items() if len(ids) == 1]
    known = result["known_item"] = {"n": len(items)}
    for mode in ("bm25", "semantic", "hybrid", "smart"):
        ranks = []
        for label, target in items:
            ids = [r["id"] for r in full.rank(label, mode, k=5)]
            ranks.append(ids.index(target) + 1 if target in ids else 0)
        known[mode] = {
            "first": ranks.count(1),
            "in5": sum(bool(r) for r in ranks),
            "MRR5": round(statistics.mean(1 / r if r else 0 for r in ranks), 4),
        }
    print(known)
    (ROOT / "docs/results-v2.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    run()
