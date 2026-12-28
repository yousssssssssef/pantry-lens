import SwiftUI

enum Screen: Hashable {
    case product(Product)
    case edit(Product)
    /// Change an entry that everyone sees.
    case amend(Product)
    case contribute(Pack)
    case mine, settings, connect
}

struct HomeView: View {
    @Environment(Pantry.self) private var pantry
    @Environment(Community.self) private var community
    @State private var path: [Screen] = []
    @State private var query = ""
    @State private var results: [Product]?
    /// Why a typed barcode has no product.
    @State private var notice: Finding?
    @State private var tries = 0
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
            .task(id: "\(tries) \(query)") {
                notice = nil
                guard !query.isEmpty else { results = nil; return }
                let number = query.allSatisfy { $0.isNumber || " -".contains($0) } && query.filter(\.isNumber).count >= 8
                // Wait longer for a barcode, so that a half-typed one is not looked up.
                try? await Task.sleep(for: .milliseconds(number ? 500 : 180))
                if Task.isCancelled { return }
                if number, let code = typedCode(query) {
                    results = nil
                    let answer = await pantry.find(code)
                    if Task.isCancelled { return }
                    if case .product(let p) = answer { results = [p] } else { notice = answer }
                    return
                }
                if number { results = []; return }
                let found = await pantry.search(query)
                if !Task.isCancelled { results = found }
            }
            .navigationTitle("Nutri")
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
                case .product(let p): ProductView(product: p, open: { path.append(.product($0)) }, edit: { path.append(community.mayEdit($0) ? .amend($0) : .edit($0)) })
                case .edit(let p): EditorView(draft: LabelDraft(product: p)) { saved in finish(saved) }
                case .amend(let p): EditorView(draft: .amending(p)) { saved in finish(saved) }
                case .contribute(let pack):
                    ContributeView(pack: pack, saveHere: { path = [.edit(Product(code: $0))] }, connect: { path.append(.connect) }) { saved in finish(saved) }
                case .connect: ConnectView { path.removeLast() }
                case .mine: MyProductsView(open: { path.append(.product($0)) }, resume: { path.append(.contribute($0)) }, add: { path.append(.contribute(Pack())) })
                case .settings: SettingsView { path.append(.connect) }
                }
            }
        }
        .scanner(isPresented: $scanning) { finding, image in
            scanning = false
            switch finding {
            case .product(let p): path = [.product(p)]
            case .label(let r): label = LabelDraft(result: r, image: image)
            default: if let code = finding.code { add(code) }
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

    /// Continues with photos of the same product that are still waiting.
    private func add(_ code: String) {
        path = [.contribute(community.waiting.first { Product.key($0.code) == Product.key(code) } ?? Pack(code: code))]
    }

    private func finish(_ saved: Product?) { path = saved.map { [.product($0)] } ?? [] }

    @ViewBuilder private var start: some View {
        VStack(alignment: .leading, spacing: 16) {
            Button { scanning = true } label: {
                ZStack {
                    RoundedRectangle(cornerRadius: 30).fill(Color.sprout)
                    Circle().fill(Color.white.opacity(0.45)).padding(8)
                    Image("Sprout").resizable().scaledToFit().padding(10)
                }
                .frame(height: 210)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Open scanner")
            .disabled(pantry.catalog == nil)
            VStack(spacing: 8) {
                Text("What’s in your food?")
                    .font(.display(32, .largeTitle)).foregroundStyle(Color.ink).accessibilityAddTraits(.isHeader)
                if let problem = pantry.problem {
                    Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(Color.bad)
                } else {
                    Text("Scan the barcode or photograph the label.").foregroundStyle(Color.muted)
                }
            }
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
            Button { scanning = true } label: { Label("Scan a product", systemImage: "barcode.viewfinder") }
                .buttonStyle(PrimaryButton()).disabled(pantry.catalog == nil)
            Button { path.append(.contribute(Pack())) } label: { Label("Add product", systemImage: "plus") }
                .buttonStyle(QuietButton()).disabled(pantry.catalog == nil)
            if let catalog = pantry.catalog {
                Text("\(catalog.count.formatted()) products available offline")
                    .font(.footnote).foregroundStyle(Color.muted).frame(maxWidth: .infinity)
            }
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
        if let notice, let code = notice.code {
            VStack(alignment: .leading, spacing: 12) {
                Image("Curious").resizable().scaledToFit().frame(height: 100).accessibilityHidden(true)
                Text(notice.notice.title).font(.headline).foregroundStyle(Color.ink)
                Text(notice.notice.detail).foregroundStyle(Color.muted)
                if case .unchecked = notice { Button("Check again") { tries += 1 }.buttonStyle(QuietButton()) }
                Button("Add this product") { add(code) }.buttonStyle(PrimaryButton())
            }.plainRow().padding(.vertical, 8)
        } else if let results {
            if results.isEmpty {
                Text(query.contains(where: \.isLetter) ? "Nothing found. Check the spelling, or scan the package."
                     : "This is not a complete barcode. Check its digits.").foregroundStyle(Color.muted).plainRow()
            }
            ForEach(results) { row($0) }
        } else if typedCode(query) != nil {
            HStack(spacing: 10) { ProgressView(); Text("Looking up \(query)") }.foregroundStyle(Color.muted).plainRow()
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
            } else if product.origin == .shared, product.photos["front"] != nil {
                SharedPhoto(product: product, side: .front)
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
    var note: String?
    var body: some View {
        HStack(spacing: 12) {
            Thumb(product: product)
            VStack(alignment: .leading, spacing: 2) {
                Text(product.name).font(.headline).lineLimit(2)
                if !product.subtitle.isEmpty { Text(product.subtitle).font(.subheadline).foregroundStyle(Color.muted).lineLimit(1) }
                if let note {
                    Text(note).font(.footnote).foregroundStyle(Color.muted)
                } else if let kcal = product.facts[.kcal] {
                    Text("\(short(kcal, digits: 0)) kcal per \(product.basis)").font(.footnote).foregroundStyle(Color.muted)
                }
            }
            Spacer(minLength: 0)
            if !product.nutriscore.isEmpty { Score(grade: product.nutriscore) }
        }
        .foregroundStyle(Color.ink).contentShape(.rect)
    }
}

extension Product {
    /// Where a shared entry comes from, and whether the owner checked it.
    var status: String {
        let checked = ["approved": "Checked", "hidden": "Hidden by the owner"][state ?? ""] ?? "Not checked yet"
        return "\(countryName(country ?? "")) · \(checked)"
    }
}

extension LabelDraft {
    static func amending(_ p: Product) -> LabelDraft {
        var draft = LabelDraft(product: p)
        draft.share = .change
        return draft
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
    @Environment(Community.self) private var community
    let open: (Product) -> Void, resume: (Pack) -> Void, add: () -> Void
    @State private var doomed: Product?
    var body: some View {
        List {
            if pantry.mine.isEmpty, community.given.isEmpty, community.waiting.isEmpty {
                ContentUnavailableView("No saved products", systemImage: "archivebox",
                                       description: Text("Scan a product. If it is missing, you can add it with photos.")).plainRow()
            }
            if !community.waiting.isEmpty {
                Section("Photos to finish") {
                    ForEach(community.waiting) { pack in
                        Button { resume(pack) } label: {
                            HStack(spacing: 12) {
                                if let front = community.photos(of: pack)[.front].flatMap(UIImage.init) {
                                    Image(uiImage: front).resizable().scaledToFill().frame(width: 56, height: 56).clipShape(.rect(cornerRadius: 12))
                                }
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(pack.code.isEmpty ? "No barcode yet" : pack.code).font(.headline)
                                    Text(pack.created.formatted(date: .abbreviated, time: .shortened)).font(.subheadline).foregroundStyle(Color.muted)
                                }
                            }
                            .foregroundStyle(Color.ink)
                        }
                        .listRowBackground(Color.clear)
                    }
                }
            }
            if !community.given.isEmpty {
                Section("Added for everyone") {
                    ForEach(community.given, id: \.self) { p in
                        Button { open(p) } label: { ProductRow(product: p, note: p.status) }.listRowBackground(Color.clear)
                    }
                }
            }
            if !pantry.mine.isEmpty {
                Section("Only on this phone") {
                    ForEach(pantry.mine) { p in
                        Button { open(p) } label: { ProductRow(product: p) }.listRowBackground(Color.clear)
                            .swipeActions { Button("Delete") { doomed = p }.tint(.bad) }
                    }
                }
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
    @Environment(Community.self) private var community
    let connect: () -> Void
    @State private var leaving = false
    var body: some View {
        @Bindable var pantry = pantry
        @Bindable var community = community
        Form {
            Section {
                TextField("milk, nuts, e621", text: $pantry.avoid, axis: .vertical).autocorrectionDisabled().textInputAutocapitalization(.never)
            } header: { Text("Warn me about") } footer: {
                Text("Warnings check the recorded ingredients, allergens and traces. Missing data never proves that a food is safe.")
            }
            Section {
                CountryLink(title: "Your country", none: "Not chosen", country: $community.country)
                if community.connected {
                    LabeledContent("Connected to", value: community.host)
                    LabeledContent("Products", value: community.entries.count.formatted())
                    if let date = community.updated { LabeledContent("Last copied", value: date.formatted(date: .abbreviated, time: .shortened)) }
                    Button("Disconnect", role: .destructive) { leaving = true }
                        .confirmationDialog("Disconnect from this Mac? Shared products are removed from this phone.", isPresented: $leaving, titleVisibility: .visible) {
                            Button("Disconnect", role: .destructive) { Task { await community.leave() } }
                        }
                } else {
                    Button("Connect to your Mac", action: connect)
                }
            } header: { Text("Products added by people") } footer: {
                Text(community.connected ? "When a product has entries from several countries, yours opens first."
                     : "Your Mac holds the shared products and reads the photos of new ones.")
            }
            Section("Data") {
                LabeledContent("Offline products", value: (pantry.catalog?.count ?? 0).formatted())
                LabeledContent("Catalog date", value: pantry.catalog?.exported.formatted(date: .abbreviated, time: .omitted) ?? "–")
                Link("Open Food Facts contributors, ODbL 1.0", destination: URL(string: "https://world.openfoodfacts.org/data")!)
                Link("Photos: CC BY-SA 3.0", destination: URL(string: "https://creativecommons.org/licenses/by-sa/3.0/")!)
                Link("Generic foods: USDA FoodData Central", destination: URL(string: "https://fdc.nal.usda.gov")!)
            }
            Section("Privacy") {
                Text("Photos you scan are read on this phone. Photos of a product you add for everyone go to your own Mac, and everyone who uses it can see them. Product pictures and barcodes missing from the offline catalog load from Open Food Facts, so that service can see those barcodes.")
                    .font(.subheadline)
            }
        }
        .scrollContentBackground(.hidden).background(Color.paper).navigationTitle("Settings")
    }
}
