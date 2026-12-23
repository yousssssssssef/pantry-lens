"""Explicit, exact-code lookup. Never send pictures or free text."""

import json
from threading import Lock
from time import monotonic
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from catalog import normalize, valid

_lock = Lock()
_last = 0.0


def fetch(code):
    global _last
    if not valid(code):
        raise ValueError("Invalid code.")
    with _lock:
        if monotonic() - _last < 1:
            raise ValueError("Please wait a second before the next live lookup.")
        _last = monotonic()
    request = Request(
        f"https://world.openfoodfacts.org/api/v2/product/{code}.json",
        headers={"User-Agent": "PantryLens/1.0 (macOS; academic IR project)"},
    )
    try:
        with urlopen(request, timeout=8) as response:
            data = json.loads(response.read(4_000_000))
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    raw = data.get("product")
    if not raw:
        return None
    row = normalize(raw)
    if not row or row["barcode"].zfill(14) != code.zfill(14):
        raise ValueError(
            "No usable matching record passed the catalog checks. Try the nutrition label."
        )
    return dict(row, live=True)
