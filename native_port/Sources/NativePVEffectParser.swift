import Foundation

enum NativePVEffectRole {
    case floor
    case wall
    case ring
    case glyph
    case light
    case accent
}

struct NativePVEffectObjectState: Identifiable {
    let programID: String
    let name: String
    let role: NativePVEffectRole
    let x: Double
    let y: Double
    let depth: Double
    let scaleX: Double
    let scaleY: Double
    let rotationDegrees: Double
    let opacity: Double

    var id: String { "\(programID):\(name)" }
}

struct NativePVEffectProgram {
    let id: String
    let label: String
    let sectionCode: String
    let totalFrames: Double
    fileprivate let objects: [NativePVEffectObject]

    func sample(progress: Double) -> [NativePVEffectObjectState] {
        let frame = progress.clamped(to: 0...1) * max(totalFrames, 1)
        return objects
            .compactMap { object in
                let visibility = object.visibility.value(frame: frame, fallback: 1).clamped(to: 0...1)
                guard visibility > 0.02 else {
                    return nil
                }

                let rawX = object.transX.value(frame: frame, fallback: 0)
                let rawY = object.transY.value(frame: frame, fallback: 0)
                let rawZ = object.transZ.value(frame: frame, fallback: 0)
                let scaleX = object.scaleX.value(frame: frame, fallback: 1).clamped(to: 0.2...3.2)
                let scaleY = object.scaleY.value(frame: frame, fallback: 1).clamped(to: 0.2...3.2)
                let rotationDegrees = (object.rotZ.value(frame: frame, fallback: 0) * 18).clamped(to: -28...28)

                return NativePVEffectObjectState(
                    programID: id,
                    name: object.name,
                    role: object.role,
                    x: (0.5 + rawX * 0.28).clamped(to: 0.08...0.92),
                    y: (0.58 - rawY * 0.18).clamped(to: 0.08...0.94),
                    depth: (0.5 + rawZ * 0.08).clamped(to: 0...1),
                    scaleX: scaleX,
                    scaleY: scaleY,
                    rotationDegrees: rotationDegrees,
                    opacity: visibility
                )
            }
            .sorted { lhs, rhs in
                if abs(lhs.depth - rhs.depth) > 0.001 {
                    return lhs.depth < rhs.depth
                }
                return lhs.name.localizedStandardCompare(rhs.name) == .orderedAscending
            }
    }
}

private struct NativePVEffectObject {
    let name: String
    let role: NativePVEffectRole
    let transX: NativeA3DATrack
    let transY: NativeA3DATrack
    let transZ: NativeA3DATrack
    let scaleX: NativeA3DATrack
    let scaleY: NativeA3DATrack
    let rotZ: NativeA3DATrack
    let visibility: NativeA3DATrack
}

enum NativePVEffectParser {
    static func parsePrograms(urls: [URL]) -> [NativePVEffectProgram] {
        var deduplicatedPrograms: [String: NativePVEffectProgram] = [:]

        for program in urls.compactMap({ try? parse(url: $0) }) {
            let dedupeKey = "\(program.sectionCode)|\(program.label.uppercased())"
            guard let existing = deduplicatedPrograms[dedupeKey] else {
                deduplicatedPrograms[dedupeKey] = program
                continue
            }

            let existingScore = existing.objects.count * 10_000 + Int(existing.totalFrames.rounded())
            let incomingScore = program.objects.count * 10_000 + Int(program.totalFrames.rounded())
            if incomingScore > existingScore {
                deduplicatedPrograms[dedupeKey] = program
            }
        }

        return deduplicatedPrograms.values.sorted {
            let lhsCode = Int($0.sectionCode) ?? 0
            let rhsCode = Int($1.sectionCode) ?? 0
            if lhsCode == rhsCode {
                return $0.label.localizedStandardCompare($1.label) == .orderedAscending
            }
            return lhsCode < rhsCode
        }
    }

    static func parse(url: URL) throws -> NativePVEffectProgram {
        let source = String(decoding: try Data(contentsOf: url), as: UTF8.self)
        return parse(source: source, fallbackLabel: url.deletingPathExtension().lastPathComponent)
    }

    static func parse(source: String, fallbackLabel: String) -> NativePVEffectProgram {
        var builders: [Int: NativePVEffectObjectBuilder] = [:]
        var fileName = fallbackLabel
        var maxFrame = 1.0

        for rawLine in source.split(whereSeparator: \.isNewline) {
            let line = String(rawLine).trimmingCharacters(in: .whitespacesAndNewlines)
            guard !line.isEmpty else {
                continue
            }

            if line.hasPrefix("_.file_name=") {
                fileName = String(line.dropFirst("_.file_name=".count)).trimmingCharacters(in: .whitespaces)
                continue
            }

            guard let (objectIndex, rest) = objectLineComponents(from: line) else {
                continue
            }

            var builder = builders[objectIndex] ?? NativePVEffectObjectBuilder()
            if rest.hasPrefix("uid_name=") {
                builder.uidName = String(rest.dropFirst("uid_name=".count))
            } else if rest.hasPrefix("name=") {
                builder.name = String(rest.dropFirst("name=".count))
            } else {
                for slot in NativePVEffectTrackSlot.allCases {
                    let prefix = slot.path
                    if let scalar = parseScalar(line: rest, prefix: prefix, suffix: ".value") {
                        builder.setConstant(scalar, for: slot)
                    } else if let scalar = parseScalar(line: rest, prefix: prefix, suffix: ".max") {
                        maxFrame = max(maxFrame, scalar)
                    } else if let keyframe = parseKeyframe(line: rest, prefix: prefix) {
                        builder.append(keyframe, for: slot)
                        maxFrame = max(maxFrame, keyframe.frame)
                    }
                }
            }
            builders[objectIndex] = builder
        }

        let sectionCode = sectionCode(from: fileName) ?? sectionCode(from: fallbackLabel) ?? "00"
        let objects = builders
            .sorted { $0.key < $1.key }
            .compactMap { _, builder in builder.makeObject() }

        return NativePVEffectProgram(
            id: "pv-effect-\(sectionCode)-\(fileName)",
            label: fileName,
            sectionCode: sectionCode,
            totalFrames: maxFrame,
            objects: objects
        )
    }

