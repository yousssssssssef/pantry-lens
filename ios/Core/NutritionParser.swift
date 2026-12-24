import Foundation

// A port of nutrition.py. ios/Checks compares both on the same recognized words.

struct Glyphs: Codable {
    var t: String
    var c: Double
    /// Corners from the top left, clockwise, as fractions of the image.
    var q: [Double]
}

struct Region: Equatable, Codable {
    var key: String
    var box: [Double]
}

struct Reading {
    var facts: Facts = [:]
    var basis = ""
    var confidence: [Nutrient: Double] = [:]
    var regions: [Region] = []
    var checks: [String] = []
    var portion: String?
    var balanced = false
    var text = ""
}

struct NutritionParser {
    private final class Word {
        let text: String, x0, x1, y, h: Double, quad: [Double]
        init(_ text: String, _ x0: Double, _ x1: Double, _ y: Double, _ h: Double, _ quad: [Double]) {
            (self.text, self.x0, self.x1, self.y, self.h, self.quad) = (text, x0, x1, y, h, quad)
        }
    }
    private struct Number: Equatable {
        var value: Double, unit: String, x: Double, less: Bool, raw: String
        var gramLike: Bool { unit.isEmpty || NutritionParser.grams.contains(unit) }
    }
    private typealias Row = [Word]
    private struct Table {
        var keys: [String] = [], cells: [String: (Row, [Number])] = [:]
        mutating func add(_ key: String, _ row: Row, _ found: [Number]) {
            keys.append(key)
            cells[key] = (row, found)
        }
        var found: [[Number]] { keys.map { cells[$0]!.1 } }
    }
    private typealias Energy = [(Row, [Number])]
    private struct Heading { var x, y: Double, kind: String }
    private struct Columns { var hundred: [Heading] = [], size: (Double, String)? }

