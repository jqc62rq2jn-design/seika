import Foundation
import SwiftUI

struct NativeStageCameraSample {
    let panX: Double
    let panY: Double
    let zoom: Double
    let focusX: Double
    let focusY: Double
    let flare: Double
}

struct NativeStageCameraState {
    let sample: NativeStageCameraSample
    let cutIndex: Int
    let partNumber: Int?
    let cutLabel: String
    let cutProgress: Double
    let cutWeight: Double

    static let neutral = NativeStageCameraState(
        sample: .neutral,
        cutIndex: 0,
        partNumber: nil,
        cutLabel: "BASE",
        cutProgress: 0,
        cutWeight: 0
    )
}

struct NativeStageCameraCut {
    let label: String
    let partNumber: Int?
    let rig: NativeStageCameraRig
    let startFrame: Double
    let durationFrames: Double
}

struct NativeStageCameraSequence {
    let baseRig: NativeStageCameraRig?
    let cuts: [NativeStageCameraCut]
    let totalFrames: Double

    func sample(progress: Double) -> NativeStageCameraState {
        let clampedProgress = progress.clamped(to: 0...1)
        let fallbackSample = baseRig?.sample(progress: clampedProgress) ?? .neutral
        guard !cuts.isEmpty else {
            return NativeStageCameraState(
                sample: fallbackSample,
                cutIndex: 0,
                partNumber: nil,
                cutLabel: "BASE",
                cutProgress: clampedProgress,
                cutWeight: 0
            )
        }

        let targetFrame = clampedProgress * max(totalFrames, 1)
        let cut = cuts.first(where: { targetFrame < $0.startFrame + $0.durationFrames }) ?? cuts[cuts.count - 1]
        let localFrame = max(0, targetFrame - cut.startFrame)
        let localProgress = (localFrame / max(cut.durationFrames, 1)).clamped(to: 0...1)
        let cutCenterWeight = 1.0 - abs(localProgress - 0.5) * 2.0
        let cutWeight = baseRig == nil ? 1.0 : (0.84 + cutCenterWeight * 0.14)
        let cutSample = cut.rig.sample(progress: localProgress)
        let mixedSample = fallbackSample.mixed(with: cutSample, weight: cutWeight)
        let cutIndex = cuts.firstIndex(where: { $0.startFrame == cut.startFrame && $0.label == cut.label }) ?? 0

        return NativeStageCameraState(
            sample: mixedSample,
            cutIndex: cutIndex,
            partNumber: cut.partNumber,
            cutLabel: cut.label,
            cutProgress: localProgress,
            cutWeight: cutWeight
        )
    }
}

struct NativeStageCameraRig {
    let maxFrame: Double
    let viewPointX: NativeA3DATrack
    let viewPointY: NativeA3DATrack
    let viewPointZ: NativeA3DATrack
    let interestX: NativeA3DATrack
    let interestY: NativeA3DATrack
    let fov: NativeA3DATrack

    func sample(progress: Double) -> NativeStageCameraSample {
        let clampedProgress = progress.clamped(to: 0...1)
        let frame = clampedProgress * max(maxFrame, 1)

        let pointX = viewPointX.normalized(frame: frame, fallback: 0.5)
        let pointY = viewPointY.normalized(frame: frame, fallback: 0.5)
        let pointZ = viewPointZ.normalized(frame: frame, fallback: 0.5)
        let focusX = interestX.normalized(frame: frame, fallback: pointX)
        let focusY = interestY.normalized(frame: frame, fallback: pointY)
        let fovValue = fov.normalized(frame: frame, fallback: 0.5)

        let panX = ((pointX - 0.5) * 0.58) + ((focusX - 0.5) * 0.24)
        let panY = ((pointY - 0.5) * -0.52) + ((focusY - 0.5) * -0.16)
        let zoom = (1.02 + (0.5 - fovValue) * 0.3 + (pointZ - 0.5) * 0.18).clamped(to: 0.92...1.32)
        let flare = ((1.0 - fovValue) * 0.7 + pointZ * 0.3).clamped(to: 0...1)

        return NativeStageCameraSample(
            panX: panX,
            panY: panY,
            zoom: zoom,
            focusX: (focusX - 0.5) * 2.0,
            focusY: (focusY - 0.5) * 2.0,
            flare: flare
        )
    }
}

