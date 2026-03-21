import AVFoundation
import Foundation
import GameController
import SwiftUI

enum PlaybackState: String, Codable {
    case idle
    case loaded
    case prepared
    case playing
    case paused
    case finished
    case failed

    var label: String {
        switch self {
        case .idle: "Idle"
        case .loaded: "Loaded"
        case .prepared: "Prepared"
        case .playing: "Playing"
        case .paused: "Paused"
        case .finished: "Finished"
        case .failed: "Failed"
        }
    }
}

enum JudgeKind: String, Codable {
    case cool
    case fine
    case safe
    case sad
    case worst

    var scoreDelta: Int {
        switch self {
        case .cool: 1000
        case .fine: 700
        case .safe: 300
        case .sad: 50
        case .worst: 0
        }
    }

    var comboKeepsGoing: Bool {
        switch self {
        case .cool, .fine, .safe: true
        case .sad, .worst: false
        }
    }

    var lifeDelta: Int {
        switch self {
        case .cool: 1
        case .fine: 0
        case .safe: -2
        case .sad: -5
        case .worst: -9
        }
    }

    var accuracyWeight: Double {
        switch self {
        case .cool: 1.0
        case .fine: 0.8
        case .safe: 0.5
        case .sad: 0.2
        case .worst: 0.0
        }
    }

    var grooveDelta: Double {
        switch self {
        case .cool: 0.12
        case .fine: 0.08
        case .safe: 0.03
        case .sad: -0.12
        case .worst: -0.18
        }
    }
}

struct JudgeTally: Codable {
    var cool = 0
    var fine = 0
    var safe = 0
    var sad = 0
    var worst = 0

    var total: Int {
        cool + fine + safe + sad + worst
    }

    mutating func increment(_ kind: JudgeKind) {
        switch kind {
        case .cool: cool += 1
        case .fine: fine += 1
        case .safe: safe += 1
        case .sad: sad += 1
        case .worst: worst += 1
        }
    }
}

enum ReplayProfile: String, Codable, CaseIterable, Identifiable {
    case manual
    case autoPerfect
    case timingStress

    var id: String { rawValue }

    var label: String {
        switch self {
        case .manual: "Manual"
        case .autoPerfect: "Auto Perfect"
        case .timingStress: "Timing Stress"
        }
    }

    var summary: String {
        switch self {
        case .manual:
            "Keyboard / controller input"
        case .autoPerfect:
            "Deterministic all-COOL validation replay"
        case .timingStress:
            "Deterministic mixed-judge replay"
        }
    }
}

struct RunResult: Identifiable, Codable {
    let songID: String
    let difficultyKey: String
    let difficultyLabel: String
    let profile: ReplayProfile
    let cleared: Bool
    let score: Int
    let maxCombo: Int
    let remainingLife: Int
    let noteCount: Int
    let accuracy: Double
    let judgeTally: JudgeTally
    let specialNoteCount: Int
    let sectionCount: Int
    let voltagePeak: Double
    let chanceSuccess: Bool
    let finishedAt: Date

    init(
        songID: String,
        difficultyKey: String,
        difficultyLabel: String,
        profile: ReplayProfile,
        cleared: Bool,
        score: Int,
        maxCombo: Int,
        remainingLife: Int,
        noteCount: Int,
        accuracy: Double,
        judgeTally: JudgeTally,
        specialNoteCount: Int = 0,
        sectionCount: Int = 0,
        voltagePeak: Double = 0,
        chanceSuccess: Bool = false,
        finishedAt: Date
    ) {
        self.songID = songID
        self.difficultyKey = difficultyKey
        self.difficultyLabel = difficultyLabel
        self.profile = profile
        self.cleared = cleared
        self.score = score
        self.maxCombo = maxCombo
        self.remainingLife = remainingLife
        self.noteCount = noteCount
        self.accuracy = accuracy
        self.judgeTally = judgeTally
        self.specialNoteCount = specialNoteCount
        self.sectionCount = sectionCount
        self.voltagePeak = voltagePeak
        self.chanceSuccess = chanceSuccess
        self.finishedAt = finishedAt
    }

    private enum CodingKeys: String, CodingKey {
        case songID
        case difficultyKey
        case difficultyLabel
        case profile
        case cleared
        case score
        case maxCombo
        case remainingLife
        case noteCount
        case accuracy
        case judgeTally
        case specialNoteCount
        case sectionCount
        case voltagePeak
        case chanceSuccess
        case finishedAt
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        songID = try container.decode(String.self, forKey: .songID)
        difficultyKey = try container.decode(String.self, forKey: .difficultyKey)
        difficultyLabel = try container.decode(String.self, forKey: .difficultyLabel)
        profile = try container.decode(ReplayProfile.self, forKey: .profile)
        cleared = try container.decode(Bool.self, forKey: .cleared)
        score = try container.decode(Int.self, forKey: .score)
        maxCombo = try container.decode(Int.self, forKey: .maxCombo)
        remainingLife = try container.decode(Int.self, forKey: .remainingLife)
        noteCount = try container.decode(Int.self, forKey: .noteCount)
        accuracy = try container.decode(Double.self, forKey: .accuracy)
        judgeTally = try container.decode(JudgeTally.self, forKey: .judgeTally)
        specialNoteCount = try container.decodeIfPresent(Int.self, forKey: .specialNoteCount) ?? 0
        sectionCount = try container.decodeIfPresent(Int.self, forKey: .sectionCount) ?? 0
        voltagePeak = try container.decodeIfPresent(Double.self, forKey: .voltagePeak) ?? 0
        chanceSuccess = try container.decodeIfPresent(Bool.self, forKey: .chanceSuccess) ?? false
        finishedAt = try container.decode(Date.self, forKey: .finishedAt)
    }

    var id: String {
        "\(songID)-\(finishedAt.timeIntervalSince1970)"
    }

    var verdictLabel: String {
        cleared ? "CLEARED" : "FAILED"
    }
}

struct JudgeFeedback: Equatable {
    let kind: JudgeKind
    let lane: Int
    let timestamp: TimeInterval
    let automatic: Bool
    let combo: Int
    let noteStyle: ChartNoteStyle
    let issuedAt: Date
}

enum TimelineNoteVisualState {
    case pending
    case current
    case cool
    case fine
    case safe
    case sad
    case worst

    var fillColor: Color {
        switch self {
        case .pending: .cyan
        case .current: .yellow
        case .cool: .mint
        case .fine: .blue
        case .safe: .orange
        case .sad: .pink
        case .worst: .red
        }
    }

    var scale: CGFloat {
        switch self {
        case .current: 1.15
        case .cool, .fine, .safe, .sad, .worst: 0.84
        case .pending: 1.0
        }
    }
}

private struct ReplayEvent {
    let noteID: Int
    let triggerTime: TimeInterval
    let forcedJudge: JudgeKind
}

private struct ReplayScript {
    let profile: ReplayProfile
    let description: String
    let events: [ReplayEvent]

