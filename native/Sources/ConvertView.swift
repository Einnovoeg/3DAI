import SwiftUI
import UniformTypeIdentifiers

/// Convert: drop one 3D file in, pick export formats, get new files. This is
/// the import/convert path and shares the engine worker with Studio.
struct ConvertView: View {
    @EnvironmentObject private var store: EngineStore
    @State private var isTargeted = false
    @State private var formats: Set<String> = ["stl", "glb", "3mf", "obj"]
    @State private var lastJobID: String?
    @State private var resize = false

    /// Formats the engine can currently write. Falls back to the full list
    /// until the worker's state arrives.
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
            VStack(alignment: .leading, spacing: 24) {
                header
                if let job = store.jobs.first(where: { $0.id == lastJobID }) {
                    resultSection(job)
                    Divider()
                }
                convertSection
            }
            .padding(28)
            .frame(maxWidth: 880, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .background(Theme.canvas)
    }

    // MARK: - Header

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Convert")
                .font(.title.weight(.semibold))
            Text("Read any supported 3D format, repair it, keep millimetres, and write the formats you choose.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: - Convert form

    /// Drop target plus the source row, format chips, print toggles and the
    /// primary Convert button. One bordered surface marks the drop area.
    private var convertSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Source model")
                        .font(.headline)
                    Text(sourceSummary)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .help(sourceSummary)
                }
                Spacer()
                Button("Choose…") { pick() }
                    .buttonStyle(.bordered)
                    .help("Choose one 3D file to convert")
                    .accessibilityIdentifier("convert.choose")
            }
            Text("STL, OBJ, PLY, GLB/glTF, 3MF, AMF, OFF, X3D, USDZ/USDA/USDC, DAE, FBX and BLEND. Drop a file here or choose one.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            Divider()

            VStack(alignment: .leading, spacing: 8) {
                Text("Write these formats")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                FlexibleChips(items: knownFormats) { id in
                    FormatChip(id: id, selected: formats.contains(id)) {
                        if formats.contains(id) {
                            if formats.count > 1 { formats.remove(id) }
                        } else {
                            formats.insert(id)
                        }
                    }
                }
            }

            Divider()

            FlowLayout(spacing: 18) {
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
            }

            HStack {
                Spacer()
                Button {
                    Task { await convert() }
                } label: {
                    Label("Convert", systemImage: "arrow.right.circle.fill")
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .disabled(store.attached.isEmpty || store.busy)
                .help("Repair the file, scale it if requested, and write the chosen formats")
                .accessibilityIdentifier("convert.run")
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.panel, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(
                    isTargeted ? Color.accentColor : Theme.stroke,
                    style: StrokeStyle(lineWidth: isTargeted ? 2 : 1, dash: isTargeted ? [] : [5, 4])
                )
        )
        .contentShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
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

    /// Shows the chosen file name, or the supported-format hint before a pick.
    private var sourceSummary: String {
        let names = store.attached.map(\.lastPathComponent).joined(separator: ", ")
        return names.isEmpty ? "No file chosen" : names
    }

    // MARK: - Result

    /// The newest conversion: title, Open in Library, progress or status, any
    /// error, and one printable row per output file.
    private func resultSection(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(job.title)
                    .font(.headline)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer()
                if job.isRunning {
                    ProgressView(value: Double(job.progress), total: 100)
                        .frame(width: 160)
                        .help("Conversion progress: \(job.progress)%")
                } else {
                    statusLabel(job)
                }
                Button("Open in Library") {
                    store.selectedJobID = job.id
                    store.section = .library
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
                .disabled(!job.isDone)
                .help("Open this object in the Library for 3D preview, spatial photos and more exports")
            }
            if let error = job.error, !error.isEmpty {
                Label(error, systemImage: "exclamationmark.triangle.fill")
                    .font(.callout)
                    .foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(job.outputs.filter(\.is3D), id: \.id) { output in
                Button {
                    NSWorkspace.shared.activateFileViewerSelecting([output.url])
                } label: {
                    HStack(spacing: 8) {
                        Image(systemName: "doc")
                            .foregroundStyle(.secondary)
                        Text(output.label.isEmpty ? output.name : output.label)
                            .lineLimit(1)
                        Spacer()
                        Text(ByteCountFormatter.string(fromByteCount: Int64(output.size), countStyle: .file))
                            .foregroundStyle(.secondary)
                            .monospacedDigit()
                    }
                    .font(.callout)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Reveal \(output.name) in Finder")
            }
        }
        .task(id: job.id) {
            while job.isRunning {
                try? await Task.sleep(nanoseconds: 900_000_000)
                await store.refreshJob(job.id)
            }
        }
    }

    /// Status as a symbol plus text, so the color is never the only signal.
    private func statusLabel(_ job: Job) -> some View {
        let done = job.isDone
        let color: Color = done ? .green : (job.isRunning ? .orange : .red)
        let symbol = done ? "checkmark.circle.fill" : (job.isRunning ? "hourglass" : "exclamationmark.triangle.fill")
        return Label(done ? "Done" : job.status.capitalized, systemImage: symbol)
            .font(.callout.weight(.medium))
            .foregroundStyle(color)
            .help(done ? "Conversion finished" : "Conversion status: \(job.status)")
    }

    // MARK: - Actions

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
