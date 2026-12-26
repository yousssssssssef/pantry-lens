import Foundation
import SQLite3

struct Product: Codable, Identifiable, Hashable {
    var code = "", name = "", brand = "", quantity = "", category = ""
    var basis = "100g", basisInferred = false
    var facts: Facts = [:]
    var serving = "", ingredients = ""
    var allergens: [String] = [], traces: [String] = [], additives: [String] = []
    var nutriscore = "", nova: Int?
    /// Photo revisions by kind: front, back (ingredients) and panel (nutrition).
    var photos: [String: String] = [:]
    var flags: [String] = [], modified = 0
    var origin = Origin.catalog
    /// Only for products that people added. Optional, so that files saved by earlier versions stay readable.
    var country: String?, state: String?, revision: String?, aliases: [String]?

    enum Origin: String, Codable { case catalog, generic, online, mine, shared }
    var id: String { code }
    var subtitle: String { [brand, quantity].filter { !$0.isEmpty }.joined(separator: " · ") }
    /// Compares equal for the same barcode with and without leading zeros.
    var key: String { origin == .generic ? code : Product.key(code) }
    static func key(_ code: String) -> String {
        String(repeating: "0", count: max(0, 14 - code.count)) + code
    }
}

/// Read-only search over the bundled catalog. Rows are stored in popularity order.
final class Catalog: @unchecked Sendable {
    private var db: OpaquePointer?
    private let lock = NSRecursiveLock()
    private let rules: Rules
    private(set) var meta: [String: Int] = [:]
    private var frequency: [String: Int] = [:]
    private var targets: [Int: [(String, [UInt16])]] = [:]
    private var corrections: [String: String?] = [:]
    private static let nutrients = Nutrient.allCases.map(\.rawValue)
    private static let columns = "code,name,brand,quantity,category,basis,basis_inferred," + nutrients.joined(separator: ",")
        + ",serving,ingredients,allergens,traces,additives,nutriscore,nova,front,back,panel,flags,modified,gtin"

    struct Failure: Error { let message: String }

    init(_ url: URL, rules: Rules) throws {
        self.rules = rules
        // The bundle is read-only, so tell SQLite not to look for a journal.
        let uri = url.absoluteString + "?mode=ro&immutable=1"
        guard sqlite3_open_v2(uri, &db, SQLITE_OPEN_READONLY | SQLITE_OPEN_URI | SQLITE_OPEN_FULLMUTEX, nil) == SQLITE_OK
        else { throw Failure(message: "The product catalog cannot be opened.") }
        for r in rows("SELECT key,value FROM meta") { meta[r[0] as! String] = r[1] as? Int }
        guard count > 0 else { throw Failure(message: "The product catalog is empty.") }
        for r in rows("SELECT term,n FROM vocabulary") {
            guard let term = r[0] as? String, let n = r[1] as? Int else { continue }
            frequency[term] = n
            // Correction targets must be common enough that they are not typos themselves.
            if n >= 25, term.count >= 4, Int(term) == nil {
                targets[term.count, default: []].append((term, Array(term.utf16)))
            }
        }
    }
    deinit { sqlite3_close(db) }

    var count: Int { meta["count"] ?? 0 }
    var exported: Date { Date(timeIntervalSince1970: Double(meta["exported"] ?? 0)) }

