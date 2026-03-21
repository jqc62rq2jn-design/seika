import Foundation

struct RuntimeChartSelection {
    let timeline: ChartTimeline
    let overrideURL: URL?
}

enum RuntimeTimelineResolver {
    static func resolve(song: SongSummary, difficulty: ChartDifficultySummary?) -> RuntimeChartSelection {
        let overrides = NativeAssetOverrideSupport.songAssets(songID: song.songID)
        if let overrideURL = overrides.chartURL(for: difficulty?.key) {
            do {
                let timeline = try NativeDSCParser.parseTimeline(
                    url: overrideURL,
                    songID: song.songID,
                    difficultyKey: difficulty?.key ?? "normal",
                    difficultyLabel: difficulty?.label ?? "Normal"
                )
                return RuntimeChartSelection(timeline: timeline, overrideURL: overrideURL)
            } catch {
                if song.songID == "626" {
                    return RuntimeChartSelection(
                        timeline: ChartTimeline.nativeUnavailable(
                            for: song,
                            difficulty: difficulty,
                            reason: "Weekender Girl DSC decode failed: \(error.localizedDescription)"
                        ),
                        overrideURL: overrideURL
                    )
                }
            }
        }
        if song.songID == "626" {
            return RuntimeChartSelection(
                timeline: ChartTimeline.nativeUnavailable(
                    for: song,
                    difficulty: difficulty,
                    reason: "Weekender Girl DSC override not present in assets"
                ),
                overrideURL: nil
            )
        }
        return RuntimeChartSelection(
            timeline: ChartTimeline.placeholder(for: song, difficulty: difficulty),
            overrideURL: nil
        )
    }
}

enum NativeDSCParser {
    private static let opcodeParamCounts: [Int: Int] = [
        0x00: 0,
        0x01: 1,
        0x02: 4,
        0x03: 2,
        0x04: 2,
        0x05: 2,
        0x06: 7,
        0x07: 4,
        0x08: 2,
        0x09: 6,
        0x0A: 2,
        0x0B: 1,
        0x0C: 6,
        0x0D: 2,
        0x0E: 1,
        0x0F: 1,
        0x10: 3,
        0x11: 2,
        0x12: 3,
        0x13: 5,
        0x14: 5,
        0x15: 4,
        0x16: 4,
        0x17: 5,
        0x18: 2,
        0x19: 0,
        0x1A: 2,
        0x1B: 4,
        0x1C: 2,
        0x1D: 2,
        0x1E: 1,
        0x1F: 21,
        0x20: 0,
        0x21: 3,
        0x22: 2,
        0x23: 5,
        0x24: 1,
        0x25: 1,
        0x26: 7,
        0x27: 1,
        0x28: 1,
        0x29: 2,
        0x2A: 1,
        0x2B: 2,
        0x2C: 1,
        0x2D: 2,
        0x2E: 3,
        0x2F: 3,
        0x30: 1,
        0x31: 2,
        0x32: 2,
        0x33: 3,
        0x34: 6,
        0x35: 6,
        0x36: 1,
        0x37: 1,
        0x38: 2,
        0x39: 3,
        0x3A: 1,
        0x3B: 2,
        0x3C: 2,
        0x3D: 4,
        0x3E: 4,
        0x3F: 1,
        0x40: 2,
        0x41: 1,
        0x42: 2,
        0x43: 1,
        0x44: 1,
        0x45: 3,
        0x46: 3,
        0x47: 3,
        0x48: 2,
        0x49: 1,
        0x4A: 9,
        0x4B: 3,
        0x4C: 2,
        0x4D: 4,
        0x4E: 2,
        0x4F: 3,
        0x50: 2,
        0x51: 24,
        0x52: 1,
        0x53: 2,
        0x54: 1,
        0x55: 3,
        0x56: 1,
        0x57: 3,
        0x58: 4,
        0x59: 1,
        0x5A: 2,
        0x5B: 6,
        0x5C: 3,
        0x5D: 2,
        0x5E: 3,
        0x5F: 3,
        0x60: 4,
        0x61: 1,
        0x62: 1,
        0x63: 3,
        0x64: 3,
        0x65: 4,
        0x66: 2,
        0x67: 3,
        0x68: 3,
        0x69: 8,
        0x6A: 2,
    ]