    static func make(for timeline: ChartTimeline, profile: ReplayProfile) -> ReplayScript? {
        switch profile {
        case .manual:
            return nil
        case .autoPerfect:
            return ReplayScript(
                profile: profile,
                description: profile.summary,
                events: timeline.notes.map {
                    ReplayEvent(noteID: $0.id, triggerTime: $0.timestamp, forcedJudge: .cool)
                }
            )
        case .timingStress:
            return ReplayScript(
                profile: profile,
                description: profile.summary,
                events: timeline.notes.map { note in
                    let pattern = note.id % 8
                    let judge: JudgeKind
                    switch pattern {
                    case 0, 1, 2, 3:
                        judge = .cool
                    case 4, 5:
                        judge = .fine
                    case 6:
                        judge = .safe
                    default:
                        judge = .sad
                    }
                    return ReplayEvent(noteID: note.id, triggerTime: note.timestamp + 0.01, forcedJudge: judge)
                }
            )
        }
    }
}

enum ChartNoteStyle: String, Codable {
    case tap
    case hold
    case star
    case rush

    var scoreBonus: Int {
        switch self {
        case .tap: 0
        case .hold: 180
        case .star: 240
        case .rush: 120
        }
    }

    var grooveFactor: Double {
        switch self {
        case .tap: 1.0
        case .hold: 1.25
        case .star: 1.4
        case .rush: 1.8
        }
    }

    var statusLabel: String {
        switch self {
        case .tap: "Tap"
        case .hold: "Hold"
        case .star: "Chance Star"
        case .rush: "Rush"
        }
    }
}

enum ChartMarkerKind: String, Codable {
    case intro
    case verse
    case preChorus
    case chorus
    case bridge
    case outro
    case chanceTime

    var label: String {
        switch self {
        case .intro: "INTRO"
        case .verse: "VERSE"
        case .preChorus: "PRE-CHORUS"
        case .chorus: "CHORUS"
        case .bridge: "BRIDGE"
        case .outro: "OUTRO"
        case .chanceTime: "CHANCE TIME"
        }
    }
}

struct ChartMarker: Identifiable, Codable {
    let id: String
    let kind: ChartMarkerKind
    let label: String
    let startTime: TimeInterval
    let endTime: TimeInterval

    init(kind: ChartMarkerKind, label: String? = nil, startTime: TimeInterval, endTime: TimeInterval) {
        self.kind = kind
        self.label = label ?? kind.label
        self.startTime = startTime
        self.endTime = endTime
        self.id = "\(kind.rawValue)-\(Int(startTime * 1000))"
    }

    func contains(_ timestamp: TimeInterval) -> Bool {
        timestamp >= startTime && timestamp < endTime
    }
}

struct ChartNote: Identifiable, Codable {
    let id: Int
    let lane: Int
    let beat: Double
    let timestamp: TimeInterval
    let accent: Bool
    let style: ChartNoteStyle
}

struct ChartTimeline: Codable {
    let songID: String
    let difficultyKey: String
    let difficultyLabel: String
    let bpm: Double
    let duration: TimeInterval
    let notes: [ChartNote]
    let markers: [ChartMarker]
    let sourceDescription: String

    static func placeholder(for song: SongSummary, difficulty: ChartDifficultySummary?) -> ChartTimeline {
        let difficultyKey = difficulty?.key ?? "normal"
        let difficultyLabel = difficulty?.label ?? "Normal"
        let seedBase = (UInt64(song.songID) ?? 1) ^ UInt64(abs(difficultyKey.hashValue))
        var generator = SeededGenerator(seed: seedBase)
        let payloadDataOffset = difficulty?.payloadProbe?.layout.suspectedDataOffset ?? 0
        let chartPayloadBytes = max(0, (difficulty?.storedSize ?? 0) - payloadDataOffset)
        let bpmFloor = min(164, 108 + max(0, chartPayloadBytes / 2048))
        let bpmCeiling = max(bpmFloor + 12, min(208, bpmFloor + 44))
        let bpm = Double(Int.random(in: bpmFloor...bpmCeiling, using: &generator))
        let difficultyBase: Int
        switch difficultyKey {
        case "easy":
            difficultyBase = 36
        case "normal":
            difficultyBase = 56
        case "hard":
            difficultyBase = 82
        case "extreme":
            difficultyBase = 114
        case "extreme_1":
            difficultyBase = 132
        default:
            difficultyBase = 64
        }
        let layoutBonus = (difficulty?.payloadProbe?.layout.nonZeroRangeCount ?? 0) / 4
        let payloadBonus = chartPayloadBytes / 224
        let noteCount = max(24, min(difficultyBase + song.assetCount / 18 + layoutBonus + payloadBonus, 240))
        let laneCount = 4
        let beatStrideRange: ClosedRange<Double>
        switch difficultyKey {
        case "easy":
            beatStrideRange = 0.64...0.9
        case "normal":
            beatStrideRange = 0.52...0.72
        case "hard":
            beatStrideRange = 0.38...0.58
        case "extreme":
            beatStrideRange = 0.28...0.48
        case "extreme_1":
            beatStrideRange = 0.22...0.4
        default:
            beatStrideRange = 0.4...0.6
        }
        let beatStride = Double.random(in: beatStrideRange, using: &generator)
        var notes: [ChartNote] = []

        for index in 0..<noteCount {
            let beat = 1.0 + Double(index) * beatStride + Double.random(in: 0.0...0.12, using: &generator)
            let timestamp = (60.0 / bpm) * beat
            let style: ChartNoteStyle
            switch index % 12 {
            case 4, 10:
                style = .star
            case 7:
                style = .rush
            default:
                style = .tap
            }
            notes.append(
                ChartNote(
                    id: index,
                    lane: Int.random(in: 0..<laneCount, using: &generator),
                    beat: beat,
                    timestamp: timestamp,
                    accent: Bool.random(using: &generator),
                    style: style
                )
            )
        }

        let tailPadding = 2.8
        let duration = (notes.last?.timestamp ?? 0) + tailPadding
        let markers = defaultMarkers(duration: duration)
        let sourceDescription: String
        if let difficulty {
            if let suspectedDataOffset = difficulty.payloadProbe?.layout.suspectedDataOffset {
                sourceDescription = "Runtime chart seeded from \(difficulty.chartPath) [stored \(difficulty.storedSize)B, data 0x\(String(suspectedDataOffset, radix: 16, uppercase: true))]"
            } else {
                sourceDescription = "Runtime chart seeded from \(difficulty.chartPath) [stored \(difficulty.storedSize)B]"
            }
        } else {
            sourceDescription = "Placeholder runtime chart derived from PV \(song.songID) [\(difficultyLabel)]"
        }
        return ChartTimeline(
            songID: song.songID,
            difficultyKey: difficultyKey,
            difficultyLabel: difficultyLabel,
            bpm: bpm,
            duration: duration,
            notes: notes,
            markers: markers,
            sourceDescription: sourceDescription
        )
    }

