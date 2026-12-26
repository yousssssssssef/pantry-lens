"""On-device barcode decoding and text recognition."""

import atexit
import io
import json
import math
import os
import shutil
import statistics
import struct
import subprocess
import sys
from pathlib import Path
from queue import Empty, Queue
from threading import BoundedSemaphore, Lock, Thread, get_ident

import zxingcpp
from PIL import Image, ImageFilter, ImageOps
from pillow_heif import register_heif_opener

import nutrition
from catalog import valid

register_heif_opener(thumbnails=False)
ROOT = Path(__file__).resolve().parent
MAX_BYTES = 12 * 1024 * 1024
WORKERS = 2
_slots = BoundedSemaphore(4)


class Worker:
    """One resident Apple Vision process. Start-up cost is paid once, not per photo."""

    def __init__(self, binary):
        self.process = subprocess.Popen(
            [str(binary)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        self.replies = Queue()
        Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.process.stdout:
            self.replies.put(line)
        self.replies.put(None)

    def ask(self, image, timeout=8):
        try:
            self.process.stdin.write(struct.pack(">I", len(image)) + image)
            self.process.stdin.flush()
            line = self.replies.get(timeout=timeout)
        except Empty:
            line = None
        if line is None:
            self.close()
            raise OSError("The text recognizer stopped.")
        return json.loads(line)

    def close(self):
        self.process.kill()
        self.process.wait()


class Pool:
    """Lazily started workers. A crashed worker is replaced on the next request."""

    def __init__(self):
        self.free = Queue()
        self.started = 0
        self.lock = Lock()
        self.binary = None

    def compile(self):
        if sys.platform != "darwin" or os.getenv("PANTRY_OCR") == "tesseract":
            return None
        source = ROOT / "label.swift"
        binary = ROOT / "local" / "label-worker"
        if not binary.exists() or binary.stat().st_mtime < source.stat().st_mtime:
            if not shutil.which("swiftc"):
                return None
            binary.parent.mkdir(parents=True, exist_ok=True)
            fresh = binary.with_name(f"label-worker.{os.getpid()}.{get_ident()}")
            subprocess.run(
                ["swiftc", "-O", str(source), "-o", str(fresh)],
                check=True,
                capture_output=True,
                timeout=120,
            )
            fresh.replace(binary)
        return binary

    def acquire(self):
        with self.lock:
            if self.binary is None:
                try:
                    self.binary = self.compile() or False
                except (OSError, subprocess.SubprocessError):
                    self.binary = False
            if not self.binary:
                return None
            if self.free.empty() and self.started < WORKERS:
                self.started += 1
                try:
                    return Worker(self.binary)
                except OSError:
                    self.started -= 1
                    raise
        return self.free.get(timeout=20)

    def recognize(self, data):
        worker = self.acquire()
        if worker is None:
            return None
        try:
            reply = worker.ask(data)
        except BaseException:
            worker.close()
            with self.lock:
                self.started -= 1
            raise
        self.free.put(worker)
        return reply

    def close(self):
        while not self.free.empty():
            self.free.get().close()


pool = Pool()
atexit.register(pool.close)


def warm():
    """Load the recognition model before the first photo arrives."""
    try:
        recognize(Image.new("L", (640, 320), 255))
    except (OSError, Empty, subprocess.SubprocessError):
        pass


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


def thumbnail(raw: bytes, side: int = 900) -> bytes:
    """Re-encode a user photo for storage. This drops location and camera metadata."""
    _image(raw)
    with Image.open(io.BytesIO(raw)) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((side, side))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def _encode(image, kind="BMP"):
    buffer = io.BytesIO()
    image.save(buffer, format=kind)
    return buffer.getvalue()


def _tesseract(image):
    """Portable fallback that returns the same word structure as Apple Vision."""
    if max(image.size) < 1400:
        image = image.resize((image.width * 2, image.height * 2), Image.Resampling.LANCZOS)
    languages = os.getenv("PANTRY_TESSERACT_LANG", "eng")
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", languages, "--oem", "1", "--psm", "6", "tsv"],
        input=_encode(ImageOps.autocontrast(image), "PNG"),
        capture_output=True,
        timeout=12,
        check=True,
    )
    words = []
    for line in result.stdout.decode("utf-8", "replace").splitlines()[1:]:
        cells = line.split("\t")
        if len(cells) != 12 or float(cells[10]) < 20 or not cells[11].strip():
            continue
        x, y, w, h = (int(c) for c in cells[6:10])
        left, right = x / image.width, (x + w) / image.width
        top, bottom = y / image.height, (y + h) / image.height
        words.append(
            dict(
                t=cells[11].strip(),
                l=int(cells[2]) * 10000 + int(cells[3]) * 100 + int(cells[4]),
                c=float(cells[10]) / 100,
                q=[left, top, right, top, right, bottom, left, bottom],
            )
        )
    return {"words": words, "codes": []}


def recognize(image):
    reply = pool.recognize(_encode(image))
    return reply if reply and "words" in reply else _tesseract(image)


def _standard(code):
    """Accept only retail identifiers with a correct check digit."""
    return code if len(code) in (8, 12, 13) and valid(code) else None


def _fine(image, code, q):
    """Bars under 1.6 pixels. One decoder alone can then misread a code whose check digit fits."""
    width = math.hypot((q[2] - q[0]) * image.width, (q[3] - q[1]) * image.height)
    return width / (67 if len(code) == 8 else 95) < 1.6


def _read_codes(image, thorough=False):
    """Map each distinct code to its outline. Cheap passes run first."""

    def read(frame, offset=0, scale=1.0):
        found = {}
        for r in zxingcpp.read_barcodes(frame, formats=zxingcpp.EANUPC):
            if (
                r.valid
                and r.format in (zxingcpp.EAN8, zxingcpp.EAN13, zxingcpp.UPCA)
                and _standard(r.text)
            ):
                p = r.position
                found[r.text] = [
                    round((v - offset) / scale / size, 4)
                    for c in (p.top_left, p.top_right, p.bottom_right, p.bottom_left)
                    for v, size in ((c.x, image.width), (c.y, image.height))
                ]
        return found

    if hits := read(image):
        return hits
    # Restore a light quiet area for a tightly framed package.
    flat = ImageOps.autocontrast(image, cutoff=1)
    if hits := read(ImageOps.expand(flat, border=36, fill=255), 36):
        return hits
    if not thorough:
        return {}
    # Defocus and small symbols: sharpen, then enlarge.
    sharp = flat.filter(ImageFilter.UnsharpMask(4, 250, 0))
    if hits := read(sharp):
        return hits
    if max(image.size) <= 1600:
        big = flat.resize((image.width * 2, image.height * 2), Image.Resampling.BICUBIC)
        return read(big.filter(ImageFilter.UnsharpMask(6, 250, 0)), 0, 2.0)
    return {}


def _agreed(image, first, second):
    """Merge two decoders. None means a code was seen but is too small to trust."""
    found = {**second, **first}
    safe = {
        c: q for c, q in found.items()
        if not _fine(image, c, q) or (c in first and c in second)
    }
    return safe if safe or not found else None


def _headline(words, limit=8):
    """The largest printed words, which on a pack front are the brand and name."""
    sized = []
    for w in words:
        q, text = w["q"], w["t"].strip(".,:;!?*®™()")
        if len(text) >= 2 and any(c.isalpha() for c in text) and w["c"] >= 0.3:
            sized.append((abs(q[7] - q[1]) + abs(q[6] - q[0]), text))
    if not sized:
        return ""
    top = max(s for s, _ in sized)
    keep = [t for s, t in sized if s >= 0.35 * top]
    return " ".join(list(dict.fromkeys(keep))[:limit])


def analyze(raw: bytes, mode: str = "auto") -> dict:
    """Read a photo. A barcode answers at once unless the caller asked for the label."""
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Provide an image up to 12 MiB.")
    with _slots:
        image = _image(raw)
        result = dict(
            barcode=None, multiple=False, text="", headline="", fields={}, confidence={},
            regions=[], checks=[], portion=None, warnings=[],
        )
        codes = _read_codes(image)
        tiny = any(_fine(image, c, q) for c, q in codes.items())
        if len(codes) == 1 and mode != "label" and not tiny:
            (result["barcode"], quad), = codes.items()
            result["regions"] = [_region("barcode", quad)]
            return result
        words, second = [], {}
        try:
            reply = recognize(image)
            words = reply["words"]
            second = {c["code"]: c["q"] for c in reply["codes"] if _standard(c["code"])}
        except (OSError, Empty, subprocess.SubprocessError):
            result["warnings"].append(
                "Text recognition is unavailable. Install Tesseract or enter the values by hand."
            )
        if not codes and (not second or any(_fine(image, c, q) for c, q in second.items())):
            codes = _read_codes(image, thorough=True)
        codes = _agreed(image, codes, second)
        unsure = codes is None
        codes = codes or {}
        if len(codes) > 1:
            result.update(
                multiple=True,
                warnings=["Several barcodes found. Crop to one product and try again."],
            )
            return result
        if codes:
            (result["barcode"], quad), = codes.items()
            result["regions"].append(_region("barcode", quad))
            if mode != "label":
                return result
        parsed, words = _read_table(image, words)
        regions = result["regions"] + parsed.pop("regions")
        result.update(parsed, regions=regions)
        if not result["fields"]:
            result["headline"] = _headline(words)
        if result["fields"]:
            result["warnings"].append("Read from the photo. Check the values against the package.")
        elif unsure:
            result["warnings"].append("The barcode is too small to read safely. Move closer.")
        elif not result["barcode"] and not words:
            result["warnings"].append("No text or barcode found. Move closer and add light.")
        return result


def _read_table(image, words):
    """Parse the first reading. Retry a weak one on an upright, enlarged crop."""
    parsed = nutrition.parse(words, *image.size)
    weak = nutrition.quality(parsed) < 2
    if weak and len(words) >= 6 and any(c.isdigit() for w in words for c in w["t"]):
        crop, back = _focus(image, words)
        try:
            again = recognize(crop)["words"]
        except (OSError, Empty, subprocess.SubprocessError):
            again = []
        for w in again:
            w["q"] = back(w["q"])
        other = nutrition.parse(again, *image.size)
        if nutrition.quality(other) > nutrition.quality(parsed):
            parsed, words = other, again
    parsed.pop("balanced")
    return parsed, words


def _focus(image, words):
    """Rotate the text upright, crop to it and enlarge. Return the inverse mapping too."""
    width, height = image.size
    lines = [w["q"] for w in words if len(w["t"]) >= 3] or [w["q"] for w in words]
    angle = statistics.median(
        math.degrees(math.atan2((q[3] - q[1]) * height, (q[2] - q[0]) * width)) for q in lines
    )
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))

    def forward(x, y):
        return c * x + s * y, -s * x + c * y

    points = [
        forward(q[i] * width, q[i + 1] * height) for w in words for q in [w["q"]] for i in (0, 2, 4, 6)
    ]
    pad = 0.04 * max(width, height)
    left, top = min(p[0] for p in points) - pad, min(p[1] for p in points) - pad
    right, bottom = max(p[0] for p in points) + pad, max(p[1] for p in points) + pad
    scale = min(3.0, 3000 / max(right - left, bottom - top))
    size = max(64, int((right - left) * scale)), max(64, int((bottom - top) * scale))
    # Affine data maps each output pixel to its source pixel.
    crop = ImageOps.autocontrast(image, cutoff=0.5).transform(
        size,
        Image.Transform.AFFINE,
        (c / scale, -s / scale, c * left - s * top, s / scale, c / scale, s * left + c * top),
        Image.Resampling.BICUBIC,
        fillcolor=255,
    )

    def back(q):
        out = []
        for i in range(0, 8, 2):
            x, y = q[i] * size[0] / scale + left, q[i + 1] * size[1] / scale + top
            out += [(c * x - s * y) / width, (s * x + c * y) / height]
        return out

    return crop, back


def _region(key, q):
    xs, ys = q[0::2], q[1::2]
    return dict(key=key, box=[min(xs), min(ys), max(xs), max(ys)])


def decode(raw: bytes):
    """Barcode-only preview for camera frames. No text recognition."""
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Provide an image up to 12 MiB.")
    with _slots:
        image = _image(raw)
        codes = {c: q for c, q in _read_codes(image).items() if not _fine(image, c, q)}
        return {
            "barcode": next(iter(codes)) if len(codes) == 1 else None,
            "multiple": len(codes) > 1,
        }
