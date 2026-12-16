import SwiftUI
import UniformTypeIdentifiers

struct StudioView: View {
    @EnvironmentObject private var store: EngineStore
    @StateObject private var dictation = Dictation()
    @State private var isTargeted = false
    @State private var describing = false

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
            VStack(alignment: .leading, spacing: 22) {
                header
                dropCard
                promptCard
                engineCard
                optionsCard
                actionRow
                if let job = store.jobs.first, job.isRunning {
                    runningCard(job)
                }
            }
            .padding(28)
            .frame(maxWidth: 980, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .scrollContentBackground(.hidden)
        .background(Theme.canvas)
    }

    // MARK: Header

    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Make something printable")
                .font(.system(size: 30, weight: .semibold, design: .rounded))
            Text("Drop a photo, a video, an STL — or just describe it. Everything runs on this Mac.")
                .font(.callout)
                .foregroundStyle(.secondary)
            if let banner = store.banner {
                Text(banner)
                    .font(.caption)
                    .foregroundStyle(.orange)
                    .padding(.top, 2)
            }
        }
    }

    // MARK: Drop zone

    private var dropCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 14) {
                Image(systemName: isTargeted ? "arrow.down.circle.fill" : "photo.on.rectangle.angled")
                    .font(.system(size: 26, weight: .light))
                    .foregroundStyle(isTargeted ? Color.accentColor : .secondary)
                    .frame(width: 34)
                VStack(alignment: .leading, spacing: 3) {
                    Text("Reference")
                        .font(.headline)
                    Text("Images, video, audio, STL / OBJ / PLY / GLB / 3MF / OFF / AMF / X3D / USD / FBX / BLEND")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Button("Choose…") { openFiles() }
                    .buttonStyle(.bordered)
                    .help("Attach photos, video, audio or 3D files from this computer")
            }
            if !store.attached.isEmpty {
                FlexibleChips(items: store.attached) { url in
                    Button {
                        store.attached.removeAll { $0 == url }
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: store.kindOf(url) == "image" ? "photo" : "doc")
                            Text(url.lastPathComponent).lineLimit(1)
                            Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                        }
                        .font(.caption)
                        .padding(.horizontal, 9)
                        .padding(.vertical, 5)
                        .background(Color.white.opacity(0.07), in: Capsule())
                    }
                    .buttonStyle(.plain)
                    .help("Remove \(url.lastPathComponent)")
                }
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

    // MARK: Prompt

    private var promptCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Describe it")
                    .font(.headline)
                Spacer()
                // Turn an attached photo, video or 3D reference into a typed description.
                Button {
                    Task { await describeFirstAttachment() }
                } label: {
                    Label(describing ? "Reading…" : "Describe", systemImage: "sparkles")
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
                }
                TextEditor(text: $store.prompt)
                    .font(.body)
                    .scrollContentBackground(.hidden)
                    .frame(minHeight: 74)
                    .help("Type what you want to make, or use Speak to dictate it")
                    .accessibilityIdentifier("studio.prompt")
            }
            .padding(8)
            .background(Color.black.opacity(0.18), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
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
                        .font(.caption)
                        .foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("studio.voice-message")
                    Spacer(minLength: 0)
                    Button("Voice settings…") { store.section = .settings }
                        .buttonStyle(.link)
                        .font(.caption)
                        .help("Open Settings → Voice & transcription to set a fallback transcriber")
                        .accessibilityIdentifier("studio.voice-settings")
                } else {
                    Text(dictation.status.isEmpty ? voiceHint : dictation.status)
                        .font(.caption)
                        .foregroundStyle(dictation.status.isEmpty ? .tertiary : .secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("studio.voice-status")
                }
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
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

    // MARK: Engine

    private var engineCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Engine").font(.headline)
            LazyVGrid(
                columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 3),
                spacing: 8
            ) {
                ForEach(engines, id: \.id) { engine in
                    engineButton(engine)
                }
            }
            Text(engineHint)
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func engineButton(_ engine: (id: String, title: String, hint: String)) -> some View {
        let active = store.mode == engine.id
        let unavailable = engine.id == "ai3d" && !store.ai3dReady
        return Button {
            store.mode = engine.id
        } label: {
            VStack(spacing: 3) {
                Text(engine.title).font(.callout.weight(.medium))
                Text(engine.hint).font(.system(size: 9)).foregroundStyle(.secondary).lineLimit(1)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 9)
            .background(active ? Color.accentColor.opacity(0.22) : Color.white.opacity(0.05),
                        in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .stroke(active ? Color.accentColor.opacity(0.7) : Color.clear, lineWidth: 1)
            )
            .opacity(unavailable ? 0.45 : 1)
        }
        .buttonStyle(.plain)
        .disabled(unavailable)
        .help(unavailable ? "Stable Fast 3D weights are not installed. Set the model folder in Settings." : engine.hint)
        .accessibilityIdentifier("studio.engine-\(engine.id)")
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

    // MARK: Options

    private var optionsCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .top, spacing: 24) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Detail").font(.caption).foregroundStyle(.secondary)
                    Picker("", selection: $store.quality) {
                        Text("Draft").tag("draft")
                        Text("Standard").tag("standard")
                        Text("High").tag("high")
                        Text("Ultra").tag("ultra")
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .frame(width: 260)
                    .help("Choose the mesh detail level; higher detail takes longer")
                }
                VStack(alignment: .leading, spacing: 6) {
                    Text("Longest side · \(Int(store.maxMM)) mm").font(.caption).foregroundStyle(.secondary)
                    Slider(value: $store.maxMM, in: 20...300, step: 5)
                        .frame(width: 240)
                        .help("Set the longest side of the generated model in millimetres")
                }
                if store.mode == "relief" || store.mode == "lithophane" || store.mode == "auto" {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Height from").font(.caption).foregroundStyle(.secondary)
                        Picker("", selection: $store.heightSource) {
                            Text("Brightness").tag("tone")
                            Text("AI depth").tag("depth")
                        }
                        .pickerStyle(.segmented)
                        .labelsHidden()
                        .frame(width: 180)
                        .disabled(!store.depthReady && store.heightSource == "depth")
                        .help(store.depthReady ? "Build height from image brightness or AI-estimated depth" : "AI depth needs the Depth Anything V2 model. Download it in Settings → Local models.")
                    }
                }
                if store.mode == "ai3d" || store.mode == "auto" {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Subject fill · \(Int(store.foregroundRatio * 100))%").font(.caption).foregroundStyle(.secondary)
                        Slider(value: $store.foregroundRatio, in: 0.5...0.95, step: 0.05)
                            .frame(width: 160)
                            .help("How much of the generated frame the photo subject fills before Stable Fast 3D runs")
                    }
                }
                Spacer()
            }
            HStack(alignment: .top, spacing: 24) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Formats").font(.caption).foregroundStyle(.secondary)
                    FlexibleChips(items: formatIDs, spacing: 6) { id in
                        FormatChip(id: id, selected: store.chosenFormats.contains(id)) {
                            if store.chosenFormats.contains(id) {
                                if store.chosenFormats.count > 1 { store.chosenFormats.remove(id) }
                            } else {
                                store.chosenFormats.insert(id)
                            }
                        }
                    }
                }
                VStack(alignment: .leading, spacing: 8) {
                    Text("Print").font(.caption).foregroundStyle(.secondary)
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
                Spacer()
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private var formatIDs: [String] {
        if store.formats.isEmpty {
            return ["stl", "stl_ascii", "obj", "ply", "glb", "gltf", "3mf", "amf", "off", "x3d", "usdz", "usda", "usdc", "dae", "fbx", "blend"]
        }
        return store.formats.compactMap { $0["id"] as? String }
    }

    // MARK: Actions

    private var actionRow: some View {
        HStack(spacing: 14) {
            Button {
                Task { await store.generate() }
            } label: {
                HStack(spacing: 8) {
                    if store.busy {
                        ProgressView().controlSize(.small)
                    } else {
                        Image(systemName: "bolt.fill")
                    }
                    Text(store.busy ? "Working…" : "Generate")
                        .font(.system(size: 14, weight: .semibold))
                }
                .frame(minWidth: 140)
                .padding(.vertical, 4)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
            .disabled(store.busy || store.state != .ready)
            .help("Create a 3D model from the prompt and attachments (⌘↩)")
            .accessibilityIdentifier("studio.generate")

            Button("Clear") {
                store.attached.removeAll()
                store.prompt = ""
            }
            .buttonStyle(.link)
            .help("Remove the prompt and all attached files")

            Spacer()
            Text("Everything stays on this Mac unless you add a cloud key.")
                .font(.caption2)
                .foregroundStyle(.tertiary)
        }
    }

    private func runningCard(_ job: Job) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(job.title).font(.headline).lineLimit(1)
                Spacer()
                Text("\(job.progress)%").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
            ProgressView(value: Double(job.progress), total: 100)
                .help("Job progress: \(job.progress)%")
            Text(job.stage.isEmpty ? "Working…" : job.stage)
                .font(.caption)
                .foregroundStyle(.secondary)
                .help("Current step in the generation pipeline")
            if let message = job.error {
                Text(message).font(.caption).foregroundStyle(.red)
            }
        }
        .padding(16)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

// MARK: - Small components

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

struct FormatChip: View {
    let id: String
    let selected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(id.uppercased())
                .font(.system(size: 10, weight: .semibold, design: .rounded))
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(selected ? Color.accentColor.opacity(0.28) : Color.white.opacity(0.06), in: Capsule())
                .overlay(Capsule().stroke(selected ? Color.accentColor.opacity(0.7) : Color.clear, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .help("Toggle \(id.uppercased()) export format")
        .accessibilityIdentifier("format.\(id)")
    }
}
