import SwiftUI
import UniformTypeIdentifiers

struct SettingsView: View {
    @EnvironmentObject private var store: EngineStore

    @State private var dataPath: String = ""
    @State private var enginePath: String = ""
    @State private var sf3dDir: String = ""
    @State private var clipFile: String = ""
    @State private var depthDir: String = ""
    @State private var blenderPath: String = ""
    @State private var saved = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Settings")
                        .font(.system(size: 28, weight: .semibold, design: .rounded))
                    Text("Local models, folders and the engine process.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }

                statusCard
                modelsCard
                pathsCard
                aboutCard
            }
            .padding(28)
            .frame(maxWidth: 880, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .scrollContentBackground(.hidden)
        .background(Theme.canvas)
        .onAppear(perform: load)
    }

    // MARK: Status

    private var statusCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Engine").font(.headline)
            HStack(spacing: 8) {
                Circle().fill(engineColor).frame(width: 8, height: 8)
                Text(engineText).font(.callout)
                Spacer()
                if case .ready = store.state {
                    Text("PID running").font(.caption).foregroundStyle(.secondary)
                }
            }
            if let python = store.capabilities["python"] as? String {
                statRow("Python", python)
            }
            if let platform = store.capabilities["platform"] as? String {
                statRow("Platform", platform)
            }
            if let blender = store.capabilities["blender"] as? String, !blender.isEmpty {
                statRow("Blender", (store.capabilities["blender_ready"] as? Bool) == true ? "Available" : "Found, not working")
            } else {
                statRow("Blender", "Not installed")
            }
            if let cpus = store.capabilities["cpus"] as? Int {
                statRow("CPU cores", "\(cpus)")
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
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
        case .ready: return "Ready"
        case .starting: return "Starting…"
        case .failed(let message): return message
        }
    }

    // MARK: Models

    private var modelsCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Local models").font(.headline)
            modelRow(
                title: "Stable Fast 3D",
                detail: "Photo → textured mesh",
                ready: store.ai3dReady,
                value: $sf3dDir,
                pickFile: false
            )
            modelRow(
                title: "CLIP ViT-B-32",
                detail: "Material prediction for SF3D",
                ready: !clipFile.isEmpty,
                value: $clipFile,
                pickFile: true
            )
            modelRow(
                title: "Depth Anything V2 Small",
                detail: "AI depth for reliefs",
                ready: store.depthReady,
                value: $depthDir,
                pickFile: false
            )
            HStack {
                Spacer()
                Button("Save model paths") {
                    Task {
                        await store.saveConfig([
                            "sf3d_dir": sf3dDir,
                            "sf3d_clip_file": clipFile,
                            "depth_dir": depthDir
                        ])
                        saved = true
                    }
                }
                .buttonStyle(.borderedProminent)
                .help("Save the three model paths to this computer")
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func modelRow(title: String, detail: String, ready: Bool, value: Binding<String>, pickFile: Bool) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Image(systemName: ready ? "checkmark.seal.fill" : "exclamationmark.triangle.fill")
                    .foregroundStyle(ready ? .green : .orange)
                    .font(.caption)
                Text(title).font(.callout.weight(.medium))
                Text(detail).font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button(pickFile ? "File…" : "Folder…") { choose(value: value, file: pickFile) }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .help(pickFile ? "Choose the CLIP weights file" : "Choose the \(title) model folder")
            }
            TextField("Path", text: value)
                .textFieldStyle(.roundedBorder)
                .font(.system(size: 11, design: .monospaced))
                .help("Absolute path to the \(title) \(pickFile ? "file" : "folder")")
        }
    }

    private func choose(value: Binding<String>, file: Bool) {
        if file {
            let panel = NSOpenPanel()
            panel.canChooseDirectories = false
            panel.allowsMultipleSelection = false
            if panel.runModal() == .OK, let url = panel.url { value.wrappedValue = url.path }
        } else {
            let panel = NSOpenPanel()
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.allowsMultipleSelection = false
            if panel.runModal() == .OK, let url = panel.url { value.wrappedValue = url.path }
        }
    }

    // MARK: Paths

    private var pathsCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Folders").font(.headline)
            VStack(alignment: .leading, spacing: 6) {
                Text("Engine folder").font(.caption).foregroundStyle(.secondary)
                HStack {
                    TextField("app folder with worker.py", text: $enginePath)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 11, design: .monospaced))
                        .help("Absolute path to the engine folder that contains worker.py")
                    Button("Choose…") {
                        let panel = NSOpenPanel()
                        panel.canChooseDirectories = true
                        panel.canChooseFiles = false
                        if panel.runModal() == .OK, let url = panel.url { enginePath = url.path }
                    }
                    .controlSize(.small)
                    .help("Choose the engine folder that contains worker.py")
                }
                Text("Restart the app after changing this.")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("Job data folder").font(.caption).foregroundStyle(.secondary)
                HStack {
                    TextField("Where models are stored", text: $dataPath)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 11, design: .monospaced))
                        .help("Folder where jobs, exports and spatial photos are saved")
                    Button("Choose…") {
                        let panel = NSOpenPanel()
                        panel.canChooseDirectories = true
                        panel.canChooseFiles = false
                        if panel.runModal() == .OK, let url = panel.url { dataPath = url.path }
                    }
                    .controlSize(.small)
                    .help("Choose the folder where jobs and exports are stored")
                    Button("Reveal") {
                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dataPath)])
                    }
                    .controlSize(.small)
                    .help("Reveal the job data folder in Finder")
                }
            }
            HStack {
                Spacer()
                Button("Save folders") {
                    store.setEnginePath(enginePath)
                    UserDefaults.standard.set(dataPath, forKey: "dataPath")
                    saved = true
                }
                .buttonStyle(.borderedProminent)
                .help("Save both folders; restart the app to apply the engine folder")
            }
            if saved {
                Text("Saved. Restart to apply the engine folder.")
                    .font(.caption)
                    .foregroundStyle(.green)
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    // MARK: About

    private var aboutCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("About").font(.headline)
            Text("3DAI turns photos, video, voice, audio and text into 3D-printable models, exports any common 3D format, and renders stereo pairs for spatial viewing.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Text("Everything runs on this Mac. Cloud engines are optional and only used if you add a key.")
                .font(.caption)
                .foregroundStyle(.tertiary)
            Text("Version 1.0.0 · MIT License. Local image-to-3D uses Stable Fast 3D — Powered by Stability AI (Stability AI Community License). 3D previews use SceneKit and three.js. See THIRD_PARTY_NOTICES.md for all credits.")
                .font(.caption2)
                .foregroundStyle(.tertiary)
                .fixedSize(horizontal: false, vertical: true)
            Link(destination: URL(string: "https://buymeacoffee.com/einnovoeg")!) {
                Label("Buy Me a Coffee", systemImage: "cup.and.saucer.fill")
                    .font(.caption)
            }
            .help("Support 3DAI development on Buy Me a Coffee")
            .padding(.top, 2)
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func statRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Spacer()
            Text(value).font(.caption.monospacedDigit())
        }
    }

    private func load() {
        dataPath = EngineStore.dataDirectory().path
        enginePath = store.enginePathText
        sf3dDir = store.config["sf3d_dir"] as? String ?? ""
        clipFile = store.config["sf3d_clip_file"] as? String ?? ""
        depthDir = store.config["depth_dir"] as? String ?? ""
        if let ai = store.capabilities["ai3d"] as? [String: Any] {
            if sf3dDir.isEmpty { sf3dDir = ai["dir"] as? String ?? "" }
            if clipFile.isEmpty { clipFile = ai["clip"] as? String ?? "" }
        }
        if let d = store.capabilities["depth"] as? [String: Any], depthDir.isEmpty {
            depthDir = d["dir"] as? String ?? ""
        }
    }
}
