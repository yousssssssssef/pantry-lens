# Pantry Lens

Photograph a food package and see what is in it. Pantry Lens reads barcodes, nutrition labels and pack fronts on your Mac, searches 4.45 million products locally, and shows where each value comes from.

![Product page](docs/app-product-desktop.webp)

## Start on macOS

Double-click **Start Pantry Lens.command** and leave the window open. The app opens at [127.0.0.1:8731](http://127.0.0.1:8731). The first start installs the Python packages.

The app runs at once with a sample of 479 products. To search everything, build the full catalog:

```sh
.venv/bin/python build_catalog.py
```

This downloads the public data (over 1 GB), then takes about six minutes on the development Mac. It needs about 2.3 GB for the result. Restart the app afterwards. Run the same command later to refresh the data: delete `refresh/off/products.csv.gz` first to get a new export.

Requirements: Python 3.11 and the Swift compiler from Apple's command line tools. Without Swift the app falls back to Tesseract, which reads far fewer labels.

## What it does

- **Scan.** One button for barcodes, labels and pack fronts. The photo stays on screen while it is read, then opens into the result.
- **Product page.** Front, ingredients and nutrition photos, eight nutrients per 100 g and per portion, traffic lights, Nutri-Score, NOVA, allergens, ingredients and source.
- **Allergens.** Declared tags plus allergens named in the ingredient text. Personal warning words under Filters.
- **Better choices.** Better scored products of the same category, or by less sugar, less salt, more protein and so on.
- **Questions.** "How much sugar in 15 g?", "contains milk", "compare with peanut butter".
- **Add missing products.** Photograph the front and the nutrition facts. The app fills in the product, you check it, and everyone who uses this Pantry Lens gets it, per country. See [products added by people](docs/community.md).
- **All data.** The owner sees, filters, checks and exports every entry in every country.
- **My products.** Save or correct a product from its label, with your own photos.

## Measured results

| Measure | Result |
|---|---|
| Barcode lookup | 0.18 ms, 300 of 300 correct |
| Search by brand and name | right product first in 98%, median 9 ms |
| Search with one typing error | right product first in 88% |
| Label values on 186 unseen photos | precision 0.80, recall 0.60, median 263 ms |
| Tiny barcodes, 600 images | no wrong reads, most need a closer photo |

**Always check the package.** About one label value in five differs from the public record, and public records are often wrong too. No physical phone has been tested.

## Documentation

- [Master's thesis (PDF)](docs/Pantry%20Lens%20-%20Thesis.pdf) with design, experiments, limits and the path to production. [HTML source](docs/thesis.html).
- [Products added by people](docs/community.md): adding, countries and the owner's view.
- [Phone access](docs/phone-access.md): setup, what is protected and what is not.
- [iPhone app](docs/ios-app.md): a native app that works without the Mac.
- [Using the app](docs/interface.md), [data and licenses](docs/data.md), [reading photos](docs/vision.md) and [field study protocol](docs/field-study.md).
- Version 2 material: [pipeline](docs/pipeline.md) and [six-page study](Pantry%20Lens%20-%20IR%20Study.pdf).

## Code

| File | Role |
|---|---|
| `app.py` | HTTP interface, limits and security headers |
| `vision.py`, `label.swift` | Barcode and text recognition |
| `nutrition.py`, `nutrients.py` | Label parser, consistency checks, traffic lights, allergens |
| `build_catalog.py`, `store.py` | Full catalog and its search |
| `retrieval.py`, `dialogue.py` | Sample index, query expansion, questions |
| `phone.py`, `people.py` | HTTPS door for phones, people, codes and sessions |
| `community.py`, `extract.py`, `places.py` | Products added for everyone, reading a pack from photos, countries |
| `library.py`, `online.py` | Saved products, live lookup and photo proxy |
| `static/` | Interface |
| `ios/`, `build_mobile.py` | iPhone app and its offline catalog |

## Tests and experiments

```sh
.venv/bin/python -m pytest -q
.venv/bin/python evaluate.py
.venv/bin/python evaluate_scale.py
.venv/bin/python evaluate_labels.py --split final
```

The last two need the full catalog, and the label evaluation downloads its photos on first use. `tests/browser_flow.py` drives Chrome with a simulated camera. It also needs `ffmpeg` and `playwright`.

## API

Interactive documentation is at [/docs](http://127.0.0.1:8731/docs) while the app runs.

| Endpoint | Purpose |
|---|---|
| `POST /api/scan?mode=auto\|label` | Read a photo. Returns the product, name matches or label values |
| `POST /api/decode` | Barcode only, for camera frames |
| `POST /api/query` | Search, barcode, or question about the products in `context` |
| `GET /api/suggest?q=` | Search as you type |
| `POST /api/lookup` | Ask Open Food Facts for one missing barcode |
| `GET /api/photo/{code}/{front,back,panel}` | Product photo |
| `POST /api/read` | Draft a product from its photos. Saves nothing |
| `/api/contributions` | Add, list, edit and delete products for everyone |
| `/api/admin/…` | Owner only: totals, all entries, decisions and export |
| `/api/products` | List, add, edit and delete saved products and their photos |

Settings: `PANTRY_DB` (saved products), `PANTRY_CATALOG` (catalog file), `PANTRY_HOSTS` (extra host names), `PANTRY_VISION_MODEL` and `PANTRY_VISION_URL` (photo reading through Ollama) and `PANTRY_OCR=tesseract`.

## Privacy and limits

Photos and searches stay on this computer. Product pictures load from Open Food Facts when a product appears, so that service can see which products you view. A live lookup sends the barcode. Your products are in `local/products.sqlite3` and `local/photos`, and products added for everyone are in `local/community`. Back up all three.

By default the app listens on this computer only. Phone access is a separate launcher, described in [phone access](docs/phone-access.md). It uses HTTPS and one-use connection codes, and it accepts private network addresses only. Do not forward its port to the internet.

## Licensing

Original project code is available under the [MIT License](LICENSE). The bundled MiniLM encoder and tokenizer retain their [Apache 2.0 license](model/LICENSE) and [attribution](model/README.md). The Open Food Facts snapshot and derived product database retain [ODbL 1.0 attribution and terms](docs/data.md). Please keep personal databases, exported labels and private photos out of contributions.