    static func nativeUnavailable(
        for song: SongSummary,
        difficulty: ChartDifficultySummary?,
        reason: String
    ) -> ChartTimeline {
        let difficultyKey = difficulty?.key ?? "normal"
        let difficultyLabel = difficulty?.label ?? "Normal"
        let duration = 8.0
        let markers = defaultMarkers(duration: duration)
        let sourceDescription = "Native timeline unavailable for Weekender Girl \(song.songID) [\(difficultyLabel)] - \(reason)"

        return ChartTimeline(
            songID: song.songID,
            difficultyKey: difficultyKey,
            difficultyLabel: difficultyLabel,
            bpm: 132.0,
            duration: duration,
            notes: [],
            markers: markers,
            sourceDescription: sourceDescription
        )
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

}

struct NativePortSettings: Codable {
    var masterVolume: Double = 0.92
    var inputOffsetMilliseconds: Double = 0.0
    var noteTravelTime: Double = 2.8
    var preferredInput: String = "Keyboard + Controller"
    var lastSongID: String?
}

private struct SavePayload: Codable {
    var settings: NativePortSettings
    var highScores: [String: Int]
    var playCounts: [String: Int]
    var clearedSongs: [String]
    var recentResults: [RunResult]
}

@MainActor
final class SaveStore: ObservableObject {
    @Published var settings = NativePortSettings()
    @Published private(set) var highScores: [String: Int] = [:]
    @Published private(set) var playCounts: [String: Int] = [:]
    @Published private(set) var clearedSongs: Set<String> = []
    @Published private(set) var recentResults: [RunResult] = []

    private let fileManager = FileManager.default
    private let storageURL: URL
    private var isLoading = false

    init(saveURLOverride: URL? = nil) {
        self.storageURL = saveURLOverride ?? SaveStore.defaultSaveURL(fileManager: .default)
        load()
    }

    func bestScore(for songID: String) -> Int {
        highScores[songID] ?? 0
    }

    func playCount(for songID: String) -> Int {
        playCounts[songID] ?? 0
    }

    func isCleared(songID: String) -> Bool {
        clearedSongs.contains(songID)
    }

    func recentResults(for songID: String) -> [RunResult] {
        recentResults.filter { $0.songID == songID }
    }

    func updateSettings(_ mutate: (inout NativePortSettings) -> Void) {
        var copy = settings
        mutate(&copy)
        settings = copy
        persist()
    }

    func registerResult(_ result: RunResult) {
        highScores[result.songID] = max(highScores[result.songID] ?? 0, result.score)
        playCounts[result.songID, default: 0] += 1
        if result.cleared {
            clearedSongs.insert(result.songID)
        }
        recentResults.insert(result, at: 0)
        recentResults = Array(recentResults.prefix(24))
        persist()
    }

    private func load() {
        isLoading = true
        defer { isLoading = false }

        guard let data = try? Data(contentsOf: saveURL) else {
            return
        }
        guard let payload = try? JSONDecoder().decode(SavePayload.self, from: data) else {
            return
        }
        settings = payload.settings
        highScores = payload.highScores
        playCounts = payload.playCounts
        clearedSongs = Set(payload.clearedSongs)
        recentResults = payload.recentResults
    }

    private func persist() {
        guard !isLoading else {
            return
        }
        let payload = SavePayload(
            settings: settings,
            highScores: highScores,
            playCounts: playCounts,
            clearedSongs: Array(clearedSongs).sorted(),
            recentResults: recentResults
        )

        do {
            let parent = saveURL.deletingLastPathComponent()
            try fileManager.createDirectory(at: parent, withIntermediateDirectories: true)
            let data = try JSONEncoder().encode(payload)
            try data.write(to: saveURL, options: .atomic)
        } catch {
            NSLog("SaveStore persist failed: %@", error.localizedDescription)
        }
    }

    private var saveURL: URL {
        storageURL
    }

    private static func defaultSaveURL(fileManager: FileManager) -> URL {
        let base = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSTemporaryDirectory())
        return base
            .appendingPathComponent("ProjectDivaNativePrototype", isDirectory: true)
            .appendingPathComponent("save-state.json")
    }
}

enum GameInputSource: Equatable {
    case keyboard
    case controller(String)

    var label: String {
        switch self {
        case .keyboard:
            return "Keyboard"
        case .controller(let name):
            return "Controller (\(name))"
        }
    }
}

enum GameInputAction {
    case lane(Int)
    case startPauseToggle
    case retry
    case stop
}

@MainActor
final class GameRuntime: ObservableObject {
    @Published private(set) var playbackState: PlaybackState = .idle
    @Published private(set) var timeline: ChartTimeline?
    @Published private(set) var loadedSong: SongSummary?
    @Published private(set) var selectedDifficulty: ChartDifficultySummary?
    @Published private(set) var elapsed: TimeInterval = 0
    @Published private(set) var completionRatio: Double = 0
    @Published private(set) var score: Int = 0
    @Published private(set) var combo: Int = 0
    @Published private(set) var maxCombo: Int = 0
    @Published private(set) var life: Int = 100
    @Published private(set) var judgeTally = JudgeTally()
    @Published private(set) var currentSectionMarker: ChartMarker?
    @Published private(set) var grooveGauge: Double = 0
    @Published private(set) var groovePeak: Double = 0
    @Published private(set) var chanceProgress: Double = 0
    @Published private(set) var chanceSucceeded = false
    @Published private(set) var specialNoteHits = 0
    @Published private(set) var replayProfile: ReplayProfile = .manual
    @Published private(set) var lastResult: RunResult?
    @Published private(set) var lastJudgeFeedback: JudgeFeedback?
    @Published private(set) var lastEvent = "No song loaded"
    @Published private(set) var activeInputLabel = "Keyboard + Controller"
    @Published private(set) var currentNoteCursor = 0
    @Published private(set) var activeAudioOverrideURL: URL?
    @Published private(set) var activeChartOverrideURL: URL?
    @Published private(set) var activeStageMovieOverrideURL: URL?

    private let saveStore: SaveStore
    private let engine = AVAudioEngine()
    private let playerNode = AVAudioPlayerNode()
    private var timer: Timer?
    private var playbackAnchor = Date()
    private var pausedElapsed: TimeInterval = 0
    private var judgedNotes = Set<Int>()
    private var judgedResults: [Int: JudgeKind] = [:]
    private var activeReplay: ReplayScript?
    private var replayCursor = 0
    private var controllerObservers: [NSObjectProtocol] = []
    private var chanceEligibleNoteIDs = Set<Int>()
    private var chanceResolvedNoteIDs = Set<Int>()
    private var chanceUnits = 0
    private var chanceTargetUnits = 0
    private var audioGraphConfigured = false
    private var audioFile: AVAudioFile?
    private var hasScheduledAudio = false

    init(saveStore: SaveStore) {
        self.saveStore = saveStore
        configureControllerLifecycle()
        GCController.controllers().forEach(configureController)
    }

    deinit {
        timer?.invalidate()
        controllerObservers.forEach(NotificationCenter.default.removeObserver)
    }

