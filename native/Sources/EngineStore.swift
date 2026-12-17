import Foundation
import SwiftUI

enum AppSection: String, CaseIterable, Identifiable {
    case studio, library, convert, settings
    var id: String { rawValue }
    var title: String {
        switch self {
        case .studio: return "Studio"
        case .library: return "Library"
        case .convert: return "Convert"
        case .settings: return "Settings"
        }
    }
    /// SF Symbol for the sidebar. These name what each place holds; no
    /// sparkle or magic-wand icon is used for a primary destination.
    var icon: String {
        switch self {
        case .studio: return "cube"
        case .library: return "square.stack.3d.up"
        case .convert: return "arrow.triangle.2.circlepath"
        case .settings: return "gearshape"
        }
    }
    /// Menu shortcut shown beside the sidebar row.
    var shortcut: String {
        switch self {
        case .studio: return "⌘1"
        case .library: return "⌘2"
        case .convert: return "⌘3"
        case .settings: return "⌘,"
        }
    }
}

@MainActor
final class EngineStore: ObservableObject {
    @Published var state: EngineState = .starting
    @Published var jobs: [Job] = []
    @Published var config: [String: Any] = [:]
    @Published var capabilities: [String: Any] = [:]
    @Published var formats: [[String: Any]] = []
    @Published var defaults: [String: Any] = [:]
    @Published var modelSetup: [String: Any] = [:]
    @Published var section: AppSection = .studio
    @Published var selectedJobID: String?
    @Published var attached: [URL] = []
    @Published var prompt: String = ""
    @Published var mode: String = "auto"
    @Published var quality: String = "standard"
    @Published var maxMM: Double = 120
    @Published var chosenFormats: Set<String> = ["stl", "glb", "3mf", "obj"]
    @Published var convertFormats: Set<String> = ["stl", "glb", "3mf", "obj"]
    @Published var convertResize = false
    @Published var convertJobID: String?
    @Published var watertight = false
    @Published var smoothing: Double = 0
    @Published var heightSource = "tone"
    @Published var foregroundRatio: Double = 0.85
    @Published var busy = false
    @Published var banner: String?
    @Published var logLines: [String] = []
    @Published var previewReady: Set<String> = []
    @Published var preparingPreview: Set<String> = []
    @Published var enginePathText: String = ""

    let client = EngineClient()
    private var timer: Timer?
    private var booted = false

    var engineDir: URL? { EngineClient.locateEngine() }

    var ai3dReady: Bool {
        ((capabilities["ai3d"] as? [String: Any])?["ready"] as? Bool) ?? false
    }
    var depthReady: Bool {
        ((capabilities["depth"] as? [String: Any])?["ready"] as? Bool) ?? false
    }
    /// Fallback speech-to-text state reported by the engine (local command or LLM endpoint).
    var transcription: [String: Any] { (capabilities["transcription"] as? [String: Any]) ?? [:] }
    var transcriptionReady: Bool { (transcription["ready"] as? Bool) ?? false }
    var transcriptionMessage: String {
        (transcription["message"] as? String) ?? "Checking the speech fallback…"
    }

    var selectedJob: Job? { jobs.first { $0.id == selectedJobID } }
    var modelComponents: [[String: Any]] { (modelSetup["components"] as? [[String: Any]]) ?? [] }
    var modelDownloads: [String: [String: Any]] { (modelSetup["downloads"] as? [String: [String: Any]]) ?? [:] }
    var modelDownloadRunning: Bool {
        modelDownloads.values.contains { ($0["status"] as? String) == "running" }
    }
    func modelComponent(_ id: String) -> [String: Any] {
        modelComponents.first { ($0["id"] as? String) == id } ?? [:]
    }
    func modelDownload(_ id: String) -> [String: Any] {
        modelDownloads[id] ?? [:]
    }

    // MARK: - Boot

    func boot() async {
        guard !booted else { return }
        booted = true
        client.onEvent = { [weak self] event in
            Task { @MainActor in self?.handleEvent(event) }
        }
        client.onTerminate = { [weak self] message in
            Task { @MainActor in
                guard let self else { return }
                if case .ready = self.state { self.state = .failed(message) }
                self.busy = false
            }
        }
        guard let engine = engineDir else {
            state = .failed("The Python engine folder was not found. Set it in Settings.")
            return
        }
        enginePathText = engine.path
        let dataDir = Self.dataDirectory()
        do {
            try client.start(engine: engine, dataDir: dataDir)
            state = .ready
            await refreshState()
            _ = try? await client.call("reveal")
        } catch {
            state = .failed(error.localizedDescription)
        }
        startPolling()
    }

