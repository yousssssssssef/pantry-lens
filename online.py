"""Explicit, exact-code lookup and contributor photos. Never send pictures or free text."""

import json
import re
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from build_catalog import COLUMNS, FIELDS, convert
from catalog import valid
from store import Store, photo_url

AGENT = {"User-Agent": "PantryLens/3.0 (local food scanner)"}
_lock = Lock()
_last = 0.0
WANTED = (
    "code,product_name,product_name_en,generic_name,brands,quantity,serving_size,"
    "categories_tags,main_category,nutrition_data_per,nutriments,ingredients_text,"
    "ingredients_text_en,allergens_tags,traces_tags,additives_tags,labels_tags,"
    "countries_tags,nutriscore_grade,nova_group,data_quality_errors_tags,last_modified_t,"
    "unique_scans_n,completeness,image_front_url,image_ingredients_url,image_nutrition_url"
)


def flatten(raw):
    """Give an API document the shape of one export row."""
    nutriments = raw.get("nutriments") or {}
    row = {k: v for k, v in raw.items() if isinstance(v, (str, int, float))}
    for key, value in raw.items():
        if isinstance(value, list):
            row[key] = ",".join(map(str, value))
    row["product_name"] = raw.get("product_name_en") or raw.get("product_name") or ""
    row["ingredients_text"] = raw.get("ingredients_text_en") or raw.get("ingredients_text")
    row["allergens_en"] = row.get("allergens_tags", "")
    row["image_url"] = raw.get("image_front_url")
    for column in (*COLUMNS.values(), "energy_100g"):
        # A "<" modifier marks an upper bound, not a measurement.
        if not nutriments.get(column.removesuffix("_100g") + "_modifier"):
            row[column] = nutriments.get(column)
    blank = dict.fromkeys(
        "generic_name brands quantity serving_size categories_tags main_category traces_tags"
        " additives_tags labels_tags countries_tags nutriscore_grade image_ingredients_url"
        " image_nutrition_url data_quality_errors_tags last_modified_t unique_scans_n"
        " completeness energy_100g".split(),
        "",
    )
    row = {**dict.fromkeys(COLUMNS.values()), **blank, **row}
    row["nova_group"] = str(raw.get("nova_group") or "")
    return row


def fetch(code):
    global _last
    if not valid(code):
        raise ValueError("Invalid code.")
    with _lock:
        if monotonic() - _last < 1:
            raise ValueError("Please wait a second before the next live lookup.")
        _last = monotonic()
    request = Request(
        f"https://world.openfoodfacts.org/api/v2/product/{code}.json?fields={WANTED}",
        headers=AGENT,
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
    item = convert(flatten(raw))
    if not item or item[1] != int(code):
        raise ValueError("The online record has no usable name or code. Try the nutrition label.")
    record = dict(zip(FIELDS, item))
    if raw.get("nutrition_data_per") in ("100g", "100ml"):
        record.update(basis=raw["nutrition_data_per"], basis_inferred=0)
    return dict(Store.shape(record), live=True)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_photos = build_opener(_NoRedirect)
PHOTO_LIMIT = 3_000_000


def photo(folder, code, revision):
    """Return the cached path of a public product photo, downloading it once."""
    if not valid(code) or not re.fullmatch(r"(?:front|ingredients|nutrition)_\w+\.\d+", revision):
        raise ValueError("Unknown photo.")
    path = Path(folder) / f"{int(code)}-{revision}.jpg"
    if path.exists():
        return path
    with _photos.open(Request(photo_url(code, revision), headers=AGENT), timeout=8) as response:
        data = response.read(PHOTO_LIMIT + 1)
    if len(data) > PHOTO_LIMIT or not data.startswith(b"\xff\xd8"):
        raise OSError("Unexpected photo content.")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(f".{monotonic()}.part")
    partial.write_bytes(data)
    partial.replace(path)
    return path
