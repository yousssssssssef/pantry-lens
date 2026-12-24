import SwiftUI

enum Screen: Hashable {
    case product(Product)
    case edit(Product)
    case mine, settings
}

struct HomeView: View {
    @Environment(Pantry.self) private var pantry
    @State private var path: [Screen] = []
    @State private var query = ""
    @State private var results: [Product]?
    @State private var scanning = false
    @State private var label: LabelDraft?

    var body: some View {
        NavigationStack(path: $path) {
            List {
                if query.isEmpty { start } else { found }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .background(Color.paper)
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Name or barcode")
            .autocorrectionDisabled()
            .task(id: query) {
                guard !query.isEmpty else { results = nil; return }
                try? await Task.sleep(for: .milliseconds(180))
                if Task.isCancelled { return }
                let found = await pantry.search(query)
                if !Task.isCancelled { results = found }
            }
            .navigationTitle("Pantry Lens")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Settings", systemImage: "slider.horizontal.3") { path.append(.settings) }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("My products", systemImage: "archivebox") { path.append(.mine) }
                }
            }
            .navigationDestination(for: Screen.self) { screen in
                switch screen {
                case .product(let p): ProductView(product: p, open: { path.append(.product($0)) }, edit: { path.append(.edit($0)) })
                case .edit(let p): EditorView(draft: LabelDraft(product: p)) { saved in finish(saved) }
                case .mine: MyProductsView(open: { path.append(.product($0)) }, add: { path.append(.edit(Product())) })
                case .settings: SettingsView()
                }
            }
        }
        .fullScreenCover(isPresented: $scanning) {
            ScannerView { finding, image in
                scanning = false
                switch finding {
                case .product(let p): path = [.product(p)]
                case .label(let r): label = LabelDraft(result: r, image: image)
                case .unknown(let code, _): path = [.edit(Product(code: code))]
                default: break
                }
            }
        }
        .sheet(item: $label) { draft in
            NavigationStack {
                EditorView(draft: draft) { saved in
                    label = nil
                    finish(saved)
                }
            }
        }
    }

    private func finish(_ saved: Product?) { path = saved.map { [.product($0)] } ?? [] }

    @ViewBuilder private var start: some View {
        VStack(alignment: .leading, spacing: 16) {
            Image("poster").resizable().scaledToFill().frame(height: 190).clipShape(.rect(cornerRadius: 22))
                .accessibilityHidden(true)
            (Text("What’s in ") + Text("your food?").italic().foregroundStyle(Color.leaf))
                .font(.display(38, .largeTitle)).foregroundStyle(Color.ink).accessibilityAddTraits(.isHeader)
            if let problem = pantry.problem {
                Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(Color.bad)
            } else {
                Text("Scan a barcode, a nutrition label or the front of a pack. \(pantry.catalog.map { "\($0.count.formatted()) products work offline." } ?? "")")
                    .foregroundStyle(Color.muted)
            }
            Button { scanning = true } label: { Label("Scan a product", systemImage: "barcode.viewfinder") }
                .buttonStyle(PrimaryButton()).disabled(pantry.catalog == nil)
        }
        .plainRow().padding(.vertical, 8)
        if !pantry.recent.isEmpty {
            HStack {
                Text("Recent").font(.display(24)).accessibilityAddTraits(.isHeader)
                Spacer()
                Button("Clear") { pantry.clearRecent() }.font(.subheadline)
            }.plainRow()
            ForEach(pantry.recent) { row($0) }
        }
    }

    @ViewBuilder private var found: some View {
        if let results {
            if results.isEmpty {
                Text("Nothing found. Check the spelling, or scan the package.").foregroundStyle(Color.muted).plainRow()
            }
            ForEach(results) { row($0) }
        }
    }

    private func row(_ p: Product) -> some View {
        Button { path.append(.product(p)) } label: { ProductRow(product: p) }
            .listRowBackground(Color.clear).listRowSeparatorTint(.line)
    }
}

extension View {
    func plainRow() -> some View { listRowBackground(Color.clear).listRowSeparator(.hidden) }
}

struct Thumb: View {
    @Environment(Pantry.self) private var pantry
    let product: Product
    var body: some View {
        Group {
            if let own = pantry.isMine(product) ? pantry.photo(of: product) : nil {
                Image(uiImage: own).resizable().scaledToFill()
            } else if let url = OpenFoodFacts.photo(product, "front") {
                AsyncImage(url: url) { $0.resizable().scaledToFit() } placeholder: { Color.wash }
            } else {
                Image(systemName: product.origin == .generic ? "leaf" : "shippingbox").foregroundStyle(Color.leaf)
                    .frame(maxWidth: .infinity, maxHeight: .infinity).background(Color.wash)
            }
        }
        .frame(width: 56, height: 56).background(.white).clipShape(.rect(cornerRadius: 12)).accessibilityHidden(true)
    }
}

