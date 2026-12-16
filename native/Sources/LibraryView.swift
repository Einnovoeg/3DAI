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
    @State private var spatialWidth = 900
    @State private var spatialSeparation = 3.5
    @State private var spatialVideo = true
    @State private var spatialPhoto = true
    @State private var spatialFlat = true
    @State private var spatialSeconds = 2.0
    @State private var spatialDisparity = 2.0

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
                if job.hasMedia { mediaPanel(job) }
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

    private func mediaPanel(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Video frames")
                    .font(.headline)
                    .accessibilityIdentifier("library.media-panel")
                Spacer()
                Text("Best frame used").font(.caption2).foregroundStyle(.secondary)
            }
            if let contact = job.contactSheetPath {
                Button {
                    NSWorkspace.shared.open(URL(fileURLWithPath: contact))
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        if let image = NSImage(contentsOfFile: contact) {
                            Image(nsImage: image)
                                .resizable()
                                .aspectRatio(contentMode: .fit)
                                .frame(maxWidth: .infinity, maxHeight: 150)
                                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        } else {
                            Label("Contact sheet", systemImage: "photo.on.rectangle")
                                .font(.caption)
                        }
                        Text("Contact sheet")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Open the contact sheet of all extracted video frames")
                .accessibilityIdentifier("library.media-contact")
            }
            if !job.mediaFrames.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(Array(job.mediaFrames.enumerated()), id: \.offset) { index, frame in
                            let path = (frame["path"] as? String) ?? ""
                            let time = (frame["time"] as? Double) ?? 0
                            let best = (frame["best"] as? Bool) ?? false
                            Button {
                                if !path.isEmpty { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }
                            } label: {
                                VStack(spacing: 2) {
                                    if !path.isEmpty, let thumb = NSImage(contentsOfFile: path) {
                                        Image(nsImage: thumb)
                                            .resizable()
                                            .aspectRatio(contentMode: .fill)
                                            .frame(width: 76, height: 62)
                                            .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                                    } else {
                                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                                            .fill(Color.black.opacity(0.25))
                                            .frame(width: 76, height: 62)
                                    }
                                    Text(String(format: "%.1f", time) + "s" + (best ? " ★" : ""))
                                        .font(.system(size: 9))
                                        .foregroundStyle(best ? Color.green : Color.secondary)
                                }
                            }
                            .buttonStyle(.plain)
                            .help(best ? "Open the best frame, used for this model" : "Open this extracted video frame")
                            .accessibilityIdentifier("library.media-frame-\(index)")
                        }
                    }
                }
            }
        }
        .padding(14)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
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
        let ids = store.formats.compactMap { item -> String? in
            guard let id = item["id"] as? String else { return nil }
            if let available = item["available"] as? Bool, !available { return nil }
            return id
        }
        let all = ids.isEmpty
            ? ["stl", "stl_ascii", "obj", "ply", "glb", "gltf", "3mf", "amf", "off", "x3d", "usdz", "usda", "usdc", "dae", "fbx", "blend"]
            : ids
        return all.filter { !present.contains($0) }
    }

    private func spatialPanel(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Spatial").font(.headline)
                Spacer()
                if !job.spatialFiles.isEmpty {
                    Button("Reveal files") {
                        NSWorkspace.shared.activateFileViewerSelecting(job.spatialFiles.map { URL(fileURLWithPath: $0) })
                    }
                    .font(.caption)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .help("Reveal the Apple spatial video, HEIC photo, flat stereo images, MP4 and metadata in Finder")
                    .accessibilityIdentifier("library.reveal-spatial")
                }
                Button(job.spatialStatus == "running" ? "Rendering…" : "Render spatial export") {
                    Task {
                        await store.makeSpatial(
                            jobID: job.id,
                            width: spatialWidth,
                            separation: spatialSeparation,
                            video: spatialVideo,
                            photo: spatialPhoto,
                            flat: spatialFlat,
                            duration: spatialSeconds,
                            disparityAdjustment: spatialDisparity
                        )
                    }
                }
                .font(.caption)
                .disabled(job.isRunning || job.spatialStatus == "running")
                .help("Render the Apple spatial video (.mov), Apple spatial photo (.heic) and selected fallback files")
                .accessibilityIdentifier("library.make-spatial")
            }
            VStack(alignment: .leading, spacing: 4) {
                Toggle("Apple spatial video · MV-HEVC .mov", isOn: $spatialVideo)
                    .toggleStyle(.checkbox)
                    .font(.caption)
                    .help("Write a stereo-tagged MV-HEVC QuickTime spatial video (macOS 15+)")
                    .accessibilityIdentifier("library.spatial-video")
                Toggle("Apple spatial photo · stereo HEIC", isOn: $spatialPhoto)
                    .toggleStyle(.checkbox)
                    .font(.caption)
                    .help("Write a stereo HEIC spatial photo with spatial metadata and stereo group")
                    .accessibilityIdentifier("library.spatial-photo")
                Toggle("Flat stereo pack · images, MP4, disparity, MPO", isOn: $spatialFlat)
                    .toggleStyle(.checkbox)
                    .font(.caption)
                    .help("Write the flat fallback pack: left/right images, depth, geometric disparity, side-by-side MP4, cross-eye, anaglyph and MPO")
                    .accessibilityIdentifier("library.spatial-flat")
            }
            HStack(spacing: 10) {
                Picker("", selection: $spatialWidth) {
                    Text("640 px").tag(640)
                    Text("900 px").tag(900)
                    Text("1200 px").tag(1200)
                    Text("1500 px").tag(1500)
                }
                .pickerStyle(.menu)
                .labelsHidden()
                .frame(width: 100)
                .help("Image width for the stereo render")
                .accessibilityIdentifier("library.spatial-width")
                VStack(alignment: .leading, spacing: 2) {
                    Text("Separation · \(spatialSeparation, specifier: "%.1f")%").font(.caption2).foregroundStyle(.secondary)
                    Slider(value: $spatialSeparation, in: 0.5...9.0, step: 0.1)
                        .frame(width: 120)
                        .help("Distance between the left and right eye views")
                        .accessibilityIdentifier("library.spatial-separation")
                }
            }
            HStack(spacing: 10) {
                Picker("Duration", selection: $spatialSeconds) {
                    Text("1 s").tag(1.0)
                    Text("2 s").tag(2.0)
                    Text("3 s").tag(3.0)
                    Text("5 s").tag(5.0)
                }
                .pickerStyle(.menu)
                .font(.caption)
                .frame(width: 130)
                .help("Duration of the Apple spatial video in seconds")
                .accessibilityIdentifier("library.spatial-duration")
                VStack(alignment: .leading, spacing: 2) {
                    Text("Disparity · \(spatialDisparity, specifier: "%+.1f")%").font(.caption2).foregroundStyle(.secondary)
                    Slider(value: $spatialDisparity, in: -10.0...10.0, step: 0.5)
                        .frame(width: 120)
                        .help("Horizontal disparity adjustment in percent for spatial presentation")
                        .accessibilityIdentifier("library.spatial-disparity")
                }
            }
            if job.spatialStatus == "running" {
                ProgressView(value: Double((job.spatial["progress"] as? Int) ?? 0), total: 100)
                    .help((job.spatial["stage"] as? String) ?? "Rendering the spatial export")
            }
            if job.spatialStatus == "done" {
                Text(job.spatialSummary)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .help("Verified spatial outputs from the last export")
                    .accessibilityIdentifier("library.spatial-summary")
            }
            if job.spatialStatus == "error", let error = job.spatial["error"] as? String {
                Text(error).font(.caption).foregroundStyle(.orange)
                    .help("Spatial export error")
                    .accessibilityIdentifier("library.spatial-error")
            }
            if !job.spatialWarnings.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(job.spatialWarnings, id: \.self) { warning in
                        Label(warning, systemImage: "exclamationmark.triangle")
                            .font(.caption)
                            .foregroundStyle(.orange)
                            .help("Spatial export warning: \(warning)")
                    }
                }
                .accessibilityIdentifier("library.spatial-warnings")
            }
            HStack(spacing: 8) {
                if let path = job.spatialVideoPath {
                    Button("Open spatial video") {
                        NSWorkspace.shared.open(URL(fileURLWithPath: path))
                    }
                    .font(.caption)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .help("Open the MV-HEVC spatial video in QuickTime Player")
                    .accessibilityIdentifier("library.open-spatial-video")
                }
                if let path = job.spatialPhotoPath {
                    Button("Open spatial photo") {
                        NSWorkspace.shared.open(URL(fileURLWithPath: path))
                    }
                    .font(.caption)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .help("Open the stereo HEIC spatial photo in Preview or Photos")
                    .accessibilityIdentifier("library.open-spatial-photo")
                }
                if let path = job.spatialSbsVideoPath {
                    Button("Open SBS MP4") {
                        NSWorkspace.shared.open(URL(fileURLWithPath: path))
                    }
                    .font(.caption)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .help("Open the flat side-by-side stereo MP4 fallback")
                    .accessibilityIdentifier("library.open-spatial-mp4")
                }
            }
            let images = job.spatialFiles.filter {
                let lower = $0.lowercased()
                return lower.hasSuffix(".png") || lower.hasSuffix(".jpg") || lower.hasSuffix(".heic")
            }
            if images.isEmpty {
                Text("True left/right renders become an Apple MV-HEVC spatial video, a stereo HEIC photo and a flat fallback pack (images, depth, disparity, side-by-side MP4, cross-eye, anaglyph and MPO).")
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