final class NativeStageCameraRigLoader: ObservableObject {
    @Published var sequence: NativeStageCameraSequence?

    init(baseURL: URL?, partURLs: [URL]) {
        sequence = NativeA3DAParser.parseCameraSequence(baseURL: baseURL, partURLs: partURLs)
    }
}

struct NativeA3DAKeyframe {
    let frame: Double
    let value: Double
}

struct NativeA3DATrack {
    let constantValue: Double?
    let keyframes: [NativeA3DAKeyframe]

    init(constantValue: Double? = nil, keyframes: [NativeA3DAKeyframe] = []) {
        self.constantValue = constantValue
        self.keyframes = keyframes.sorted { $0.frame < $1.frame }
    }

    func value(frame: Double, fallback: Double) -> Double {
        if let constantValue, keyframes.isEmpty {
            return constantValue
        }
        guard let first = keyframes.first else {
            return constantValue ?? fallback
        }
        if frame <= first.frame {
            return first.value
        }
        guard let last = keyframes.last else {
            return first.value
        }
        if frame >= last.frame {
            return last.value
        }

        for index in 0..<(keyframes.count - 1) {
            let start = keyframes[index]
            let end = keyframes[index + 1]
            guard frame >= start.frame, frame <= end.frame else {
                continue
            }
            let span = max(end.frame - start.frame, 0.0001)
            let t = (frame - start.frame) / span
            return start.value + (end.value - start.value) * t
        }

        return last.value
    }

    func normalized(frame: Double, fallback: Double) -> Double {
        let raw = value(frame: frame, fallback: fallback)
        guard let bounds = bounds else {
            return fallback
        }
        let span = bounds.upperBound - bounds.lowerBound
        guard span > 0.0001 else {
            return 0.5
        }
        return ((raw - bounds.lowerBound) / span).clamped(to: 0...1)
    }

    private var bounds: ClosedRange<Double>? {
        let values = keyframes.map(\.value)
        guard let minValue = values.min() ?? constantValue,
              let maxValue = values.max() ?? constantValue else {
            return nil
        }
        return minValue...maxValue
    }
}

enum NativeA3DAParser {
    private static let prefixes: [TrackSlot: String] = [
        .viewPointX: "camera_root.0.view_point.trans.x",
        .viewPointY: "camera_root.0.view_point.trans.y",
        .viewPointZ: "camera_root.0.view_point.trans.z",
        .interestX: "camera_root.0.interest.trans.x",
        .interestY: "camera_root.0.interest.trans.y",
        .fov: "camera_root.0.view_point.fov",
    ]

    static func parseCamera(url: URL) throws -> NativeStageCameraRig {
        let source = try String(contentsOf: url, encoding: .utf8)
        return parseCamera(source: source)
    }

    static func parseCameraSequence(baseURL: URL?, partURLs: [URL]) -> NativeStageCameraSequence {
        let baseRig = baseURL.flatMap { try? parseCamera(url: $0) }
        var cuts: [NativeStageCameraCut] = []
        var cursor = 0.0

        for partURL in partURLs.sorted(by: comparePartURLs) {
            guard let rig = try? parseCamera(url: partURL), rig.maxFrame > 0 else {
                continue
            }

            let durationFrames = max(rig.maxFrame, 1)
            let stem = partURL.deletingPathExtension().lastPathComponent
            cuts.append(
                NativeStageCameraCut(
                    label: stem.uppercased(),
                    partNumber: partNumber(from: stem),
                    rig: rig,
                    startFrame: cursor,
                    durationFrames: durationFrames
                )
            )
            cursor += durationFrames
        }

        return NativeStageCameraSequence(
            baseRig: baseRig,
            cuts: cuts,
            totalFrames: max(cursor, baseRig?.maxFrame ?? 1)
        )
    }

