import CoreGraphics
import Foundation
import ImageIO
import Vision

struct PhotoResult {
    var barcode: String?
    var several = false
    /// Bars were visible but too small or damaged to trust.
    var unclear = false
    var reading = Reading()
    var headline = ""
    var regions: [Region] = []
}

/// Reads one photo on the device. Nothing is uploaded.
struct PhotoReader {
    let parser: NutritionParser

    /// Decode upright and at most 2600 pixels wide or high.
    static func image(_ data: Data, size: Int = 2600) -> CGImage? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        return CGImageSourceCreateThumbnailAtIndex(source, 0, [
            kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: size,
        ] as CFDictionary)
    }

    /// Bars under 1.6 pixels can be misread as another code whose check digit also fits.
    static func readable(_ code: String, width: Double, short: Bool = false) -> Bool {
        width / (short ? 51 : code.count == 8 ? 67 : 95) >= 1.6
    }

    func read(_ image: CGImage, labelOnly: Bool = false) throws -> PhotoResult {
        let size = (Double(image.width), Double(image.height))
        let handler = VNImageRequestHandler(cgImage: image)
        var result = PhotoResult()
        let codes = VNDetectBarcodesRequest()
        codes.symbologies = [.ean8, .ean13, .upce]
        Self.prepare(codes)
        try handler.perform([codes])
        var found: [String: Region] = [:]
        for c in codes.results ?? [] {
            let short = c.symbology == .upce
            guard let code = checkedCode(c.payloadStringValue, short: short) else { result.unclear = true; continue }
            let q = Self.corners(c)
            let width = hypot((q[2] - q[0]) * size.0, (q[3] - q[1]) * size.1)
            if Self.readable(code, width: width, short: short) {
                let xs = [q[0], q[2], q[4], q[6]], ys = [q[1], q[3], q[5], q[7]]
                found[code] = Region(key: "barcode", box: [xs.min()!, ys.min()!, xs.max()!, ys.max()!])
            } else {
                result.unclear = true
            }
        }
        result.several = found.count > 1
        if let one = found.first, found.count == 1 {
            result.barcode = one.key
            result.regions = [one.value]
        }
        // A barcode answers at once, unless the caller asked for the label.
        if !found.isEmpty && !labelOnly { return result }

        let text = VNRecognizeTextRequest()
        text.recognitionLevel = .accurate
        text.usesLanguageCorrection = false
        text.automaticallyDetectsLanguage = true
        Self.prepare(text)
        try handler.perform([text])
        var words: [Glyphs] = []
        for item in text.results ?? [] {
            guard let best = item.topCandidates(1).first else { continue }
            for part in best.string.split(whereSeparator: \.isWhitespace) {
                let box = (try? best.boundingBox(for: part.startIndex..<part.endIndex)) ?? nil
                words.append(Glyphs(t: String(part), c: Double(best.confidence), q: Self.corners(box ?? item)))
            }
        }
        result.reading = parser.parse(words, width: size.0, height: size.1)
        result.regions += result.reading.regions
        if result.reading.facts.isEmpty { result.headline = Self.headline(words) }
        return result
    }

    /// The simulator has no neural engine, so its requests must ask for the CPU.
    private static func prepare(_ request: VNRequest) {
        #if targetEnvironment(simulator)
        if let codes = request as? VNDetectBarcodesRequest { codes.revision = VNDetectBarcodesRequestRevision1 }
        for (stage, devices) in (try? request.supportedComputeStageDevices) ?? [:] {
            if let cpu = devices.first(where: { if case .cpu = $0 { true } else { false } }) {
                request.setComputeDevice(cpu, for: stage)
            }
        }
        #endif
    }

    private static func corners(_ q: VNRectangleObservation) -> [Double] {
        // Vision measures from the bottom left.
        [q.topLeft, q.topRight, q.bottomRight, q.bottomLeft].flatMap { [Double($0.x), 1 - Double($0.y)] }
    }

    /// The largest printed words, which on a pack front are the brand and name.
    static func headline(_ words: [Glyphs], limit: Int = 8) -> String {
        let edge = CharacterSet(charactersIn: ".,:;!?*®™()")
        let sized = words.compactMap { w -> (Double, String)? in
            let t = w.t.trimmingCharacters(in: edge)
            guard t.count >= 2, w.c >= 0.3, t.contains(where: \.isLetter) else { return nil }
            return (abs(w.q[7] - w.q[1]) + abs(w.q[6] - w.q[0]), t)
        }
        guard let top = sized.map(\.0).max() else { return "" }
        var kept: [String] = []
        for (s, t) in sized where s >= 0.35 * top && !kept.contains(t) { kept.append(t) }
        return kept.prefix(limit).joined(separator: " ")
    }
}
