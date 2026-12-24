import AVFoundation
import CoreImage
import Observation
import OSLog
import SwiftUI

private let log = Logger(subsystem: "PantryLens", category: "camera")

/// Watches for barcodes and takes photos. One instance is prepared at launch and reused,
/// but it only runs while a scanner is open.
@Observable
final class Camera: NSObject, AVCaptureMetadataOutputObjectsDelegate, AVCaptureVideoDataOutputSampleBufferDelegate,
                    AVCapturePhotoCaptureDelegate, @unchecked Sendable {
    enum State {
        case idle, running, denied, missing
        var message: String {
            switch self {
            case .denied: "Allow camera access in Settings, or choose a photo."
            case .missing: "No camera is available here. Choose a photo or try a sample."
            default: ""
            }
        }
    }
    /// The barcode in view. `box` is in the coordinates of the preview.
    enum Sight: Equatable { case none, one(CGRect), several }
    /// A barcode that enough frames agreed on, with the frame that showed it.
    struct Lock: Equatable {
        let id = UUID()
        let code: String, box: CGRect, image: UIImage
        static func == (a: Lock, b: Lock) -> Bool { a.id == b.id }
    }
    @MainActor private(set) var state = State.idle
    @MainActor private(set) var sight = Sight.none
    @MainActor private(set) var lock: Lock?
    @MainActor private(set) var lit = false
    @MainActor private(set) var hasLight = false
    /// Milliseconds from `start` to the first camera frame.
    @MainActor private(set) var opening: Int?

    @MainActor @ObservationIgnored private var wanted = false
    @MainActor @ObservationIgnored private var asked = Date()
    /// Set by the simulator's `--demo` option, which has no camera.
    @MainActor private(set) var demo: UIImage?

    /// Connected before the session starts. Connecting a running session blocks the main thread.
    @ObservationIgnored let preview: AVCaptureVideoPreviewLayer
    @ObservationIgnored private let session = AVCaptureSession()
    @ObservationIgnored private let queue = DispatchQueue(label: "camera", qos: .userInitiated)
    @ObservationIgnored private let photos = AVCapturePhotoOutput()
    @ObservationIgnored private let context = CIContext(options: [.cacheIntermediates: false])
    // Used on `queue` only.
    @ObservationIgnored private var device: AVCaptureDevice?
    @ObservationIgnored private var tracker = Tracker()
    @ObservationIgnored private var frame: CVPixelBuffer?
    @ObservationIgnored private var watching = false
    @ObservationIgnored private var closer = false
    @ObservationIgnored private var waiting: CheckedContinuation<Data?, Never>?
    /// The wide lens cannot focus very close. A small zoom keeps the package at a sharp distance.
    private static let rest = 1.6

    override init() {
        preview = AVCaptureVideoPreviewLayer(session: session)
        preview.videoGravity = .resizeAspectFill
        super.init()
    }

    // MARK: Opening

    /// Sets the camera up without switching it on. Does nothing before the person has allowed the camera.
    func prepare() {
        guard AVCaptureDevice.authorizationStatus(for: .video) == .authorized else { return }
        queue.async { [self] in _ = configure() }
    }

    /// `codes`: look for barcodes. Safe to call again while running.
    @MainActor func start(codes: Bool) {
        (wanted, asked, opening) = (true, Date(), nil)
        (sight, lock) = (.none, nil)
        #if targetEnvironment(simulator)
        if startDemo() { return }
        #endif
        Task {
            guard await AVCaptureDevice.requestAccess(for: .video) else { state = .denied; return }
            // The scanner may have closed while the person was deciding.
            guard wanted else { return }
            queue.async { [self] in
                let ready = configure()
                if ready, !session.isRunning { session.startRunning() }
                (watching, tracker) = (codes && ready, Tracker())
                let (on, light) = (session.isRunning, device?.hasTorch ?? false)
                onMain { (self.state, self.hasLight) = (on ? .running : .missing, light) }
            }
        }
    }

    @MainActor func stop() {
        (wanted, lit, sight, lock, state) = (false, false, .none, nil, state == .running ? .idle : state)
        queue.async { [self] in
            (watching, frame) = (false, nil)
            waiting?.resume(returning: nil)
            waiting = nil
            zoom(closer: false)
            if session.isRunning { session.stopRunning() }
        }
    }

    /// Stop looking for barcodes while a photo is read. The picture stays on, so that scanning again is instant.
    @MainActor func pause() {
        sight = .none
        queue.async { [self] in watching = false }
    }

    private func configure() -> Bool {
        if device != nil { return true }
        guard let camera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
              let input = try? AVCaptureDeviceInput(device: camera) else { return false }
        let codes = AVCaptureMetadataOutput(), frames = AVCaptureVideoDataOutput()
        session.beginConfiguration()
        // Full HD frames can be shown and kept at once. Photos still use the sensor's full detail.
        session.sessionPreset = .hd1920x1080
        guard session.canAddInput(input) else { session.commitConfiguration(); return false }
        session.addInput(input)
        for output in [photos, codes, frames] {
            guard session.canAddOutput(output) else {
                session.outputs.forEach(session.removeOutput)
                session.removeInput(input)
                session.commitConfiguration()
                return false
            }
            session.addOutput(output)
        }
        codes.setMetadataObjectsDelegate(self, queue: queue)
        codes.metadataObjectTypes = [.ean8, .ean13, .upce].filter(codes.availableMetadataObjectTypes.contains)
        frames.setSampleBufferDelegate(self, queue: queue)
        session.commitConfiguration()
        if let most = camera.activeFormat.supportedMaxPhotoDimensions.last { photos.maxPhotoDimensions = most }
        device = camera
        if (try? camera.lockForConfiguration()) != nil {
            if camera.isFocusModeSupported(.continuousAutoFocus) { camera.focusMode = .continuousAutoFocus }
            camera.videoZoomFactor = min(Self.rest, camera.maxAvailableVideoZoomFactor)
            camera.unlockForConfiguration()
        }
        // The first conversion compiles shaders. Do that now, not when a barcode is found.
        var blank: CVPixelBuffer?
        CVPixelBufferCreate(nil, 64, 64, kCVPixelFormatType_420YpCbCr8BiPlanarFullRange, [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &blank)
        _ = blank.flatMap(still)
        return true
    }

    // MARK: Light and zoom

    @MainActor func toggleLight() {
        lit.toggle()
        let on = lit
        queue.async { [self] in
            guard let device, device.hasTorch, (try? device.lockForConfiguration()) != nil else { return }
            device.torchMode = on ? .on : .off
            device.unlockForConfiguration()
        }
    }

    /// Enlarges a distant barcode with the lens, which adds real detail.
    private func zoom(closer now: Bool) {
        guard now != closer, let device, (try? device.lockForConfiguration()) != nil else { return }
        closer = now
        device.cancelVideoZoomRamp()
        let factor = min(now ? Self.rest * 1.8 : Self.rest, device.maxAvailableVideoZoomFactor)
        if session.isRunning { device.ramp(toVideoZoomFactor: factor, withRate: 4) } else { device.videoZoomFactor = factor }
        device.unlockForConfiguration()
    }

    // MARK: Barcodes

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard watching else { return }
        let time = CACurrentMediaTime()
        let found = objects.compactMap { $0 as? AVMetadataMachineReadableCodeObject }
        let seen = found.map { o -> Tracker.Seen in
            let short = o.type == .upce, code = checkedCode(o.stringValue, short: short)
            guard let code, o.corners.count == 4 else { return .init(code: code, clear: false) }
            // The longest side in pixels of the full HD frame.
            let sides = zip(o.corners, o.corners.dropFirst()).map { hypot(($0.x - $1.x) * 1920, ($0.y - $1.y) * 1080) }
            return .init(code: code, clear: PhotoReader.readable(code, width: sides.max() ?? 0, short: short))
        }
        let agreed = tracker.see(seen, at: time)
        guard case .one = tracker.view, let i = seen.firstIndex(where: { $0.code != nil }) else {
            show(tracker.view, nil)
            return
        }
        if let agreed, let image = still() {
            watching = false
            show(tracker.view, found[i], lock: (agreed, image))
            return
        }
        // Zooming keeps the middle, so only a barcode near it stays in the picture.
        let b = found[i].bounds
        if !seen[i].clear, abs(b.midX - 0.5) < 0.2, abs(b.midY - 0.5) < 0.2 { zoom(closer: true) }
        show(tracker.view, found[i])
    }

    private func show(_ view: Tracker.View, _ object: AVMetadataObject?, lock agreed: (String, UIImage)? = nil) {
        onMain { [self] in
            guard wanted, lock == nil else { return }
            switch view {
            case .none: if sight != .none { sight = .none }
            case .several: if sight != .several { sight = .several }
            case .one:
                guard let box = object.flatMap({ preview.transformedMetadataObject(for: $0) })?.bounds else { return }
                sight = .one(box)
                if let (code, image) = agreed { lock = Lock(code: code, box: box, image: image) }
            }
        }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput buffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        let first = frame == nil
        frame = buffer.imageBuffer
        if first {
            onMain { [self] in
                guard wanted, opening == nil else { return }
                opening = Int(Date().timeIntervalSince(asked) * 1000)
                log.info("First frame after \(self.opening ?? 0) ms")
            }
        }
        // Losing a barcode is not always reported, so the clock decides.
        if watching, tracker.expire(at: CACurrentMediaTime()) {
            zoom(closer: false)
            show(.none, nil)
        }
    }

    // MARK: Photos

    private func still(_ buffer: CVPixelBuffer) -> UIImage? {
        let upright = CIImage(cvPixelBuffer: buffer).oriented(.right)
        return context.createCGImage(upright, from: upright.extent).map { UIImage(cgImage: $0) }
    }
    private func still() -> UIImage? { frame.flatMap(still) }

    /// The current frame, to show while the full photo is taken, and whether a barcode was in view.
    @MainActor func freeze() async -> (image: UIImage?, glimpsed: Bool) {
        sight = .none
        return await withCheckedContinuation { done in
            queue.async { [self] in
                watching = false
                done.resume(returning: (still(), tracker.glimpsed(at: CACurrentMediaTime())))
            }
        }
    }

    /// A photo with the sensor's full detail.
    func photo() async -> Data? {
        await withCheckedContinuation { done in
            queue.async { [self] in
                guard session.isRunning, waiting == nil else { done.resume(returning: nil); return }
                waiting = done
                let settings = AVCapturePhotoSettings(format: [AVVideoCodecKey: AVVideoCodecType.jpeg])
                settings.maxPhotoDimensions = photos.maxPhotoDimensions
                photos.capturePhoto(with: settings, delegate: self)
            }
        }
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        let data = photo.fileDataRepresentation()
        queue.async { [self] in
            waiting?.resume(returning: data)
            waiting = nil
        }
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishCaptureFor settings: AVCaptureResolvedPhotoSettings, error: Error?) {
        // Only still waiting if no photo arrived.
        queue.async { [self] in
            waiting?.resume(returning: nil)
            waiting = nil
        }
    }

    /// Keeps the order of events, which separate tasks would not.
    private func onMain(_ work: @escaping @MainActor () -> Void) {
        DispatchQueue.main.async { MainActor.assumeIsolated(work) }
    }
}

