import CoreGraphics
import Foundation

// The scanner's decisions, kept apart from the camera and the screen so that ios/Checks can test them.

// MARK: Barcodes

/// The full 12 digits of a short UPC-E code, or nil if its check digit is wrong. Small cans carry these.
func expandUPCE(_ code: String) -> String? {
    let d = Array(code)
    guard d.count == 8, d.allSatisfy({ ("0"..."9").contains($0) }), d[0] == "0" || d[0] == "1" else { return nil }
    let body: String = switch d[6] {
    case "0", "1", "2": String(d[1...2]) + String(d[6]) + "0000" + String(d[3...5])
    case "3": String(d[1...3]) + "00000" + String(d[4...5])
    case "4": String(d[1...4]) + "00000" + String(d[5])
    default: String(d[1...5]) + "0000" + String(d[6])
    }
    let full = String(d[0]) + body + String(d[7])
    return validCode(full) ? full : nil
}

/// A code as a decoder reported it, with its check digit verified.
func checkedCode(_ payload: String?, short: Bool) -> String? {
    guard let payload else { return nil }
    if short, payload.count == 8 { return expandUPCE(payload) }
    return validCode(payload) ? payload : nil
}

/// Digits that a person typed. Eight digits can be EAN-8 or UPC-E.
func typedCode(_ text: String) -> String? {
    let digits = western(text).filter(\.isNumber)
    return validCode(digits) ? digits : expandUPCE(digits)
}

// MARK: Live barcodes

/// Decides which barcode the live camera sees and when enough frames agree on it.
struct Tracker {
    struct Seen: Equatable {
        /// Nil when bars were found but the number failed its check.
        var code: String?
        /// Wide enough that a misread is unlikely.
        var clear: Bool
    }
    enum View: Equatable { case none, one(String), several }
    private(set) var view = View.none
    private var count = 0, last = -Double.infinity, bars = -Double.infinity
    /// How long the frame stays on a barcode that is briefly unreadable.
    static let patience = 0.4

    /// Returns a code once 4 frames agree, or 8 if its bars are very thin.
    mutating func see(_ seen: [Seen], at time: Double) -> String? {
        if !seen.isEmpty { bars = time }
        let codes = Set(seen.compactMap(\.code))
        guard let code = codes.first else { expire(at: time); return nil }
        if time - last > Self.patience { (view, count) = (.none, 0) }
        last = time
        // Choosing between two products would be arbitrary.
        guard codes.count == 1 else { (view, count) = (.several, 0); return nil }
        // After two codes, one frame without the second does not mean that it is gone.
        if view == .several { count += 1; if count < 4 { return nil }; count = 0 }
        count = view == .one(code) ? count + 1 : 1
        view = .one(code)
        return count >= (seen.contains { $0.clear } ? 4 : 8) ? code : nil
    }

    /// Bars were in view a moment ago, readable or not.
    func glimpsed(at time: Double) -> Bool { time - bars < 1 }

    /// Forget a barcode that left the picture. Returns whether anything changed.
    @discardableResult
    mutating func expire(at time: Double) -> Bool {
        guard view != .none, time - last > Self.patience else { return false }
        (view, count) = (.none, 0)
        return true
    }
}

// MARK: Viewfinder

/// How the picture is enlarged: scaled from the top left, then moved.
struct Zoom: Equatable {
    var scale = 1.0, x = 0.0, y = 0.0

    /// The bracket frame around a barcode. Scanners report 1D codes as thin strips, so the short side is widened.
    static func frame(around box: CGRect, in size: CGSize) -> CGRect {
        let long = max(box.width, box.height)
        let w = max(box.width, long * 0.5) + 28, h = max(box.height, long * 0.5) + 28
        return CGRect(x: box.midX - w / 2, y: box.midY - h / 2, width: w, height: h)
            .intersection(CGRect(origin: .zero, size: size).insetBy(dx: 4, dy: 4))
    }

