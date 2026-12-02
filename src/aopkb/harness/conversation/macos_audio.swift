import AVFoundation
import Foundation

private let playbackRate = 24_000.0
private let captureRate = 16_000.0

private struct Command: Decodable {
    let kind: String
    var id: Int?
    var pcm: Data?
}

private struct Packet: Encodable {
    let kind: String
    var id: Int?
    var frames: Int?
    var sequence: Int?
    var pcm: Data?
    var message: String?
}

private final class DuplexAudio {
    let engine = AVAudioEngine()
    let player = AVAudioPlayerNode()
    let playbackFormat = AVAudioFormat(standardFormatWithSampleRate: playbackRate, channels: 1)!
    let captureFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: captureRate,
                                      channels: 1, interleaved: true)!
    private let output = DispatchQueue(label: "aopkb.audio.output")
    private let captureSlots = DispatchSemaphore(value: 100)
    private let encoder = JSONEncoder()
    private var captureSequence = 0
    private var active: Int?
    private var scheduled = 0
    private var played = 0
    private var reported = 0
    private var ended = false
    private var clock: DispatchSourceTimer?

    func send(_ packet: Packet, capture: Bool = false) {
        output.async {
            defer {
                if capture { self.captureSlots.signal() }
            }
            do {
                var line = try self.encoder.encode(packet)
                line.append(10)
                try FileHandle.standardOutput.write(contentsOf: line)
            } catch {
                exit(1)
            }
        }
    }

    func start() throws {
        let permission = AVCaptureDevice.authorizationStatus(for: .audio)
        guard permission != .denied, permission != .restricted else {
            throw AudioFailure("Permita o uso do microfone para o terminal em Ajustes do Sistema.")
        }
        let input = engine.inputNode
        try input.setVoiceProcessingEnabled(true)
        let speaker = engine.outputNode
        // An explicit mono reference avoids the hardware-dependent mixer format.
        let speakerRate = speaker.outputFormat(forBus: 0).sampleRate
        guard speakerRate > 0,
              let reference = AVAudioFormat(standardFormatWithSampleRate: speakerRate, channels: 1) else {
            throw AudioFailure("Não foi possível abrir a saída de áudio para cancelamento de eco.")
        }
        engine.connect(engine.mainMixerNode, to: speaker, format: reference)
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: playbackFormat)
        let sampleRate = input.outputFormat(forBus: 0).sampleRate
        guard sampleRate > 0,
              let format = AVAudioFormat(standardFormatWithSampleRate: sampleRate, channels: 1),
              let converter = AVAudioConverter(from: format, to: captureFormat) else {
            throw AudioFailure("Não foi possível abrir o microfone para cancelamento de eco.")
        }
        input.installTap(onBus: 0, bufferSize: AVAudioFrameCount(sampleRate / 50), format: format) {
            [weak self] buffer, _ in
            self?.capture(buffer, converter: converter)
        }
        engine.prepare()
        try engine.start()
        let timer = DispatchSource.makeTimerSource(queue: .main)
        timer.schedule(deadline: .now(), repeating: .milliseconds(20))
        timer.setEventHandler { [weak self] in self?.reportPosition() }
        timer.resume()
        clock = timer
        send(Packet(kind: "ready"))
    }

    private func capture(_ input: AVAudioPCMBuffer, converter: AVAudioConverter) {
        guard input.frameLength > 0 else { return }
        captureSequence += 1
        // Avoid a backlog on the audio tap if the client stops reading.
        guard captureSlots.wait(timeout: .now()) == .success else { return }
        let capacity = AVAudioFrameCount(ceil(Double(input.frameLength) * captureRate / input.format.sampleRate)) + 64
        guard let converted = AVAudioPCMBuffer(pcmFormat: captureFormat, frameCapacity: capacity) else {
            captureSlots.signal()
            return
        }
        var supplied = false
        var failure: NSError?
        let status = converter.convert(to: converted, error: &failure) { _, state in
            if supplied {
                state.pointee = .noDataNow
                return nil
            }
            supplied = true
            state.pointee = .haveData
            return input
        }
        guard status != .error, converted.frameLength > 0,
              let samples = converted.int16ChannelData?[0] else {
            captureSlots.signal()
            if let failure { send(Packet(kind: "error", message: failure.localizedDescription)) }
            return
        }
        let pcm = Data(bytes: samples, count: Int(converted.frameLength) * 2)
        send(Packet(kind: "mic", sequence: captureSequence, pcm: pcm), capture: true)
    }

    private func audibleFrames() -> Int {
        guard let time = player.lastRenderTime, let at = player.playerTime(forNodeTime: time) else { return played }
        let seconds = Double(at.sampleTime) / at.sampleRate - player.outputPresentationLatency
        return max(played, min(scheduled, Int(max(0, seconds) * playbackRate)))
    }

    private func reportPosition() {
        guard let id = active else { return }
        let frames = audibleFrames()
        if frames > reported {
            reported = frames
            send(Packet(kind: "position", id: id, frames: frames))
        }
    }

    private func finishIfPlayed(_ id: Int) {
        if active == id && ended && scheduled > 0 && played == scheduled {
            active = nil
            player.stop()
            send(Packet(kind: "done", id: id, frames: played))
        }
    }

    private func schedule(_ data: Data, for id: Int) throws {
        guard !ended, !data.isEmpty, data.count % 2 == 0, data.count <= 48_000,
              let buffer = AVAudioPCMBuffer(pcmFormat: playbackFormat,
                                            frameCapacity: AVAudioFrameCount(data.count / 2)),
              let target = buffer.floatChannelData?[0] else {
            throw AudioFailure("Bloco de reprodução inválido.")
        }
        buffer.frameLength = buffer.frameCapacity
        data.withUnsafeBytes { bytes in
            for i in 0..<Int(buffer.frameLength) {
                let sample = bytes.loadUnaligned(fromByteOffset: 2*i, as: Int16.self)
                target[i] = Float(Int16(littleEndian: sample)) / 32768
            }
        }
        scheduled += Int(buffer.frameLength)
        let boundary = scheduled
        player.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { [weak self] _ in
            // stop() also releases scheduled buffers. Only the active ID can report delivery.
            DispatchQueue.main.async {
                guard let self, self.active == id else { return }
                self.played = max(self.played, boundary)
                self.send(Packet(kind: "played", id: id, frames: self.played))
                self.finishIfPlayed(id)
            }
        }
        if !player.isPlaying { player.play() }
    }

    func handle(_ command: Command) throws {
        if command.kind == "shutdown" {
            stop()
            output.sync {}
            exit(0)
        }
        guard let id = command.id else { throw AudioFailure("Comando de áudio sem identificador.") }
        if command.kind == "start" {
            guard active == nil else { throw AudioFailure("Já há uma fala em reprodução.") }
            active = id
            scheduled = 0
            played = 0
            reported = 0
            ended = false
        } else if command.kind == "stop" {
            let position = active == id ? audibleFrames() : 0
            if active == id {
                active = nil
                player.stop()
            }
            send(Packet(kind: "stopped", id: id, frames: position))
        } else {
            guard active == id else { throw AudioFailure("Fala ausente ou substituída.") }
            if command.kind == "chunk", let data = command.pcm {
                try schedule(data, for: id)
            } else if command.kind == "end", scheduled > 0 {
                ended = true
                finishIfPlayed(id)
            } else {
                throw AudioFailure("Comando de reprodução inválido.")
            }
        }
    }

    func stop() {
        active = nil
        clock?.cancel()
        player.stop()
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
    }
}

private struct AudioFailure: LocalizedError {
    var errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

private let audio = DuplexAudio()

do {
    try audio.start()
} catch {
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    exit(1)
}

DispatchQueue.global(qos: .userInitiated).async {
    while let line = readLine() {
        DispatchQueue.main.async {
            do {
                let command = try JSONDecoder().decode(Command.self, from: Data(line.utf8))
                try audio.handle(command)
            } catch {
                audio.send(Packet(kind: "error", message: error.localizedDescription))
            }
        }
    }
    DispatchQueue.main.async {
        audio.stop()
        exit(0)
    }
}
dispatchMain()
