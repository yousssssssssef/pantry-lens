# Pantry Lens presentation rehearsal

**Opening line:** “A barcode tells us which product we’re holding. The nutrition panel tells us what this package says. Pantry Lens shows both so you can see where an answer came from and spot when the evidence is weak.”

Suggested timing is 8 minutes plus questions. If you get 4 minutes, keep the opening, the demo, the two headline benchmarks and the limitation about testing in real shops.

## What to open

- [Original six-slide PDF](<system-figures/Pantry Lens - System Figures.pdf>) and [original speaker notes](system-figures/Speaker-notes.md). The figures describe the 479-product prototype. Introduce them as the first build and use the thesis for the current architecture and results.
- [Thesis PDF](<../../../docs/Pantry Lens - Thesis.pdf>) and [earlier six-page IR study](<../../../Pantry Lens - IR Study.pdf>). The earlier study explains the prototype experiment. The thesis measures the scaled build.
- [Start the Mac demo](<../../../Start Nutri.command>) and open [Nutri](http://127.0.0.1:8731). [Interface guide](<../../../docs/interface.md>) and [project README](<../../../README.md>) cover controls and setup. [System pipeline](<../../../docs/pipeline.md>) records the intermediate v2 implementation. Use thesis §§5–7 for v3.
- [Egyptian shelf study protocol](<../../../docs/field-study.md>) is the proposed next evaluation. The [iPhone notes](<../../../docs/ios-app.md>) describe the separate native app.

## Slide cues

| Time | Slide | What to say |
|---|---|---|
| 0:00 | 1 · Runtime | Use the opening line, then trace one photo from browser to local FastAPI service to the result. Explain where the product record comes from. These arrows show the original prototype. The current scan response can include the matched product in the same request. Explicit live lookup sends the code to Open Food Facts, and public product photos can also be fetched remotely. |
| 0:55 | 2 · Catalog | “Our first frozen sample went from 801 source rows to 496 accepted rows and 479 unique products. We built a barcode lookup, a word index and a vector index.” Bridge to v3, which uses a local SQLite/FTS5 catalog with 4,451,395 products. Vectors cover the 250,000 most-scanned products. |
| 1:40 | 3 · Retrieval | Explain why word search and semantic search can disagree. The mustard example shows how rank fusion helped on the small prototype. In v3, the larger catalog can rank hot dogs first for that query. Use the saved example on the slide, then explain how v3 takes a capped candidate set and scores word relevance, string similarity, exact names, popularity and record completeness. Vectors help when wording gives weak evidence. |
| 2:35 | 4 · Scan decisions | “For a barcode, the first task is to identify the product. For the nutrition panel, the first task is to read the right value from the right column.” In v3, ZXing-C++ is the first barcode decoder. On the Mac, Apple Vision is the primary text reader and Tesseract is a fallback. The parser groups text by position, tests alternative readings, checks units and contradictions, and leaves uncertain values open for review. |
| 3:30 | 5 · Calculation | Demo the bundled barcode and ask about 15 g. “The record lists 56.3 grams of total sugars per 100 grams. For 15 grams, multiply by 15 over 100 and round to 8.45 grams.” Point to the product and basis. These are rule-based calculations tied to the selected record. |
| 4:45 | 6 · Routing | “A code needs an exact lookup, a product name needs a ranked search, and a question about quantity needs a selected product.” Show the bundled label photo beside its extracted fields. If a record is missing, the workflow offers lookup or user-reviewed entry. |
| 5:40 | Thesis pp. 12–13 | Show top-1 search accuracy and label precision/recall. Name the baselines and denominators before discussing the results. |
| 7:10 | Close | “We showed that you can search millions of products locally and trace a nutrition answer to a record or a photo. Our next test is to see how well that works on physical phones in Egyptian shops, with Arabic labels and hard-to-read packages.” |

## Demo and fallback

1. Open the app on the presentation Mac before the session. Upload the [bundled barcode](<../../../static/samples/barcode.png>) and confirm it opens Nutella, code **3017620422003**.
2. With the product selected, ask **How much sugar in 15 g?** Expect **8.45 g total sugars**. Point to the source and the portion basis.
3. Upload the [bundled label](<../../../static/samples/label.png>). Show the photo and the extracted protein value of **11** on the displayed label basis. Point out that an unreadable field stays unknown. Skip saving during the demo.
4. If camera access, networking or the projector gets in the way, show slide 5 for the arithmetic and [the saved label review screen](<../../../docs/app-label-desktop.webp>) for the OCR workflow. The sample files let you rehearse without venue camera permissions.

Verified on the original local checkout using a temporary private library and the full catalog: the bundled barcode resolved correctly, the portion answer was 8.45 g, and the label returned protein 11. The automated suite reported 105 passed, one skipped and 18 passing subtests. These checks used saved images and the local API. Rehearse the browser, camera and projector on the presentation setup.

## Thesis in three minutes

- **Research question and contribution** (pp. 2–3, 7–9). Can one Mac search a large food catalog interactively, read nutrition panels from photos and signal when the evidence is weak? The work combines a local index, a label reader that uses table layout and nutrition constraints, and explicit review and abstention.
- **Search experiment** (pp. 11–12). On 300 known products with generated brand-and-name queries, the correct result ranked first **98.0%** of the time versus **80.0%** for BM25. With one typo, it was **87.7%** versus **54.7%**. The median full-catalog search was about **9 ms** on one Mac. All 300 known codes resolved in the database lookup test, which measured lookup after the code was known.
- **Label experiment** (pp. 11, 13–15). On **186 downloadable photos from a final unseen set**, field-level precision was **0.80**, recall **0.60**, and F1 **0.69**. Of 220 selected photos, 34 could not be downloaded. Median processing time was **263 ms**. In a separate audit of 24 disagreements, the package supported the reader in about half, so database agreement is an imperfect measure of correctness.
- **Scope and next study** (pp. 15–17). Queries came from records, and the photos came from contributors. The thesis snapshot had 3,991 products tagged with Egypt. The proposed field study would measure correct decodes, index coverage, end-to-end success and independently transcribed label values, retaining failures in the denominator.

## Likely questions and short answers

- **What did you build beyond an Open Food Facts lookup?** “Barcode lookup is one route. We also implemented local ranked retrieval, photo-to-field extraction, source display, user review and rule-based calculations. We benchmarked search and label reading separately.”
- **Is the scanner 98% accurate?** “That figure is top-1 retrieval on 300 known-item text queries. For nutrition labels, measured precision was 0.80 and recall was 0.60. Physical-camera success in shops still needs measurement.”
- **What happens when a blurry barcode is wrong but passes the checksum?** “For tiny codes in the thesis experiment, we required two decoders to agree. Of 600 tiny-code images, 60 were read correctly and 540 got no answer, with zero observed wrong reads. The trade-off is more requests for a closer photo.”
- **How can you evaluate OCR against a database with mistakes?** “Use the database for a repeatable benchmark and check disagreements against the printed label. Next, have independent readers transcribe the label value, unit and basis before running OCR.”
- **Why do you show both 479 and 4.45 million?** “479 is the frozen prototype collection behind these diagrams. The thesis scales the local index and uses a different ranking pipeline. I’m quoting the current benchmark from the thesis.”
- **What can you claim about Arabic labels and iPhone?** “The parser includes Arabic nutrient terms, and there’s a separate native iPhone build. Field accuracy on Arabic packaging and performance on a physical iPhone remain open.”
- **Does it work offline?** “With the catalog installed, the Mac can scan, search and calculate portions locally. Live lookup and uncached public product photos use the network.”
- **Does ‘none recorded’ mean allergen-free?** “It means the available record and the ingredient text checked by the app supplied no warning. The package declaration is the evidence to verify. We haven’t benchmarked allergen detection against expert annotations.”
