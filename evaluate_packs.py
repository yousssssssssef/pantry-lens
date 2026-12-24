"""Score the contribution reader on Egyptian packages: evaluate_packs.py [first] [last]

Each package has a front, an ingredients and a nutrition photo on Open Food Facts. The public
values contain mistakes, for example per-serving numbers stored as per 100 g, so disagreement
is not always a reading error. Packages 0 to 37 were used for development.
"""

import hashlib
import sqlite3
import statistics
import sys
import time
from urllib.request import Request, urlopen

from extract import read_pack
from nutrients import NUTRIENTS
from retrieval import ROOT
from store import photo_url

FOLDER = ROOT / "refresh/packs"
KINDS = ("front", "panel", "back")


def packages(first, last):
    db = sqlite3.connect(f"file:{ROOT / 'local/catalog.sqlite3'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    rows = db.execute(
        "SELECT * FROM products WHERE countries LIKE '%egypt%' AND front!='' AND back!='' AND"
        " panel!='' AND kcal IS NOT NULL AND sugar IS NOT NULL AND ingredients!='' AND flags=''"
    ).fetchall()
    rows.sort(key=lambda r: hashlib.sha256(b"packs-v1" + r["code"].encode()).digest())
    return rows[first:last]


def photos(row):
    FOLDER.mkdir(parents=True, exist_ok=True)
    out = {}
    for kind in KINDS:
        path = FOLDER / f"{row['code']}-{kind}.jpg"
        if not path.exists():
            url = photo_url(row["code"], row[kind]).replace(".400.", ".full.")
            request = Request(url, headers={"User-Agent": "PantryLens/3.0 (evaluation)"})
            with urlopen(request, timeout=20) as response:
                path.write_bytes(response.read(12 * 1024 * 1024))
        out[kind] = path.read_bytes()
    return out


def main(first=0, last=16):
    score = {"sure": [0, 0], "check": [0, 0]}
    known, times = 0, []
    for row in packages(first, last):
        try:
            pictures = photos(row)
            start = time.perf_counter()
            got = read_pack(pictures)
        except (OSError, ValueError) as exc:
            print(row["code"], "skipped:", exc)
            continue
        times.append(time.perf_counter() - start)
        marks = []
        for key in NUTRIENTS:
            if row[key] is None:
                continue
            known += 1
            value = got["fields"].get(key)
            if value is None:
                marks.append(f"{key} -")
                continue
            right = abs(value - row[key]) <= max(0.06 * row[key], 3 if key == "kcal" else 0.11)
            sure = got["confidence"].get(key, 0) >= 0.9  # The form highlights the rest.
            group = score["sure" if sure else "check"]
            group[0] += right
            group[1] += 1
            if not right:
                marks.append(f"{key} {value:g} not {row[key]:g}{'' if sure else ' (check)'}")
        d = got["draft"]
        print(f"{row['code']} {times[-1]:.0f}s {row['brand'][:16]}/{row['name'][:28]} -> "
              f"{d['brand'][:16]}/{d['name'][:28]}/{d['quantity']}/{d['category'][:18]}/"
              f"{got['fields'].get('basis')} ingredients {len(d['ingredients'])}{' (check)' if got['doubt'] else ''} | {'; '.join(marks)}"
              f" {got['warnings'] or ''}", flush=True)  # fmt: skip
    (a, b), (c, d) = score.values()
    print(f"{len(times)} packages, median {statistics.median(times):.1f} s. Marked sure: {a}/{b}"
          f" match. Marked to check: {c}/{d} match. Recall {(a + c) / known:.2f}.")  # fmt: skip


if __name__ == "__main__":
    main(*map(int, sys.argv[1:3]))
