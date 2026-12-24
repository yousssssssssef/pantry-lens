import PhotosUI
import SwiftUI
import VisionKit

/// Adding a product for everyone: photos of the package, automatic reading on the Mac, then a review.
struct ContributeView: View {
    @Environment(Community.self) private var community
    @State var pack: Pack
    let saveHere: (String) -> Void, connect: () -> Void, done: (Product?) -> Void

    @State private var photos: [Side: Data] = [:]
    @State private var taking: Shots?
    @State private var work: Task<Void, Never>?
    @State private var message = ""
    @State private var reading: PackReading?
    @State private var reviewing = false
    @State private var ready = false
    @State private var deleting = false
    private let known: Bool

    private struct Shots: Identifiable { let id = UUID(), sides: [Side] }

    init(pack: Pack, saveHere: @escaping (String) -> Void, connect: @escaping () -> Void, done: @escaping (Product?) -> Void) {
        _pack = State(initialValue: pack)
        known = validCode(pack.code)
        (self.saveHere, self.connect, self.done) = (saveHere, connect, done)
    }

    private var missing: [Side] { [.front, .panel].filter { photos[$0] == nil } }
    private var kept: Bool { community.waiting.contains { $0.id == pack.id } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Text("Take a photo of the front and of the nutrition facts. The rest is filled in for you to check.").foregroundStyle(Color.muted)
                VStack(spacing: 0) {
                    LabeledContent("Barcode") {
                        TextField("8 to 14 digits", text: $pack.code).keyboardType(.numberPad).multilineTextAlignment(.trailing).disabled(known)
                    }
                    .frame(minHeight: 50)
                    Divider()
                    CountryLink(title: "Bought in", none: "Choose", country: $pack.country).frame(minHeight: 50)
                }
                .padding(.horizontal, 16).background(.white, in: .rect(cornerRadius: 16))
                HStack(alignment: .top, spacing: 10) { ForEach(Side.allCases) { tile($0) } }
                if !message.isEmpty { Text(message).fontWeight(.medium).accessibilityAddTraits(.updatesFrequently) }
                actions
                Text("The photos and the product become visible to everyone who uses your Pantry Lens. Keep people and private papers out of the pictures.")
                    .font(.footnote).foregroundStyle(Color.muted)
            }
            .padding(20).disabled(work != nil)
        }
        .foregroundStyle(Color.ink).background(Color.paper).scrollDismissesKeyboard(.interactively)
        .navigationTitle("Add a product").navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if work != nil { ToolbarItem(placement: .cancellationAction) { Button("Stop") { stop() } } }
            else if kept { ToolbarItem(placement: .topBarTrailing) { Button("Delete photos", systemImage: "trash") { deleting = true } } }
        }
        .navigationBarBackButtonHidden(work != nil)
        .confirmationDialog("Delete these photos? The product is not added.", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { community.discard(pack); done(nil) }
        }
        .fullScreenCover(item: $taking) { shots in
            PhotoTaker(sides: shots.sides) { side, data in
                photos[side] = data
                (message, reading) = ("", nil)
                keep()
            }
        }
        .navigationDestination(isPresented: $reviewing) {
            if let draft {
                EditorView(draft: draft) { saved in
                    guard let saved else { reviewing = false; return }
                    community.discard(pack)
                    done(saved)
                }
            }
        }
        .onAppear {
            guard !ready else { return }
            ready = true
            if pack.country.isEmpty { pack.country = community.country }
            photos = community.photos(of: pack)
        }
        .onChange(of: pack.country) { _, now in
            if community.country.isEmpty { community.country = now }
            if kept { keep() }
        }
        .onDisappear { if !reviewing, taking == nil { stop() } }
    }

    private func tile(_ side: Side) -> some View {
        Button { taking = Shots(sides: [side]) } label: {
            VStack(spacing: 8) {
                Group {
                    if let image = photos[side].flatMap(UIImage.init) { Image(uiImage: image).resizable().scaledToFill() }
                    else { Image(systemName: "camera").font(.title2).foregroundStyle(Color.leaf) }
                }
                .frame(minWidth: 0, maxWidth: .infinity).frame(height: 104).background(Color.wash).clipShape(.rect(cornerRadius: 12))
                Text(side.title).font(.subheadline.weight(.semibold))
                Text(photos[side] != nil ? "Tap to replace" : side == .back ? "Optional" : "Needed").font(.caption).foregroundStyle(Color.muted)
            }
            .multilineTextAlignment(.center).contentShape(.rect)
        }
        .buttonStyle(.plain).accessibilityElement(children: .combine).accessibilityAddTraits(.isButton)
    }

    @ViewBuilder private var actions: some View {
        VStack(spacing: 12) {
            if work != nil {
                ProgressView().frame(maxWidth: .infinity, minHeight: 52)
            } else if !missing.isEmpty {
                Button { taking = Shots(sides: missing) } label: { Label("Take the photos", systemImage: "camera") }.buttonStyle(PrimaryButton())
            } else if !community.connected {
                Text("Your photos are kept on this phone. Connect it to your Mac, which reads them and holds the shared products.").foregroundStyle(Color.muted)
                Button("Connect to your Mac", action: connect).buttonStyle(PrimaryButton())
                Button("Finish later") { done(nil) }.buttonStyle(QuietButton())
            } else if reading != nil {
                Button("Check the details") { reviewing = true }.buttonStyle(PrimaryButton())
                if photos[.back] == nil { Button("Photograph the ingredients") { taking = Shots(sides: [.back]) }.buttonStyle(QuietButton()) }
            } else {
                Button("Read the photos") { read() }.buttonStyle(PrimaryButton())
                Button("Finish later") { done(nil) }.buttonStyle(QuietButton())
            }
            if work == nil, photos.isEmpty {
                Button("Save it only on this phone") { saveHere(pack.code) }.buttonStyle(QuietButton())
            }
        }
    }

    private func keep() {
        do { try community.keep(pack, photos) } catch { message = "The photos could not be kept on this phone. Check the free storage." }
    }

    private func stop() {
        work?.cancel()
        (work, message) = (nil, "")
    }

    private func read() {
        guard let code = typedCode(pack.code) else { message = "Check the barcode. Its length or check digit is wrong."; return }
        guard !pack.country.isEmpty else { message = "Choose the country where you bought it."; return }
        pack.code = code
        keep()
        message = "Reading the photos. This takes about 15 seconds."
        work = Task {
            do {
                let got = try await community.read(photos, code: code)
                if Task.isCancelled { return }
                (reading, work, message) = (got, nil, "")
                if got.product.ingredients.isEmpty, photos[.back] == nil {
                    message = "The ingredients are not readable in these photos. Add a photo of that side, or continue without it."
                } else { reviewing = true }
            } catch {
                if Task.isCancelled { return }
                let away = (error as? Community.Problem)?.away ?? false
                (work, message) = (nil, error.localizedDescription + (away ? " The photos stay under My products until then." : ""))
            }
            AccessibilityNotification.Announcement(message).post()
        }
    }

    private var draft: LabelDraft? {
        guard let reading else { return nil }
        var p = reading.product
        (p.code, p.country) = (pack.code, pack.country)
        var draft = LabelDraft(product: p)
        draft.share = .add(photos)
        draft.image = photos[.panel].flatMap(UIImage.init)
        draft.regions = reading.regions
        draft.unsure = Set(reading.confidence.filter { $0.value < 0.75 }.keys)
        draft.notes = reading.notes
        draft.doubtful = reading.doubtful
        return draft
    }
}

