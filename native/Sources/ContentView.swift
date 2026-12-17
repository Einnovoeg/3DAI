import SwiftUI

/// Root window layout: a native macOS sidebar for the four top-level places,
/// a detail pane for the selected place, and one shared toolbar.
///
/// The detail pane uses system window colors instead of a hard-coded dark
/// canvas, so the app follows the Mac's Light/Dark appearance setting.
struct ContentView: View {
    @EnvironmentObject private var store: EngineStore
    @State private var highlightedSection: AppSection? = .studio
    @State private var showWelcome = false
    @AppStorage("hasSeenWelcome") private var hasSeenWelcome = false

    var body: some View {
        NavigationSplitView {
            sidebar
                .navigationSplitViewColumnWidth(min: 220, ideal: 250, max: 300)
        } detail: {
            detail
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Theme.canvas)
                .animation(.easeInOut(duration: 0.18), value: store.section)
        }
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button {
                    Task { await store.generate() }
                } label: {
                    Label(store.busy ? "Working…" : "Generate", systemImage: "cube")
                }
                .disabled(store.busy || store.state != .ready)
                .help("Generate a model from the prompt and attachments (⌘↩)")
            }
            ToolbarItem(placement: .primaryAction) {
                Button {
                    if let job = store.selectedJob, let dir = URL(string: "file://" + job.jobDir) {
                        NSWorkspace.shared.activateFileViewerSelecting([dir])
                    } else {
                        NSWorkspace.shared.activateFileViewerSelecting([EngineStore.dataDirectory()])
                    }
                } label: {
                    Label("Reveal files", systemImage: "folder")
                }
                .help("Show this job's files in Finder")
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in
            store.shutdown()
        }
        .onAppear {
            if !hasSeenWelcome { showWelcome = true }
        }
        .sheet(isPresented: $showWelcome) {
            WelcomeView {
                hasSeenWelcome = true
                showWelcome = false
            }
            .interactiveDismissDisabled()
        }
    }

    // MARK: - Sidebar

    private var sidebar: some View {
        List(selection: $highlightedSection) {
            Section {
                ForEach(AppSection.allCases) { section in
                    HStack(spacing: 8) {
                        Label(section.title, systemImage: section.icon)
                        Spacer(minLength: 4)
                        ShortcutHint(keys: section.shortcut)
                            .opacity(0.7)
                    }
                    .tag(Optional(section))
                    .help("\(sectionHint(section)) (\(section.shortcut))")
                }
            }
            if !store.jobs.isEmpty {
                Section("Recent models") {
                    ForEach(store.jobs.prefix(30)) { job in
                        JobRow(job: job)
                            .tag(Optional<AppSection>.none)
                            .onTapGesture {
                                store.selectedJobID = job.id
                                store.section = .library
                                highlightedSection = .library
                            }
                            .help("Open \(job.title) in the Library")
                            .listRowBackground(
                                store.selectedJobID == job.id && store.section == .library
                                    ? Color.accentColor.opacity(0.15)
                                    : Color.clear
                            )
                    }
                }
            }
        }
        .listStyle(.sidebar)
        .safeAreaInset(edge: .bottom) {
            VStack(alignment: .leading, spacing: 8) {
                Divider()
                // One engine-status line for the whole window. The symbol,
                // text and color each carry the state, so color is never the
                // only signal. The toolbar button area stays free of a second
                // copy of this status.
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: EngineStatusStyle.symbol(for: store.state))
                        .foregroundStyle(EngineStatusStyle.color(for: store.state))
                        .font(.caption)
                        .accessibilityHidden(true)
                    Text(engineText)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(3)
                        .fixedSize(horizontal: false, vertical: true)
                        .help("Engine status: \(engineText)")
                        .accessibilityIdentifier("sidebar.engine-status")
                }
                // The only external link in the app: support the author.
                Link(destination: URL(string: "https://buymeacoffee.com/einnovoeg")!) {
                    Label("Buy Me a Coffee", systemImage: "cup.and.saucer.fill")
                        .font(.caption)
                }
                .help("Support 3DAI development on Buy Me a Coffee")
            }
            .padding(.horizontal, 12)
            .padding(.bottom, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .onChange(of: highlightedSection) { _, newValue in
            if let newValue { store.section = newValue }
        }
        .onChange(of: store.section) { _, newValue in
            if highlightedSection != newValue { highlightedSection = newValue }
        }
    }

    private func sectionHint(_ section: AppSection) -> String {
        switch section {
        case .studio: return "Studio: make a model from a prompt, photo, video or 3D file"
        case .library: return "Library: preview saved models, exports and Apple spatial photos and videos"
        case .convert: return "Convert: change any 3D file into another format"
        case .settings: return "Settings: model downloads, folders, voice and optional keys"
        }
    }

    // MARK: - Detail

    @ViewBuilder
    private var detail: some View {
        Group {
            switch store.section {
            case .studio:
                StudioView()
            case .library:
                LibraryView()
            case .convert:
                ConvertView()
            case .settings:
                SettingsView()
            }
        }
    }

    private var engineText: String {
        switch store.state {
        case .ready: return "Engine ready"
        case .starting: return "Starting engine…"
        case .failed(let message): return message
        }
    }
}

// MARK: - Shared colors and status style

