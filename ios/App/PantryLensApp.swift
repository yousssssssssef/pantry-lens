import SwiftUI

@main
struct PantryLensApp: App {
    @State private var pantry = Pantry()
    @State private var camera = Camera()
    @Environment(\.scenePhase) private var phase
    var body: some Scene {
        WindowGroup {
            HomeView().environment(pantry).environment(pantry.community).environment(camera).tint(.leaf)
                .task {
                    camera.prepare()
                    await pantry.open()
                    await pantry.community.refresh()
                    if CommandLine.arguments.contains("--selftest") { await selfTest() }
                }
                .onChange(of: phase) { _, now in if now == .active { Task { await pantry.community.refresh() } } }
        }
    }
}

extension PantryLensApp {
    /// Started from the Mac with devicectl. Prints what this phone reads from the bundled samples.
    @MainActor func selfTest() async {
        setvbuf(stdout, nil, _IONBF, 0)
        print("selftest catalog", pantry.catalog?.count ?? 0, pantry.problem ?? "ok")
        for name in ["barcode", "label"] {
            guard let url = Bundle.main.url(forResource: name, withExtension: "png"),
                  let image = (try? Data(contentsOf: url)).flatMap({ PhotoReader.image($0) }) else { continue }
            let start = Date()
            let r = await pantry.read(image, label: name == "label")
            let ms = Int(Date().timeIntervalSince(start) * 1000)
            print("selftest", name, ms, "ms", r?.barcode ?? "-", r?.reading.facts.map { "\($0.key.rawValue)=\($0.value)" }.sorted() ?? ["failed"])
        }
        for query in ["nutella", "coca cola zero", "choclate"] {
            let start = Date()
            let found = await pantry.search(query)
            print("selftest search", query, Int(Date().timeIntervalSince(start) * 1000), "ms", found.first?.name ?? "-")
        }
        if case .product(let p) = await pantry.find("3017620422003") { print("selftest lookup", p.name, pantry.allergens(of: p)) }
        print("selftest done")
    }
}

extension Color {
    static let sprout = Color(red: 0.85, green: 0.97, blue: 0.67)
    static let ink = Color(red: 0.063, green: 0.184, blue: 0.145)
    static let leaf = Color(red: 0.07, green: 0.34, blue: 0.24)
    static let muted = Color(red: 0.32, green: 0.39, blue: 0.35)
    static let paper = Color(red: 0.98, green: 0.976, blue: 0.96)
    static let wash = Color(red: 0.925, green: 0.945, blue: 0.89)
    static let line = Color(red: 0.86, green: 0.87, blue: 0.835)
    static let beam = Color(red: 0.85, green: 1, blue: 0.48)
    static let good = Color(red: 0.11, green: 0.48, blue: 0.27)
    static let fair = Color(red: 0.54, green: 0.35, blue: 0)
    static let bad = Color(red: 0.70, green: 0.15, blue: 0.12)
}

extension Font {
    static func display(_ size: CGFloat, _ style: Font.TextStyle = .title) -> Font {
        .system(size: UIFontMetrics(forTextStyle: style == .largeTitle ? .largeTitle : .title2).scaledValue(for: size), weight: .bold, design: .rounded)
    }
}

struct PrimaryButton: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.headline).frame(maxWidth: .infinity, minHeight: 52)
            .foregroundStyle(.white).background(Color.ink, in: .capsule)
            .opacity(enabled ? 1 : 0.45).scaleEffect(configuration.isPressed ? 0.98 : 1)
            .animation(.easeOut(duration: 0.15), value: configuration.isPressed)
    }
}

struct QuietButton: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.headline).frame(maxWidth: .infinity, minHeight: 52)
            .foregroundStyle(Color.ink).background(.white, in: .rect(cornerRadius: 16))
            .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.line))
            .opacity(configuration.isPressed ? 0.7 : 1)
    }
}
