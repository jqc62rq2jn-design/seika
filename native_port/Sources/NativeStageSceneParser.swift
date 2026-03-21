import Foundation

struct NativeStageEffectSample {
    let chou: Double
    let bush: Double
    let cloud: Double
    let kage: Double

    static let neutral = NativeStageEffectSample(chou: 0, bush: 0, cloud: 0, kage: 0)
}

struct NativeStageSceneLayerState: Identifiable {
    let textureIndex: Int
    let textureURL: URL
    let weight: Double

    var id: String { "stage-layer-\(textureIndex)" }
}

struct NativeStageSceneSample {
    let currentSectionCode: String
    let nextSectionCode: String?
    let transitionProgress: Double
    let layers: [NativeStageSceneLayerState]
    let effect: NativeStageEffectSample
}

struct NativeStageSceneCatalog {
    let sections: [NativeStageSceneSection]
    let textureURLsByIndex: [Int: URL]
    let effectSequence: NativeStageEffectSequence?

    static func make(assets: NativeSongRuntimeAssets) -> NativeStageSceneCatalog? {
        NativeStageSceneParser.parseCatalog(assets: assets)
    }

    func sample(progress: Double) -> NativeStageSceneSample {
        guard !sections.isEmpty else {
            let fallbackLayers = textureURLsByIndex.keys
                .sorted()
                .compactMap { textureIndex -> NativeStageSceneLayerState? in
                    guard let textureURL = textureURLsByIndex[textureIndex] else {
                        return nil
                    }
                    return NativeStageSceneLayerState(textureIndex: textureIndex, textureURL: textureURL, weight: 1)
                }

            return NativeStageSceneSample(
                currentSectionCode: "00",
                nextSectionCode: nil,
                transitionProgress: 0,
                layers: fallbackLayers,
                effect: effectSequence?.sample(progress: progress) ?? .neutral
            )
        }

        let clampedProgress = progress.clamped(to: 0...1)
        let currentIndex: Int
        let nextIndex: Int
        let transitionProgress: Double

        if sections.count == 1 {
            currentIndex = 0
            nextIndex = 0
            transitionProgress = 0
        } else {
            let scaled = clampedProgress * Double(sections.count - 1)
            currentIndex = min(Int(scaled.rounded(.down)), sections.count - 1)
            nextIndex = min(currentIndex + 1, sections.count - 1)
            transitionProgress = nextIndex == currentIndex ? 0 : scaled - Double(currentIndex)
        }

        var weights: [Int: Double] = [:]
        for textureIndex in sections[currentIndex].textureIndices {
            weights[textureIndex, default: 0] += 1.0 - transitionProgress
        }
        if nextIndex != currentIndex {
            for textureIndex in sections[nextIndex].textureIndices {
                weights[textureIndex, default: 0] += transitionProgress
            }
        }

        let layers = weights
            .compactMap { textureIndex, weight -> NativeStageSceneLayerState? in
                guard weight > 0.01, let textureURL = textureURLsByIndex[textureIndex] else {
                    return nil
                }
                return NativeStageSceneLayerState(textureIndex: textureIndex, textureURL: textureURL, weight: weight)
            }
            .sorted { lhs, rhs in
                if abs(lhs.weight - rhs.weight) > 0.001 {
                    return lhs.weight > rhs.weight
                }
                let lhsPriority = NativeStageSceneParser.texturePriority(lhs.textureIndex)
                let rhsPriority = NativeStageSceneParser.texturePriority(rhs.textureIndex)
                if lhsPriority == rhsPriority {
                    return lhs.textureIndex < rhs.textureIndex
                }
                return lhsPriority < rhsPriority
            }

        return NativeStageSceneSample(
            currentSectionCode: sections[currentIndex].code,
            nextSectionCode: nextIndex == currentIndex ? nil : sections[nextIndex].code,
            transitionProgress: transitionProgress,
            layers: layers,
            effect: effectSequence?.sample(progress: clampedProgress) ?? .neutral
        )
    }
}

struct NativeStageSceneSection {
    let code: String
    let textureIndices: [Int]
}

struct NativeStageEffectSequence {
    let totalFrames: Double
    let tracks: [String: NativeA3DATrack]