/// Semantic colors for chrome and surfaces. These follow the system
/// Light/Dark appearance and increase-contrast settings, so no screen hard-codes
/// a dark gradient or white-on-black translucency.
enum Theme {
    /// Window background behind scrollable pages.
    static let canvas = Color(nsColor: .windowBackgroundColor)
    /// Opaque surface for grouped settings rows, drop targets and inset panels.
    static let panel = Color(nsColor: .controlBackgroundColor)
    /// Surface for editable text areas.
    static let field = Color(nsColor: .textBackgroundColor)
    /// Hairline border for drop targets, chips and grouped panels.
    static let stroke = Color(nsColor: .separatorColor)
}

/// Shared glyph and color for the engine state. The glyph is always shown next
/// to a text label, so a color-blind user can still tell the three states apart.
enum EngineStatusStyle {
    static func color(for state: EngineState) -> Color {
        switch state {
        case .ready: return .green
        case .starting: return .orange
        case .failed: return .red
        }
    }

    static func symbol(for state: EngineState) -> String {
        switch state {
        case .ready: return "checkmark.circle.fill"
        case .starting: return "hourglass"
        case .failed: return "exclamationmark.triangle.fill"
        }
    }
}

// MARK: - Shortcut hints

/// Small keycap-style chip shown beside actions that have a menu shortcut.
/// The key symbol is decorative; the control it sits beside has the tooltip.
struct ShortcutHint: View {
    let keys: String

    var body: some View {
        Text(keys)
            .font(.system(.caption, design: .rounded).weight(.medium))
            .foregroundStyle(.secondary)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(.quaternary, in: RoundedRectangle(cornerRadius: 4, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 4, style: .continuous).strokeBorder(Theme.stroke, lineWidth: 0.5))
            .accessibilityHidden(true)
    }
}

/// One shortcut row: what it does on the left, the key chip on the right.
struct ShortcutRow: View {
    let title: String
    let keys: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(title)
                .font(.callout)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            ShortcutHint(keys: keys)
        }
        .help("\(title): \(keys)")
    }
}

/// Make a finished file draggable out of the app (to Finder, Blender or any
/// other 3D tool) when its path exists.
private struct DraggableFileModifier: ViewModifier {
    let url: URL?
    let active: Bool

    @ViewBuilder
    func body(content: Content) -> some View {
        if active, let url {
            content.draggable(url)
        } else {
            content
        }
    }
}

extension View {
    func draggableFile(_ url: URL?) -> some View {
        modifier(DraggableFileModifier(url: url, active: url?.path.isEmpty == false))
    }
}

// MARK: - Welcome card

/// One-time first-launch card. It teaches the main shortcuts in one short
/// step; Return (the default action) dismisses it and lands in Studio.
struct WelcomeView: View {
    let onDone: () -> Void

    var body: some View {
        VStack(spacing: 18) {
            Image(nsImage: NSApp.applicationIconImage)
                .resizable()
                .frame(width: 76, height: 76)
                .help("3DAI app icon")
            VStack(spacing: 6) {
                Text("Welcome to 3DAI")
                    .font(.title2.weight(.semibold))
                Text("Turn a prompt, photo, video or 3D file into a printable model. Everything stays on this Mac.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
            VStack(spacing: 8) {
                ShortcutRow(title: "Studio", keys: "⌘1")
                ShortcutRow(title: "Library — preview, print check, share", keys: "⌘2")
                ShortcutRow(title: "Convert", keys: "⌘3")
                ShortcutRow(title: "Generate, or run Convert", keys: "⌘↩")
                ShortcutRow(title: "Search models in Library", keys: "⌘F")
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.panel, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Theme.stroke))
            Text("Drop files into Studio or Convert. Drag finished files out to Finder or another 3D app.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            Button("Get started") { onDone() }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .keyboardShortcut(.defaultAction)
                .help("Close this card and start in Studio (Return)")
                .accessibilityIdentifier("welcome.get-started")
        }
        .padding(28)
        .frame(width: 460)
        .background(Theme.canvas)
    }
}

// MARK: - Sidebar job row

/// One recent model in the sidebar: thumbnail, title and a one-line truth
/// summary (error, progress stage, or print size).
struct JobRow: View {
    let job: Job

    var body: some View {
        HStack(spacing: 10) {
            thumbnail
            VStack(alignment: .leading, spacing: 2) {
                Text(job.title)
                    .font(.callout)
                    .lineLimit(1)
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            if job.isRunning {
                ProgressView().controlSize(.small)
            }
        }
        .contentShape(Rectangle())
        .help(subtitle.isEmpty ? job.title : "\(job.title) — \(subtitle)")
    }

    private var subtitle: String {
        if let error = job.error, !error.isEmpty { return error }
        if job.isRunning { return job.stage.isEmpty ? "Working…" : job.stage }
        if job.isDone { return "\(job.facesText) triangles · \(job.extentText)" }
        return job.status.capitalized
    }

    @ViewBuilder
    private var thumbnail: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .fill(.quaternary)
            if let url = job.thumbURL, let image = NSImage(contentsOf: url) {
                Image(nsImage: image)
                    .resizable()
                    .aspectRatio(contentMode: .fill)
            } else {
                Image(systemName: symbol)
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(width: 30, height: 30)
        .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
    }

    /// Engine glyph for jobs without a rendered thumbnail. No sparkle icon:
    /// every engine gets a symbol that describes what it produces.
    private var symbol: String {
        switch job.engine {
        case "ai3d": return "cube.transparent"
        case "relief", "lithophane": return "square.stack.3d.up"
        case "import": return "arrow.triangle.2.circlepath"
        case "cloud": return "cloud"
        default: return "cube"
        }
    }
}
