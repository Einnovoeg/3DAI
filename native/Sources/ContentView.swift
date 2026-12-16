import SwiftUI

struct ContentView: View {
    @EnvironmentObject private var store: EngineStore
    @State private var highlightedSection: AppSection? = .studio

    var body: some View {
        NavigationSplitView {
            sidebar
                .navigationSplitViewColumnWidth(min: 220, ideal: 250, max: 300)
        } detail: {
            detail
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Theme.canvas)
        }
        .toolbar {
            ToolbarItem(placement: .status) {
                statusBadge
            }
            ToolbarItemGroup(placement: .primaryAction) {
                Button {
                    Task { await store.generate() }
                } label: {
                    Label(store.busy ? "Working…" : "Generate", systemImage: "bolt.fill")
                }
                .disabled(store.busy || store.state != .ready)
                .help("Generate a model from the prompt and attachments")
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
    }

    // MARK: Sidebar

    private var sidebar: some View {
        List(selection: $highlightedSection) {
            Section {
                ForEach(AppSection.allCases) { section in
                    Label(section.title, systemImage: section.icon)
                        .tag(Optional(section))
                        .help(sectionHint(section))
                }
            }
            if !store.jobs.isEmpty {
                Section("Recent") {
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
                                    ? Color.accentColor.opacity(0.16)
                                    : Color.clear
                            )
                    }
                }
            }
        }
        .listStyle(.sidebar)
        .safeAreaInset(edge: .bottom) {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                HStack(spacing: 6) {
                    Circle()
                        .fill(engineColor)
                        .frame(width: 7, height: 7)
                    Text(engineText)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                        .help("Engine status: \(engineText)")
                }
                // The only external link in the app: support the author.
                Link(destination: URL(string: "https://buymeacoffee.com/einnovoeg")!) {
                    Label("Buy Me a Coffee", systemImage: "cup.and.saucer.fill")
                        .font(.caption)
                }
                .help("Support 3DAI development on Buy Me a Coffee")
                .padding(.horizontal, 10)
                .padding(.bottom, 8)
            }
        }
        .onChange(of: highlightedSection) { _, newValue in
            if let newValue { store.section = newValue }
        }
        .onChange(of: store.section) { _, newValue in
            if highlightedSection != newValue { highlightedSection = newValue }
        }
    }

    // MARK: Detail

    /// Hover hint for a sidebar section.
    private func sectionHint(_ section: AppSection) -> String {
        switch section {
        case .studio: return "Studio: make a model from a prompt, photo, video or 3D file"
        case .library: return "Library: preview saved models, exports and Apple spatial photos and videos"
        case .convert: return "Convert: change any 3D file into another format"
        case .settings: return "Settings: engine folder, model paths and data folder"
        }
    }

    @ViewBuilder
    private var detail: some View {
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

    private var engineColor: Color {
        switch store.state {
        case .ready: return .green
        case .starting: return .orange
        case .failed: return .red
        }
    }

    private var engineText: String {
        switch store.state {
        case .ready: return "Engine ready"
        case .starting: return "Starting engine…"
        case .failed(let message): return message
        }
    }

    private var statusBadge: some View {
        HStack(spacing: 6) {
            Circle().fill(engineColor).frame(width: 7, height: 7)
            Text(engineText).font(.caption).foregroundStyle(.secondary)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 4)
        .background(.quaternary.opacity(0.5), in: Capsule())
    }
}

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
                    .font(.caption2)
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
                .fill(Color.black.opacity(0.25))
            if let url = job.thumbURL, let image = NSImage(contentsOf: url) {
                Image(nsImage: image)
                    .resizable()
                    .aspectRatio(contentMode: .fill)
            } else {
                Image(systemName: symbol)
                    .font(.system(size: 14))
                    .foregroundStyle(.secondary)
            }
        }
        .frame(width: 30, height: 30)
        .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
    }

    private var symbol: String {
        switch job.engine {
        case "ai3d": return "cube.transparent"
        case "relief", "lithophane": return "square.stack.3d.up"
        case "import": return "arrow.triangle.2.circlepath"
        default: return "sparkles"
        }
    }
}

enum Theme {
    static let canvas = LinearGradient(
        colors: [Color(red: 0.09, green: 0.10, blue: 0.13), Color(red: 0.06, green: 0.07, blue: 0.09)],
        startPoint: .topLeading,
        endPoint: .bottomTrailing
    )
    static let card = Color.white.opacity(0.045)
    static let stroke = Color.white.opacity(0.08)
}
