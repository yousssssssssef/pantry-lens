# Data and licenses

## Full catalog (version 3)

`build_catalog.py` builds `local/catalog.sqlite3` from two public sources:

- [Open Food Facts](https://world.openfoodfacts.org/data) export, Open Database License 1.0. If you publish a database made from it, keep the attribution and the same license.
- USDA SR Legacy generic foods, public domain (CC0).

The build of 24 December 2026 read 4,981,083 rows and kept 4,451,395 products. Rows need a name and a valid barcode. Duplicate codes keep the most scanned, most complete copy. Impossible values are removed and contradictions are flagged, never corrected. The export does not state whether values are per 100 g or 100 ml, so the unit is inferred from the pack size and marked as inferred.

Product photos are by Open Food Facts contributors under CC BY-SA 3.0. The app downloads them when needed and caches them in `local/photo-cache`. They are not part of this repository.

[Coverage by field and known gaps](thesis.html#c4) are in the thesis.

The rest of this page describes the fixed sample of 479 products, which the app uses until the full catalog exists and which the judged queries in `evaluate.py` still use.

## Products added by people

Shared entries and their photos are in `local/community`, separate from the public catalog. `local/catalog-countries.sqlite3` is derived from the catalog and can be rebuilt. Neither is part of this repository. See [products added by people](community.md).

## Sample collection and reproducibility

**Database attribution.** Contains information from [Open Food Facts and its contributors](https://world.openfoodfacts.org/data). This project's deposited source extract and derived product database are available under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Keep attribution and share-alike obligations with redistributed databases. See [reuse conditions](https://support.openfoodfacts.org/help/en-gb/12-api-data-reuse/94-are-there-conditions-to-use-the-api) and [terms](https://world.openfoodfacts.org/terms-of-use). The sample includes no product photographs. Review licensing before combining it with any private Remi database.

## Why this collection?

A branded grocery task needs product identifiers, ingredient panels and regional variants. Generic composition tables would give nutrient averages but lose the exact package match. Open Food Facts (OFF) provides those identifiers and a public record for inspecting each result. Its community records can be incomplete, mislabeled or out of date. In this project, an exact hit means equality with a stored code. The package in the user's hand remains the reference for its contents.

**Sampling method.** This is a purposive convenience sample retrieved on 23 December 2026. We selected the [Nutella test record](https://world.openfoodfacts.org/product/3017620422003) separately, four 100-row Egypt search responses (one legacy search and v2 pages 1, 2 and 4), and one 100-row UK v2 search for each of peanut butters, chocolate spreads, milks and chocolates. Other requests, including Egypt page 3, encountered HTTP 503 responses. Only successful complete pages entered the dataset. Exact request URLs are the top-level keys of the compressed JSON. Results can overlap across queries.

| Processing stage | Rows |
|---|---:|
| Raw response rows in the compact extract | 801 |
| Passed validation before deduplication | 496 |
| Distinct product codes retained | 479 |
| Of these, tagged with Egypt as a market | 139 |
| With some Arabic in a name or alias | 11 |
| With ingredients / at least one allergen tag | 380 / 305 |
| With total sugars / protein / fat | 440 / 474 / 475 |
| Per 100 g / per 100 ml | 400 / 79 |
| Explicit basis / inferred from package unit | 344 / 135 |

Market tags do not establish origin, current Egyptian retail availability or formula equivalence. The three largest categories are spreads (175), chocolates (90) and milks (85). These near-duplicates make fine-grained ranking challenging and bias broad category comparisons. With 43 uncategorized products and little Arabic text, test local coverage and language quality separately. For a field estimate, record consecutive purchases across shops, including every miss, before expanding the collection. Freeze the index for the full run.

## Normalization and uncertainty

1. Require a nonempty name of at most 180 characters and a nonzero 8, 12, 13 or 14 digit identifier passing the alternating 3/1 check digit test. Preserve leading zeros. Keep the first acceptable row per exact code in source order. Several package sizes can share a name.
2. Use the English name if present, retain original and Arabic aliases when available, and add up to three specific English taxonomy tags. Map products into comparison groups by a fixed tag priority. Peanut butter and chocolate spread share the spreads group. A category is a retrieval aid and can contain unsuitable substitutions.
3. Read OFF normalized `*_100g` fields for kcal, sugars, proteins and fat. Use `nutrition_data_per` when it explicitly says 100g or 100ml. Otherwise fall back to the package unit and set `basis_inferred=true`. Reject unknown units. This fallback can misidentify the nutrition panel basis. Never equate mass with volume. No serving conversion is attempted at ingestion. Even explicit units can be entered incorrectly.
4. Drop records with OFF quality errors except the missing serving size warning, since analysis uses standardized fields. Reject invalid kcal outside 0–900 or missing kcal. For each macronutrient, missing, qualified (such as less than), or out-of-range values become null. Retain real zeros. Round to three decimals. Reject sums above 101 g or where 4 × (sugars + protein) + 9 × fat exceeds 1.15 × kcal + 5. These are heuristic data checks with rounding tolerance. They can discard legitimate outliers and miss incorrect records.
5. Ingredients are copied in English when available, otherwise in the source language. Allergen tags can be inferred upstream and omit traces. Empty strings and empty lists mean unknown. Total sugars do not establish added sugar. Never infer allergen safety from absence in the index.

## Replay and refresh

From the project directory, use Python 3.11 with only the standard library. Offline replay regenerates the exact product file from the compact source. It preserves fields used by the normalizer, country tags and source modification times where supplied.

```sh
python catalog.py data/off.json.gz /tmp/replayed-products.json
cmp data/products.json /tmp/replayed-products.json
python -m unittest discover -s tests -p test_catalog.py
```

The snapshot SHA-256 is `7335e686a8ebe7dd7233544c30a4f2de75634717a8467c166c232f38538ce22f`. The product file SHA-256 is `b32aecadc46517f23dddd90492433978babe300e875a89f92d23cdb1858f16e2`.

For a separate live collection, use a new empty cache. The [API](https://openfoodfacts.github.io/openfoodfacts-server/api/) can change over time. A live run includes a custom user agent, waits between requests, retries temporary gateway errors and reuses completed responses on restart.

```sh
mkdir -p refresh
python catalog.py refresh/off.json.gz refresh/products.json --fetch refresh/cache
```

An unavailable page stops the live run. Rerun with the same cache later. Review counts and unit changes before replacing the evaluated snapshot, then rebuild the index and rejudge relevance on the new collection. The published results apply to the deposited version only.

## Local collection in version 2

Reviewed additions are kept separately in SQLite. The evaluation scripts read only the original snapshots. Before replacing a snapshot, reconcile any overlapping GTINs with your local collection. A collision prevents startup to avoid silently replacing a reviewed label. See [storage and recovery](pipeline.md).