    func sample(progress: Double) -> NativeStageEffectSample {
        let frame = progress.clamped(to: 0...1) * max(totalFrames, 1)
        return NativeStageEffectSample(
            chou: tracks["CHOU"]?.normalized(frame: frame, fallback: 0) ?? 0,
            bush: tracks["BUSH"]?.normalized(frame: frame, fallback: 0) ?? 0,
            cloud: tracks["CLOUD"]?.normalized(frame: frame, fallback: 0) ?? 0,
            kage: tracks["KAGE"]?.normalized(frame: frame, fallback: 0) ?? 0
        )
    }
}

enum NativeStageSceneParser {
    static let preferredTextureIndices = [54, 48, 52, 57, 16, 30, 3]

    static func parseCatalog(assets: NativeSongRuntimeAssets) -> NativeStageSceneCatalog? {
        var textureURLsByIndex: [Int: URL] = [:]
        for url in assets.stageSceneTextureURLs {
            if let index = textureIndex(from: url) {
                textureURLsByIndex[index] = url
            }
        }

        let availablePreferredIndices = preferredTextureIndices.filter { textureURLsByIndex[$0] != nil }
        guard !textureURLsByIndex.isEmpty else {
            return nil
        }

        let baseObjectIDs = parseBaseObjectIDs(url: assets.stageObjectURL)
        let baseObjectIDSet = Set(baseObjectIDs)

        let sections = assets.stageSectionObjectURLs
            .compactMap { url -> NativeStageSceneSection? in
                guard let code = sectionCode(from: url) else {
                    return nil
                }
                let activeObjectIDs = parseSectionObjectIDs(url: url, baseObjectIDSet: baseObjectIDSet)
                let textureIndices = availablePreferredIndices.filter { textureIndex in
                    guard let objectID = baseObjectIDs[safe: textureIndex] else {
                        return false
                    }
                    return activeObjectIDs.contains(objectID)
                }
                guard !textureIndices.isEmpty else {
                    return nil
                }
                return NativeStageSceneSection(code: code, textureIndices: textureIndices)
            }
            .sorted {
                let lhsCode = Int($0.code) ?? 0
                let rhsCode = Int($1.code) ?? 0
                if lhsCode == rhsCode {
                    return $0.code < $1.code
                }
                return lhsCode < rhsCode
            }

        let resolvedSections: [NativeStageSceneSection]
        if sections.isEmpty {
            resolvedSections = [
                NativeStageSceneSection(
                    code: "00",
                    textureIndices: availablePreferredIndices.isEmpty ? Array(textureURLsByIndex.keys.sorted().prefix(3)) : availablePreferredIndices
                ),
            ]
        } else {
            resolvedSections = sections
        }

        return NativeStageSceneCatalog(
            sections: resolvedSections,
            textureURLsByIndex: textureURLsByIndex,
            effectSequence: parseStageEffectSequence(url: assets.stageEffectURL)
        )
    }

    static func texturePriority(_ textureIndex: Int) -> Int {
        preferredTextureIndices.firstIndex(of: textureIndex) ?? (preferredTextureIndices.count + textureIndex)
    }

    private static func parseBaseObjectIDs(url: URL?) -> [Int] {
        guard let url else {
            return []
        }
        let ints = readInt32s(url: url)
        guard ints.count > 17 else {
            return []
        }

        let declaredCount = max(0, ints[safe: 8] ?? 0)
        if declaredCount > 0, ints.count >= 16 + declaredCount {
            return Array(ints[16..<(16 + declaredCount)]).filter { $0 > 0 }
        }
        return ints.filter { $0 > 0 }
    }

    private static func parseSectionObjectIDs(url: URL, baseObjectIDSet: Set<Int>) -> Set<Int> {
        guard !baseObjectIDSet.isEmpty else {
            return []
        }

        let ints = readInt32s(url: url)
        var frequency: [Int: Int] = [:]
        for value in ints where baseObjectIDSet.contains(value) {
            frequency[value, default: 0] += 1
        }

        let minimumFrequency = ints.count > 512 ? 2 : 1
        return Set(frequency.compactMap { key, count in
            count >= minimumFrequency ? key : nil
        })
    }