    func loadSong(_ song: SongSummary) {
        loadedSong = song
        if let selectedDifficulty,
           !song.difficulties.contains(selectedDifficulty) {
            self.selectedDifficulty = nil
        }
        let difficulty = self.selectedDifficulty ?? song.difficulties.first
        self.selectedDifficulty = difficulty
        let runtimeAssets = NativeAssetOverrideSupport.songAssets(songID: song.songID)
        let chartSelection = RuntimeTimelineResolver.resolve(song: song, difficulty: difficulty)
        activeAudioOverrideURL = runtimeAssets.audioURL
        activeChartOverrideURL = chartSelection.overrideURL
        activeStageMovieOverrideURL = runtimeAssets.pvPresentationURL
        timeline = chartSelection.timeline
        saveStore.updateSettings { $0.lastSongID = song.songID }
        resetRuntime()
        configureTimelineDerivedState()
        playbackState = .loaded
        let chartMode = activeChartOverrideURL != nil ? "decoded chart" : "payload chart"
        let audioMode = activeAudioOverrideURL != nil ? "decoded audio ready" : "audio pending decode"
        lastEvent = "Loaded PV \(song.songID) with \(timeline?.notes.count ?? 0) notes / \(chartMode) / \(audioMode)"
    }

    func canStartPlayback(song: SongSummary, difficulty: ChartDifficultySummary?) -> Bool {
        let hasDecodedAudio = NativeAssetOverrideSupport.songAssets(songID: song.songID).audioURL != nil
        if loadedSong?.songID == song.songID, let timeline {
            return canStartPlayback(
                song: song,
                difficulty: difficulty,
                timeline: timeline,
                overrideURL: activeChartOverrideURL,
                hasDecodedAudio: hasDecodedAudio
            )
        }
        let timelineSelection = RuntimeTimelineResolver.resolve(song: song, difficulty: difficulty)
        return canStartPlayback(
            song: song,
            difficulty: difficulty,
            timeline: timelineSelection.timeline,
            overrideURL: timelineSelection.overrideURL,
            hasDecodedAudio: hasDecodedAudio
        )
    }

    private func canStartPlayback(
        song: SongSummary,
        difficulty: ChartDifficultySummary?,
        timeline: ChartTimeline,
        overrideURL: URL?,
        hasDecodedAudio: Bool
    ) -> Bool {
        let resolvedDifficulty = difficulty ?? song.difficulties.first
        if song.songID == "626" {
            guard hasDecodedAudio else {
                return false
            }
            guard overrideURL != nil else {
                return false
            }
            guard timeline.sourceDescription.contains("Decoded DSC override") else {
                return false
            }
            return !timeline.notes.isEmpty
        }

        guard resolvedDifficulty != nil else {
            return false
        }
        return !timeline.notes.isEmpty
    }

    func selectDifficulty(_ difficulty: ChartDifficultySummary?, for song: SongSummary) {
        selectedDifficulty = difficulty
        if loadedSong?.songID == song.songID {
            loadSong(song)
        }
    }

    func runReplayValidation(for song: SongSummary, profile: ReplayProfile) {
        if loadedSong?.songID != song.songID || timeline == nil {
            loadSong(song)
        }
        guard let timeline else {
            lastEvent = "Replay unavailable: timeline missing"
            return
        }
        activeReplay = ReplayScript.make(for: timeline, profile: profile)
        replayProfile = profile
        preparePlay()
        start()
        if let activeReplay {
            lastEvent = "Replay armed: \(activeReplay.description)"
        }
    }

    func preparePlay() {
        guard loadedSong != nil else {
            lastEvent = "Load a song first"
            return
        }
        configureAudioGraphIfNeeded()
        playerNode.stop()
        engine.stop()
        engine.reset()
        engine.mainMixerNode.outputVolume = Float(saveStore.settings.masterVolume)
        audioFile = nil
        hasScheduledAudio = false

        var audioStatus = "visual chart only"
        if let activeAudioOverrideURL {
            do {
                let file = try AVAudioFile(forReading: activeAudioOverrideURL)
                audioFile = file
                playerNode.scheduleFile(file, at: nil)
                hasScheduledAudio = true
                audioStatus = "decoded audio ready: \(NativeAssetOverrideSupport.shortDisplayPath(activeAudioOverrideURL) ?? activeAudioOverrideURL.lastPathComponent)"
            } catch {
                audioStatus = "decoded audio unavailable: \(error.localizedDescription)"
            }
        }

        do {
            try engine.start()
            playbackState = .prepared
            lastEvent = audioStatus
        } catch {
            playbackState = .prepared
            lastEvent = "Audio engine unavailable, continuing silently: \(error.localizedDescription)"
        }
    }

    func start() {
        guard timeline != nil else {
            lastEvent = "Timeline unavailable"
            return
        }

        if playbackState == .idle || playbackState == .finished {
            if let song = loadedSong {
                loadSong(song)
            }
        }

        if playbackState == .loaded {
            preparePlay()
        }

        guard playbackState == .prepared || playbackState == .paused else {
            return
        }

        playbackAnchor = Date().addingTimeInterval(-pausedElapsed)
        playbackState = .playing
        if hasScheduledAudio {
            playerNode.play()
        }
        lastEvent = "Playback started"
        scheduleTimer()
    }

    func pause() {
        guard playbackState == .playing else {
            return
        }
        pausedElapsed = elapsed
        timer?.invalidate()
        timer = nil
        if hasScheduledAudio {
            playerNode.pause()
        }
        playbackState = .paused
        lastEvent = "Playback paused"
    }

    func stop() {
        timer?.invalidate()
        timer = nil
        playerNode.stop()
        engine.stop()
        audioFile = nil
        hasScheduledAudio = false
        pausedElapsed = 0
        elapsed = 0
        completionRatio = 0
        currentNoteCursor = 0
        judgedNotes.removeAll()
        judgedResults.removeAll()
        activeReplay = nil
        replayCursor = 0
        chanceResolvedNoteIDs.removeAll()
        chanceUnits = 0
        score = 0
        combo = 0
        maxCombo = 0
        life = 100
        judgeTally = JudgeTally()
        currentSectionMarker = timeline?.markers.first(where: { $0.kind != .chanceTime })
        grooveGauge = 0
        groovePeak = 0
        chanceProgress = 0
        chanceSucceeded = false
        specialNoteHits = 0
        replayProfile = .manual
        lastJudgeFeedback = nil
        playbackState = loadedSong == nil ? .idle : .loaded
        lastEvent = "Playback stopped"
    }

    func teardown() {
        stop()
        loadedSong = nil
        selectedDifficulty = nil
        timeline = nil
        activeAudioOverrideURL = nil
        activeChartOverrideURL = nil
        activeStageMovieOverrideURL = nil
        score = 0
        life = 100
        judgeTally = JudgeTally()
        currentSectionMarker = nil
        grooveGauge = 0
        groovePeak = 0
        chanceProgress = 0
        chanceSucceeded = false
        specialNoteHits = 0
        lastResult = nil
        lastJudgeFeedback = nil
        playbackState = .idle
        lastEvent = "Runtime torn down"
    }

