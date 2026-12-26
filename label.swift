// Long-lived Apple Vision worker. One request per frame on stdin, one JSON line on stdout.
// Frame: 4-byte big-endian length, then an encoded image. EOF ends the process.
import Foundation
import Vision

func read(_ count: Int) -> Data? {
    var data = Data()
    while data.count < count {
        let part = FileHandle.standardInput.readData(ofLength: count - data.count)
        if part.isEmpty { return nil }
        data.append(part)
    }
    return data
}

// Vision uses a bottom-left origin. Emit top-left corners in reading order.
func corners(_ q: VNRectangleObservation) -> [Double] {
    [q.topLeft, q.topRight, q.bottomRight, q.bottomLeft].flatMap { [Double($0.x), 1 - Double($0.y)] }
}

func analyze(_ data: Data) throws -> [String: Any] {
    let text = VNRecognizeTextRequest()
    text.recognitionLevel = .accurate
    text.usesLanguageCorrection = false
    text.automaticallyDetectsLanguage = true
    text.minimumTextHeight = 0
    let codes = VNDetectBarcodesRequest()
    codes.symbologies = [.ean8, .ean13, .upce]
    try VNImageRequestHandler(data: data).perform([text, codes])
    var words: [[String: Any]] = []
    for (line, item) in (text.results ?? []).enumerated() {
        guard let best = item.topCandidates(1).first else { continue }
        let s = best.string
        for part in s.split(whereSeparator: { $0.isWhitespace }) {
            let box = (try? best.boundingBox(for: part.startIndex..<part.endIndex)) ?? nil
            words.append(["t": String(part), "l": line, "c": Double(best.confidence),
                          "q": corners(box ?? item)])
        }
    }
    let found = (codes.results ?? []).compactMap { c -> [String: Any]? in
        guard let v = c.payloadStringValue else { return nil }
        return ["code": v, "q": corners(c)]
    }
    return ["words": words, "codes": found]
}

while let head = read(4) {
    let size = head.reduce(0) { $0 << 8 | Int($1) }
    guard let body = read(size) else { break }
    let reply = autoreleasepool { (try? analyze(body)) ?? ["error": "unreadable"] }
    var out = try JSONSerialization.data(withJSONObject: reply)
    out.append(10)
    FileHandle.standardOutput.write(out)
}