    static func dataDirectory() -> URL {
        if let custom = UserDefaults.standard.string(forKey: "dataPath"), !custom.isEmpty {
            return URL(fileURLWithPath: custom, isDirectory: true)
        }
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support")
        return base.appendingPathComponent("3DAI/data", isDirectory: true)
    }

    private func handleEvent(_ event: [String: Any]) {
        guard let name = event["event"] as? String else { return }
        switch name {
        case "ready":
            state = .ready
        case "stderr":
            if let text = event["text"] as? String {
                appendLog(text)
            }
        default:
            break
        }
    }

    private func appendLog(_ text: String) {
        logLines.append(text)
        if logLines.count > 400 { logLines.removeFirst(logLines.count - 400) }
    }

    // MARK: - Polling

    private func startPolling() {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 1.4, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.state == .ready else { return }
                let active = self.busy || self.modelDownloadRunning || self.jobs.contains { $0.isRunning || $0.spatialStatus == "running" }
                guard active else { return }
                await self.refreshState()
                if let id = self.selectedJob?.id { await self.refreshJob(id) }
            }
        }
    }

    func refreshState() async {
        do {
            guard let result = try await client.call("state") as? [String: Any] else { return }
            config = (result["config"] as? [String: Any]) ?? [:]
            capabilities = (result["capabilities"] as? [String: Any]) ?? [:]
            formats = (result["formats"] as? [[String: Any]]) ?? []
            defaults = (result["defaults"] as? [String: Any]) ?? [:]
            if let setup = result["model_setup"] as? [String: Any] { modelSetup = setup }
            jobs = parseJobs(result["jobs"])
            if selectedJobID == nil { selectedJobID = jobs.first?.id }
            let running = jobs.contains { $0.isRunning || $0.spatialStatus == "running" }
            if !running { busy = false }
        } catch {
            busy = false
            if case .ready = state { state = .failed(error.localizedDescription) }
        }
    }

    private func parseJobs(_ any: Any?) -> [Job] {
        guard let list = any as? [[String: Any]] else { return [] }
        return list.map(parseJob)
    }

    private func parseJob(_ raw: [String: Any]) -> Job {
        let outputs: [Output] = (raw["outputs"] as? [[String: Any]] ?? []).map { item in
            Output(
                name: str(item["name"]),
                label: str(item["label"], fallback: str(item["name"])),
                path: str(item["path"]),
                type: str(item["type"]),
                kind: str(item["kind"]),
                group: str(item["group"]),
                size: int(item["size"])
            )
        }
        if ProcessInfo.processInfo.environment["THREEDAI_DEBUG"] == "1" {
            FileHandle.standardError.write(Data(("outputs: " + outputs.map { "\($0.type)|\($0.path)|\($0.size)|id=\($0.id.hashValue)" }.joined(separator: " ; ") + "\n").utf8))
        }
        let inputs: [InputFile] = (raw["inputs"] as? [[String: Any]] ?? []).map { item in
            InputFile(
                name: str(item["name"]),
                original: str(item["original"]),
                path: str(item["path"]),
                kind: str(item["kind"])
            )
        }
        let logs: [String] = (raw["logs"] as? [[String: Any]] ?? []).map { entry in
            let level = str(entry["level"], fallback: "info")
            return "[\(level)] \(str(entry["message"]))"
        }
        return Job(
            id: str(raw["id"]),
            title: str(raw["title"], fallback: "Untitled"),
            status: str(raw["status"], fallback: "queued"),
            stage: str(raw["stage"]),
            progress: int(raw["progress"]),
            mode: str(raw["mode"]),
            engine: str(raw["engine"]),
            error: raw["error"] as? String,
            prompt: str(raw["prompt"]),
            jobDir: str(raw["job_dir"]),
            thumbnailPath: raw["thumbnail_path"] as? String,
            previewPath: raw["preview_path"] as? String,
            outputs: outputs,
            inputs: inputs,
            report: (raw["report"] as? [String: Any]) ?? [:],
            spatial: (raw["spatial"] as? [String: Any]) ?? [:],
            options: (raw["options"] as? [String: Any]) ?? [:],
            generator: (raw["generator"] as? [String: Any]) ?? [:],
            media: (raw["media"] as? [String: Any]) ?? [:],
            logs: logs,
            createdAt: str(raw["created_at"])
        )
    }

    func refreshJob(_ id: String) async {
        do {
            guard let result = try await client.call("job", ["job_id": id]) as? [String: Any] else { return }
            let job = parseJob(result)
            if let index = jobs.firstIndex(where: { $0.id == id }) {
                jobs[index] = job
            } else {
                jobs.insert(job, at: 0)
            }
            if job.isRunning == false && busy && job.status != "queued" {
                busy = false
            }
        } catch {
            appendLog("Refresh failed: \(error.localizedDescription)")
        }
    }

    // MARK: - Actions

    func generate() async {
        guard !attached.isEmpty || !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            banner = "Add a photo, video, 3D file or prompt first."
            return
        }
        busy = true
        banner = nil
        let files = attached.map { url -> [String: Any] in
            ["path": url.path, "name": url.lastPathComponent, "mime": mimeType(for: url)]
        }
        var options: [String: Any] = [
            "quality": quality,
            "max_mm": maxMM,
            "formats": Array(chosenFormats),
            "watertight": watertight,
            "smooth": Int(smoothing),
            "height_source": heightSource,
            "foreground_ratio": foregroundRatio
        ]
        if mode == "ai3d" || (mode == "auto" && ai3dReady) { options["foreground_ratio"] = foregroundRatio }
        do {
            let payload: [String: Any] = [
                "mode": mode,
                "prompt": prompt,
                "files": files,
                "options": options
            ]
            guard let result = try await client.call("generate", payload) as? [String: Any] else { return }
            let job = parseJob(result)
            jobs.insert(job, at: 0)
            selectedJobID = job.id
            section = .library
        } catch {
            busy = false
            banner = error.localizedDescription
        }
    }

    /// Run the Convert screen's import job. Shared by the Convert button and
    /// the Model menu (⌘↩), so both paths do the same thing.
    func convert() async {
        guard !attached.isEmpty else {
            banner = "Choose or drop a 3D file first."
            return
        }
        guard !busy else { return }
        busy = true
        banner = nil
        mode = "import"
        let files = attached.map { url -> [String: Any] in
            ["path": url.path, "name": url.lastPathComponent, "mime": mimeType(for: url)]
        }
        let payload: [String: Any] = [
            "mode": "import",
            "prompt": prompt,
            "files": files,
            "options": [
                "quality": quality,
                "max_mm": maxMM,
                "formats": Array(convertFormats),
                "repair": true,
                "resize": convertResize,
                "watertight": watertight,
                "smooth": Int(smoothing)
            ]
        ]
        do {
            if let result = try await client.call("generate", payload) as? [String: Any] {
                convertJobID = result["id"] as? String
                await refreshState()
            }
        } catch {
            banner = error.localizedDescription
        }
        busy = false
    }

    func exportMore(jobID: String, formats: [String]) async {
        sessionBusy { [self] in
            guard let result = try await client.call("export", ["job_id": jobID, "formats": formats]) as? [String: Any] else { return }
            replace(parseJob(result))
        }
    }

    func makeSpatial(
        jobID: String,
        width: Int = 900,
        separation: Double = 3.5,
        video: Bool = true,
        photo: Bool = true,
        flat: Bool = true,
        duration: Double = 2.0,
        fps: Int = 30,
        disparityAdjustment: Double = 2.0
    ) async {
        do {
            let payload: [String: Any] = [
                "job_id": jobID,
                "width": width,
                "separation": separation,
                "video": video,
                "photo": photo,
                "flat": flat,
                "seconds": duration,
                "fps": fps,
                "disparity_adjustment": disparityAdjustment
            ]
            if let result = try await client.call("spatial", payload) as? [String: Any] {
                replace(parseJob(result))
            }
        } catch {
            banner = error.localizedDescription
        }
    }

    func downloadModel(_ component: String, force: Bool = false) async {
        do {
            if let result = try await client.call("download_model", ["component": component, "force": force]) as? [String: Any] {
                if let setup = result["model_setup"] as? [String: Any] { modelSetup = setup }
                await refreshState()
            }
        } catch {
            banner = error.localizedDescription
        }
    }

    func deleteJob(_ id: String) async {
        do {
            _ = try await client.call("delete", ["job_id": id])
            jobs.removeAll { $0.id == id }
            if selectedJobID == id { selectedJobID = jobs.first?.id }
        } catch {
            banner = error.localizedDescription
        }
    }

    func saveConfig(_ updates: [String: Any]) async {
        do {
            guard let result = try await client.call("config", ["updates": updates]) as? [String: Any] else { return }
            config = (result["config"] as? [String: Any]) ?? config
            capabilities = (result["capabilities"] as? [String: Any]) ?? capabilities
            formats = (result["formats"] as? [[String: Any]]) ?? formats
            // Success is shown inline by each Settings section ("Saved.").
            // The shared banner stays reserved for real errors, so Studio
            // never shows an orange warning after a successful save.
            banner = nil
        } catch {
            banner = error.localizedDescription
        }
    }

    func prepareUSDZ(for job: Job) async {
        if job.usdzOutput != nil { return }
        guard !preparingPreview.contains(job.id) else { return }
        preparingPreview.insert(job.id)
        defer { preparingPreview.remove(job.id) }
        do {
            if let result = try await client.call("export", ["job_id": job.id, "formats": ["usdz"]]) as? [String: Any] {
                replace(parseJob(result))
            }
        } catch {
            appendLog("USDZ preview failed: \(error.localizedDescription)")
        }
    }

    /// Send a recorded WAV file to the engine fallback transcriber.
    /// The engine uses the local command or OpenAI-compatible endpoint from Settings.
    func transcribe(file: URL) async throws -> String {
        let result = try await client.call("transcribe", ["path": file.path])
        if let dict = result as? [String: Any], let text = dict["text"] as? String { return text }
        return (result as? String) ?? ""
    }

    func describe(file: URL) async -> String? {
        do {
            let kind = kindOf(file)
            let result = try await client.call("describe", ["path": file.path, "kind": kind])
            if let dict = result as? [String: Any] {
                return dict["summary"] as? String ?? dict["description"] as? String
            }
            return result as? String
        } catch {
            banner = error.localizedDescription
            return nil
        }
    }

    private func replace(_ job: Job) {
        if let index = jobs.firstIndex(where: { $0.id == job.id }) {
            jobs[index] = job
        } else {
            jobs.insert(job, at: 0)
        }
    }

    private func sessionBusy(_ work: @escaping () async throws -> Void) {
        Task {
            do {
                try await work()
            } catch {
                banner = error.localizedDescription
            }
        }
    }

    func shutdown() {
        timer?.invalidate()
        timer = nil
        Task { _ = try? await client.call("quit") }
        client.stop()
    }

    func setEnginePath(_ path: String) {
        UserDefaults.standard.set(path, forKey: "enginePath")
    }

    // MARK: - Helpers

    private func str(_ any: Any?, fallback: String = "") -> String {
        if let value = any as? String { return value }
        if let value = any as? NSNumber { return value.stringValue }
        return fallback
    }

    private func int(_ any: Any?) -> Int {
        if let value = any as? Int { return value }
        if let value = any as? NSNumber { return value.intValue }
        if let value = any as? String { return Int(value) ?? 0 }
        return 0
    }

    func kindOf(_ url: URL) -> String {
        let ext = url.pathExtension.lowercased()
        if ["png", "jpg", "jpeg", "webp", "gif", "heic", "heif", "avif", "bmp", "tif", "tiff"].contains(ext) { return "image" }
        if ["mp4", "mov", "m4v", "webm", "avi", "mkv"].contains(ext) { return "video" }
        if ["mp3", "wav", "m4a", "aac", "flac", "ogg", "aiff"].contains(ext) { return "audio" }
        if ["stl", "obj", "ply", "glb", "gltf", "3mf", "amf", "off", "x3d", "usdz", "usd", "usda", "usdc", "dae", "fbx", "blend"].contains(ext) { return "mesh" }
        return "file"
    }

    func mimeType(for url: URL) -> String {
        let ext = url.pathExtension.lowercased()
        switch ext {
        case "png": return "image/png"
        case "jpg", "jpeg": return "image/jpeg"
        case "webp": return "image/webp"
        case "heic", "heif": return "image/heic"
        case "mp4", "m4v": return "video/mp4"
        case "mov": return "video/quicktime"
        case "mp3": return "audio/mpeg"
        case "wav": return "audio/wav"
        case "m4a": return "audio/mp4"
        case "stl": return "model/stl"
        case "obj": return "model/obj"
        case "glb": return "model/gltf-binary"
        case "gltf": return "model/gltf+json"
        case "3mf": return "model/3mf"
        case "ply": return "model/ply"
        case "amf": return "application/x-amf"
        case "off": return "model/off"
        case "x3d": return "model/x3d+xml"
        case "usdz": return "model/vnd.usdz+zip"
        case "usdc": return "model/vnd.usd"
        default: return "application/octet-stream"
        }
    }
}
