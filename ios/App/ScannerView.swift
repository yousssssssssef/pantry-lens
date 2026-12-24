import PhotosUI
import SwiftUI

/// Finds a barcode by itself: the brackets close around it, the picture zooms in, the beam passes, and the answer opens.
struct ScannerView: View {
    @Environment(Pantry.self) private var pantry
    @Environment(Camera.self) private var camera
    @Environment(\.dismiss) private var dismiss
    @Environment(\.accessibilityReduceMotion) private var still
    @Environment(\.scenePhase) private var phase
    var labelOnly = false
    let done: (Finding, UIImage?) -> Void

    @State private var photo: UIImage?
    @State private var regions: [Region] = []
    @State private var status = ""
    /// A photo or a barcode is being looked up.
    @State private var busy = false
    @State private var beam = false
    @State private var finding: Finding?
    @State private var asleep = false
    @State private var picked: PhotosPickerItem?
    @State private var typing = false
    @State private var typed = ""
    @State private var work: Task<Void, Never>?

    var body: some View {
        ZStack(alignment: .bottom) {
            Color(red: 0.05, green: 0.11, blue: 0.09).ignoresSafeArea()
            VStack(spacing: 0) {
                bar
                GeometryReader { stage(in: $0.size) }
                    .clipShape(.rect(cornerRadius: 24)).padding(.horizontal, 12).padding(.top, 8)
                controls.opacity(busy || finding != nil ? 0 : 1).disabled(busy || finding != nil)
                    .overlay { if busy { progress } }
            }
            if let finding {
                outcome(finding).transition(still ? .opacity : .move(edge: .bottom).combined(with: .opacity))
            }
        }
        .foregroundStyle(.white).environment(\.colorScheme, .dark).statusBarHidden()
        .animation(.smooth(duration: 0.3), value: finding == nil)
        .onDisappear { work?.cancel() }
        .onChange(of: phase) { _, now in
            if now == .background {
                asleep = true
                camera.stop()
            } else if now == .active, asleep {
                asleep = false
                if !busy, finding == nil { camera.start(codes: !labelOnly) }
            }
        }
        .onChange(of: camera.lock) { _, lock in if let lock { found(lock) } }
        .onChange(of: picked) { _, item in
            guard let item else { return }
            picked = nil
            read { try? await item.loadTransferable(type: Data.self) }
        }
        .sensoryFeedback(.success, trigger: camera.lock) { _, lock in lock != nil }
        .alert("Barcode", isPresented: $typing) {
            TextField("8 to 14 digits", text: $typed).keyboardType(.numberPad)
            Button("Look up") { lookUp() }
            Button("Cancel", role: .cancel) {}
        }
    }

    // MARK: Picture

    @ViewBuilder private func stage(in size: CGSize) -> some View {
        let lock = busy || finding != nil ? camera.lock : nil
        let rest = CGRect(x: (size.width - 270) / 2, y: (size.height - (labelOnly ? 340 : 190)) / 2, width: 270, height: labelOnly ? 340 : 190)
        let target: CGRect? = if let lock { Zoom.frame(around: lock.box, in: size) }
            else if case .one(let box) = camera.sight { Zoom.frame(around: box, in: size) } else { nil }
        let zoom = lock != nil && !still ? Zoom.on(target ?? rest, in: size) : Zoom()
        let brackets = zoom.apply(target ?? rest)
        ZStack(alignment: .topLeading) {
            Color.black
            CameraPreview(layer: camera.preview).frame(width: size.width, height: size.height)
            // The frozen frame covers the preview exactly. As an overlay it cannot resize it, so nothing jumps.
            .overlay { if let image = lock?.image ?? camera.demo { Image(uiImage: image).resizable().scaledToFill().transition(.identity) } }
            .clipped()
            .scaleEffect(zoom.scale, anchor: .topLeading).offset(x: zoom.x, y: zoom.y)
            .animation(.smooth(duration: 0.35), value: zoom)
            if let photo {
                Color.black
                MarkedPhoto(image: photo, regions: regions, beam: beam && !still).frame(width: size.width, height: size.height)
            } else if camera.state == .denied || camera.state == .missing {
                noCamera.frame(width: size.width, height: size.height)
            } else if finding == nil || lock != nil {
                Finder().stroke(target == nil ? .white : Color.beam, style: .init(lineWidth: target == nil ? 3 : 4, lineCap: .round))
                    .background { if beam, lock != nil, !still { Beam().clipShape(.rect(cornerRadius: 12)) } }
                    .frame(width: brackets.width, height: brackets.height).offset(x: brackets.minX, y: brackets.minY)
                    .animation(still ? nil : .smooth(duration: lock == nil ? 0.2 : 0.35), value: brackets)
                    .accessibilityHidden(true)
            }
        }
    }

    private var noCamera: some View {
        VStack(spacing: 12) {
            Image(systemName: "camera").font(.largeTitle)
            Text(camera.state.message).multilineTextAlignment(.center)
            if camera.state == .denied {
                Button("Open Settings") { UIApplication.shared.open(URL(string: UIApplication.openSettingsURLString)!) }.buttonStyle(.bordered)
            }
        }.padding(30)
    }

