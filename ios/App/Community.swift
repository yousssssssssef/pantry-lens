import CryptoKit
import Observation
import OSLog
import SwiftUI

private let log = Logger(subsystem: "PantryLens", category: "community")

/// One package that waits to be read and added. Its photos are kept on the phone until then.
struct Pack: Codable, Identifiable, Hashable {
    var id = UUID()
    var code = "", country = "", created = Date()
}

/// The connection to the person's Mac, and the products that people added for everyone.
/// The products are copied to the phone, so they are found in a shop as well.
@MainActor @Observable
final class Community {
    struct Problem: LocalizedError {
        /// The Mac could not be reached, so trying again at home helps.
        var away = false
        let errorDescription: String?
        static let unreachable = Problem(away: true, errorDescription: "Your Mac cannot be reached. Open “Start Pantry Lens for Phones” on it and join the same Wi-Fi.")
        static let signedOut = Problem(errorDescription: "This phone is no longer connected. Connect it again with a new code from the Mac.")
    }
    private struct Connection: Codable { var base: URL, pin: String, session: String }

    private var connection: Connection? { didSet { session = nil } }
    private(set) var entries: [Product] = []
    /// What this person added, hidden and unchecked entries included.
    private(set) var given: [Product] = []
    private(set) var waiting: [Pack] = []
    private(set) var updated = UserDefaults.standard.object(forKey: "shared.updated") as? Date
    private(set) var name = UserDefaults.standard.string(forKey: "shared.name") ?? ""
    private(set) var owner = UserDefaults.standard.bool(forKey: "shared.owner")
    /// Chosen by the person. The phone's own region is often another country, and a wrong one would misfile products.
    var country = UserDefaults.standard.string(forKey: "country") ?? "" {
        didSet { UserDefaults.standard.set(country, forKey: "country") }
    }
    @ObservationIgnored private var session: URLSession?
    @ObservationIgnored private var refreshing: Task<Bool, Never>?
    @ObservationIgnored private var failed = Date.distantPast
    @ObservationIgnored private let pictures = NSCache<NSString, UIImage>()
    private let folder = URL.applicationSupportDirectory.appending(path: "Pantry")
    private let cache = URL.cachesDirectory.appending(path: "shared")

    var connected: Bool { connection != nil }
    var host: String { connection?.base.host() ?? "" }

    func open() {
        for f in [folder.appending(path: "waiting"), cache] { try? FileManager.default.createDirectory(at: f, withIntermediateDirectories: true) }
        connection = Keychain.load().flatMap { try? JSONDecoder().decode(Connection.self, from: $0) }
        (entries, given) = (load("shared"), load("given"))
        waiting = ((try? FileManager.default.contentsOfDirectory(at: folder.appending(path: "waiting"), includingPropertiesForKeys: nil)) ?? [])
            .compactMap { try? JSONDecoder().decode(Pack.self, from: Data(contentsOf: $0.appending(path: "pack.json"))) }
            .sorted { $0.created > $1.created }
    }

    // MARK: Connecting

    func join(_ link: MacLink) async throws {
        var new = Connection(base: link.base, pin: link.pin, session: connection?.base == link.base ? connection!.session : "")
        let door = Self.door(link.pin)
        defer { door.finishTasksAndInvalidate() }
        var request = URLRequest(url: link.base.appending(path: "api/session"), timeoutInterval: 12)
        request.httpMethod = "POST"
        request.httpBody = try JSONSerialization.data(withJSONObject: ["token": link.token])
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let (_, response) = try await Self.send(request, new, through: door)
        let cookie = response.value(forHTTPHeaderField: "Set-Cookie") ?? ""
        guard let value = cookie.split(separator: ";").first?.split(separator: "=", maxSplits: 1).last, cookie.hasPrefix(Self.cookie + "=")
        else { throw Problem(errorDescription: "The Mac gave an unexpected answer.") }
        new.session = String(value)
        guard let data = try? JSONEncoder().encode(new), Keychain.save(data) else { throw Problem(errorDescription: "The connection could not be saved on this phone.") }
        forget()
        _ = Keychain.save(data)
        connection = new
        await refresh(force: true)
    }

