import AppKit
import Darwin
import SwiftUI

struct ValidationRunConfig {
    let songID: String?
    let difficultyKey: String?
    let profile: ReplayProfile
    let outputURL: URL
    let saveURL: URL?

    static func fromArguments(_ arguments: [String]) -> ValidationRunConfig? {
        guard arguments.contains("--headless-validate") else {
            return nil
        }

        func value(after flag: String) -> String? {
            guard let index = arguments.firstIndex(of: flag), arguments.indices.contains(index + 1) else {
                return nil
            }
            return arguments[index + 1]
        }

        let songID = value(after: "--song")
        let difficultyKey = value(after: "--difficulty")
        let profile = ReplayProfile(rawValue: value(after: "--profile") ?? "") ?? .autoPerfect
        let outputPath = value(after: "--output")
            ?? "\(NSTemporaryDirectory())project_diva_native_validation.json"
        let savePath = value(after: "--save-path")
        return ValidationRunConfig(
            songID: songID,
            difficultyKey: difficultyKey,
            profile: profile,
            outputURL: URL(fileURLWithPath: outputPath),
            saveURL: savePath.map { URL(fileURLWithPath: $0) }
        )
    }
}

struct PlaybackLaunchConfig {
    let songID: String
    let difficultyKey: String?
    let autoStopAtResult: Bool
    let isPVOnly: Bool

    static func fromArguments(_ arguments: [String]) -> PlaybackLaunchConfig? {
        let hasAutoPlay = arguments.contains("--auto-play-pv") || arguments.contains("--pv-only")
        guard hasAutoPlay else {
            return nil
        }

        func value(after flag: String) -> String? {
            guard let index = arguments.firstIndex(of: flag), arguments.indices.contains(index + 1) else {
                return nil
            }
            return arguments[index + 1]
        }

        let songID = value(after: "--auto-play-song") ?? "626"
        return PlaybackLaunchConfig(
            songID: songID,
            difficultyKey: value(after: "--auto-play-difficulty"),
            autoStopAtResult: arguments.contains("--auto-stop-at-result"),
            isPVOnly: arguments.contains("--pv-only")
        )
    }
}

struct Catalog: Decodable {
    let generatedAt: String
    let source: String
    let totals: Totals
    let archives: [ArchiveSummary]
    let databaseAssets: [DatabaseAssetSummary]
    let bootAssets: [BootAssetSummary]?
    let songs: [SongSummary]
}

struct Totals: Decodable {
    let fileCount: Int
    let archiveCount: Int
    let songCount: Int
    let topExtensions: [NamedCount]
}

struct ArchiveSummary: Decodable, Identifiable {
    let name: String
    let fileCount: Int
    let totalBytes: Int
    let metadata: [ArchiveMetadataEntry]
    let topExtensions: [NamedCount]
    let topDirectories: [NamedCount]
    let representativePaths: [String]

    var id: String { name }
}

struct ArchiveMetadataEntry: Decodable, Identifiable {
    let name: String
    let value: String

    var id: String { "\(name)=\(value)" }
}

struct SongSummary: Decodable, Identifiable {
    let songID: String
    let assetCount: Int
    let audioPath: String?
    let audioProbe: AssetProbe?
    let audioVariants: [PayloadVariantSummary]
    let difficulties: [ChartDifficultySummary]
    let categories: [NamedCount]
    let archiveHits: [NamedCount]
    let representativePaths: [String]

    var id: String { songID }
}

struct ChartDifficultySummary: Decodable, Identifiable, Equatable {
    let key: String
    let label: String
    let chartPath: String
    let storedSize: Int
    let extractSize: Int
    let payloadProbe: AssetProbe?
    let variantPaths: [String]

    var id: String { chartPath }

    static func == (lhs: ChartDifficultySummary, rhs: ChartDifficultySummary) -> Bool {
        lhs.key == rhs.key && lhs.chartPath == rhs.chartPath
    }
}

struct DatabaseAssetSummary: Decodable, Identifiable {
    let name: String
    let canonicalPath: String
    let variants: [PayloadVariantSummary]

    var id: String { canonicalPath }
}

struct BootAssetSummary: Decodable, Identifiable {
    let key: String
    let label: String
    let archiveName: String
    let path: String
    let storedSize: Int
    let extractSize: Int
    let probe: AssetProbe?

    var id: String { "\(key):\(path)" }
}

struct PayloadVariantSummary: Decodable, Identifiable {
    let archiveName: String
    let platform: String
    let path: String
    let rawFileOffset: Int64
    let fileOffset: Int64
    let offsetMode: String
    let storedSize: Int
    let extractSize: Int
    let probe: AssetProbe?

    var id: String { "\(archiveName):\(path)" }
}

struct PayloadLayoutSummary: Decodable {
    let scanLength: Int
    let leadingDataBytes: Int
    let longestZeroRunOffset: Int?
    let longestZeroRunLength: Int
    let suspectedDataOffset: Int?
    let nonZeroRangeCount: Int
    let largestNonZeroRange: Int
    let note: String
}

struct HeaderMaskCandidate: Decodable {
    let name: String
    let note: String
    let rawHeaderHex: String
    let asciiPreview: String
    let derivedKeyHex: String?
}

struct AssetProbe: Decodable {
    let path: String
    let rawFileOffset: Int64
    let fileOffset: Int64
    let offsetMode: String
    let storedSize: Int
    let extractSize: Int
    let sampleEntropy: Double
    let rawHeaderHex: String
    let asciiPreview: String
    let expectedMagic: String?
    let matchesExpectedMagic: Bool
    let layout: PayloadLayoutSummary
    let headerMaskCandidate: HeaderMaskCandidate?
    let note: String
}

struct NamedCount: Decodable, Identifiable {
    let name: String
    let count: Int

    var id: String { name }
}

@MainActor
final class CatalogStore: ObservableObject {
    @Published var catalog: Catalog?
    @Published var errorMessage: String?

    init() {
        load()
    }

