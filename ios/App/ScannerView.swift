import AVFoundation
import PhotosUI
import SwiftUI

/// Camera, then the photo with a scanning beam, then the answer.
struct ScannerView: View {
    @Environment(Pantry.self) private var pantry
    @Environment(\.dismiss) private var dismiss
    @Environment(\.accessibilityReduceMotion) private var still
    @Environment(\.scenePhase) private var phase
    var labelOnly = false
    let done: (Finding, UIImage?) -> Void

    @State private var camera = Camera()
    @State private var photo: UIImage?
    @State private var regions: [Region] = []
    @State private var status = ""
    @State private var finding: Finding?
    @State private var picked: PhotosPickerItem?
    @State private var typing = false
    @State private var typed = ""
    @State private var work: Task<Void, Never>?

    var body: some View {
        ZStack {
            Color(red: 0.05, green: 0.11, blue: 0.09).ignoresSafeArea()
            if let photo { reading(photo) } else { live }
        }
        .foregroundStyle(.white).environment(\.colorScheme, .dark).statusBarHidden()
        .task { await camera.start() }
        .onDisappear { work?.cancel(); camera.stop() }
        .onChange(of: phase) { _, now in
            if now == .active, photo == nil { Task { await camera.start() } } else if now == .background { camera.stop() }
        }
        .onChange(of: camera.shot) { _, shot in if let shot { begin(shot.data, code: labelOnly ? nil : shot.code) } }
        .onChange(of: picked) { _, item in
            guard let item else { return }
            picked = nil
            Task {
                if let data = try? await item.loadTransferable(type: Data.self) { begin(data) } else { status = "This photo could not be opened." }
            }
        }
        .sensoryFeedback(.success, trigger: regions.isEmpty) { _, empty in !empty }
        .alert("Barcode", isPresented: $typing) {
            TextField("8 to 14 digits", text: $typed).keyboardType(.numberPad)
            Button("Look up") { lookUp() }
            Button("Cancel", role: .cancel) {}
        }
    }

    // MARK: Camera

