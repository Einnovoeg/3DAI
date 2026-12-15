import Foundation
import Speech
import AVFoundation

/// On-device dictation for the prompt field.
@MainActor
final class Dictation: ObservableObject {
    @Published var isRecording = false
    @Published var level: Double = 0
    @Published private(set) var status: String = ""

    private let recognizer = SFSpeechRecognizer(locale: Locale.current)
    private let audio = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var transcript = ""
    private var sink: ((String) -> Void)?
    private var meter: Timer?

    func toggle(onText: @escaping (String) -> Void) {
        if isRecording {
            stop()
            return
        }
        sink = onText
        transcript = ""
        Task { await start() }
    }

    private func start() async {
        guard let recognizer, recognizer.isAvailable else {
            status = "Speech recognition is unavailable."
            return
        }
        let speech = await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0) }
        }
        guard speech == .authorized else {
            status = "Enable Speech Recognition in System Settings."
            return
        }
        let mic = await AVCaptureDevice.requestAccess(for: .audio)
        guard mic else {
            status = "Enable microphone access in System Settings."
            return
        }

        do {
            let request = SFSpeechAudioBufferRecognitionRequest()
            request.shouldReportPartialResults = true
            if recognizer.supportsOnDeviceRecognition { request.requiresOnDeviceRecognition = true }
            self.request = request

            let input = audio.inputNode
            let format = input.outputFormat(forBus: 0)
            input.removeTap(onBus: 0)
            input.installTap(onBus: 0, bufferSize: 2048, format: format) { [weak self] buffer, _ in
                self?.request?.append(buffer)
                guard let channel = buffer.floatChannelData?[0] else { return }
                let count = Int(buffer.frameLength)
                guard count > 0 else { return }
                var sum: Float = 0
                for index in 0..<count { sum += channel[index] * channel[index] }
                let rms = sqrt(sum / Float(count))
                Task { @MainActor [weak self] in self?.level = Double(min(1, rms * 12)) }
            }
            audio.prepare()
            try audio.start()

            task = recognizer.recognitionTask(with: request) { [weak self] result, error in
                Task { @MainActor in
                    guard let self else { return }
                    if let result {
                        self.transcript = result.bestTranscription.formattedString
                        self.status = self.transcript
                        if result.isFinal {
                            self.finish()
                        }
                    }
                    if error != nil, self.isRecording {
                        self.finish()
                    }
                }
            }
            isRecording = true
            status = "Listening…"
        } catch {
            status = "Microphone error: \(error.localizedDescription)"
            cleanup()
        }
    }

    func stop() {
        request?.endAudio()
        finish()
    }

    private func finish() {
        let text = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        task?.cancel()
        cleanup()
        if !text.isEmpty { sink?(text + " ") }
        status = ""
    }

    private func cleanup() {
        if audio.isRunning {
            audio.stop()
            audio.inputNode.removeTap(onBus: 0)
        }
        task = nil
        request = nil
        isRecording = false
        level = 0
    }
}
