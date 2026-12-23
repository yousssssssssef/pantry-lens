"""Offline decoding and conservative, unverified English label extraction."""

import io
import re
import shutil
import subprocess
import sys
from pathlib import Path
from threading import BoundedSemaphore

import zxingcpp
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener(thumbnails=False)
MAX_BYTES = 12 * 1024 * 1024
_slots = BoundedSemaphore(2)
_NAMES = {
    "fat": r"(?:total\s+)?fat",
    "protein": r"proteins?",
    "sugar": r"(?:(?:of which\s+|total\s*)?sugars?|varav sockerarter|dont sucres)",
}
_NUMBER = r"(\d{1,4}(?:[.,]\d{1,3})?)"


def extract_fields(text: str) -> dict:
    """Return a partial record only for an explicit single 100 g or ml column."""
    text = text.lower().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    text = re.sub(r"(?<=\d)\s*(?:grams?|grammes?)\b", "g", text)
    text = re.sub(r"(?<=\d)\s*millilit(?:er|re)s?\b", "ml", text)
    text = re.sub(r"(?m)^([ \t]*)(?:amount\s+)?per\s+", "per ", text)
    text = re.sub(
        r"(?im)^\s*calories\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*$", r"Energy \1 kcal", text
    )

    bases = re.findall(r"(?:\bper\s*|/\s*|^\s*)100\s*(g|ml)\b", text, re.M)
    if re.search(r"100\s*(g|ml)[ /|]+\d+\s*\1\b", text):
        return {}
    if len(bases) != 1 or re.search(
        r"\b(?:servings?|portions?)\b|\bper\s+(?!100\s*(?:g|ml)\b)", text
    ):
        return {}
    found = {}
    for line in text.splitlines():
        line = line.strip(" \t|•-")
        for name, label in _NAMES.items():
            match = re.fullmatch(label + r"\s*:?\s*" + _NUMBER + r"\s*g", line)
            if match:
                found.setdefault(name, []).append(float(match[1].replace(",", ".")))
        energy = re.fullmatch(
            r"(?:energy\s*:?\s*)?(?:\d{1,5}\s*kj\s*/?\s*)?" + _NUMBER + r"\s*kcal", line
        )
        if energy:
            found.setdefault("kcal", []).append(float(energy[1].replace(",", ".")))
    fields = {
        name: v[0]
        for name, v in found.items()
        if len(v) == 1 and v[0] <= (950 if name == "kcal" else 100)
    }
    if fields:
        fields["basis"] = "100" + bases[0]
    return fields


def _image(raw: bytes) -> Image.Image:
    try:
        with Image.open(
            io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP", "HEIF"]
        ) as image:
            if image.width * image.height > 26_000_000 or max(image.size) > 9000:
                raise ValueError
            if getattr(image, "is_animated", False):
                raise ValueError
            image.thumbnail((2600, 2600))
            return ImageOps.exif_transpose(image.convert("L"))
    except (
        Image.DecompressionBombError,
        OSError,
        ValueError,
        SyntaxError,
        OverflowError,
    ) as exc:
        raise ValueError(
            "Use a still JPEG, HEIC, PNG or WebP image up to 26 MP and 9000 px per side."
        ) from exc


def _ocr(image: Image.Image) -> str:
    if max(image.size) < 900:
        image = image.resize(
            (image.width * 2, image.height * 2), Image.Resampling.LANCZOS
        )
    buf = io.BytesIO()
    ImageOps.autocontrast(image).save(buf, format="PNG")
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--oem", "1", "--psm", "6"],
        input=buf.getvalue(),
        capture_output=True,
        timeout=8,
        check=True,
    )
    return result.stdout.decode("utf-8", errors="replace").strip()[:5000]


def _boxes(image):
    """Obtain normalized bounding boxes from the optional macOS OCR backend."""
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    result = subprocess.run(
        ["swift", str(Path(__file__).with_name("label.swift"))],
        input=buf.getvalue(),
        capture_output=True,
        timeout=10,
        check=True,
    )
    tokens = []
    for line in result.stdout.decode().splitlines():
        x, y, right, h, token = line.split(maxsplit=4)
        tokens.append((float(x), float(y), float(right), token, float(h)))
    return tokens


