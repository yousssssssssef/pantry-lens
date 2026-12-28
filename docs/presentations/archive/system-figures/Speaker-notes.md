# Pantry Lens | Figure notes

These diagrams describe the standalone prototype. No Remi hardware or cloud language model is required.

## 1. Runtime architecture

“I can upload a photo or type a question. My browser sends the request to a local service. For a photo, that service reads the label and sends back what it found. If it found a barcode, the browser makes a second request for the matching product. Only an explicit live lookup sends a missing code to Open Food Facts.”

Point to each arrow and name the data that crosses it. The functions live in app.py, vision.py and online.py. The local processing blocks are logical parts of one application.

## 2. Preparing the catalog

“Imagine recording every item in a shop. We received 801 rows. After checking the values, 496 remained. Removing repeated product codes left 479 products. We organize that same collection three ways so we can look up a number, search for words or compare meanings.”

The inverted index links each word to records where it occurs. A dense embedding is a numerical description of a record. See catalog.py, retrieval.py and docs/data.md.

## 3. Hybrid retrieval

“When I search for ‘yellow condiment for hot dogs’, the word ‘hot’ also occurs in a snack name. Word search ranks that snack first. Meaning-based search places mustard first. We combine both lists by giving products more points for appearing near the top. Mustard wins.”

This example was run against all 479 products. A separate 60-product experiment in the report has different candidates and a different result. BM25 measures lexical relevance. MiniLM produces vectors for cosine similarity. Reciprocal rank fusion adds contributions from rank positions. These scores are not probabilities. See retrieval.py.

## 4. Label processing

“Reading a barcode tells us which package to look up. Reading printed text tells us what the camera thinks the label says. The camera can misread a number, so we show those readings separately. If the picture shows two codes, we ask for a closer crop.”

OCR means optical character recognition. A missing reading stays unknown, even when the actual number is zero. See vision.py and docs/vision.md.

## 5. Conversation and calculation

“The browser remembers which jar I selected. When I ask about 15 grams, it sends the jar’s ID again. The server looks up the sugar per 100 grams and multiplies by 15 divided by 100. The screen shows 8.45 grams of total sugars.”

The example uses Open Food Facts record 3017620422003. The calculator is a function within dialogue.py. This diagram shows logical calls, with time moving down the page. See static/app.js and dialogue.py.

## 6. Query routing

“The same search box accepts different requests. A barcode needs an exact match. A food description needs a ranked list. A follow-up needs the current product. The system checks these cases in order.”

The follow-up rules support portions, ingredients and comparisons. For ‘less sugar’, the system checks the category and measurement basis, drops missing or equal and higher sugar values, applies any active filters and sorts the remaining candidates by sugar. It makes no claim about overall health. See dialogue.py.
