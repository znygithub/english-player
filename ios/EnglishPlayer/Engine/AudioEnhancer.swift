import Foundation
import AVFoundation
import MediaToolbox

// MARK: - Pure-Swift Voice Recording Normalizer (Mac + iOS)

enum VoiceRecordingNormalizer {
    /// Normalize a recorded speech clip (e.g. quiet MacBook/iPhone mic `.m4a`) to clear, movie-matched
    /// loudness with a transparent soft limiter so it never clips. Runs in < 15 ms with zero subprocesses.
    static func normalize(inputURL: URL) -> URL {
        guard let inFile = try? AVAudioFile(forReading: inputURL) else {
            return inputURL
        }
        let format = inFile.processingFormat
        let frameCount = AVAudioFrameCount(inFile.length)
        guard frameCount > 0,
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frameCount)
        else {
            return inputURL
        }
        do {
            try inFile.read(into: buffer)
        } catch {
            return inputURL
        }
        guard let channelData = buffer.floatChannelData else {
            return inputURL
        }

        let channels = Int(format.channelCount)
        let n = Int(buffer.frameLength)
        guard channels > 0, n > 0 else { return inputURL }

        // 1. Measure active speech RMS (ignoring near-silence below noise floor) and peak
        var activeSumSq: Double = 0
        var activeCount: Int = 0
        var overallSumSq: Double = 0
        var peak: Float = 0

        for ch in 0..<channels {
            let ptr = channelData[ch]
            for i in 0..<n {
                let s = ptr[i]
                let absS = abs(s)
                if absS > peak { peak = absS }
                let sq = Double(s * s)
                overallSumSq += sq
                if absS > 0.008 {
                    activeSumSq += sq
                    activeCount += 1
                }
            }
        }

        guard peak > 0.0005 else { return inputURL }
        let rms: Double
        if activeCount > max(64, n / 40) {
            rms = sqrt(activeSumSq / Double(activeCount))
        } else {
            rms = sqrt(overallSumSq / Double(n * channels))
        }
        guard rms > 0.0005 else { return inputURL }

        // Target RMS ~0.26 (~ -11.7 dBFS) matches dynaudnorm-boosted movie dialogue cleanly.
        let targetRMS = 0.26
        let gain = Float(min(14.0, max(1.8, targetRMS / rms)))

        // 2. Apply DC-offset removal + gain + smooth tanh soft-limiter (transparent below 0.65, ceiling 0.96)
        let knee: Float = 0.65
        let headroom: Float = 0.31
        for ch in 0..<channels {
            let ptr = channelData[ch]
            var mean: Double = 0
            for i in 0..<n { mean += Double(ptr[i]) }
            let dc = Float(mean / Double(n))

            for i in 0..<n {
                let boosted = (ptr[i] - dc) * gain
                if boosted > knee {
                    ptr[i] = knee + headroom * tanh((boosted - knee) / headroom)
                } else if boosted < -knee {
                    ptr[i] = -knee + headroom * tanh((boosted + knee) / headroom)
                } else {
                    ptr[i] = boosted
                }
            }
        }

        // 3. Write normalized PCM `.caf` next to inputURL for instant AVAudioPlayer playback
        let outName = inputURL.deletingPathExtension().lastPathComponent + "_norm.caf"
        let outURL = inputURL.deletingLastPathComponent().appendingPathComponent(outName)
        try? FileManager.default.removeItem(at: outURL)

        let outSettings: [String: Any] = [
            AVFormatIDKey: Int(kAudioFormatLinearPCM),
            AVSampleRateKey: format.sampleRate,
            AVNumberOfChannelsKey: channels,
            AVLinearPCMBitDepthKey: 16,
            AVLinearPCMIsBigEndianKey: false,
            AVLinearPCMIsFloatKey: false,
            AVLinearPCMIsNonInterleaved: false
        ]
        do {
            let outFile = try AVAudioFile(forWriting: outURL, settings: outSettings, commonFormat: .pcmFormatFloat32, interleaved: false)
            try outFile.write(from: buffer)
            return outURL
        } catch {
            return inputURL
        }
    }
}

