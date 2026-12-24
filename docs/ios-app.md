# iPhone app

A native app in `ios/` that works without the Mac. It reads barcodes and labels on the phone with Apple Vision and carries 511,541 products offline. It needs iOS 17 or later and Xcode with [XcodeGen](https://github.com/yonaskolb/XcodeGen).

## Install

1. Build the full catalog on the Mac as the README describes, then export the phone's part of it:

   ```bash
   .venv/bin/python build_mobile.py
   ```

2. Create `ios/Local.xcconfig`, which Git ignores, with your own team and a unique identifier:

   ```
   DEVELOPMENT_TEAM = ABCDE12345
   PRODUCT_BUNDLE_IDENTIFIER = com.example.pantrylens
   ```

3. Run `xcodegen` in `ios/`, open `PantryLens.xcodeproj`, choose your iPhone and press Run.
4. The first time, the iPhone refuses to open the app. On the phone, open Settings › General › VPN & Device Management, choose your Apple Account and tap Trust.

With a free Apple Account the app stops opening after 7 days. Press Run again to renew it. Saved products stay on the phone unless the app is deleted. A paid developer account extends this to a year.

## What it does

- The camera reads a barcode after four agreeing frames, takes a photo and shows it while the scanner beam passes. The product then opens.
- A photo of a nutrition label opens a review form with a box around each value that was read. Nothing is saved before you confirm it.
- Search accepts names and barcodes, including Arabic digits.
- Barcodes missing from the offline catalog are looked up at Open Food Facts.
- Corrections, saved products, recent products and warning terms stay on the phone.

Comparison, questions and the experiment page exist only in the Mac app. The two apps do not share saved products.

## Accuracy

`.venv/bin/python ios/Checks/run.py` compares the Swift code with the Python app. The text rules agree on 5,184 of 5,184 texts and the label parser on 140 of 140 photos.

On the 140 development photos the Swift reader finds values with precision 0.82 and recall 0.65. That is slightly below the Mac's reader (F1 0.72 against 0.73). These photos were also used to develop the parser, so expect lower results on new labels. Compare every value with the package.

## Privacy

Photos stay on the phone. Open Food Facts receives barcodes that are missing offline and the addresses of the product pictures you view, which contain the barcode.
