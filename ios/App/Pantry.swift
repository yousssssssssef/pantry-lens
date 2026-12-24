import Observation
import OSLog
import SwiftUI

private let log = Logger(subsystem: "PantryLens", category: "reader")

/// The catalog, the person's own products and their settings. These stay on the phone. `community` holds what people share.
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
    let community = Community()
    @ObservationIgnored private var readers: PhotoReader?
    private let folder = URL.applicationSupportDirectory.appending(path: "Pantry")

    func open() async {
        guard catalog == nil else { return }
        try? FileManager.default.createDirectory(at: folder.appending(path: "photos"), withIntermediateDirectories: true)
        mine = load("mine")
        recent = load("recent")
        community.open()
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

    /// Own products first, then those people added, then the offline catalog, then the Mac's newest entries and Open Food Facts.
    func find(_ code: String) async -> Finding {
        let key = Product.key(code)
        if let own = mine.first(where: { $0.key == key }) { return .product(own) }
        if let shared = community.find(code) { return .product(shared) }
        if let catalog, let known = await Task.detached(priority: .userInitiated, operation: { catalog.lookup(code) }).value {
            return .product(known)
        }
        async let online = OpenFoodFacts.find(code)
        if await community.refresh(), let shared = community.find(code) { return .product(shared) }
        return await online
    }

    func search(_ text: String) async -> [Product] {
        let words = normalize(text).split(separator: " ")
        let own = mine.filter { p in
            let name = normalize(p.name + " " + p.brand)
            return !words.isEmpty && words.allSatisfy { name.contains($0) }
        }
        let kept = Set(own.map(\.key))
        let mixed = own + community.search(text).filter { !kept.contains($0.key) }
        guard let catalog else { return mixed }
        let found = await Task.detached(priority: .userInitiated) { catalog.search(text, completing: true) }.value
        let first = Set(mixed.map(\.key))
        return mixed + found.filter { !first.contains($0.key) }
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

    func interpret(_ r: PhotoResult?, label: Bool, glimpsed: Bool) async -> Finding {
        await .about(r, labelOnly: label, glimpsed: glimpsed, find: { await self.find($0) }, search: { await self.search($0) })
    }

    // MARK: Saved data

    func remember(_ p: Product) {
        recent.removeAll { $0.key == p.key }
        recent.insert(p, at: 0)
        recent = Array(recent.prefix(12))
        save(recent, "recent")
    }
    func forget(_ p: Product) { recent.removeAll { $0.key == p.key }; save(recent, "recent") }
    func clearRecent() { recent = []; save(recent, "recent") }

    @discardableResult
    func keep(_ product: Product, photo: UIImage?) -> Bool {
        var p = product
        // The photos of a shared product stay on the Mac.
        if p.origin == .shared { (p.photos, p.country, p.state, p.revision) = ([:], nil, nil, nil) }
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
