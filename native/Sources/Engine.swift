import Foundation

/// A job as reported by the Python engine.
struct Output: Identifiable, Hashable {
    let name: String
    let label: String
    let path: String
    let type: String
    let kind: String
    let group: String
    let size: Int

    var id: String { path.isEmpty ? "\(type)|\(name)" : path }
    var url: URL { URL(fileURLWithPath: path) }
    var is3D: Bool { kind == "model3d" || kind == "data" || ["stl", "stl_ascii", "obj", "glb", "gltf", "3mf", "amf", "off", "x3d", "ply", "usdz", "usda", "usdc", "dae", "fbx", "blend"].contains(type) }
}

struct InputFile: Identifiable, Hashable {
    let name: String
    let original: String
    let path: String
    let kind: String
    var id: String { path }
}

struct Job: Identifiable, Equatable {
    let id: String
    var title: String
    var status: String
    var stage: String
    var progress: Int
    var mode: String
    var engine: String
    var error: String?
    var prompt: String
    var jobDir: String
    var thumbnailPath: String?
    var previewPath: String?
    var outputs: [Output]
    var inputs: [InputFile]
    var report: [String: Any]
    var spatial: [String: Any]
    var options: [String: Any]
    var generator: [String: Any]
    var media: [String: Any]
    var logs: [String]
    var createdAt: String

    var isRunning: Bool { status == "running" || status == "queued" }
    var isDone: Bool { status == "done" }
    var spatialStatus: String { (spatial["status"] as? String) ?? "idle" }
    var spatialFiles: [String] { (spatial["file_paths"] as? [String]) ?? [] }
    var spatialWarnings: [String] { (spatial["warnings"] as? [String]) ?? [] }
    var spatialVideoPath: String? { spatialFiles.first { $0.lowercased().hasSuffix(".mov") } }
    var spatialPhotoPath: String? { spatialFiles.first { $0.lowercased().hasSuffix(".heic") } }
    var spatialSbsVideoPath: String? { spatialFiles.first { $0.lowercased().hasSuffix(".mp4") } }
    var spatialSummary: String {
        var parts: [String] = []
        if (spatial["video"] as? String) == "ready" { parts.append("MV-HEVC spatial video") }
        if (spatial["photo"] as? String) == "ready" { parts.append("stereo HEIC spatial photo") }
        if (spatial["flat"] as? String) == "ready" { parts.append("flat stereo pack") }
        // An empty string means there is no verified summary to show. Older
        // jobs can have stereo images without per-format statuses; the Library
        // then shows only the image strip instead of a contradictory message.
        return parts.joined(separator: " + ")
    }
    var mediaFrames: [[String: Any]] { (media["frames"] as? [[String: Any]]) ?? [] }
    var contactSheetPath: String? { (media["contact_sheet"] as? [String: Any])?["path"] as? String }
    var hasMedia: Bool { !mediaFrames.isEmpty || contactSheetPath != nil }

    var extentText: String {
        guard let bounds = report["bounds_mm"] as? [Double], bounds.count == 3 else { return "—" }
        return bounds.map { String(format: "%g", $0) }.joined(separator: " × ") + " mm"
    }
    var facesText: String {
        guard let faces = (report["triangles"] as? Int) ?? (report["faces"] as? Int) else { return "—" }
        return NumberFormatter.localizedString(from: NSNumber(value: faces), number: .decimal)
    }
    var watertightText: String {
        (report["watertight"] as? Bool) == true ? "Watertight" : "Needs repair"
    }
    var volumeText: String {
        guard let v = report["volume_cm3"] as? Double else { return "—" }
        return String(format: "%.1f cm³", v)
    }
    var usdzOutput: Output? { outputs.first { $0.type == "usdz" } }
    var thumbURL: URL? { thumbnailPath.map { URL(fileURLWithPath: $0) } }

    static func == (lhs: Job, rhs: Job) -> Bool {
        lhs.id == rhs.id
            && lhs.status == rhs.status
            && lhs.progress == rhs.progress
            && lhs.stage == rhs.stage
            && lhs.outputs.count == rhs.outputs.count
            && lhs.spatialStatus == rhs.spatialStatus
            && lhs.mediaFrames.count == rhs.mediaFrames.count
            && lhs.title == rhs.title
    }
}

enum EngineState: Equatable {
    case starting
    case ready
    case failed(String)
}

/// Owns the Python worker process and speaks JSON lines with it.
final class EngineClient {
    private var process: Process?
    private var stdin: FileHandle?
    private var stdoutPipe: Pipe?
    private var buffer = Data()
    private let lock = NSLock()
    private var pending: [Int: CheckedContinuation<Any, Error>] = [:]
    private var nextID = 1
    private let ioQueue = DispatchQueue(label: "3dai.engine.io")

    var onEvent: (([String: Any]) -> Void)?
    var onTerminate: ((String) -> Void)?

    var isRunning: Bool { process?.isRunning == true }

    // MARK: - Launch

