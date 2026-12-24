"""Check the Swift core against the Python app and against real labels.

    .venv/bin/python ios/Checks/run.py

Needs the full catalog, ios/Resources from build_mobile.py and the development label photos.
"""

import json
import os
import random
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import nutrition  # noqa: E402
import vision  # noqa: E402
from community import Community, Entry  # noqa: E402
from evaluate_labels import FOLDER, agrees  # noqa: E402
from evaluate_scale import corrupt  # noqa: E402
from nutrients import NUTRIENTS, named_allergens  # noqa: E402
from people import OWNER  # noqa: E402
from places import COUNTRIES  # noqa: E402
from retrieval import ROOT as _  # noqa: E402,F401
from store import Store  # noqa: E402
from textnorm import normalize  # noqa: E402

RESOURCES = ROOT / "ios/Resources"


def shared(ask):
    """The phone and the Mac must agree on records, countries, readings and links."""
    sent = dict(barcode="6222014352416", name="Village rayeb", brand="Test Farm", category="yogurts",
                basis="100g", kcal=60, fat=3, carbs=5, sugar=4, protein=3.2, reviewed=True, serving="30 g",
                aliases=["رايب"], allergens=["milk"], country="EG")  # fmt: skip
    picture = {"front": b"x", "panel": b"x"}
    with TemporaryDirectory() as folder:
        community = Community(folder)
        owner, mona = {"id": OWNER, "name": "You"}, {"id": "mona", "name": "Mona"}
        community.save(Entry(**sent), owner, picture, owner=True)
        time.sleep(1.1)
        community.save(Entry(**{**sent, "country": "SA", "sugar": 5}), mona, picture)
        items = json.dumps({"items": community.shared()})
    reading = json.dumps({
        "draft": {"barcode": "", "name": "Halva", "ingredients": "", "allergens": [], "serving": "40 g"},
        "fields": {"basis": "100g", "kcal": 530.0}, "confidence": {"kcal": 0.95},
        "regions": [{"key": "kcal", "box": [0.1, 0.2, 0.3, 0.4]}], "missing": ["ingredients"],
        "doubt": ["ingredients"], "warnings": [],
    })  # fmt: skip
    link = "https://mac.local:8743/#join=" + "t" * 43 + "&ca=" + "0f" * 32
    broken = ask("shared", [" ".join(sorted(COUNTRIES)), items, reading, link])
    back = {e.country: e for e in map(Entry.model_validate_json, ask("entry", [items]))}
    if back["EG"].model_dump(exclude={"origin"}) != Entry(**sent).model_dump(exclude={"origin"}):
        broken.append("an entry changes when the phone sends it back")
    return broken


def main():
    with TemporaryDirectory() as folder:
        tool = Path(folder) / "check"
        sources = sorted(map(str, (ROOT / "ios/Core").glob("*.swift")))
        sources += [ROOT / "ios/App/OpenFoodFacts.swift", ROOT / "ios/Checks/decisions.swift", ROOT / "ios/Checks/records.swift"]
        subprocess.run(
            ["swiftc", "-O", "-swift-version", "5", "-o", tool, *sources, ROOT / "ios/Checks/main.swift"],
            check=True,
        )

        def ask(kind, data):
            path = Path(folder) / f"{kind}.json"
            path.write_text(json.dumps(data))
            return json.loads(subprocess.check_output([tool, kind, RESOURCES, path]))

        failed = ask("scan", [])
        print("scanner decisions and messages:", "all right" if not failed else failed)

        broken = shared(ask)
        print("shared products:", "all right" if not broken else broken)

        store = Store(ROOT / "local/catalog.sqlite3", None, normalize)
        rng = random.Random(7)
        top = store.sql("SELECT count(*) FROM products WHERE scans>=3")[0][0]
        rows = store.records([rng.randrange(1, top) for _ in range(3000)])

        texts = [r["name"] for r in rows] + [r["ingredients"] for r in rows if r["ingredients"]]
        wrong = [
            t for t, (n, a) in zip(texts, ask("text", texts))
            if n != normalize(t) or a.split(",") != (sorted(named_allergens(t)) or [""])
        ]
        print(f"text and allergens: {len(texts) - len(wrong)} of {len(texts)} equal")

        items = [i for i in json.loads((FOLDER / os.getenv("LABELS", "manifest.json")).read_text())
                 if (FOLDER / f"{i['code']}.jpg").exists()]
        if not os.getenv("LABELS"):
            items = [i for i in items if i["split"] == "dev"]

        def words(item):
            image = vision._image((FOLDER / f"{item['code']}.jpg").read_bytes())
            return dict(words=vision.recognize(image)["words"], width=image.width, height=image.height)

        with ThreadPoolExecutor(2) as pool:
            cases = list(pool.map(words, items))
        python = [nutrition.parse(c["words"], c["width"], c["height"]) for c in cases]
        swift = ask("parse", cases)
        same, differ = 0, []
        for item, p, s in zip(items, python, swift):
            facts = {k: v for k, v in p["fields"].items() if k != "basis"}
            close = facts.keys() == s["facts"].keys() and all(
                abs(facts[k] - s["facts"][k]) < 0.002 for k in facts
            )
            ok = close and p["fields"].get("basis", "") == s["basis"] and p["checks"] == s["checks"]
            ok = ok and all(p["confidence"][k] == s["confidence"][k] for k in facts)
            same += ok
            if not ok:
                differ.append((item["code"], p["fields"], s))
        print(f"label parser: {same} of {len(items)} photos equal")
        for d in differ[:5]:
            print("  ", d)

        out = ask("photos", [str(FOLDER / f"{i['code']}.jpg") for i in items])
        good = read = expected = 0
        for item, s in zip(items, out):
            for k in NUTRIENTS:
                if k in item["truth"]:
                    expected += 1
                    if k in s["facts"]:
                        read += 1
                        good += agrees(s["facts"][k], item["truth"][k])
        times = sorted(s["ms"] for s in out)
        print(f"photos, Swift only: precision {good / read:.3f}, recall {good / expected:.3f}, "
              f"F1 {2 * good / (read + expected):.3f}, median {times[len(times) // 2]:.0f} ms on this Mac")

        targets = []
        for r in rows:
            name, brand = normalize(r["name"]), normalize(r["brand"].split(",")[0])
            if len(name) >= 6 and brand and max(map(len, name.split())) >= 5:
                targets.append((name, brand))
        targets = targets[:300]
        full = [n if b in n else f"{b} {n}" for n, b in targets]
        for title, queries in (
            ("brand and name", full), ("one typo", [corrupt(q, rng) for q in full]),
            ("name only", [n for n, _ in targets]),
        ):
            hits = ask("search", queries)
            first = sum(
                bool(h["codes"]) and normalize(h["codes"][0][1]) == n and b in normalize(h["codes"][0][2])
                for h, (n, b) in zip(hits, targets)
            )
            ms = sorted(h["ms"] for h in hits)
            print(f"search, {title}: first result right {first} of 300, median {ms[150]:.1f} ms, p95 {ms[285]:.1f}")
        codes = [r["barcode"] for r in rows if r["barcode"]]
        found = ask("lookup", codes)
        print(f"barcodes: {sum(a == b for a, b in zip(codes, found))} of {len(codes)}")
        if wrong or differ or failed or broken:
            sys.exit(1)


main()
