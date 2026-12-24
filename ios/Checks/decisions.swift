// What the scanner decides and says, without a camera or a network.
import CoreGraphics
import Foundation

/// Draws a UPC-E or EAN-13 barcode from its bars.
func drawBars(_ bits: String, module: Int, blur: Bool = false) -> CGImage {
    let c = CGContext(data: nil, width: 900, height: 600, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: 0)!
    c.setFillColor(gray: 1, alpha: 1)
    c.fill(CGRect(x: 0, y: 0, width: 900, height: 600))
    c.setFillColor(gray: 0, alpha: 1)
    for (i, b) in bits.enumerated() where b == "1" { c.fill(CGRect(x: 100 + i * module, y: 150, width: module, height: 300)) }
    return c.makeImage()!
}
private let left = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
private func flip(_ s: String) -> String { String(s.map { $0 == "0" ? "1" : "0" }) }
/// UPC-E bars for number system 0.
func upceBits(_ code: String) -> String {
    let d = code.compactMap(\.wholeNumberValue)
    let parity = ["GGGLLL", "GGLGLL", "GGLLGL", "GGLLLG", "GLGGLL", "GLLGGL", "GLLLGG", "GLGLGL", "GLGLLG", "GLLGLG"][d[7]]
    return "101" + zip(parity, d[1...6]).map { $0 == "L" ? left[$1] : String(flip(left[$1]).reversed()) }.joined() + "010101"
}