    static func parseTimeline(url: URL, songID: String, difficultyKey: String, difficultyLabel: String) throws -> ChartTimeline {
        let data = try Data(contentsOf: url)
        guard data.count >= 8 else {
            throw NativeDSCParserError.invalidPayload("payload too short")
        }

        var notes: [ChartNote] = []
        var cursor = 4
        var noteID = 0
        var commandCount = 0
        var currentTime: TimeInterval = 0
        var flyingTime: TimeInterval = 1.2
        var musicPlayTime: TimeInterval?
        var explicitEndTime: TimeInterval?

        while cursor + 4 <= data.count {
            let opcode = Int(data.s32LE(at: cursor))
            cursor += 4

            guard let paramCount = opcodeParamCounts[opcode] else {
                if commandCount == 0 {
                    throw NativeDSCParserError.invalidPayload("unknown opcode 0x\(String(opcode, radix: 16, uppercase: true)) at start")
                }
                break
            }

            let parameterByteCount = paramCount * 4
            guard cursor + parameterByteCount <= data.count else {
                break
            }

            let params = (0..<paramCount).map { index in
                Int(data.s32LE(at: cursor + index * 4))
            }
            cursor += parameterByteCount
            commandCount += 1

            switch opcode {
            case 0x00:
                explicitEndTime = max(explicitEndTime ?? 0, currentTime)
                cursor = data.count
            case 0x01:
                currentTime = max(0, TimeInterval(params[0]) / 1_000_000.0)
            case 0x06, 0x23:
                if let note = makeNote(
                    params: params,
                    noteID: noteID,
                    currentTime: currentTime,
                    flyingTime: flyingTime
                ) {
                    notes.append(note)
                    noteID += 1
                }
            case 0x19:
                musicPlayTime = currentTime
            case 0x20, 0x53:
                explicitEndTime = max(explicitEndTime ?? 0, currentTime)
            case 0x3A:
                if let rawFlyingTime = params.first, rawFlyingTime > 0 {
                    flyingTime = TimeInterval(rawFlyingTime) / 1_000_000.0
                }
            default:
                break
            }
        }

        guard notes.count >= 8 else {
            throw NativeDSCParserError.invalidPayload("decoded override did not yield enough TARGET commands")
        }

        let songStart = musicPlayTime ?? max(0, (notes.first?.timestamp ?? 0) - max(flyingTime, 0.8))
        let bpm = songID == "626" ? 132.0 : estimateBPM(from: notes)
        let normalizedNotes = notes.enumerated().map { index, note in
            let timestamp = max(0, note.timestamp - songStart)
            return ChartNote(
                id: index,
                lane: note.lane,
                beat: timestamp * bpm / 60.0,
                timestamp: timestamp,
                accent: note.accent,
                style: note.style
            )
        }

        let duration = max(
            (explicitEndTime.map { max(0, $0 - songStart) } ?? 0),
            (normalizedNotes.last?.timestamp ?? 0) + 2.8
        )
        let markers = songID == "626"
            ? weekenderMarkers(duration: duration, notes: normalizedNotes)
            : defaultMarkers(duration: duration)
        let headerMagic = data.prefix(4).map { String(format: "%02X", $0) }.joined(separator: " ")
        let sourceDescription = "Decoded DSC override \(url.lastPathComponent) [magic \(headerMagic) / commands \(commandCount) / notes \(normalizedNotes.count)]"

        return ChartTimeline(
            songID: songID,
            difficultyKey: difficultyKey,
            difficultyLabel: difficultyLabel,
            bpm: bpm,
            duration: duration,
            notes: normalizedNotes,
            markers: markers,
            sourceDescription: sourceDescription
        )
    }