    /// Brings `frame` towards the middle without showing the edge of the picture.
    static func on(_ frame: CGRect, in size: CGSize) -> Zoom {
        guard frame.width > 1, frame.height > 1, size.width > 0, size.height > 0 else { return Zoom() }
        let s = min(3, max(1, min(size.width * 0.8 / frame.width, size.height * 0.6 / frame.height)))
        let x = min(0, max(size.width * (1 - s), size.width / 2 - frame.midX * s))
        let y = min(0, max(size.height * (1 - s), size.height / 2 - frame.midY * s))
        return Zoom(scale: s, x: x, y: y)
    }

    func apply(_ r: CGRect) -> CGRect {
        CGRect(x: r.minX * scale + x, y: r.minY * scale + y, width: r.width * scale, height: r.height * scale)
    }
}

// MARK: Answers

/// What one scan led to.
enum Finding {
    case product(Product)
    case label(PhotoResult)
    case matches(String, [Product])
    /// Read correctly, and no source has it. `listed`: Open Food Facts has the code but no name.
    case missing(code: String, listed: Bool)
    /// Read correctly, but Open Food Facts could not be asked, so nobody knows.
    case unchecked(code: String, offline: Bool)
    /// Words were read from the pack, but no product fits them.
    case unmatched(String)
    case several, unclear, nothing, noValues, failed, noPhoto

    /// The barcode that was read, for adding the product.
    var code: String? {
        switch self {
        case .missing(let code, _), .unchecked(let code, _): code
        default: nil
        }
    }

    /// What the person is told. Products and labels open their own screens.
    var notice: (title: String, detail: String) {
        switch self {
        case .product(let p): (p.name, "")
        case .label: ("Nutrition label found", "")
        case .matches(let text, _): ("Closest matches", "No barcode was read. These products fit the words “\(text)”.")
        case .missing(let code, false):
            ("This product is not in the catalog", "Neither the offline catalog nor Open Food Facts has barcode \(code).")
        case .missing(let code, true):
            ("This product has no details yet", "Open Food Facts lists barcode \(code) without a name.")
        case .unchecked(let code, let offline):
            ("Not in the offline catalog", (offline ? "This phone is offline" : "Open Food Facts did not answer")
                + ", so barcode \(code) was not checked online. The product may be listed there.")
        case .unmatched(let text): ("No product matches this pack", "The words “\(text)” were read, but no barcode. Scan the barcode for a sure answer.")
        case .several: ("Several barcodes are visible", "Show only one product.")
        case .unclear: ("The barcode could not be read", "A barcode is visible, but it is too small or blurred. Move closer and hold still.")
        case .nothing: ("No barcode found", "The photo shows no readable barcode, nutrition label or product name. Move closer and add light.")
        case .noValues: ("No nutrition values found", "Fill the frame with the table and add light.")
        case .failed: ("This photo could not be read", "The reader on this phone failed. Try again, or type the barcode.")
        case .noPhoto: ("This photo could not be opened", "Try again, or choose another photo.")
        }
    }

    /// The answer to a photo. `glimpsed`: the live camera saw a barcode just before the photo.
    static func about(
        _ photo: PhotoResult?, labelOnly: Bool, glimpsed: Bool,
        find: (String) async -> Finding, search: (String) async -> [Product]
    ) async -> Finding {
        guard let r = photo else { return .failed }
        if labelOnly { return r.reading.facts.isEmpty ? .noValues : .label(r) }
        if r.several { return .several }
        if let code = r.barcode { return await find(code) }
        if !r.reading.facts.isEmpty { return .label(r) }
        if r.unclear || glimpsed { return .unclear }
        if r.headline.isEmpty { return .nothing }
        let found = await search(r.headline)
        return found.isEmpty ? .unmatched(r.headline) : .matches(r.headline, Array(found.prefix(6)))
    }
}
