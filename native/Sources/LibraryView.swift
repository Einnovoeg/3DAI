import SwiftUI

/// Library: the saved models. A thumbnail strip runs along the top; the
/// selected model gets a 3D viewer on the left and a single scrolling
/// inspector on the right (print check, video frames, export, spatial, files,
/// log). Sections are separated by hairlines instead of stacked cards.
struct LibraryView: View {
    @EnvironmentObject private var store: EngineStore
    @State private var query = ""

    /// Search matches the title, prompt, engine, status, format names and file names.
    private var filteredJobs: [Job] {
        let term = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !term.isEmpty else { return store.jobs }
        return store.jobs.filter { job in
            let fields = [job.title, job.prompt, job.engine, job.mode, job.status]
            if fields.contains(where: { $0.localizedCaseInsensitiveContains(term) }) { return true }
            return job.outputs.contains { output in
                output.name.localizedCaseInsensitiveContains(term)
                    || output.type.localizedCaseInsensitiveContains(term)
            }
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            if store.jobs.isEmpty {
                emptyState
            } else {
                thumbnailStrip(filteredJobs)
                Divider()
                if filteredJobs.isEmpty {
                    noMatchesState
                } else if let job = filteredJobs.first(where: { $0.id == store.selectedJobID }) ?? filteredJobs.first {
                    JobDetailView(jobID: job.id)
                } else {
                    Text("Select a model to see its preview and files.")
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
        }
        .background(Theme.canvas)
        .searchable(text: $query, placement: .toolbar, prompt: "Search models")
        .onChange(of: query) { _, _ in
            // Keep a visible model selected while the filter narrows the list.
            if let first = filteredJobs.first, !filteredJobs.contains(where: { $0.id == store.selectedJobID }) {
                store.selectedJobID = first.id
            }
        }
    }

    /// Shown when the search text matches no model.
    private var noMatchesState: some View {
        ContentUnavailableView {
            Label("No models match “\(query)”", systemImage: "magnifyingglass")
        } description: {
            Text("Try a different name, prompt, engine or format.")
        } actions: {
            Button("Clear search") {
                query = ""
                store.selectedJobID = store.jobs.first?.id
            }
            .buttonStyle(.bordered)
            .help("Clear the search field and show every model again")
            .accessibilityIdentifier("library.clear-search")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityIdentifier("library.no-matches")
    }

    /// Native empty state for the first launch, before any model exists.
    private var emptyState: some View {
        ContentUnavailableView {
            Label("No models yet", systemImage: "cube.transparent")
        } description: {
            Text("Generate a model in Studio. Finished models appear here with a preview, print check, exports and spatial media.")
        } actions: {
            Button("Open Studio") { store.section = .studio }
                .buttonStyle(.borderedProminent)
                .help("Go to Studio and create a model")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    /// Horizontal strip of recent models. The selected tile gets an accent
    /// border, a heavier title and a screen-reader value.
    private func thumbnailStrip(_ jobs: [Job]) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            LazyHStack(spacing: 12) {
                ForEach(jobs) { job in
                    let selected = store.selectedJobID == job.id
                    Button {
                        store.selectedJobID = job.id
                    } label: {
                        VStack(spacing: 4) {
                            ZStack {
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .fill(.quaternary)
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
                                    .strokeBorder(selected ? Color.accentColor : Color.clear, lineWidth: 2)
                            )
                            Text(job.title)
                                .font(.caption.weight(selected ? .semibold : .regular))
                                .foregroundStyle(selected ? Color.primary : Color.secondary)
                                .lineLimit(1)
                                .frame(width: 76)
                        }
                    }
                    .buttonStyle(.plain)
                    .help("Select \(job.title) to see its preview, files and spatial media")
                    .accessibilityValue(selected ? "Selected" : "Not selected")
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
        }
        .frame(height: 108)
        .animation(.easeInOut(duration: 0.18), value: store.selectedJobID)
    }
}

/// One model in detail: SceneKit viewer beside a native scrolling inspector.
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
                    .frame(minWidth: 300, idealWidth: 350, maxWidth: 420)
            }
            .task(id: "\(job.id)-\(job.status)-\(job.outputs.count)") {
                if job.isDone { await store.prepareUSDZ(for: job) }
            }
        } else {
            ContentUnavailableView("Model not found", systemImage: "cube", description: Text("This model was removed or its files were moved."))
        }
    }

    // MARK: - Viewer

    /// SceneKit preview. Progress and preview messages sit on a system
    /// material so they stay readable over the dark 3D viewport in either
    /// appearance.
    private func viewer(_ job: Job) -> some View {
        ZStack(alignment: .bottomLeading) {
            ModelViewer(url: job.usdzOutput.map { $0.url })
            HStack(spacing: 10) {
                if job.isRunning {
                    ProgressView(value: Double(job.progress), total: 100)
                        .frame(width: 160)
                        .help("Job progress: \(job.progress)%")
                    Text(job.stage.isEmpty ? "Working…" : job.stage)
                        .font(.callout)
                        .foregroundStyle(.primary)
                        .help("Current step in the generation pipeline")
                } else if job.usdzOutput == nil {
                    Text(store.preparingPreview.contains(job.id) ? "Preparing preview…" : "No preview yet")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .padding(14)
        }
    }

    // MARK: - Inspector

    private func inspector(_ job: Job) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(job.title)
                        .font(.title3.weight(.semibold))
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 8) {
                        statusLabel(job)
                        if !job.engine.isEmpty {
                            Text(job.engine)
                                .font(.callout)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
                if !job.prompt.isEmpty, job.prompt != job.title {
                    Text(job.prompt)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let error = job.error, !error.isEmpty {
                    Label(error, systemImage: "exclamationmark.triangle.fill")
                        .font(.callout)
                        .foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                        .help("Job error: \(error)")
                }
                Divider()
                stats(job)
                if job.hasMedia {
                    Divider()
                    mediaPanel(job)
                }
                Divider()
                exportPanel(job)
                Divider()
                spatialPanel(job)
                Divider()
                filesPanel(job)
                Divider()
                logsPanel(job)
                Divider()
                Button(role: .destructive) {
                    Task { await store.deleteJob(job.id) }
                } label: {
                    Label("Delete model", systemImage: "trash")
                        .font(.callout)
                }
                .buttonStyle(.borderless)
                .foregroundStyle(.red)
                .help("Delete this model and all of its files")
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Theme.canvas)
    }

    /// Status as symbol plus text. Uses the same green/orange/red meaning as
    /// the rest of the app, with a shape and label so color is never alone.
    private func statusLabel(_ job: Job) -> some View {
        let color: Color = job.isDone ? .green : (job.isRunning ? .orange : .red)
        let symbol = job.isDone ? "checkmark.circle.fill" : (job.isRunning ? "hourglass" : "exclamationmark.triangle.fill")
        let text = job.isRunning ? "\(job.progress)%" : job.status.capitalized
        return Label(text, systemImage: symbol)
            .font(.callout.weight(.medium))
            .foregroundStyle(color)
            .help(job.isRunning ? "Job is running" : "Job status: \(job.status)")
    }

    // MARK: - Print check

    /// Print report values. Labels are secondary; values use tabular digits so
    /// numbers line up and stay readable.
    private func stats(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Print check")
                .font(.headline)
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
    }

    private func statRow(_ label: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(label)
                .font(.callout)
                .foregroundStyle(.secondary)
            Spacer()
            Text(value)
                .font(.callout.monospacedDigit())
                .multilineTextAlignment(.trailing)
        }
    }

    // MARK: - Video frames

    /// Contact sheet and frame strip for video inputs. The best frame is
    /// labelled with the word "Best", not a colored star alone.
    private func mediaPanel(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text("Video frames")
                    .font(.headline)
                    .accessibilityIdentifier("library.media-panel")
                Spacer()
                Text("Best frame used for this model")
                    .font(.caption)
                    .foregroundStyle(.secondary)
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
                                .font(.callout)
                        }
                        Text("Contact sheet")
                            .font(.caption)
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
                    LazyHStack(spacing: 8) {
                        ForEach(Array(job.mediaFrames.enumerated()), id: \.offset) { index, frame in
                            let path = (frame["path"] as? String) ?? ""
                            let time = (frame["time"] as? Double) ?? 0
                            let best = (frame["best"] as? Bool) ?? false
                            Button {
                                if !path.isEmpty { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }
                            } label: {
                                VStack(spacing: 2) {
                                    ZStack {
                                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                                            .fill(.quaternary)
                                        if !path.isEmpty, let thumb = NSImage(contentsOfFile: path) {
                                            Image(nsImage: thumb)
                                                .resizable()
                                                .aspectRatio(contentMode: .fill)
                                                .frame(width: 76, height: 62)
                                                .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                                        }
                                    }
                                    .frame(width: 76, height: 62)
                                    Text(String(format: "%.1fs", time))
                                        .font(.caption2.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                    if best {
                                        Text("Best")
                                            .font(.caption2.weight(.semibold))
                                            .foregroundStyle(Color.accentColor)
                                    }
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
    }

    // MARK: - Export

    /// Every written mesh file (click to reveal in Finder) plus a menu for
    /// exporting the same model in another format.
    private func exportPanel(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("Export")
                    .font(.headline)
                Spacer()
                if let primary = job.outputs.first(where: { $0.kind == "mesh" }) {
                    ShareLink(item: primary.url) {
                        Label("Share", systemImage: "square.and.arrow.up")
                            .font(.callout)
                    }
                    .buttonStyle(.borderless)
                    .help("Share \(primary.label.isEmpty ? primary.name : primary.label) with AirDrop, Mail or another app")
                    .accessibilityIdentifier("library.share")
                }
            }
            ForEach(job.outputs.filter { $0.kind == "mesh" }, id: \.id) { output in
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
                .draggableFile(output.url)
                .help("Reveal \(output.label.isEmpty ? output.name : output.label) in Finder, or drag it into Finder or another 3D app")
            }
            Menu {
                ForEach(missingFormats(job), id: \.self) { id in
                    Button(id.uppercased()) {
                        Task { await store.exportMore(jobID: job.id, formats: [id]) }
                    }
                }
            } label: {
                Label("Add another format", systemImage: "plus")
                    .font(.callout)
            }
            .menuStyle(.borderlessButton)
            .frame(maxWidth: 220, alignment: .leading)
            .disabled(job.isRunning)
            .help("Export another 3D format from this same model")
        }
    }

    /// Formats the engine can write that this job does not contain yet.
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

    // MARK: - Spatial

    /// Apple spatial video/photo and flat fallback controls. All original
    /// controls, tooltips and accessibility identifiers stay in place; the
    /// layout only wraps and labels them so nothing clips in a narrow inspector.
    private func spatialPanel(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("Spatial")
                    .font(.headline)
                Spacer()
                if !job.spatialFiles.isEmpty {
                    Button("Reveal files") {
                        NSWorkspace.shared.activateFileViewerSelecting(job.spatialFiles.map { URL(fileURLWithPath: $0) })
                    }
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
                .buttonStyle(.bordered)
                .controlSize(.small)
                .disabled(job.isRunning || job.spatialStatus == "running")
                .help("Render the Apple spatial video (.mov), Apple spatial photo (.heic) and selected fallback files")
                .accessibilityIdentifier("library.make-spatial")
            }
            VStack(alignment: .leading, spacing: 6) {
                Toggle("Apple spatial video · MV-HEVC .mov", isOn: $spatialVideo)
                    .toggleStyle(.checkbox)
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                    .help("Write a stereo-tagged MV-HEVC QuickTime spatial video (macOS 15+)")
                    .accessibilityIdentifier("library.spatial-video")
                Toggle("Apple spatial photo · stereo HEIC", isOn: $spatialPhoto)
                    .toggleStyle(.checkbox)
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                    .help("Write a stereo HEIC spatial photo with spatial metadata and stereo group")
                    .accessibilityIdentifier("library.spatial-photo")
                Toggle("Flat stereo pack · images, MP4, disparity, MPO", isOn: $spatialFlat)
                    .toggleStyle(.checkbox)
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                    .help("Write the flat fallback pack: left/right images, depth, geometric disparity, side-by-side MP4, cross-eye, anaglyph and MPO")
                    .accessibilityIdentifier("library.spatial-flat")
            }
            HStack(alignment: .bottom, spacing: 14) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Image width")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Picker("Image width", selection: $spatialWidth) {
                        Text("640 px").tag(640)
                        Text("900 px").tag(900)
                        Text("1200 px").tag(1200)
                        Text("1500 px").tag(1500)
                    }
                    .pickerStyle(.menu)
                    .labelsHidden()
                    .frame(width: 100, alignment: .leading)
                    .help("Image width for the stereo render")
                    .accessibilityIdentifier("library.spatial-width")
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("Separation · \(spatialSeparation, specifier: "%.1f")%")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                    Slider(value: $spatialSeparation, in: 0.5...9.0, step: 0.1)
                        .frame(width: 120)
                        .help("Distance between the left and right eye views")
                        .accessibilityIdentifier("library.spatial-separation")
                }
            }
            HStack(alignment: .bottom, spacing: 14) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Duration")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Picker("Duration", selection: $spatialSeconds) {
                        Text("1 s").tag(1.0)
                        Text("2 s").tag(2.0)
                        Text("3 s").tag(3.0)
                        Text("5 s").tag(5.0)
                    }
                    .pickerStyle(.menu)
                    .labelsHidden()
                    .frame(width: 100, alignment: .leading)
                    .help("Duration of the Apple spatial video in seconds")
                    .accessibilityIdentifier("library.spatial-duration")
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("Disparity · \(spatialDisparity, specifier: "%+.1f")%")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                    Slider(value: $spatialDisparity, in: -10.0...10.0, step: 0.5)
                        .frame(width: 120)
                        .help("Horizontal disparity adjustment in percent for spatial presentation")
                        .accessibilityIdentifier("library.spatial-disparity")
                }
            }
            if job.spatialStatus == "running" {
                VStack(alignment: .leading, spacing: 4) {
                    ProgressView(value: Double((job.spatial["progress"] as? Int) ?? 0), total: 100)
                        .help((job.spatial["stage"] as? String) ?? "Rendering the spatial export")
                    if let stage = job.spatial["stage"] as? String, !stage.isEmpty {
                        Text(stage)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            // Only show the verified summary when the last export actually
            // recorded per-format statuses. Legacy jobs keep their image strip
            // without a "nothing verified" line that would contradict it.
            let spatialSummary = job.spatialStatus == "done" ? job.spatialSummary : ""
            if !spatialSummary.isEmpty {
                Text(spatialSummary)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .help("Verified spatial outputs from the last export")
                    .accessibilityIdentifier("library.spatial-summary")
            }
            if job.spatialStatus == "error", let error = job.spatial["error"] as? String {
                Label(error, systemImage: "exclamationmark.triangle.fill")
                    .font(.callout)
                    .foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
                    .help("Spatial export error")
                    .accessibilityIdentifier("library.spatial-error")
            }
            if !job.spatialWarnings.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(job.spatialWarnings, id: \.self) { warning in
                        Label(warning, systemImage: "exclamationmark.triangle.fill")
                            .font(.callout)
                            .foregroundStyle(.orange)
                            .fixedSize(horizontal: false, vertical: true)
                            .help("Spatial export warning: \(warning)")
                    }
                }
                .accessibilityIdentifier("library.spatial-warnings")
            }
            if job.spatialVideoPath != nil || job.spatialPhotoPath != nil || job.spatialSbsVideoPath != nil {
                // Can hold up to three buttons; wraps instead of clipping at
                // the inspector's narrowest width.
                FlowLayout(spacing: 8) {
                    if let path = job.spatialVideoPath {
                        Button("Open spatial video") {
                            NSWorkspace.shared.open(URL(fileURLWithPath: path))
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .help("Open the MV-HEVC spatial video in QuickTime Player")
                        .accessibilityIdentifier("library.open-spatial-video")
                    }
                    if let path = job.spatialPhotoPath {
                        Button("Open spatial photo") {
                            NSWorkspace.shared.open(URL(fileURLWithPath: path))
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .help("Open the stereo HEIC spatial photo in Preview or Photos")
                        .accessibilityIdentifier("library.open-spatial-photo")
                    }
                    if let path = job.spatialSbsVideoPath {
                        Button("Open SBS MP4") {
                            NSWorkspace.shared.open(URL(fileURLWithPath: path))
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .help("Open the flat side-by-side stereo MP4 fallback")
                        .accessibilityIdentifier("library.open-spatial-mp4")
                    }
                }
            }
            let images = job.spatialFiles.filter {
                let lower = $0.lowercased()
                return lower.hasSuffix(".png") || lower.hasSuffix(".jpg") || lower.hasSuffix(".heic")
            }
            if images.isEmpty {
                Text("True left/right renders become an Apple MV-HEVC spatial video, a stereo HEIC photo and a flat fallback pack (images, depth, disparity, side-by-side MP4, cross-eye, anaglyph and MPO).")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    LazyHStack(spacing: 8) {
                        ForEach(images, id: \.self) { path in
                            Button {
                                NSWorkspace.shared.open(URL(fileURLWithPath: path))
                            } label: {
                                ZStack {
                                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                                        .fill(.quaternary)
                                    if let image = NSImage(contentsOfFile: path) {
                                        Image(nsImage: image)
                                            .resizable()
                                            .aspectRatio(contentMode: .fill)
                                            .frame(width: 92, height: 92)
                                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                    }
                                }
                                .frame(width: 92, height: 92)
                            }
                            .buttonStyle(.plain)
                            .help("Open \((path as NSString).lastPathComponent) in the default image viewer")
                        }
                    }
                }
            }
        }
    }

    // MARK: - Log and files

    private func logsPanel(_ job: Job) -> some View {
        DisclosureGroup {
            // LazyVStack: the log is capped at 80 lines, but it still mounts
            // only the rows that are visible when the disclosure is open.
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 4) {
                    ForEach(job.logs.suffix(80), id: \.self) { line in
                        Text(line)
                            .font(.system(.caption, design: .monospaced))
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 160)
        } label: {
            Text("Job log")
                .font(.callout.weight(.medium))
        }
        .help("Show the full log for this job")
    }

    /// Inputs and generated files for this job, each with a Reveal button.
    private func filesPanel(_ job: Job) -> some View {
        DisclosureGroup {
            // LazyVStack: inputs are capped at 12 and outputs at the format
            // list, but visible-only rendering keeps large jobs cheap.
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 5) {
                    if job.inputs.isEmpty && job.outputs.isEmpty {
                        Text("No files attached yet.")
                            .font(.callout)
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
            Text("Files · \(job.inputs.count + job.outputs.count)")
                .font(.callout.weight(.medium))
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
                    .foregroundStyle(.secondary)
                Text(title).lineLimit(1)
                Spacer()
            }
            .font(.callout)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(path.isEmpty)
        .draggableFile(path.isEmpty ? nil : URL(fileURLWithPath: path))
        .help("Reveal \(title) in Finder, or drag it into Finder or another 3D app")
    }
}
