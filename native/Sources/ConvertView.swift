import SwiftUI
import UniformTypeIdentifiers

/// Drop a mesh in, pick formats, get new files. This is the import/convert path.
struct ConvertView: View {
    @EnvironmentObject private var store: EngineStore
    @State private var isTargeted = false
    @State private var formats: Set<String> = ["stl", "glb", "3mf", "obj"]
    @State private var lastJobID: String?
    @State private var resize = false

    private var knownFormats: [String] {
        let ids = store.formats.compactMap { item -> String? in
            guard let id = item["id"] as? String else { return nil }
            if let available = item["available"] as? Bool, !available { return nil }
            return id
        }
        return ids.isEmpty
            ? ["stl", "stl_ascii", "obj", "ply", "glb", "gltf", "3mf", "amf", "off", "x3d", "usdz", "usda", "usdc", "dae", "fbx", "blend"]
            : ids
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Convert a 3D file")
                        .font(.system(size: 28, weight: .semibold, design: .rounded))
                    Text("Any supported format in, any format out — STL, OBJ, PLY, GLB/glTF, 3MF, AMF, OFF, X3D, USD, DAE, FBX and BLEND. Files are repaired and measured in millimetres along the way.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }

                dropCard
                if let id = lastJobID, let job = store.jobs.first(where: { $0.id == id }) {
                    resultCard(job)
                }
            }
            .padding(28)
            .frame(maxWidth: 880, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .scrollContentBackground(.hidden)
        .background(Theme.canvas)
    }

    private var dropCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 14) {
                Image(systemName: isTargeted ? "arrow.down.circle.fill" : "arrow.triangle.2.circlepath")
                    .font(.system(size: 26, weight: .light))
                    .foregroundStyle(isTargeted ? Color.accentColor : .secondary)
                    .frame(width: 34)
                VStack(alignment: .leading, spacing: 3) {
                    Text("Source model").font(.headline)
                    Text(store.attached.map(\.lastPathComponent).joined(separator: ", ").isEmpty
                         ? "STL, OBJ, PLY, GLB/glTF, 3MF, AMF, OFF, X3D, USD, DAE, FBX or BLEND"
                         : store.attached.map(\.lastPathComponent).joined(separator: ", "))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                Spacer()
                Button("Choose…") { pick() }
                    .buttonStyle(.bordered)
                    .help("Choose one 3D file to convert")
                    .accessibilityIdentifier("convert.choose")
            }

            Divider()

            Text("Write these formats").font(.caption).foregroundStyle(.secondary)
                            FlexibleChips(items: knownFormats) { id in
                    FormatChip(id: id, selected: formats.contains(id)) {
                    if formats.contains(id) {
                        if formats.count > 1 { formats.remove(id) }
                    } else {
                        formats.insert(id)
                    }
                }
            }

            HStack(spacing: 14) {
                Toggle("Solidify watertight", isOn: $store.watertight)
                    .toggleStyle(.checkbox)
                    .help("Try to close holes so the converted mesh is watertight")
                Toggle("Smooth surface", isOn: Binding(
                    get: { store.smoothing > 0 },
                    set: { store.smoothing = $0 ? 2 : 0 }
                ))
                .toggleStyle(.checkbox)
                .help("Smooth the surface lightly before export")
                Toggle("Resize to \(Int(store.maxMM)) mm", isOn: $resize)
                    .toggleStyle(.checkbox)
                    .help("Scale the converted model so its longest side matches the Studio size slider")
                Spacer()
                Button {
                    Task { await convert() }
                } label: {
                    Label("Convert", systemImage: "arrow.right.circle.fill")
                        .padding(.vertical, 3)
                }
                .buttonStyle(.borderedProminent)
                .disabled(store.attached.isEmpty || store.busy)
                .help("Repair the file, scale it if requested, and write the chosen formats")
                .accessibilityIdentifier("convert.run")
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(isTargeted ? Color.accentColor : Theme.stroke, lineWidth: isTargeted ? 1.5 : 1)
        )
        .onDrop(of: [.fileURL], isTargeted: $isTargeted) { providers in
            for provider in providers {
                _ = provider.loadObject(ofClass: URL.self) { url, _ in
                    guard let url else { return }
                    Task { @MainActor in
                        store.attached = [url]
                        store.mode = "import"
                    }
                }
            }
            return true
        }
    }

    private func resultCard(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(job.title).font(.headline)
                Spacer()
                Button("Open in Library") {
                    store.selectedJobID = job.id
                    store.section = .library
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
                .disabled(!job.isDone)
                .help("Open this object in the Library for 3D preview, spatial photos and more exports")
                if job.isRunning {
                    ProgressView(value: Double(job.progress), total: 100)
                        .frame(width: 160)
                        .help("Conversion progress: \(job.progress)%")
                } else {
                    Text(job.isDone ? "Done" : job.status.capitalized)
                        .font(.caption)
                        .foregroundStyle(job.isDone ? .green : .orange)
                }
            }
            if let error = job.error, !error.isEmpty {
                Text(error).font(.caption).foregroundStyle(.red)
            }
            ForEach(job.outputs.filter(\.is3D), id: \.id) { output in
                Button {
                    NSWorkspace.shared.activateFileViewerSelecting([output.url])
                } label: {
                    HStack(spacing: 8) {
                        Image(systemName: "doc")
                        Text(output.label.isEmpty ? output.name : output.label)
                        Spacer()
                        Text(ByteCountFormatter.string(fromByteCount: Int64(output.size), countStyle: .file))
                            .foregroundStyle(.secondary)
                    }
                    .font(.caption)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Reveal \(output.name) in Finder")
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .task(id: job.id) {
            while job.isRunning {
                try? await Task.sleep(nanoseconds: 900_000_000)
                await store.refreshJob(job.id)
            }
        }
    }

    private func pick() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        panel.message = "Choose a 3D file to convert"
        if let meshType = UTType("public.3d-content") {
            panel.allowedContentTypes = [meshType, .data]
        }
        if panel.runModal() == .OK, let url = panel.url {
            store.attached = [url]
            store.mode = "import"
        }
    }

    private func convert() async {
        store.busy = true
        store.mode = "import"
        let files = store.attached.map { ["path": $0.path, "name": $0.lastPathComponent, "mime": store.mimeType(for: $0)] }
        let payload: [String: Any] = [
            "mode": "import",
            "prompt": store.prompt,
            "files": files,
            "options": [
                "quality": store.quality,
                "max_mm": store.maxMM,
                "formats": Array(formats),
                "repair": true,
                "resize": resize,
                "watertight": store.watertight,
                "smooth": Int(store.smoothing)
            ]
        ]
        do {
            if let result = try await store.client.call("generate", payload) as? [String: Any] {
                lastJobID = result["id"] as? String
                await store.refreshState()
            }
        } catch {
            store.banner = error.localizedDescription
        }
        store.busy = false
    }
}