    private static func makeNote(
        params: [Int],
        noteID: Int,
        currentTime: TimeInterval,
        flyingTime: TimeInterval
    ) -> ChartNote? {
        guard let rawButton = params.first else {
            return nil
        }
        guard let lane = lane(for: rawButton) else {
            return nil
        }

        let style: ChartNoteStyle = rawButton >= 4 ? .hold : .tap
        let accent = style == .hold || noteID.isMultiple(of: 7)
        let timestamp = currentTime + max(flyingTime, 0.45)

        return ChartNote(
            id: noteID,
            lane: lane,
            beat: 0,
            timestamp: timestamp,
            accent: accent,
            style: style
        )
    }

    private static func lane(for rawButton: Int) -> Int? {
        switch rawButton {
        case 0, 4:
            return 1
        case 1, 5:
            return 3
        case 2, 6:
            return 2
        case 3, 7:
            return 0
        default:
            return nil
        }
    }

    private static func estimateBPM(from notes: [ChartNote]) -> Double {
        let gaps = zip(notes, notes.dropFirst()).map { max(0.001, $1.timestamp - $0.timestamp) }
        guard let medianGap = gaps.sorted().dropFirst(max(0, gaps.count / 4)).first else {
            return 132.0
        }

        let candidate = 60.0 / medianGap
        switch candidate {
        case ..<90:
            return min(220, candidate * 2.0)
        case 90...220:
            return candidate
        default:
            return max(110, candidate / 2.0)
        }
    }

    private static func defaultMarkers(duration: TimeInterval) -> [ChartMarker] {
        let introEnd = duration * 0.16
        let verseEnd = duration * 0.44
        let chorusStart = duration * 0.56
        let bridgeStart = duration * 0.76
        let chanceStart = duration * 0.68
        let chanceEnd = duration * 0.88
        return [
            ChartMarker(kind: .intro, startTime: 0, endTime: introEnd),
            ChartMarker(kind: .verse, startTime: introEnd, endTime: verseEnd),
            ChartMarker(kind: .chorus, startTime: chorusStart, endTime: bridgeStart),
            ChartMarker(kind: .bridge, startTime: bridgeStart, endTime: duration),
            ChartMarker(kind: .chanceTime, startTime: chanceStart, endTime: chanceEnd),
        ]
    }

    private static func weekenderMarkers(duration: TimeInterval, notes: [ChartNote]) -> [ChartMarker] {
        guard let first = notes.first, let last = notes.last else {
            return defaultMarkers(duration: duration)
        }

        let introEnd = first.timestamp + (duration * 0.08)
        let verseEnd = duration * 0.36
        let preChorusEnd = duration * 0.48
        let chorusEnd = duration * 0.68
        let bridgeEnd = duration * 0.82
        let chanceStart = max(duration * 0.54, notes[max(0, min(notes.count - 1, notes.count * 2 / 3))].timestamp - 0.4)
        let chanceEnd = min(duration - 0.8, last.timestamp)

        return [
            ChartMarker(kind: .intro, label: "RUNWAY INTRO", startTime: 0, endTime: introEnd),
            ChartMarker(kind: .verse, label: "VERSE A", startTime: introEnd, endTime: verseEnd),
            ChartMarker(kind: .preChorus, label: "LIFT", startTime: verseEnd, endTime: preChorusEnd),
            ChartMarker(kind: .chorus, label: "WEEKENDER CHORUS", startTime: preChorusEnd, endTime: chorusEnd),
            ChartMarker(kind: .bridge, label: "NEON BRIDGE", startTime: chorusEnd, endTime: bridgeEnd),
            ChartMarker(kind: .outro, label: "FINAL OUTRO", startTime: bridgeEnd, endTime: duration),
            ChartMarker(kind: .chanceTime, label: "CHANCE TIME", startTime: chanceStart, endTime: chanceEnd),
        ]
    }
}

private enum NativeDSCParserError: LocalizedError {
    case invalidPayload(String)

    var errorDescription: String? {
        switch self {
        case .invalidPayload(let detail):
            return "DSC parse failed: \(detail)"
        }
    }
}

private extension Data {
    func s32LE(at offset: Int) -> Int32 {
        guard offset >= 0, offset + 4 <= count else {
            return 0
        }
        var value: Int32 = 0
        _ = Swift.withUnsafeMutableBytes(of: &value) { destination in
            copyBytes(to: destination, from: offset..<(offset + 4))
        }
        return Int32(littleEndian: value)
    }
}