// MARK: - Real-Time Soft-Limited Dialogue Booster (MTAudioProcessingTap on AVPlayerItem)

/// Boosts quiet cinema/5.1 movie dialogue (~ -27 LUFS) up to crisp, clear mobile listening loudness
/// (~ -14 LUFS) in real time with zero re-encoding and zero harsh clipping.
enum DialogueAudioBooster {
    private final class TapState {
        let gain: Float
        var isFloatPCM: Bool = true
        init(gain: Float) {
            self.gain = gain
        }
    }

    /// Asynchronously attaches a real-time soft-limited dialogue gain audioMix to `item`.
    /// Safe to call right after creating an `AVPlayerItem(url:)`.
    @MainActor
    static func apply(to item: AVPlayerItem, gain: Float = 2.8) {
        let asset = item.asset
        Task { @MainActor in
            guard let tracks = try? await asset.loadTracks(withMediaType: .audio),
                  let audioTrack = tracks.first
            else { return }
            guard let mix = makeAudioMix(for: audioTrack, gain: gain) else { return }
            item.audioMix = mix
        }
    }

    private static func makeAudioMix(for track: AVAssetTrack, gain: Float) -> AVMutableAudioMix? {
        let state = TapState(gain: gain)
        var callbacks = MTAudioProcessingTapCallbacks(
            version: kMTAudioProcessingTapCallbacksVersion_0,
            clientInfo: Unmanaged.passRetained(state).toOpaque(),
            init: { tap, clientInfo, tapStorageOut in
                tapStorageOut.pointee = clientInfo
            },
            finalize: { tap in
                let ptr = MTAudioProcessingTapGetStorage(tap)
                Unmanaged<TapState>.fromOpaque(ptr).release()
            },
            prepare: { tap, _, processingFormat in
                let state = Unmanaged<TapState>.fromOpaque(MTAudioProcessingTapGetStorage(tap)).takeUnretainedValue()
                let fmt = processingFormat.pointee
                state.isFloatPCM = (fmt.mFormatID == kAudioFormatLinearPCM) && ((fmt.mFormatFlags & kAudioFormatFlagIsFloat) != 0)
            },
            unprepare: { _ in },
            process: { tap, numberFrames, _, bufferListInOut, numberFramesOut, flagsOut in
                let status = MTAudioProcessingTapGetSourceAudio(
                    tap,
                    numberFrames,
                    bufferListInOut,
                    flagsOut,
                    nil,
                    numberFramesOut
                )
                guard status == noErr else { return }

                let state = Unmanaged<TapState>.fromOpaque(MTAudioProcessingTapGetStorage(tap)).takeUnretainedValue()
                guard state.isFloatPCM else { return }

                let gain = state.gain
                let knee: Float = 0.62
                let headroom: Float = 0.34
                let abl = UnsafeMutableAudioBufferListPointer(bufferListInOut)
                for buf in abl {
                    guard let raw = buf.mData else { continue }
                    let sampleCount = Int(buf.mDataByteSize) / MemoryLayout<Float>.size
                    let samples = raw.bindMemory(to: Float.self, capacity: sampleCount)
                    for i in 0..<sampleCount {
                        let boosted = samples[i] * gain
                        if boosted > knee {
                            samples[i] = knee + headroom * tanh((boosted - knee) / headroom)
                        } else if boosted < -knee {
                            samples[i] = -knee + headroom * tanh((boosted + knee) / headroom)
                        } else {
                            samples[i] = boosted
                        }
                    }
                }
            }
        )

        var tapRef: MTAudioProcessingTap?
        let err = MTAudioProcessingTapCreate(
            kCFAllocatorDefault,
            &callbacks,
            kMTAudioProcessingTapCreationFlag_PostEffects,
            &tapRef
        )
        guard err == noErr, let tap = tapRef else {
            return nil
        }

        let params = AVMutableAudioMixInputParameters(track: track)
        params.audioTapProcessor = tap
        let mix = AVMutableAudioMix()
        mix.inputParameters = [params]
        return mix
    }
}
