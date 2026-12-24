> This page documents version 2. Version 3 replaced the scan flow, the label reader and the search over the full catalog. See the [thesis](thesis.html) for the current design and results.

# Pantry Lens 2 · From package to searchable record

**Research question.** Can a user extend a local product collection from a package, retrieve the correct record immediately and preserve a reproducible benchmark?

[User walkthrough](interface.md) · [Data flow figure](flow.png) · [Measurements](results-v2.json) · [Basket trials](egypt-v2.json)

![Data flow through capture, review, commit and retrieval](flow.png)

## 1. Implementation review

| Problem observed | Change and rationale | Remaining risk |
|---|---|---|
| Camera input depended on a file picker. OCR on every frame would consume CPU. | A video preview sends one frame at a time to a dedicated ZXing-C++ route. A deliberate capture starts OCR. | Two reads of a stationary image can repeat the same error. Test on real devices. |
| Unknown barcodes ended in a lookup failure. Online results disappeared after restart. | Carry the code into an editable form. Review a package or online record and save locally. | The user must verify the variant and source. |
| Editing the original JSON would change the academic evaluation collection. | Store additions in a separate SQLite table. Reload the same frozen collection for experiments. | Production rankings can differ from the benchmark as the library grows. |
| A failed indexing operation could leave a saved product invisible to search. | Build a replacement search index inside the write transaction, commit, then publish. | One process owns the index. More workers require coordination. |
| Hybrid retrieval sometimes demoted an exact package name. A quantity in a name could trigger portion arithmetic. | Smart prioritizes exact normalized labels and checks for a matching name before interpreting a portion. | Shared names still require checking the barcode. |
| A follow-up could name a different food and reuse the previous product. | Unrecognized terms in nutrient questions trigger a request to select the product. | The conservative vocabulary can reject valid paraphrases. |
| Missing label fields could be confused with zeros. | Review shows the source photo when available. Nullable numeric fields retain explicit zeros. | OCR can miss qualifiers, decimal points and units. |

## 2. Capture and information extraction

