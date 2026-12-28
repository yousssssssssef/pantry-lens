# Products added by people

When a barcode is missing, anyone who uses this Nutri server can add the product with photos. It then appears for everyone.

## Add a product

1. Scan or type the barcode. If it is missing, choose **Add it with photos**.
2. Choose the country where you bought it. The app remembers it.
3. Take a photo of the front and one of the nutrition facts. If the ingredients cannot be read there, the app asks for that side too.
4. Compare the filled-in form with the package. Values to check first are highlighted. Then choose **Add for everyone**.

The [iPhone app](ios-app.md) has the same steps and can keep photos until you are home.

Your own entries are listed under **My products**, where you can edit or delete them. **Save it only for me** keeps a product private, as before.

## How photos are read

Two readers work on this computer. The label parser measures the printed table, and a vision model reads all photos through [Ollama](https://ollama.com). The model copies what is printed, and code converts servings, kilojoules and sodium. Values on which both agree count as sure.

```bash
ollama pull qwen3.5:9b
```

An ingredient list that the text reader cannot confirm is left out, because the model sometimes writes a plausible list that is not in the photo. The app then asks for a photo of that side.

Without Ollama only the nutrition table is read and the rest is typed by hand. `PANTRY_VISION_MODEL` selects another model and `PANTRY_VISION_URL` another Ollama server. Photos are sent to that server.

Measured with `evaluate_packs.py 38 48` on 10 Egyptian packs that were not used during development, against their public records:

| | Result |
| --- | --- |
| Values marked sure that match | 20 of 21 |
| Values highlighted for checking that match | 25 of 37 |
| Share of all recorded values filled in correctly | 59% |
| Median time per pack | 15.6 s (slowest 71 s) |

The one "sure" mismatch is an error in the public record: the package prints 0.890 g of sodium, which is 2.23 g of salt. Two of the ten packs gave no nutrition values, and those are typed by hand. This is a small test, so always compare the form with the package.

## Countries

An entry belongs to one barcode in one country, because recipes differ between countries. Your own country's entry opens first, with links to the others. Under **Filters**, "Sold in" applies to the public catalog and to added products. It combines with category, brand, Nutri-Score, nutrients and excluded ingredients.

The first start after building the catalog writes `local/catalog-countries.sqlite3`. This takes about 20 seconds in the background.

## The owner's view

**All data** opens `/admin`. Only the owner can open it, on the Mac or on the owner's own connected phone.

- Counts per country for added products and for the public catalog.
- Every entry, filtered by country, status, problem, person, category and text, with photos beside the values.
- Approve, edit, hide or delete an entry. The history keeps earlier versions.
- Export as CSV or JSON for one country or for all.
- **Keep new entries private until I approve them.** This is off at first, so new entries appear at once with a "not checked yet" notice.

Other people see the country of an entry but not who added it.

## Limits

- The database is in `local/community` on this Mac. People reach it through [phone access](phone-access.md), on the same Wi-Fi only. A public service needs a hosted server, accounts and abuse protection.
- One pack is read at a time. Each person can add 100 entries per day.
- An entry for a barcode that is already in the public catalog is refused.
- Back up `local/community` with the rest of `local/`.
