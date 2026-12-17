import SwiftUI
import UniformTypeIdentifiers

/// Settings: engine status, optional local model downloads, voice fallback,
/// optional AI/cloud keys, folders and about. Uses the native grouped Form so
/// it reads like a macOS settings sheet in both Light and Dark appearance.
struct SettingsView: View {
    @EnvironmentObject private var store: EngineStore

    @State private var dataPath: String = ""
    @State private var enginePath: String = ""
    @State private var sf3dDir: String = ""
    @State private var clipFile: String = ""
    @State private var depthDir: String = ""
    @State private var u2netPath: String = ""
    @State private var modelsSaved = false
    @State private var foldersSaved = false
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
        Form {
            Section("Engine") { engineSection }
            Section("Local models") { modelsSection }
            Section("Voice & transcription") { voiceSection }
            Section("Optional AI & cloud") { optionalServicesSection }
            Section("Folders") { foldersSection }
            Section("Keyboard shortcuts") { shortcutsSection }
            Section("About") { aboutSection }
        }
        .formStyle(.grouped)
        .frame(maxWidth: 860)
        .frame(maxWidth: .infinity)
        .background(Theme.canvas)
        .onAppear(perform: load)
    }

    // MARK: - Engine status

    private var engineSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: EngineStatusStyle.symbol(for: store.state))
                    .foregroundStyle(EngineStatusStyle.color(for: store.state))
                Text(engineText)
                    .font(.callout.weight(.medium))
                    .fixedSize(horizontal: false, vertical: true)
            }
            .help("Engine process status")
            Text("This app starts one Python worker process and stops it when the app quits. It talks over a private pipe: there is no port and no server.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Divider()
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
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var engineText: String {
        switch store.state {
        case .ready: return "Ready"
        case .starting: return "Starting…"
        case .failed(let message): return message
        }
    }

    // MARK: - Local models

    private var modelsSection: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Models are not bundled and stay on this Mac. Use Download for missing files, or run app/env/bin/python app/model_setup.py download --all in Terminal. Stable Fast 3D is about 4 GB; Depth Anything is about 95 MB.")
                .font(.callout)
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
            Divider()
            modelRow(
                title: "CLIP ViT-B-32",
                detail: "Material prediction for SF3D",
                ready: (store.modelComponent("clip")["ready"] as? Bool) ?? !clipFile.isEmpty,
                value: $clipFile,
                pickFile: true,
                component: "clip"
            )
            Divider()
            modelRow(
                title: "Depth Anything V2 Small",
                detail: "AI depth for reliefs",
                ready: (store.modelComponent("depth")["ready"] as? Bool) ?? store.depthReady,
                value: $depthDir,
                pickFile: false,
                component: "depth"
            )
            Divider()
            modelRow(
                title: "Background removal (u2net)",
                detail: "Cutout before Stable Fast 3D",
                ready: (store.modelComponent("u2net")["ready"] as? Bool) ?? false,
                value: $u2netPath,
                pickFile: false,
                component: "u2net",
                editable: false
            )
            Divider()
            HStack(spacing: 10) {
                if modelsSaved {
                    savedLabel("Saved.")
                        .transition(.opacity.combined(with: .move(edge: .leading)))
                }
                Spacer()
                Button("Save model paths") {
                    Task {
                        await store.saveConfig([
                            "sf3d_dir": sf3dDir,
                            "sf3d_clip_file": clipFile,
                            "depth_dir": depthDir
                        ])
                        modelsSaved = true
                    }
                }
                .buttonStyle(.borderedProminent)
                .help("Save the three model paths to this computer")
            }
            .animation(.snappy(duration: 0.2), value: modelsSaved)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// One model row: status symbol and text, path field, folder/file picker
    /// and the Download/Retry control with live progress and error text.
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
        let statusText = !known ? "Checking…" : (ready ? "Ready" : "Missing")
        let statusColor: Color = !known ? .secondary : (ready ? .green : .orange)
        let statusSymbol = !known ? "clock" : (ready ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: statusSymbol)
                    .foregroundStyle(statusColor)
                    .frame(width: 16)
                VStack(alignment: .leading, spacing: 1) {
                    Text(title)
                        .font(.callout.weight(.medium))
                    Text(detail)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 8)
                Text(statusText)
                    .font(.callout)
                    .foregroundStyle(statusColor)
                    .accessibilityIdentifier("settings.model-status-\(component)")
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
                    .font(.system(.callout, design: .monospaced))
                    .help("Absolute path to the \(title) \(pickFile ? "file" : "folder")")
            } else {
                Text(value.wrappedValue)
                    .font(.system(.callout, design: .monospaced))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help("Absolute path to the \(title) file")
            }
        }
    }

    /// Download or Retry button plus progress, stage line and error text for
    /// one optional model component.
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
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .frame(maxWidth: 150, alignment: .trailing)
                    }
                }
                if failed && !error.isEmpty {
                    Text(error)
                        .font(.caption)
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

    // MARK: - Voice and transcription

    private var voiceSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Speak in Studio uses Apple Speech on this Mac first (needs Microphone and Speech Recognition permission; no key). The same recording is also saved as a temporary WAV. If Apple Speech is off, gives no text, or fails, Studio sends the WAV to the engine fallback below. Audio is deleted after transcription.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: store.transcriptionReady ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                    .foregroundStyle(store.transcriptionReady ? Color.green : Color.orange)
                Text(store.transcriptionMessage)
                    .font(.callout)
                    .foregroundStyle(store.transcriptionReady ? Color.primary : Color.orange)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("settings.voice-status")
            }
            .help("Current state of the fallback speech-to-text backend")

            Divider()

            VStack(alignment: .leading, spacing: 6) {
                Text("Local transcription command (offline, tried first)")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                TextField("whisper-cli -m /path/ggml-base.bin -f {input} -nt", text: $transcribeCmd)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.callout, design: .monospaced))
                    .help("Local command that transcribes the WAV file at {input} and prints the text to stdout")
                    .accessibilityIdentifier("settings.transcribe-cmd")
                Text("Must contain {input}. The command prints the prompt text to stdout, for example whisper.cpp, faster-whisper or a custom script. Quote paths that contain spaces, like any shell command.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("Transcription model (OpenAI-compatible endpoint fallback)")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                TextField("whisper-1", text: $transcribeModel)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.callout, design: .monospaced))
                    .help("Model name sent to the OpenAI-compatible /audio/transcriptions endpoint")
                    .accessibilityIdentifier("settings.transcribe-model")
                Text("The API fallback uses the base URL and LLM API key from Optional AI & cloud below. Leave the local command empty to use it. If neither is set, Studio shows a clear message and links back here.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if let voiceError {
                Label(voiceError, systemImage: "exclamationmark.triangle.fill")
                    .font(.callout)
                    .foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Divider()
            HStack(spacing: 10) {
                if voiceSaved {
                    savedLabel("Saved.")
                        .transition(.opacity.combined(with: .move(edge: .leading)))
                }
                Spacer()
                Button("Save voice settings") {
                    Task { await saveVoiceSettings() }
                }
                .buttonStyle(.borderedProminent)
                .help("Save the local transcription command and transcription model")
                .accessibilityIdentifier("settings.save-voice")
            }
            .animation(.snappy(duration: 0.2), value: voiceSaved)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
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

    // MARK: - Optional AI, cloud and custom engine settings

    private var optionalServicesSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Everything local works without keys. Keys are stored in the engine's local config file (mode 600) and are never shown again after saving. Requests go out only when you use a feature that needs them.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            VStack(alignment: .leading, spacing: 6) {
                Text("OpenAI-compatible base URL (AI designer, file descriptions, voice transcription)")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                TextField("https://api.openai.com/v1", text: $llmBase)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.callout, design: .monospaced))
                    .help("Base URL of any OpenAI-compatible API, such as OpenAI or a local endpoint")
                Text("Model")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                TextField("gpt-4o-mini", text: $llmModel)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.callout, design: .monospaced))
                    .help("Chat and vision model name used for the AI designer and file descriptions")
                Text("LLM API key \(keyState("llm_api_key_set")) — also used for voice transcription")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                SecureField("Leave blank to keep the saved key", text: $llmKey)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.callout, design: .monospaced))
                    .help("API key for the OpenAI-compatible API; leave blank to keep the saved key")
            }

            Divider()

            VStack(alignment: .leading, spacing: 6) {
                Text("fal.ai API key \(keyState("fal_key_set"))")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                SecureField("Leave blank to keep the saved key", text: $falKey)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.callout, design: .monospaced))
                    .help("API key for the optional Cloud 3D engine on fal.ai")
                Text("Replicate token \(keyState("replicate_token_set"))")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                SecureField("Leave blank to keep the saved token", text: $replicateToken)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.callout, design: .monospaced))
                    .help("API token for the optional Cloud 3D engine on Replicate")
                Text("Custom engine command template")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                TextField("python /path/to/generator.py --image {input} --out {output}", text: $commandTemplate)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.callout, design: .monospaced))
                    .help("Shell command run locally by the Custom engine; placeholders {input}, {prompt}, {output} and {jobdir} are shell-quoted")
                Text("Add {prompt} or {jobdir} if needed. The command must write a mesh to {output}.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Divider()
            HStack(spacing: 10) {
                if servicesSaved {
                    savedLabel("Saved.")
                        .transition(.opacity.combined(with: .move(edge: .leading)))
                }
                Spacer()
                Button("Save AI & cloud settings") {
                    Task { await saveOptionalServices() }
                }
                .buttonStyle(.borderedProminent)
                .help("Save the optional LLM, fal.ai, Replicate and custom command settings")
            }
            .animation(.snappy(duration: 0.2), value: servicesSaved)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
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

    // MARK: - Folders

    private var foldersSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    TextField("Engine folder", text: $enginePath)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(.callout, design: .monospaced))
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
                Text("The engine folder that contains worker.py. Restart the app after changing it.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Divider()
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    TextField("Job data folder", text: $dataPath)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(.callout, design: .monospaced))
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
                Text("Jobs, exports, settings and logs are stored here. Restart the app to apply a change.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Divider()
            HStack(spacing: 10) {
                if foldersSaved {
                    savedLabel("Saved. Restart the app to apply changed folders.")
                        .transition(.opacity.combined(with: .move(edge: .leading)))
                }
                Spacer()
                Button("Save folders") {
                    store.setEnginePath(enginePath)
                    UserDefaults.standard.set(dataPath, forKey: "dataPath")
                    foldersSaved = true
                }
                .buttonStyle(.borderedProminent)
                .help("Save both folders; restart the app to apply changed folders")
            }
            .animation(.snappy(duration: 0.2), value: foldersSaved)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - Keyboard shortcuts

    /// Cheat sheet for every menu shortcut, so new users can find them later.
    private var shortcutsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            ShortcutRow(title: "Studio", keys: "⌘1")
            ShortcutRow(title: "Library", keys: "⌘2")
            ShortcutRow(title: "Convert", keys: "⌘3")
            ShortcutRow(title: "Settings", keys: "⌘,")
            ShortcutRow(title: "Generate a model, or run Convert", keys: "⌘↩")
            ShortcutRow(title: "Choose files in Studio or Convert", keys: "⌘O")
            ShortcutRow(title: "Search models in Library", keys: "⌘F")
            ShortcutRow(title: "Reveal the data folder", keys: "⇧⌘R")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityIdentifier("settings.shortcuts")
    }

    // MARK: - About

    private var aboutSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("3DAI turns photos, video, voice, audio and text into 3D-printable models, exports any common 3D format, and renders stereo pairs and Apple spatial media.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Text("Everything runs on this Mac. There is no server or network listener. Cloud engines are optional and only used if you add a key.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Text("Version 1.0.0 · MIT License. Local image-to-3D uses Stable Fast 3D — Powered by Stability AI (Stability AI Community License). 3D previews use Apple SceneKit. See THIRD_PARTY_NOTICES.md for all credits.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Link(destination: URL(string: "https://buymeacoffee.com/einnovoeg")!) {
                Label("Buy Me a Coffee", systemImage: "cup.and.saucer.fill")
                    .font(.callout)
            }
            .help("Support 3DAI development on Buy Me a Coffee")
            .padding(.top, 2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - Helpers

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

    /// Inline confirmation with a symbol and text, so success is not shown
    /// only through text color. Errors use the shared Settings banner or the
    /// field message.
    private func savedLabel(_ text: String) -> some View {
        Label(text, systemImage: "checkmark.circle.fill")
            .font(.callout)
            .foregroundStyle(.green)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// Fill the fields from the saved config and engine capabilities once the
    /// screen appears.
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
