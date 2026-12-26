import Foundation

enum Nutrient: String, CaseIterable, Codable, CodingKeyRepresentable, Identifiable {
    case kcal, fat, satfat, carbs, sugar, fiber, protein, salt
    var id: String { rawValue }
    var title: String {
        switch self {
        case .kcal: "Energy"
        case .fat: "Fat"
        case .satfat: "Saturated fat"
        case .carbs: "Carbohydrate"
        case .sugar: "Total sugars"
        case .fiber: "Fiber"
        case .protein: "Protein"
        case .salt: "Salt"
        }
    }
    var unit: String { self == .kcal ? "kcal" : "g" }
    var ceiling: Double { self == .kcal ? 950 : 100 }
    var isPart: Bool { self == .satfat || self == .sugar }
}

typealias Facts = [Nutrient: Double]
enum Level: String { case low, medium, high }

/// Word lists and limits exported from the Python app by build_mobile.py.
final class Rules {
    private struct File: Decodable {
        let lexicon: [String: String], other, hundred, portion, size, number, innocent: String
        let allergens: [String: String], limits: [String: [String: [Double]]]
        let expansions: [String: String], stop: [String]
    }
    static var shared: Rules!

    let lexicon: [String: Pattern], other, hundred, portion, size, number, innocent: Pattern
    let allergens: [(String, Pattern)], limits: [String: [String: [Double]]]
    let expansions: [String: String], phrases: Pattern, stop: Set<String>

    init(_ url: URL) throws {
        let f = try JSONDecoder().decode(File.self, from: Data(contentsOf: url))
        lexicon = f.lexicon.mapValues { Pattern($0) }
        other = Pattern(f.other)
        hundred = Pattern(f.hundred)
        portion = Pattern(f.portion)
        size = Pattern(f.size)
        number = Pattern(f.number)
        innocent = Pattern(f.innocent, ignoreCase: true)
        allergens = f.allergens.sorted { $0.key < $1.key }.map { ($0.key, Pattern($0.value, ignoreCase: true)) }
        limits = f.limits
        expansions = f.expansions
        stop = Set(f.stop)
        let longest = f.expansions.keys.sorted { ($0.count, $1) > ($1.count, $0) }
            .map(NSRegularExpression.escapedPattern).joined(separator: "|")
        phrases = Pattern("\\b(?:ال)?(\(longest))\\b")
    }

    /// Map known food words to English.
    func expand(_ query: String) -> String {
        phrases.replace(query) { expansions[query.part($0.range(at: 1)) ?? ""] ?? "" }
    }

    /// UK front-of-pack traffic light. Nil when the nutrient has no limit.
    func level(_ nutrient: Nutrient, _ value: Double, basis: String) -> Level? {
        guard let l = limits[basis]?[nutrient.rawValue] else { return nil }
        return value <= l[0] ? .low : value > l[1] ? .high : .medium
    }

    /// Allergens that the text names. A miss never means the food is free of them.
    func allergens(in text: String) -> [String] {
        guard !text.isEmpty else { return [] }
        let kept = innocent.replace(text) { m in
            let first = (text.part(m.range) ?? "").lowercased().split(separator: " ").first.map(String.init) ?? ""
            return ["almond", "cashew", "peanut", "oat", "soy", "soya", "nut"].contains(first) ? first : " "
        }
        return allergens.filter { $0.1.matches(kept) }.map(\.0)
    }
}

/// Energy from macronutrients, or nil when one of them is unknown.
func estimate(_ v: Facts) -> Double? {
    guard let fat = v[.fat], let carbs = v[.carbs], let protein = v[.protein] else { return nil }
    return 9 * fat + 4 * (carbs + protein) + 2 * (v[.fiber] ?? 0)
}
