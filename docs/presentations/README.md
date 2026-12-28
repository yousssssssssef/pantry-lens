# Nutri · Pass the carton

[![The same carton seen by a parent, someone counting carbohydrates and someone checking allergens](three-questions.jpg)](pass-the-carton.pdf)

**24 slides · about 15 minutes including audience participation.** Pass a mango carton along the front row. Ask three people what they want to know. Then borrow a wrapper and test the answer against the pack.

| Format | How to use it |
|---|---|
| [Interactive keynote](live/Nutri.html) | Download the raw HTML file and open it in Chrome. The slides, notes and nine rehearsal captures work offline. |
| [Live Mac presentation](live/Launch%20Nutri.command) | Run the launcher from a complete checkout to use the real catalog, scanner and a temporary library. |
| [PowerPoint](pass-the-carton.pptx) | Fixed slide artwork with editable speaker notes and cues for presenting without the app. |
| [Slide PDF](pass-the-carton.pdf) | Project or print the slides without presenter notes. |
| [Rehearsal guide](speaker-notes.pdf) | Print page 2 for three barcode strips. Page 3 has the live controls. Pages 4–11 contain the script. Pages 12–14 cover panel questions, timing and sources. |

GitHub previews files as source or downloads. Open the HTML on your computer to run it.

## Before the talk

1. Follow the [Mac setup](../../README.md#start-on-macos) and build the full catalog. The 479-product sample is too small for the live searches.
2. For the photo-assisted draft, start Ollama with the [local vision model](../community.md#how-photos-are-read) installed. Without it, check the parsed table and enter missing fields from the sample by hand.
3. Double-click **Launch Nutri.command** in this folder’s `live` directory. Keep Terminal open. Allow camera access in Chrome. The launcher binds to a random loopback port and opens the show. It can run alongside the regular phone server.
4. Use **P** to open the script, timer and next slide on a separate display. Keep notes on the laptop and press **F** in the projector window. With mirrored displays, use the paper script instead.
5. Press **D** at the five cues below. Finish or close open dialogs, then choose **Return to show**. Press **V** on a demo slide for saved rehearsal images. Arrows step through the images and **V** closes them. **G** opens the slide picker and **?** shows other controls.
6. After practice, press Control-C in the launcher's Terminal and start it again. Refreshing the page keeps the added record until the demo process stops.

## The live sequence

| Slide | Action | Check |
|---|---|---|
| 8 | Ask for a wrapper and a question. Use **Scan a product**. For a known example, use **Scan 01** and ask `How much sugar in 55 g?` followed by `less sugar`. | The TODO record gives 34 g per 100 g. The calculation gives 18.7 g and the archived label rounds to 19 g. Compare products on the same basis. |
| 12 | **D** runs `faragello magno` in Retrieval lab. Read the first results in the outer columns. | In the December 2026 snapshot, the keyword baseline returned guava and Smart returned the mango carton. Later catalogs may rank differently. |
| 16 | Give the volunteer strip **11**. Scan it and keep the strip. | The fictional code `9799999999914` should have no record in a fresh demo library. |
| 17 | Choose **Add it with photos** and **Use sample 12 · Egypt**, then **Read the photos**. Verify the form before choosing **Add for everyone**. | The single fictional label serves both photo slots. Check Sample oat spread, per 100 g, 392 kcal, 12.5 g fat, 4.2 g total sugars and 11 g protein. Leave missing fields blank. |
| 19 | Rescan the unchanged strip. | The checked record is now searchable on this temporary server. Nothing was submitted to Open Food Facts. |

Additional product thumbnails depend on Open Food Facts and can be missing even when the nutrition record loads. Read the product name and values aloud if the photo is unavailable.

If a volunteer's barcode decodes but has no match, acknowledge the gap. Use the fictional code for the save instead of storing someone’s real wrapper. If a live step fails, identify the saved walkthrough as a rehearsal.

## The evidence behind the story

- The [Faragello](https://world.openfoodfacts.org/product/6223000038512) front shows 200 ml. The archived panel lists 28.8 g each of total carbohydrate and total sugars per 240 ml. Scaling to 200 ml yields 24 g each **if the recipe matches**. Missing allergen tags leave the status unknown.
- The typo illustration is separate from the [300-query benchmark](../results-scale.json). On generated one-typo queries, the correct first result rose from 164 to 263. Removing the last word gave an inconclusive difference.
- The [label-parser evaluation](../results-labels.json) compared values against public records on 186 unseen photos. No photo in that set was tagged Arabic. The [Egyptian shelf study](../field-study.md) remains a proposal.

## Archive and credits

- [Original Nutri slides](archive/original-nutri.pdf) and [technical talk](archive/technical-talk.md) with [six prototype diagrams](archive/system-figures/Pantry%20Lens%20-%20System%20Figures.pdf). The prototype used 479 records. Use the [thesis](../Pantry%20Lens%20-%20Thesis.pdf) for the full-catalog experiments.
- [Practice sheets and photographs](samples/) include generated EAN images, a fictional label and Open Food Facts contributor photos of [TODO](https://world.openfoodfacts.org/product/6223000492161), [Faragello](https://world.openfoodfacts.org/product/6223000038512), [Jaguar](https://world.openfoodfacts.org/product/6222035204398) and [Pepsi](https://world.openfoodfacts.org/product/6223001360766). Photo crops and the adapted carton retain [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). See [film credits](../launch/README.md) for comparison images.
- [Product films, screenshots and the interactive Sprout prototype](../launch/README.md)
