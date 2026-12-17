import SwiftUI
import UniformTypeIdentifiers

/// Studio: the one screen where a prompt, photo, video, audio clip or 3D file
/// becomes a new model. Layout follows the task order: reference files, prompt,
/// engine, output options, then the primary Generate action.
struct StudioView: View {
    @EnvironmentObject private var store: EngineStore
    @StateObject private var dictation = Dictation()
    @State private var isTargeted = false
    @State private var describing = false
    @State private var hoveredEngine: String?

    /// Every engine the Python worker supports, in a 3-column grid.
    private let engines: [(id: String, title: String, hint: String)] = [
        ("auto", "Auto", "Choose the best engine"),
        ("ai3d", "AI 3D", "Photo → textured mesh, on this Mac"),
        ("relief", "Relief", "Photo → printable plaque"),
        ("lithophane", "Lithophane", "Backlit thickness map"),
        ("procedural", "Form", "Text → procedural sculpture"),
        ("designer", "AI design", "Text → AI-designed shape"),
        ("cloud", "Cloud 3D", "Image → cloud mesh (key needed)"),
        ("import", "Import", "Load and convert a 3D file"),
        ("command", "Custom", "Run your own local 3D command")
    ]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                header
                if let banner = store.banner {
                    bannerLabel(banner)
                        .transition(.opacity.combined(with: .move(edge: .top)))
                }
                referenceSection
                promptSection
                Divider()
                engineSection
                Divider()
                optionsSection
                actionRow
                if let job = store.jobs.first, job.isRunning {
                    runningSection(job)
                }
            }
            .padding(28)
            .frame(maxWidth: 920, alignment: .leading)
            .frame(maxWidth: .infinity)
            .animation(.snappy(duration: 0.22), value: store.banner)
            .animation(.snappy(duration: 0.22), value: store.jobs.first?.id)
            .animation(.snappy(duration: 0.22), value: store.jobs.first?.isRunning)
        }
        .background(Theme.canvas)
    }

    // MARK: - Header

    /// Plain page title and one-line purpose. Tooltips on the sidebar already
    /// explain the other places, so this screen does not repeat a marketing
    /// slogan above the task.
    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Studio")
                .font(.title.weight(.semibold))
            Text("Turn a prompt, photo, video, audio clip or 3D file into a printable model.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Error or guidance message from the store. Uses a symbol and text, not
    /// text color alone.
    private func bannerLabel(_ message: String) -> some View {
        Label(message, systemImage: "exclamationmark.triangle.fill")
            .font(.callout)
            .foregroundStyle(.orange)
            .fixedSize(horizontal: false, vertical: true)
            .help(message)
    }

    // MARK: - Reference files

    /// Drop target and attached-file chips. This is the one bordered surface
    /// in Studio: the border shows where files can be dropped.
    private var referenceSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text("Reference files")
                    .font(.headline)
                Spacer()
                Button("Choose…") { openFiles() }
                    .buttonStyle(.bordered)
                    .keyboardShortcut("o", modifiers: [.command])
                    .help("Attach photos, video, audio or 3D files from this computer (⌘O)")
            }
            Text("Photos, video, audio, or 3D files: STL, OBJ, PLY, GLB, glTF, 3MF, OFF, AMF, X3D, USD, DAE, FBX, BLEND. Drop them here or choose files.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if !store.attached.isEmpty {
                FlexibleChips(items: store.attached) { url in
                    Button {
                        store.attached.removeAll { $0 == url }
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: store.kindOf(url) == "image" ? "photo" : "doc")
                                .foregroundStyle(.secondary)
                            Text(url.lastPathComponent).lineLimit(1)
                            Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                        }
                        .font(.callout)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Theme.panel, in: Capsule())
                        .overlay(Capsule().strokeBorder(Theme.stroke))
                    }
                    .buttonStyle(.plain)
                    .help("Remove \(url.lastPathComponent)")
                    .transition(.scale(scale: 0.9).combined(with: .opacity))
                }
                .animation(.snappy(duration: 0.2), value: store.attached)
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
                        if !store.attached.contains(url) { store.attached.append(url) }
                    }
                }
            }
            return true
        }
    }

    private func openFiles() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.message = "Choose a photo, video, audio clip or 3D file"
        if panel.runModal() == .OK {
            for url in panel.urls where !store.attached.contains(url) {
                store.attached.append(url)
            }
        }
    }

    // MARK: - Prompt

    /// Prompt text area with the two input helpers: Describe (turn the first
    /// attached file into text) and Speak (dictate with Apple Speech or the
    /// engine fallback).
    private var promptSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text("Prompt")
                    .font(.headline)
                Spacer()
                // Turn an attached photo, video or 3D reference into a typed description.
                Button {
                    Task { await describeFirstAttachment() }
                } label: {
                    Label(describing ? "Reading…" : "Describe", systemImage: "text.bubble")
                }
                .buttonStyle(.bordered)
                .disabled(store.attached.isEmpty || describing)
                .help(store.attached.isEmpty
                      ? "Attach a photo, video, audio clip or 3D file first, then describe it into the prompt"
                      : "Describe or transcribe \(store.attached[0].lastPathComponent) and add it to the prompt")
                .accessibilityIdentifier("studio.describe")
                Button {
                    dictation.toggle(
                        onText: { text in
                            let existing = store.prompt.trimmingCharacters(in: .whitespacesAndNewlines)
                            store.prompt = existing.isEmpty ? text : existing + " " + text
                        },
                        transcribe: { url in try await store.transcribe(file: url) }
                    )
                } label: {
                    Label(dictation.isRecording ? "Listening…" : (dictation.isTranscribing ? "Transcribing…" : "Speak"),
                          systemImage: dictation.isRecording ? "waveform" : "mic")
                }
                .buttonStyle(.bordered)
                .tint(dictation.isRecording ? .red : nil)
                .disabled(store.state != .ready || dictation.isTranscribing)
                .help(dictation.isRecording
                      ? "Stop recording and put the spoken prompt into the text box"
                      : "Speak your prompt. Apple Speech runs live; the recorded audio uses the engine fallback when Apple Speech is off or gives no text.")
                .accessibilityIdentifier("studio.speak")
            }
            ZStack(alignment: .topLeading) {
                if store.prompt.isEmpty {
                    Text("A hooded explorer bust, chunky style, 120 mm tall")
                        .font(.body)
                        .foregroundStyle(.tertiary)
                        .padding(.top, 8)
                        .padding(.leading, 5)
                        .allowsHitTesting(false)
                }
                TextEditor(text: $store.prompt)
                    .font(.body)
                    .scrollContentBackground(.hidden)
                    .frame(minHeight: 86)
                    .help("Type what you want to make, or use Speak to dictate it")
                    .accessibilityIdentifier("studio.prompt")
            }
            .padding(6)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(Theme.stroke))
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                if dictation.isRecording {
                    Image(systemName: "waveform")
                        .foregroundStyle(.red)
                        .font(.caption)
                    ProgressView(value: dictation.level)
                        .frame(width: 72)
                        .tint(.red)
                        .help("Microphone input level")
                }
                if let message = dictation.message {
                    Text(message)
                        .font(.callout)
                        .foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("studio.voice-message")
                    Spacer(minLength: 0)
                    Button("Voice settings…") { store.section = .settings }
                        .buttonStyle(.link)
                        .font(.callout)
                        .help("Open Settings → Voice & transcription to set a fallback transcriber")
                        .accessibilityIdentifier("studio.voice-settings")
                } else {
                    Text(dictation.status.isEmpty ? voiceHint : dictation.status)
                        .font(.callout)
                        .foregroundStyle(dictation.status.isEmpty ? .secondary : .primary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("studio.voice-status")
                }
            }
        }
    }

    /// One-line description of what the Speak button will do right now.
    private var voiceHint: String {
        if store.transcriptionReady {
            return "Voice: Apple Speech when allowed; \(store.transcriptionMessage)"
        }
        return "Voice: Apple Speech when allowed. Fallback not set — add a local command or LLM API key in Settings → Voice & transcription."
    }

    /// Describe the first attached reference file with the engine and append it to the prompt.
    private func describeFirstAttachment() async {
        guard let file = store.attached.first, !describing else { return }
        describing = true
        defer { describing = false }
        guard let raw = await store.describe(file: file) else { return }
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let existing = store.prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        store.prompt = existing.isEmpty ? text : existing + "\n" + text
    }

    // MARK: - Engine

    /// Nine engine choices in a three-column grid. Each tile keeps its control
    /// in the same place, shows the selected state with a checkmark, border and
    /// tint, and explains itself under the grid.
    private var engineSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Engine")
                .font(.headline)
            LazyVGrid(
                columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 3),
                spacing: 8
            ) {
                ForEach(engines, id: \.id) { engine in
                    engineButton(engine)
                }
            }
            .animation(.easeOut(duration: 0.15), value: store.mode)
            Text(engineHint)
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func engineButton(_ engine: (id: String, title: String, hint: String)) -> some View {
        let active = store.mode == engine.id
        let unavailable = engine.id == "ai3d" && !store.ai3dReady
        let hovered = hoveredEngine == engine.id
        return Button {
            store.mode = engine.id
        } label: {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 5) {
                    // Always reserve the checkmark's width so choosing an
                    // engine does not shift the title sideways.
                    Image(systemName: "checkmark")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(Color.accentColor)
                        .frame(width: 11)
                        .opacity(active ? 1 : 0)
                    Text(engine.title)
                        .font(.callout.weight(active ? .semibold : .medium))
                        .foregroundStyle(.primary)
                }
                Text(engine.hint)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                    .multilineTextAlignment(.leading)
            }
            .frame(maxWidth: .infinity, minHeight: 40, alignment: .leading)
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
            .background(
                active ? Color.accentColor.opacity(0.14) : (hovered ? Color.primary.opacity(0.06) : Theme.panel),
                in: RoundedRectangle(cornerRadius: 8, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .strokeBorder(active ? Color.accentColor : (hovered ? Color.primary.opacity(0.28) : Theme.stroke), lineWidth: active ? 1.5 : 1)
            )
            .opacity(unavailable ? 0.5 : 1)
            .contentShape(Rectangle())
            .animation(.easeOut(duration: 0.12), value: hovered)
        }
        .buttonStyle(.plain)
        .onHover { inside in
            if inside {
                hoveredEngine = engine.id
            } else if hoveredEngine == engine.id {
                hoveredEngine = nil
            }
        }
        .disabled(unavailable)
        .help(unavailable ? "Stable Fast 3D weights are not installed. Download them in Settings → Local models." : engine.hint)
        .accessibilityIdentifier("studio.engine-\(engine.id)")
        .accessibilityValue(active ? "Selected" : "Not selected")
    }

    private var engineHint: String {
        switch store.mode {
        case "ai3d":
            return "Stable Fast 3D rebuilds the subject as a textured mesh on the GPU, then scales it for printing. The background is removed automatically."
        case "relief":
            return "Brightness or AI depth becomes height, with a printable base and optional frame."
        case "lithophane":
            return "Thickness follows brightness. Print vertically and backlight it."
        case "procedural":
            return "A local SDF library turns words into vases, gears, robots, planets and other watertight forms."
        case "designer":
            return "Asks your OpenAI-compatible model for a safe signed-distance shape, then builds it locally. Falls back to the procedural library when no model is configured."
        case "cloud":
            return "Sends the photo to fal.ai or Replicate with your key and downloads a mesh. Add a key in Settings first; provider credits apply."
        case "import":
            return "Loads a 3D file, repairs it, keeps millimetres and writes the formats you pick."
        case "command":
            return "Runs your own local 3D command with {input}, {prompt}, {output} and {jobdir} placeholders. Set the command in Settings."
        default:
            return store.ai3dReady
                ? "Auto: a photo becomes a full 3D reconstruction, a mesh is converted, and text becomes a sculpture."
                : "Auto: photos become reliefs until the local 3D model is installed, meshes are converted, text becomes a sculpture."
        }
    }

    // MARK: - Output options

    /// Detail, print size and engine-specific sliders, followed by export
    /// formats and print toggles. Controls sit in two equal columns, so four
    /// options form two balanced rows and three options never leave a lone
    /// orphan tile in a third column.
    private var optionsSection: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Output")
                .font(.headline)
            LazyVGrid(
                columns: [
                    GridItem(.flexible(), spacing: 20, alignment: .leading),
                    GridItem(.flexible(), spacing: 20, alignment: .leading)
                ],
                alignment: .leading,
                spacing: 16
            ) {
                optionColumn("Detail") {
                    Picker("Detail", selection: $store.quality) {
                        Text("Draft").tag("draft")
                        Text("Standard").tag("standard")
                        Text("High").tag("high")
                        Text("Ultra").tag("ultra")
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .frame(maxWidth: 260)
                    .help("Choose the mesh detail level; higher detail takes longer")
                }
                optionColumn("Longest side · \(Int(store.maxMM)) mm") {
                    Slider(value: $store.maxMM, in: 20...300, step: 5)
                        .frame(maxWidth: 220)
                        .help("Set the longest side of the generated model in millimetres")
                }
                if store.mode == "relief" || store.mode == "lithophane" || store.mode == "auto" {
                    optionColumn("Height from") {
                        Picker("Height from", selection: $store.heightSource) {
                            Text("Brightness").tag("tone")
                            Text("AI depth").tag("depth")
                        }
                        .pickerStyle(.segmented)
                        .labelsHidden()
                        .frame(maxWidth: 180)
                        .disabled(!store.depthReady && store.heightSource == "depth")
                        .help(store.depthReady ? "Build height from image brightness or AI-estimated depth" : "AI depth needs the Depth Anything V2 model. Download it in Settings → Local models.")
                    }
                }
                if store.mode == "ai3d" || store.mode == "auto" {
                    optionColumn("Subject fill · \(Int(store.foregroundRatio * 100))%") {
                        Slider(value: $store.foregroundRatio, in: 0.5...0.95, step: 0.05)
                            .frame(maxWidth: 220)
                            .help("How much of the generated frame the photo subject fills before Stable Fast 3D runs")
                    }
                }
            }
            Divider()
            VStack(alignment: .leading, spacing: 8) {
                Text("Write these formats")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                FlexibleChips(items: formatIDs, spacing: 6) { id in
                    FormatChip(id: id, selected: store.chosenFormats.contains(id)) {
                        if store.chosenFormats.contains(id) {
                            if store.chosenFormats.count > 1 { store.chosenFormats.remove(id) }
                        } else {
                            store.chosenFormats.insert(id)
                        }
                    }
                }
                .animation(.snappy(duration: 0.2), value: store.chosenFormats)
            }
            VStack(alignment: .leading, spacing: 8) {
                Text("Print options")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                FlowLayout(spacing: 18) {
                    Toggle("Solidify watertight", isOn: $store.watertight)
                        .toggleStyle(.checkbox)
                        .help("Try to close holes so the mesh is watertight for printing")
                    Toggle("Smooth surface", isOn: Binding(
                        get: { store.smoothing > 0 },
                        set: { store.smoothing = $0 ? 2 : 0 }
                    ))
                    .toggleStyle(.checkbox)
                    .help("Smooth the surface lightly; turn off to keep every detail")
                }
            }
        }
    }

    /// One labeled control in the adaptive options grid.
    private func optionColumn<Content: View>(_ label: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label)
                .font(.callout)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var formatIDs: [String] {
        if store.formats.isEmpty {
            return ["stl", "stl_ascii", "obj", "ply", "glb", "gltf", "3mf", "amf", "off", "x3d", "usdz", "usda", "usdc", "dae", "fbx", "blend"]
        }
        return store.formats.compactMap { $0["id"] as? String }
    }

    // MARK: - Actions

    /// Primary action row: one prominent Generate button, a quiet Clear link
    /// and a plain privacy note.
    private var actionRow: some View {
        HStack(spacing: 12) {
            Button {
                Task { await store.generate() }
            } label: {
                HStack(spacing: 8) {
                    if store.busy {
                        ProgressView().controlSize(.small)
                    } else {
                        Image(systemName: "cube")
                    }
                    Text(store.busy ? "Working…" : "Generate")
                }
                .frame(minWidth: 120)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
            .disabled(store.busy || store.state != .ready)
            .help("Create a 3D model from the prompt and attachments (⌘↩)")
            .accessibilityIdentifier("studio.generate")
            ShortcutHint(keys: "⌘↩")

            Button("Clear") {
                store.attached.removeAll()
                store.prompt = ""
            }
            .buttonStyle(.borderless)
            .help("Remove the prompt and all attached files")

            Spacer(minLength: 8)
            Text("Everything stays on this Mac unless you add a cloud key.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.trailing)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Inline progress for the running job, with a stage line and any error.
    private func runningSection(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(job.title).font(.headline).lineLimit(1)
                Spacer()
                Text("\(job.progress)%").font(.callout.monospacedDigit()).foregroundStyle(.secondary)
            }
            ProgressView(value: Double(job.progress), total: 100)
                .help("Job progress: \(job.progress)%")
            Text(job.stage.isEmpty ? "Working…" : job.stage)
                .font(.callout)
                .foregroundStyle(.secondary)
                .help("Current step in the generation pipeline")
            if let message = job.error {
                Label(message, systemImage: "exclamationmark.triangle.fill")
                    .font(.callout)
                    .foregroundStyle(.red)
            }
        }
        .padding(14)
        .background(Theme.panel, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Theme.stroke))
        .accessibilityIdentifier("studio.running")
        .transition(.opacity.combined(with: .move(edge: .top)))
    }
}

