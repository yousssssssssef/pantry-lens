import io
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image
import vision

SAMPLES = Path(__file__).resolve().parents[1] / "static" / "samples"


class VisionTest(unittest.TestCase):
    def test_decoding(self):
        with Image.open(SAMPLES / "barcode.png") as barcode:
            for angle, fmt in [(0, "PNG"), (90, "JPEG"), (180, "HEIF"), (270, "WEBP")]:
                with self.subTest(angle=angle, fmt=fmt):
                    buf = io.BytesIO()
                    barcode.rotate(angle, expand=True).convert("RGB").save(buf, format=fmt)
                    self.assertEqual(vision.analyze(buf.getvalue())["barcode"], "3017620422003")

    def test_english_label(self):
        output = vision.analyze((SAMPLES / "label.png").read_bytes())
        self.assertIsNone(output["barcode"])
        self.assertIn("Unverified", str(output["warnings"]))
        self.assertEqual(output["fields"], dict(kcal=392, sugar=4.2, protein=11, fat=12.5, basis="100g"))

    def test_unsupported(self):
        for raw in [b"", b"wrong", b"1" * (vision.MAX_BYTES + 1)]:
            with self.assertRaises(ValueError):
                vision.analyze(raw)

    def test_abstentions(self):
        for text in ["Fat 1 g", "Per 100g\nAdded sugars 5g\nSaturated fat 4g",
                     "Per 100 g\nFat 101g\nProtein <1g", "Per 100g 120g\nProtein 3g",
                     "Per 100 g\nSugar 2g\nSugar 7g", "Per serving\nEnergy 20 kcal"]:
            self.assertEqual(vision.extract_fields(text), {})

    def test_decimal_comma(self):
        self.assertEqual(vision.extract_fields("Per 100ml\nEnergy 180kJ / 42 kcal\nOf which sugars: 10,6g"),
                         dict(kcal=42, sugar=10.6, basis="100ml"))

    def test_without_ocr(self):
        with patch.object(vision, "_ocr", side_effect=FileNotFoundError()):
            result = vision.analyze((SAMPLES / "barcode.png").read_bytes())
            self.assertEqual(result["barcode"], "3017620422003")
            self.assertTrue(result["warnings"])
