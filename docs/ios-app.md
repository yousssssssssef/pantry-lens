# Nutri for iPhone

A native app in `ios/` that scans and searches without the Mac. Adding products for everyone needs the Mac. It reads barcodes and labels on the phone with Apple Vision and uses a local product catalog. The December 2026 build contained 511,541 products. It needs iOS 17 or later and Xcode with [XcodeGen](https://github.com/yonaskolb/XcodeGen).

<img src="launch/App%20screens/native.png" alt="Nutri in the iPhone simulator" width="240">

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
- Corrections, products saved only for you, recent products and warning terms stay on the phone.
- A missing product can be added with photos, for everyone who uses your Nutri server.

Comparison, questions, the experiment page and the owner's view of all data exist only in the Mac app. Products saved only for you are not shared between the two apps. [Products added for everyone](community.md) are.

## Add a product for everyone

1. Connect once: on the Mac, open `Start Nutri for Phones.command`, choose **Phones**, then **Connect** beside a name. In the app, open Settings, choose **Connect to your Mac** and scan the code. The code pins the Mac’s certificate. There is no manual certificate installation in the native app. See [phone troubleshooting](phone-access.md#troubleshooting).
2. Scan the barcode. If it is missing, choose **Add this product**.
3. Choose the country where you bought it, then photograph the front and the nutrition facts. A photo of the ingredients is optional.
4. Choose **Read the photos**. The Mac reads them in about 15 seconds.
5. Compare the form with the package, then choose **Add for everyone**.

In a shop, choose **Finish later**. The photos wait on the phone under **My products** until you are on the same Wi-Fi as the Mac.

The phone keeps a copy of all shared products, so they open without the Mac. The copy is renewed when the app opens. If a product has entries from several countries, yours opens first.

## Accuracy

`.venv/bin/python ios/Checks/run.py` compares the Swift code with the Python app. The text rules agree on 5,184 of 5,184 texts and the label parser on 140 of 140 photos.

On the 140 development photos the Swift reader finds values with precision 0.82 and recall 0.65. That is slightly below the Mac's reader (F1 0.72 against 0.73). These photos were also used to develop the parser, so expect lower results on new labels. Compare every value with the package.

## Privacy

Scanned photos stay on the phone. Photos of a product you add for everyone go to your Mac over an encrypted connection, and everyone who uses your Nutri server can see them. Disconnecting removes the shared products from the phone. Open Food Facts receives barcodes that are missing offline and the addresses of the product pictures you view, which contain the barcode.