def _column(image, boxes, evidence):
    """Validate an isolated reference column against its label vocabulary and totals."""
    anchors = [
        (x, y, r, m[1])
        for x, y, r, t in boxes
        if (m := re.fullmatch(r"/?\s*100\s*(g|ml)", t.lower()))
    ]
    if len(anchors) != 1:
        return {}
    x, y, r, unit = anchors[0]
    w = r - x
    if not 0.035 < w < 0.28:
        return {}
    left, right = max(0, x - 0.75 * w), min(1, r + 0.18 * w)
    strip = image.crop(
        (
            int(left * image.width),
            int(y * image.height),
            int(right * image.width),
            image.height,
        )
    )
    scale = min(3, 2600 / max(strip.size))
    strip = strip.resize(
        (max(1, int(strip.width * scale)), max(1, int(strip.height * scale)))
    )
    strip = ImageOps.expand(strip, 20, fill=255)
    values = []
    for _, center, _, t, _ in sorted(_boxes(strip), key=lambda b: b[1]):
        # Recover a misread gram suffix only with a matching explicit original token.
        original_y = y + (center * strip.height - 20) / scale / image.height
        if re.fullmatch(_NUMBER + "9", t) and any(
            left <= (a + b) / 2 <= right
            and abs(row - original_y) < 0.012
            and word.lower().replace(" ", "") == t[:-1] + "g"
            for a, row, b, word in boxes
        ):
            t = t[:-1] + "g"
        evidence.append(t)
        if m := re.fullmatch(_NUMBER + r"\s*(kj|kcal|g)[ |/]*", t.lower()):
            values.append((float(m[1].replace(",", ".")), m[2]))
    if [u for _, u in values[:2]] != ["kj", "kcal"]:
        return {}
    kj, kcal = [v for v, _ in values[:2]]
    if abs(kj - kcal * 4.184) > max(4, 0.04 * kj) or kcal > 950:
        return {}
    fields = {"basis": "100" + unit, "kcal": kcal}
    # Only support the complete six-row layout, with the expected nutrient names present.
    groups = (
        r"\bfat\b|matières grasses|\bfett\b",
        r"saturat|saturés|mättat",
        r"carbohydrate|glucides|kolhydrat",
        r"sugars|sucres|sockerarter",
        r"prot[eé]in",
    )
    labels = " ".join(
        t.lower() for _, _, right, t in sorted(boxes, key=lambda b: b[1]) if right < x
    )
    if [u for _, u in values[2:]] == ["g"] * 6 and all(
        re.search(pattern, labels) for pattern in groups
    ):
        fat, sat, carb, sugar, protein, salt = [v for v, _ in values[2:]]
        estimate = 9 * fat + 4 * (carb + protein)
        if (
            sat <= fat
            and sugar <= carb
            and fat + carb + protein + salt <= 101
            and abs(estimate - kcal) <= max(2, 0.06 * kcal)
        ):
            fields.update(fat=fat, sugar=sugar, protein=protein)
    return fields


def _table(image):
    detected = _boxes(image)
    boxes = [b[:4] for b in detected]
    tokens = [(y, x, h, t) for x, y, r, t, h in detected]
    rows = []
    for y, x, h, token in sorted(tokens):
        if not rows or y - rows[-1][0] > 0.55 * max(h, rows[-1][1]):
            rows.append((y, h, []))
        rows[-1][2].append((x, token))
    lines = [" ".join(t for _, t in sorted(row)) for _, _, row in rows]
    text = "\n".join(lines)[:5000]
    header = re.search(r"\b100\s*(ml|g)[ /|]+(\d{1,4})\s*\1\b", text.lower())
    if not header or not re.search(r"\bper\b", text, re.I):
        evidence = []
        fields = _column(image, boxes, evidence)
        if fields:
            return text + "\nReference column (OCR with unit checks)\n" + "\n".join(
                evidence
            ), fields
        return text, extract_fields(text)
    # Reject missing columns and inconsistent serving ratios. Keep the 100-unit value.
    candidates = []
    for line in text[header.end() :].lower().splitlines()[:14]:
        for name, label in {**_NAMES, "kcal": r"(?:energy\s*:?)?"}.items():
            unit = "kcal" if name == "kcal" else "g"
            pair = re.search(
                r"\b("
                + label
                + r")\s*:?\s*"
                + _NUMBER
                + r"\s*"
                + unit
                + r"[ |]+"
                + _NUMBER
                + r"\s*"
                + unit
                + r"\b",
                line,
            )
            if not pair or (pair[1] and line[: pair.start()].strip()):
                continue
            first, other = [float(s.replace(",", ".")) for s in pair.groups()[1:]]
            if abs(first * int(header[2]) / 100 - other) <= max(1, 0.02 * other):
                candidates.append(f"{pair[1]} {first} {unit}")
    return text, extract_fields("per 100 " + header[1] + "\n" + "\n".join(candidates))


def analyze(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Provide an image up to 12 MiB.")
    with _slots:
        image = _image(raw)
        codes = _read_codes(image)
        warnings = []
        if len(codes) > 1:
            return dict(
                barcode=None,
                text="",
                fields={},
                warnings=["Multiple barcodes found. Crop to one product and retry."],
            )
        text = ""
        try:
            text = _ocr(image)
        except (OSError, subprocess.SubprocessError):
            warnings.append(
                "OCR unavailable or timed out. Check Tesseract and its English model."
            )
        fields = extract_fields(text)
        if (
            not fields
            and not codes
            and sys.platform == "darwin"
            and shutil.which("swift")
        ):
            try:
                alt, extra = _table(image)
                if extra or not text:
                    text, fields = alt, extra
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
        if text:
            warnings.append(
                "Unverified OCR. Check the original label before using any values."
            )
        if not fields and not codes:
            warnings.append(
                "Crop to one upright English nutrition panel showing per 100 g or 100 ml."
            )
        return dict(
            barcode=next(iter(codes), None), text=text, fields=fields, warnings=warnings
        )


def decode(raw: bytes):
    """Barcode-only preview. Avoid spawning an OCR process on camera frames."""
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Provide an image up to 12 MiB.")
    with _slots:
        image = _image(raw)
        codes = _read_codes(image)
        return {
            "barcode": next(iter(codes)) if len(codes) == 1 else None,
            "multiple": len(codes) > 1,
        }


def _read_codes(image):
    def read(frame):
        return {
            r.text
            for r in zxingcpp.read_barcodes(frame, formats=zxingcpp.EANUPC)
            if r.valid
            and r.format in (zxingcpp.EAN8, zxingcpp.EAN13, zxingcpp.UPCA)
            and r.text.isdigit()
        }

    hits = read(image)
    if not hits:
        # Restore a light quiet area for a tightly framed package.
        hits = read(ImageOps.expand(ImageOps.autocontrast(image), border=36, fill=255))
    return hits
