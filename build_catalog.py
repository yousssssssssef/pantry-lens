"""Build the full on-device catalog from public exports.

Input   Open Food Facts CSV export (ODbL 1.0) and, optionally, USDA SR Legacy (CC0).
Output  one read-only SQLite file whose row order is descending popularity.

Row order matters. FTS5 returns matches in rowid order, so a query can stop after a
few hundred matches and still hold the most scanned products (see store.py).
"""

import argparse
import csv
import gzip
import html
import io
import itertools
import json
import multiprocessing
import os
import re
import sqlite3
import time
import urllib.request
import zipfile
from pathlib import Path

from catalog import valid
from nutrients import NUTRIENTS, audit
from textnorm import normalize

ROOT = Path(__file__).resolve().parent
OFF_URL = "https://openfoodfacts-ds.s3.eu-west-3.amazonaws.com/en.openfoodfacts.org.products.csv.gz"
USDA_URL = "https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip"
COLUMNS = {
    "kcal": "energy-kcal_100g",
    "fat": "fat_100g",
    "satfat": "saturated-fat_100g",
    "carbs": "carbohydrates_100g",
    "sugar": "sugars_100g",
    "fiber": "fiber_100g",
    "protein": "proteins_100g",
    "salt": "salt_100g",
}
USDA_IDS = {
    "1008": "kcal",
    "1004": "fat",
    "1258": "satfat",
    "1005": "carbs",
    "2000": "sugar",
    "1079": "fiber",
    "1003": "protein",
    "1093": "salt",
}
LIQUID = re.compile(r"\d\s*(?:ml|cl|dl|l|litres?|liters?|fl\.? ?oz)\b", re.I)
SOLID = re.compile(r"\d\s*(?:g|kg|mg|gr|grams?|oz|lbs?)\b", re.I)
IMAGE = re.compile(r"/images/products/([0-9/]+)/((?:front|ingredients|nutrition)_\w+\.\d+)\.")
FIELDS = (
    ["code", "gtin", "name", "brand", "quantity", "category", "categories", "basis"]
    + ["basis_inferred"]
    + list(NUTRIENTS)
    + ["serving", "ingredients", "allergens", "traces", "additives", "labels"]
    + ["countries", "nutriscore", "nova", "front", "back", "panel"]
    + ["flags", "modified", "scans", "completeness", "aliases", "source"]
)


def text(value):
    """Decode HTML entities that contributors pasted into the source."""
    value = (value or "").strip()
    return html.unescape(value) if "&" in value else value


def number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if value == value and abs(value) != float("inf") else None


def tags(text):
    """Language-tagged list to readable English-first names."""
    return ", ".join(
        t.removeprefix("en:").replace("-", " ") for t in (text or "").split(",") if t
    )


def basis(row):
    """The export omits the measurement basis, so infer it and record that we did."""
    quantity = row["quantity"] or ""
    if LIQUID.search(quantity):
        return "100ml"
    if SOLID.search(quantity):
        return "100g"
    if LIQUID.search(row["serving_size"] or "") and not SOLID.search(
        row["serving_size"] or ""
    ):
        return "100ml"
    return "100ml" if "en:beverages" in (row["categories_tags"] or "") else "100g"


def image(url, code):
    match = IMAGE.search(url or "")
    if not match:
        return ""
    padded = code.zfill(13)
    path = f"{padded[:3]}/{padded[3:6]}/{padded[6:9]}/{padded[9:]}"
    return match[2] if match[1] == path else ""