    var sectionMarkers: [ChartMarker] {
        timeline?.markers.filter { $0.kind != .chanceTime } ?? []
    }

    var specialNoteTotal: Int {
        timeline?.notes.reduce(into: 0) { partialResult, note in
            if note.style != .tap {
                partialResult += 1
            }
        } ?? 0
    }

    var isChanceTimeActive: Bool {
        guard let timeline else {
            return false
        }
        return chanceMarker(in: timeline, at: elapsed) != nil
    }

    var chanceWindowLabel: String {
        if let timeline, let marker = chanceMarker(in: timeline, at: elapsed) {
            return marker.label
        }
        if chanceSucceeded {
            return "CHANCE CLEARED"
        }
        return "CHANCE STANDBY"
    }

    func noteVisualState(for note: ChartNote, songID: String) -> TimelineNoteVisualState {
        guard loadedSong?.songID == songID else {
            return .pending
        }
        if note.id == currentNoteCursor, !judgedNotes.contains(note.id) {
            return .current
        }
        guard let judge = judgedResults[note.id] else {
            return .pending
        }
        switch judge {
        case .cool: return .cool
        case .fine: return .fine
        case .safe: return .safe
        case .sad: return .sad
        case .worst: return .worst
        }
    }

    func handle(action: GameInputAction, source: GameInputSource) {
        activeInputLabel = source.label
        switch action {
        case .lane(let lane):
            registerLaneHit(lane: lane)
        case .startPauseToggle:
            if playbackState == .playing {
                pause()
            } else {
                start()
            }
        case .retry:
            if let song = loadedSong {
                loadSong(song)
                start()
            }
        case .stop:
            stop()
        }
    }

    private func resetRuntime() {
        timer?.invalidate()
        timer = nil
        playerNode.stop()
        engine.stop()
        audioFile = nil
        hasScheduledAudio = false
        elapsed = 0
        pausedElapsed = 0
        completionRatio = 0
        score = 0
        combo = 0
        maxCombo = 0
        life = 100
        judgeTally = JudgeTally()
        judgedNotes.removeAll()
        judgedResults.removeAll()
        activeReplay = nil
        replayCursor = 0
        chanceEligibleNoteIDs.removeAll()
        chanceResolvedNoteIDs.removeAll()
        chanceUnits = 0
        chanceTargetUnits = 0
        replayProfile = .manual
        currentNoteCursor = 0
        activeInputLabel = saveStore.settings.preferredInput
        currentSectionMarker = timeline?.markers.first(where: { $0.kind != .chanceTime })
        grooveGauge = 0
        groovePeak = 0
        chanceProgress = 0
        chanceSucceeded = false
        specialNoteHits = 0
        lastResult = nil
        lastJudgeFeedback = nil
    }

    private func configureTimelineDerivedState() {
        guard let timeline else {
            currentSectionMarker = nil
            chanceEligibleNoteIDs = []
            chanceTargetUnits = 0
            return
        }

        currentSectionMarker = sectionMarker(in: timeline, at: 0)
        if let chanceMarker = timeline.markers.first(where: { $0.kind == .chanceTime }) {
            let chanceNotes = timeline.notes.filter { note in
                note.timestamp >= chanceMarker.startTime && note.timestamp <= chanceMarker.endTime
            }
            chanceEligibleNoteIDs = Set(chanceNotes.map(\.id))
            chanceTargetUnits = max(6, chanceNotes.reduce(into: 0) { partialResult, note in
                partialResult += note.style == .tap ? 1 : 2
            })
        } else {
            chanceEligibleNoteIDs = []
            chanceTargetUnits = 0
        }
    }