/// Takes one photo per side and moves on by itself.
struct PhotoTaker: View {
    @Environment(Camera.self) private var camera
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    let sides: [Side], took: (Side, Data) -> Void
    @State private var at = 0
    @State private var frozen: UIImage?
    @State private var busy = false
    @State private var picked: PhotosPickerItem?
    @State private var problem = ""
    private var side: Side { sides[min(at, sides.count - 1)] }

    var body: some View {
        ZStack {
            Color(red: 0.05, green: 0.11, blue: 0.09).ignoresSafeArea()
            VStack(spacing: 14) {
                HStack {
                    Button("Close", systemImage: "xmark") { dismiss() }.labelStyle(.iconOnly).frame(width: 44, height: 44)
                    Spacer()
                    Text(sides.count > 1 ? "\(side.title), \(at + 1) of \(sides.count)" : side.title).font(.headline)
                    Spacer()
                    Button("Light", systemImage: camera.lit ? "flashlight.on.fill" : "flashlight.off.fill") { camera.toggleLight() }
                        .labelStyle(.iconOnly).frame(width: 44, height: 44).opacity(camera.hasLight ? 1 : 0).disabled(!camera.hasLight)
                }
                .font(.title3)
                GeometryReader { g in
                    ZStack {
                        Color.black
                        if camera.state == .denied || camera.state == .missing {
                            VStack(spacing: 12) {
                                Text(camera.state == .denied ? camera.state.message : "No camera is available here. Choose a photo.").multilineTextAlignment(.center)
                                if camera.state == .denied {
                                    Button("Open Settings") { UIApplication.shared.open(URL(string: UIApplication.openSettingsURLString)!) }.buttonStyle(.bordered)
                                }
                            }.padding(30)
                        } else {
                            CameraPreview(layer: camera.preview)
                                .overlay { if let frozen { Image(uiImage: frozen).resizable().scaledToFill() } }
                        }
                    }
                    .frame(width: g.size.width, height: g.size.height).clipped()
                }
                .clipShape(.rect(cornerRadius: 24))
                Text(problem.isEmpty ? side.hint : problem).font(.subheadline).multilineTextAlignment(.center).frame(minHeight: 44)
                HStack {
                    PhotosPicker(selection: $picked, matching: .images) {
                        Label("Choose a photo", systemImage: "photo.on.rectangle").labelStyle(.iconOnly)
                            .frame(width: 56, height: 56).background(.white.opacity(0.14), in: .circle)
                    }
                    Spacer()
                    Button { shoot() } label: {
                        Circle().fill(.white).frame(width: 70, height: 70).padding(5).overlay(Circle().stroke(.white, lineWidth: 3))
                    }
                    .accessibilityLabel("Take photo").disabled(camera.state != .running).opacity(camera.state == .running ? 1 : 0.4)
                    Spacer()
                    Color.clear.frame(width: 56, height: 56)
                }
                .font(.title3).padding(.horizontal, 24).disabled(busy)
            }
            .padding(12)
        }
        .foregroundStyle(.white).environment(\.colorScheme, .dark).statusBarHidden()
        .onAppear { camera.start(codes: false) }
        .onDisappear { camera.stop() }
        .onChange(of: phase) { old, now in
            if now == .background { camera.stop() } else if now == .active, old != .active, camera.state != .running { camera.start(codes: false) }
        }
        .onChange(of: picked) { _, item in
            guard let item else { return }
            (picked, busy) = (nil, true)
            Task { await use(try? await item.loadTransferable(type: Data.self)) }
        }
        .sensoryFeedback(.success, trigger: at)
    }

