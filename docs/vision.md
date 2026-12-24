# Reading photos

## Version 3

1. **Barcode.** ZXing-C++ reads the photo, then a contrast-stretched copy, then Apple Vision and enlarged copies. If the bars are narrower than 1.6 pixels, two decoders must agree.
2. **Text.** A resident Apple Vision process returns words with positions. Tesseract is the fallback on other systems (`PANTRY_TESSERACT_LANG` sets its languages).
3. **Values.** The parser reads the words as a table, as a sentence and as separate blocks. It keeps the combination that fits the energy and subset rules. A value it cannot support stays empty.

On 186 unseen photos: precision 0.80, recall 0.60, F1 0.69 against the public records, which contain errors themselves. See [the evaluation](thesis.html#c9) and [raw results](results-labels.json).

The text below documents version 2 and its small experiment. Its implementation details no longer apply.

# Version 2: what can a scan establish?

A barcode gives an identifier for exact retrieval. A photograph of a label supplies candidate text for information extraction. A correctly decoded identifier may be absent from the index, and a correctly read number may belong to the serving column. Evaluate these errors separately.

## Demonstration

Upload [the EAN-13 fixture](../static/samples/barcode.png) and check for 3017620422003. Then upload [the fictional oat label](../static/samples/label.png) and check the basis before reading the numbers. The oat spread is synthetic and has no associated catalogue record. For an unknown product, take a second picture of the upright English nutrition panel, cropped tightly around the heading and a single column. Avoid glare. Check even plausible values against the physical package.

## Design decisions

- [Pillow HEIF](https://pillow-heif.readthedocs.io/en/latest/pillow-plugin.html) supports iPhone still images alongside Pillow's JPEG, PNG and WebP readers. The decoder checks for images up to 12 MiB, 26 megapixels and 9,000 pixels per side. Two concurrent analysis slots bound active image processing. The routine passes images in memory to local processes. It does not append results to the corpus.
- [ZXing-C++](https://github.com/zxing-cpp/zxing-cpp) reads the symbols directly. Only valid EAN-8, EAN-13 and UPC-A results are accepted. Multiple distinct symbols require a closer crop. OCR of the human-readable digits could substitute a single character and change product identity.
- [Tesseract](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html) uses English LSTM recognition and single-block segmentation. Install with `brew install tesseract` on macOS. This avoids cloud credentials and makes the raw text inspectable. [Table layouts](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html) are a known weakness. Regular expressions require explicit units and a 100 g or 100 ml basis. Added sugars and saturated fat cannot substitute for their totals. OCR may still drop a decimal point, a column or a qualifier.
- When neither numbers nor codes are recovered on macOS, the optional Swift helper uses [Apple Vision](https://developer.apple.com/documentation/vision/recognizing-text-in-images). It requires Swift and a compatible macOS SDK. The parser groups text by vertical position. For recognized two-column headers it checks whether the second amount approximates the first multiplied by the quantity ratio, allowing one unit or 2% of the second value, whichever is larger. This heuristic permits rounding errors and can admit incorrect pairs. The backend limits each Tesseract call to 8 seconds and Swift to 10 seconds.

When the two-column header cannot be paired, an isolated 100-unit heading can anchor a second OCR crop. The parser checks the kJ and kcal figures for consistency. For macronutrients it requires the six gram rows of a conventional European layout, matching nutrient vocabulary, subset bounds and approximate energy agreement. It assumes the order fat, saturates, carbohydrate, sugars, protein, salt. Misordered rows or a different label structure can invalidate that assumption. The gram suffix sometimes resembles a 9. A correction requires an aligned gram reading in the original crop. These are development heuristics. Every field remains unverified.

## Evaluation and failure analysis

Run `python -m unittest discover -s tests -p test_vision.py` offline. On macOS 26.6.2, Tesseract 5.5.2 and Swift 6.4.2, the same generated barcode decoded correctly in four rotations across PNG, JPEG, HEIF and WebP. The synthetic single-column English image returned all four values with correct basis. These are regression checks on controlled inputs.

Run `python evaluate_vision.py` with curl and internet access to repeat a small development experiment. The script verifies hashes before scoring against manual transcriptions. A missing source or changed file invalidates the run. Image credits and direct links below belong to Open Food Facts contributors. The images are not bundled.

| Photograph | Exact values recovered with correct basis | Failure mode |
|---|---|---|
| [English can](https://images.openfoodfacts.org/images/products/544/900/000/0996/nutrition_en.1173.full.jpg) | 42 kcal and 10.6 g sugars per 100 ml | Both zero values missed |
| [Swedish can](https://images.openfoodfacts.org/images/products/500/011/263/7922/nutrition_en.42.full.jpg) | 42 kcal and 10.6 g sugars per 100 ml | Both zero values missed |
| [Bent bilingual wrapper](https://images.openfoodfacts.org/images/products/500/015/946/1122/nutrition_en.263.full.jpg) | 481 kcal, 22.5 g fat, 51.8 g sugars, 8.6 g protein per 100 g | Curvature required a second crop |
| [Jar front](https://images.openfoodfacts.org/images/products/301/762/042/2003/nutrition_en.822.full.jpg) | Correctly abstained | The source tagged a front view as a nutrition image |

Tesseract with the single-column parser alone returned zero values on those photographs. The initial Apple Vision pass recovered 3 of 12 fields. After revising row alignment and adding column extraction, the combined pipeline recovered 8 of 12 expected fields (66.7% recall). All eight emitted numeric fields matched the manual references. The negative control added no false positives. Missing values count as omissions, including zeros. The same images informed parser development, and both drink panels have identical target values. This small convenience sample cannot establish generalization. A defensible follow-up uses independently transcribed, unseen Egyptian packages across lighting, camera models, curved surfaces, Arabic and English, and reports field precision, recall and abstention separately by group. Keep label extraction advisory until that study is complete.

## Version 2 capture path

Live preview uses the barcode-only route with a second pass on an autocontrasted image with a white margin if the original returns no symbols. Nutrition mode requires deliberate capture. The parser also normalizes Arabic-Indic digits and selected English unit spellings. Recognition of Arabic nutrition tables remains unvalidated. The four-panel experiment above describes the original development run. See [version 2 measurements](pipeline.md) for barcode and retrieval tests.