def convert(row):
    code = (row["code"] or "").strip()
    name = text(row["product_name"]) or text(row["generic_name"])
    if not valid(code) or not normalize(name):
        return None
    values, flags = audit(
        {key: number(row[column]) for key, column in COLUMNS.items()},
        number(row["energy_100g"]),
    )
    if row["data_quality_errors_tags"]:
        flags.append("source-error")
    categories = tags(row["categories_tags"])
    generic = text(row["generic_name"])
    return (
        code,
        int(code),
        name[:180],
        text(row["brands"])[:120],
        (row["quantity"] or "")[:40],
        tags(row["main_category"])[:80],
        categories[:400],
        basis(row),
        1,
        *[values[key] for key in NUTRIENTS],
        (row["serving_size"] or "")[:60],
        text(row["ingredients_text"])[:5000],
        tags(row["allergens_en"])[:400],
        tags(row["traces_tags"])[:400],
        tags(row["additives_tags"])[:600],
        tags(row["labels_tags"])[:400],
        tags(row["countries_tags"])[:200],
        row["nutriscore_grade"] if row["nutriscore_grade"] in tuple("abcde") else "",
        int(row["nova_group"]) if row["nova_group"] in ("1", "2", "3", "4") else None,
        image(row["image_url"], code),
        image(row["image_ingredients_url"], code),
        image(row["image_nutrition_url"], code),
        ",".join(flags),
        int(number(row["last_modified_t"]) or 0),
        int(number(row["unique_scans_n"]) or 0),
        round(number(row["completeness"]) or 0, 3),
        generic[:180] if generic != name else "",
        "off",
    )


def chunks(iterator, size):
    while part := list(itertools.islice(iterator, size)):
        yield part


def convert_lines(job):
    """Worker: parse and convert a block of export lines."""
    header, lines = job
    csv.field_size_limit(10**8)
    reader = csv.DictReader(lines, header, delimiter="\t", quoting=csv.QUOTE_NONE)
    rows = [convert(row) for row in reader if None not in row.values() and None not in row]
    return len(lines), [row for row in rows if row]


def search_text(rows):
    """Worker: normalized full-text columns."""
    return [
        (i, normalize(f"{name} {alias}"), normalize(brand), normalize(categories))
        for i, name, alias, brand, categories in rows
    ]


def read_off(path, pool, limit=None):
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="\n") as handle:
        header = next(handle).rstrip("\n").split("\t")
        lines = itertools.islice(handle, limit)
        yield from pool.imap(convert_lines, ((header, c) for c in chunks(lines, 4000)))


def read_usda(path):
    """Generic foods without a barcode: fruit, rice, plain meat and so on."""
    with zipfile.ZipFile(path) as archive:

        def table(name):
            member = next(n for n in archive.namelist() if n.endswith("/" + name))
            return csv.DictReader(io.TextIOWrapper(archive.open(member), "utf-8"))

        groups = {r["id"]: r["description"] for r in table("food_category.csv")}
        nutrients = {}
        for r in table("food_nutrient.csv"):
            if key := USDA_IDS.get(r["nutrient_id"]):
                amount = number(r["amount"])
                # Sodium is reported in mg. Label salt is sodium x 2.5.
                nutrients.setdefault(r["fdc_id"], {})[key] = (
                    amount * 2.5 / 1000 if key == "salt" and amount is not None else amount
                )
        for r in table("food.csv"):
            found = nutrients.get(r["fdc_id"], {})
            values, flags = audit({k: found.get(k) for k in NUTRIENTS})
            group = groups.get(r["food_category_id"], "").lower()
            record = dict.fromkeys(FIELDS, "")
            record.update(values)
            record.update(
                code="fdc" + r["fdc_id"],
                gtin=None,
                name=r["description"][:180],
                category=group,
                categories=group,
                basis="100g",
                basis_inferred=0,
                nova=None,
                flags=",".join(flags),
                modified=1522540800,
                scans=0,
                completeness=1,
                source="usda",
            )
            yield tuple(record[f] for f in FIELDS)


