import Foundation

/// Public product records and contributor photos. Only a barcode is ever sent.
enum OpenFoodFacts {
    private static let fields = [
        "code", "product_name", "product_name_en", "brands", "quantity", "serving_size", "main_category", "categories_tags",
        "nutrition_data_per", "nutriments", "ingredients_text", "ingredients_text_en", "allergens_tags", "traces_tags",
        "additives_tags", "nutriscore_grade", "nova_group", "last_modified_t",
        "image_front_url", "image_ingredients_url", "image_nutrition_url",
    ].joined(separator: ",")
    private static let session: URLSession = {
        let c = URLSessionConfiguration.default
        c.timeoutIntervalForRequest = 8
        c.httpAdditionalHeaders = ["User-Agent": "PantryLens/3.0 (iOS food scanner)"]
        return URLSession(configuration: c)
    }()

    static func product(_ code: String) async throws -> Product? {
        guard validCode(code), let url = URL(string: "https://world.openfoodfacts.org/api/v2/product/\(code).json?fields=\(fields)")
        else { return nil }
        let (data, response) = try await session.data(from: url)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        if status == 404 { return nil }
        guard status == 200, let body = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { throw URLError(.badServerResponse) }
        return (body["product"] as? [String: Any]).flatMap { convert($0, code) }
    }

    private static func convert(_ raw: [String: Any], _ code: String) -> Product? {
        func text(_ keys: String...) -> String {
            keys.lazy.compactMap { raw[$0] as? String }.first { !$0.isEmpty } ?? ""
        }
        func tag(_ t: String) -> String { (t.hasPrefix("en:") ? String(t.dropFirst(3)) : t).replacingOccurrences(of: "-", with: " ") }
        func list(_ key: String) -> [String] { (raw[key] as? [String] ?? []).map(tag) }
        let name = text("product_name_en", "product_name")
        guard !normalize(name).isEmpty else { return nil }
        var p = Product(code: code, name: String(name.prefix(180)), brand: text("brands"), quantity: text("quantity"),
                        category: tag(text("main_category")))
        let per = text("nutrition_data_per")
        let liquid = p.quantity.range(of: #"\d\s*(ml|cl|dl|l|fl\.? ?oz)\b"#, options: [.regularExpression, .caseInsensitive]) != nil
        p.basisInferred = per != "100g" && per != "100ml"
        p.basis = p.basisInferred ? (liquid || list("categories_tags").contains("beverages") ? "100ml" : "100g") : per
        let nutriments = raw["nutriments"] as? [String: Any] ?? [:]
        let names: [Nutrient: String] = [
            .kcal: "energy-kcal", .fat: "fat", .satfat: "saturated-fat", .carbs: "carbohydrates",
            .sugar: "sugars", .fiber: "fiber", .protein: "proteins", .salt: "salt",
        ]
        func number(_ key: String) -> Double? {
            // A "<" modifier marks an upper bound, not a measurement.
            guard (nutriments[key + "_modifier"] as? String ?? "").isEmpty else { return nil }
            let v = nutriments[key + "_100g"]
            return (v as? NSNumber)?.doubleValue ?? (v as? String).flatMap(Double.init)
        }
        for (n, key) in names {
            if let v = number(key), 0...n.ceiling ~= v { p.facts[n] = (v * 1000).rounded() / 1000 }
        }
        if p.facts[.kcal] == nil, let kj = number("energy"), 0...3975 ~= kj { p.facts[.kcal] = (kj / 0.4184).rounded() / 10 }
        p.serving = text("serving_size")
        p.ingredients = String(text("ingredients_text_en", "ingredients_text").prefix(5000))
        (p.allergens, p.traces, p.additives) = (list("allergens_tags"), list("traces_tags"), list("additives_tags"))
        let grade = text("nutriscore_grade")
        p.nutriscore = "abcde".contains(grade) && grade.count == 1 ? grade : ""
        p.nova = (raw["nova_group"] as? NSNumber)?.intValue
        p.modified = (raw["last_modified_t"] as? NSNumber)?.intValue ?? 0
        for (kind, key) in [("front", "image_front_url"), ("back", "image_ingredients_url"), ("panel", "image_nutrition_url")] {
            // Keep only the revision, for example front_en.12, and rebuild the address from it.
            if let r = text(key).range(of: #"(front|ingredients|nutrition)_\w+\.\d+(?=\.)"#, options: .regularExpression) {
                p.photos[kind] = String(text(key)[r])
            }
        }
        p.origin = .online
        return p
    }

    static func photo(_ p: Product, _ kind: String) -> URL? {
        guard let revision = p.photos[kind], validCode(p.code) else { return nil }
        let c = Array(String(repeating: "0", count: max(0, 13 - p.code.count)) + p.code)
        let path = [String(c[0..<3]), String(c[3..<6]), String(c[6..<9]), String(c[9...])].joined(separator: "/")
        return URL(string: "https://images.openfoodfacts.org/images/products/\(path)/\(revision).400.jpg")
    }
}
