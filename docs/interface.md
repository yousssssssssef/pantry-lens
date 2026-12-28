# Using Nutri

## Scan a product

1. Choose **Scan a product**. The camera starts. Hold a barcode in the frame, or take a photo of a label or the front of the pack. **Upload photo** works the same way.
2. The photo stays while a beam passes over it. The parts that were read light up, then the result opens.
3. A barcode opens the product. A label shows its values beside your photo. A pack front lists products with a matching name: pick yours, or scan the barcode for an exact match.

[![The Nutri web interface with the Sprout scanner](launch/App%20screens/home1280.png)](launch/README.md)

If the app says the barcode is too small, move closer. It does not guess, because a small barcode can be misread as another product.

## Read the product page

- Values are per 100 g or 100 ml, with a second column for the portion you set with the slider.
- **low**, **medium** and **high** follow the United Kingdom front-of-pack limits.
- A yellow note means that the record contradicts itself or that the source reports a problem.
- Allergens marked "found by reading the ingredient text" were not declared by the source. "None recorded" does not mean free of allergens.
- **Correct this record** saves your own version. It replaces the public one on this computer.

## Ask and compare

Type a question while a product is open: "how much salt in 30 g", "contains nuts", "less sugar". Choose **Compare** on two products to see them side by side. The Back button returns to the previous view.

## Add a missing product

1. Scan or type the barcode.
2. Choose **Add it with photos** to fill in the product from photos and share it with everyone who uses this Nutri server. See [products added by people](community.md).
3. Or choose **Look up online** to ask Open Food Facts, or **Save it only for me** to type it or read the label for yourself alone.
4. Compare every value with the package. Leave unreadable fields empty. Enter 0 only if the package says 0. Then confirm the check box and save.

## Warning words

Open **Filters** and fill in **Warn me about**, for example "milk, nuts, e621". Every product page then tells you whether the recorded text names them.

## Retrieval lab

**Retrieval lab** runs one search with four ranking methods next to each other. Their scores use different scales. Compare the order of products within each column.

With the full catalog, open the lab, clear filters and type `faragello magno`. In the presentation snapshot, BM25 put guava first and Smart recovered Mango Premium Drink. The [presentation guide](presentations/README.md) explains the difference between this example and the controlled evaluation.