// MARK: - Small shared components

/// Wraps chips/buttons onto as many lines as they need. Used for attached-file
/// chips, format chips and the Library's Open buttons so nothing clips when the
/// window is narrow.
struct FlexibleChips<Item: Hashable, Content: View>: View {
    let items: [Item]
    var spacing: CGFloat = 6
    @ViewBuilder var content: (Item) -> Content

    var body: some View {
        FlowLayout(spacing: spacing) {
            ForEach(items, id: \.self) { item in
                content(item)
            }
        }
    }
}

/// Minimal left-to-right wrapping layout. Reports the full proposed width and
/// the real wrapped height so parent stacks space it correctly.
struct FlowLayout: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let maxWidth = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, rowHeight: CGFloat = 0
        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x + size.width > maxWidth, x > 0 {
                x = 0
                y += rowHeight + spacing
                rowHeight = 0
            }
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
        return CGSize(width: maxWidth == .infinity ? x : maxWidth, height: y + rowHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, rowHeight: CGFloat = 0
        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x + size.width > bounds.maxX, x > bounds.minX {
                x = bounds.minX
                y += rowHeight + spacing
                rowHeight = 0
            }
            subview.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
    }
}

/// One selectable export format. Selected state is shown with a checkmark,
/// accent text, a tinted fill and a border; the checkmark's slot is always
/// reserved so selecting a chip never changes its width or reflows the row.
struct FormatChip: View {
    let id: String
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Image(systemName: "checkmark")
                    .font(.caption2.weight(.bold))
                    .frame(width: 9)
                    .opacity(selected ? 1 : 0)
                Text(id.uppercased())
                    .font(.caption.weight(.medium))
            }
            .foregroundStyle(selected ? Color.accentColor : Color.primary)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(
                selected ? Color.accentColor.opacity(0.14) : (hovering ? Color.primary.opacity(0.06) : Theme.panel),
                in: Capsule()
            )
            .overlay(
                Capsule().strokeBorder(selected ? Color.accentColor.opacity(0.7) : (hovering ? Color.primary.opacity(0.3) : Theme.stroke))
            )
            .animation(.easeOut(duration: 0.12), value: hovering)
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.15), value: selected)
        .help("\(selected ? "Remove" : "Add") \(id.uppercased()) export format")
        .accessibilityIdentifier("format.\(id)")
        .accessibilityValue(selected ? "Selected" : "Not selected")
    }
}
