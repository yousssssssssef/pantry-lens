# Pantry Lens

Scan a food package, look up its barcode, compare nutrition and add missing products to a private local library. Pantry Lens is a standalone information retrieval project with a browser interface and a Python backend.

![Pantry Lens home screen](docs/home.png)

## Quick start on macOS

Double-click **Start Pantry Lens.command**. Leave the terminal running and open [the local interface](http://127.0.0.1:8731). If already running, the launcher reopens the page. Control-C stops a foreground server. The launcher creates a project-local .venv with uv or Python 3.11 and pip. Package installation may require internet access. Tesseract with English data must be installed separately for the primary OCR stage. Swift and Apple Vision enable the optional macOS second pass.

Local additions live in `local/products.sqlite3`. Keep this file when upgrading. Use one server process per database.

**Start with Scan a product → Try a sample → Barcode**, then ask “How much sugar in 15 g?” and “Less sugar”. Use Retrieval lab for “nutela” and “yellow condiment for hot dogs”. The [presentation walkthrough](docs/interface.md) covers comparison and photo input.

## Reading order

- [Version 2 audit, indexing and evaluation](docs/pipeline.md) and [scan walkthrough](docs/interface.md) cover the current app.
- The original [six-page IR study](Pantry%20Lens%20-%20IR%20Study.pdf) and [editable print source](docs/report.html) cover version 1 terminology, architecture, experiments, limitations and defense questions. Print the HTML in Chrome on A4 at 100% with backgrounds and no headers to regenerate the PDF.
- [Collection and license](docs/data.md) documents sampling, missing values, live refresh and offline replay. Data from [Open Food Facts contributors](https://world.openfoodfacts.org/data), ODbL 1.0. [Encoder provenance](model/README.md) includes the model and license.
- [Vision experiments](docs/vision.md) separate barcode recognition, OCR, numeric extraction and abstention. [Ranking output](docs/results-v2.json) gives query-level IDs and scores. [Queries](data/topics.json) and [judgments](data/judgments.json) contain the test inputs.
- [Field protocol](docs/field-study.md) and [empty basket template](docs/basket.csv) support independent validation before deployment.

## Reproduce with Python 3.11

Use a terminal in this directory. The Python build needs SQLite FTS5. Install uv, Python 3.11 and Tesseract with English data. The first run builds local embedding caches from the bundled encoder. These commands use a fresh environment.

```sh
uv venv --python 3.11 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
(cd model && shasum -a 256 -c SHA256SUMS)
python -m pytest -q
python evaluate.py
python -m uvicorn app:app --host 127.0.0.1 --port 8731
```

The test suite uses synthetic scans and simulated remote records. The ranking experiment writes docs/results-v2.json. Run python tests/browser_library.py with Chrome, Playwright, ffmpeg and Tesseract for a simulated camera and isolated save, restart, edit and delete cycle. Timings vary between runs. `python evaluate_vision.py` separately downloads four public test images. For optional UI automation install `uv pip install playwright==1.66.1` and run `python tests/browser_smoke.py` with Google Chrome installed and the server running. Browser checks cover 1280 × 820 and 390 × 844. No physical iPhone test has been performed.

## Interfaces and constraints

Open [interactive API documentation](http://127.0.0.1:8731/docs) on the running service. FastAPI validates requests and Uvicorn runs one local worker. Browser state contains the focus and comparison selections. There is no account, hosted chatbot or session database.

| Endpoint | Meaning |
|---|---|
| GET /api/info | Active count, local count, version, encoder and provider |
| POST /api/query | JSON with q, optional mode (smart by default, hybrid, semantic, bm25), context (list of product IDs), filters (max_sugar, min_protein, max_kcal, brand, exclude) |
| POST /api/decode | Barcode-only frame decoding |
| GET, POST /api/products | List reviewed additions or create one |
| PUT, DELETE /api/products/{code}?revision=… | Replace or delete a local record with a current revision |
| POST /api/scan | Multipart file. Returns barcode, OCR text, fields and warnings. The UI queries the decoded digits separately. |
| POST /api/lookup | Explicit online lookup of a valid missing code via Open Food Facts. Sends the digits, never the photo or conversation. |

For a focused follow-up, pass the previous context list back. Use `id:3017620422003` to select explicitly or `compare:ID1,ID2` to compare. Text results use the first candidate as focus. Check its barcode before asking questions. The rule-based dialogue handles portions, ingredients, comparisons and lower sugar, lower energy or higher protein alternatives. It can misinterpret unsupported phrasings. Numeric filters apply to each product’s own recorded basis. Exact identifiers bypass filters. There is no unit conversion between mass and volume. Scores are specific to the ranking method. Zero on a direct lookup means no ranking was used.

The optional live button sends only the code to the provider, which can observe the network request. Accepted live rows remain in memory for ID lookups until restart, capped at 256. They enter search only after review and save. Evaluation uses the original collection. Live calls can fail, be rate-limited or be rejected by quality checks. A successful live test used 5000159461122. Two public examples, 5449000000996 and 3017620425035, had quality flags at test time. No automatic update of the deposited snapshot occurs.

This is a local research tool. The loopback and host restrictions are intentional. Use a protected transport, authentication and request size limits before any network deployment. Do not expose the development service directly on Wi-Fi. Inspect real packaging before relying on nutrition or allergen information.

## Licensing

Original project code is available under the [MIT License](LICENSE). The bundled MiniLM encoder and tokenizer retain their [Apache 2.0 license](model/LICENSE) and [attribution](model/README.md). The Open Food Facts snapshot and derived product database retain [ODbL 1.0 attribution and terms](docs/data.md). Please keep personal databases, exported labels and private photos out of contributions.