    func load() {
        Task {
            do {
                if let runtimeCatalog = try RuntimeCatalogBuilder.makeCatalogIfPossible() {
                    catalog = runtimeCatalog
                    print("Catalog source: \(runtimeCatalog.source)")
                    return
                }

                guard let url = Bundle.main.url(forResource: "catalog", withExtension: "json") else {
                    errorMessage = "catalog.json が見つかりません。"
                    return
                }

                let data = try Data(contentsOf: url)
                let decoder = JSONDecoder()
                let bundledCatalog = try decoder.decode(Catalog.self, from: data)
                catalog = bundledCatalog
                print("Catalog source: \(bundledCatalog.source)")
            } catch {
                errorMessage = "catalog の読み込みに失敗しました: \(error.localizedDescription)"
                print("Catalog load error: \(error.localizedDescription)")
            }
        }
    }
}

@MainActor
enum HeadlessValidator {
    static func run(config: ValidationRunConfig, saveStore: SaveStore) -> Int32 {
        do {
            let catalog = try loadCatalog()
            guard let song = resolveSong(in: catalog, songID: config.songID) else {
                try write(payload: ["error": "song not found", "songID": config.songID as Any], to: config.outputURL)
                return 1
            }

            let difficulty = resolveDifficulty(for: song, key: config.difficultyKey)
            let runtimeAssets = NativeAssetOverrideSupport.songAssets(songID: song.songID)
            let motionManifest = NativePerformerMotionManifest.load(
                songID: song.songID,
                manifestURL: runtimeAssets.motionManifestURL,
                headerURL: runtimeAssets.motionHeaderURL,
                binaryURL: runtimeAssets.motionBinaryURL
            )
            let costumeProfile = NativePerformerCostumeProfile.load(url: runtimeAssets.itemObjectURL)
            let boneProfile = NativePerformerBoneProfile.load(url: runtimeAssets.boneDataURL)
            let meshProfile = NativePerformerMeshProfile.load(url: runtimeAssets.itemObjectURL)
            let materialPack = NativePerformerMaterialPack.make(for: runtimeAssets)
            let bootAssets = NativeAssetOverrideSupport.bootAssets()
            let chartSelection = RuntimeTimelineResolver.resolve(song: song, difficulty: difficulty)
            let timeline = chartSelection.timeline
            let profile = config.profile == .manual ? ReplayProfile.autoPerfect : config.profile
            let result = simulate(songID: song.songID, difficulty: difficulty, timeline: timeline, profile: profile)
            saveStore.registerResult(result)

            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            encoder.dateEncodingStrategy = .iso8601
            let resultData = try encoder.encode(result)
            let resultObject = try JSONSerialization.jsonObject(with: resultData) as? [String: Any] ?? [:]
            var payload = resultObject
            payload["catalogSource"] = catalog.source
            payload["bestScoreForSong"] = saveStore.bestScore(for: song.songID)
            payload["recentResultCount"] = saveStore.recentResults.count
            payload["chartSourceDescription"] = timeline.sourceDescription
            payload["chartStoredSize"] = difficulty?.storedSize ?? 0
            payload["chartVariantCount"] = difficulty?.variantPaths.count ?? 0
            payload["audioPath"] = song.audioPath as Any
            payload["audioOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.audioURL) as Any
            payload["selectorLoopBgmPath"] = NativeAssetOverrideSupport.shortDisplayPath(bootAssets.selectorLoopBgmURL) as Any
            payload["resultClearBgmPath"] = NativeAssetOverrideSupport.shortDisplayPath(bootAssets.resultClearBgmURL) as Any
            payload["resultFailBgmPath"] = NativeAssetOverrideSupport.shortDisplayPath(bootAssets.resultFailBgmURL) as Any
            payload["resultRankUpJinglePath"] = NativeAssetOverrideSupport.shortDisplayPath(bootAssets.resultRankUpJingleURL) as Any
            payload["resultMaxRankUpJinglePath"] = NativeAssetOverrideSupport.shortDisplayPath(bootAssets.resultMaxRankUpJingleURL) as Any
            payload["chartOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(chartSelection.overrideURL) as Any
            payload["pvOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.pvPresentationURL) as Any
            payload["pvPresentationMode"] = runtimeAssets.pvPresentationMode
            payload["selectionModuleOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.selectionModuleURL) as Any
            payload["portraitOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.portraitURL) as Any
            payload["hairOsageManifestPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.hairOsageManifestURL) as Any
            payload["songStampPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.songStampURL) as Any
            payload["itemObjectOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.itemObjectURL) as Any
            payload["chanceObjectOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.chanceObjectURL) as Any
            payload["stageObjectOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.stageObjectURL) as Any
            payload["stageEffectOverridePath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.stageEffectURL) as Any
            payload["baseLightPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.baseLightURL) as Any
            payload["baseGlowPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.baseGlowURL) as Any
            payload["baseFogPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.baseFogURL) as Any
            payload["fogRingPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.fogRingURL) as Any
            payload["baseIBLPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.baseIBLURL) as Any
            payload["motionManifestPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.motionManifestURL) as Any
            payload["motionHeaderPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.motionHeaderURL) as Any
            payload["motionBinaryPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.motionBinaryURL) as Any
            payload["boneDataPath"] = NativeAssetOverrideSupport.shortDisplayPath(runtimeAssets.boneDataURL) as Any
            payload["cameraCutCount"] = runtimeAssets.cameraPartURLs.count
            payload["pvEffectCount"] = runtimeAssets.pvEffectURLs.count
            payload["itemTextureCount"] = runtimeAssets.itemTextureURLs.count
            payload["chanceTextureCount"] = runtimeAssets.chanceTextureURLs.count
            payload["stageSectionOverrideCount"] = runtimeAssets.stageSectionObjectURLs.count
            payload["stageSceneTextureCount"] = runtimeAssets.stageSceneTextureURLs.count
            payload["lightSectionCount"] = runtimeAssets.sectionLightURLs.count
            payload["glowSectionCount"] = runtimeAssets.sectionGlowURLs.count
            payload["fogSectionCount"] = runtimeAssets.sectionFogURLs.count
            payload["iblSectionCount"] = runtimeAssets.sectionIBLURLs.count
            payload["motionClipCount"] = motionManifest?.clipCount ?? 0
            payload["motionDescriptorCount"] = motionManifest?.descriptorCount ?? 0
            payload["motionPoseGroupCount"] = motionManifest?.poseGroupCount ?? 0
            payload["motionPosePaletteEntryCount"] = motionManifest?.posePalette.count ?? 0
            payload["motionSourceMode"] = motionManifest?.sourceMode ?? motionManifest?.presentationMode ?? "none"
            payload["motionDirectChannelClipCount"] = motionManifest?.directChannelClipCount ?? 0
            payload["performerCostumeRoleCount"] = costumeProfile?.roleCount ?? 0
            payload["performerCostumeLabel"] = costumeProfile?.shortLabel as Any
            payload["performerBoneCount"] = boneProfile?.boneCount ?? 0
            payload["performerBoneLabel"] = boneProfile?.shortLabel as Any
            payload["performerMeshPartCount"] = meshProfile?.meshPartCount ?? 0
            payload["performerMeshJointCount"] = meshProfile?.jointCount ?? 0
            payload["performerMeshControlNodeCount"] = meshProfile?.controlNodeCount ?? 0
            payload["performerMeshFormulaCount"] = meshProfile?.formulaCount ?? 0
            payload["performerMeshPanelCount"] = meshProfile?.panelCount ?? 0
            payload["performerMeshNodeTransformCount"] = meshProfile?.nodeTransformCount ?? 0
            payload["performerMeshBindPoseCount"] = meshProfile?.bindPoseCount ?? 0
            payload["performerMeshAnchorRoleCount"] = meshProfile?.anchorRoleCount ?? 0
            payload["performerActualMeshCount"] = meshProfile?.actualMeshCount ?? 0
            payload["performerMeshLabel"] = meshProfile?.shortLabel as Any
            payload["performerMeshBindingLabel"] = meshProfile?.bindingShortLabel as Any
            payload["performerMeshBindPoseLabel"] = meshProfile?.bindPoseShortLabel as Any
            payload["performerMeshAnchorLabel"] = meshProfile?.anchorShortLabel as Any
            payload["performerActualMeshLabel"] = meshProfile?.actualMeshShortLabel as Any
            payload["performerActualMeshBandCount"] = meshProfile?.actualMeshDeformationBandCount ?? 0
            payload["performerHeadAccessoryMeshCount"] = meshProfile?.headAccessoryMeshCount ?? 0
            payload["performerHeadAccessoryMeshBandCount"] = meshProfile?.headAccessoryMeshBandCount ?? 0
            payload["performerActualMeshPlaybackMode"] = {
                guard let meshProfile else {
                    return "none"
                }
                if meshProfile.hasBandedActualMeshPlayback {
                    return meshProfile.hasAnchoredSkeleton ? "anchored-banded-native-deform" : "banded-native-deform"
                }
                if meshProfile.hasActualMeshPlayback {
                    return meshProfile.hasAnchoredSkeleton ? "anchored-single-mask-native-deform" : "single-mask-native-deform"
                }
                if meshProfile.hasBandedHeadAccessoryActualMeshPlayback {
                    return "head-anchored-band-accessory-native-deform"
                }
                if meshProfile.hasHeadAccessoryActualMeshPlayback {
                    return "head-anchored-accessory-native-deform"
                }
                return "none"
            }()
            payload["performerMaterialTextureCount"] = materialPack.authoredTextureCount
            payload["performerRigMode"] = {
                guard motionManifest != nil else {
                    return "none"
                }
                if meshProfile?.hasActualMeshPlayback == true,
                   meshProfile?.hasAuthoredBindPoses == true,
                   meshProfile?.hasDynamicBindings == true,
                   boneProfile != nil,
                   runtimeAssets.selectionModuleURL != nil,
                   materialPack.authoredTextureCount >= 5 {
                    if meshProfile?.hasBandedActualMeshPlayback == true {
                        if motionManifest?.usesDirectBinaryChannels == true {
                            return "rob-channel-bone-aware-authored-actual-mesh-band-rig"
                        }
                        return "bone-aware-authored-actual-mesh-band-rig"
                    }
                    if motionManifest?.usesDirectBinaryChannels == true {
                        return "rob-channel-bone-aware-authored-actual-mesh-rig"
                    }
                    return "bone-aware-authored-actual-mesh-rig"
                }
                if meshProfile?.hasHeadAccessoryActualMeshPlayback == true,
                   boneProfile != nil,
                   runtimeAssets.selectionModuleURL != nil,
                   !runtimeAssets.itemTextureURLs.isEmpty {
                    return "bone-aware-authored-module-item-head-accessory-rig"
                }
                if meshProfile?.hasAuthoredBindPoses == true,
                   meshProfile?.hasDynamicBindings == true,
                   boneProfile != nil,
                   runtimeAssets.selectionModuleURL != nil,
                   materialPack.authoredTextureCount >= 5 {
                    return "bone-aware-authored-mesh-bind-pose-rig"
                }
                if meshProfile?.hasDynamicBindings == true,
                   boneProfile != nil,
                   runtimeAssets.selectionModuleURL != nil,
                   materialPack.authoredTextureCount >= 5 {
                    return "bone-aware-authored-mesh-binding-rig"
                }
                if meshProfile?.hasAuthoredMeshPanels == true,
                   boneProfile != nil,
                   runtimeAssets.selectionModuleURL != nil,
                   materialPack.authoredTextureCount >= 5 {
                    return "bone-aware-authored-mesh-panel-rig"
                }
                if costumeProfile != nil && boneProfile != nil && runtimeAssets.selectionModuleURL != nil && !runtimeAssets.itemTextureURLs.isEmpty {
                    return "bone-aware-authored-module-item-costume"
                }
                if costumeProfile != nil && runtimeAssets.selectionModuleURL != nil && !runtimeAssets.itemTextureURLs.isEmpty {
                    return "authored-module-item-costume"
                }
                return "segmented-select-module"
            }()
            payload["gameplayCommonSpriteCount"] = runtimeAssets.gameplayCommonSpriteURLsByName.count
            payload["playfieldVisualMode"] = runtimeAssets.gameplayCommonSpriteURLsByName.isEmpty ? "vector-generic" : "authored-common-sprites"
            payload["audioProbeHeadline"] = payloadVisualSignature(from: song.audioProbe, fallbackSeed: "pv_\(song.songID)_audio").headline
            payload["audioProbeDetail"] = payloadVisualSignature(from: song.audioProbe, fallbackSeed: "pv_\(song.songID)_audio").detail
            payload["chartProbeHeadline"] = payloadVisualSignature(from: difficulty?.payloadProbe, fallbackSeed: difficulty?.chartPath ?? "chart").headline
            payload["chartProbeDetail"] = payloadVisualSignature(from: difficulty?.payloadProbe, fallbackSeed: difficulty?.chartPath ?? "chart").detail
            if let suspectedDataOffset = difficulty?.payloadProbe?.layout.suspectedDataOffset {
                payload["chartSuspectedDataOffset"] = suspectedDataOffset
            }
            try write(payload: payload, to: config.outputURL)
            return 0
        } catch {
            try? write(payload: ["error": error.localizedDescription], to: config.outputURL)
            return 1
        }
    }

    private static func loadCatalog() throws -> Catalog {
        if let runtimeCatalog = try RuntimeCatalogBuilder.makeCatalogIfPossible() {
            return runtimeCatalog
        }
        guard let url = Bundle.main.url(forResource: "catalog", withExtension: "json") else {
            throw NSError(domain: "HeadlessValidator", code: 1, userInfo: [NSLocalizedDescriptionKey: "catalog.json が見つかりません。"])
        }
        let data = try Data(contentsOf: url)
        return try JSONDecoder().decode(Catalog.self, from: data)
    }

    private static func resolveSong(in catalog: Catalog, songID: String?) -> SongSummary? {
        if let songID {
            return catalog.songs.first(where: { $0.songID == songID })
        }
        return catalog.songs.first
    }

    private static func resolveDifficulty(for song: SongSummary, key: String?) -> ChartDifficultySummary? {
        if let key, let difficulty = song.difficulties.first(where: { $0.key == key }) {
            return difficulty
        }
        return song.difficulties.first
    }

    private static func simulate(
        songID: String,
        difficulty: ChartDifficultySummary?,
        timeline: ChartTimeline,
        profile: ReplayProfile
    ) -> RunResult {
        var judgeTally = JudgeTally()
        var score = 0
        var combo = 0
        var maxCombo = 0
        var life = 100
        var grooveGauge = 0.0
        var groovePeak = 0.0
        let chanceMarker = timeline.markers.first(where: { $0.kind == .chanceTime })
        let chanceNotes = timeline.notes.filter { note in
            guard let chanceMarker else {
                return false
            }
            return note.timestamp >= chanceMarker.startTime && note.timestamp <= chanceMarker.endTime
        }
        let chanceTarget = max(6, chanceNotes.reduce(into: 0) { partialResult, note in
            partialResult += note.style == .tap ? 1 : 2
        })
        var chanceUnits = 0

        for note in timeline.notes {
            let judge: JudgeKind
            switch profile {
            case .manual, .autoPerfect:
                judge = .cool
            case .timingStress:
                switch note.id % 8 {
                case 0, 1, 2, 3:
                    judge = .cool
                case 4, 5:
                    judge = .fine
                case 6:
                    judge = .safe
                default:
                    judge = .sad
                }
            }

            judgeTally.increment(judge)
            score += judge.scoreDelta + note.style.scoreBonus + max(combo, 0) * 3
            combo = judge.comboKeepsGoing ? combo + 1 : 0
            maxCombo = max(maxCombo, combo)
            life = min(100, max(0, life + judge.lifeDelta))
            grooveGauge = min(1.0, max(0.0, grooveGauge + judge.grooveDelta * note.style.grooveFactor))
            groovePeak = max(groovePeak, grooveGauge)
            if let chanceMarker,
               note.timestamp >= chanceMarker.startTime,
               note.timestamp <= chanceMarker.endTime,
               judge.comboKeepsGoing {
                chanceUnits += note.style == .tap ? 1 : 2
            }
        }

        let weightedAccuracy = (
            Double(judgeTally.cool) * JudgeKind.cool.accuracyWeight +
            Double(judgeTally.fine) * JudgeKind.fine.accuracyWeight +
            Double(judgeTally.safe) * JudgeKind.safe.accuracyWeight +
            Double(judgeTally.sad) * JudgeKind.sad.accuracyWeight
        ) / Double(max(timeline.notes.count, 1))

        return RunResult(
            songID: songID,
            difficultyKey: difficulty?.key ?? timeline.difficultyKey,
            difficultyLabel: difficulty?.label ?? timeline.difficultyLabel,
            profile: profile,
            cleared: life > 0,
            score: score,
            maxCombo: maxCombo,
            remainingLife: life,
            noteCount: timeline.notes.count,
            accuracy: weightedAccuracy,
            judgeTally: judgeTally,
            specialNoteCount: timeline.notes.filter { $0.style != .tap }.count,
            sectionCount: timeline.markers.filter { $0.kind != .chanceTime }.count,
            voltagePeak: groovePeak,
            chanceSuccess: chanceTarget > 0 ? Double(chanceUnits) / Double(chanceTarget) >= 1.0 : false,
            finishedAt: .now
        )
    }

    private static func write(payload: [String: Any], to url: URL) throws {
        let data = try JSONSerialization.data(withJSONObject: payload, options: [.prettyPrinted, .sortedKeys])
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: url, options: .atomic)
    }
}

@main
struct ProjectDivaNativePrototypeApp: App {
    @StateObject private var store: CatalogStore
    @StateObject private var saveStore: SaveStore
    @StateObject private var runtime: GameRuntime
    private let validationConfig: ValidationRunConfig?
    private let playbackConfig: PlaybackLaunchConfig?

    init() {
        let validationConfig = ValidationRunConfig.fromArguments(ProcessInfo.processInfo.arguments)
        let playbackConfig = PlaybackLaunchConfig.fromArguments(ProcessInfo.processInfo.arguments)
        let catalogStore = CatalogStore()
        let saveStore = SaveStore(saveURLOverride: validationConfig?.saveURL)
        if let validationConfig {
            Darwin.exit(HeadlessValidator.run(config: validationConfig, saveStore: saveStore))
        }
        self.validationConfig = validationConfig
        self.playbackConfig = playbackConfig
        _store = StateObject(wrappedValue: catalogStore)
        _saveStore = StateObject(wrappedValue: saveStore)
        _runtime = StateObject(wrappedValue: GameRuntime(saveStore: saveStore))
    }

    var body: some Scene {
        WindowGroup("Project DIVA Native Prototype") {
            RootHostView(validationConfig: validationConfig, playbackConfig: playbackConfig)
                .environmentObject(store)
                .environmentObject(saveStore)
                .environmentObject(runtime)
                .frame(minWidth: 1200, minHeight: 760)
        }
        .windowResizability(.contentSize)
    }
}

struct RootHostView: View {
    let validationConfig: ValidationRunConfig?
    let playbackConfig: PlaybackLaunchConfig?

    var body: some View {
        Group {
            if let validationConfig {
                ValidationRunnerView(config: validationConfig)
            } else {
                RootView(playbackConfig: playbackConfig)
            }
        }
    }
}

struct RootView: View {
    @EnvironmentObject private var store: CatalogStore
    let playbackConfig: PlaybackLaunchConfig?

    var body: some View {
        DivaBootSliceRoot(
            catalog: store.catalog,
            errorMessage: store.errorMessage,
            playbackConfig: playbackConfig
        )
    }
}

struct ArchiveExplorerView: View {
    let catalog: Catalog

    @State private var selection: String? = "overview"
    @State private var searchText = ""

    var body: some View {
        NavigationSplitView {
            List(selection: $selection) {
                Section("Status") {
                    Label("Overview", systemImage: "gauge.with.dots.needle.67percent")
                        .tag("overview")
                }

                Section("Songs") {
                    ForEach(filteredSongs(in: catalog)) { song in
                        SongRow(song: song)
                            .tag("song:\(song.songID)")
                    }
                }

                Section("Archives") {
                    ForEach(catalog.archives) { archive in
                        Label(archive.name, systemImage: "shippingbox")
                            .tag("archive:\(archive.id)")
                    }
                }
            }
            .listStyle(.sidebar)
            .navigationTitle("Native Port")
            .searchable(text: $searchText, prompt: "PV ID or asset path")
        } detail: {
            DetailPane(catalog: catalog, selection: selection ?? "overview")
                .background(
                    LinearGradient(
                        colors: [
                            Color(red: 0.08, green: 0.11, blue: 0.17),
                            Color(red: 0.03, green: 0.05, blue: 0.08),
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
        }
    }

    private func filteredSongs(in catalog: Catalog) -> [SongSummary] {
        guard !searchText.isEmpty else {
            return catalog.songs
        }

        let needle = searchText.lowercased()
        return catalog.songs.filter { song in
            if song.songID.contains(needle) {
                return true
            }
            if let audioPath = song.audioPath, audioPath.lowercased().contains(needle) {
                return true
            }
            return song.representativePaths.contains { $0.lowercased().contains(needle) }
        }
    }
}

struct ValidationRunnerView: View {
    let config: ValidationRunConfig

    @EnvironmentObject private var store: CatalogStore
    @EnvironmentObject private var saveStore: SaveStore
    @EnvironmentObject private var runtime: GameRuntime
    @State private var didStart = false
    @State private var didFinish = false
    @State private var statusText = "Waiting for catalog"

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Headless Validation")
                .font(.title2.bold())
            Text(statusText)
                .font(.system(.body, design: .monospaced))
            if let result = runtime.lastResult {
                Text("PV \(result.songID) \(result.difficultyLabel) \(result.verdictLabel) score=\(result.score)")
                    .font(.system(.body, design: .monospaced))
            }
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .task(id: store.catalog?.source ?? "catalog-loading") {
            startIfPossible()
        }
        .task(id: runtime.playbackState.rawValue) {
            finishIfPossible()
        }
        .task {
            try? await Task.sleep(for: .seconds(45))
            await MainActor.run {
                if !didFinish {
                    statusText = "Validation timed out"
                    writeAndTerminate(["error": "validation timed out", "lastEvent": runtime.lastEvent])
                }
            }
        }
    }

    @MainActor
    private func startIfPossible() {
        guard !didStart, let catalog = store.catalog else {
            return
        }

        let song = if let songID = config.songID {
            catalog.songs.first(where: { $0.songID == songID })
        } else {
            catalog.songs.first
        }

        guard let song else {
            statusText = "Validation failed: song not found"
            writeAndTerminate(["error": "song not found"])
            return
        }

        if let difficultyKey = config.difficultyKey {
            let difficulty = song.difficulties.first(where: { $0.key == difficultyKey })
            runtime.selectDifficulty(difficulty, for: song)
        } else {
            runtime.selectDifficulty(song.difficulties.first, for: song)
        }

        runtime.runReplayValidation(for: song, profile: config.profile)
        didStart = true
        statusText = "Running \(config.profile.label) for PV \(song.songID)"
    }

    @MainActor
    private func finishIfPossible() {
        guard didStart, !didFinish, runtime.playbackState == .finished else {
            return
        }
        didFinish = true
        statusText = "Validation finished"

        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601

        if let result = runtime.lastResult,
           let data = try? encoder.encode(result),
           let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            var payload = object
            payload["recentResultCount"] = saveStore.recentResults.count
            payload["bestScoreForSong"] = saveStore.bestScore(for: result.songID)
            writeAndTerminate(payload)
            return
        }

        writeAndTerminate(["error": "validation finished without result"])
    }

    @MainActor
    private func writeAndTerminate(_ payload: [String: Any]) {
        do {
            let data = try JSONSerialization.data(withJSONObject: payload, options: [.prettyPrinted, .sortedKeys])
            try FileManager.default.createDirectory(at: config.outputURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try data.write(to: config.outputURL, options: .atomic)
        } catch {
            NSLog("ValidationRunner failed to write output: %@", error.localizedDescription)
        }
        NSApplication.shared.terminate(nil)
    }
}

struct SongRow: View {
    let song: SongSummary

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text("PV \(song.songID)")
                    .font(.headline)
                Text("\(song.assetCount) assets")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            if song.audioPath != nil {
                Image(systemName: "waveform")
                    .foregroundStyle(.mint)
            }
        }
    }
}

struct DetailPane: View {
    let catalog: Catalog
    let selection: String

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                if selection == "overview" {
                    OverviewView(catalog: catalog)
                } else if selection.hasPrefix("song:") {
                    let songID = String(selection.dropFirst("song:".count))
                    if let song = catalog.songs.first(where: { $0.songID == songID }) {
                        SongDetailView(song: song)
                    } else {
                        Text("選択した PV が見つかりません。")
                            .foregroundStyle(.white)
                    }
                } else if selection.hasPrefix("archive:") {
                    let archiveName = String(selection.dropFirst("archive:".count))
                    if let archive = catalog.archives.first(where: { $0.name == archiveName }) {
                        ArchiveDetailView(archive: archive)
                    } else {
                        Text("選択した archive が見つかりません。")
                            .foregroundStyle(.white)
                    }
                }
            }
            .padding(28)
        }
    }
}

struct OverviewView: View {
    let catalog: Catalog
    @EnvironmentObject private var saveStore: SaveStore

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            Text("Project DIVA Native Prototype")
                .font(.system(size: 34, weight: .bold, design: .rounded))
                .foregroundStyle(.white)

            Text("Windows 実行ファイルのラップではなく、ネイティブ再実装へ進むための最初の実働バイナリです。")
                .font(.title3)
                .foregroundStyle(.white.opacity(0.78))

            CodeLine(text: "Source: \(catalog.source)")

            HStack(spacing: 16) {
                MetricCard(title: "Indexed Assets", value: catalog.totals.fileCount.formatted(), color: .cyan)
                MetricCard(title: "Detected PV IDs", value: catalog.totals.songCount.formatted(), color: .pink)
                MetricCard(title: "Archives", value: catalog.totals.archiveCount.formatted(), color: .mint)
                MetricCard(title: "DB Payloads", value: catalog.databaseAssets.count.formatted(), color: .orange)
            }

            RuntimeStatusPanel()

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Save Snapshot", subtitle: "Persisted in Application Support")
                CodeLine(text: "Preferred Input: \(saveStore.settings.preferredInput)")
                CodeLine(text: "Last Song: \(saveStore.settings.lastSongID ?? "none")")
                CodeLine(text: "Cleared Songs: \(saveStore.clearedSongs.count) / High Scores: \(saveStore.highScores.count)")
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Recent Runs", subtitle: "Persisted native runtime results")
                if saveStore.recentResults.isEmpty {
                    CodeLine(text: "まだ保存済みランはありません。Song detail で 1 曲完走するとここに追加されます。")
                } else {
                    ForEach(Array(saveStore.recentResults.prefix(5))) { result in
                        CodeLine(
                            text: "PV \(result.songID)  \(result.difficultyLabel)  \(result.verdictLabel)  score=\(result.score)  acc=\(Int(result.accuracy * 100))%  combo=\(result.maxCombo)  mode=\(result.profile.label)"
                        )
                    }
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Top Extensions", subtitle: catalog.generatedAt)
                FlowGrid(items: catalog.totals.topExtensions) { item in
                    CapsuleBadge(label: "\(item.name)  \(item.count)")
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Database Payloads", subtitle: "game_db / pv_db / module_info / timing adjust variants")
                if catalog.databaseAssets.isEmpty {
                    CodeLine(text: "interesting database payloads were not detected in the current catalog")
                } else {
                    ForEach(catalog.databaseAssets) { asset in
                        let preferred = asset.variants.first
                        CodeLine(
                            text: "\(asset.name)  canonical=\(asset.canonicalPath)  variants=\(asset.variants.count)  preferred=\(preferred?.platform ?? "n/a")  size=\(preferred?.storedSize ?? 0)B"
                        )
                    }
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Boot Slice Assets", subtitle: "company logo / opening movie / boot audio")
                if (catalog.bootAssets ?? []).isEmpty {
                    CodeLine(text: "boot slice assets were not detected in the current catalog")
                } else {
                    ForEach(catalog.bootAssets ?? []) { asset in
                        CodeLine(
                            text: "\(asset.label)  \(asset.archiveName)  \(asset.path)  size=\(asset.storedSize)B"
                        )
                    }
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Reimplementation Track", subtitle: "Next native milestones")
                RoadmapRow(title: "Asset IO", detail: "CPK reader を Swift 側へ移植し、暗号化/圧縮層を剥がす。")
                RoadmapRow(title: "Timing System", detail: "DSC 解析と譜面タイムライン再生をネイティブ化する。")
                RoadmapRow(title: "Renderer", detail: "2D/3D パイプラインを Metal で段階移植する。")
                RoadmapRow(title: "Audio", detail: "BGM と SE の同期再生を AVAudioEngine で固める。")
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Archive Snapshot", subtitle: "Bundled manifests")
                ForEach(catalog.archives) { archive in
                    ArchiveStrip(archive: archive)
                }
            }
        }
    }
}

struct SongDetailView: View {
    let song: SongSummary

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("PV \(song.songID)")
                        .font(.system(size: 34, weight: .bold, design: .rounded))
                        .foregroundStyle(.white)
                    Text("macOS ネイティブ描画プレビューと、逆解析済みアセット参照の要約です。")
                        .foregroundStyle(.white.opacity(0.76))
                }
                Spacer()
                MetricCard(title: "Related Assets", value: song.assetCount.formatted(), color: .orange)
                    .frame(width: 200)
            }

            RhythmPreview(songID: song.songID)
                .frame(height: 320)

            RuntimePlayPanel(song: song)

            HStack(alignment: .top, spacing: 16) {
                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "Chart Set", subtitle: "Detected DSC paths")
                    if song.difficulties.isEmpty {
                        Text("manifest から難易度セットはまだ解決されていません。")
                            .foregroundStyle(.white.opacity(0.72))
                    } else {
                        FlowGrid(items: song.difficulties) { item in
                            CapsuleBadge(label: "\(item.label)  \(item.key)")
                        }
                    }
                }

                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "Subsystem Mix", subtitle: "Detected from file paths")
                    FlowGrid(items: song.categories) { item in
                        CapsuleBadge(label: "\(item.name)  \(item.count)")
                    }
                }

                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "Archive Hits", subtitle: "Where this PV appears")
                    FlowGrid(items: song.archiveHits) { item in
                        CapsuleBadge(label: "\(item.name)  \(item.count)")
                    }
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Audio Payload Probe", subtitle: song.audioPath ?? "audio path not resolved")
                if let probe = song.audioProbe {
                    FlowGrid(items: probeBadges(for: probe)) { item in
                        CapsuleBadge(label: item.name)
                    }
                    CodeLine(text: "Resolved Offset: 0x\(String(probe.fileOffset, radix: 16, uppercase: true))")
                    CodeLine(text: "Raw TOC Offset: 0x\(String(probe.rawFileOffset, radix: 16, uppercase: true)) (\(probe.offsetMode))")
                    CodeLine(text: "Stored Size: \(probe.storedSize) bytes")
                    CodeLine(text: "Extract Size: \(probe.extractSize) bytes")
                    CodeLine(text: String(format: "Sample Entropy: %.4f bits/byte", probe.sampleEntropy))
                    if let expectedMagic = probe.expectedMagic {
                        CodeLine(text: "Expected Magic: \(expectedMagic)")
                    }
                    CodeLine(text: "Raw Header: \(probe.rawHeaderHex)")
                    CodeLine(text: "ASCII Preview: \(probe.asciiPreview)")
                    ForEach(layoutLines(for: probe), id: \.self) { line in
                        CodeLine(text: line)
                    }
                    Text(probe.note)
                        .font(.callout)
                        .foregroundStyle(.white.opacity(0.82))
                } else {
                    Text("audio probe はまだ生成されていません。")
                        .foregroundStyle(.white.opacity(0.72))
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Audio Variants", subtitle: "Canonical payload-path candidates")
                if song.audioVariants.isEmpty {
                    Text("audio payload variant はまだ見つかっていません。")
                        .foregroundStyle(.white.opacity(0.72))
                } else {
                    ForEach(song.audioVariants) { variant in
                        CodeLine(
                            text: "\(variant.platform)  \(variant.archiveName)  \(variant.path)  size=\(variant.storedSize)B  offset=0x\(String(variant.fileOffset, radix: 16, uppercase: true))"
                        )
                    }
                }
            }

            if !song.difficulties.isEmpty {
                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "Chart Payload Probes", subtitle: "DSC header/layout fingerprints per difficulty")
                    ForEach(song.difficulties) { difficulty in
                        CodeLine(text: "\(difficulty.label)  size=\(difficulty.storedSize)B  variants=\(difficulty.variantPaths.count)  path=\(difficulty.chartPath)")
                        if let probe = difficulty.payloadProbe {
                            ForEach(layoutLines(for: probe), id: \.self) { line in
                                CodeLine(text: "  \(line)")
                            }
                        }
                    }
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Decode Pipeline Hypothesis", subtitle: "Static request/payload mapping from current reverse engineering")
                if let probe = song.audioProbe {
                    ForEach(decodePipelineLines(for: probe), id: \.self) { line in
                        CodeLine(text: line)
                    }
                } else {
                    Text("payload state への写像は audio probe 解決後に表示します。")
                        .foregroundStyle(.white.opacity(0.72))
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Representative Paths", subtitle: song.audioPath ?? "audio path not resolved")
                ForEach(song.representativePaths, id: \.self) { path in
                    CodeLine(text: path)
                }
            }

            if !song.difficulties.isEmpty {
                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "Chart Paths", subtitle: "Actual difficulty filenames from archive TOC")
                    ForEach(song.difficulties) { difficulty in
                        CodeLine(text: "\(difficulty.label): \(difficulty.chartPath)")
                    }
                }
            }
        }
    }

    private func probeBadges(for probe: AssetProbe) -> [NamedCount] {
        var badges = [
            NamedCount(name: probe.matchesExpectedMagic ? "magic match" : "magic mismatch", count: 1),
            NamedCount(name: "header \(probe.rawHeaderHex.split(separator: " ").count)B", count: 1),
            NamedCount(name: probe.offsetMode, count: 1),
        ]
        if probe.expectedMagic == nil {
            badges.append(NamedCount(name: "unknown signature", count: 1))
        }
        return badges
    }

    private func layoutLines(for probe: AssetProbe) -> [String] {
        var lines = [
            "Layout Scan: \(probe.layout.scanLength)B / leading data \(probe.layout.leadingDataBytes)B / non-zero ranges \(probe.layout.nonZeroRangeCount)",
            "Largest Non-Zero Range: \(probe.layout.largestNonZeroRange)B / Longest Zero Run: \(probe.layout.longestZeroRunLength)B",
        ]
        if let suspectedDataOffset = probe.layout.suspectedDataOffset {
            lines.append("Suspected Data Offset: 0x\(String(suspectedDataOffset, radix: 16, uppercase: true))")
        }
        if let zeroOffset = probe.layout.longestZeroRunOffset {
            lines.append("Longest Zero Run Offset: 0x\(String(zeroOffset, radix: 16, uppercase: true))")
        }
        lines.append("Layout Note: \(probe.layout.note)")
        return lines
    }

    private func decodePipelineLines(for probe: AssetProbe) -> [String] {
        let windowsPath = probe.path.replacingOccurrences(of: "/", with: "\\")
        return [
            "request + 0x188 rawInput ~= \(probe.path)",
            "request + 0x198 normalized ~= \(windowsPath)",
            "request + 0x1b0 selectedPath ~= resolver-chosen primary/alternate path token",
            "request + 0x1c8 backendContext ~= primary/alternate locator handle",
            "request + 0x1d0 contributes to payload state + 0x50",
            "payload state + 0x50 readOffset ~= 0x\(String(probe.fileOffset, radix: 16, uppercase: true))",
            "payload state + 0x78 backendContext ~= request + 0x1c8",
            "payload state + 0x40 bound / size is unresolved without runtime request context",
            "request + 0x128 interface carries callbacks at +0x30/+0x38/+0x48/+0x50/+0x58/+0x68/+0x88",
            "payload state + 0x8C mode and +0x10 decoder object are chosen after request + 0x1DC codecKind lookup",
            "post-read pipeline: optional callback -> optional CRC -> optional decode / decompress",
        ]
    }
}

struct ArchiveDetailView: View {
    let archive: ArchiveSummary

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            HStack {
                VStack(alignment: .leading, spacing: 8) {
                    Text(archive.name)
                        .font(.system(size: 32, weight: .bold, design: .rounded))
                        .foregroundStyle(.white)
                    Text("Manifest-first analysis view")
                        .foregroundStyle(.white.opacity(0.76))
                }
                Spacer()
                MetricCard(title: "Files", value: archive.fileCount.formatted(), color: .purple)
                    .frame(width: 180)
                MetricCard(title: "Bytes", value: ByteCountFormatter.string(fromByteCount: Int64(archive.totalBytes), countStyle: .file), color: .cyan)
                    .frame(width: 180)
            }

            HStack(alignment: .top, spacing: 16) {
                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "CPK Config", subtitle: "Header / analyzer fields")
                    ForEach(archive.metadata) { item in
                        CodeLine(text: "\(item.name): \(item.value)")
                    }
                }

                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "Top Extensions", subtitle: "By file count")
                    FlowGrid(items: archive.topExtensions) { item in
                        CapsuleBadge(label: "\(item.name)  \(item.count)")
                    }
                }

                VStack(alignment: .leading, spacing: 14) {
                    SectionHeader(title: "Top Directories", subtitle: "By file count")
                    FlowGrid(items: archive.topDirectories) { item in
                        CapsuleBadge(label: "\(item.name)  \(item.count)")
                    }
                }
            }

            VStack(alignment: .leading, spacing: 14) {
                SectionHeader(title: "Representative Paths", subtitle: "First indexed entries")
                ForEach(archive.representativePaths, id: \.self) { path in
                    CodeLine(text: path)
                }
            }
        }
    }
}