    /// Find the Python engine folder without any hard-coded machine path.
    ///
    /// Order: the folder chosen in Settings, the FORGE_ENGINE environment
    /// variable, a bundled `Resources/engine`, a sibling `engine/` folder,
    /// every parent folder of the app bundle (this finds the checkout's
    /// `app/worker.py` when the app is built in `native/build`), then two
    /// common home-folder locations. The first folder containing `worker.py`
    /// wins.
    static func locateEngine() -> URL? {
        var candidates: [URL] = []
        if let custom = UserDefaults.standard.string(forKey: "enginePath"), !custom.isEmpty {
            candidates.append(URL(fileURLWithPath: custom, isDirectory: true))
        }
        if let env = ProcessInfo.processInfo.environment["FORGE_ENGINE"], !env.isEmpty {
            candidates.append(URL(fileURLWithPath: env, isDirectory: true))
        }
        if let res = Bundle.main.resourceURL {
            candidates.append(res.appendingPathComponent("engine", isDirectory: true))
        }
        let bundleDir = Bundle.main.bundleURL.deletingLastPathComponent()
        candidates.append(bundleDir.appendingPathComponent("engine", isDirectory: true))
        var walker = bundleDir
        for _ in 0..<10 {
            candidates.append(walker.appendingPathComponent("app", isDirectory: true))
            walker.deleteLastPathComponent()
        }
        let home = FileManager.default.homeDirectoryForCurrentUser
        candidates.append(home.appendingPathComponent("3DAI/app", isDirectory: true))
        candidates.append(home.appendingPathComponent("Projects/3DAI/app", isDirectory: true))
        candidates.append(home)
        for candidate in candidates {
            let worker = candidate.appendingPathComponent("worker.py")
            if FileManager.default.fileExists(atPath: worker.path) { return candidate }
        }
        return nil
    }

    static func python(in engine: URL) -> URL? {
        let venv = engine.appendingPathComponent("env/bin/python")
        if FileManager.default.fileExists(atPath: venv.path) { return venv }
        for path in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
            if FileManager.default.fileExists(atPath: path) { return URL(fileURLWithPath: path) }
        }
        return nil
    }

    func start(engine: URL, dataDir: URL) throws {
        stop()
        guard let python = Self.python(in: engine) else {
            throw EngineError("No Python interpreter found for the engine.")
        }
        let worker = engine.appendingPathComponent("worker.py")
        guard FileManager.default.fileExists(atPath: worker.path) else {
            throw EngineError("worker.py is missing from \(engine.path).")
        }
        try FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true)

        // Launch the engine with a clean environment. PYTORCH_ENABLE_MPS_FALLBACK
        // keeps unsupported Metal operations on the CPU instead of failing.
        let process = Process()
        process.executableURL = python
        process.arguments = [worker.path]
        var environment = ProcessInfo.processInfo.environment
        environment["FORGE_DATA"] = dataDir.path
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"
        environment["KMP_DUPLICATE_LIB_OK"] = "TRUE"
        process.environment = environment
        process.currentDirectoryURL = engine

        let stdinPipe = Pipe()
        let stdoutPipe = Pipe()
        let stderrPipe = Pipe()
        process.standardInput = stdinPipe
        process.standardOutput = stdoutPipe
        process.standardError = stderrPipe
        self.stdin = stdinPipe.fileHandleForWriting
        self.stdoutPipe = stdoutPipe

        stdoutPipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard !data.isEmpty else { return }
            self?.ioQueue.async { self?.ingest(data) }
        }
        stderrPipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard !data.isEmpty, let text = String(data: data, encoding: .utf8) else { return }
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty { self?.onEvent?(["event": "stderr", "text": trimmed]) }
        }
        process.terminationHandler = { [weak self] proc in
            let status = "Engine exited with code \(proc.terminationStatus)."
            self?.onTerminate?(status)
        }
        try process.run()
        self.process = process
    }

    func stop() {
        let proc = process
        process = nil
        stdoutPipe?.fileHandleForReading.readabilityHandler = nil
        try? stdin?.close()
        stdin = nil
        if let proc, proc.isRunning { proc.terminate() }
        lock.lock()
        let waiting = pending
        pending.removeAll()
        lock.unlock()
        for (_, continuation) in waiting {
            continuation.resume(throwing: EngineError("The engine stopped."))
        }
    }

    // MARK: - Reading

    private func ingest(_ data: Data) {
        buffer.append(data)
        while let newline = buffer.firstIndex(of: 0x0A) {
            let lineData = buffer.subdata(in: buffer.startIndex..<newline)
            buffer.removeSubrange(buffer.startIndex...newline)
            guard !lineData.isEmpty,
                  let object = try? JSONSerialization.jsonObject(with: lineData),
                  let message = object as? [String: Any] else { continue }
            if let id = message["id"] as? Int {
                lock.lock()
                let continuation = pending.removeValue(forKey: id)
                lock.unlock()
                guard let continuation else { continue }
                if (message["ok"] as? Bool) == true {
                    continuation.resume(returning: message["result"] ?? NSNull())
                } else {
                    continuation.resume(throwing: EngineError((message["error"] as? String) ?? "The engine reported an error."))
                }
            } else {
                onEvent?(message)
            }
        }
    }

    // MARK: - Sending

    func call(_ cmd: String, _ payload: [String: Any] = [:]) async throws -> Any {
        guard let stdin, isRunning else { throw EngineError("The engine is not running.") }
        var request = payload
        request["cmd"] = cmd
        lock.lock()
        let id = nextID
        nextID += 1
        request["id"] = id
        lock.unlock()

        let data = try JSONSerialization.data(withJSONObject: request, options: [])
        return try await withCheckedThrowingContinuation { continuation in
            lock.lock()
            pending[id] = continuation
            lock.unlock()
            do {
                try stdin.write(contentsOf: data + Data([0x0A]))
            } catch {
                lock.lock()
                pending.removeValue(forKey: id)
                lock.unlock()
                continuation.resume(throwing: EngineError("Could not reach the engine: \(error.localizedDescription)"))
            }
        }
    }
}

struct EngineError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}
