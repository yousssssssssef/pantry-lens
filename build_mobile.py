"""Build the iPhone app's offline catalog and export the shared rules.

The app carries the most scanned products, every product tagged with Egypt and the USDA
generic foods. Other barcodes are looked up online. The rules file comes from the Python
modules, so both apps read labels and name allergens in the same way.
"""

import argparse
import json
import sqlite3
import time
from pathlib import Path

import nutrients
import nutrition
import retrieval
import store
from build_catalog import search_text

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "ios/Resources"
COLUMNS = (
    ["gtin", "code", "name", "brand", "quantity", "category", "basis", "basis_inferred"]
    + list(nutrients.NUTRIENTS)
    + ["serving", "ingredients", "allergens", "traces", "additives", "nutriscore", "nova"]
    + ["front", "back", "panel", "flags", "modified", "scans", "completeness", "aliases"]
)


def rules():
    def pattern(regex):
        return regex.pattern.replace("(?P<", "(?<")

    return {
        "lexicon": {k: pattern(p) for k, p in nutrition.LEXICON.items()},
        "other": pattern(nutrition.OTHER),
        "hundred": pattern(nutrition.HUNDRED),
        "portion": pattern(nutrition.PORTION),
        "size": pattern(nutrition.SIZE),
        "number": pattern(nutrition.NUMBER),
        "allergens": {k: pattern(p) for k, p in nutrients._named.items()},
        "innocent": pattern(nutrients.INNOCENT),
        "limits": nutrients.LIMITS,
        "expansions": retrieval._ARABIC,
        "stop": sorted(store.STOP),
    }


def build(source, output, top):
    start = time.time()
    temporary = output.with_suffix(".building")
    temporary.unlink(missing_ok=True)
    db = sqlite3.connect(temporary)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA page_size=8192;")
    db.execute("ATTACH ? AS full", (f"file:{source}?mode=ro",))
    names = ",".join(COLUMNS)
    db.execute(f"CREATE TABLE products(id INTEGER PRIMARY KEY,{names})")
    chosen = "id<=? OR gtin IS NULL OR countries LIKE '%egypt%'"
    # Full-catalog order is popularity order, and the new row numbers keep it.
    db.execute(
        f"INSERT INTO products({names}) SELECT {names} FROM full.products WHERE {chosen} ORDER BY id",
        (top,),
    )
    db.executescript(
        """
        CREATE UNIQUE INDEX by_gtin ON products(gtin) WHERE gtin IS NOT NULL;
        CREATE INDEX by_category ON products(category, id);
        CREATE VIRTUAL TABLE docs USING fts5(
            name, brand, category, content='', columnsize=0, detail=column);
        """
    )
    rows = db.execute(
        "SELECT p.id,p.name,p.aliases,p.brand,f.categories FROM products p"
        " JOIN full.products f ON f.code=p.code AND f.gtin IS p.gtin ORDER BY p.id"
    ).fetchall()
    db.executemany("INSERT INTO docs(rowid,name,brand,category) VALUES(?,?,?,?)", search_text(rows))
    db.executescript(
        """
        INSERT INTO docs(docs) VALUES('optimize');
        CREATE VIRTUAL TABLE temp.terms USING fts5vocab('main','docs','row');
        CREATE TABLE vocabulary(term TEXT PRIMARY KEY, n INTEGER) WITHOUT ROWID;
        INSERT INTO vocabulary SELECT term, doc FROM temp.terms WHERE doc>=3;
        DROP TABLE temp.terms;
        CREATE TABLE meta(key TEXT PRIMARY KEY, value INTEGER) WITHOUT ROWID;
        """
    )
    count, scans = db.execute("SELECT count(*), max(scans) FROM products").fetchone()
    first = db.execute("SELECT min(id) FROM products WHERE gtin IS NULL").fetchone()[0]
    exported = db.execute("SELECT value FROM full.meta WHERE key='exported'").fetchone()[0]
    db.executemany(
        "INSERT INTO meta VALUES(?,?)",
        [("count", count), ("scans", scans), ("generic", first or 0), ("exported", int(exported))],
    )
    db.commit()
    assert count == len(rows), (count, len(rows))
    db.execute("DETACH full")
    db.execute("VACUUM")
    db.close()
    temporary.replace(output)
    print(f"{count:,} products, {output.stat().st_size / 1e6:.0f} MB, {time.time() - start:.0f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--top", type=int, default=500_000)
    parser.add_argument("--rules", action="store_true", help="export the rules only")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(rules(), ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    (OUT / "rules.json").write_text(text)
    if not args.rules:
        build(ROOT / "local/catalog.sqlite3", OUT / "catalog.sqlite3", args.top)