    private static func parseStageEffectSequence(url: URL?) -> NativeStageEffectSequence? {
        guard let url, let source = try? String(contentsOf: url, encoding: .utf8) else {
            return nil
        }

        var curveNames: [Int: String] = [:]
        var playControlSize = 0.0
        for rawLine in source.split(whereSeparator: \.isNewline) {
            let line = String(rawLine).trimmingCharacters(in: .whitespacesAndNewlines)
            if line.hasPrefix("curve."), line.contains(".name="),
               let curveIndex = curveIndex(from: line) {
                curveNames[curveIndex] = String(line.split(separator: "=", maxSplits: 1)[1]).uppercased()
            } else if line.hasPrefix("play_control.size=") {
                playControlSize = Double(line.dropFirst("play_control.size=".count)) ?? 0
            }
        }

        guard !curveNames.isEmpty else {
            return nil
        }

        var tracks: [String: NativeA3DATrack] = [:]
        var maxFrame = max(playControlSize, 1)
        let lines = source.split(whereSeparator: \.isNewline).map(String.init)

        for (index, name) in curveNames {
            let prefix = "curve.\(index).cv"
            var builder = NativeStageTrackBuilder()
            var trackMax = 1.0

            for rawLine in lines {
                let line = rawLine.trimmingCharacters(in: .whitespacesAndNewlines)
                if let scalar = parseScalar(line: line, prefix: prefix, suffix: ".value") {
                    builder.constantValue = scalar
                } else if let scalar = parseScalar(line: line, prefix: prefix, suffix: ".max") {
                    trackMax = max(trackMax, scalar)
                } else if let keyframe = parseKeyframe(line: line, prefix: prefix) {
                    builder.keyframes.append(keyframe)
                    trackMax = max(trackMax, keyframe.frame)
                }
            }

            tracks[name] = builder.makeTrack()
            maxFrame = max(maxFrame, trackMax)
        }

        return NativeStageEffectSequence(totalFrames: maxFrame, tracks: tracks)
    }

    private static func readInt32s(url: URL) -> [Int] {
        guard let data = try? Data(contentsOf: url), data.count >= 4 else {
            return []
        }
        let count = data.count / MemoryLayout<Int32>.size
        return data.withUnsafeBytes { rawBuffer in
            let buffer = rawBuffer.bindMemory(to: Int32.self)
            return Array(buffer.prefix(count)).map { Int(Int32(littleEndian: $0)) }
        }
    }

    private static func sectionCode(from url: URL) -> String? {
        suffixValue(in: url, marker: "_stage_section_", digits: 2)
    }

    private static func textureIndex(from url: URL) -> Int? {
        guard let value = suffixValue(in: url, marker: "_stage_tex_", digits: 2) else {
            return nil
        }
        return Int(value)
    }

    private static func curveIndex(from line: String) -> Int? {
        guard line.hasPrefix("curve."),
              let dotRange = line.range(of: "."),
              let nameRange = line.range(of: ".name=") else {
            return nil
        }
        let value = line[dotRange.upperBound..<nameRange.lowerBound]
        return Int(value)
    }

    private static func suffixValue(in url: URL, marker: String, digits: Int) -> String? {
        let stem = url.deletingPathExtension().lastPathComponent.lowercased()
        guard let range = stem.range(of: marker) else {
            return nil
        }
        let suffix = stem[range.upperBound...]
        guard suffix.count >= digits else {
            return nil
        }
        return String(suffix.prefix(digits))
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
        guard line.hasPrefix(token), line.contains(".data="),
              let valueRange = line.range(of: ".data=") else {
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

private struct NativeStageTrackBuilder {
    var constantValue: Double?
    var keyframes: [NativeA3DAKeyframe] = []

    func makeTrack() -> NativeA3DATrack {
        NativeA3DATrack(constantValue: constantValue, keyframes: keyframes)
    }
}

private extension Array {
    subscript(safe index: Int) -> Element? {
        guard indices.contains(index) else {
            return nil
        }
        return self[index]
    }
}

private extension Double {
    func clamped(to range: ClosedRange<Double>) -> Double {
        min(max(self, range.lowerBound), range.upperBound)
    }
}
