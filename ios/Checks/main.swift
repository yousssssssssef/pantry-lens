// Compares the Swift core with the Python app. Run through ios/Checks/run.py.
import Foundation

struct Case: Codable { var words: [Glyphs], width, height: Double }
struct Answer: Codable {
    var facts: [String: Double], basis: String, confidence: [String: Double], checks: [String], ms: Double
    init(_ r: Reading, _ ms: Double) {
        facts = Dictionary(uniqueKeysWithValues: r.facts.map { ($0.key.rawValue, $0.value) })
        confidence = Dictionary(uniqueKeysWithValues: r.confidence.map { ($0.key.rawValue, $0.value) })
        (basis, checks, self.ms) = (r.basis, r.checks, ms)
    }
}

func timed<T>(_ work: () throws -> T) rethrows -> (T, Double) {
    let start = Date()
    let value = try work()
    return (value, Date().timeIntervalSince(start) * 1000)
}
func load<T: Decodable>(_ path: String) throws -> T {
    try JSONDecoder().decode(T.self, from: Data(contentsOf: URL(fileURLWithPath: path)))
}
func emit(_ value: some Encodable) throws { FileHandle.standardOutput.write(try JSONEncoder().encode(value)) }

let arguments = CommandLine.arguments
let resources = URL(fileURLWithPath: arguments[2])
let rules = try Rules(resources.appendingPathComponent("rules.json"))
let parser = NutritionParser(rules: rules)
switch arguments[1] {
case "parse":
    let cases: [Case] = try load(arguments[3])
    try emit(cases.map { c in
        let (r, ms) = timed { parser.parse(c.words, width: c.width, height: c.height) }
        return Answer(r, ms)
    })
case "photos":
    let paths: [String] = try load(arguments[3])
    let reader = PhotoReader(parser: parser)
    try emit(try paths.map { path in
        try autoreleasepool {
            let (r, ms) = try timed {
                try PhotoReader.image(Data(contentsOf: URL(fileURLWithPath: path))).map { try reader.read($0, labelOnly: true) }
            }
            return Answer(r?.reading ?? Reading(), ms)
        }
    })
case "barcodes":
    let paths: [String] = try load(arguments[3])
    let reader = PhotoReader(parser: parser)
    try emit(try paths.map { path in
        try autoreleasepool {
            try PhotoReader.image(Data(contentsOf: URL(fileURLWithPath: path))).map { try reader.read($0) }?.barcode ?? ""
        }
    })
case "text":
    let texts: [String] = try load(arguments[3])
    try emit(texts.map { [normalize($0), rules.allergens(in: $0).joined(separator: ",")] })
case "search":
    let catalog = try Catalog(resources.appendingPathComponent("catalog.sqlite3"), rules: rules)
    let queries: [String] = try load(arguments[3])
    _ = catalog.search("warm up")
    struct Hit: Codable { var codes: [[String]], ms: Double }
    try emit(queries.map { q in
        let (r, ms) = timed { catalog.search(q, limit: 10) }
        return Hit(codes: r.map { [$0.code, $0.name, $0.brand] }, ms: ms)
    })
case "lookup":
    let catalog = try Catalog(resources.appendingPathComponent("catalog.sqlite3"), rules: rules)
    let codes: [String] = try load(arguments[3])
    try emit(codes.map { catalog.lookup($0)?.code ?? "" })
case "scan":
    try emit(await scanFailures(PhotoReader(parser: parser)))
case "shared":
    let answers: [String] = try load(arguments[3])
    try emit(sharedFailures(countries: answers[0], items: Data(answers[1].utf8), reading: Data(answers[2].utf8), link: answers[3]))
case "entry":
    // The form a phone would send for each record, for the Python side to validate.
    let texts: [String] = try load(arguments[3])
    try emit((Product.sharedList(Data(texts[0].utf8)) ?? []).map { String(decoding: $0.entry(country: $0.country!)!, as: UTF8.self) })
default: fatalError("unknown check")
}