    private func shoot() {
        busy = true
        Task {
            frozen = await camera.freeze().image
            await use(camera.photo())
        }
    }

    private func use(_ data: Data?) async {
        // Drawing the photo again removes its location and camera details.
        let small = await Task.detached(priority: .userInitiated) {
            data.flatMap { PhotoReader.image($0, size: 2400) }.flatMap { UIImage(cgImage: $0).jpegData(compressionQuality: 0.9) }
        }.value
        (busy, frozen) = (false, nil)
        guard let small else { problem = "This photo could not be opened. Try again."; return }
        problem = ""
        took(side, small)
        if at + 1 < sides.count { at += 1 } else { dismiss() }
    }
}

// MARK: Connecting

struct ConnectView: View {
    @Environment(Community.self) private var community
    @State private var text = ""
    @State private var link: MacLink?
    @State private var problem = ""
    @State private var busy = false
    let done: () -> Void

    var body: some View {
        Form {
            Section {
                Text("On your Mac, open “Start Pantry Lens for Phones”, choose Phones, then Connect beside a name. Join the same Wi-Fi with this phone.")
                if DataScannerViewController.isSupported {
                    CodeScanner { read($0) }.frame(height: 280).clipShape(.rect(cornerRadius: 16)).listRowInsets(.init()).accessibilityLabel("Camera, point it at the code on your Mac")
                }
                TextField("Or paste the connection link", text: $text).textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                    .onChange(of: text) { _, now in if !now.isEmpty { read(now) } }
            } footer: { if !problem.isEmpty { Text(problem).font(.subheadline).foregroundStyle(Color.bad) } }
            if let link {
                Section {
                    Button("Connect to \(link.base.host() ?? "")") { join(link) }.buttonStyle(PrimaryButton()).disabled(busy).listRowInsets(.init())
                } footer: { Text("Photos and products that you add go to this Mac over an encrypted connection. Its owner can open them.") }
            }
        }
        .scrollContentBackground(.hidden).background(Color.paper).foregroundStyle(Color.ink)
        .navigationTitle("Connect to your Mac").navigationBarTitleDisplayMode(.inline)
    }