    func leave() async {
        _ = try? await call("DELETE", "api/session", wait: 4)
        forget()
    }

    /// Removes the connection and the copies. Photos that wait stay.
    private func forget() {
        Keychain.delete()
        (connection, entries, given, updated, name, owner) = (nil, [], [], nil, "", false)
        for key in ["shared.updated", "shared.name", "shared.owner"] { UserDefaults.standard.removeObject(forKey: key) }
        save(entries, "shared")
        save(given, "given")
        pictures.removeAllObjects()
        try? FileManager.default.removeItem(at: cache)
        try? FileManager.default.createDirectory(at: cache, withIntermediateDirectories: true)
    }

    // MARK: Talking to the Mac

    private static let cookie = "__Host-lens"

    /// Accepts only a server whose certificate comes from the paired Mac's own authority.
    private final class Pin: NSObject, URLSessionDelegate {
        let pin: String
        init(_ pin: String) { self.pin = pin }
        func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge) async -> (URLSession.AuthChallengeDisposition, URLCredential?) {
            guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust, let trust = challenge.protectionSpace.serverTrust,
                  let authority = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first(where: {
                      SHA256.hash(data: SecCertificateCopyData($0) as Data).map { String(format: "%02x", $0) }.joined() == pin
                  }) else { return (.cancelAuthenticationChallenge, nil) }
            // The name and the dates are still checked, against this one authority.
            SecTrustSetAnchorCertificates(trust, [authority] as CFArray)
            SecTrustSetAnchorCertificatesOnly(trust, true)
            return SecTrustEvaluateWithError(trust, nil) ? (.useCredential, URLCredential(trust: trust)) : (.cancelAuthenticationChallenge, nil)
        }
    }

    private static func door(_ pin: String) -> URLSession {
        let c = URLSessionConfiguration.ephemeral
        c.httpShouldSetCookies = false
        c.httpCookieAcceptPolicy = .never
        c.httpAdditionalHeaders = ["User-Agent": "Pantry Lens for iPhone"]
        return URLSession(configuration: c, delegate: Pin(pin), delegateQueue: nil)
    }

    private static func send(_ request: URLRequest, _ c: Connection, through door: URLSession) async throws -> (Data, HTTPURLResponse) {
        var request = request
        if !c.session.isEmpty { request.setValue("\(cookie)=\(c.session)", forHTTPHeaderField: "Cookie") }
        let data: Data, response: URLResponse
        do { (data, response) = try await door.data(for: request) } catch {
            if Task.isCancelled { throw CancellationError() }
            log.info("The Mac did not answer: \(error.localizedDescription, privacy: .public)")
            throw Problem.unreachable
        }
        guard let http = response as? HTTPURLResponse else { throw Problem.unreachable }
        if (200..<300).contains(http.statusCode) { return (data, http) }
        if http.statusCode == 401 { throw Problem.signedOut }
        let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
        throw Problem(errorDescription: detail ?? "The Mac refused this request (\(http.statusCode)).")
    }

    private func call(_ method: String, _ path: String, query: [String: String] = [:], form: Form? = nil, wait: Double) async throws -> Data {
        guard let connection else { throw Problem.signedOut }
        let door = session ?? Self.door(connection.pin)
        session = door
        var url = connection.base.appending(path: path)
        if !query.isEmpty { url.append(queryItems: query.map { URLQueryItem(name: $0.key, value: $0.value) }) }
        var request = URLRequest(url: url, timeoutInterval: wait)
        request.httpMethod = method
        if let form {
            request.setValue("multipart/form-data; boundary=\(form.boundary)", forHTTPHeaderField: "Content-Type")
            request.httpBody = form.closed
        }
        do { return try await Self.send(request, connection, through: door).0 } catch let problem as Problem {
            // Disconnected on the Mac. The copies go as well.
            if problem.errorDescription == Problem.signedOut.errorDescription, self.connection?.session == connection.session { forget() }
            throw problem
        }
    }

    private struct Form {
        let boundary = "pantry-" + UUID().uuidString
        private var data = Data()
        mutating func add(_ name: String, _ value: Data, file: Bool) {
            data += Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\(file ? "; filename=\"\(name).jpg\"\r\nContent-Type: image/jpeg" : "")\r\n\r\n".utf8)
            data += value + Data("\r\n".utf8)
        }
        var closed: Data { data + Data("--\(boundary)--\r\n".utf8) }
    }

    // MARK: Shared products

    /// Copies the current entries to the phone. Returns whether the Mac answered.
    @discardableResult
    func refresh(force: Bool = false) async -> Bool {
        if let refreshing {
            let done = await refreshing.value
            if !force { return done }
        }
        // Away from home every lookup would otherwise wait for the Mac again.
        guard connected, force || -failed.timeIntervalSinceNow > 60, force || -(updated ?? .distantPast).timeIntervalSinceNow > 5 else { return false }
        let task = Task { () -> Bool in
            do {
                async let all = call("GET", "api/shared", wait: 5)
                async let own = call("GET", "api/contributions", wait: 5)
                async let me = call("GET", "api/session", wait: 5)
                let (a, b, c) = try await (all, own, me)
                guard connected, let entries = Product.sharedList(a), let given = Product.sharedList(b),
                      let who = try JSONSerialization.jsonObject(with: c) as? [String: Any] else { return false }
                (self.entries, self.given, updated) = (entries, given, Date())
                (name, owner) = (who["name"] as? String ?? "", who["owner"] as? Bool ?? false)
                save(entries, "shared")
                save(given, "given")
                UserDefaults.standard.set(updated, forKey: "shared.updated")
                UserDefaults.standard.set(name, forKey: "shared.name")
                UserDefaults.standard.set(owner, forKey: "shared.owner")
                failed = .distantPast
                return true
            } catch {
                failed = Date()
                return false
            }
        }
        refreshing = task
        let done = await task.value
        if refreshing == task { refreshing = nil }
        return done
    }

    func find(_ code: String) -> Product? { Product.best(entries.filter { $0.key == Product.key(code) }, home: country).first }

    /// The same barcode as sold in other countries.
    func elsewhere(_ p: Product) -> [Product] {
        p.origin == .shared ? entries.filter { $0.key == p.key && $0.country != p.country }.sorted { countryName($0.country ?? "") < countryName($1.country ?? "") } : []
    }

    func search(_ text: String) -> [Product] {
        let words = normalize(text).split(separator: " ")
        guard !words.isEmpty else { return [] }
        return Array(Product.best(entries.filter { p in
            let name = normalize(([p.name, p.brand, p.category] + (p.aliases ?? [])).joined(separator: " "))
            return words.allSatisfy { name.contains($0) }
        }, home: country).prefix(20))
    }

    /// The newest copy of an entry, also when only its author can see it.
    func current(_ p: Product) -> Product? {
        (given + entries).first { $0.key == p.key && $0.country == p.country }
    }
    func mayEdit(_ p: Product) -> Bool { p.origin == .shared && connected && (owner || given.contains { $0.key == p.key && $0.country == p.country }) }

    /// The Mac reads the photos. Nothing is saved there yet.
    func read(_ photos: [Side: Data], code: String) async throws -> PackReading {
        var form = Form()
        for (side, data) in photos { form.add(side.rawValue, data, file: true) }
        let data = try await call("POST", "api/read", query: ["barcode": code], form: form, wait: 240)
        guard let reading = PackReading(data) else { throw Problem(errorDescription: "The Mac gave an unexpected answer.") }
        return reading
    }

    /// Adds an entry, or changes the one that `p` was opened from.
    func share(_ p: Product, photos: [Side: Data] = [:], change: Bool) async throws -> Product {
        guard let country = p.country, let entry = p.entry(country: country) else { throw Problem(errorDescription: "Choose the country where you bought it.") }
        var form = Form()
        form.add("entry", entry, file: false)
        for (side, data) in photos { form.add(side.rawValue, data, file: true) }
        let data = change
            ? try await call("PUT", "api/contributions/\(p.code)/\(country)", query: ["revision": p.revision ?? ""], form: form, wait: 60)
            : try await call("POST", "api/contributions", form: form, wait: 60)
        guard let item = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["item"] as? [String: Any]
        else { throw Problem(errorDescription: "The Mac gave an unexpected answer.") }
        let saved = Product(shared: item)
        given = [saved] + given.filter { $0.key != saved.key || $0.country != saved.country }
        save(given, "given")
        await refresh(force: true)
        return saved
    }

    func delete(_ p: Product) async throws {
        _ = try await call("DELETE", "api/contributions/\(p.code)/\(p.country ?? "")", query: ["revision": p.revision ?? ""], wait: 20)
        given.removeAll { $0.key == p.key && $0.country == p.country }
        entries.removeAll { $0.key == p.key && $0.country == p.country }
        await refresh(force: true)
    }

    func photo(_ p: Product, _ side: Side) async -> UIImage? {
        guard p.photos[side.rawValue] != nil, let country = p.country else { return nil }
        let key = "\(p.key)-\(country)-\(side.rawValue)-\(p.modified)"
        if let known = pictures.object(forKey: key as NSString) { return known }
        let file = cache.appending(path: key + ".jpg")
        var data = try? Data(contentsOf: file)
        if data == nil {
            data = try? await call("GET", "api/contributions/\(p.code)/\(country)/photo/\(side.rawValue)", wait: 10)
            try? data?.write(to: file, options: .atomic)
        }
        guard let image = data.flatMap(UIImage.init) else { return nil }
        pictures.setObject(image, forKey: key as NSString)
        return image
    }

    // MARK: Photos that wait

    private func place(_ pack: Pack) -> URL { folder.appending(path: "waiting/\(pack.id.uuidString)") }

    /// Written after every photo, so that nothing is lost when the app closes.
    func keep(_ pack: Pack, _ photos: [Side: Data]) throws {
        let place = place(pack)
        let options: Data.WritingOptions = [.atomic, .completeFileProtection]
        try FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        for (side, data) in photos { try data.write(to: place.appending(path: side.rawValue + ".jpg"), options: options) }
        try JSONEncoder().encode(pack).write(to: place.appending(path: "pack.json"), options: options)
        if let i = waiting.firstIndex(where: { $0.id == pack.id }) { waiting[i] = pack } else { waiting.insert(pack, at: 0) }
    }
    func photos(of pack: Pack) -> [Side: Data] {
        Side.allCases.reduce(into: [:]) { $0[$1] = try? Data(contentsOf: place(pack).appending(path: $1.rawValue + ".jpg")) }
    }
    func discard(_ pack: Pack) {
        waiting.removeAll { $0.id == pack.id }
        try? FileManager.default.removeItem(at: place(pack))
    }

    private func load(_ name: String) -> [Product] {
        (try? JSONDecoder().decode([Product].self, from: Data(contentsOf: folder.appending(path: name + ".json")))) ?? []
    }
    private func save(_ items: [Product], _ name: String) {
        try? JSONEncoder().encode(items).write(to: folder.appending(path: name + ".json"), options: [.atomic, .completeFileProtection])
    }
}

/// Keeps the session outside backups and readable only on this phone.
private enum Keychain {
    private static let item: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: "PantryLens", kSecAttrAccount: "mac"]
    static func load() -> Data? {
        var out: CFTypeRef?
        return SecItemCopyMatching(item.merging([kSecReturnData: true]) { a, _ in a } as CFDictionary, &out) == errSecSuccess ? out as? Data : nil
    }
    static func save(_ data: Data) -> Bool {
        delete()
        return SecItemAdd(item.merging([kSecValueData: data, kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]) { a, _ in a } as CFDictionary, nil) == errSecSuccess
    }
    static func delete() { SecItemDelete(item as CFDictionary) }
}