struct RhythmPreview: View {
    let songID: String

    private var notes: [PreviewNote] {
        var generator = SeededGenerator(seed: UInt64(songID) ?? 1)
        return (0..<32).map { index in
            PreviewNote(
                lane: Int.random(in: 0..<4, using: &generator),
                beat: Double(index) * 0.55 + Double.random(in: 0.0...0.18, using: &generator),
                accent: Bool.random(using: &generator)
            )
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader(title: "Native Rhythm Lane", subtitle: "Deterministic visual stub derived from PV ID")

            TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                Canvas { context, size in
                    let laneWidth = size.width / 4.0
                    let cycle = timeline.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 6.0)

                    context.fill(Path(CGRect(origin: .zero, size: size)), with: .linearGradient(
                        Gradient(colors: [
                            Color(red: 0.03, green: 0.04, blue: 0.08),
                            Color(red: 0.11, green: 0.08, blue: 0.17),
                        ]),
                        startPoint: .zero,
                        endPoint: CGPoint(x: size.width, y: size.height)
                    ))

                    for lane in 0..<4 {
                        let rect = CGRect(x: CGFloat(lane) * laneWidth + 4, y: 8, width: laneWidth - 8, height: size.height - 16)
                        let path = Path(roundedRect: rect, cornerRadius: 18)
                        context.fill(path, with: .color(Color.white.opacity(lane.isMultiple(of: 2) ? 0.08 : 0.04)))
                    }

                    let hitLineY = size.height - 62
                    context.fill(Path(CGRect(x: 18, y: hitLineY, width: size.width - 36, height: 4)), with: .color(.white.opacity(0.92)))

                    for note in notes {
                        let travel = ((note.beat - cycle) / 3.0).truncatingRemainder(dividingBy: 1.2)
                        let normalized = travel < 0 ? travel + 1.2 : travel
                        let y = hitLineY - CGFloat(normalized) * (size.height - 112)
                        let x = CGFloat(note.lane) * laneWidth + laneWidth / 2
                        let rect = CGRect(x: x - 18, y: y - 18, width: 36, height: 36)
                        let color = note.accent ? Color.pink : Color.cyan
                        context.fill(Path(ellipseIn: rect), with: .color(color))
                        context.stroke(Path(ellipseIn: rect), with: .color(.white.opacity(0.85)), lineWidth: 2)
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 24))
            .overlay(
                RoundedRectangle(cornerRadius: 24)
                    .stroke(Color.white.opacity(0.15), lineWidth: 1)
            )
        }
    }
}

