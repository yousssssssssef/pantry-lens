import SwiftUI

struct ProductView: View {
    @Environment(Pantry.self) private var pantry
    @Environment(Community.self) private var community
    let product: Product, open: (Product) -> Void, edit: (Product) -> Void
    @State private var portion = 100.0
    @State private var better: [Product] = []

    /// The saved version, so that an edit shows at once.
    private var p: Product {
        // An entry opened from another country stays that entry.
        if product.origin == .shared { return community.current(product) ?? product }
        return pantry.mine.first { $0.key == product.key } ?? product
    }
    private var unit: String { p.basis == "100ml" ? "ml" : "g" }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                photos
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(p.name).font(.display(30, .largeTitle)).accessibilityAddTraits(.isHeader)
                        if !p.subtitle.isEmpty { Text(p.subtitle).foregroundStyle(Color.muted) }
                    }
                    Spacer(minLength: 12)
                    if !p.nutriscore.isEmpty { Score(grade: p.nutriscore) }
                }
                origin
                warnings
                nutrition
                facts
                if !better.isEmpty {
                    Text("Better Nutri-Score").font(.display(22, .title2)).accessibilityAddTraits(.isHeader)
                    ForEach(better) { b in Button { open(b) } label: { ProductRow(product: b) } }
                }
                Text("Check the package for current nutrition and allergen information.").font(.footnote).foregroundStyle(Color.muted)
            }
            .padding(20)
        }
        .foregroundStyle(Color.ink).background(Color.paper)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if p.origin != .generic { Button(p.origin == .mine || community.mayEdit(p) ? "Edit" : "Correct") { edit(p) } }
        }
        .task {
            pantry.remember(p)
            // Start at the printed serving when it is plain, for example "30 g".
            if let m = Pattern(#"(\d+(?:[.,]\d+)?)\s*(?:g|ml)\b"#).first(p.serving.lowercased()),
               let size = p.serving.lowercased().part(m.range(at: 1)).flatMap({ Double($0.replacingOccurrences(of: ",", with: ".")) }),
               5...500 ~= size { portion = size }
            better = await pantry.alternatives(to: p)
        }
    }

    @ViewBuilder private var photos: some View {
        let kinds = [("front", "Front"), ("back", "Ingredients"), ("panel", "Nutrition")].filter { p.photos[$0.0] != nil }
        let own = p.origin == .mine ? pantry.photo(of: p) : nil
        if own != nil || !kinds.isEmpty {
            TabView {
                if let own { Image(uiImage: own).resizable().scaledToFit().padding(.bottom, 40).accessibilityLabel("Your photo") }
                ForEach(kinds, id: \.0) { kind, title in
                    Group {
                        if p.origin == .shared, let side = Side(rawValue: kind) { SharedPhoto(product: p, side: side) }
                        else {
                            AsyncImage(url: OpenFoodFacts.photo(p, kind)) { phase in
                                if let image = phase.image { image.resizable().scaledToFit() }
                                else if phase.error != nil {
                                    Label("Photo unavailable", systemImage: "wifi.slash").foregroundStyle(Color.muted)
                                } else { ProgressView() }
                            }
                        }
                    }
                    .padding(.bottom, 40).frame(maxWidth: .infinity, maxHeight: .infinity).accessibilityLabel("\(title) photo")
                    .overlay(alignment: .topLeading) { Text(title).font(.caption.weight(.semibold)).padding(6).background(.white.opacity(0.9), in: .capsule) }
                }
            }
            .tabViewStyle(.page).indexViewStyle(.page(backgroundDisplayMode: .always))
            .frame(height: 300).padding(12).background(.white, in: .rect(cornerRadius: 22))
        }
    }

    @ViewBuilder private var origin: some View {
        if p.origin == .shared {
            if p.state == "hidden" { alert("The owner has hidden this entry. Only you and the owner can see it.", .fair) }
            else if p.state != "approved" { alert("Added by a person and not checked yet. Compare it with the package.", .fair) }
            ForEach(community.elsewhere(p), id: \.self) { other in
                Button("Show the entry from \(countryName(other.country ?? ""))") { open(other) }.fontWeight(.medium).tint(.leaf)
            }
        }
    }

    @ViewBuilder private var warnings: some View {
        let w = pantry.warnings(for: p)
        if !w.lists.isEmpty { alert("Lists \(w.lists.joined(separator: ", ")). Check the package.", .bad) }
        if !w.traces.isEmpty { alert("May contain \(w.traces.joined(separator: ", ")). Check the package.", .fair) }
        if w.lists.isEmpty && w.unknown { alert("No ingredients are recorded, so your warnings cannot be checked.", .fair) }
        if p.flags == ["source-error"] {
            alert("Open Food Facts marks this record as possibly wrong. Compare it with the package.", .fair)
        } else if !p.flags.isEmpty {
            alert("Some recorded values contradict each other. Compare them with the package.", .fair)
        }
    }
    private func alert(_ text: String, _ color: Color) -> some View {
        Label(text, systemImage: "exclamationmark.triangle.fill").font(.subheadline.weight(.medium)).foregroundStyle(color)
            .frame(maxWidth: .infinity, alignment: .leading).padding(14).background(color.opacity(0.09), in: .rect(cornerRadius: 14))
    }

    @ViewBuilder private var nutrition: some View {
        if p.facts.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                Text("No nutrition values are recorded.").foregroundStyle(Color.muted)
                Button("Add them from the package") { edit(p) }.buttonStyle(QuietButton())
            }
        } else {
            VStack(spacing: 0) {
                VStack(alignment: .leading) {
                    Text("Portion: \(short(portion, digits: 0)) \(unit)").font(.headline)
                    Slider(value: Binding(get: { portion }, set: { portion = ($0 / 5).rounded() * 5 }), in: 5...500) { Text("Portion") }
                        .accessibilityValue("\(short(portion, digits: 0)) \(unit)")
                }
                .padding(.bottom, 10)
                HStack {
                    Text("Nutrient")
                    Spacer()
                    Text("100 \(unit)").frame(width: 84, alignment: .trailing)
                    Text("Portion").frame(width: 84, alignment: .trailing)
                }
                .font(.footnote).foregroundStyle(Color.muted).padding(.vertical, 6)
                ForEach(Nutrient.allCases) { n in
                    Divider()
                    HStack {
                        VStack(alignment: .leading, spacing: 1) {
                            Text(n.title).foregroundStyle(n.isPart ? Color.muted : .ink)
                            if let v = p.facts[n], let level = pantry.rules?.level(n, v, basis: p.basis) {
                                Text(level.rawValue.capitalized).font(.caption.weight(.semibold))
                                    .foregroundStyle([Level.low: Color.good, .medium: .fair, .high: .bad][level]!)
                            }
                        }
                        .padding(.leading, n.isPart ? 14 : 0)
                        Spacer()
                        amount(p.facts[n], n).frame(width: 84, alignment: .trailing)
                        amount(p.facts[n].map { $0 * portion / 100 }, n).frame(width: 84, alignment: .trailing).fontWeight(.semibold)
                    }
                    .monospacedDigit().padding(.vertical, 9).accessibilityElement(children: .combine)
                }
            }
            .padding(16).background(.white, in: .rect(cornerRadius: 22))
        }
    }
    private func amount(_ v: Double?, _ n: Nutrient) -> Text {
        guard let v else { return Text("–").foregroundStyle(Color.muted) }
        return Text("\(short(v, digits: n == .kcal ? 0 : v < 1 ? 2 : 1)) \(n.unit)")
    }

    @ViewBuilder private var facts: some View {
        let allergens = pantry.allergens(of: p)
        VStack(alignment: .leading, spacing: 14) {
            fact("Allergens", allergens.isEmpty ? "None recorded. This does not prove that the food is free of them." : allergens.joined(separator: ", "), strong: !allergens.isEmpty)
            if !p.traces.isEmpty { fact("May contain", p.traces.joined(separator: ", ")) }
            if !p.ingredients.isEmpty { fact("Ingredients", p.ingredients) }
            if !p.additives.isEmpty { fact("Additives", p.additives.joined(separator: ", ")) }
            if let nova = p.nova { fact("Processing", "NOVA group \(nova) of 4") }
            if p.basisInferred { fact("Unit", "Per \(p.basis), inferred from the pack size") }
            if p.origin != .generic { fact("Barcode", p.code) }
            fact("Source", source)
        }
    }
    private func fact(_ title: String, _ text: String, strong: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.footnote).foregroundStyle(Color.muted)
            Text(text).fontWeight(strong ? .semibold : .regular).textSelection(.enabled)
        }
    }
    private var source: String {
        let date = Date(timeIntervalSince1970: Double(p.modified)).formatted(date: .abbreviated, time: .omitted)
        return switch p.origin {
        case .mine: "You, saved \(date)"
        case .shared: "Added by a person in \(countryName(p.country ?? "")), changed \(date)"
        case .generic: "USDA FoodData Central"
        case .online: "Open Food Facts, loaded online, updated \(date)"
        case .catalog: "Open Food Facts, updated \(date)"
        }
    }
}
