import io
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

import nutrition
import vision

SAMPLES = Path(__file__).resolve().parents[1] / "static" / "samples"


def table(lines, tilt=0.0):
    """Word boxes for a drawn table. Cells are (x, text), one row per line."""
    words = []
    for row, cells in enumerate(lines):
        for x, text in cells:
            for part in text.split():
                width = 0.012 * len(part)
                y = 0.05 + 0.06 * row + tilt * x
                drop = tilt * width
                words.append(
                    dict(
                        t=part, l=row, c=1.0,
                        q=[x, y, x + width, y + drop, x + width, y + drop + 0.03, x, y + 0.03],
                    )
                )
                x += width + 0.01
    return nutrition.parse(words, 1000, 1000)


class VisionTest(unittest.TestCase):
    def test_decoding(self):
        with Image.open(SAMPLES / "barcode.png") as barcode:
            for angle, fmt in [(0, "PNG"), (90, "JPEG"), (180, "HEIF"), (270, "WEBP")]:
                with self.subTest(angle=angle, fmt=fmt):
                    buf = io.BytesIO()
                    barcode.rotate(angle, expand=True).convert("RGB").save(buf, format=fmt)
                    result = vision.analyze(buf.getvalue())
                    self.assertEqual(result["barcode"], "3017620422003")
                    left, top, right, bottom = result["regions"][0]["box"]
                    self.assertTrue(0 <= left < right <= 1 and 0 <= top < bottom <= 1)

    def test_tiny_barcode_needs_two_decoders(self):
        with Image.open(SAMPLES / "barcode.png") as barcode:
            box = [0, 0, 0.05, 0, 0.05, 0.05, 0, 0.05]
            image = barcode.convert("L")
            good, bad = {"3017620422003": box}, {"6222014352416": box}
            self.assertIsNone(vision._agreed(image, good, {}))
            self.assertIsNone(vision._agreed(image, good, bad))
            self.assertEqual(vision._agreed(image, good, good), good)
            self.assertEqual(vision._agreed(image, {}, {}), {})
            wide = {"3017620422003": [0, 0, 1, 0, 1, 1, 0, 1]}
            self.assertEqual(vision._agreed(image, wide, {}), wide)

    def test_label_with_each_engine(self):
        raw = (SAMPLES / "label.png").read_bytes()
        expected = dict(kcal=392, sugar=4.2, protein=11, fat=12.5, basis="100g")
        for engine in ("auto", "tesseract"):
            with self.subTest(engine), patch.dict("os.environ", PANTRY_OCR=engine):
                pool = vision.Pool()
                with patch.object(vision, "pool", pool):
                    self.assertEqual(vision.analyze(raw)["fields"], expected)
                pool.close()

    def test_unsupported(self):
        for raw in [b"", b"wrong", b"1" * (vision.MAX_BYTES + 1)]:
            with self.assertRaises(ValueError):
                vision.analyze(raw)

    def test_without_recognizer(self):
        failure = subprocess.CalledProcessError(1, "tesseract")
        with patch.object(vision, "recognize", side_effect=failure):
            barcode = vision.analyze((SAMPLES / "barcode.png").read_bytes())
            self.assertEqual(barcode["barcode"], "3017620422003")
            self.assertTrue(vision.analyze((SAMPLES / "label.png").read_bytes())["warnings"])

    def test_crashed_worker_is_replaced(self):
        if not vision.pool.compile():
            self.skipTest("Apple Vision only")
        raw = (SAMPLES / "label.png").read_bytes()
        vision.analyze(raw)
        worker = vision.pool.free.get()
        worker.process.kill()
        vision.pool.free.put(worker)
        while not vision.analyze(raw)["fields"]:
            pass
        self.assertEqual(vision.analyze(raw)["fields"]["kcal"], 392)

    def test_photo_metadata_is_removed(self):
        buf = io.BytesIO()
        exif = Image.Exif()
        exif[0x010F] = "SecretCamera"
        Image.new("RGB", (2000, 1000), "red").save(buf, "JPEG", exif=exif)
        out = vision.thumbnail(buf.getvalue())
        self.assertNotIn(b"SecretCamera", out)
        self.assertEqual(Image.open(io.BytesIO(out)).size, (900, 450))


