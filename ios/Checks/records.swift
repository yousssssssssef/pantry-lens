// Products that people add: what the phone understands from the Mac, and what it sends back.
import Foundation

func sharedFailures(countries: String, items: Data, reading: Data, link: String) -> [String] {
    var failures: [String] = []
    func check(_ name: String, _ ok: Bool) { if !ok { failures.append(name) } }

    check("countries equal places.py", countryCodes.sorted().joined(separator: " ") == countries)

    let good = MacLink(link)
    check("the Mac's own link", good != nil && good?.base.host() == "mac.local" && good?.base.port == 8743)
    let secret = link.split(separator: "#").last.map(String.init) ?? ""
    for host in ["https://192.168.1.4:8743", "https://10.0.0.2:1"] { check("accepts \(host)", MacLink("\(host)/#\(secret)") != nil) }
    for host in ["http://mac.local", "https://example.com", "https://mac.local.example.com", "https://8.8.8.8", "https://172.32.0.1", "https://x@mac.local", "https://192.168.1"] {
        check("refuses \(host)", MacLink("\(host)/#\(secret)") == nil)
    }
    check("refuses a link without a fingerprint", MacLink(String(link.prefix { $0 != "&" })) == nil)

    let list = Product.sharedList(items) ?? []
    check("both entries are read", list.count == 2)
    check("the person's country opens first", Product.best(list, home: "EG").first?.country == "EG" && Product.best(list, home: "SA").first?.country == "SA")
    check("one result per barcode", Product.best(list, home: "").count == 1)
    check("a checked entry comes before a newer one", Product.best(list, home: "").first?.state == "approved")
    if let p = list.first(where: { $0.country == "EG" }) {
        check("values and photos", p.facts[.sugar] == 4 && p.facts[.fiber] == nil && p.photos["front"] == "own" && p.origin == .shared)
        let copy = try? JSONDecoder().decode(Product.self, from: JSONEncoder().encode(p))
        check("survives a copy on the phone", copy == p)
    }
    // Written by the version before shared products.
    let old = """
    {"code":"3017620422003","name":"Tea","brand":"","quantity":"","category":"","basis":"100g","basisInferred":false,"facts":{"kcal":5,"salt":0.1},"serving":"",
     "ingredients":"","allergens":[],"traces":[],"additives":[],"nutriscore":"","photos":{},"flags":[],"modified":1,"origin":"mine"}
    """
    check("files of the earlier version stay readable", (try? JSONDecoder().decode(Product.self, from: Data(old.utf8)))?.name == "Tea")

    if let r = PackReading(reading) {
        check("reading: product", r.product.name == "Halva" && r.product.basis == "100g" && r.product.facts[.kcal] == 530 && r.product.facts[.salt] == nil)
        check("reading: trust and outline", r.confidence[.kcal] == 0.95 && r.regions.first?.box.count == 4)
        check("reading: notes", r.doubtful && r.notes.contains { $0.contains("ingredients") })
    } else { failures.append("reading") }
    check("an error page is not a reading", PackReading(Data("<html>".utf8)) == nil)
    return failures
}