    private func read(_ value: String) {
        guard !busy else { return }
        link = MacLink(value)
        problem = link != nil ? "" : value.contains("#join=") ? "This code comes from an older version. Update Pantry Lens on the Mac and create a new code."
            : "This is not a connection code from Pantry Lens."
    }

    private func join(_ link: MacLink) {
        (busy, problem) = (true, "")
        Task {
            do { try await community.join(link); done() } catch {
                (problem, self.link, text) = (error.localizedDescription, (error as? Community.Problem)?.away == true ? link : nil, "")
            }
            busy = false
        }
    }
}

/// Reads the connection code. The product scanner only looks for product barcodes.
private struct CodeScanner: UIViewControllerRepresentable {
    let found: (String) -> Void
    final class Delegate: NSObject, DataScannerViewControllerDelegate {
        var found: (String) -> Void
        init(_ found: @escaping (String) -> Void) { self.found = found }
        func dataScanner(_ scanner: DataScannerViewController, didAdd items: [RecognizedItem], allItems: [RecognizedItem]) {
            for case .barcode(let code) in items { if let text = code.payloadStringValue { found(text); return } }
        }
    }
    func makeCoordinator() -> Delegate { Delegate(found) }
    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])], isHighlightingEnabled: true)
        scanner.delegate = context.coordinator
        Task { if await AVCaptureDevice.requestAccess(for: .video) { try? scanner.startScanning() } }
        return scanner
    }
    func updateUIViewController(_ scanner: DataScannerViewController, context: Context) { context.coordinator.found = found }
    static func dismantleUIViewController(_ scanner: DataScannerViewController, coordinator: Delegate) { scanner.stopScanning() }
}

// MARK: Countries and photos

struct CountryLink: View {
    let title: String, none: String
    @Binding var country: String
    var body: some View {
        NavigationLink { CountryList(country: $country) } label: {
            LabeledContent(title) { Text(country.isEmpty ? none : countryName(country)).foregroundStyle(Color.leaf) }
        }
    }
}

private struct CountryList: View {
    @Environment(\.dismiss) private var dismiss
    @Binding var country: String
    @State private var query = ""
    private static let all = countryCodes.map { (code: $0, name: countryName($0)) }.sorted { $0.name.localizedCompare($1.name) == .orderedAscending }
    var body: some View {
        List(Self.all.filter { query.isEmpty || $0.name.localizedStandardContains(query) }, id: \.code) { c in
            Button { country = c.code; dismiss() } label: {
                HStack {
                    Text(c.name).foregroundStyle(Color.ink)
                    Spacer()
                    if c.code == country { Image(systemName: "checkmark").foregroundStyle(Color.leaf) }
                }
            }
            .accessibilityAddTraits(c.code == country ? .isSelected : [])
        }
        .searchable(text: $query, prompt: "Find a country").navigationTitle("Country").navigationBarTitleDisplayMode(.inline)
    }
}

/// A photo that the person who added the product took.
struct SharedPhoto: View {
    @Environment(Community.self) private var community
    let product: Product, side: Side
    @State private var image: UIImage?
    @State private var failed = false
    var body: some View {
        Group {
            if let image { Image(uiImage: image).resizable().scaledToFit() }
            else if failed { Image(systemName: "wifi.slash").foregroundStyle(Color.muted).accessibilityLabel("Photo unavailable") }
            else { ProgressView() }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task(id: "\(product.id) \(product.modified)") {
            image = await community.photo(product, side)
            failed = image == nil
        }
    }
}