#if targetEnvironment(simulator)
extension Camera {
    /// `--demo 3017620422003` shows a drawn package and finds that barcode, because the simulator has no camera.
    @MainActor private func startDemo() -> Bool {
        guard let i = CommandLine.arguments.firstIndex(of: "--demo"), CommandLine.arguments.count > i + 1,
              let bars = Bundle.main.url(forResource: "barcode", withExtension: "png").flatMap({ UIImage(contentsOfFile: $0.path) })
        else { return false }
        let code = CommandLine.arguments[i + 1], size = CGSize(width: 1080, height: 1920), spot = CGRect(x: 590, y: 1050, width: 300, height: 154)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let image = UIGraphicsImageRenderer(size: size, format: format).image { c in
            UIColor.brown.setFill(); c.fill(.init(origin: .zero, size: size))
            UIColor.systemTeal.setFill(); c.fill(.init(x: 180, y: 380, width: 760, height: 1150))
            bars.draw(in: spot)
        }
        (demo, state) = (image, .running)
        Task {
            func box() -> CGRect {
                let b = preview.bounds.size, s = max(b.width / size.width, b.height / size.height)
                return CGRect(x: spot.minX * s + (b.width - size.width * s) / 2, y: spot.minY * s + (b.height - size.height * s) / 2,
                              width: spot.width * s, height: spot.height * s)
            }
            // Seen, lost, two codes, then seen again and agreed.
            for (step, wait) in [(1, 1.5), (0, 1.0), (2, 1.0), (1, 1.5), (3, 0.6)] {
                try? await Task.sleep(for: .seconds(wait))
                guard wanted, lock == nil else { return }
                sight = step == 0 ? .none : step == 2 ? .several : .one(box())
                if step == 3 { lock = Lock(code: code, box: box(), image: image) }
            }
        }
        return true
    }
}
#endif

/// Shows the camera's one preview layer in whichever scanner is open.
struct CameraPreview: UIViewRepresentable {
    let layer: AVCaptureVideoPreviewLayer
    final class Preview: UIView {
        var shown: CALayer?
        override func layoutSubviews() {
            super.layoutSubviews()
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            if shown?.superlayer === layer { shown?.frame = bounds }
            CATransaction.commit()
        }
    }
    func makeUIView(context: Context) -> Preview {
        let view = Preview()
        view.shown = layer
        view.layer.addSublayer(layer)
        return view
    }
    func updateUIView(_ view: Preview, context: Context) {}
}
