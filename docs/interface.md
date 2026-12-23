# Pantry Lens 2 · Scan and retrieval guide

## Demonstrate a known item

1. Choose **Scan a product → Start camera**. Allow access and center one EAN or UPC. A second matching frame opens the result. With no camera, choose **Upload** or **Try a sample → Barcode**. The canned tomato on the home screen is an illustration. The barcode sample is a real decoder fixture.
2. Verify the name, digits and unit. The sample gives Nutella, 3017620422003. **How much sugar in 15 g?** multiplies the per-100 g amount by 0.15. Expect 8.45 g total sugars and 80.85 kcal.
3. Choose **Less sugar**. The app keeps the original product in focus while ranking alternatives within its category and measurement basis. Select an alternative by name to change focus. Select **+ Compare** on two products, then **Compare now**. Each nutrient has its own scale. A longer bar only means a larger quantity. If the units differ the chart is withheld.
4. In **Retrieval lab**, try `peanut butter` and `peenut butter`. Compare positions by barcode across BM25, Semantic, Hybrid and Smart. The four calls run concurrently so the timings include contention. Scores have different scales. Barcodes bypass ranking.
5. **New search** clears the question and focus. Filters and comparison pins persist. **Recently viewed** keeps up to five identifiers and names in the browser tab's session storage. **Clear** removes these shortcuts. It leaves saved products intact.

## Add a missing item

1. Scan or type the printed barcode. A valid unknown code offers **Add this product**. Alternatively use **My products → Add product**. The optional live lookup sends the digits to Open Food Facts. Select **Review and save** on a usable online record to keep a local copy.
2. Enter the package name, brand and a specific category. Prefer an existing category for comparable alternatives. Add alternate spellings or an Arabic alias under **Ingredients, allergens and alternative names**.
3. Choose **Read label**. Turn the same package around. Center an upright, well-lit nutrition panel, then capture or upload a close crop. Only one product should appear. A different readable code blocks attachment. If there is no readable code on the back, you must verify the package yourself.
4. Open **Inspect original photo** and compare every suggested value against the source. A scan fills empty fields only. A conflicting basis prevents copying. For a correction, type over the old value. Use the per-100 g or per-100 ml column, kcal for energy and grams for total sugars, total fat and protein. Leave unreadable fields blank. Enter 0 only when confirmed. A serving-only panel requires manual verification and conversion before entry. Do not substitute added sugars or saturated fat.
5. Confirm the checkbox, then **Save product**. Changing a field requires fresh confirmation. The saved record opens immediately. Rescan the digits, search by full name, then try an alias. Use **My products → Edit** to correct or delete it. A saved barcode is fixed. A stale submission requires reopening the latest record.
6. If the connection drops during save, check **My products** before retrying. If the barcode is already present, use Edit. Closing an unsaved form discards it.

For an Egyptian example, scan Juhayna Rayeb 6222014352416 from the companion basket. The frozen catalog lacks it. Stop at the form unless you have its real panel. The synthetic nutrition sample is unrelated to this product.

## Capture and storage boundaries

The app requests only video when you press Start. Flip switches camera preference. Closing, leaving the page or backgrounding the tab stops the stream. If permission is declined, use the file picker or enter digits. The local service must be running. The scanner accepts still images up to 12 MiB. Try JPEG if your browser cannot preview HEIC.

The browser sends frames to the loopback server. The product database stores reviewed fields only. A selected file can remain in browser memory during review and multipart uploads can use temporary local files. Full API paths may appear in server logs. Keep the Mac and local database private.

See [the technical walkthrough](pipeline.md) for indexing, evaluation, backups and failure handling.
