import Foundation

/// The same normalization as textnorm.py, so index terms and queries agree.
func normalize(_ text: String) -> String {
    var words: [String] = [], word = String.UnicodeScalarView()
    for var c in fold(text).unicodeScalars {
        if c == "ة" { c = "ه" } else if c == "ى" { c = "ي" }
        switch c.properties.generalCategory {
        case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter,
             .decimalNumber, .letterNumber, .otherNumber:
            word.append(c)
        default:
            if c.properties.canonicalCombiningClass == .notReordered, !word.isEmpty {
                words.append(String(word))
                word = .init()
            }
        }
    }
    if !word.isEmpty { words.append(String(word)) }
    return words.joined(separator: " ")
}

/// Case folding and compatibility decomposition without combining marks.
func fold(_ text: String) -> String {
    let lower = text.lowercased().replacingOccurrences(of: "ß", with: "ss")
        .replacingOccurrences(of: "ς", with: "σ")
    var out = String.UnicodeScalarView()
    for c in lower.decomposedStringWithCompatibilityMapping.unicodeScalars
    where c.properties.canonicalCombiningClass == .notReordered { out.append(c) }
    return String(out)
}

/// A regular expression over UTF-16 offsets.
struct Pattern {
    let regex: NSRegularExpression
    init(_ source: String, ignoreCase: Bool = false) {
        // Patterns ship with the app and are covered by the checks, so a failure is a build error.
        regex = try! NSRegularExpression(pattern: source, options: ignoreCase ? .caseInsensitive : [])
    }
    func all(_ text: String) -> [NSTextCheckingResult] {
        regex.matches(in: text, range: NSRange(location: 0, length: text.utf16.count))
    }
    func first(_ text: String) -> NSTextCheckingResult? {
        regex.firstMatch(in: text, range: NSRange(location: 0, length: text.utf16.count))
    }
    func matches(_ text: String) -> Bool { first(text) != nil }
    func replace(_ text: String, _ make: (NSTextCheckingResult) -> String) -> String {
        var out = text as NSString
        for m in all(text).reversed() {
            out = out.replacingCharacters(in: m.range, with: make(m)) as NSString
        }
        return out as String
    }
}

extension String {
    func part(_ range: NSRange) -> String? {
        range.location == NSNotFound ? nil : (self as NSString).substring(with: range)
    }
}

/// Retail barcode with a correct check digit.
func validCode(_ code: String) -> Bool {
    let digits = code.utf8.map { Int($0) - 48 }
    guard [8, 12, 13, 14].contains(digits.count), digits.allSatisfy({ 0...9 ~= $0 }),
          digits.contains(where: { $0 > 0 }) else { return false }
    return digits.reversed().enumerated().reduce(0) { $0 + $1.element * ($1.offset % 2 == 0 ? 1 : 3) } % 10 == 0
}

/// Similarity from 0 to 1 based on the longest common subsequence, as in rapidfuzz.
func ratio(_ a: [UInt16], _ b: [UInt16]) -> Double {
    if a.isEmpty && b.isEmpty { return 1 }
    if a.isEmpty || b.isEmpty { return 0 }
    var row = [Int](repeating: 0, count: b.count + 1)
    for x in a {
        var corner = 0
        for j in 0..<b.count {
            let above = row[j + 1]
            row[j + 1] = x == b[j] ? corner + 1 : max(above, row[j])
            corner = above
        }
    }
    return 2 * Double(row[b.count]) / Double(a.count + b.count)
}
func ratio(_ a: String, _ b: String) -> Double { ratio(Array(a.utf16), Array(b.utf16)) }

func median(_ values: [Double]) -> Double? {
    guard !values.isEmpty else { return nil }
    let s = values.sorted(), n = s.count
    return n % 2 == 1 ? s[n / 2] : (s[n / 2 - 1] + s[n / 2]) / 2
}

/// Arabic and other local digits as 0 to 9. Keyboards in Egypt often type them.
func western(_ text: String) -> String {
    String(text.map { c in c.isNumber ? c.wholeNumberValue.flatMap { 0...9 ~= $0 ? Character(String($0)) : nil } ?? c : c })
}