struct PreviewNote {
    let lane: Int
    let beat: Double
    let accent: Bool
}

struct SeededGenerator: RandomNumberGenerator {
    private var state: UInt64

    init(seed: UInt64) {
        self.state = seed == 0 ? 0xD1FA1234 : seed
    }

    mutating func next() -> UInt64 {
        state = 6364136223846793005 &* state &+ 1442695040888963407
        return state
    }
}

struct MetricCard: View {
    let title: String
    let value: String
    let color: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title.uppercased())
                .font(.caption.weight(.semibold))
                .foregroundStyle(.white.opacity(0.7))
            Text(value)
                .font(.system(size: 28, weight: .bold, design: .rounded))
                .foregroundStyle(.white)
            RoundedRectangle(cornerRadius: 4)
                .fill(color)
                .frame(width: 72, height: 6)
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 22)
                .fill(Color.white.opacity(0.08))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 22)
                .stroke(Color.white.opacity(0.12), lineWidth: 1)
        )
    }
}

struct ArchiveStrip: View {
    let archive: ArchiveSummary

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(archive.name)
                    .font(.headline)
                    .foregroundStyle(.white)
                Spacer()
                Text("\(archive.fileCount.formatted()) files")
                    .foregroundStyle(.white.opacity(0.75))
            }
            FlowGrid(items: archive.topExtensions.prefix(5).map { $0 }) { item in
                CapsuleBadge(label: "\(item.name)  \(item.count)")
            }
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 20)
                .fill(Color.white.opacity(0.06))
        )
    }
}

