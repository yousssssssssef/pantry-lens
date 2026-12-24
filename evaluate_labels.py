"""Score label reading on real package photos, split into development and test sets.

Reference values are the crowd-sourced Open Food Facts records for the same products.
They contain errors, so the scores are a lower bound on agreement with the package.
"""

import argparse
import hashlib
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

from nutrients import NUTRIENTS
from retrieval import ROOT
from store import photo_url

FOLDER = ROOT / "refresh/labels"


def split(code):
    """Assignment depends on the code alone, so it cannot follow the results."""
    return "dev" if hashlib.sha256(code.encode()).digest()[0] < 96 else "test"


def sample(catalog, size, seed=b"labels-v1", skip=()):
    """Popular products with a panel photo and a complete, consistent record."""
    import sqlite3

    db = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    filled = " AND ".join(f"{k} IS NOT NULL" for k in NUTRIENTS if k != "fiber")
    pool = db.execute(
        f"SELECT * FROM products WHERE panel!='' AND flags='' AND {filled} AND id<=150000"
    ).fetchall()
    pool.sort(key=lambda r: hashlib.sha256(seed + r["code"].encode()).digest())
    chosen, languages = [], {}
    for r in pool:
        # Cap each photo language so that French panels do not dominate.
        if r["code"] in skip:
            continue
        language = r["panel"].split("_")[1].split(".")[0]
        if languages.get(language, 0) < size * 0.3:
            languages[language] = languages.get(language, 0) + 1
            chosen.append(
                dict(
                    code=r["code"],
                    language=language,
                    split=split(r["code"]),
                    url=photo_url(r["code"], r["panel"]).replace(".400.", ".full."),
                    truth={k: r[k] for k in NUTRIENTS if r[k] is not None},
                )
            )
        if len(chosen) == size:
            break
    return chosen


def fetch(item):
    path = FOLDER / f"{item['code']}.jpg"
    if not path.exists():
        request = Request(item["url"], headers={"User-Agent": "PantryLens/3.0 (evaluation)"})
        try:
            with urlopen(request, timeout=20) as response:
                path.write_bytes(response.read(12 * 1024 * 1024))
        except OSError:
            return False
    return True


def agrees(value, truth):
    return abs(value - truth) <= max(0.1, 0.03 * truth)


def score(items, analyze, workers):
    def one(item):
        raw = (FOLDER / f"{item['code']}.jpg").read_bytes()
        start = time.perf_counter()
        try:
            out = analyze(raw)
        except ValueError:
            out = {"fields": {}}
        return item, out, (time.perf_counter() - start) * 1000

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(one, items))
    total = {k: [0, 0, 0] for k in NUTRIENTS}
    levels, perfect, answered, rows = {}, 0, 0, []
    for item, out, ms in results:
        fields, truth = out["fields"], item["truth"]
        good = 0
        for key in NUTRIENTS:
            if key in truth:
                total[key][0] += 1
                if fields.get(key) is not None:
                    ok = agrees(fields[key], truth[key])
                    total[key][1] += 1
                    total[key][2] += ok
                    good += ok
                    tier = out.get("confidence", {}).get(key)
                    if tier is not None:
                        levels.setdefault(tier, []).append(ok)
        answered += bool(fields)
        perfect += good == len(truth)
        rows.append(dict(code=item["code"], language=item["language"], good=good,
                         expected=len(truth), read=fields, truth=truth, ms=round(ms)))
    expected, emitted, right = (sum(t[i] for t in total.values()) for i in range(3))
    times = sorted(r["ms"] for r in rows)
    return dict(
        photos=len(items),
        answered=answered,
        all_fields_right=perfect,
        precision=round(right / max(1, emitted), 4),
        recall=round(right / expected, 4),
        f1=round(2 * right / (expected + emitted), 4),
        per_field={
            k: dict(precision=round(c / max(1, e), 3), recall=round(c / max(1, n), 3), n=n)
            for k, (n, e, c) in total.items()
        },
        calibration={
            str(k): dict(n=len(v), correct=round(statistics.mean(v), 3))
            for k, v in sorted(levels.items())
        },
        ms=dict(median=times[len(times) // 2], p95=times[int(0.95 * (len(times) - 1))]),
    ), rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT / "local/catalog.sqlite3")
    parser.add_argument("--size", type=int, default=400)
    parser.add_argument("--split", choices=["dev", "test", "final"], default="dev")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--errors", type=int, default=0, help="print the worst N photos")
    args = parser.parse_args()
    FOLDER.mkdir(parents=True, exist_ok=True)
    manifest = FOLDER / "manifest.json"
    if manifest.exists():
        items = json.loads(manifest.read_text())
    else:
        items = sample(args.catalog, args.size)
        with ThreadPoolExecutor(6) as pool:
            items = [i for i, ok in zip(items, pool.map(fetch, items)) if ok]
        manifest.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    from vision import analyze, warm

    warm()
    if args.split == "final":
        # Photos drawn after the parser was frozen. Never inspect them for development.
        manifest = FOLDER / "final-2.json"
        if manifest.exists():
            items = json.loads(manifest.read_text())
        else:
            seen = {i["code"] for i in items}
            # The first final sample scored an earlier parser, so it is spent.
            if (FOLDER / "final.json").exists():
                seen |= {i["code"] for i in json.loads((FOLDER / "final.json").read_text())}
            items = sample(args.catalog, 220, b"labels-final-2", seen)
            with ThreadPoolExecutor(12) as pool:
                items = [dict(i, split="final") for i, ok in zip(items, pool.map(fetch, items)) if ok]
            manifest.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    chosen = [i for i in items if i["split"] == args.split]
    summary, rows = score(chosen, lambda raw: analyze(raw, "label"), args.workers)
    print(json.dumps(summary, indent=1))
    rows.sort(key=lambda r: r["good"] - r["expected"])
    for r in rows[: args.errors]:
        print(r["code"], r["language"], r["good"], "/", r["expected"], r["read"], r["truth"])
    if args.split == "final":
        (ROOT / "docs/results-labels.json").write_text(
            json.dumps(dict(summary=summary, rows=rows), ensure_ascii=False, indent=1) + "\n"
        )
