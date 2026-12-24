import AVFoundation
import Observation
import SwiftUI

struct Shot: Equatable {
    let id = UUID()
    let data: Data, code: String?
    static func == (a: Shot, b: Shot) -> Bool { a.id == b.id }
}

/// Watches for barcodes and takes photos. A barcode counts after several frames agree.
@Observable
final class Camera: NSObject, AVCaptureMetadataOutputObjectsDelegate, AVCapturePhotoCaptureDelegate, @unchecked Sendable {
    enum State {
        case idle, running, denied, missing
        var message: String {
            switch self {
            case .denied: "Allow camera access in Settings, or choose a photo."
            case .missing: "No camera is available here. Choose a photo or try a sample."
            default: "Starting the camera"
            }
        }
    }
    @MainActor private(set) var state = State.idle
    @MainActor private(set) var shot: Shot?
    @MainActor private(set) var lit = false
    @MainActor private(set) var hasLight = false

    @ObservationIgnored let session = AVCaptureSession()
    @ObservationIgnored private let queue = DispatchQueue(label: "camera")
    @ObservationIgnored private let output = AVCapturePhotoOutput()
    // Used on `queue` only.
    @ObservationIgnored private var device: AVCaptureDevice?
    @ObservationIgnored private var candidate: (code: String, count: Int, last: Date) = ("", 0, .distantPast)
    @ObservationIgnored private var agreed: String?
    @ObservationIgnored private var busy = false

    @MainActor func start() async {
        guard AVCaptureDevice.default(for: .video) != nil else { state = .missing; return }
        guard await AVCaptureDevice.requestAccess(for: .video) else { state = .denied; return }
        let (ready, light) = await withCheckedContinuation { done in
            queue.async { [self] in done.resume(returning: (configure(), device?.hasTorch ?? false)) }
        }
        (state, hasLight) = (ready ? .running : .missing, light)
    }

    private func configure() -> Bool {
        if device == nil {
            guard let camera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
                  let input = try? AVCaptureDeviceInput(device: camera) else { return false }
            let codes = AVCaptureMetadataOutput()
            session.beginConfiguration()
            session.sessionPreset = .photo
            guard session.canAddInput(input), session.canAddOutput(output), session.canAddOutput(codes) else {
                session.commitConfiguration()
                return false
            }
            session.addInput(input)
            session.addOutput(output)
            session.addOutput(codes)
            codes.setMetadataObjectsDelegate(self, queue: queue)
            codes.metadataObjectTypes = [.ean8, .ean13].filter(codes.availableMetadataObjectTypes.contains)
            session.commitConfiguration()
            if (try? camera.lockForConfiguration()) != nil {
                if camera.isFocusModeSupported(.continuousAutoFocus) { camera.focusMode = .continuousAutoFocus }
                // The wide lens cannot focus very close. A small zoom keeps the package at a sharp distance.
                camera.videoZoomFactor = min(1.6, camera.maxAvailableVideoZoomFactor)
                camera.unlockForConfiguration()
            }
            device = camera
        }
        (busy, agreed, candidate) = (false, nil, ("", 0, .distantPast))
        if !session.isRunning { session.startRunning() }
        return session.isRunning
    }

    @MainActor func stop() {
        lit = false
        queue.async { [self] in if session.isRunning { session.stopRunning() } }
    }
    @MainActor func pause() { queue.async { [self] in busy = true } }
    @MainActor func resume() { if state == .running { Task { await start() } } }

    @MainActor func toggleLight() {
        lit.toggle()
        let on = lit
        queue.async { [self] in
            guard let device, device.hasTorch, (try? device.lockForConfiguration()) != nil else { return }
            device.torchMode = on ? .on : .off
            device.unlockForConfiguration()
        }
    }

    func capture() { queue.async { [self] in take(nil) } }

    private func take(_ code: String?) {
        guard !busy, session.isRunning else { return }
        (busy, agreed) = (true, code)
        output.capturePhoto(with: AVCapturePhotoSettings(format: [AVVideoCodecKey: AVVideoCodecType.jpeg]), delegate: self)
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from connection: AVCaptureConnection) {
        let codes = objects.compactMap { ($0 as? AVMetadataMachineReadableCodeObject)?.stringValue }
        // Two products in view would make the choice arbitrary.
        guard !busy, Set(codes).count == 1, let code = codes.first, validCode(code) else { return }
        let now = Date()
        let same = candidate.code == code && now.timeIntervalSince(candidate.last) < 0.5
        candidate = (code, same ? candidate.count + 1 : 1, now)
        if candidate.count >= 4 { take(code) }
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        let data = photo.fileDataRepresentation()
        queue.async { [self] in
            guard let data else { busy = false; return }
            let taken = Shot(data: data, code: agreed)
            Task { @MainActor in shot = taken }
        }
    }
}

struct CameraPreview: UIViewRepresentable {
    let session: AVCaptureSession
    final class Preview: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
    }
    func makeUIView(context: Context) -> Preview {
        let view = Preview()
        let layer = view.layer as! AVCaptureVideoPreviewLayer
        layer.session = session
        layer.videoGravity = .resizeAspectFill
        return view
    }
    func updateUIView(_ view: Preview, context: Context) {}
}