struct SectionHeader: View {
    let title: String
    let subtitle: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.title3.weight(.bold))
                .foregroundStyle(.white)
            Text(subtitle)
                .font(.caption)
                .foregroundStyle(.white.opacity(0.68))
        }
    }
}

struct RoadmapRow: View {
    let title: String
    let detail: String

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Circle()
                .fill(Color.cyan)
                .frame(width: 10, height: 10)
                .padding(.top, 6)
            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                    .foregroundStyle(.white)
                    .font(.headline)
                Text(detail)
                    .foregroundStyle(.white.opacity(0.72))
            }
        }
    }
}

struct CapsuleBadge: View {
    let label: String

    var body: some View {
        Text(label)
            .font(.subheadline.weight(.medium))
            .foregroundStyle(.white)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                Capsule()
                    .fill(Color.white.opacity(0.08))
            )
    }
}

struct CodeLine: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(.body, design: .monospaced))
            .foregroundStyle(.white.opacity(0.9))
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(12)
            .background(
                RoundedRectangle(cornerRadius: 14)
                    .fill(Color.black.opacity(0.22))
            )
    }
}

struct FlowGrid<Item: Identifiable, Badge: View>: View {
    let items: [Item]
    let badge: (Item) -> Badge

    init(items: [Item], @ViewBuilder badge: @escaping (Item) -> Badge) {
        self.items = items
        self.badge = badge
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            let rows = stride(from: 0, to: items.count, by: 3).map {
                Array(items[$0 ..< min($0 + 3, items.count)])
            }
            ForEach(Array(rows.enumerated()), id: \.offset) { entry in
                let row = entry.element
                HStack(alignment: .top, spacing: 10) {
                    ForEach(row) { item in
                        badge(item)
                    }
                    Spacer(minLength: 0)
                }
            }
        }
    }
}