    private func scheduleTimer() {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.tick()
            }
        }
        if let timer {
            RunLoop.main.add(timer, forMode: .common)
        }
    }

    private func tick() {
        guard playbackState == .playing, let timeline else {
            return
        }

        elapsed = Date().timeIntervalSince(playbackAnchor)
        completionRatio = min(1.0, elapsed / max(timeline.duration, 0.1))
        currentSectionMarker = sectionMarker(in: timeline, at: elapsed)
        driveReplayIfNeeded(in: timeline)
        resolveMissedNotes(in: timeline)

        if elapsed >= timeline.duration {
            finishRun(cleared: life > 0)
        }
    }

    private func resolveMissedNotes(in timeline: ChartTimeline) {
        let missWindow = 0.18
        while currentNoteCursor < timeline.notes.count {
            let note = timeline.notes[currentNoteCursor]
            if judgedNotes.contains(note.id) {
                currentNoteCursor += 1
                continue
            }
            if elapsed - adjustedTimestamp(for: note) <= missWindow {
                break
            }
            judgedNotes.insert(note.id)
            currentNoteCursor += 1
            applyJudge(.worst, note: note, automatic: true)
        }
    }

    private func registerLaneHit(lane: Int) {
        guard playbackState == .playing || playbackState == .prepared || playbackState == .paused else {
            lastEvent = "Input ignored until a chart is loaded"
            return
        }
        guard let timeline else {
            lastEvent = "Timeline unavailable"
            return
        }

        if playbackState != .playing {
            start()
        }

        let now = elapsed + saveStore.settings.inputOffsetMilliseconds / 1000.0
        let candidates = timeline.notes
            .dropFirst(currentNoteCursor)
            .prefix(6)
            .filter { !judgedNotes.contains($0.id) }

        guard let best = candidates.min(by: { abs(adjustedTimestamp(for: $0) - now) < abs(adjustedTimestamp(for: $1) - now) }) else {
            lastEvent = "No pending notes"
            return
        }

        let delta = abs(adjustedTimestamp(for: best) - now)
        let judge: JudgeKind
        if best.lane != lane {
            judge = delta < 0.08 ? .sad : .worst
        } else if delta <= 0.045 {
            judge = .cool
        } else if delta <= 0.09 {
            judge = .fine
        } else if delta <= 0.14 {
            judge = .safe
        } else if delta <= 0.2 {
            judge = .sad
        } else {
            judge = .worst
        }

        judgedNotes.insert(best.id)
        while currentNoteCursor < timeline.notes.count, judgedNotes.contains(timeline.notes[currentNoteCursor].id) {
            currentNoteCursor += 1
        }
        applyJudge(judge, note: best, automatic: false)
    }

    private func driveReplayIfNeeded(in timeline: ChartTimeline) {
        guard let activeReplay else {
            return
        }

        while replayCursor < activeReplay.events.count {
            let event = activeReplay.events[replayCursor]
            if elapsed < event.triggerTime {
                break
            }
            replayCursor += 1
            guard !judgedNotes.contains(event.noteID), let note = timeline.notes.first(where: { $0.id == event.noteID }) else {
                continue
            }
            judgedNotes.insert(note.id)
            judgedResults[note.id] = event.forcedJudge
            while currentNoteCursor < timeline.notes.count, judgedNotes.contains(timeline.notes[currentNoteCursor].id) {
                currentNoteCursor += 1
            }
            applyJudge(event.forcedJudge, note: note, automatic: true)
        }
    }

    private func applyJudge(_ judge: JudgeKind, note: ChartNote, automatic: Bool) {
        judgeTally.increment(judge)
        score += judge.scoreDelta + note.style.scoreBonus + max(combo, 0) * 3
        combo = judge.comboKeepsGoing ? combo + 1 : 0
        maxCombo = max(maxCombo, combo)
        life = min(100, max(0, life + judge.lifeDelta))
        grooveGauge = min(1.0, max(0.0, grooveGauge + judge.grooveDelta * note.style.grooveFactor))
        groovePeak = max(groovePeak, grooveGauge)
        if note.style != .tap, judge != .worst {
            specialNoteHits += 1
        }
        if chanceEligibleNoteIDs.contains(note.id) && !chanceResolvedNoteIDs.contains(note.id) {
            chanceResolvedNoteIDs.insert(note.id)
            if judge.comboKeepsGoing {
                chanceUnits += note.style == .tap ? 1 : 2
            }
            if chanceTargetUnits > 0 {
                chanceProgress = min(1.0, Double(chanceUnits) / Double(chanceTargetUnits))
            }
            chanceSucceeded = chanceProgress >= 1.0
        }
        judgedResults[note.id] = judge
        lastJudgeFeedback = JudgeFeedback(
            kind: judge,
            lane: note.lane,
            timestamp: note.timestamp,
            automatic: automatic,
            combo: combo,
            noteStyle: note.style,
            issuedAt: Date()
        )
        let mode = automatic ? "auto" : "manual"
        lastEvent = "\(judge.rawValue.uppercased()) \(note.style.statusLabel) lane \(note.lane + 1) @ \(String(format: "%.3f", note.timestamp)) (\(mode))"
    }

    private func finishRun(cleared: Bool) {
        timer?.invalidate()
        timer = nil
        playerNode.stop()
        playbackState = .finished
        let songID = loadedSong?.songID ?? "unknown"
        let noteCount = timeline?.notes.count ?? max(judgeTally.total, 1)
        let weightedAccuracy = (
            Double(judgeTally.cool) * JudgeKind.cool.accuracyWeight +
            Double(judgeTally.fine) * JudgeKind.fine.accuracyWeight +
            Double(judgeTally.safe) * JudgeKind.safe.accuracyWeight +
            Double(judgeTally.sad) * JudgeKind.sad.accuracyWeight
        ) / Double(max(noteCount, 1))
        lastResult = RunResult(
            songID: songID,
            difficultyKey: timeline?.difficultyKey ?? selectedDifficulty?.key ?? "normal",
            difficultyLabel: timeline?.difficultyLabel ?? selectedDifficulty?.label ?? "Normal",
            profile: replayProfile,
            cleared: cleared,
            score: score,
            maxCombo: maxCombo,
            remainingLife: life,
            noteCount: noteCount,
            accuracy: weightedAccuracy,
            judgeTally: judgeTally,
            specialNoteCount: specialNoteTotal,
            sectionCount: sectionMarkers.count,
            voltagePeak: groovePeak,
            chanceSuccess: chanceSucceeded,
            finishedAt: Date()
        )
        if let lastResult {
            saveStore.registerResult(lastResult)
        }
        lastEvent = cleared ? "Playback complete: cleared" : "Playback complete: failed"
        activeReplay = nil
        replayCursor = 0
    }

    private func configureAudioGraphIfNeeded() {
        guard !audioGraphConfigured else {
            return
        }
        engine.attach(playerNode)
        engine.connect(playerNode, to: engine.mainMixerNode, format: nil)
        audioGraphConfigured = true
    }

    private func adjustedTimestamp(for note: ChartNote) -> TimeInterval {
        note.timestamp
    }

    private func sectionMarker(in timeline: ChartTimeline, at time: TimeInterval) -> ChartMarker? {
        timeline.markers.first(where: { $0.kind != .chanceTime && $0.contains(time) })
    }

    private func chanceMarker(in timeline: ChartTimeline, at time: TimeInterval) -> ChartMarker? {
        timeline.markers.first(where: { $0.kind == .chanceTime && $0.contains(time) })
    }

    private func configureControllerLifecycle() {
        let center = NotificationCenter.default
        controllerObservers.append(
            center.addObserver(forName: .GCControllerDidConnect, object: nil, queue: .main) { [weak self] note in
                guard let controller = note.object as? GCController else {
                    return
                }
                Task { @MainActor in
                    self?.configureController(controller)
                }
            }
        )
        controllerObservers.append(
            center.addObserver(forName: .GCControllerDidDisconnect, object: nil, queue: .main) { [weak self] note in
                guard let controller = note.object as? GCController else {
                    return
                }
                Task { @MainActor in
                    self?.lastEvent = "Controller disconnected: \(controller.vendorName ?? "Unknown")"
                }
            }
        )
    }

    private func configureController(_ controller: GCController) {
        let name = controller.vendorName ?? "Game Controller"
        lastEvent = "Controller ready: \(name)"

        func bind(_ button: GCControllerButtonInput?, lane: Int) {
            button?.pressedChangedHandler = { [weak self] _, _, pressed in
                guard pressed else {
                    return
                }
                Task { @MainActor in
                    self?.handle(action: .lane(lane), source: .controller(name))
                }
            }
        }

        if let pad = controller.extendedGamepad {
            bind(pad.buttonX, lane: 0)
            bind(pad.buttonY, lane: 1)
            bind(pad.buttonB, lane: 2)
            bind(pad.buttonA, lane: 3)
            pad.leftShoulder.pressedChangedHandler = { [weak self] _, _, pressed in
                guard pressed else { return }
                Task { @MainActor in
                    self?.handle(action: .startPauseToggle, source: .controller(name))
                }
            }
            pad.rightShoulder.pressedChangedHandler = { [weak self] _, _, pressed in
                guard pressed else { return }
                Task { @MainActor in
                    self?.handle(action: .retry, source: .controller(name))
                }
            }
        } else if let micro = controller.microGamepad {
            bind(micro.buttonA, lane: 0)
            bind(micro.buttonX, lane: 1)
            micro.dpad.left.pressedChangedHandler = { [weak self] _, _, pressed in
                guard pressed else { return }
                Task { @MainActor in
                    self?.handle(action: .lane(2), source: .controller(name))
                }
            }
            micro.dpad.right.pressedChangedHandler = { [weak self] _, _, pressed in
                guard pressed else { return }
                Task { @MainActor in
                    self?.handle(action: .lane(3), source: .controller(name))
                }
            }
        }
    }
}