    static let grams: Set = ["г", "g", "gr", "gm", "جم", "جرام", "غ", "غم", "غرام"]
    static let milligrams: Set = ["мг", "mg", "ملجم", "مجم"]
    static let liquid: Set = ["ml", "mll", "мл", "مل", "مليلتر"]
    static let units = ["кдж": "kj", "ккал": "kcal"]
    private static let zeros = [
        Pattern(#"(?<![a-z\d])o(?=\s?(?:g|mg)\b)"#), Pattern(#"(?<=\d)o(?=\s?(?:g|mg|\d)\b)"#),
        Pattern(#"(?<![a-z\d])o(?=[.,]\d)"#), Pattern(#"(?<=[.,])o(?=\s?g\b|\d)"#),
    ]
    private static let per = Pattern(#"\b(?:per|pro|par|por|pour|je)\b[^:]{0,30}$"#)
    private static let start = Pattern(#"energ|calorie|brennwert|\d\s*kj|\d\s*kcal"#)
    private static let calorie = Pattern("calorie|calorias")
    private static let pair = Pattern(#"(\d{2,4})\s?/\s?(\d{1,3})(?!\d)"#)
    private static let volume = Pattern(#"\d\s?(?:ml|cl)"#)
    private static let hundredths = Pattern(#"[.,]\d\d"#)
    private static let suffix = Pattern(#"[.,]\d[96]$"#)

    let rules: Rules

    func parse(_ raw: [Glyphs], width: Double, height: Double) -> Reading {
        guard !raw.isEmpty else { return Reading() }
        let rows = link(straighten(raw, width, height))
        let lines = rows.map(compose)
        let text = String(lines.map(\.0).joined(separator: "\n").prefix(5000))
        let layout = columns(rows)
        var table = Table(), energy: Energy = []
        for (row, (line, owner)) in zip(rows, lines) {
            guard let key = classify(line) else { continue }
            var found = numbers(line, owner).filter { $0.unit != "%" }
            if key == "energy" {
                var e = found.filter { ["kcal", "cal", "kj"].contains($0.unit) || $0.unit.hasPrefix("سعر") }
                if e.isEmpty && Self.calorie.matches(line) {
                    e = Array(found.filter { $0.value >= 1 && $0.unit.isEmpty }.prefix(2))
                }
                for i in e.indices where e[i].unit != "kj" { e[i].unit = "kcal" }
                if e.isEmpty, let m = Self.pair.first(line),
                   let a = line.part(m.range(at: 1)), let b = line.part(m.range(at: 2)),
                   let high = Double(a), let low = Double(b), low > 0, 4...4.4 ~= high / low {
                    // "Energy (kJ/kcal) 1084/258": the ratio itself identifies the units.
                    let word = owner[m.range.location], x = (word.x0 + word.x1) / 2
                    e = [Number(value: high, unit: "kj", x: x, less: false, raw: a),
                         Number(value: low, unit: "kcal", x: x, less: false, raw: b)]
                }
                if !e.isEmpty { energy.append((row, e)) }
                continue
            }
            found = found.filter {
                Self.grams.contains($0.unit) || Self.milligrams.contains($0.unit)
                    || ($0.unit.isEmpty && $0.value <= 1000)
            }
            // The first complete panel wins. Later repeats are usually a second language.
            if !found.isEmpty && table.cells[key] == nil { table.add(key, row, found) }
        }
        let readings = [(table, energy), running(lines, queued: false), running(lines, queued: true)]
        var best: Reading?
        for (t, e) in readings where t.keys.count >= 2 {
            if let r = solve(rows, t, e, layout), best.map({ Self.quality(r) > Self.quality($0) }) ?? true { best = r }
        }
        var result = best ?? Reading()
        result.text = text
        return result
    }

    /// Rank rival readings: energy balance first, then coverage, minus contradictions.
    static func quality(_ r: Reading) -> Double {
        let f = r.facts
        let broken = (f[.satfat] ?? 0 > (f[.fat] ?? 100) + 0.1 ? 1.0 : 0) + (f[.sugar] ?? 0 > (f[.carbs] ?? 100) + 0.1 ? 1 : 0)
        return (r.balanced ? 1 : 0) + Double(f.count) / 6 - 0.7 * broken
    }

    // MARK: Geometry

    private func simplify(_ text: String) -> String {
        var out = String.UnicodeScalarView()
        for c in text.unicodeScalars {
            switch c.value {
            case 0x660...0x669: out.append(Unicode.Scalar(c.value - 0x660 + 48)!)
            case 0x6F0...0x6F9: out.append(Unicode.Scalar(c.value - 0x6F0 + 48)!)
            case 0x66B: out.append(".")
            case 0x66A: out.append("%")
            default: out.append(c)
            }
        }
        return fold(String(out)).replacingOccurrences(of: "ة", with: "ه")
            .replacingOccurrences(of: "ى", with: "ي").replacingOccurrences(of: "|", with: " ")
    }

    private func straighten(_ raw: [Glyphs], _ width: Double, _ height: Double) -> [Word] {
        let points = raw.map { w in stride(from: 0, to: 8, by: 2).map { (w.q[$0] * width, w.q[$0 + 1] * height) } }
        let angle = median(zip(points, raw).filter { $1.t.unicodeScalars.count >= 3 }
            .map { p, _ in atan2(p[1].1 - p[0].1, p[1].0 - p[0].0) }) ?? 0
        let c = cos(-angle), s = sin(-angle)
        return zip(raw, points).map { w, p in
            let r = p.map { ($0.0 * c - $0.1 * s, $0.0 * s + $0.1 * c) }
            let tall = (hypot(r[0].0 - r[3].0, r[0].1 - r[3].1) + hypot(r[1].0 - r[2].0, r[1].1 - r[2].1)) / 2
            let xs = r.map(\.0)
            return Word(simplify(w.t), xs.min()!, xs.max()!, r.reduce(0) { $0 + $1.1 } / 4, max(tall, 1), w.q)
        }
    }

    /// Chain each word to its nearest right neighbour on the same local baseline.
    private func link(_ words: [Word]) -> [Row] {
        var parent = Array(words.indices)
        func root(_ start: Int) -> Int {
            var i = start
            while parent[i] != i { parent[i] = parent[parent[i]]; i = parent[i] }
            return i
        }
        let order = words.indices.sorted { (words[$0].x0, $0) < (words[$1].x0, $1) }
        var taken = Set<Int>()
        for a in order {
            let w = words[a]
            var best: (Double, Int)?
            for b in order where a != b && !taken.contains(b) {
                let o = words[b]
                if o.x0 < w.x0 + 0.3 * (w.x1 - w.x0) { continue }
                let size = min(w.h, o.h)
                if max(w.h, o.h) > 2.2 * size { continue }
                let gap = max(0, o.x0 - w.x1), drift = abs(o.y - w.y)
                if drift > (gap < 4 * size ? 0.45 : 0.6) * size { continue }
                let cost = gap + 3 * drift
                if best == nil || cost < best!.0 { best = (cost, b) }
            }
            if let (_, b) = best {
                taken.insert(b)
                parent[root(b)] = root(a)
            }
        }
        var rows: [Int: Row] = [:], seen: [Int] = []
        for i in words.indices {
            let r = root(i)
            if rows[r] == nil { seen.append(r) }
            rows[r, default: []].append(words[i])
        }
        let sorted = seen.map { rows[$0]!.enumerated().sorted { ($0.element.x0, $0.offset) < ($1.element.x0, $1.offset) }.map(\.element) }
        return sorted.enumerated().sorted { (level($0.element), $0.offset) < (level($1.element), $1.offset) }.map(\.element)
    }

    private func level(_ row: Row) -> Double { row.reduce(0) { $0 + $1.y } / Double(row.count) }

    /// Row text and, for each UTF-16 unit, the word it came from.
    private func compose(_ row: Row) -> (String, [Word]) {
        var arabic = 0, latin = 0
        for c in row.flatMap(\.text.unicodeScalars) {
            if 0x600...0x6FF ~= c.value { arabic += 1 } else if "a"..."z" ~= c { latin += 1 }
        }
        var text = "", owner: [Word] = []
        // Right-to-left rows read from the right, which puts the unit after its number.
        for word in arabic > latin ? row.reversed() : row {
            if !text.isEmpty { text += " "; owner.append(word) }
            text += word.text
            owner += Array(repeating: word, count: word.text.utf16.count)
        }
        // Letter O next to a gram unit or decimal point is a zero.
        for zero in Self.zeros { text = zero.replace(text) { _ in "0" } }
        return (text, owner)
    }

    // MARK: Reading rows

    private func number(_ m: NSTextCheckingResult, _ text: String, _ owner: [Word?]) -> Number? {
        let range = m.range(withName: "value")
        let words = owner[range.location..<range.location + range.length].compactMap { $0 }
        guard let first = words.first, let last = words.last, let part = text.part(range) else { return nil }
        let raw = part.filter { !$0.isWhitespace }
        guard let value = Double(raw.replacingOccurrences(of: ",", with: ".")) else { return nil }
        let unit = text.part(m.range(withName: "unit")) ?? ""
        return Number(value: value, unit: Self.units[unit] ?? unit, x: (first.x0 + last.x1) / 2,
                      less: m.range(withName: "less").location != NSNotFound, raw: raw)
    }

    private func numbers(_ text: String, _ owner: [Word]) -> [Number] {
        rules.number.all(text).compactMap { number($0, text, owner) }
    }

    private func classify(_ text: String) -> String? {
        // "Fat ... of which saturates" is fine. "Trans fat" and "added sugars" are not.
        if rules.other.matches(text) { return nil }
        return ["satfat", "sugar", "fiber", "protein", "carbs", "fat", "sodium", "salt", "energy"]
            .first { rules.lexicon[$0]!.matches(text) }
    }

    private func columns(_ rows: [Row]) -> Columns {
        var out = Columns()
        let names = rules.lexicon.filter { $0.key != "energy" && $0.key != "salt" }.values
        for row in rows {
            let (text, owner) = compose(row)
            for m in rules.hundred.all(text) {
                let a = owner[m.range.location], b = owner[m.range.location + m.range.length - 1]
                let kind = Self.liquid.contains(text.part(m.range(at: 1)) ?? "") ? "100ml" : "100g"
                out.hundred.append(Heading(x: (a.x0 + b.x1) / 2, y: a.y, kind: kind))
            }
            if out.size != nil || names.contains(where: { $0.matches(text) }) { continue }
            for m in rules.size.all(text) {
                guard let value = Double((text.part(m.range(at: 1)) ?? "").replacingOccurrences(of: ",", with: ".")),
                      value != 100, 1...999 ~= value else { continue }
                let before = (text as NSString).substring(to: m.range.location)
                if out.size == nil, rules.portion.matches(text) || rules.hundred.matches(text) || Self.per.matches(before) {
                    out.size = (value, Self.liquid.contains(text.part(m.range(at: 2)) ?? "") ? "ml" : "g")
                }
            }
        }
        return out
    }

    /// Read values printed as a sentence or as two nutrient blocks side by side.
    private func running(_ lines: [(String, [Word])], queued: Bool) -> (Table, Energy) {
        let text = lines.map(\.0).joined(separator: " ")
        var owner: [Word?] = []
        for (_, words) in lines { owner += words.map(Optional.some) + [nil] }
        let starts = Self.start.all(text).map(\.range.location)
        guard let earliest = starts.first else { return (Table(), []) }
        // A per-portion sentence may come first. Start at the energy value after "per 100 g".
        let header = rules.hundred.first(text)?.range.location
        let begin = header.flatMap { h in starts.first { $0 > h } } ?? earliest
        var items: [(Int, Int, String?, NSTextCheckingResult?)] = []
        for (key, pattern) in rules.lexicon where key != "energy" {
            items += pattern.all(text).map { ($0.range.location, 1, key, nil) }
        }
        items += rules.other.all(text).map { ($0.range.location, 0, nil, nil) }
        items += rules.number.all(text).map { ($0.range(withName: "value").location, 2, nil, $0) }
        items = items.filter { $0.0 >= begin }.sorted { ($0.0, $0.1, $0.2 ?? "") < ($1.0, $1.1, $1.2 ?? "") }
        var table = Table(), energy: Energy = [], waiting: [String?] = [], since = 0
        for (place, kind, name, match) in items {
            guard kind == 2, let match else {
                if !queued {
                    waiting = [name]
                } else if !waiting.contains(name), name == nil || table.cells[name!] == nil {
                    waiting.append(name)
                }
                since = place
                continue
            }
            guard let n = number(match, text, owner) else { continue }
            let range = match.range(withName: "value")
            let words = owner[range.location..<range.location + range.length].compactMap { $0 }
            if n.unit == "kj" || n.unit == "kcal" {
                if energy.count < 2 { energy.append((words, [n])) }
            } else if !waiting.isEmpty, Self.grams.contains(n.unit) || Self.milligrams.contains(n.unit), place - since < 60 {
                if let current = waiting.removeFirst(), table.cells[current] == nil { table.add(current, words, [n]) }
            }
        }
        return (table, energy)
    }

    // MARK: Constraints

    private func solve(_ rows: [Row], _ table: Table, _ extra: Energy, _ layout: Columns) -> Reading? {
        let every = rows.joined()
        let spread = every.map(\.x1).max()! - every.map(\.x0).min()!
        let hundred = layout.hundred, size = layout.size
        let kinds = hundred.map(\.kind)
        var basis = ["100g", "100ml"].filter(kinds.contains).max { a, b in
            kinds.filter { $0 == a }.count < kinds.filter { $0 == b }.count
        }
        var checks: [String] = [], scale = 1.0, portion: (Double, String)?
        let first = table.cells.values.map { level($0.0) }.min()!
        var above = hundred.filter { $0.y < first + 2 * rows[0][0].h }
        if above.isEmpty { above = hundred }
        var anchor = above.last?.x
        if Set(above.map(\.kind)).count > 1 {
            // Powders print "as sold" per 100 g before "prepared" per 100 ml.
            let left = above.min { ($0.x, $0.y, $0.kind) < ($1.x, $1.y, $1.kind) }!
            (anchor, basis) = (left.x, left.kind)
        }
        let pairs = table.found.map { $0.filter(\.gramLike) }
        let double = pairs.filter { $0.count >= 2 }
        let multi = Double(double.count) >= max(1, Double(pairs.count) / 2)
        var rank: Int?, ratio: Double?
        if basis != nil && multi {
            ratio = median(double.filter { $0[0].value >= 1 }.map { $0[1].value / $0[0].value })
            if let size, let ratio, ratio != 0 {
                let forward = abs(log(max(ratio, 1e-3) / (size.0 / 100)))
                let backward = abs(log(max(ratio, 1e-3) / (100 / size.0)))
                if min(forward, backward) < 0.15 {
                    rank = forward < backward ? 0 : 1
                    checks.append("Serving column agrees with the per-100 column.")
                }
            }
            if rank == nil, let anchor {
                let xs = [0, 1].map { i in median(double.map { $0[i].x })! }
                rank = abs(xs[1] - anchor) < abs(xs[0] - anchor) ? 1 : 0
                if xs.map({ abs($0 - anchor) }).min()! > 0.25 * spread {
                    rank = 0
                    checks.append("Column chosen by position. Check it against the package.")
                }
            }
            rank = rank ?? 0
        } else if basis == nil && size == nil && Set(["kj", "kcal"]).isSubset(of: extra.flatMap { $0.1.map(\.unit) }) {
            // EU rules require kJ with kcal per 100 g or ml, so a cut-off heading is recoverable.
            // A volume elsewhere on the panel means a drink.
            let drink = every.contains { Self.volume.matches($0.text) || $0.text == "ml" || $0.text == "cl" }
            basis = drink ? "100ml" : "100g"
            checks.append("The heading is not visible. Per 100 \(drink ? "ml" : "g") is assumed. Check the unit.")
        } else if basis == nil {
            // A panel with only a serving column, such as a US Nutrition Facts label.
            guard let size, 5...500 ~= size.0 else { return nil }
            (portion, scale) = (size, 100 / size.0)
            basis = size.1 == "ml" ? "100ml" : "100g"
            rank = 0
            checks.append("Converted from a \(short(size.0)) \(size.1) serving.")
        }
        let typical = rank.flatMap { r in median(pairs.filter { $0.count > r }.map { $0[r].x }) }

        func pick(_ found: [Number]) -> Number? {
            guard found.count > 1, let rank else {
                if multi, let typical, abs(found[0].x - typical) > 0.12 * spread { return nil }
                return found[0]
            }
            if let typical { return found.min { abs($0.x - typical) < abs($1.x - typical) } }
            return found[min(rank, found.count - 1)]
        }

        let printed = table.found.joined().filter { Self.grams.contains($0.unit) }.map(\.raw)
        let fine = printed.filter(Self.hundredths.matches).count
        let tenths = printed.count >= 2 && Double(fine) <= Double(printed.count) / 4
        var names: [Nutrient] = [], options: [Nutrient: [(Double, Double)]] = [:], regions: [Nutrient: Row] = [:]
        for name in table.keys {
            let (row, found) = table.cells[name]!
            guard let n = pick(found) else { continue }
            var value = Self.milligrams.contains(n.unit) ? n.value / 1000 : n.value
            var key = name
            if key == "sodium" {
                if table.cells["salt"] != nil { continue }
                (key, value) = ("salt", value * 2.5)
            }
            guard let nutrient = Nutrient(rawValue: key) else { continue }
            var choices = [(value, 0.0)]
            let peers = found.filter(\.gramLike)
            if n.unit.isEmpty, n.raw.count >= 2, "96".contains(n.raw.last!) {
                // Text recognition often reads the gram suffix as 9.
                let cut = String(n.raw.dropLast()).trimmingCharacters(in: CharacterSet(charactersIn: ".,"))
                if let shorter = Double(cut.replacingOccurrences(of: ",", with: ".")) {
                    choices.append((shorter, 0.15))
                    // The other rows print one decimal, so the second one is the suffix.
                    if tenths && Self.suffix.matches(n.raw) { choices = [(shorter, 0), (value, 0.15)] }
                }
            }
            if !n.raw.contains("."), !n.raw.contains(","), n.value >= 10 { choices.append((value / 10, 0.4)) }
            if let ratio, ratio != 0, let rank, peers.count >= 2, peers.prefix(2).contains(n) {
                // The serving column repeats each value at a known ratio.
                let other = peers[1 - rank].value
                let twin = rank == 0 ? other / ratio : other * ratio
                choices = choices.map { ($0.0, $0.1 + (abs($0.0 - twin) > max(0.3, 0.15 * max($0.0, twin)) ? 0.6 : 0)) }
            }
            let possible = choices.map { ($0.0 * scale, $0.1) }.filter { $0.0 <= 100.5 }
            if !possible.isEmpty {
                if options[nutrient] == nil { names.append(nutrient) }
                (options[nutrient], regions[nutrient]) = (possible, row)
            }
        }
        if names.isEmpty { return nil }

        // Energy: prefer a kcal and kJ pair that agree.
        let all = extra.flatMap { e in e.1.map { (e.0, $0) } }
        let kcals = all.filter { $0.1.unit == "kcal" }, kjs = all.filter { $0.1.unit == "kj" }
        let limit = 950 / scale
        var target: Number?
        if let typical, multi, kcals.count >= 2 {
            target = kcals.min { abs($0.1.x - typical) < abs($1.1.x - typical) }?.1
        }
        let matched = kcals.first { k in kjs.contains { abs($0.1.value - 4.184 * k.1.value) <= max(6, 0.04 * $0.1.value) } }
        var pool: [(Row?, Double?, Double)] = kcals.filter { $0.1.value <= limit }.map { ($0.0, $0.1.value * scale, 0) }
        pool += kjs.filter { $0.1.value / 4.184 <= limit }.map { ($0.0, $0.1.value / 4.184 * scale, 0.05) }
        if pool.isEmpty { pool = [(nil, nil, 0)] }
        let preferred = target ?? matched?.1

        // Constraint decoding: choose the reading with the smallest energy residual.
        func mass(_ v: Facts) -> Double { [.fat, .carbs, .protein, .salt].reduce(0) { $0 + (v[$1] ?? 0) } }
        var best: (Double, Facts, Row?, Double?, [Int])?
        var index = [Int](repeating: 0, count: names.count)
        search: for _ in 0..<512 {
            var values: Facts = [:], cost = 0.0
            for (n, i) in zip(names, index) {
                values[n] = options[n]![i].0
                cost += options[n]![i].1
            }
            if values[.satfat] ?? 0 > (values[.fat] ?? 100) + 0.1 { cost += 1 }
            if values[.sugar] ?? 0 > (values[.carbs] ?? 100) + 0.1 { cost += 1 }
            if mass(values) > 103 { cost += 2 }
            let guess = estimate(values)
            for (row, energy, penalty) in pool {
                var total = cost + penalty
                if let energy, let guess { total += min(2, 4 * abs(guess - energy) / max(energy, 40)) }
                if let preferred, let energy, abs(energy - preferred.value * scale) > 0.5 {
                    total += target != nil ? 0.6 : 0.3
                }
                if best == nil || total < best!.0 { best = (total, values, row, energy, index) }
            }
            for place in names.indices.reversed() {
                index[place] += 1
                if index[place] < options[names[place]]!.count { continue search }
                index[place] = 0
            }
            break
        }
        var values = best!.1
        let kcal = best!.3
        if mass(values) > 103 { return nil }
        if let kcal { (values[.kcal], regions[.kcal]) = (kcal, best!.2) }
        // Known nutrients alone may not exceed the printed energy. Such a reading is wrong
        // somewhere, and no single row shows where, so keep only the energy.
        let least = 9 * max(values[.fat] ?? 0, values[.satfat] ?? 0)
            + 4 * (max(values[.carbs] ?? 0, values[.sugar] ?? 0) + (values[.protein] ?? 0))
        if let kcal, least > 1.25 * kcal + 25 {
            values = [.kcal: kcal]
            checks.append("The other values contradict the printed energy, so they are left out.")
        }
        let guess = estimate(values)
        var balanced = false
        if let guess, let kcal {
            balanced = abs(guess - kcal) <= max(15, 0.12 * max(kcal, guess))
            checks.insert(balanced ? "Fat, carbohydrate and protein add up to the printed energy."
                : "Energy does not match the macronutrients. Check each value.", at: 0)
        }
        let consistent = kcal.map { k in
            kjs.contains { abs($0.1.value * scale - 4.184 * k) <= max(6 * scale, 0.04 * $0.1.value * scale) }
        } ?? false
        var out = Reading()
        for (key, value) in values {
            let macro = [.fat, .carbs, .protein].contains(key)
            var score = 0.6
            if balanced && (macro || key == .kcal) { score = 0.95 }
            else if key == .kcal && consistent { score = 0.9 }
            else if balanced { score = 0.8 }
            else if guess != nil && kcal != nil && (macro || key == .kcal) { score = 0.35 }
            if key == .salt && value > 8 && !balanced { score = 0.35 }
            for (part, whole) in [(Nutrient.satfat, Nutrient.fat), (.sugar, .carbs)]
            where (key == part || key == whole) && values[part] ?? 0 > (values[whole] ?? 100) + 0.1 { score = 0.35 }
            // Too small to be confirmed by the energy sum.
            if balanced, macro, let kcal, value * (key == .fat ? 9 : 4) < 0.12 * kcal { score = 0.8 }
            if let i = names.firstIndex(of: key), options[key]![best!.4[i]].1 > 0 { score = min(score, 0.7) }
            guard value <= key.ceiling else { continue }
            // Formatting rounds the exact binary value, as Python does.
            out.facts[key] = Double(String(format: portion != nil || key == .salt ? "%.2f" : "%.3f", value))
            out.confidence[key] = score
        }
        if out.facts.isEmpty { return nil }
        for key in Nutrient.allCases where out.facts[key] != nil {
            guard let row = regions[key], !row.isEmpty else { continue }
            let xs = row.flatMap { w in stride(from: 0, to: 8, by: 2).map { w.quad[$0] } }
            let ys = row.flatMap { w in stride(from: 1, to: 8, by: 2).map { w.quad[$0] } }
            out.regions.append(Region(key: key.rawValue, box: [xs.min()!, ys.min()!, xs.max()!, ys.max()!]))
        }
        (out.basis, out.checks, out.balanced) = (basis!, checks, balanced)
        out.portion = portion.map { "\(short($0.0)) \($0.1)" }
        return out
    }
}

/// A number without a useless ".0".
func short(_ value: Double, digits: Int = 2) -> String {
    value.formatted(.number.precision(.fractionLength(0...digits)).grouping(.never).locale(Locale(identifier: "en_US")))
}
