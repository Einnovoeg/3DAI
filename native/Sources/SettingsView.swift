import SwiftUI
import UniformTypeIdentifiers

struct SettingsView: View {
    @EnvironmentObject private var store: EngineStore

    @State private var dataPath: String = ""
    @State private var enginePath: String = ""
    @State private var sf3dDir: String = ""
    @State private var clipFile: String = ""
    @State private var depthDir: String = ""
    @State private var u2netPath: String = ""
    @State private var blenderPath: String = ""
    @State private var saved = false
    @State private var llmBase: String = ""
    @State private var llmModel: String = ""
    @State private var llmKey: String = ""
    @State private var falKey: String = ""
    @State private var replicateToken: String = ""
    @State private var commandTemplate: String = ""
    @State private var servicesSaved = false
    @State private var transcribeModel: String = ""
    @State private var transcribeCmd: String = ""
    @State private var voiceSaved = false
    @State private var voiceError: String?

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
                voiceCard
                optionalServicesCard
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
            Text("Models are not bundled and stay on this Mac. Use Download for missing files, or run app/env/bin/python app/model_setup.py download --all in Terminal. Stable Fast 3D is about 4 GB; Depth Anything is about 95 MB.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            modelRow(
                title: "Stable Fast 3D",
                detail: "Photo → textured mesh",
                ready: (store.modelComponent("sf3d")["ready"] as? Bool) ?? store.ai3dReady,
                value: $sf3dDir,
                pickFile: false,
                component: "sf3d"
            )
            modelRow(
                title: "CLIP ViT-B-32",
                detail: "Material prediction for SF3D",
                ready: (store.modelComponent("clip")["ready"] as? Bool) ?? !clipFile.isEmpty,
                value: $clipFile,
                pickFile: true,
                component: "clip"
            )
            modelRow(
                title: "Depth Anything V2 Small",
                detail: "AI depth for reliefs",
                ready: (store.modelComponent("depth")["ready"] as? Bool) ?? store.depthReady,
                value: $depthDir,
                pickFile: false,
                component: "depth"
            )
            modelRow(
                title: "Background removal (u2net)",
                detail: "Cutout before Stable Fast 3D",
                ready: (store.modelComponent("u2net")["ready"] as? Bool) ?? false,
                value: $u2netPath,
                pickFile: false,
                component: "u2net",
                editable: false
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

    private func modelRow(
        title: String,
        detail: String,
        ready: Bool,
        value: Binding<String>,
        pickFile: Bool,
        component: String,
        editable: Bool = true
    ) -> some View {
        let known = !store.modelComponent(component).isEmpty
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Image(systemName: !known ? "clock" : (ready ? "checkmark.seal.fill" : "exclamationmark.triangle.fill"))
                    .foregroundStyle(!known ? Color.secondary : (ready ? Color.green : Color.orange))
                    .font(.caption)
                Text(title).font(.callout.weight(.medium))
                Text(detail).font(.caption).foregroundStyle(.secondary)
                Text(!known ? "Checking…" : (ready ? "Ready" : "Missing"))
                    .font(.caption2)
                    .foregroundStyle(!known ? Color.secondary : (ready ? Color.green : Color.orange))
                    .accessibilityIdentifier("settings.model-status-\(component)")
                Spacer()
                if editable {
                    Button(pickFile ? "File…" : "Folder…") { choose(value: value, file: pickFile) }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .help(pickFile ? "Choose the CLIP weights file" : "Choose the \(title) model folder")
                }
                modelDownloadControl(component)
            }
            if editable {
                TextField("Path", text: value)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("Absolute path to the \(title) \(pickFile ? "file" : "folder")")
            } else {
                Text(value.wrappedValue)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .help("Absolute path to the \(title) file")
            }
        }
    }

    @ViewBuilder
    private func modelDownloadControl(_ component: String) -> some View {
        let info = store.modelComponent(component)
        let ready = (info["ready"] as? Bool) ?? false
        let task = store.modelDownload(component)
        let running = (task["status"] as? String) == "running"
        let failed = (task["status"] as? String) == "error"
        let progress = (task["progress"] as? Int) ?? 0
        let stage = (task["stage"] as? String) ?? ""
        let error = (task["error"] as? String) ?? ""
        if !info.isEmpty && (!ready || running || failed) {
            VStack(alignment: .trailing, spacing: 3) {
                Button(running ? "Downloading… \(progress)%" : (failed ? "Retry" : "Download")) {
                    Task { await store.downloadModel(component) }
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
                .disabled(running || store.modelDownloadRunning)
                .help(failed ? "Download the model again" : "Download \(component) model files into the folder above")
                .accessibilityIdentifier("settings.download-\(component)")
                if running {
                    ProgressView(value: Double(progress), total: 100)
                        .frame(width: 96)
                        .help(stage.isEmpty ? "Downloading model files" : stage)
                    if !stage.isEmpty {
                        Text(stage)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .frame(maxWidth: 150, alignment: .trailing)
                    }
                }
                if failed && !error.isEmpty {
                    Text(error)
                        .font(.caption2)
                        .foregroundStyle(.orange)
                        .lineLimit(3)
                        .frame(maxWidth: 190, alignment: .trailing)
                        .accessibilityIdentifier("settings.model-error-\(component)")
                }
            }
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

    // MARK: Voice and transcription

    private var voiceCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Voice & transcription").font(.headline)
            Text("Speak in Studio uses Apple Speech on this Mac first (needs Microphone and Speech Recognition permission; no key). The same recording is also saved as a temporary WAV. If Apple Speech is off, gives no text, or fails, Studio sends the WAV to the engine fallback below. Audio is deleted after transcription.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            HStack(alignment: .top, spacing: 8) {
                Image(systemName: store.transcriptionReady ? "checkmark.seal.fill" : "exclamationmark.triangle.fill")
                    .foregroundStyle(store.transcriptionReady ? Color.green : Color.orange)
                    .font(.caption)
                Text(store.transcriptionMessage)
                    .font(.caption)
                    .foregroundStyle(store.transcriptionReady ? Color(nsColor: .secondaryLabelColor) : Color.orange)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("settings.voice-status")
            }
            .help("Current state of the fallback speech-to-text backend")

            VStack(alignment: .leading, spacing: 6) {
                Text("Local transcription command (offline, tried first)")
                    .font(.caption).foregroundStyle(.secondary)
                TextField("whisper-cli -m /path/ggml-base.bin -f {input} -nt", text: $transcribeCmd)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("Local command that transcribes the WAV file at {input} and prints the text to stdout")
                    .accessibilityIdentifier("settings.transcribe-cmd")
                Text("Must contain {input}. The command prints the prompt text to stdout, for example whisper.cpp, faster-whisper or a custom script. Quote paths that contain spaces, like any shell command.")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                    .fixedSize(horizontal: false, vertical: true)
                Text("Transcription model (OpenAI-compatible endpoint fallback)")
                    .font(.caption).foregroundStyle(.secondary)
                TextField("whisper-1", text: $transcribeModel)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("Model name sent to the OpenAI-compatible /audio/transcriptions endpoint")
                    .accessibilityIdentifier("settings.transcribe-model")
                Text("The API fallback uses the base URL and LLM API key from Optional AI & cloud below. Leave the local command empty to use it. If neither is set, Studio shows a clear message and links back here.")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if let voiceError {
                Text(voiceError)
                    .font(.caption)
                    .foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                if voiceSaved {
                    Text("Saved.").font(.caption).foregroundStyle(.green)
                }
                Spacer()
                Button("Save voice settings") {
                    Task { await saveVoiceSettings() }
                }
                .buttonStyle(.borderedProminent)
                .help("Save the local transcription command and transcription model")
                .accessibilityIdentifier("settings.save-voice")
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func saveVoiceSettings() async {
        let trim: (String) -> String = { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
        let command = trim(transcribeCmd)
        if !command.isEmpty && !command.contains("{input}") {
            voiceError = "The local command must contain the {input} placeholder."
            voiceSaved = false
            return
        }
        voiceError = nil
        let model = trim(transcribeModel).isEmpty ? "whisper-1" : trim(transcribeModel)
        // The command is always saved so an empty field clears it and re-enables the API fallback.
        await store.saveConfig([
            "transcribe_cmd": command,
            "transcribe_model": model
        ])
        transcribeCmd = command
        transcribeModel = model
        voiceSaved = true
    }

    // MARK: Optional AI, cloud and custom engine settings

    private var optionalServicesCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Optional AI & cloud").font(.headline)
            Text("Everything local works without keys. Keys are stored in the engine's local config file (mode 600) and are never shown again after saving.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            VStack(alignment: .leading, spacing: 6) {
                Text("OpenAI-compatible base URL (AI designer, file descriptions, voice transcription)")
                    .font(.caption).foregroundStyle(.secondary)
                TextField("https://api.openai.com/v1", text: $llmBase)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("Base URL of any OpenAI-compatible API, including local Ollama at http://127.0.0.1:11434/v1")
                Text("Model").font(.caption).foregroundStyle(.secondary)
                TextField("gpt-4o-mini", text: $llmModel)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("Chat and vision model name used for the AI designer and file descriptions")
                Text("LLM API key \(keyState("llm_api_key_set")) — also used for voice transcription")
                    .font(.caption).foregroundStyle(.secondary)
                SecureField("Leave blank to keep the saved key", text: $llmKey)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("API key for the OpenAI-compatible server; leave blank to keep the saved key")
            }

            Divider()

            VStack(alignment: .leading, spacing: 6) {
                Text("fal.ai API key \(keyState("fal_key_set"))")
                    .font(.caption).foregroundStyle(.secondary)
                SecureField("Leave blank to keep the saved key", text: $falKey)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("API key for the optional Cloud 3D engine on fal.ai")
                Text("Replicate token \(keyState("replicate_token_set"))")
                    .font(.caption).foregroundStyle(.secondary)
                SecureField("Leave blank to keep the saved token", text: $replicateToken)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("API token for the optional Cloud 3D engine on Replicate")
                Text("Custom engine command template")
                    .font(.caption).foregroundStyle(.secondary)
                TextField("python /path/to/generator.py --image {input} --out {output}", text: $commandTemplate)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11, design: .monospaced))
                    .help("Shell command run locally by the Custom engine; placeholders {input}, {prompt}, {output} and {jobdir} are shell-quoted")
                Text("Add {prompt} or {jobdir} if needed. The command must write a mesh to {output}.")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
            }

            HStack {
                if servicesSaved {
                    Text("Saved.").font(.caption).foregroundStyle(.green)
                }
                Spacer()
                Button("Save AI & cloud settings") {
                    Task { await saveOptionalServices() }
                }
                .buttonStyle(.borderedProminent)
                .help("Save the optional LLM, fal.ai, Replicate and custom command settings")
            }
        }
        .padding(18)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func keyState(_ flag: String) -> String {
        ((store.config[flag] as? Bool) == true) ? "(saved)" : "(not set)"
    }

    private func saveOptionalServices() async {
        let trim: (String) -> String = { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
        var updates: [String: Any] = [:]
        if !trim(llmBase).isEmpty { updates["llm_base_url"] = trim(llmBase) }
        if !trim(llmModel).isEmpty {
            updates["llm_model"] = trim(llmModel)
            updates["llm_vision_model"] = trim(llmModel)
        }
        if !trim(llmKey).isEmpty { updates["llm_api_key"] = trim(llmKey) }
        if !trim(falKey).isEmpty { updates["fal_key"] = trim(falKey) }
        if !trim(replicateToken).isEmpty { updates["replicate_token"] = trim(replicateToken) }
        // The command template is always saved so an empty field clears it.
        updates["command_template"] = trim(commandTemplate)
        await store.saveConfig(updates)
        llmKey = ""
        falKey = ""
        replicateToken = ""
        servicesSaved = true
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
        if u2netPath.isEmpty {
            u2netPath = (store.modelComponent("u2net")["dir"] as? String) ?? "~/.u2net"
        }
        llmBase = store.config["llm_base_url"] as? String ?? ""
        llmModel = store.config["llm_model"] as? String ?? ""
        commandTemplate = store.config["command_template"] as? String ?? ""
        transcribeModel = store.config["transcribe_model"] as? String ?? "whisper-1"
        transcribeCmd = store.config["transcribe_cmd"] as? String ?? ""
        if let ai = store.capabilities["ai3d"] as? [String: Any] {
            if sf3dDir.isEmpty { sf3dDir = ai["dir"] as? String ?? "" }
            if clipFile.isEmpty { clipFile = ai["clip"] as? String ?? "" }
        }
        if let d = store.capabilities["depth"] as? [String: Any], depthDir.isEmpty {
            depthDir = d["dir"] as? String ?? ""
        }
    }
}