    private static func objectLineComponents(from line: String) -> (Int, String)? {
        guard line.hasPrefix("object.") else {
            return nil
        }
        let suffix = line.dropFirst("object.".count)
        let digits = suffix.prefix { $0.isNumber }
        guard let objectIndex = Int(digits) else {
            return nil
        }
        let remainderIndex = suffix.index(suffix.startIndex, offsetBy: digits.count)
        guard remainderIndex < suffix.endIndex, suffix[remainderIndex] == "." else {
            return nil
        }
        let rest = suffix[suffix.index(after: remainderIndex)...]
        return (objectIndex, String(rest))
    }

    private static func sectionCode(from label: String) -> String? {
        let upper = label.uppercased()
        guard let range = upper.range(of: "STGPV626S") else {
            return nil
        }
        let suffix = upper[range.upperBound...]
        let digits = suffix.prefix(2)
        return digits.count == 2 ? String(digits) : nil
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
              let dataRange = line.range(of: ".data=") else {
            return nil
        }

        let payload = line[dataRange.upperBound...].trimmingCharacters(in: .whitespaces)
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

private enum NativePVEffectTrackSlot: CaseIterable {
    case transX
    case transY
    case transZ
    case scaleX
    case scaleY
    case rotZ
    case visibility

    var path: String {
        switch self {
        case .transX: "trans.x"
        case .transY: "trans.y"
        case .transZ: "trans.z"
        case .scaleX: "scale.x"
        case .scaleY: "scale.y"
        case .rotZ: "rot.z"
        case .visibility: "visibility"
        }
    }
}

private struct NativePVEffectObjectBuilder {
    var name: String?
    var uidName: String?
    var tracks = Dictionary(uniqueKeysWithValues: NativePVEffectTrackSlot.allCases.map { ($0, NativePVEffectTrackBuilder()) })

    mutating func setConstant(_ value: Double, for slot: NativePVEffectTrackSlot) {
        guard var track = tracks[slot] else {
            return
        }
        track.constantValue = value
        tracks[slot] = track
    }

    mutating func append(_ keyframe: NativeA3DAKeyframe, for slot: NativePVEffectTrackSlot) {
        guard var track = tracks[slot] else {
            return
        }
        track.keyframes.append(keyframe)
        tracks[slot] = track
    }

    func makeObject() -> NativePVEffectObject? {
        let resolvedName = uidName ?? name
        guard let resolvedName, !resolvedName.isEmpty else {
            return nil
        }
        let upperName = resolvedName.uppercased()
        if upperName == "NULL" || (upperName.contains("OBJ_NULL__") && !upperName.contains("OBJ_STGPV")) {
            return nil
        }

        return NativePVEffectObject(
            name: resolvedName,
            role: NativePVEffectObjectBuilder.role(for: resolvedName),
            transX: tracks[.transX]?.makeTrack() ?? NativeA3DATrack(),
            transY: tracks[.transY]?.makeTrack() ?? NativeA3DATrack(),
            transZ: tracks[.transZ]?.makeTrack() ?? NativeA3DATrack(),
            scaleX: tracks[.scaleX]?.makeTrack() ?? NativeA3DATrack(constantValue: 1),
            scaleY: tracks[.scaleY]?.makeTrack() ?? NativeA3DATrack(constantValue: 1),
            rotZ: tracks[.rotZ]?.makeTrack() ?? NativeA3DATrack(),
            visibility: tracks[.visibility]?.makeTrack() ?? NativeA3DATrack(constantValue: 1)
        )
    }

    private static func role(for rawName: String) -> NativePVEffectRole {
        let upper = rawName.uppercased()
        if upper.contains("YUKA") {
            return .floor
        }
        if upper.contains("KABE") || upper.contains("WALL") || upper.contains("BACK") || upper.contains("PPLANE") {
            return .wall
        }
        if upper.contains("CYLINDER") || upper.contains("DISC") || upper.contains("CIRCLE") || upper.contains("CHAIN") {
            return .ring
        }
        if upper.contains("GRID") || upper.contains("WAKU") || upper.contains("PANEL")
            || upper.contains("PLATE") || upper.contains("LINE") || upper.contains("SHIKAKU")
            || upper.contains("TENJYOU")
        {
            return .wall
        }
        if upper.contains("JI") || upper.contains("MOJI") || upper.contains("YAJIRUSHI")
            || upper.contains("LOVE") || upper.contains("BATU") || upper.contains("ITAI")
        {
            return .glyph
        }
        if upper.contains("LIGHT") || upper.contains("SPARK") || upper.contains("HEART")
            || upper.contains("HART") || upper.contains("HA_TO") || upper.contains("HANE")
            || upper.contains("PINK") || upper.contains("BLUE")
        {
            return .light
        }
        return .accent
    }
}

private struct NativePVEffectTrackBuilder {
    var constantValue: Double?
    var keyframes: [NativeA3DAKeyframe] = []

    func makeTrack() -> NativeA3DATrack {
        NativeA3DATrack(constantValue: constantValue, keyframes: keyframes)
    }
}

private extension Double {
    func clamped(to range: ClosedRange<Double>) -> Double {
        min(max(self, range.lowerBound), range.upperBound)
    }
}