struct ProductRow: View {
    let product: Product
    var body: some View {
        HStack(spacing: 12) {
            Thumb(product: product)
            VStack(alignment: .leading, spacing: 2) {
                Text(product.name).font(.headline).lineLimit(2)
                if !product.subtitle.isEmpty { Text(product.subtitle).font(.subheadline).foregroundStyle(Color.muted).lineLimit(1) }
                if let kcal = product.facts[.kcal] {
                    Text("\(short(kcal, digits: 0)) kcal per \(product.basis)").font(.footnote).foregroundStyle(Color.muted)
                }
            }
            Spacer(minLength: 0)
            if !product.nutriscore.isEmpty { Score(grade: product.nutriscore) }
        }
        .foregroundStyle(Color.ink).contentShape(.rect)
    }
}

struct Score: View {
    let grade: String
    var body: some View {
        let colors: [String: Color] = [
            "a": Color(red: 0.05, green: 0.42, blue: 0.24), "b": Color(red: 0.30, green: 0.50, blue: 0.13),
            "c": Color(red: 0.93, green: 0.77, blue: 0.24), "d": Color(red: 0.72, green: 0.36, blue: 0.08),
            "e": Color(red: 0.72, green: 0.18, blue: 0.12),
        ]
        Text(grade.uppercased()).font(.headline).foregroundStyle(grade == "c" ? Color.ink : .white)
            .frame(width: 30, height: 30).background(colors[grade] ?? .gray, in: .rect(cornerRadius: 8))
            .accessibilityLabel("Nutri-Score \(grade.uppercased())")
    }
}

struct MyProductsView: View {
    @Environment(Pantry.self) private var pantry
    let open: (Product) -> Void, add: () -> Void
    @State private var doomed: Product?
    var body: some View {
        List {
            if pantry.mine.isEmpty {
                ContentUnavailableView("No saved products", systemImage: "archivebox",
                                       description: Text("Scan a nutrition label, or add a product by hand.")).plainRow()
            }
            ForEach(pantry.mine) { p in
                Button { open(p) } label: { ProductRow(product: p) }.listRowBackground(Color.clear)
                    .swipeActions { Button("Delete") { doomed = p }.tint(.bad) }
            }
        }
        .listStyle(.plain).scrollContentBackground(.hidden).background(Color.paper)
        .navigationTitle("My products")
        .toolbar { Button("Add product", systemImage: "plus", action: add) }
        .confirmationDialog("Delete \(doomed?.name ?? "")? This cannot be undone.", isPresented: .init(get: { doomed != nil }, set: { if !$0 { doomed = nil } }), titleVisibility: .visible) {
            Button("Delete", role: .destructive) { if let p = doomed { pantry.delete(p) }; doomed = nil }
        }
    }
}

struct SettingsView: View {
    @Environment(Pantry.self) private var pantry
    var body: some View {
        @Bindable var pantry = pantry
        Form {
            Section {
                TextField("milk, nuts, e621", text: $pantry.avoid, axis: .vertical).autocorrectionDisabled().textInputAutocapitalization(.never)
            } header: { Text("Warn me about") } footer: {
                Text("Warnings check the recorded ingredients, allergens and traces. Missing data never proves that a food is safe.")
            }
            Section("Data") {
                LabeledContent("Offline products", value: (pantry.catalog?.count ?? 0).formatted())
                LabeledContent("Catalog date", value: pantry.catalog?.exported.formatted(date: .abbreviated, time: .omitted) ?? "–")
                Link("Open Food Facts contributors, ODbL 1.0", destination: URL(string: "https://world.openfoodfacts.org/data")!)
                Link("Photos: CC BY-SA 3.0", destination: URL(string: "https://creativecommons.org/licenses/by-sa/3.0/")!)
                Link("Generic foods: USDA FoodData Central", destination: URL(string: "https://fdc.nal.usda.gov")!)
            }
            Section("Privacy") {
                Text("Your photos are read on this phone and never uploaded. Product pictures and barcodes missing from the offline catalog load from Open Food Facts, so that service can see those barcodes.")
                    .font(.subheadline)
            }
        }
        .scrollContentBackground(.hidden).background(Color.paper).navigationTitle("Settings")
    }
}
