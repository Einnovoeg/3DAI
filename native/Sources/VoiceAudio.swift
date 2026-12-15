import AVFoundation
import Foundation

/// Writes microphone buffers to a 16 kHz mono 16-bit PCM WAV file.
///
/// `Dictation` uses this for the speech-to-text fallback. A tap on the
/// microphone gives hardware buffers (often 48 kHz float stereo); this class
/// converts them with `AVAudioConverter` and appends them to a temporary WAV
/// that can be sent to the Python engine's `transcribe` command.
///
/// The class is separate from the Speech framework so the conversion and WAV
/// writing can be tested without a microphone or a permission prompt.
final class VoiceAudioRecorder {
    /// 16 kHz mono 16-bit PCM is small and accepted by whisper tools and speech APIs.
    static let outputFormat = AVAudioFormat(
        commonFormat: .pcmFormatInt16,
        sampleRate: 16_000,
        channels: 1,
        interleaved: true
    )!

    /// Location of the temporary WAV file.
    let url: URL

    private let lock = NSLock()
    private var file: AVAudioFile?
    private var converter: AVAudioConverter?
    private var sourceFormat: AVAudioFormat?

    init(url: URL? = nil) {
        if let url {
            self.url = url
        } else {
            let name = "3dai-voice-\(UUID().uuidString).wav"
            self.url = FileManager.default.temporaryDirectory.appendingPathComponent(name)
        }
    }

    /// Create a fresh WAV file for audio in `inputFormat`.
    /// Returns false when the hardware format is empty or conversion is unsupported.
    @discardableResult
    func open(inputFormat: AVAudioFormat) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        closeLocked()
        guard inputFormat.channelCount > 0, inputFormat.sampleRate > 0 else { return false }
        guard let converter = AVAudioConverter(from: inputFormat, to: Self.outputFormat) else { return false }
        do {
            try? FileManager.default.removeItem(at: url)
            let out = try AVAudioFile(
                forWriting: url,
                settings: Self.outputFormat.settings,
                commonFormat: .pcmFormatInt16,
                interleaved: true
            )
            file = out
            self.converter = converter
            sourceFormat = inputFormat
            return true
        } catch {
            return false
        }
    }

    /// Convert one microphone buffer and append it to the WAV file.
    /// Safe to call from the audio tap thread; the lock keeps calls in order.
    func append(_ buffer: AVAudioPCMBuffer) {
        lock.lock()
        defer { lock.unlock() }
        guard let converter, file != nil, let source = sourceFormat else { return }
        let ratio = Self.outputFormat.sampleRate / source.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 1024
        guard capacity > 0,
              let output = AVAudioPCMBuffer(pcmFormat: Self.outputFormat, frameCapacity: capacity) else { return }
        var delivered = false
        var error: NSError?
        let status = converter.convert(to: output, error: &error) { _, outStatus in
            if delivered {
                outStatus.pointee = .noDataNow
                return nil
            }
            delivered = true
            outStatus.pointee = .haveData
            return buffer
        }
        if status == .error || output.frameLength == 0 { return }
        try? file?.write(from: output)
    }

    /// Flush pending resampler frames, close the file and return its URL when it has audio.
    func finish() -> URL? {
        lock.lock()
        defer { lock.unlock() }
        flushLocked()
        file = nil
        converter = nil
        sourceFormat = nil
        let attributes = try? FileManager.default.attributesOfItem(atPath: url.path)
        let size = (attributes?[.size] as? NSNumber)?.intValue ?? 0
        // A WAV header alone is 44 bytes; smaller or equal means no audio frames.
        return size > 44 ? url : nil
    }

    /// Close and delete the temporary file.
    func cancel() {
        lock.lock()
        defer { lock.unlock() }
        closeLocked()
        try? FileManager.default.removeItem(at: url)
    }

    /// Pull any frames still buffered in the sample-rate converter.
    private func flushLocked() {
        guard let converter, file != nil else { return }
        for _ in 0..<4 {
            guard let output = AVAudioPCMBuffer(pcmFormat: Self.outputFormat, frameCapacity: 4096) else { break }
            var error: NSError?
            let status = converter.convert(to: output, error: &error) { _, outStatus in
                outStatus.pointee = .endOfStream
                return nil
            }
            if output.frameLength > 0 { try? file?.write(from: output) }
            if status == .error || status == .endOfStream || output.frameLength == 0 { break }
        }
    }

    private func closeLocked() {
        file = nil
        converter = nil
        sourceFormat = nil
    }
}