    private var live: some View {
        VStack(spacing: 0) {
            HStack {
                Button("Close", systemImage: "xmark") { dismiss() }.labelStyle(.iconOnly).frame(width: 44, height: 44)
                Spacer()
                Text(labelOnly ? "Nutrition label" : "Scan a product").font(.headline)
                Spacer()
                Button("Light", systemImage: camera.lit ? "flashlight.on.fill" : "flashlight.off.fill") { camera.toggleLight() }
                    .labelStyle(.iconOnly).frame(width: 44, height: 44).opacity(camera.hasLight ? 1 : 0).disabled(!camera.hasLight)
            }
            .font(.title3).padding(.horizontal, 12)
            ZStack {
                if camera.state == .running {
                    CameraPreview(session: camera.session).clipShape(.rect(cornerRadius: 24))
                    Finder().stroke(.white, style: .init(lineWidth: 3, lineCap: .round)).frame(width: 270, height: labelOnly ? 340 : 190)
                } else {
                    VStack(spacing: 12) {
                        Image(systemName: "camera").font(.largeTitle)
                        Text(camera.state.message).multilineTextAlignment(.center)
                        if camera.state == .denied {
                            Button("Open Settings") { UIApplication.shared.open(URL(string: UIApplication.openSettingsURLString)!) }.buttonStyle(.bordered)
                        }
                    }.padding(30)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity).padding(.horizontal, 12).padding(.top, 8)
            Text(status.isEmpty ? (labelOnly ? "Fill the frame with the nutrition table." : "Point at a barcode. For a label or a pack front, take a photo.") : status)
                .font(.subheadline).multilineTextAlignment(.center).padding(14).frame(minHeight: 64)
            HStack {
                PhotosPicker(selection: $picked, matching: .images) { Label("Photos", systemImage: "photo.on.rectangle").labelStyle(.iconOnly) }
                    .frame(width: 56, height: 56).background(.white.opacity(0.14), in: .circle).accessibilityLabel("Choose a photo")
                Spacer()
                Button { camera.capture() } label: {
                    Circle().fill(.white).frame(width: 70, height: 70).padding(5).overlay(Circle().stroke(.white, lineWidth: 3))
                }
                .accessibilityLabel("Take photo").disabled(camera.state != .running).opacity(camera.state == .running ? 1 : 0.4)
                Spacer()
                Button("Type the barcode", systemImage: "keyboard") { typed = ""; typing = true }.labelStyle(.iconOnly)
                    .frame(width: 56, height: 56).background(.white.opacity(0.14), in: .circle).opacity(labelOnly ? 0 : 1).disabled(labelOnly)
            }
            .font(.title3).padding(.horizontal, 36)
            HStack {
                Text("No package nearby?")
                if !labelOnly { Button("Sample barcode") { sample("barcode") } }
                Button("Sample label") { sample("label") }
            }
            .font(.footnote).tint(.beam).padding(.vertical, 14)
        }
    }

    // MARK: Reading

    private func reading(_ image: UIImage) -> some View {
        VStack(spacing: 18) {
            Spacer(minLength: 0)
            MarkedPhoto(image: image, regions: regions, beam: finding == nil && !still).padding(.horizontal, 16)
            Text(status).font(.headline).multilineTextAlignment(.center).padding(.horizontal, 24)
                .accessibilityAddTraits(.updatesFrequently)
            outcome.padding(.horizontal, 24)
            Spacer(minLength: 0)
        }
        .padding(.bottom, 16)
    }

    @ViewBuilder private var outcome: some View {
        switch finding {
        case .none:
            Button("Cancel") { again() }.frame(minHeight: 44)
        case .matches(_, let found):
            ScrollView {
                VStack(spacing: 10) {
                    ForEach(found) { p in
                        Button { done(.product(p), photo) } label: { ProductRow(product: p).padding(10).background(.white, in: .rect(cornerRadius: 14)) }
                    }
                }
            }.frame(maxHeight: 300)
            Button("None of these. Try again") { again() }.frame(minHeight: 44)
        case .unknown(let code, let note):
            Button("Add this product") { done(.unknown(code: code, note: note), photo) }.buttonStyle(PrimaryButton())
            Button("Scan again") { again() }.frame(minHeight: 44)
        default:
            Button("Try again") { again() }.buttonStyle(PrimaryButton())
        }
    }

    private func again() {
        work?.cancel()
        (photo, finding, regions, status) = (nil, nil, [], "")
        camera.resume()
    }

    private func sample(_ name: String) {
        if let url = Bundle.main.url(forResource: name, withExtension: "png"), let data = try? Data(contentsOf: url) { begin(data) }
    }

    private func lookUp() {
        let code = western(typed.filter(\.isNumber))
        guard validCode(code) else { status = "Check the barcode. Its length or check digit is wrong."; return }
        status = "Looking up \(code)"
        work = Task {
            let f = await pantry.find(code)
            if Task.isCancelled { return }
            if case .unknown(_, let note) = f { status = note } else { done(f, nil) }
        }
    }

    /// `code` is a barcode that several live camera frames already agreed on.
    private func begin(_ data: Data, code: String? = nil) {
        guard photo == nil else { return }
        camera.pause()
        guard let image = PhotoReader.image(data) else { status = "This photo could not be opened."; camera.resume(); return }
        let shown = UIImage(cgImage: image)
        (photo, finding, regions, status) = (shown, nil, [], "Reading your photo")
        work = Task {
            // The beam crosses the photo once, even when the answer is ready sooner.
            async let pause: Void? = try? Task.sleep(for: .milliseconds(still ? 300 : 1100))
            let read = await pantry.read(image, label: labelOnly)
            var result = read ?? PhotoResult()
            if let code { (result.barcode, result.several) = (code, false) }
            let answer: Finding = if read == nil && code == nil {
                .nothing("The text and barcode reader failed on this phone. Try again, or type the barcode.")
            } else if labelOnly {
                result.reading.facts.isEmpty ? .nothing("No nutrition values were found. Fill the frame with the table and add light.") : .label(result)
            } else { await pantry.interpret(result) }
            await pause
            if Task.isCancelled { return }
            withAnimation(.easeOut(duration: 0.25)) { regions = result.regions }
            if case .product(let p) = answer { status = p.name } else if case .label = answer { status = "Nutrition label found" }
            try? await Task.sleep(for: .milliseconds(550))
            if Task.isCancelled { return }
            switch answer {
            case .product, .label: done(answer, shown)
            case .matches(let text, _): status = "Closest matches for “\(text)”"; finding = answer
            case .unknown(let code, let note): status = "\(code)\n\(note)"; finding = answer
            case .nothing(let note): status = note; finding = answer
            }
        }
    }
}

/// A photo with outlined evidence and, while reading, a moving beam.
struct MarkedPhoto: View {
    let image: UIImage
    var regions: [Region] = []
    var beam = false
    var labels = false
    var body: some View {
        Image(uiImage: image).resizable().scaledToFit()
            .overlay {
                GeometryReader { g in
                    ForEach(regions, id: \.key) { r in
                        let w = (r.box[2] - r.box[0]) * g.size.width + 8, h = (r.box[3] - r.box[1]) * g.size.height + 6
                        RoundedRectangle(cornerRadius: 5).stroke(labels ? Color.leaf : .beam, lineWidth: 2)
                            .background((labels ? Color.leaf : .beam).opacity(0.14), in: .rect(cornerRadius: 5))
                            .frame(width: w, height: h)
                            .position(x: (r.box[0] + r.box[2]) / 2 * g.size.width, y: (r.box[1] + r.box[3]) / 2 * g.size.height)
                    }
                    if beam {
                        TimelineView(.animation) { t in
                            // Down and up again every 2.2 seconds, slower at the edges.
                            let turn = t.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 2.2) / 2.2
                            let y = (1 - cos(turn * 2 * .pi)) / 2 * g.size.height
                            Rectangle().fill(Color.beam).frame(height: 3).shadow(color: .beam, radius: 12)
                                .background(LinearGradient(colors: [.beam.opacity(0), .beam.opacity(0.35), .beam.opacity(0)], startPoint: .top, endPoint: .bottom).frame(height: 90))
                                .position(x: g.size.width / 2, y: y)
                        }
                    }
                }
            }
            .clipShape(.rect(cornerRadius: 14)).accessibilityElement().accessibilityLabel("Your photo")
    }
}

/// Four corner brackets.
struct Finder: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        let l = 30.0
        for (x, y, dx, dy) in [(r.minX, r.minY, 1.0, 1.0), (r.maxX, r.minY, -1, 1), (r.maxX, r.maxY, -1, -1), (r.minX, r.maxY, 1, -1)] {
            p.move(to: .init(x: x + dx * l, y: y))
            p.addQuadCurve(to: .init(x: x, y: y + dy * l), control: .init(x: x, y: y))
        }
        return p
    }
}
