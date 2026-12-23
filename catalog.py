"""Collect and normalize the Open Food Facts classroom sample. No network at import."""

import argparse
import gzip
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

FIELDS = (
    "code,product_name,product_name_en,product_name_ar,brands,categories_tags,"
    "ingredients_text,ingredients_text_en,allergens_tags,nutriments,quantity,"
    "countries_tags,states_tags,data_quality_errors_tags,last_modified_t"
)
CATEGORIES = [
    "peanut-butters",
    "yogurts",
    "chocolate-spreads",
    "breakfast-cereals",
    "milks",
    "biscuits",
    "chocolates",
    "cheeses",
    "fruit-juices",
    "breads",
    "salty-snacks",
    "protein-bars",
    "rices",
    "pasta",
    "hummus",
    "canned-fishes",
]
TAGS = [
    "spreads",
    *CATEGORIES,
    "waters",
    "soft-drinks",
    "carbonated-drinks",
    "beverages",
    "crisps",
    "nuts",
    "cakes",
    "oils",
    "coffees",
    "teas",
    "jams",
    "sauces",
]
DIRECT = "3017620422003"


def endpoints():
    yield "nutella", f"https://world.openfoodfacts.org/api/v2/product/{DIRECT}.json"
    yield (
        "eg1",
        "https://eg.openfoodfacts.org/cgi/search.pl?search_terms=&search_simple=1&action=process&json=1&page_size=100",
    )
    for n in (1, 2, 4):
        yield (
            f"egypt-{n}",
            f"https://eg.openfoodfacts.org/api/v2/search?page={n}&page_size=100&fields={FIELDS}",
        )
    for cat in ("peanut-butters", "chocolate-spreads", "milks", "chocolates"):
        yield (
            cat,
            f"https://uk.openfoodfacts.org/api/v2/search?categories_tags_en={cat}&page_size=100&fields={FIELDS}",
        )


def fetch(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for key, url in endpoints():
        path = folder / (key + ".json")
        if path.exists():
            continue
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "FoodIRAcademic/1.0 (macOS; IR coursework)",
                "Accept-Encoding": "gzip",
            },
        )
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=90) as resp:
                    raw = resp.read()
                    if resp.headers.get("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
                break
            except urllib.error.HTTPError as error:
                if error.code not in (502, 503, 504) or attempt == 2:
                    raise
                time.sleep(30 * (attempt + 1))
        json.loads(raw)
        path.write_bytes(raw)
        time.sleep(7)


def valid(code):
    if not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", code) or not int(code):
        return False
    return (
        sum(int(x) * (1 if i % 2 == 0 else 3) for i, x in enumerate(code[::-1])) % 10
        == 0
    )


def nutrient(nut, key, maximum=100):
    x = nut.get(key + "_100g")
    if (
        nut.get(key + "_modifier")
        or type(x) not in (int, float)
        or not 0 <= x <= maximum
    ):
        return None
    return round(x, 3)


def normalize(r):
    code = str(r.get("code", ""))
    name = (
        r.get("product_name_en")
        or r.get("product_name")
        or r.get("product_name_ar")
        or ""
    ).strip()
    if not valid(code) or not name or len(name) > 180:
        return None
    tags = [t[3:] for t in r.get("categories_tags", []) if t.startswith("en:")]
    category = next(
        (tag for tag in TAGS if tag in tags), tags[-1] if tags else "uncategorized"
    )
    basis = r.get("nutrition_data_per")
    unit = basis[3:] if basis in ("100g", "100ml") else r.get("product_quantity_unit")
    if unit not in ("g", "ml"):
        return None
    nut = r.get("nutriments") or {}
    errors = set(r.get("data_quality_errors_tags", []))
    if errors - {"en:nutrition-data-per-serving-missing-serving-size"}:
        return None
    kcal = nutrient(nut, "energy-kcal", 900)
    sugar, protein, fat = [nutrient(nut, k) for k in ("sugars", "proteins", "fat")]
    if kcal is None or sum(x or 0 for x in [sugar, protein, fat]) > 101:
        return None
    if 4 * ((sugar or 0) + (protein or 0)) + 9 * (fat or 0) > kcal * 1.15 + 5:
        return None
    aliases = [
        r.get("product_name"),
        r.get("product_name_ar"),
        *[x.replace("-", " ") for x in tags[-3:]],
    ]
    return {
        "id": code,
        "barcode": code,
        "name": name,
        "brand": r.get("brands") or "",
        "category": category.replace("-", " "),
        "aliases": sorted({s for s in aliases if s and s != name}),
        "ingredients": r.get("ingredients_text_en") or r.get("ingredients_text") or "",
        "allergens": [s.removeprefix("en:") for s in r.get("allergens_tags", [])],
        "kcal": kcal,
        "sugar": sugar,
        "protein": protein,
        "fat": fat,
        "source": "https://world.openfoodfacts.org/product/" + code,
        "basis": "100" + unit,
        "basis_inferred": basis not in ("100g", "100ml"),
    }


def compact(folder, snapshot):
    """Retain normalization inputs and OFF provenance, omit images and user metadata."""
    records = {}
    for key, url in endpoints():
        data = json.loads((folder / (key + ".json")).read_bytes())
        rows = [data["product"]] if key == "nutella" else data["products"]
        page = []
        for r in rows:
            fields = FIELDS.split(",") + ["nutrition_data_per", "product_quantity_unit"]
            row = {k: r[k] for k in fields if k in r and k != "states_tags"}
            row["nutriments"] = {
                k: v
                for k, v in (r.get("nutriments") or {}).items()
                if k.endswith(("_100g", "_modifier"))
                and k.rsplit("_", 1)[0] in {"energy-kcal", "fat", "proteins", "sugars"}
            }
            page.append(row)
        records[url] = page
    snapshot.write_bytes(
        gzip.compress(json.dumps(records, ensure_ascii=False).encode(), mtime=0)
    )


def build(snapshot):
    seen = {}
    records = json.loads(gzip.decompress(snapshot.read_bytes()))
    for rows in records.values():
        for r in rows:
            item = normalize(r)
            if item:
                seen.setdefault(item["id"], item)
    return list(seen.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fetch", type=Path, metavar="CACHE")
    args = parser.parse_args()
    if args.fetch:
        fetch(args.fetch)
        compact(args.fetch, args.snapshot)
    items = build(args.snapshot)
    if not items or items[0]["id"] != DIRECT:
        raise ValueError("Missing reference product")
    args.output.write_text(
        json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(len(items), "unique products")
