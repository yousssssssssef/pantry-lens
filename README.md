# Nutri

Scan a packaged food, check its nutrition for the amount you’ll eat, and compare the answer with the label. Nutri runs on a Mac and has a native iPhone app for offline scanning and search.

[**Watch the 30-second demo**](docs/launch/Nutri%20-%2030%20second%20demo.mp4) · [**Pass the carton**](docs/presentations/README.md) · [**Set up iPhone**](docs/ios-app.md) · [**Read the thesis**](docs/Pantry%20Lens%20-%20Thesis.pdf)

[![Nutri and Sprout. Open the product film.](docs/launch/Preview.jpg)](docs/launch/Nutri%20-%2030%20second%20demo.mp4)

## Start on macOS

1. Install Python 3.11 or [uv](https://docs.astral.sh/uv/), plus Apple’s command line tools for the Swift label reader. If Swift is unavailable, Nutri can use Tesseract with lower recall.
2. In a local checkout, double-click **[Start Nutri.command](Start%20Nutri.command)**. The first launch installs Python dependencies. Leave Terminal open and visit [the local app](http://127.0.0.1:8731).
3. Try the 479-product sample. Choose **Upload photo**, select the [practice barcode](static/samples/barcode.png) and ask **How much sugar in 15 g?** The sample record gives 8.45 g.
4. To search the full catalog, stop the app with Control-C, run the following in the repository root and restart Nutri.

```sh
.venv/bin/python build_catalog.py
```

The December 2026 build kept 4,451,395 records from Open Food Facts and USDA SR Legacy. Allow over 1 GB for the download and about 2.3 GB for the resulting index. A new export can change product counts and ranking. For optional local photo-assisted entry, follow the [Ollama setup](docs/community.md#how-photos-are-read).

## Connect an iPhone

| What you need | Where to start |
|---|---|
| Scan or search without a Mac nearby | Build the [native iPhone app](docs/ios-app.md). Its December 2026 offline catalog held 511,541 products. |
| Add a product for others | Start **[Start Nutri for Phones.command](Start%20Nutri%20for%20Phones.command)** on the Mac. On the same Wi-Fi, choose **Phones → Connect** on the Mac and **Settings → Connect to your Mac** in the app. Scan the pairing code inside Nutri. |
| Use the full web interface on a phone | Follow [browser pairing and certificate setup](docs/phone-access.md). Leave the Mac awake. |

If Nutri is already running in Mac-only mode, stop it before opening the phone launcher. The native app verifies the Mac during pairing without installing a browser certificate.

## Try the presentation

[![One mango carton, three questions about sugars, carbohydrate and missing allergen tags](docs/presentations/three-questions.jpg)](docs/presentations/pass-the-carton.pdf)

**[Pass the carton](docs/presentations/README.md)** is a 24-slide talk with a live scanner, a spelling test and a missing-product demonstration. Open the [offline HTML](docs/presentations/live/Nutri.html) locally or run the [live launcher](docs/presentations/live/Launch%20Nutri.command) after building the full catalog. The demo uses a temporary library independent of normal phone access.

[Slides PDF](docs/presentations/pass-the-carton.pdf) · [PowerPoint with notes](docs/presentations/pass-the-carton.pptx) · [Speaker guide and printable codes](docs/presentations/speaker-notes.pdf) · [Sample packs](docs/presentations/samples/)

The [media gallery](docs/launch/README.md) includes the product video, the [27-second Sprout prototype](docs/launch/sprout/nutri.mp4), feature images and screenshots. The product film uses a simulated camera. Sprout’s separate interactive story uses fictional packs.

## What it does

- **Scan.** One button for barcodes, labels and pack fronts. The photo stays on screen while it is read, then opens into the result.
- **Product page.** Front, ingredients and nutrition photos, eight nutrients per 100 g and per portion, traffic lights, Nutri-Score, NOVA, allergens, ingredients and source.
- **Allergens.** Declared tags plus allergens named in the ingredient text. Personal warning words under Filters.
- **Better choices.** Better scored products of the same category, or by less sugar, less salt, more protein and so on.
- **Questions.** "How much sugar in 15 g?", "contains milk", "compare with peanut butter".
- **Add missing products.** Photograph the front and the nutrition facts. The app fills in the product, you check it, and everyone who uses this Nutri server gets it, per country. See [products added by people](docs/community.md).
- **All data.** The owner sees, filters, checks and exports every entry in every country.
- **My products.** Save or correct a product from its label, with your own photos.

## What the research measured

The [Pantry Lens thesis](docs/Pantry%20Lens%20-%20Thesis.pdf) uses the project’s original name. The search experiment generated queries for 300 known items. A first-place hit matched the intended name and brand. The barcode test started with the digits already decoded.

| Test on the December 2026 catalog | Keyword baseline | Nutri Smart |
|---|---:|---:|
| Brand and name | 80.0% | 98.0% |
| One typing error | 54.7% | 87.7% |
| Last word removed | 61.0% | 64.3% |

The gain with a missing word was inconclusive. All 300 known codes resolved in the [lookup test](docs/results-scale.json). In the separate [label-reader evaluation](docs/results-labels.json), 874 of 1,087 reported values agreed with the reference, covering 874 of 1,446 reference values on 186 unseen photos. Public records can be incomplete or outdated.

**Check the physical package.** An empty allergen field cannot establish safety. The archived mango carton’s 200 ml front and 240 ml nutrition panel may show different versions. The 24 g estimate assumes the same recipe. None of the 186 test photos was tagged Arabic. The 3,991 Egypt-tagged records do not establish shelf coverage. The [100-pack Egyptian pilot](docs/field-study.md) is a proposal.

## Documentation

- [Master's thesis (PDF)](docs/Pantry%20Lens%20-%20Thesis.pdf) with design, experiments, limits and the path to production. [HTML source](docs/thesis.html).
- [Products added by people](docs/community.md): adding, countries and the owner's view.
- [Phone access](docs/phone-access.md): setup, what is protected and what is not.
- [iPhone app](docs/ios-app.md): a native app that works without the Mac.
- [Using the app](docs/interface.md), [data and licenses](docs/data.md), [reading photos](docs/vision.md) and [field study protocol](docs/field-study.md).
- Version 2 material: [pipeline](docs/pipeline.md) and [six-page study](Pantry%20Lens%20-%20IR%20Study.pdf).

The original Pantry Lens shortcuts still work. Existing installations keep their pairing records, saved products, `PANTRY_*` settings and Xcode project name.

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

The default Mac setup processes searches and package photos locally. A custom vision server receives the photos you submit to it. Open Food Facts receives requests for uncached product photos and explicit online barcode lookups. Shared contributions include the submitted photos. Your products are in `local/products.sqlite3` and `local/photos`, and products added for everyone are in `local/community`. Back up all three.

By default the app listens on this computer only. Phone access is a separate launcher, described in [phone access](docs/phone-access.md). It uses HTTPS and one-use connection codes, and it accepts private network addresses only. Do not forward its port to the internet.

## Licensing

Original project code is available under the [MIT License](LICENSE). The bundled MiniLM encoder and tokenizer retain their [Apache 2.0 license](model/LICENSE) and [attribution](model/README.md). The Open Food Facts snapshot and derived product database retain [ODbL 1.0 attribution and terms](docs/data.md). Product photos by Open Food Facts contributors retain [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). See [media credits](docs/launch/README.md) and [presentation credits](docs/presentations/README.md#archive-and-credits). Bricolage Grotesque and DM Sans ship with their [font licenses](static/nutri/). Keep personal databases, exported labels, pairing files and private photos out of contributions.
