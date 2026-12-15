import AVFoundation
import Combine
import Foundation
import Speech

/// Captures a spoken prompt for the Studio.
///
/// One microphone tap feeds two paths at the same time:
/// 1. Apple Speech recognition (live, on-device when supported, no key needed).
/// 2. A 16 kHz mono WAV file written by `VoiceAudioRecorder`.
///
/// When recording stops, a non-empty live transcript goes into the prompt at
/// once. Otherwise the WAV file is sent to the Python engine's `transcribe`
/// command, which uses the local command or OpenAI-compatible endpoint saved
/// in Settings → Voice & transcription. This fallback keeps voice input usable
/// when Speech permission is off, on-device recognition is unavailable, or the
/// speech service fails. If no fallback is configured, the engine returns a
/// clear message that points the user to Settings instead of failing silently.
@MainActor
final class Dictation: ObservableObject {
    @Published var isRecording = false
    @Published var isTranscribing = false
    @Published var level: Double = 0
    @Published private(set) var status: String = ""
    /// Last error or guidance shown under the prompt field.
    @Published var message: String?

    private let recognizer = SFSpeechRecognizer(locale: Locale.current)
    private let audio = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var transcript = ""
    private var recorder: VoiceAudioRecorder?
    private var sink: ((String) -> Void)?
    private var transcriber: ((URL) async throws -> String)?

    /// Start or stop recording.
    /// - Parameters:
    ///   - onText: Receives the final prompt text to add to the prompt box.
    ///   - transcribe: Sends the recorded WAV to the engine fallback and returns its text.
    func toggle(
        onText: @escaping (String) -> Void,
        transcribe: @escaping (URL) async throws -> String
    ) {
        if isRecording {
            stop()
            return
        }
        guard !isTranscribing else { return }
        sink = onText
        transcriber = transcribe
        transcript = ""
        message = nil
        Task { await start() }
    }

    private func start() async {
        status = "Checking microphone permission…"
        let mic = await AVCaptureDevice.requestAccess(for: .audio)
        guard mic else {
            status = ""
            message = "Microphone access is off. Open System Settings → Privacy & Security → Microphone and turn on 3DAI, then try Speak again."
            return
        }

        // Apple Speech is optional. When it is off or unavailable, recording
        // still runs so the engine fallback can transcribe the WAV file.
        // Skip the permission prompt when this Mac has no recognizer at all.
        let speech: SFSpeechRecognizerAuthorizationStatus
        if recognizer == nil {
            speech = .denied
        } else {
            speech = await withCheckedContinuation { continuation in
                SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0) }
            }
        }
        let useSpeech = speech == .authorized && (recognizer?.isAvailable ?? false)

        let input = audio.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.channelCount > 0, format.sampleRate > 0 else {
            status = ""
            message = "No microphone input was found. Connect a microphone or choose an input in System Settings → Sound."
            return
        }
        let rec = VoiceAudioRecorder()
        guard rec.open(inputFormat: format) else {
            status = ""
            message = "Could not start the audio recorder. Check that the temporary folder is writable."
            return
        }
        recorder = rec

        let speechRequest: SFSpeechAudioBufferRecognitionRequest?
        if useSpeech {
            let req = SFSpeechAudioBufferRecognitionRequest()
            req.shouldReportPartialResults = true
            if recognizer?.supportsOnDeviceRecognition == true {
                req.requiresOnDeviceRecognition = true
            }
            request = req
            speechRequest = req
        } else {
            speechRequest = nil
        }

        do {
            input.removeTap(onBus: 0)
            // Audio thread: write the fallback WAV and feed live speech. Only
            // the microphone level is sent back to the main actor.
            input.installTap(onBus: 0, bufferSize: 2048, format: format) { [weak self] buffer, _ in
                rec.append(buffer)
                speechRequest?.append(buffer)
                guard let channel = buffer.floatChannelData?[0] else { return }
                let count = Int(buffer.frameLength)
                guard count > 0 else { return }
                var sum: Float = 0
                for index in 0..<count { sum += channel[index] * channel[index] }
                let rms = sqrt(sum / Float(count))
                let meter = Double(min(1, rms * 12))
                Task { @MainActor [weak self] in self?.level = meter }
            }
            audio.prepare()
            try audio.start()

            if let recognizer, let req = speechRequest {
                task = recognizer.recognitionTask(with: req) { [weak self] result, error in
                    Task { @MainActor in
                        guard let self, self.isRecording else { return }
                        if let result {
                            self.transcript = result.bestTranscription.formattedString
                        }
                        if error != nil {
                            // Keep recording: the WAV will use the engine fallback.
                            self.status = "Recording… Apple speech stopped; the fallback transcriber will be used when you stop."
                        }
                    }
                }
            }
            isRecording = true
            status = useSpeech
                ? "Listening… tap Speak again to stop."
                : "Recording… Apple speech is off; the fallback transcriber will be used when you stop."
        } catch {
            if audio.isRunning { audio.stop() }
            input.removeTap(onBus: 0)
            try? FileManager.default.removeItem(at: rec.url)
            recorder = nil
            request = nil
            task?.cancel()
            task = nil
            status = ""
            message = "Microphone error: \(error.localizedDescription)"
        }
    }

    /// Stop recording and hand the text to the prompt.
    func stop() {
        guard isRecording else { return }
        isRecording = false
        audio.inputNode.removeTap(onBus: 0)
        if audio.isRunning { audio.stop() }
        request?.endAudio()
        task?.cancel()
        task = nil
        request = nil
        level = 0

        let recorded = recorder?.finish()
        recorder = nil
        let live = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        transcript = ""

        if !live.isEmpty {
            if let recorded { try? FileManager.default.removeItem(at: recorded) }
            sink?(live + " ")
            status = ""
            return
        }
        guard let recorded else {
            status = ""
            message = "No speech was captured. Check the microphone and try again, or type the prompt."
            return
        }
        guard let transcriber else {
            try? FileManager.default.removeItem(at: recorded)
            status = ""
            message = "No transcriber is available."
            return
        }
        isTranscribing = true
        status = "Transcribing recording…"
        Task { [weak self] in
            defer { try? FileManager.default.removeItem(at: recorded) }
            do {
                let text = try await transcriber(recorded)
                guard let self else { return }
                let clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
                self.isTranscribing = false
                self.status = ""
                if clean.isEmpty {
                    self.message = "The transcriber returned no text. Speak longer, check Settings → Voice & transcription, or type the prompt."
                } else {
                    self.message = nil
                    self.sink?(clean + " ")
                }
            } catch {
                guard let self else { return }
                self.isTranscribing = false
                self.status = ""
                self.message = error.localizedDescription
            }
        }
    }
}