struct RuntimeStatusPanel: View {
    @EnvironmentObject private var runtime: GameRuntime
    @EnvironmentObject private var saveStore: SaveStore

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            SectionHeader(title: "Native Runtime", subtitle: "Load / prepare / play / save state")
            HStack(spacing: 12) {
                MetricCard(title: "State", value: runtime.playbackState.label, color: .mint)
                MetricCard(title: "Score", value: runtime.score.formatted(), color: .yellow)
                MetricCard(title: "Combo", value: runtime.combo.formatted(), color: .pink)
                MetricCard(title: "Life", value: "\(runtime.life)", color: .cyan)
                MetricCard(title: "Voltage", value: "\(Int(runtime.grooveGauge * 100))%", color: .white)
            }
            if let timeline = runtime.timeline {
                CodeLine(text: "Difficulty: \(timeline.difficultyLabel) / Chart Source: \(timeline.sourceDescription)")
            }
            CodeLine(text: "Replay: \(runtime.replayProfile.label) / Max Combo: \(runtime.maxCombo) / Progress: \(Int(runtime.completionRatio * 100))%")
            CodeLine(text: "Section: \(runtime.currentSectionMarker?.label ?? "RUNWAY INTRO") / Chance: \(runtime.chanceWindowLabel) / Specials: \(runtime.specialNoteHits)/\(runtime.specialNoteTotal)")
            CodeLine(text: "Input: \(runtime.activeInputLabel)")
            CodeLine(text: "Last Event: \(runtime.lastEvent)")
            CodeLine(text: "Saved songs: \(saveStore.clearedSongs.count) cleared / \(saveStore.highScores.count) scored")
        }
    }
}

struct RuntimePlayPanel: View {
    let song: SongSummary

    @EnvironmentObject private var runtime: GameRuntime
    @EnvironmentObject private var saveStore: SaveStore

    private var availableDifficulties: [ChartDifficultySummary] {
        if song.difficulties.isEmpty {
            return [
                ChartDifficultySummary(
                    key: "normal",
                    label: "Normal",
                    chartPath: "placeholder://pv_\(song.songID)_normal.dsc",
                    storedSize: 0,
                    extractSize: 0,
                    payloadProbe: nil,
                    variantPaths: []
                )
            ]
        }
        return song.difficulties
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            SectionHeader(title: "Native Session", subtitle: "GameRuntime / SaveStore / Input abstraction")

            HStack(spacing: 12) {
                MetricCard(title: "Best", value: saveStore.bestScore(for: song.songID).formatted(), color: .mint)
                    .frame(width: 190)
                MetricCard(title: "Plays", value: saveStore.playCount(for: song.songID).formatted(), color: .orange)
                    .frame(width: 190)
                MetricCard(title: "Clear", value: saveStore.isCleared(songID: song.songID) ? "YES" : "NO", color: .pink)
                    .frame(width: 190)
            }

            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(title: "Chart Difficulty", subtitle: "Derived from archived DSC path names")
                Picker(
                    "Difficulty",
                    selection: Binding(
                        get: { runtime.selectedDifficulty?.key ?? availableDifficulties.first?.key ?? "normal" },
                        set: { newKey in
                            let target = availableDifficulties.first { $0.key == newKey }
                            runtime.selectDifficulty(target, for: song)
                        }
                    )
                ) {
                    ForEach(availableDifficulties) { difficulty in
                        Text(difficulty.label).tag(difficulty.key)
                    }
                }
                .pickerStyle(.segmented)
                if let selected = availableDifficulties.first(where: { $0.key == (runtime.selectedDifficulty?.key ?? availableDifficulties.first?.key) }) {
                    CodeLine(text: "Chart Path: \(selected.chartPath)")
                }
            }

            HStack(spacing: 10) {
                Button("Load PV \(song.songID)") {
                    runtime.loadSong(song)
                }
                .keyboardShortcut("l")

                Button("Prepare") {
                    if runtime.loadedSong?.songID != song.songID {
                        runtime.loadSong(song)
                    }
                    runtime.preparePlay()
                }
                .keyboardShortcut("p")

                Button(runtime.playbackState == .playing ? "Pause" : "Start") {
                    if runtime.loadedSong?.songID != song.songID {
                        runtime.loadSong(song)
                    }
                    runtime.handle(action: .startPauseToggle, source: .keyboard)
                }
                .keyboardShortcut(.space, modifiers: [])

                Button("Retry") {
                    if runtime.loadedSong?.songID != song.songID {
                        runtime.loadSong(song)
                    }
                    runtime.handle(action: .retry, source: .keyboard)
                }
                .keyboardShortcut("r")

                Button("Stop") {
                    runtime.handle(action: .stop, source: .keyboard)
                }
                .keyboardShortcut("x")

                Button("Auto Validate") {
                    runtime.runReplayValidation(for: song, profile: .autoPerfect)
                }

                Button("Mixed Replay") {
                    runtime.runReplayValidation(for: song, profile: .timingStress)
                }
            }
            .buttonStyle(.borderedProminent)

            RuntimeTimelineView(song: song)
                .frame(height: 280)

            RuntimeResultPanel(song: song)

            HStack(spacing: 12) {
                laneButton(title: "Lane 1", color: .cyan, lane: 0, key: "a")
                laneButton(title: "Lane 2", color: .pink, lane: 1, key: "s")
                laneButton(title: "Lane 3", color: .mint, lane: 2, key: "d")
                laneButton(title: "Lane 4", color: .yellow, lane: 3, key: "f")
            }

            VStack(alignment: .leading, spacing: 10) {
                SectionHeader(title: "Runtime Settings", subtitle: "Persisted in Application Support")
                sliderRow(
                    title: "Master Volume",
                    value: Binding(
                        get: { saveStore.settings.masterVolume },
                        set: { newValue in saveStore.updateSettings { $0.masterVolume = newValue } }
                    ),
                    range: 0.0...1.0,
                    format: "%.2f"
                )
                sliderRow(
                    title: "Input Offset (ms)",
                    value: Binding(
                        get: { saveStore.settings.inputOffsetMilliseconds },
                        set: { newValue in saveStore.updateSettings { $0.inputOffsetMilliseconds = newValue } }
                    ),
                    range: -120...120,
                    format: "%.0f"
                )
                sliderRow(
                    title: "Travel Time",
                    value: Binding(
                        get: { saveStore.settings.noteTravelTime },
                        set: { newValue in saveStore.updateSettings { $0.noteTravelTime = newValue } }
                    ),
                    range: 1.4...4.2,
                    format: "%.2f"
                )
            }
        }
        .onAppear {
            if runtime.loadedSong?.songID == nil, saveStore.settings.lastSongID == song.songID {
                runtime.loadSong(song)
            } else if runtime.selectedDifficulty == nil {
                runtime.selectDifficulty(song.difficulties.first, for: song)
            }
        }
    }

    private func laneButton(title: String, color: Color, lane: Int, key: KeyEquivalent) -> some View {
        Button(title) {
            if runtime.loadedSong?.songID != song.songID {
                runtime.loadSong(song)
            }
            runtime.handle(action: .lane(lane), source: .keyboard)
        }
        .keyboardShortcut(key)
        .font(.headline)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity)
        .background(
            RoundedRectangle(cornerRadius: 18)
                .fill(color.opacity(0.18))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 18)
                .stroke(color.opacity(0.9), lineWidth: 1)
        )
        .foregroundStyle(.white)
    }

    @ViewBuilder
    private func sliderRow(title: String, value: Binding<Double>, range: ClosedRange<Double>, format: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(title)
                    .foregroundStyle(.white)
                Spacer()
                Text(String(format: format, value.wrappedValue))
                    .foregroundStyle(.white.opacity(0.7))
                    .font(.system(.body, design: .monospaced))
            }
            Slider(value: value, in: range)
                .tint(.cyan)
        }
    }
}

