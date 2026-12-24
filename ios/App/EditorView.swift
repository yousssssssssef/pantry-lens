import SwiftUI

/// Values that wait for the person's review.
struct LabelDraft: Identifiable {
    let id = UUID()
    var product: Product
    var image: UIImage?
    var regions: [Region] = []
    var unsure: Set<Nutrient> = []
    var notes: [String] = []

    init(product: Product) { self.product = product }
    init(result r: PhotoResult, image: UIImage?) {
        product = Product(code: r.barcode ?? "")
        product.facts = r.reading.facts
        product.basis = r.reading.basis
        self.image = image
        apply(r)
    }
    mutating func apply(_ r: PhotoResult) {
        regions = r.regions
        unsure = Set(r.reading.confidence.filter { $0.value < 0.75 }.keys)
        notes = r.reading.checks
    }
}

/// A checkbox whose whole row responds to a tap.
struct CheckRow: ToggleStyle {
    func makeBody(configuration c: Configuration) -> some View {
        Button { c.isOn.toggle() } label: {
            HStack(spacing: 14) {
                Image(systemName: c.isOn ? "checkmark.square.fill" : "square").font(.title2).foregroundStyle(Color.leaf)
                c.label.foregroundStyle(Color.ink).multilineTextAlignment(.leading)
                Spacer(minLength: 0)
            }
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(c.isOn ? .isSelected : [])
    }
}

struct EditorView: View {
    @Environment(Pantry.self) private var pantry
    @Environment(\.dismiss) private var dismiss
    @State var draft: LabelDraft
    let done: (Product?) -> Void
    @State private var values: [Nutrient: String] = [:]
    @State private var checked = false
    @State private var error: String?
    @State private var scanning = false
    @State private var deleting = false
    @State private var ready = false

    private var saved: Bool { pantry.isMine(draft.product) }

    var body: some View {
        Form {
            if let image = draft.image {
                Section {
                    MarkedPhoto(image: image, regions: draft.regions, labels: true).frame(maxHeight: 340).frame(maxWidth: .infinity)
                    ForEach(draft.notes, id: \.self) { Text($0).font(.footnote) }
                    if !draft.unsure.isEmpty {
                        Label("Uncertain: \(Nutrient.allCases.filter(draft.unsure.contains).map(\.title).joined(separator: ", ")).", systemImage: "exclamationmark.triangle")
                            .font(.footnote.weight(.semibold)).foregroundStyle(Color.fair)
                    }
                } footer: { Text("Read from your photo. About one value in five needs a correction, so compare each one with the package.") }
            }
            Section("Product") {
                TextField("Barcode", text: $draft.product.code).keyboardType(.numberPad).disabled(saved)
                TextField("Product name", text: $draft.product.name)
                TextField("Brand", text: $draft.product.brand)
                TextField("Pack size, e.g. 400 g", text: $draft.product.quantity)
            }
            Section {
                Picker("Label column", selection: $draft.product.basis) {
                    Text("Per 100 g").tag("100g")
                    Text("Per 100 ml").tag("100ml")
                }
                ForEach(Nutrient.allCases) { n in
                    LabeledContent {
                        HStack {
                            TextField("Unknown", text: Binding(get: { values[n] ?? "" }, set: { values[n] = $0; draft.unsure.remove(n) }))
                                .keyboardType(.decimalPad).multilineTextAlignment(.trailing).accessibilityLabel(n.title)
                            Text(n.unit).foregroundStyle(Color.muted)
                        }
                    } label: {
                        Text(n.title).foregroundStyle(draft.unsure.contains(n) ? Color.fair : .ink)
                    }
                }
                Button("Read a nutrition label", systemImage: "camera") { scanning = true }
            } header: { Text("Nutrition") } footer: { Text("Leave missing values empty.") }
            Section("Ingredients") {
                TextField("As printed on the package", text: $draft.product.ingredients, axis: .vertical).lineLimit(2...8)
            }
            Section {
                Toggle("I checked the barcode, units and values against this package.", isOn: $checked).toggleStyle(CheckRow())
                if let error { Text(error).foregroundStyle(Color.bad) }
                Button("Save product") { save() }.buttonStyle(PrimaryButton()).disabled(!checked).listRowInsets(.init())
                if saved {
                    Button("Delete product", role: .destructive) { deleting = true }
                    .confirmationDialog("Delete this product? This cannot be undone.", isPresented: $deleting, titleVisibility: .visible) {
                        Button("Delete", role: .destructive) { pantry.delete(draft.product); done(nil) }
                    }
                }
            }
        }
        .scrollDismissesKeyboard(.interactively).scrollContentBackground(.hidden).background(Color.paper)
        .navigationTitle(saved ? "Edit product" : "Check and save")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { if draft.image != nil && !saved { ToolbarItem(placement: .cancellationAction) { Button("Close") { done(nil) } } } }
        .fullScreenCover(isPresented: $scanning) {
            ScannerView(labelOnly: true) { finding, image in
                scanning = false
                guard case .label(let r) = finding else { return }
                draft.apply(r)
                draft.image = image
                draft.product.basis = r.reading.basis
                if draft.product.code.isEmpty, let code = r.barcode { draft.product.code = code }
                for (n, v) in r.reading.facts { values[n] = plain(v) }
                checked = false
            }
        }
        .onAppear {
            guard !ready else { return }
            ready = true
            values = draft.product.facts.mapValues(plain)
        }
    }

    private func plain(_ v: Double) -> String { short(v, digits: 3) }

    private func save() {
        var p = draft.product
        p.code = fold(p.code).filter(\.isNumber)
        p.name = p.name.trimmingCharacters(in: .whitespacesAndNewlines)
        p.facts = [:]
        for (n, text) in values {
            let t = fold(text).replacingOccurrences(of: "٫", with: ".").replacingOccurrences(of: ",", with: ".").trimmingCharacters(in: .whitespaces)
            if t.isEmpty { continue }
            guard let v = Double(western(t)), 0...n.ceiling ~= v else { error = "\(n.title) must be between 0 and \(short(n.ceiling))."; return }
            p.facts[n] = v
        }
        p.code = western(p.code)
        if let problem = Self.problem(p) { error = problem; return }
        // A correction no longer matches the public grade or its warnings.
        if p.origin != .mine { (p.nutriscore, p.nova, p.flags) = ("", nil, []) }
        p.basisInferred = false
        guard pantry.keep(p, photo: draft.image) else { error = "The product could not be saved. Check the free storage."; return }
        done(pantry.mine.first { $0.key == p.key })
    }

    /// The same consistency rules as the Mac app.
    static func problem(_ p: Product) -> String? {
        if !validCode(p.code) { return "Check the barcode. Its length or check digit is wrong." }
        if normalize(p.name).isEmpty { return "Enter the product name." }
        if p.facts.isEmpty { return "Enter at least one nutrition value." }
        let light = (p.facts[.sugar] ?? 0) + (p.facts[.protein] ?? 0), fat = p.facts[.fat] ?? 0
        if p.basis == "100g" && light + fat > 101 { return "These values add up to more than 100 g. Check the column." }
        if let kcal = p.facts[.kcal], light * 4 + fat * 9 > kcal * 1.15 + 5 {
            return "The energy is too low for these values. Check the units and the column."
        }
        if let s = p.facts[.sugar], let c = p.facts[.carbs], s > c + 0.5 { return "Sugars cannot exceed carbohydrate." }
        if let s = p.facts[.satfat], let f = p.facts[.fat], s > f + 0.5 { return "Saturated fat cannot exceed total fat." }
        return nil
    }
}
