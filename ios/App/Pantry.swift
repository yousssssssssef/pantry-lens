import Observation
import OSLog
import SwiftUI

private let log = Logger(subsystem: "PantryLens", category: "reader")

/// What one scan led to.
enum Finding {
    case product(Product)
    case unknown(code: String, note: String)
    case matches(String, [Product])
    case label(PhotoResult)
    case nothing(String)
}

/// The catalog, the person's own products and their settings. Everything stays on the phone.
@MainActor @Observable
final class Pantry {
    private(set) var catalog: Catalog?
    private(set) var rules: Rules?
    private(set) var problem: String?
    private(set) var mine: [Product] = []
    private(set) var recent: [Product] = []
    var avoid = UserDefaults.standard.string(forKey: "avoid") ?? "" {
        didSet { UserDefaults.standard.set(avoid, forKey: "avoid") }
    }
    @ObservationIgnored private var readers: PhotoReader?
    private let folder = URL.applicationSupportDirectory.appending(path: "Pantry")

    func open() async {
        guard catalog == nil else { return }
        try? FileManager.default.createDirectory(at: folder.appending(path: "photos"), withIntermediateDirectories: true)
        mine = load("mine")
        recent = load("recent")
        do {
            (rules, catalog) = try await Task.detached(priority: .userInitiated) {
                guard let words = Bundle.main.url(forResource: "rules", withExtension: "json"),
                      let data = Bundle.main.url(forResource: "catalog", withExtension: "sqlite3")
                else { throw Catalog.Failure(message: "The app was built without its product catalog.") }
                let rules = try Rules(words)
                return (rules, try Catalog(data, rules: rules))
            }.value
            readers = rules.map { PhotoReader(parser: NutritionParser(rules: $0)) }
        } catch {
            problem = (error as? Catalog.Failure)?.message ?? error.localizedDescription
        }
    }

    // MARK: Finding products

    /// Own products first, then the offline catalog, then Open Food Facts.
    func find(_ code: String) async -> Finding {
        let key = Product.key(code)
        if let own = mine.first(where: { $0.key == key }) { return .product(own) }
        if let known = catalog?.lookup(code) { return .product(known) }
        do {
            if let online = try await OpenFoodFacts.product(code) { return .product(online) }
            return .unknown(code: code, note: "This barcode is not in the public catalog. You can add the product from its label.")
        } catch {
            return .unknown(code: code, note: "This barcode is not in the offline catalog, and Open Food Facts could not be reached.")
        }
    }

    func search(_ text: String) async -> [Product] {
        let digits = western(text).filter(\.isNumber)
        if validCode(digits), text.allSatisfy({ $0.isNumber || " -".contains($0) }) {
            if case .product(let p) = await find(digits) { return [p] }
            return []
        }
        let words = normalize(text).split(separator: " ")
        let own = mine.filter { p in
            let name = normalize(p.name + " " + p.brand)
            return !words.isEmpty && words.allSatisfy { name.contains($0) }
        }
        guard let catalog else { return own }
        let found = await Task.detached(priority: .userInitiated) { catalog.search(text, completing: true) }.value
        let kept = Set(own.map(\.key))
        return own + found.filter { !kept.contains($0.key) }
    }

    func alternatives(to p: Product) async -> [Product] {
        guard let catalog else { return [] }
        return await Task.detached { catalog.alternatives(to: p) }.value
    }

    /// Read a photo on the phone. `label` skips the barcode answer.
    func read(_ image: CGImage, label: Bool) async -> PhotoResult? {
        guard let readers else { return nil }
        return await Task.detached(priority: .userInitiated) {
            do { return try readers.read(image, labelOnly: label) } catch {
                log.error("Reading failed: \(error.localizedDescription, privacy: .public)")
                return nil
            }
        }.value
    }

    func interpret(_ r: PhotoResult) async -> Finding {
        if r.several { return .nothing("Several barcodes are visible. Photograph one product.") }
        if let code = r.barcode { return await find(code) }
        if !r.reading.facts.isEmpty { return .label(r) }
        if r.tiny { return .nothing("The barcode is too small to read safely. Move closer.") }
        if !r.headline.isEmpty {
            let found = await search(r.headline)
            if !found.isEmpty { return .matches(r.headline, Array(found.prefix(6))) }
        }
        return .nothing("No barcode or nutrition label was found. Move closer and add light.")
    }

