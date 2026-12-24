"""Build a small catalog with the real builder, then search it through the application."""

import csv
import gzip
import json
import os
import re
from pathlib import Path

import pytest

import build_catalog
from dialogue import respond
from nutrients import NUTRIENTS, audit, mentions, named_allergens
from retrieval import Index, normalize
from store import embed, photo_url


def gtin(body):
    digits = [int(c) for c in body]
    return body + str(-sum(d * (3 if i % 2 else 1) for i, d in enumerate(digits)) % 10)


HEADER = sorted(
    set(re.findall(r'row\["(\w+)"\]', Path(build_catalog.__file__).read_text()))
    | set(build_catalog.COLUMNS.values())
)
NUTELLA, LIGHT, MUSTARD, MILK, BAD, PEANUT = (gtin(f"40000000000{n}") for n in range(1, 7))


def line(code, name, brand, category, kcal, fat, sugar, protein, scans, **extra):
    row = dict.fromkeys(HEADER, "")
    row.update(
        code=code, product_name=name, brands=brand, quantity="400 g", main_category=category,
        categories_tags=category, unique_scans_n=str(scans), completeness="0.9",
        last_modified_t="1700000000",
    )
    row.update(
        {"energy-kcal_100g": str(kcal), "fat_100g": str(fat), "sugars_100g": str(sugar),
         "proteins_100g": str(protein), "carbohydrates_100g": str(max(0, (kcal - 9 * fat - 4 * protein) / 4))}
    )
    row.update(extra)
    return row