    static func parseCamera(source: String) -> NativeStageCameraRig {
        var builders = Dictionary(uniqueKeysWithValues: TrackSlot.allCases.map { ($0, TrackBuilder()) })
        var maxFrame = 1.0

        for rawLine in source.split(whereSeparator: \.isNewline) {
            let line = String(rawLine).trimmingCharacters(in: .whitespacesAndNewlines)
            guard !line.isEmpty else {
                continue
            }

            for (slot, prefix) in prefixes {
                guard var builder = builders[slot] else {
                    continue
                }
                if let scalar = parseScalar(line: line, prefix: prefix, suffix: ".value") {
                    builder.constantValue = scalar
                    builders[slot] = builder
                } else if let scalar = parseScalar(line: line, prefix: prefix, suffix: ".max") {
                    maxFrame = max(maxFrame, scalar)
                } else if let keyframe = parseKeyframe(line: line, prefix: prefix) {
                    builder.keyframes.append(keyframe)
                    builders[slot] = builder
                    maxFrame = max(maxFrame, keyframe.frame)
                }
            }
        }

        return NativeStageCameraRig(
            maxFrame: maxFrame,
            viewPointX: builders[.viewPointX]?.makeTrack() ?? NativeA3DATrack(),
            viewPointY: builders[.viewPointY]?.makeTrack() ?? NativeA3DATrack(),
            viewPointZ: builders[.viewPointZ]?.makeTrack() ?? NativeA3DATrack(),
            interestX: builders[.interestX]?.makeTrack() ?? NativeA3DATrack(),
            interestY: builders[.interestY]?.makeTrack() ?? NativeA3DATrack(),
            fov: builders[.fov]?.makeTrack() ?? NativeA3DATrack(constantValue: 0.6)
        )
    }

    private static func comparePartURLs(_ lhs: URL, _ rhs: URL) -> Bool {
        let lhsStem = lhs.deletingPathExtension().lastPathComponent
        let rhsStem = rhs.deletingPathExtension().lastPathComponent
        let lhsPart = partNumber(from: lhsStem) ?? 0
        let rhsPart = partNumber(from: rhsStem) ?? 0
        if lhsPart == rhsPart {
            return lhsStem.localizedStandardCompare(rhsStem) == .orderedAscending
        }
        return lhsPart < rhsPart
    }

    private static func partNumber(from stem: String) -> Int? {
        let digitRuns = stem.split(whereSeparator: { !$0.isNumber })
        guard let lastRun = digitRuns.last else {
            return nil
        }
        return Int(lastRun)
    }

    private static func parseScalar(line: String, prefix: String, suffix: String) -> Double? {
        let token = prefix + suffix + "="
        guard line.hasPrefix(token) else {
            return nil
        }
        return Double(line.dropFirst(token.count))
    }

    private static func parseKeyframe(line: String, prefix: String) -> NativeA3DAKeyframe? {
        let token = prefix + ".key."
        guard line.hasPrefix(token), line.contains(".data=") else {
            return nil
        }
        guard let valueRange = line.range(of: ".data=") else {
            return nil
        }

        let payload = line[valueRange.upperBound...].trimmingCharacters(in: .whitespaces)
        guard payload.first == "(", payload.last == ")" else {
            return nil
        }

        let body = payload.dropFirst().dropLast()
        let components = body.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
        guard components.count >= 2,
              let frame = Double(components[0]),
              let value = Double(components[1]) else {
            return nil
        }
        return NativeA3DAKeyframe(frame: frame, value: value)
    }
}

private enum TrackSlot: CaseIterable {
    case viewPointX
    case viewPointY
    case viewPointZ
    case interestX
    case interestY
    case fov
}

private struct TrackBuilder {
    var constantValue: Double?
    var keyframes: [NativeA3DAKeyframe] = []

    func makeTrack() -> NativeA3DATrack {
        NativeA3DATrack(constantValue: constantValue, keyframes: keyframes)
    }
}

private extension NativeStageCameraSample {
    static let neutral = NativeStageCameraSample(panX: 0, panY: 0, zoom: 1.0, focusX: 0, focusY: 0, flare: 0)

    func mixed(with other: NativeStageCameraSample, weight: Double) -> NativeStageCameraSample {
        let clampedWeight = weight.clamped(to: 0...1)
        let inverse = 1.0 - clampedWeight
        return NativeStageCameraSample(
            panX: panX * inverse + other.panX * clampedWeight,
            panY: panY * inverse + other.panY * clampedWeight,
            zoom: zoom * inverse + other.zoom * clampedWeight,
            focusX: focusX * inverse + other.focusX * clampedWeight,
            focusY: focusY * inverse + other.focusY * clampedWeight,
            flare: flare * inverse + other.flare * clampedWeight
        )
    }
}

private extension Double {
    func clamped(to range: ClosedRange<Double>) -> Double {
        min(max(self, range.lowerBound), range.upperBound)
    }
}