def build(off, usda, output, limit=None):
    start = time.time()
    temporary = output.with_suffix(".building")
    temporary.unlink(missing_ok=True)
    db = sqlite3.connect(temporary)
    db.executescript(
        "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-800000;"
        "PRAGMA temp_store=FILE;"
    )
    columns = ",".join(FIELDS)
    marks = ",".join("?" * len(FIELDS))
    db.execute(f"CREATE TEMP TABLE raw({columns})")
    read = 0

    pool = multiprocessing.Pool(max(1, (os.cpu_count() or 2) - 4))
    for size, rows in read_off(off, pool, limit):
        read += size
        db.executemany(f"INSERT INTO raw VALUES({marks})", rows)
    print(f"read {read:,} rows in {time.time() - start:.0f}s", flush=True)
    if usda:
        db.executemany(f"INSERT INTO raw VALUES({marks})", read_usda(usda))
    # Integer affinity on the primary key gives popularity order. Duplicated codes keep
    # the most scanned, most complete copy.
    db.executescript(
        f"""
        CREATE TABLE products(id INTEGER PRIMARY KEY,{columns});
        INSERT INTO products({columns})
        SELECT {columns} FROM (
            SELECT *, row_number() OVER (
                PARTITION BY coalesce(gtin, code) ORDER BY scans DESC, completeness DESC
            ) AS copy FROM raw)
        WHERE copy=1 ORDER BY gtin IS NULL, scans DESC, completeness DESC, code;
        DROP TABLE raw;
        CREATE UNIQUE INDEX by_gtin ON products(gtin) WHERE gtin IS NOT NULL;
        CREATE INDEX by_code ON products(code) WHERE gtin IS NULL;
        CREATE INDEX by_category ON products(category, id);
        CREATE VIRTUAL TABLE docs USING fts5(
            name, brand, category, content='', columnsize=0, detail=column);
        """
    )
    print(f"stored in {time.time() - start:.0f}s", flush=True)
    cursor = db.execute("SELECT id,name,aliases,brand,categories FROM products ORDER BY id")
    # The cursor belongs to this thread, so hand the workers bounded batches.
    for batch in chunks(chunks(cursor, 5000), 40):
        for rows in pool.map(search_text, batch):
            db.executemany(
                "INSERT INTO docs(rowid,name,brand,category) VALUES(?,?,?,?)", rows
            )
    pool.close()
    db.executescript(
        """
        INSERT INTO docs(docs) VALUES('optimize');
        CREATE VIRTUAL TABLE temp.terms USING fts5vocab('main','docs','row');
        CREATE TABLE vocabulary(term TEXT PRIMARY KEY, n INTEGER) WITHOUT ROWID;
        INSERT INTO vocabulary SELECT term, doc FROM temp.terms WHERE doc>=3;
        DROP TABLE temp.terms;
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
        """
    )
    count = db.execute("SELECT count(*) FROM products").fetchone()[0]
    meta = dict(
        products=count,
        generic_start=db.execute(
            "SELECT coalesce(min(id),0) FROM products WHERE gtin IS NULL"
        ).fetchone()[0],
        read=read,
        built=int(time.time()),
        schema=3,
        exported=int(off.stat().st_mtime),
    )
    db.executemany(
        "INSERT INTO meta VALUES(?,?)", [(k, json.dumps(v)) for k, v in meta.items()]
    )
    db.commit()
    db.execute("ANALYZE")
    db.commit()
    db.close()
    temporary.replace(output)
    print(
        f"{count:,} products, {output.stat().st_size / 1e9:.2f} GB, "
        f"{time.time() - start:.0f}s"
    )


def download(url, path):
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "PantryLens/3.0"})
    print("downloading", url, flush=True)
    with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as out:
        while block := response.read(1 << 20):
            out.write(block)
    partial.replace(path)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--off", type=Path, default=ROOT / "refresh/off/products.csv.gz")
    parser.add_argument("--usda", type=Path, default=ROOT / "refresh/usda/sr_legacy.zip")
    parser.add_argument("--output", type=Path, default=ROOT / "local/catalog.sqlite3")
    parser.add_argument("--limit", type=int, help="read only the first N rows")
    parser.add_argument("--vectors", type=int, default=250_000, help="products to embed")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    build(download(OFF_URL, args.off), download(USDA_URL, args.usda), args.output, args.limit)
    from retrieval import Index
    from store import embed

    start = time.time()
    count = embed(args.output, Index([]).encode, normalize, args.vectors)
    print(f"embedded {count:,} products in {time.time() - start:.0f}s")