class ParserTest(unittest.TestCase):
    EU = [
        [(0.05, "Typical values"), (0.5, "per 100g"), (0.75, "per 30g")],
        [(0.05, "Energy"), (0.45, "1590kJ / 377kcal"), (0.72, "477kJ / 113kcal")],
        [(0.05, "Fat"), (0.5, "2,0g"), (0.75, "0,6g")],
        [(0.05, "of which saturates"), (0.5, "0.4g"), (0.75, "0.1g")],
        [(0.05, "Carbohydrate"), (0.5, "78g"), (0.75, "23g")],
        [(0.05, "of which sugars"), (0.5, "20g"), (0.75, "6.0g")],
        [(0.05, "Protein"), (0.5, "8.0g"), (0.75, "2.4g")],
        [(0.05, "Salt"), (0.5, "0.50g"), (0.75, "0.15g")],
    ]
    VALUES = dict(
        kcal=377, fat=2, satfat=0.4, carbs=78, sugar=20, protein=8, salt=0.5, basis="100g"
    )

    def test_two_columns(self):
        for tilt in (0, 0.08, -0.08):
            with self.subTest(tilt=tilt):
                result = table(self.EU, tilt)
                self.assertEqual(result["fields"], self.VALUES)
                self.assertGreater(result["confidence"]["carbs"], 0.9)
                # A small value cannot be confirmed by the energy sum.
                self.assertLess(result["confidence"]["fat"], 0.9)

    def test_serving_column_first(self):
        swapped = [
            [r[0], (r[1][0], r[2][1]), (r[2][0], r[1][1])] for r in self.EU
        ]
        self.assertEqual(table(swapped)["fields"], self.VALUES)

    def test_us_serving_is_converted(self):
        result = table(
            [
                [(0.05, "Serving size 2/3 cup (55g)")],
                [(0.05, "Calories"), (0.6, "230")],
                [(0.05, "Total Fat 8g"), (0.7, "10%")],
                [(0.05, "Saturated Fat 1g"), (0.7, "5%")],
                [(0.05, "Trans Fat 0g")],
                [(0.05, "Sodium 160mg"), (0.7, "7%")],
                [(0.05, "Total Carbohydrate 37g"), (0.7, "13%")],
                [(0.05, "Total Sugars 12g")],
                [(0.05, "Includes 10g Added Sugars"), (0.7, "20%")],
                [(0.05, "Protein 3g")],
            ]
        )
        fields = result["fields"]
        self.assertEqual(result["portion"], "55 g")
        self.assertEqual(fields["sugar"], round(1200 / 55, 2))
        self.assertEqual(fields["fat"], round(800 / 55, 2))
        self.assertEqual(fields["salt"], round(0.16 * 2.5 * 100 / 55, 2))

    def test_languages(self):
        for lines, fat, sugar in [
            (["pro 100 g", "Fett 9,0 g", "davon Zucker 5,0 g", "Eiweiß 11 g"], 9, 5),
            (["pour 100 g", "Matières grasses 9 g", "dont sucres 5 g"], 9, 5),
            (["por 100 ml", "Grasas 9 g", "de los cuales azúcares 5 g"], 9, 5),
            (["100 جم", "الدهون 9 جم", "السكريات ٥ جم"], 9, 5),
        ]:
            with self.subTest(lines[1]):
                rows = [[(0.05, t)] for t in lines]
                if "الدهون" in lines[1]:
                    rows = [[(0.05, " ".join(reversed(t.split())))] for t in lines]
                fields = table(rows)["fields"]
                self.assertEqual((fields["fat"], fields["sugar"]), (fat, sugar))

    def test_decimal_repair_uses_energy(self):
        rows = [list(r) for r in self.EU]
        rows[2] = [(0.05, "Fat"), (0.5, "20g"), (0.75, "0,6g")]
        result = table(rows)
        self.assertEqual(result["fields"]["fat"], 2)
        self.assertLess(result["confidence"]["fat"], 0.9)

    def test_running_text(self):
        result = table(
            [
                [(0.02, "Ingredients: beef, sugar, salt 2%")],
                [(0.02, "Per 100g: Energy 1155kJ/279kcal, Fat 23.0g (of which")],
                [(0.02, "saturates 17.1g), Carbohydrate 1.0g (of which sugars 0.0g),")],
                [(0.02, "Protein 16.9g, Salt 1.9g.")],
            ]
        )
        self.assertEqual(
            result["fields"],
            dict(kcal=279, fat=23, satfat=17.1, carbs=1, sugar=0, protein=16.9, salt=1.9,
                 basis="100g"),
        )

    def test_abstentions(self):
        for lines in [
            ["Per 100 g", "Fat 900 g", "Protein 800 g"],
            ["Fat 1 g", "Protein 3 g"],
            ["Per 100g", "Added sugars 5g", "Trans fat 4g"],
            ["Hello world", "Best before 2027"],
            [],
        ]:
            with self.subTest(lines):
                self.assertEqual(table([[(0.05, t)] for t in lines])["fields"], {})

    def test_impossible_reading_is_dropped(self):
        result = table(
            [
                [(0.3, "per 100ml")],
                [(0.05, "Energy"), (0.3, "180 kJ / 43 kcal")],
                [(0.05, "Fat"), (0.3, "35.0 g")],
                [(0.05, "Carbohydrate"), (0.3, "10.6 g")],
                [(0.05, "Protein"), (0.3, "0 g")],
            ]
        )
        self.assertEqual(result["fields"], {"kcal": 43, "basis": "100ml"})
        self.assertIn("contradict", " ".join(result["checks"]))

    def test_volume_sets_the_unit_when_the_heading_is_lost(self):
        rows = [
            [(0.05, "Energy"), (0.3, "180 kJ / 42 kcal")],
            [(0.05, "Fat"), (0.3, "0 g")],
            [(0.05, "Carbohydrate"), (0.3, "10.6 g")],
        ]
        self.assertEqual(table(rows)["fields"]["basis"], "100g")
        self.assertEqual(table([[(0.05, "Cola 330ml")]] + rows)["fields"]["basis"], "100ml")

    def test_gram_sign_read_as_nine(self):
        result = table(
            [
                [(0.3, "per 100g")],
                [(0.05, "Fat"), (0.3, "22.5 g")],
                [(0.05, "Carbohydrate"), (0.3, "60.5 g")],
                [(0.05, "Sugars"), (0.3, "51.89")],
                [(0.05, "Protein"), (0.3, "8.6 g")],
            ]
        )
        self.assertEqual(result["fields"]["sugar"], 51.8)