    private func rows(_ sql: String, _ values: [Any] = []) -> [[Any?]] {
        lock.lock()
        defer { lock.unlock() }
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &statement, nil) == SQLITE_OK else {
            assertionFailure(String(cString: sqlite3_errmsg(db)))
            return []
        }
        defer { sqlite3_finalize(statement) }
        let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
        for (i, value) in values.enumerated() {
            switch value {
            case let v as Int: sqlite3_bind_int64(statement, Int32(i + 1), Int64(v))
            case let v as Double: sqlite3_bind_double(statement, Int32(i + 1), v)
            default: sqlite3_bind_text(statement, Int32(i + 1), "\(value)", -1, transient)
            }
        }
        var out: [[Any?]] = []
        while sqlite3_step(statement) == SQLITE_ROW {
            out.append((0..<sqlite3_column_count(statement)).map { i in
                switch sqlite3_column_type(statement, i) {
                case SQLITE_INTEGER: Int(sqlite3_column_int64(statement, i))
                case SQLITE_FLOAT: sqlite3_column_double(statement, i)
                case SQLITE_TEXT: String(cString: sqlite3_column_text(statement, i))
                default: nil
                }
            })
        }
        return out
    }

    private func product(_ r: [Any?]) -> Product {
        func text(_ i: Int) -> String { r[i] as? String ?? "" }
        func list(_ i: Int) -> [String] { text(i).components(separatedBy: ", ").filter { !$0.isEmpty } }
        var p = Product(code: text(0), name: text(1), brand: text(2), quantity: text(3), category: text(4),
                        basis: text(5), basisInferred: r[6] as? Int == 1)
        for (i, n) in Nutrient.allCases.enumerated() {
            p.facts[n] = (r[7 + i] as? Double) ?? (r[7 + i] as? Int).map(Double.init)
        }
        (p.serving, p.ingredients) = (text(15), text(16))
        (p.allergens, p.traces, p.additives) = (list(17), list(18), list(19))
        (p.nutriscore, p.nova) = (text(20), r[21] as? Int)
        for (i, kind) in ["front", "back", "panel"].enumerated() where !text(22 + i).isEmpty { p.photos[kind] = text(22 + i) }
        p.flags = text(25).split(separator: ",").map(String.init)
        p.modified = r[26] as? Int ?? 0
        p.origin = r[27] == nil ? .generic : .catalog
        return p
    }

    private func products(_ ids: [Int]) -> [Product] {
        guard !ids.isEmpty else { return [] }
        let marks = ids.map { _ in "?" }.joined(separator: ",")
        let found = rows("SELECT \(Self.columns),id FROM products WHERE id IN (\(marks))", ids)
        let byID = Dictionary(uniqueKeysWithValues: found.map { ($0[28] as! Int, product($0)) })
        return ids.compactMap { byID[$0] }
    }

    func lookup(_ code: String) -> Product? {
        guard code.count <= 14, let gtin = Int(code) else { return nil }
        return rows("SELECT \(Self.columns) FROM products WHERE gtin=?", [gtin]).first.map(product)
    }

    /// Products of the same category with a better Nutri-Score, most scanned first.
    func alternatives(to p: Product) -> [Product] {
        let vague = ["", "unknown", "other", "uncategorized", "undefined"]
        guard !vague.contains(normalize(p.category)), !p.nutriscore.isEmpty, p.nutriscore != "a" else { return [] }
        let pool = rows("""
            SELECT id,nutriscore FROM products WHERE category=? AND basis=? AND code!=? AND nutriscore!=''
            AND nutriscore<? AND kcal IS NOT NULL AND flags='' AND scans>0 ORDER BY id LIMIT 120
            """, [p.category, p.basis, p.code, p.nutriscore])
        let sorted = pool.sorted { ($0[1] as! String, $0[0] as! Int) < ($1[1] as! String, $1[0] as! Int) }
        return products(sorted.prefix(4).map { $0[0] as! Int })
    }

    // MARK: Search, a port of store.py without the vector model

    /// Similar and far more frequent than the typed word.
    private func correct(_ token: String) -> String? {
        lock.lock()
        defer { lock.unlock() }
        if let known = corrections[token] { return known }
        let seen = frequency[token] ?? 0, units = Array(token.utf16)
        var best: (Double, String)?
        if token.count >= 4, Int(token) == nil, seen < 400 {
            let floor = token.count > 5 ? 0.76 : 0.80
            for length in max(4, token.count - 2)...(token.count + 2) {
                for (term, other) in targets[length] ?? [] {
                    let n = frequency[term]!
                    if n < 40 * (seen + 1) || term == token { continue }
                    let same = ratio(units, other)
                    if same < floor { continue }
                    let score = 100 * same + 4 * log10(Double(n)) + (other.first == units.first ? 3 : 0)
                    if best == nil || score > best!.0 { best = (score, term) }
                }
            }
        }
        if corrections.count > 2000 { corrections.removeAll() }
        corrections[token] = .some(best?.1)
        return best?.1
    }

    /// Cheap English number variants. A stemmer would also conflate brand names.
    private func forms(_ t: String) -> [String] {
        guard t.count > 3, t.utf8.allSatisfy({ 97...122 ~= $0 }) else { return [t] }
        if t.hasSuffix("ies") { return [t, t.dropLast(3) + "y"] }
        if t.hasSuffix("es") { return [t, String(t.dropLast()), String(t.dropLast(2))] }
        if t.hasSuffix("s") { return [t, String(t.dropLast())] }
        return [t, t + (["ch", "sh", "x"].contains(where: t.hasSuffix) ? "es" : "s")]
    }

    private func match(_ groups: [[String]], from start: Int = 0, limit: Int = 400) -> [[Any?]] {
        let query = groups.map { "(" + $0.map { "\"\($0)\"" }.joined(separator: " OR ") + ")" }.joined(separator: " AND ")
        return rows("""
            SELECT p.id,p.name,p.brand,p.category,p.scans,p.completeness,p.kcal,p.gtin,p.aliases
            FROM docs CROSS JOIN products p ON p.id=docs.rowid
            WHERE docs MATCH ? AND docs.rowid>=? ORDER BY docs.rowid LIMIT ?
            """, [query, start, limit])
    }

    func search(_ text: String, limit: Int = 20, completing: Bool = false) -> [Product] {
        var literal = normalize(text)
        guard !literal.isEmpty else { return [] }
        if completing, !text.last!.isWhitespace { literal = complete(literal) }
        let query = rules.expand(literal)
        var tokens: [String] = []
        for t in query.split(separator: " ").map(String.init) where !tokens.contains(t) { tokens.append(t) }
        let strong = tokens.filter { !rules.stop.contains($0) }
        tokens = Array((strong.isEmpty ? tokens : strong).prefix(12))
        let groups = tokens.map { forms($0) + [correct($0)].compactMap { $0 } }
        let weights = groups.map { g in log(1 + Double(count) / Double(1 + g.map { frequency[$0] ?? 0 }.max()!)) }
        var found = match(groups)
        found += match(groups, from: meta["generic"] ?? 0, limit: 120)
        if found.count < 10, 1 < groups.count, groups.count <= 8 {
            // Relax by one term only when too little matches.
            for skip in groups.indices {
                found += match(groups.enumerated().filter { $0.offset != skip }.map(\.element), limit: 80)
            }
        }
        var seen = Set<Int>(), scored: [(Double, Int, String)] = []
        let total = max(weights.reduce(0, +), 1e-9), top = log1p(Double(meta["scans"] ?? 1))
        let units = Array(query.utf16)
        for r in found {
            guard let id = r[0] as? Int, seen.insert(id).inserted else { continue }
            let title = normalize(r[1] as? String ?? ""), brand = normalize(r[2] as? String ?? "")
            let category = Set(normalize(r[3] as? String ?? "").split(separator: " ").map(String.init))
            let name = Set((title + " " + normalize(r[8] as? String ?? "")).split(separator: " ").map(String.init))
            let brands = Set(brand.split(separator: " ").map(String.init))
            var score = 0.0
            for (g, w) in zip(groups, weights) {
                var best = 0.0
                for (n, form) in g.enumerated() {
                    let field = name.contains(form) ? 1 : brands.contains(form) ? 0.9 : category.contains(form) ? 0.45 : 0
                    best = max(best, field * (n == 0 ? 1 : 0.92))
                }
                score += w * best
            }
            score /= total
            let both = brand.isEmpty ? title : brand + " " + title, reversed = title + " " + brand
            score += 0.55 * [title, both, reversed].map { ratio(units, Array($0.utf16)) }.max()!
            if [title, both, reversed].contains(literal) { score += 0.6 }
            if groups.last!.contains(where: category.contains) { score += 0.12 }
            if r[7] == nil, let head = title.split(separator: " ").first, groups[0].contains(String(head)) {
                // "apples, raw, with skin": reward the head noun, prefer raw.
                score += 0.6 + (title.contains(" raw") ? 0.5 : 0)
            }
            score += 0.3 * log1p(Double(r[4] as? Int ?? 0)) / top
            score += 0.05 * ((r[5] as? Double) ?? Double(r[5] as? Int ?? 0)) + (r[6] == nil ? 0 : 0.05)
            scored.append((score, id, title))
        }
        scored.sort { ($1.0, $0.1) < ($0.0, $1.1) }
        // Show at most two rows with the same title before other products get a turn.
        var titles: [String: Int] = [:], first: [Int] = [], rest: [Int] = []
        for (_, id, title) in scored {
            titles[title, default: 0] += 1
            if titles[title]! <= 2 { first.append(id) } else { rest.append(id) }
            if first.count == limit { break }
        }
        return products(Array((first + rest).prefix(limit)))
    }

    /// Replace an unfinished last word with its most frequent completion.
    private func complete(_ text: String) -> String {
        var words = text.split(separator: " ").map(String.init)
        guard let stem = words.last, frequency[stem] ?? 0 < 2000 else { return text }
        let hit = rows("SELECT term FROM vocabulary WHERE term>=? AND term<? AND n>=25 ORDER BY n DESC LIMIT 1",
                       [stem, stem + "\u{10FFFF}"]).first?[0] as? String
        if let hit { words[words.count - 1] = hit }
        return words.joined(separator: " ")
    }
}
