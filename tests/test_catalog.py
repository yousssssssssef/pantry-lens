"""Offline tests, including a full replay of the deposited input."""

import json
import unittest
from pathlib import Path

import catalog

DATA = Path(catalog.__file__).parent / "data"


class CatalogTests(unittest.TestCase):
    def test_replay(self):
        products = json.loads((DATA / "products.json").read_bytes())
        self.assertEqual(products, catalog.build(DATA / "off.json.gz"))
        self.assertEqual(len(products), len({r["barcode"] for r in products}))
        for row in products:
            self.assertTrue(catalog.valid(row["barcode"]))
            self.assertEqual(
                row["source"],
                "https://world.openfoodfacts.org/product/" + row["barcode"],
            )
            self.assertIn(row["basis"], {"100g", "100ml"})
            self.assertTrue(0 <= row["kcal"] <= 900)
            for field in ["sugar", "protein", "fat"]:
                self.assertTrue(row[field] is None or 0 <= row[field] <= 100)

    def test_raw_code(self):
        self.assertTrue(catalog.valid("036000291452"))
        for bad in ("3017620422004", "00000000", "03600029145", "3017620422003a"):
            self.assertFalse(catalog.valid(bad))

    def test_basis_and_missing_values(self):
        raw = {
            "code": "3017620422003",
            "product_name": "Test",
            "nutrition_data_per": "100ml",
            "nutriments": {
                "energy-kcal_100g": 52,
                "fat_100g": 0,
                "sugars_100g": 1,
                "sugars_modifier": "<",
            },
        }
        row = catalog.normalize(raw)
        self.assertEqual(row["basis"], "100ml")
        self.assertFalse(row["basis_inferred"])
        self.assertTrue(
            catalog.normalize(
                dict(raw, nutrition_data_per="serving", product_quantity_unit="g")
            )["basis_inferred"]
        )
        self.assertEqual(row["fat"], 0)
        self.assertIsNone(row["protein"])
        self.assertIsNone(row["sugar"])
        self.assertIsNone(catalog.normalize(dict(raw, nutrition_data_per="serving")))
        self.assertIsNone(
            catalog.normalize(dict(raw, data_quality_errors_tags=["en:invalid"]))
        )

    def test_impossible_values(self):
        for kcal, fat in [(1, 50), (-1, 0), (float("nan"), 1), (1000, 10)]:
            raw = {
                "code": "3017620422003",
                "product_name": "Test",
                "product_quantity_unit": "g",
                "nutriments": {"energy-kcal_100g": kcal, "fat_100g": fat},
            }
            self.assertIsNone(catalog.normalize(raw))
