import Foundation

// Products that people add for everyone. The records live on the Mac, and the phone keeps a copy.

/// Countries the Mac accepts. ios/Checks compares this list with places.py.
let countryCodes = """
    AD AE AF AG AI AL AM AO AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BM BN BO BQ BR BS BT BW BY BZ CA CD
    CF CG CH CI CK CL CM CN CO CR CU CV CW CY CZ DE DJ DK DM DO DZ EC EE EG ER ES ET FI FJ FK FM FO FR GA GB GD
    GE GF GG GH GI GL GM GN GP GQ GR GT GU GW GY HK HN HR HT HU ID IE IL IM IN IQ IR IS IT JE JM JO JP KE KG KH
    KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT
    MU MV MW MX MY MZ NA NC NE NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PR PS PT PW PY QA RE RO RS RU
    RW SA SB SC SD SE SG SI SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TG TH TJ TL TM TN TO TR TT TV TW TZ UA UG
    US UY UZ VC VE VG VI VN VU WF WS XK YE YT ZA ZM ZW
""".split(whereSeparator: \.isWhitespace).map(String.init)

func countryName(_ code: String) -> String { Locale.current.localizedString(forRegionCode: code) ?? code }

/// The connection code that the Mac shows: its address, a one-use token and the fingerprint of its certificate.
struct MacLink: Equatable {
    let base: URL, token: String, pin: String

    init?(_ text: String) {
        guard let parts = URLComponents(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme == "https", let host = parts.host?.lowercased(), Self.isLocal(host), parts.user == nil else { return nil }
        var values: [String: String] = [:]
        for pair in (parts.fragment ?? "").split(separator: "&") {
            let kv = pair.split(separator: "=", maxSplits: 1).map(String.init)
            if kv.count == 2 { values[kv[0]] = kv[1] }
        }
        guard let token = values["join"], (20...100).contains(token.count),
              let pin = values["ca"], pin.count == 64, pin.allSatisfy({ "0123456789abcdef".contains($0) }) else { return nil }
        var address = URLComponents()
        (address.scheme, address.host, address.port) = ("https", host, parts.port)
        guard let base = address.url else { return nil }
        (self.base, self.token, self.pin) = (base, token, pin)
    }

    /// A Mac at home has a .local name or a private address. Anything else would send photos to the internet.
    static func isLocal(_ host: String) -> Bool {
        if host.hasSuffix(".local") { return host.count > 6 }
        let parts = host.split(separator: ".", omittingEmptySubsequences: false)
        let n = parts.compactMap { UInt8($0) }
        guard parts.count == 4, n.count == 4 else { return false }
        return n[0] == 10 || (n[0] == 172 && (16...31).contains(n[1])) || (n[0] == 192 && n[1] == 168)
    }
}

/// The three sides of a package.
enum Side: String, Codable, CaseIterable, Identifiable {
    case front, panel, back
    var id: String { rawValue }
    var title: String { switch self { case .front: "Front of pack"; case .panel: "Nutrition facts"; case .back: "Ingredients" } }
    var hint: String {
        switch self {
        case .front: "Show the name and the brand."
        case .panel: "Fill the frame with the whole table."
        case .back: "Show the whole ingredient list. You can skip this if it was in the last photo."
        }
    }
}

/// What the Mac read from the photos of one package.
struct PackReading {
    var product = Product(), confidence: [Nutrient: Double] = [:], regions: [Region] = [], notes: [String] = []
    /// The two readers disagree about the ingredients.
    var doubtful = false

    init?(_ data: Data) {
        guard let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let draft = body["draft"] as? [String: Any], let fields = body["fields"] as? [String: Any] else { return nil }
        product = Product(shared: draft.merging(fields) { a, _ in a })
        for (key, value) in body["confidence"] as? [String: Any] ?? [:] {
            if let n = Nutrient(rawValue: key), let v = value as? NSNumber { confidence[n] = v.doubleValue }
        }
        for r in body["regions"] as? [[String: Any]] ?? [] {
            if let key = r["key"] as? String, let box = r["box"] as? [NSNumber], box.count == 4 { regions.append(Region(key: key, box: box.map(\.doubleValue))) }
        }
        notes = body["warnings"] as? [String] ?? []
        if let missing = body["missing"] as? [String], !missing.isEmpty { notes.append("Not readable: \(missing.joined(separator: ", ")).") }
        doubtful = (body["doubt"] as? [String] ?? []).contains("ingredients")
    }
}

extension Product {
    /// A record as the Mac sends it.
    init(shared raw: [String: Any]) {
        func text(_ key: String) -> String { raw[key] as? String ?? "" }
        self.init(code: text("barcode"), name: text("name"), brand: text("brand"), quantity: text("quantity"),
                  category: text("category") == "uncategorized" ? "" : text("category"))
        basis = text("basis") == "100ml" ? "100ml" : "100g"
        for n in Nutrient.allCases { if let v = raw[n.rawValue] as? NSNumber { facts[n] = v.doubleValue } }
        (serving, ingredients) = (text("serving"), text("ingredients"))
        (allergens, aliases) = (raw["allergens"] as? [String] ?? [], raw["aliases"] as? [String])
        flags = raw["flags"] as? [String] ?? []
        modified = (raw["modified"] as? NSNumber)?.intValue ?? 0
        photos = raw["photos"] as? [String: String] ?? [:]
        (country, state, revision) = (raw["country"] as? String, raw["community"] as? String, raw["revision"] as? String)
        origin = .shared
    }

    static func sharedList(_ data: Data) -> [Product]? {
        let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        return (body?["items"] as? [[String: Any]])?.map(Product.init(shared:)).filter { validCode($0.code) && $0.country != nil }
    }

    /// The reviewed values, as the Mac expects them.
    func entry(country: String) -> Data? {
        var raw: [String: Any] = [
            "barcode": code, "name": name, "brand": brand, "quantity": quantity, "basis": basis, "serving": serving,
            "category": category.isEmpty ? "uncategorized" : category, "ingredients": ingredients, "allergens": allergens,
            "aliases": aliases ?? [], "origin": "label", "reviewed": true, "country": country,
        ]
        for (n, v) in facts { raw[n.rawValue] = v }
        return try? JSONSerialization.data(withJSONObject: raw)
    }

    /// One entry per barcode: from the person's country first, then a checked one, then the newest.
    static func best(_ entries: [Product], home: String) -> [Product] {
        func rank(_ p: Product) -> (Int, Int, Int) { (p.country == home ? 1 : 0, p.state == "approved" ? 1 : 0, p.modified) }
        var kept: [String: Product] = [:], order: [String] = []
        for p in entries {
            guard let old = kept[p.key] else { kept[p.key] = p; order.append(p.key); continue }
            if rank(p) > rank(old) { kept[p.key] = p }
        }
        return order.compactMap { kept[$0] }
    }
}
