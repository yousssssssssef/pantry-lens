"""Known-item search over the full catalog, with controlled query corruption.

Targets are drawn from scanned products. A result counts when its normalized name and
first brand equal the target, because the catalog holds several codes for one product.
"""

import json
import random
import statistics
import time

from retrieval import ROOT, Index, normalize

N = 300


def corrupt(text, rng):
    """One keyboard-style edit in the longest word."""
    words = text.split()
    i = max(range(len(words)), key=lambda n: len(words[n]))
    w = words[i]
    p = rng.randrange(1, len(w) - 1)
    words[i] = rng.choice(
        [w[:p] + w[p + 1 :], w[:p] + w[p] + w[p:], w[: p - 1] + w[p] + w[p - 1] + w[p + 1 :]]
    )
    return " ".join(words)


def run():
    index = Index([], ROOT / "local/catalog.sqlite3")
    store = index.store
    rng = random.Random(20261223)
    limit = store.sql("SELECT count(*) FROM products WHERE scans>=3")[0][0]
    targets = []
    while len(targets) < N:
        row = store.records([rng.randrange(1, limit)])[0]
        name, brand = normalize(row["name"]), normalize(row["brand"].split(",")[0])
        if len(name) >= 6 and brand and max(map(len, name.split())) >= 5:
            targets.append((name, brand, row["barcode"]))
    tasks = {
        "brand and name": lambda n, b: n if b in n else f"{b} {n}",
        "one typo": lambda n, b: corrupt(n if b in n else f"{b} {n}", rng),
        "one word missing": lambda n, b: " ".join((n if b in n else f"{b} {n}").split()[:-1]) or n,
        "name only": lambda n, b: n,
    }
    index.search("warm up", "smart")
    result = {"catalog": store.count, "targets": N, "tasks": {}}
    for task, make in tasks.items():
        queries = [(make(n, b), n, b) for n, b, _ in targets]
        result["tasks"][task] = {}
        for mode in ("bm25", "semantic", "hybrid", "smart"):
            ranks, times = [], []
            for q, name, brand in queries:
                start = time.perf_counter()
                hits = index.search(q, mode, k=10)
                times.append((time.perf_counter() - start) * 1000)
                ranks.append(
                    next(
                        (
                            i
                            for i, h in enumerate(hits, 1)
                            if normalize(h["name"]) == name and brand in normalize(h["brand"])
                        ),
                        0,
                    )
                )
            times.sort()
            row = result["tasks"][task][mode] = {
                "top1": round(ranks.count(1) / N, 3),
                "top5": round(sum(0 < r <= 5 for r in ranks) / N, 3),
                "mrr10": round(statistics.mean(1 / r if r else 0 for r in ranks), 3),
                "ms": round(times[N // 2], 1),
                "p95": round(times[int(N * 0.95)], 1),
            }
            print(f"{task:18}{mode:10}{row}", flush=True)
    codes = [c for _, _, c in targets]
    start = time.perf_counter()
    correct = sum(index.lookup(c)["barcode"] == c for c in codes)
    result["barcode"] = {
        "correct": correct,
        "ms": round((time.perf_counter() - start) * 1000 / N, 3),
    }
    print(result["barcode"])
    (ROOT / "docs/results-scale.json").write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    run()