func scanFailures(_ reader: PhotoReader) async throws -> [String] {
    var failures: [String] = []
    func check(_ name: String, _ ok: Bool) { if !ok { failures.append(name) } }
    func kind(_ f: Finding) -> String { String(String(describing: f).prefix { $0 != "(" }) }

    // Short codes on small cans.
    check("UPC-E 3-digit maker", expandUPCE("04252614") == "042100005264")
    check("UPC-E wrong check digit", expandUPCE("04252615") == nil)
    check("typed EAN-8 stays EAN-8", typedCode("9638 5074") == "96385074")
    check("typed Arabic digits", typedCode("٣٠١٧٦٢٠٤٢٢٠٠٣") == "3017620422003")
    check("typed wrong digit", typedCode("3017620422004") == nil)
    let can = try reader.read(drawBars(upceBits("04252614"), module: 6))
    check("UPC-E in a photo", can.barcode == "042100005264")

    // Only an answer from the service itself means "not in the catalog".
    let code = "2999999999994"
    func online(_ status: Int, _ body: String) -> Finding { OpenFoodFacts.answer(Data(body.utf8), status: status, code) }
    func missing(_ f: Finding, listed: Bool) -> Bool { if case .missing(code, listed) = f { true } else { false } }
    func unchecked(_ f: Finding) -> Bool { if case .unchecked(code, false) = f { true } else { false } }
    check("404 with status 0", missing(online(404, #"{"code":"2999999999994","status":0,"status_verbose":"product not found"}"#), listed: false))
    check("product without a name", missing(online(200, #"{"status":1,"product":{"code":"2999999999994"}}"#), listed: true))
    check("404 page of a proxy", unchecked(online(404, "<html>Not found</html>")))
    check("Wi-Fi sign-in page", unchecked(online(200, "<html>Sign in</html>")))
    check("server error", unchecked(online(503, #"{"status":0}"#)))
    check("too many requests", unchecked(online(429, "")))
    if case .product(let p) = online(200, #"{"status":1,"product":{"product_name":"Tea"}}"#) { check("product", p.name == "Tea") } else { check("product", false) }

    // Every photo path. `find` stands for a real lookup that has no product.
    func about(_ r: PhotoResult?, label: Bool = false, glimpsed: Bool = false, hits: [Product] = [], found: Finding? = nil) async -> Finding {
        await .about(r, labelOnly: label, glimpsed: glimpsed, find: { found ?? .missing(code: $0, listed: false) }, search: { _ in hits })
    }
    var read = PhotoResult()
    read.barcode = code
    var front = PhotoResult()
    front.headline = "GOLDEN OATS"
    var facts = PhotoResult()
    facts.reading.facts = [.kcal: 100]
    var unclear = front
    unclear.unclear = true
    var two = PhotoResult()
    two.several = true
    for (name, answer, expected) in [
        ("photo with an unknown barcode", await about(read), "missing"),
        ("photo with an unknown barcode, offline", await about(read, found: .unchecked(code: code, offline: true)), "unchecked"),
        ("photo with two barcodes", await about(two), "several"),
        ("photo of a label", await about(facts), "label"),
        ("label scanner without values", await about(read, label: true), "noValues"),
        ("pack front with a match", await about(front, hits: [Product(name: "Golden Oats")]), "matches"),
        ("pack front without a match", await about(front), "unmatched"),
        ("blurred barcode", await about(unclear), "unclear"),
        ("empty photo after a live barcode", await about(PhotoResult(), glimpsed: true), "unclear"),
        ("empty photo", await about(PhotoResult()), "nothing"),
        ("reader failure", await about(nil), "failed"),
    ] { check("\(name): \(kind(answer))", kind(answer) == expected) }

    // The words themselves.
    let gone = Finding.missing(code: code, listed: false).notice, off = Finding.unchecked(code: code, offline: true).notice
    check("missing names the catalog and the barcode", gone.title.contains("not in the catalog") && gone.detail.contains(code))
    check("offline does not claim that the product is missing", off.detail.contains("offline") && off.detail.contains(code) && !off.title.contains("not in the catalog"))
    for f in [Finding.missing(code: code, listed: false), .missing(code: code, listed: true), .unchecked(code: code, offline: true), .unchecked(code: code, offline: false)] {
        check("a read barcode is never called not found: \(kind(f))", !(f.notice.title + f.notice.detail).lowercased().contains("no barcode") && f.code == code)
    }

    // Live agreement.
    typealias Seen = Tracker.Seen
    func frames(_ list: [[Seen]], step: Double = 1.0 / 30) -> (locked: String?, frame: Int, view: Tracker.View) {
        var t = Tracker()
        for (i, seen) in list.enumerated() {
            if let c = t.see(seen, at: Double(i) * step) { return (c, i + 1, t.view) }
        }
        return (nil, list.count, t.view)
    }
    let a = Seen(code: code, clear: true), b = Seen(code: "3017620422003", clear: true), thin = Seen(code: code, clear: false), bad = Seen(code: nil, clear: false)
    check("four frames agree", frames(Array(repeating: [a], count: 9)).frame == 4)
    check("thin bars need eight", frames(Array(repeating: [thin], count: 9)).frame == 8)
    check("a misread restarts the count", frames([[a], [a], [a], [b], [a], [a], [a]]).locked == nil)
    check("failed check digits never lock", frames(Array(repeating: [bad], count: 20)).locked == nil)
    check("two products never lock", frames(Array(repeating: [a, b], count: 20)) == (nil, 20, .several))
    check("one frame without the second product does not lock", frames((0..<20).map { $0 % 4 == 0 ? [a, b] : [a] }).locked == nil)
    check("locks after the second product leaves", frames([[a, b]] + Array(repeating: [a], count: 12)).locked == code)
    check("slow frames do not add up", frames(Array(repeating: [a], count: 9), step: 0.5).locked == nil)
    var lost = Tracker()
    _ = lost.see([a], at: 0)
    check("a short gap keeps the brackets", !lost.expire(at: 0.2) && lost.view == .one(code))
    check("a lost barcode releases them", lost.expire(at: 0.5) && lost.view == .none && lost.glimpsed(at: 0.5) && !lost.glimpsed(at: 2))

    // Zoom: the frame ends up inside the picture, larger, and no edge shows.
    let size = CGSize(width: 366, height: 560)
    for (x, y, w, h) in [(180.0, 280.0, 90.0, 6.0), (10, 20, 60, 30), (300, 500, 60, 30), (150, 200, 8, 120), (20, 100, 330, 90)] {
        let f = Zoom.frame(around: CGRect(x: x, y: y, width: w, height: h), in: size), z = Zoom.on(f, in: size), r = z.apply(f)
        let whole = z.apply(CGRect(origin: .zero, size: size))
        let covers = whole.minX <= 0.01 && whole.minY <= 0.01 && whole.maxX >= size.width - 0.01 && whole.maxY >= size.height - 0.01
        check("zoom on \(x),\(y)", covers && z.scale >= 1 && z.scale <= 3 && CGRect(origin: .zero, size: size).insetBy(dx: -0.01, dy: -0.01).contains(r))
    }
    return failures
}