    // MARK: Controls

    private var bar: some View {
        HStack {
            Button("Close", systemImage: "xmark") { dismiss() }.labelStyle(.iconOnly).frame(width: 44, height: 44)
            Spacer()
            Text(labelOnly ? "Nutrition label" : "Scan a product").font(.headline)
            Spacer()
            Button("Light", systemImage: camera.lit ? "flashlight.on.fill" : "flashlight.off.fill") { camera.toggleLight() }
                .labelStyle(.iconOnly).frame(width: 44, height: 44).opacity(camera.hasLight ? 1 : 0).disabled(!camera.hasLight)
        }
        .font(.title3).padding(.horizontal, 12)
    }

    private var hint: String {
        switch camera.sight {
        case .several: "Several barcodes are in view. Point at one."
        case .one: "Barcode found. Hold still."
        case .none where !status.isEmpty: status
        case .none: labelOnly ? "Fill the frame with the nutrition table." : "Point at a barcode. For a label or a pack front, take a photo."
        }
    }

    private var controls: some View {
        VStack(spacing: 0) {
            Text(hint).font(.subheadline).multilineTextAlignment(.center).padding(.horizontal, 14).frame(height: 68)
            HStack {
                PhotosPicker(selection: $picked, matching: .images) { Label("Photos", systemImage: "photo.on.rectangle").labelStyle(.iconOnly) }
                    .frame(width: 56, height: 56).background(.white.opacity(0.14), in: .circle).accessibilityLabel("Choose a photo")
                Spacer()
                Button { shoot() } label: {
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

    private var progress: some View {
        VStack(spacing: 14) {
            Text(status).font(.headline).multilineTextAlignment(.center).lineLimit(3).accessibilityAddTraits(.updatesFrequently)
            Button("Cancel") { again() }.frame(minWidth: 88, minHeight: 44)
        }.padding(.horizontal, 24)
    }

    private func outcome(_ finding: Finding) -> some View {
        VStack(spacing: 14) {
            VStack(spacing: 6) {
                Text(finding.notice.title).font(.title3.bold()).accessibilityAddTraits(.isHeader)
                Text(finding.notice.detail).font(.subheadline).foregroundStyle(.white.opacity(0.85))
            }
            .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
            switch finding {
            case .matches(_, let products):
                ScrollView {
                    VStack(spacing: 10) {
                        ForEach(products) { p in
                            Button { done(.product(p), photo) } label: { ProductRow(product: p).padding(10).background(.white, in: .rect(cornerRadius: 14)) }
                        }
                    }
                }.frame(maxHeight: 300)
                Button("None of these. Scan again") { again() }.frame(minHeight: 44)
            case .missing:
                Button("Add this product") { done(finding, photo) }.buttonStyle(PrimaryButton())
                Button("Scan again") { again() }.frame(minHeight: 44)
            case .unchecked(let code, _):
                Button("Check again") { check(code) }.buttonStyle(PrimaryButton())
                Button("Add this product") { done(finding, photo) }.frame(minHeight: 44)
                Button("Scan again") { again() }.frame(minHeight: 44)
            default:
                Button("Try again") { again() }.buttonStyle(PrimaryButton())
            }
        }
        .padding(20).frame(maxWidth: .infinity)
        .background(Color(red: 0.09, green: 0.17, blue: 0.14), in: .rect(cornerRadius: 24)).padding(.horizontal, 12).padding(.bottom, 8)
    }

    // MARK: Reading

    private func again() {
        work?.cancel()
        (photo, finding, regions, status, busy, beam) = (nil, nil, [], "", false, false)
        camera.start(codes: !labelOnly)
    }

    private func finish(_ answer: Finding) {
        (busy, beam) = (false, false)
        switch answer {
        case .product, .label: done(answer, photo)
        default:
            finding = answer
            AccessibilityNotification.Announcement("\(answer.notice.title). \(answer.notice.detail)").post()
        }
    }

    /// The live camera is sure of a barcode. The lookup starts at once and needs no photo.
    private func found(_ lock: Camera.Lock) {
        guard !busy, finding == nil else { return }
        (busy, status) = (true, "Barcode \(lock.code)")
        work = Task {
            async let answer = pantry.find(lock.code)
            try? await Task.sleep(for: .milliseconds(still ? 50 : 300))
            beam = true
            try? await Task.sleep(for: .milliseconds(still ? 250 : Int(Beam.pass * 1000)))
            if Task.isCancelled { return }
            status = "Looking up \(lock.code)"
            let result = await answer
            if !Task.isCancelled { finish(result) }
        }
    }

    private func check(_ code: String) {
        camera.pause()
        (finding, busy, beam, status) = (nil, true, true, "Looking up \(code)")
        work = Task {
            let result = await pantry.find(code)
            if !Task.isCancelled { finish(result) }
        }
    }

    private func lookUp() {
        guard let code = typedCode(typed) else { status = "Check the barcode. Its length or check digit is wrong."; return }
        check(code)
    }

    private func shoot() {
        guard !busy else { return }
        (busy, status) = (true, "Reading your photo")
        work = Task {
            let (frame, glimpsed) = await camera.freeze()
            if Task.isCancelled { return }
            (photo, beam) = (frame, true)
            await read(camera.photo(), glimpsed: glimpsed)
        }
    }

    private func sample(_ name: String) {
        read { Bundle.main.url(forResource: name, withExtension: "png").flatMap { try? Data(contentsOf: $0) } }
    }

    private func read(_ load: @escaping () async -> Data?) {
        guard !busy else { return }
        camera.pause()
        (busy, status) = (true, "Reading your photo")
        work = Task { await read(load(), glimpsed: false) }
    }

    private func read(_ data: Data?, glimpsed: Bool) async {
        // A full photo takes a moment to decode, so never on the main thread.
        let image = await Task.detached(priority: .userInitiated) { data.flatMap { PhotoReader.image($0) } }.value
        if Task.isCancelled { return }
        guard let image else { finish(.noPhoto); return }
        (photo, beam) = (UIImage(cgImage: image), true)
        // The beam crosses the photo once, even when the answer is ready sooner.
        async let pause: Void? = try? Task.sleep(for: .seconds(still ? 0.3 : Beam.pass))
        let result = await pantry.read(image, label: labelOnly)
        let answer = await pantry.interpret(result, label: labelOnly, glimpsed: glimpsed)
        await pause
        if Task.isCancelled { return }
        beam = false
        withAnimation(.easeOut(duration: 0.25)) { regions = result?.regions ?? [] }
        switch answer {
        case .product, .label:
            status = answer.notice.title
            try? await Task.sleep(for: .milliseconds(500))
            if Task.isCancelled { return }
        default: break
        }
        finish(answer)
    }
}

extension View {
    /// Opens the scanner. The camera starts with the tap, not after the opening animation, and stops when the scanner closes.
    func scanner(isPresented: Binding<Bool>, labelOnly: Bool = false, done: @escaping (Finding, UIImage?) -> Void) -> some View {
        modifier(ScannerCover(isPresented: isPresented, labelOnly: labelOnly, done: done))
    }
}

private struct ScannerCover: ViewModifier {
    @Environment(Camera.self) private var camera
    @Binding var isPresented: Bool
    let labelOnly: Bool, done: (Finding, UIImage?) -> Void
    func body(content: Content) -> some View {
        content
            .fullScreenCover(isPresented: $isPresented) { ScannerView(labelOnly: labelOnly, done: done) }
            .onChange(of: isPresented) { _, open in if open { camera.start(codes: !labelOnly) } else { camera.stop() } }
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
                    if beam { Beam() }
                }
            }
            .clipShape(.rect(cornerRadius: 14)).accessibilityElement().accessibilityLabel("Your photo")
    }
}

/// A bright line that starts at the top and passes down and up. Core Animation moves it, so work in the app cannot make it stutter.
struct Beam: UIViewRepresentable {
    /// Seconds from top to bottom.
    static let pass = 0.75

    final class Line: UIView {
        private let glow = CAGradientLayer(), line = CALayer()
        private var height = 0.0
        override init(frame: CGRect) {
            super.init(frame: frame)
            let color = UIColor(Color.beam)
            glow.colors = [0, 0.4, 0].map { color.withAlphaComponent($0).cgColor }
            line.backgroundColor = color.cgColor
            glow.addSublayer(line)
            layer.addSublayer(glow)
            (isUserInteractionEnabled, clipsToBounds) = (false, true)
        }
        required init?(coder: NSCoder) { nil }
        override func layoutSubviews() {
            super.layoutSubviews()
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            glow.bounds = CGRect(x: 0, y: 0, width: bounds.width, height: 90)
            line.frame = CGRect(x: 0, y: 43.5, width: bounds.width, height: 3)
            glow.position = CGPoint(x: bounds.midX, y: 0)
            CATransaction.commit()
            guard bounds.height > 0, bounds.height != height else { return }
            height = bounds.height
            let move = CABasicAnimation(keyPath: "position.y")
            (move.fromValue, move.toValue, move.duration) = (0, height, Beam.pass)
            (move.autoreverses, move.repeatCount, move.isRemovedOnCompletion) = (true, .infinity, false)
            move.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            glow.add(move, forKey: "sweep")
        }
    }
    func makeUIView(context: Context) -> Line { Line() }
    func updateUIView(_ view: Line, context: Context) {}
}

/// Four corner brackets.
struct Finder: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        let l = min(30, r.width / 3, r.height / 3)
        for (x, y, dx, dy) in [(r.minX, r.minY, 1.0, 1.0), (r.maxX, r.minY, -1, 1), (r.maxX, r.maxY, -1, -1), (r.minX, r.maxY, 1, -1)] {
            p.move(to: .init(x: x + dx * l, y: y))
            p.addQuadCurve(to: .init(x: x, y: y + dy * l), control: .init(x: x, y: y))
        }
        return p
    }
}
