import SwiftUI

struct LibraryView: View {
    @EnvironmentObject private var store: EngineStore

    var body: some View {
        VStack(spacing: 0) {
            if store.jobs.isEmpty {
                emptyState
            } else {
                thumbnailStrip
                Divider()
                if let job = store.selectedJob {
                    JobDetailView(jobID: job.id)
                } else {
                    Text("Select a model")
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
        }
        .background(Theme.canvas)
    }

    private var emptyState: some View {
        VStack(spacing: 14) {
            Image(systemName: "cube.transparent")
                .font(.system(size: 44, weight: .ultraLight))
                .foregroundStyle(.secondary)
            Text("No models yet").font(.title3.weight(.medium))
            Text("Generate one in the Studio. Finished models appear here with previews, exports and stereo pairs.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 360)
            Button("Open Studio") { store.section = .studio }
                .buttonStyle(.borderedProminent)
                .padding(.top, 4)
                .help("Go to Studio and create a model")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var thumbnailStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 10) {
                ForEach(store.jobs) { job in
                    Button {
                        store.selectedJobID = job.id
                    } label: {
                        VStack(spacing: 4) {
                            ZStack {
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .fill(Color.black.opacity(0.25))
                                if let url = job.thumbURL, let image = NSImage(contentsOf: url) {
                                    Image(nsImage: image)
                                        .resizable()
                                        .aspectRatio(contentMode: .fill)
                                } else {
                                    Image(systemName: job.isRunning ? "hourglass" : "cube")
                                        .foregroundStyle(.secondary)
                                }
                            }
                            .frame(width: 68, height: 68)
                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .stroke(store.selectedJobID == job.id ? Color.accentColor : Color.clear, lineWidth: 2)
                            )
                            Text(job.title)
                                .font(.system(size: 9))
                                .lineLimit(1)
                                .frame(width: 70)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .buttonStyle(.plain)
                    .help("Select \(job.title) to see its preview, files and spatial photos")
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
        }
        .frame(height: 108)
    }
}

struct JobDetailView: View {
    @EnvironmentObject private var store: EngineStore
    let jobID: String

    private var job: Job? { store.jobs.first { $0.id == jobID } }

    var body: some View {
        if let job {
            HSplitView {
                viewer(job)
                    .frame(minWidth: 420)
                inspector(job)
                    .frame(minWidth: 300, idealWidth: 340, maxWidth: 420)
            }
            .task(id: "\(job.id)-\(job.status)-\(job.outputs.count)") {
                if job.isDone { await store.prepareUSDZ(for: job) }
            }
        } else {
            Text("This model is gone.").foregroundStyle(.secondary)
        }
    }

    private func viewer(_ job: Job) -> some View {
        ZStack(alignment: .bottomLeading) {
            ModelViewer(url: job.usdzOutput.map { $0.url })
            HStack(spacing: 10) {
                if job.isRunning {
                    ProgressView(value: Double(job.progress), total: 100)
                        .frame(width: 180)
                        .help("Job progress: \(job.progress)%")
                    Text(job.stage.isEmpty ? "Working…" : job.stage)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .help("Current step in the generation pipeline")
                } else if job.usdzOutput == nil {
                    Text(store.preparingPreview.contains(job.id) ? "Preparing preview…" : "No preview yet")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .padding(14)
        }
        .background(Color.black.opacity(0.25))
    }

    private func inspector(_ job: Job) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(job.title)
                        .font(.title3.weight(.semibold))
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 6) {
                        statusPill(job)
                        Text(job.engine.isEmpty ? job.mode : job.engine)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
                if !job.prompt.isEmpty, job.prompt != job.title {
                    Text(job.prompt)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let error = job.error, !error.isEmpty {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .font(.caption)
                        .foregroundStyle(.orange)
                }
                stats(job)
                exportPanel(job)
                spatialPanel(job)
                filesPanel(job)
                logsPanel(job)
                Button(role: .destructive) {
                    Task { await store.deleteJob(job.id) }
                } label: {
                    Label("Delete model", systemImage: "trash")
                }
                .buttonStyle(.borderless)
                .font(.caption)
                .help("Delete this model and all of its files")
            }
            .padding(20)
        }
        .background(Color.black.opacity(0.18))
    }

    private func statusPill(_ job: Job) -> some View {
        let color: Color = job.isDone ? .green : (job.isRunning ? .orange : .red)
        return Text(job.isRunning ? "\(job.progress)%" : job.status.capitalized)
            .font(.system(size: 10, weight: .semibold))
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(color.opacity(0.18), in: Capsule())
            .foregroundStyle(color)
            .help(job.isRunning ? "Job is running" : "Job status: \(job.status)")
    }

    private func stats(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            statRow("Size", job.extentText)
            statRow("Triangles", job.facesText)
            statRow("Volume", job.volumeText)
            statRow("Mesh", job.watertightText)
            if let device = job.generator["device"] as? String {
                statRow("Ran on", device.uppercased())
            }
            if let source = job.generator["height_source"] as? String {
                statRow("Height", source == "depth" ? "AI depth" : "Brightness")
            }
        }
        .padding(14)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }

    private func statRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Spacer()
            Text(value).font(.caption.monospacedDigit())
        }
    }

    private func exportPanel(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Export").font(.headline)
            ForEach(job.outputs.filter { $0.kind == "mesh" }, id: \.id) { output in
                Button {
                    NSWorkspace.shared.activateFileViewerSelecting([output.url])
                } label: {
                    HStack(spacing: 8) {
                        Image(systemName: "doc")
                        Text(output.label.isEmpty ? output.name : output.label)
                            .lineLimit(1)
                        Spacer()
                        Text(ByteCountFormatter.string(fromByteCount: Int64(output.size), countStyle: .file))
                            .foregroundStyle(.secondary)
                    }
                    .font(.caption)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Reveal \(output.label.isEmpty ? output.name : output.label) in Finder")
            }
            Menu {
                ForEach(missingFormats(job), id: \.self) { id in
                    Button(id.uppercased()) {
                        Task { await store.exportMore(jobID: job.id, formats: [id]) }
                    }
                }
            } label: {
                Label("Add another format", systemImage: "plus")
                    .font(.caption)
            }
            .menuStyle(.borderlessButton)
            .frame(maxWidth: 200, alignment: .leading)
            .disabled(job.isRunning)
            .help("Export another 3D format from this same model")
        }
        .padding(14)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }

    private func missingFormats(_ job: Job) -> [String] {
        let present = Set(job.outputs.map { $0.type })
        return ["stl", "obj", "ply", "glb", "gltf", "3mf", "usdz", "usda", "dae", "fbx", "blend"]
            .filter { !present.contains($0) }
    }

    private func spatialPanel(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Spatial").font(.headline)
                Spacer()
                Button(job.spatialStatus == "running" ? "Rendering…" : "Make stereo pair") {
                    Task { await store.makeSpatial(jobID: job.id) }
                }
                .font(.caption)
                .disabled(job.isRunning || job.spatialStatus == "running")
                .help("Render left/right stereo views, depth map, side-by-side and anaglyph images")
            }
            if job.spatialStatus == "running" {
                ProgressView(value: Double((job.spatial["progress"] as? Int) ?? 0), total: 100)
            }
            let images = job.spatialFiles.filter { $0.hasSuffix(".png") || $0.hasSuffix(".jpg") }
            if images.isEmpty {
                Text("Side-by-side, cross-eye and anaglyph images for a headset or stereo viewer.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(images, id: \.self) { path in
                            Button {
                                NSWorkspace.shared.open(URL(fileURLWithPath: path))
                            } label: {
                                if let image = NSImage(contentsOfFile: path) {
                                    Image(nsImage: image)
                                        .resizable()
                                        .aspectRatio(contentMode: .fill)
                                        .frame(width: 92, height: 92)
                                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                }
                            }
                            .buttonStyle(.plain)
                            .help("Open \((path as NSString).lastPathComponent) in the default image viewer")
                        }
                    }
                }
            }
        }
        .padding(14)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }

    private func logsPanel(_ job: Job) -> some View {
        DisclosureGroup {
            ScrollView {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(job.logs.suffix(80), id: \.self) { line in
                        Text(line)
                            .font(.system(size: 10, design: .monospaced))
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 160)
        } label: {
            Text("Job log").font(.caption.weight(.medium))
        }
        .help("Show the full log for this job")
    }

    /// Inputs and generated files for this job, each with a Reveal button.
    /// (Older builds accidentally showed the log twice here.)
    private func filesPanel(_ job: Job) -> some View {
        DisclosureGroup {
            ScrollView {
                VStack(alignment: .leading, spacing: 5) {
                    if job.inputs.isEmpty && job.outputs.isEmpty {
                        Text("No files attached yet.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    ForEach(job.inputs, id: \.id) { input in
                        fileRow(title: "Input · \(input.original.isEmpty ? input.name : input.original)",
                                path: input.path)
                    }
                    ForEach(job.outputs, id: \.id) { output in
                        fileRow(title: output.label.isEmpty ? output.name : output.label,
                                path: output.path)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 180)
        } label: {
            Text("Files · \(job.inputs.count + job.outputs.count)").font(.caption.weight(.medium))
        }
        .help("Show the input and output files for this job")
    }

    private func fileRow(title: String, path: String) -> some View {
        Button {
            guard !path.isEmpty else { return }
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
        } label: {
            HStack(spacing: 6) {
                Image(systemName: "doc")
                Text(title).lineLimit(1)
                Spacer()
            }
            .font(.caption)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(path.isEmpty)
        .help("Reveal \(title) in Finder")
    }
}