The browser uses [getUserMedia](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia) on localhost with user permission. The scanner draws a frame up to 1,440 pixels on its longer side and waits for a response plus about 230 ms before the next attempt. Limiting concurrent work and confirming consecutive results follow [Google's real-time barcode guidance](https://developers.google.com/ml-kit/vision/barcode-scanning/android). This project uses ZXing-C++ on the Mac. A native [VisionKit scanner](https://developer.apple.com/documentation/visionkit/datascannerviewcontroller) would require a separate Apple client.

**Identifier path.** POST /api/decode accepts EAN-8, EAN-13 and UPC-A images. If no code is found, a second pass increases contrast and restores a white margin. Multiple detected codes require reframing. Two matching frames trigger automatic lookup. Uploaded images, the Capture button and manual entry are deliberate single actions. The query service checks the printed digits, including the alternating 1 and 3 modulo-10 check. It supports 8, 12, 13 and 14 digit identifiers. Leading zeros are preserved in strings and the lookup key is padded to 14 digits. The checksum detects many transcription errors. It cannot confirm package contents.

**Label path.** POST /api/scan extracts candidate fields with local Tesseract and an optional macOS Vision fallback. See [the extraction rules](vision.md). A reviewer checks one product and one measurement basis. A readable conflicting code blocks attachment in the editor. Missing codes on the back leave the pairing to the reviewer. No photo, raw OCR transcript or confidence score is saved in the product row. Origin describes the initial entry path and does not establish field-level provenance.

## 3. Validation and persistence

The form sends JSON to POST /api/products. FastAPI and Pydantic require a valid code, a meaningful name, an explicit basis, at least one measured nutrient and a checked review flag. Clients can set this flag themselves. It is a confirmation step, not independent verification.

| Field | Meaning |
|---|---|
| barcode, name, brand, category, aliases | Identity and searchable text. Use an existing category for more useful alternatives. |
| basis | 100g or 100ml. There is no automatic density conversion. |
| kcal, sugar, fat, protein | Energy in kcal and grams of each nutrient on that basis. Null means unknown. |
| ingredients, allergens | Display and text filters. Missing tags cannot establish absence. |
| origin, reviewed, created, updated, revision | Entry method, confirmation, UTC timestamps and current version token. |

The validator bounds each gram value at 100 and kcal at 950. It checks the sum of measured grams against 101 per 100 g, allowing rounding. When energy is available, it flags records where 4 × (sugars + protein) + 9 × fat exceeds 1.15 × kcal + 5. This lower-bound heuristic uses only measured contributions. It can reject unusual labels and cannot validate a complete energy balance.

SQLite stores a 14-digit primary key and a JSON record at `local/products.sqlite3`. The primary key prevents duplicate identifiers. JSON accommodates partial labels. For this classroom collection SQLite supplies transactions without running a separate database server.

1. The app takes a write lock and starts BEGIN IMMEDIATE. The reference collection is read-only.
2. POST requires a new identifier. PUT and DELETE require the current revision. Stale requests return HTTP 409. Invalid values return 422.
3. The transaction stages the insert, update or deletion. The service builds a search index from the reference collection plus the pending rows. A failure rolls back the write and leaves the previous index available.
4. After commit, the service publishes the replacement index. A restart reconstructs it from disk. A power loss after commit but before the response can leave a saved record. Check by barcode before retrying.

## 4. Indexing and retrieval

**Exact access.** A hash map resolves an identifier directly. A second map links normalized product names and both orders of the brand and name pair to candidate rows. An identifier bypasses text filters. A name may have multiple matches.

**Lexical retrieval.** SQLite FTS5 builds an inverted index over normalized names, brands, categories and aliases. BM25 uses field weights of 5, 3, 2 and 1 respectively. Ingredients and nutrition participate in filtering or display. They are excluded from the embedding and lexical document.

**Dense retrieval.** The local all-MiniLM-L6-v2 encoder runs with ONNX Runtime on CPU. It processes up to 96 tokens, averages non-padding token vectors and normalizes the result. A matrix product gives cosine similarity for each document. Exact vector scoring is inexpensive at this size. An approximate nearest-neighbor service would introduce another recall tradeoff. A write rebuilds the in-memory maps and FTS table and reuses embeddings for unchanged document text. Local embeddings are regenerated on restart.

**Fusion.** Hybrid expands selected phrases and applies RapidFuzz correction to unknown tokens of at least five characters at a similarity threshold of 84. Reciprocal rank fusion adds 1/(60 + rank) over the first 50 results per list. Dense candidates below 0.32 are omitted. Smart adds 1 to each exact normalized label match surviving the filters. This exceeds the maximum combined rank contribution of 2/61. The displayed retrieval score is specific to that method. It is not a probability.

**After retrieval.** Follow-ups carry selected IDs. Portion arithmetic scales measured values by quantity divided by 100. Only like units are compared. Alternatives require a shared normalized category, the same basis and a known value for the requested measure.

## 5. Evaluation and limits

Run `python evaluate.py` in the project directory. The [machine-readable results](results-v2.json) include input hashes and retrieved IDs. Evaluation calls the ranker directly. It excludes the dialogue rules, image recognition and user additions.

| Method | Exact name first / 408 | Exact name in top 5 | Mixed P@5 | Mixed R@5 | Mixed MRR@5 | Mixed nDCG@5 |
|---|---:|---:|---:|---:|---:|---:|
| BM25 | 387 | 408 | .2571 | .6803 | .7238 | .6991 |
| Semantic | 373 | 407 | .3371 | .8071 | .8714 | .8171 |
| Hybrid | 381 | 408 | .4114 | .8928 | .9524 | .9136 |
| Smart | 403 | 408 | .4114 | .8928 | .9524 | .9136 |

**Known-item retrieval.** Among 479 reference products, 408 normalized brand and name combinations were unique. Smart increased rank-one success from 93.4% to 98.8% on those copied labels. All 479 catalog codes returned the expected ID. The exact-name experiment favors literal matching and does not measure recognition of unseen packages.

**Mixed queries.** On 35 judged questions over 60 documents, both Hybrid and Smart placed a relevant result first 32 times and in the first five 35 times. Each method returned the same ordering across three repetitions per query. P@5 measures the relevant fraction of five slots. R@5 measures the fraction of all relevant documents recovered. MRR rewards the first relevant rank and nDCG rewards graded relevance near the top. A hit in the first five can coexist with low precision. The mixed set shows no measured improvement over Hybrid.

**Package photos.** The [five Egyptian trials](egypt-v2.json) produced five correct decodes and four matches in the frozen catalog. Code 6222014352416 was absent. The images were selected for visible barcodes. These results cannot estimate real-world camera accuracy or label extraction accuracy. The [original OCR study](vision.md) recovered eight of twelve target numbers on development examples. An independent test should sample unseen packages with glare, glare-free views, curved labels, bilingual text and serving columns. Record abstentions and wrong values separately.

**Regression checks.** The Python suite passed 36 tests plus four subtests. It covers concurrent duplicate submissions, stale edits, rollback after injected indexing failure, unit handling, zero values and retrieval. Chrome checks ran at 1280 × 820 and 390 × 844. A simulated camera and a disposable database exercised two-frame confirmation, a mismatched photo, OCR, saving, process restart, text retrieval, editing and deletion. This does not test physical autofocus or iPhone Safari.

## 6. Operating the library

Use a single Uvicorn worker on loopback. `PANTRY_DB` selects another SQLite path for testing. **My products → Export JSON** provides readable data for inspection. The app has no JSON import. For recovery, stop the server, copy the database to a private backup, and retain the matching reference snapshot. To restore, point PANTRY_DB to a working copy of the backup, start the same application version and verify the count and a known code. Never place private rows in a shared course archive.

Each person connected through [phone access](phone-access.md) has a separate database. Public hosting still requires rate limits, backups and a retention policy. Before scaling, measure write latency as the collection grows, design coordinated index updates and validate nutrition extraction on independent field data.