struct RuntimeResultPanel: View {
    let song: SongSummary

    @EnvironmentObject private var runtime: GameRuntime
    @EnvironmentObject private var saveStore: SaveStore

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            SectionHeader(title: "Run Result", subtitle: "Deterministic replay or manual play summary")

            if let result = runtime.lastResult, result.songID == song.songID {
                HStack(spacing: 12) {
                    MetricCard(title: "Verdict", value: result.verdictLabel, color: result.cleared ? .mint : .red)
                    MetricCard(title: "Accuracy", value: "\(Int(result.accuracy * 100))%", color: .cyan)
                    MetricCard(title: "Max Combo", value: result.maxCombo.formatted(), color: .pink)
                    MetricCard(title: "Profile", value: result.profile.label, color: .orange)
                    MetricCard(title: "Voltage", value: "\(Int(result.voltagePeak * 100))%", color: .white)
                }
                CodeLine(text: "Difficulty: \(result.difficultyLabel)")
                CodeLine(text: "Score: \(result.score.formatted()) / Remaining Life: \(result.remainingLife) / Notes: \(result.noteCount)")
                CodeLine(text: "Chance: \(result.chanceSuccess ? "CLEARED" : "MISS") / Specials: \(result.specialNoteCount) / Sections: \(result.sectionCount)")
                CodeLine(
                    text: "COOL \(result.judgeTally.cool)  FINE \(result.judgeTally.fine)  SAFE \(result.judgeTally.safe)  SAD \(result.judgeTally.sad)  WORST \(result.judgeTally.worst)"
                )
                CodeLine(text: "Finished: \(result.finishedAt.formatted(date: .abbreviated, time: .standard))")
            } else {
                CodeLine(text: "まだ結果はありません。Manual / Auto Validate / Mixed Replay のいずれかで 1 曲完走すると表示されます。")
            }

            let history = Array(saveStore.recentResults(for: song.songID).prefix(3))
            if !history.isEmpty {
                SectionHeader(title: "Saved History", subtitle: "Recent persisted runs for this PV")
                ForEach(history) { result in
                    CodeLine(
                        text: "\(result.difficultyLabel)  \(result.profile.label)  \(result.verdictLabel)  score=\(result.score)  acc=\(Int(result.accuracy * 100))%  combo=\(result.maxCombo)"
                    )
                }
            }
        }
    }
}

struct RuntimeTimelineView: View {
    let song: SongSummary

    @EnvironmentObject private var runtime: GameRuntime
    @EnvironmentObject private var saveStore: SaveStore

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            let timeline = runtime.loadedSong?.songID == song.songID ? runtime.timeline : ChartTimeline.placeholder(for: song, difficulty: song.difficulties.first)
            let elapsed = runtime.loadedSong?.songID == song.songID ? runtime.elapsed : 0
            let travelTime = saveStore.settings.noteTravelTime

            SectionHeader(
                title: "Playable Lane Stub",
                subtitle: timeline.map { "\($0.difficultyLabel) / BPM \($0.bpm.formatted(.number.precision(.fractionLength(0)))) / \($0.notes.count) notes" } ?? "Timeline unavailable"
            )

            Canvas { context, size in
                let laneWidth = size.width / 4.0
                let hitLineY = size.height - 56

                context.fill(Path(CGRect(origin: .zero, size: size)), with: .linearGradient(
                    Gradient(colors: [
                        Color(red: 0.04, green: 0.06, blue: 0.11),
                        Color(red: 0.12, green: 0.07, blue: 0.18),
                    ]),
                    startPoint: .zero,
                    endPoint: CGPoint(x: size.width, y: size.height)
                ))

                for lane in 0..<4 {
                    let rect = CGRect(x: CGFloat(lane) * laneWidth + 6, y: 10, width: laneWidth - 12, height: size.height - 20)
                    context.fill(Path(roundedRect: rect, cornerRadius: 22), with: .color(Color.white.opacity(lane.isMultiple(of: 2) ? 0.08 : 0.04)))
                }

                context.fill(Path(CGRect(x: 20, y: hitLineY, width: size.width - 40, height: 4)), with: .color(.white.opacity(0.95)))

                if let timeline {
                    let markers = timeline.markers.filter { $0.kind != .chanceTime }
                    for (index, marker) in markers.enumerated() {
                        let width = max(42, size.width / CGFloat(max(markers.count, 1)) - 10)
                        let x = 24 + CGFloat(index) * (width + 6)
                        let rect = CGRect(x: x, y: 16, width: width, height: 14)
                        let active = marker.contains(elapsed)
                        context.fill(
                            Path(roundedRect: rect, cornerRadius: 7),
                            with: .color(active ? Color.pink.opacity(0.92) : Color.white.opacity(0.12))
                        )
                    }

                    for note in timeline.notes {
                        let delta = note.timestamp - elapsed
                        let normalized = delta / max(travelTime, 0.1)
                        if normalized < -0.2 || normalized > 1.2 {
                            continue
                        }

                        let y = hitLineY - CGFloat(1.0 - normalized) * (size.height - 110)
                        let x = CGFloat(note.lane) * laneWidth + laneWidth / 2
                        let state = runtime.noteVisualState(for: note, songID: song.songID)
                        let diameter = 36.0 * state.scale
                        let rect = CGRect(x: x - diameter / 2, y: y - diameter / 2, width: diameter, height: diameter)
                        let color: Color
                        if state == .pending {
                            switch note.style {
                            case .tap:
                                color = note.accent ? Color.pink : Color.cyan
                            case .hold:
                                color = .orange
                            case .star:
                                color = .yellow
                            case .rush:
                                color = .mint
                            }
                        } else {
                            color = state.fillColor
                        }
                        context.fill(Path(ellipseIn: rect), with: .color(color))
                        context.stroke(Path(ellipseIn: rect), with: .color(.white.opacity(0.85)), lineWidth: 2)
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 24))
            .overlay(
                RoundedRectangle(cornerRadius: 24)
                    .stroke(Color.white.opacity(0.14), lineWidth: 1)
            )

            CodeLine(
                text: "State=\(runtime.loadedSong?.songID == song.songID ? runtime.playbackState.label : "Preview")  elapsed=\(String(format: "%.2f", elapsed))  replay=\(runtime.replayProfile.label)  input=\(runtime.activeInputLabel)"
            )
            CodeLine(
                text: "Section=\(runtime.currentSectionMarker?.label ?? "RUNWAY INTRO")  Chance=\(runtime.chanceWindowLabel)  Voltage=\(Int(runtime.grooveGauge * 100))%"
            )
        }
    }
}