ROWS = [
    line(NUTELLA, "Hazelnut Spread", "Nutolino", "en:spreads", 539, 30.9, 56.3, 6.3, 900,
         nutriscore_grade="e", nova_group="4", ingredients_text="Sugar, &quot;hazelnuts&quot;, milk",
         allergens_en="milk,nuts",
         image_url=photo_url(NUTELLA, "front_en.3").replace("400", "400", 1)),
    line(NUTELLA, "Old copy", "Nutolino", "en:spreads", 500, 30, 50, 6, 1),
    line(LIGHT, "Light Hazelnut Spread", "Nutolino", "en:spreads", 420, 20, 28, 9, 50,
         nutriscore_grade="c", ingredients_text="Hazelnuts, cocoa"),
    line(MUSTARD, "Yellow Mustard", "Condi", "en:mustards", 60, 3, 1, 4, 300),
    line(MILK, "Whole Milk", "Farmgate", "en:milks", 64, 3.6, 4.7, 3.3, 500, quantity="1 l"),
    line(BAD, "Impossible Bar", "Condi", "en:bars", 10, 80, 5, 90, 5),
    line(PEANUT, "Peanut Butter", "Nutolino", "en:spreads", 600, 50, 9, 25, 200),
    line("1234567890123", "Bad check digit", "X", "en:bars", 100, 1, 1, 1, 9),
    line(gtin("400000000009"), "", "No name", "en:bars", 100, 1, 1, 1, 9),
]


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    folder = tmp_path_factory.mktemp("catalog")
    source, output = folder / "off.csv.gz", folder / "catalog.sqlite3"
    with gzip.open(source, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, HEADER, delimiter="\t", quoting=csv.QUOTE_NONE, lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(ROWS)
    build_catalog.build(source, None, output)
    embed(output, Index([]).encode, normalize, 100)
    return Index([], output)


def names(index, q, **kwargs):
    return [r["name"] for r in index.search(q, "smart", **kwargs)]


def test_builder_keeps_valid_unique_rows(index):
    assert index.count == 6
    row = index.lookup("0" + NUTELLA)
    assert row["name"] == "Hazelnut Spread" and row["nutriscore"] == "e"
    assert row["photos"] == {"front": "front_en.3"}
    assert row["allergens"] == ["milk", "nuts"]
    assert row["ingredients"] == 'Sugar, "hazelnuts", milk'
    assert index.lookup(MILK)["basis"] == "100ml"


def test_impossible_values_are_dropped_and_flagged(index):
    # Each value is possible alone. Together they are not, so the record carries a warning.
    assert "mass-above-100" in index.lookup(BAD)["flags"]
    values, flags = audit({**dict.fromkeys(NUTRIENTS), "fat": 250, "protein": 5})
    assert values["fat"] is None and values["protein"] == 5
    assert flags == ["impossible-fat"]


def test_search(index):
    assert names(index, "hazelnut spread")[0] == "Hazelnut Spread"
    assert names(index, "nutolino light spread")[0] == "Light Hazelnut Spread"
    assert names(index, "whole milk farmgate")[0] == "Whole Milk"
    assert names(index, "xqzvw") == []


def test_vectors_of_an_older_catalog_are_ignored(index):
    path = index.store.path
    vectors = path.with_name(path.stem + "-vectors.npy")
    assert Index([], path).store.vectors is not None
    stamp = vectors.stat().st_mtime
    os.utime(vectors, (1, 1))
    assert Index([], path).store.vectors is None
    os.utime(vectors, (stamp, stamp))


def test_filters(index):
    found = index.search("spread", "smart", dict(exclude="milk"))
    assert [r["name"] for r in found] == ["Light Hazelnut Spread"]
    assert all(r["sugar"] <= 10 for r in index.search("nutolino", "smart", dict(max_sugar=10)))


def test_excluding_an_allergen_covers_its_forms():
    assert mentions("milk", "sugar, whey powder") and mentions("nuts", "almonds")
    assert not mentions("milk", "cocoa butter") and not mentions("palm oil", "palm oil")


def test_better_choices(index):
    reply = respond(index, "better choice", "smart", [NUTELLA])
    assert [r["name"] for r in reply["results"]] == ["Light Hazelnut Spread"]
    reply = respond(index, "less sugar", "smart", [NUTELLA])
    assert [r["name"] for r in reply["results"]] == ["Peanut Butter", "Light Hazelnut Spread"]
    assert reply["context"] == [NUTELLA]


def test_free_from_is_never_confirmed(index):
    reply = respond(index, "is it nut free", "smart", [LIGHT])
    assert "cannot verify" in reply["answer"]
    reply = respond(index, "contains peanut", "smart", [LIGHT])
    assert "does not prove absence" in reply["answer"]


def test_suspicious_photo_urls_are_ignored():
    evil = f"https://evil.example/images/products/../../{'1' * 9}/front_en.3.400.jpg"
    assert build_catalog.image(evil, NUTELLA) == ""


@pytest.mark.skipif(not os.getenv("PANTRY_FULL"), reason="needs the full local catalog")
def test_full_catalog():
    full = Index([], build_catalog.ROOT / "local/catalog.sqlite3")
    assert full.count > 4_000_000
    assert "Nutella" in full.lookup("3017620422003")["name"]
    json.dumps(full.search("peanut butter", "smart"))


@pytest.mark.parametrize(
    "text,expected",
    [
        ("sugar, HAZELNUTS (13%), skimmed MILK powder, lecithins (SOYA)", ["milk", "nuts", "soybeans"]),
        ("Water, cocoa butter, coconut milk, nutmeg", []),
        ("almond milk, gluten-free oats", ["gluten", "nuts"]),
        ("Weizenmehl, Magermilchpulver, Eigelb", ["gluten", "milk", "eggs"]),
        ("دقيق القمح، سكر، حليب", ["gluten", "milk"]),
        ("peanut butter, salt", ["peanuts"]),
        ("", []),
        ("jaune d'ŒUF¹, sucre", ["eggs"]),
        ("MILK², salt", ["milk"]),
        ("Standardisierte Vollmilch, Milcheiweiss", ["milk"]),
        ("Hühnereiweißpulver", ["eggs"]),
        ("Zucker, Eiweiss", ["eggs"]),
    ],
)
def test_allergens_named_in_the_text(text, expected):
    assert named_allergens(text) == expected