    // MARK: Saved data

    func remember(_ p: Product) {
        recent.removeAll { $0.key == p.key }
        recent.insert(p, at: 0)
        recent = Array(recent.prefix(12))
        save(recent, "recent")
    }
    func clearRecent() { recent = []; save(recent, "recent") }

    @discardableResult
    func keep(_ product: Product, photo: UIImage?) -> Bool {
        var p = product
        p.origin = .mine
        p.modified = Int(Date().timeIntervalSince1970)
        if let photo, let data = photo.smaller(900).jpegData(compressionQuality: 0.85) {
            // Drawing the image again removes location and camera details.
            guard (try? data.write(to: photoURL(p.key), options: [.atomic, .completeFileProtection])) != nil else { return false }
        }
        let next = [p] + mine.filter { $0.key != p.key }
        guard save(next, "mine") else { return false }
        mine = next
        if let i = recent.firstIndex(where: { $0.key == p.key }) { recent[i] = p; save(recent, "recent") }
        return true
    }
    func delete(_ p: Product) {
        mine.removeAll { $0.key == p.key }
        recent.removeAll { $0.key == p.key }
        save(mine, "mine")
        save(recent, "recent")
        try? FileManager.default.removeItem(at: photoURL(p.key))
    }
    func isMine(_ p: Product) -> Bool { mine.contains { $0.key == p.key } }
    func photo(of p: Product) -> UIImage? { UIImage(contentsOfFile: photoURL(p.key).path) }
    private func photoURL(_ key: String) -> URL { folder.appending(path: "photos/\(key).jpg") }

    private func load(_ name: String) -> [Product] {
        let url = folder.appending(path: name + ".json")
        guard let data = try? Data(contentsOf: url) else { return [] }
        if let items = try? JSONDecoder().decode([Product].self, from: data) { return items }
        // Never overwrite a file that this version cannot read.
        try? FileManager.default.moveItem(at: url, to: folder.appending(path: "\(name)-unreadable-\(Int(Date().timeIntervalSince1970)).json"))
        return []
    }
    @discardableResult
    private func save(_ items: [Product], _ name: String) -> Bool {
        guard let data = try? JSONEncoder().encode(items) else { return false }
        return (try? data.write(to: folder.appending(path: name + ".json"), options: [.atomic, .completeFileProtection])) != nil
    }

    // MARK: Warnings

    /// Declared allergens plus those the ingredient text names.
    func allergens(of p: Product) -> [String] {
        let named = rules?.allergens(in: p.ingredients) ?? []
        return p.allergens + named.filter { !p.allergens.contains($0) }
    }

    /// The person's own warning words that this product lists or may contain.
    func warnings(for p: Product) -> (lists: [String], traces: [String], unknown: Bool) {
        let terms = avoid.split(whereSeparator: { ",،\n".contains($0) }).map { normalize(String($0)) }.filter { $0.count > 1 }
        guard !terms.isEmpty else { return ([], [], false) }
        func named(_ term: String, in text: String) -> Bool {
            if normalize(text).contains(term) { return true }
            // "milk" must also find whey and butter.
            guard let rules else { return false }
            return !Set(rules.allergens(in: term)).isDisjoint(with: rules.allergens(in: text))
        }
        let main = ([p.ingredients] + allergens(of: p) + p.additives).joined(separator: ", ")
        let trace = p.traces.joined(separator: ", ")
        let lists = terms.filter { named($0, in: main) }
        let maybe = terms.filter { !lists.contains($0) && named($0, in: trace) }
        return (lists, maybe, p.ingredients.isEmpty)
    }
}

extension UIImage {
    func smaller(_ side: CGFloat) -> UIImage {
        let scale = min(1, side / max(size.width, size.height))
        let target = CGSize(width: size.width * scale, height: size.height * scale)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        return UIGraphicsImageRenderer(size: target, format: format).image { _ in draw(in: CGRect(origin: .zero, size: target)) }
    }
}
