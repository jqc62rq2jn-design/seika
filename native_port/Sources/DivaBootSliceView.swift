import AppKit
import AVFoundation
import AVKit
import SwiftUI
import Foundation

private let divaPlaybackMonitorEnabled = ProcessInfo.processInfo.environment["DIVA_PLAYBACK_MONITOR"] == "1"

private func divaMonitorLog(_ message: String) {
    guard divaPlaybackMonitorEnabled else {
        return
    }
    let timestamp = ISO8601DateFormatter().string(from: Date())
    let line = "[\(timestamp)] [DivaPlaybackMonitor] \(message)\n"
    NSLog("%@", line)
    if let data = line.data(using: .utf8) {
        do {
            if FileManager.default.fileExists(atPath: "/tmp/diva_playback_monitor.log") == false {
                FileManager.default.createFile(atPath: "/tmp/diva_playback_monitor.log", contents: nil)
            }
            let fileHandle = try FileHandle(forWritingTo: URL(fileURLWithPath: "/tmp/diva_playback_monitor.log"))
            if #available(macOS 10.15, *) {
                try fileHandle.seekToEnd()
                try fileHandle.write(contentsOf: data)
            } else {
                fileHandle.seekToEndOfFile()
                fileHandle.write(data)
            }
        } catch {
            // best effort only
        }
        FileHandle.standardError.write(data)
        FileHandle.standardOutput.write(data)
    }
}

private enum DivaSlicePhase: String {
    case segaLogo
    case opening
    case title
    case mainMenu
    case songSelect
    case stageIntro
    case stage
    case result
    case archiveLab
}

private struct DivaSongProfile {
    let title: String
    let subtitle: String
    let tagline: String
    let accent: Color
    let secondary: Color
    let tertiary: Color
    let noteGlow: Color

    static let weekenderGirl = DivaSongProfile(
        title: "Weekender Girl",
        subtitle: "kz(livetune) x Hachioji-P",
        tagline: "neon runway / future pop / PV 626",
        accent: Color(red: 1.0, green: 0.38, blue: 0.68),
        secondary: Color(red: 0.12, green: 0.86, blue: 0.96),
        tertiary: Color(red: 1.0, green: 0.82, blue: 0.32),
        noteGlow: Color(red: 0.7, green: 0.93, blue: 1.0)
    )
}

private enum BootSliceCommand {
    case up
    case down
    case left
    case right
    case confirm
    case cancel
}

private enum MainMenuSelection: Int, CaseIterable {
    case gameStart
    case archiveLab
    case title
}

private enum SongSelectActionSelection: Int, CaseIterable {
    case start
    case archiveLab
    case back
}

private enum ResultActionSelection: Int, CaseIterable {
    case retry
    case songSelect
    case title
    case archiveLab
}

private let nativeDebugMainMenuSelections: [MainMenuSelection] = [.gameStart, .archiveLab, .title]
private let nativeReleaseMainMenuSelections: [MainMenuSelection] = [.gameStart, .title]
private let nativeDebugSongSelectActions: [SongSelectActionSelection] = [.start, .archiveLab, .back]
private let nativeReleaseSongSelectActions: [SongSelectActionSelection] = [.start, .back]
private let nativeDebugResultActions: [ResultActionSelection] = [.retry, .songSelect, .title, .archiveLab]
private let nativeReleaseResultActions: [ResultActionSelection] = [.retry, .songSelect, .title]

private struct InputGuideItem: Identifiable {
    let label: String
    let detail: String

    var id: String { "\(label)-\(detail)" }
}

final class NativeArtworkLoader: ObservableObject {
    @Published var image: NSImage?
    private static let cache = NSCache<NSURL, NSImage>()

    init(url: URL?) {
        guard let url else {
            return
        }

        let cacheKey = url as NSURL
        if let cached = Self.cache.object(forKey: cacheKey) {
            image = cached
            return
        }

        guard let loaded = Self.loadImage(url: url) else {
            return
        }

        Self.cache.setObject(loaded, forKey: cacheKey)
        image = loaded
    }

    private static func loadImage(url: URL) -> NSImage? {
        guard let image = NSImage(contentsOf: url) else {
            return nil
        }

        let fileName = url.lastPathComponent.lowercased()
        if fileName.contains("select_module") {
            return preprocessSelectionModule(image)
        }
        if fileName.contains("thumb_alt") || (fileName.contains("thumb") && !fileName.contains("module")) {
            return preprocessThumbnailSprite(image)
        }
        return image
    }

    private static func preprocessSelectionModule(_ image: NSImage) -> NSImage? {
        preprocessRotatedMattedSprite(image)
    }

    private static func preprocessThumbnailSprite(_ image: NSImage) -> NSImage? {
        preprocessRotatedMattedSprite(image)
    }

    private static func preprocessRotatedMattedSprite(_ image: NSImage) -> NSImage? {
        let rotated = rotate180(image)
        guard let bitmap = bitmapRep(from: rotated) else {
            return rotated
        }

        if let bitmapData = bitmap.bitmapData {
            for y in 0..<bitmap.pixelsHigh {
                for x in 0..<bitmap.pixelsWide {
                    let offset = y * bitmap.bytesPerRow + x * 4
                    let red = Double(bitmapData[offset]) / 255.0
                    let green = Double(bitmapData[offset + 1]) / 255.0
                    let blue = Double(bitmapData[offset + 2]) / 255.0
                    let alpha = maskAlphaForMattedSprite(red: red, green: green, blue: blue)
                    if alpha == 0 {
                        bitmapData[offset] = 0
                        bitmapData[offset + 1] = 0
                        bitmapData[offset + 2] = 0
                        bitmapData[offset + 3] = 0
                    } else if alpha < 1 {
                        bitmapData[offset + 3] = UInt8((alpha * 255).rounded())
                    }
                }
            }
        }

        let processed = NSImage(size: rotated.size)
        processed.addRepresentation(bitmap)
        return processed
    }

    private static func maskAlphaForMattedSprite(red: Double, green: Double, blue: Double) -> Double {
        let greenBackdrop = green > 0.56 && red < 0.35 && blue < 0.74 && (green - max(red, blue)) > 0.12
        let blueBackdrop = blue > 0.34 && red < 0.2 && green < 0.32 && (blue - max(red, green)) > 0.08
        if greenBackdrop || blueBackdrop {
            return 0
        }

        let edgeSpill = green > 0.42 && red < 0.46 && blue < 0.82 && (green - red) > 0.08
        if edgeSpill {
            return max(0.0, min(1.0, 1.0 - (green - red) * 1.8))
        }

        return 1.0
    }

    private static func rotate180(_ image: NSImage) -> NSImage {
        let rotated = NSImage(size: image.size)
        rotated.lockFocus()
        let transform = NSAffineTransform()
        transform.translateX(by: image.size.width, yBy: image.size.height)
        transform.rotate(byDegrees: 180)
        transform.concat()
        image.draw(
            in: NSRect(origin: .zero, size: image.size),
            from: NSRect(origin: .zero, size: image.size),
            operation: .copy,
            fraction: 1.0
        )
        rotated.unlockFocus()
        return rotated
    }

    private static func bitmapRep(from image: NSImage) -> NSBitmapImageRep? {
        let width = max(Int(image.size.width.rounded(.up)), 1)
        let height = max(Int(image.size.height.rounded(.up)), 1)
        guard let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil,
            pixelsWide: width,
            pixelsHigh: height,
            bitsPerSample: 8,
            samplesPerPixel: 4,
            hasAlpha: true,
            isPlanar: false,
            colorSpaceName: .deviceRGB,
            bytesPerRow: 0,
            bitsPerPixel: 0
        ) else {
            return nil
        }

        bitmap.size = image.size
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        image.draw(
            in: NSRect(origin: .zero, size: image.size),
            from: NSRect(origin: .zero, size: image.size),
            operation: .copy,
            fraction: 1.0
        )
        NSGraphicsContext.restoreGraphicsState()
        return bitmap
    }
}

struct NativeArtworkSurface: View {
    @StateObject private var loader: NativeArtworkLoader
    let fallbackGradient: LinearGradient
    let opacity: Double
    let contentMode: ContentMode

    init(url: URL?, fallbackGradient: LinearGradient, opacity: Double = 1.0, contentMode: ContentMode = .fill) {
        _loader = StateObject(wrappedValue: NativeArtworkLoader(url: url))
        self.fallbackGradient = fallbackGradient
        self.opacity = opacity
        self.contentMode = contentMode
    }

    var body: some View {
        Group {
            if let image = loader.image {
                Image(nsImage: image)
                    .resizable()
                    .aspectRatio(contentMode: contentMode)
            } else {
                Rectangle()
                    .fill(fallbackGradient)
            }
        }
        .opacity(opacity)
    }
}

private final class NativeVideoController: ObservableObject {
    let player: AVPlayer
    private let looper: AVPlayerLooper?

    init(url: URL, isMuted: Bool, loops: Bool) {
        if loops {
            let item = AVPlayerItem(url: url)
            let queuePlayer = AVQueuePlayer()
            queuePlayer.isMuted = isMuted
            queuePlayer.actionAtItemEnd = .none
            player = queuePlayer
            looper = AVPlayerLooper(player: queuePlayer, templateItem: item)
        } else {
            let player = AVPlayer(url: url)
            player.isMuted = isMuted
            player.actionAtItemEnd = .pause
            self.player = player
            looper = nil
        }
    }

    func play() {
        player.play()
    }

    func pause() {
        player.pause()
    }
}

private struct NativeVideoPlayerView: NSViewRepresentable {
    let player: AVPlayer

    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .none
        view.videoGravity = .resizeAspectFill
        view.showsFullScreenToggleButton = false
        view.player = player
        return view
    }

    func updateNSView(_ nsView: AVPlayerView, context: Context) {
        nsView.player = player
    }
}

private struct NativeVideoSurface: View {
    @StateObject private var controller: NativeVideoController

    init(url: URL, isMuted: Bool = false, loops: Bool = true) {
        _controller = StateObject(wrappedValue: NativeVideoController(url: url, isMuted: isMuted, loops: loops))
    }

    var body: some View {
        NativeVideoPlayerView(player: controller.player)
            .onAppear {
                controller.play()
            }
            .onDisappear {
                controller.pause()
            }
    }
}

private final class NativeAudioController: ObservableObject {
    private let player: AVAudioPlayer?

    init(url: URL, volume: Float, loops: Bool) {
        do {
            let player = try AVAudioPlayer(contentsOf: url)
            player.numberOfLoops = loops ? -1 : 0
            player.volume = volume
            player.prepareToPlay()
            self.player = player
        } catch {
            NSLog("NativeAudioController failed to load %@: %@", url.lastPathComponent, error.localizedDescription)
            self.player = nil
        }
    }

    func play() {
        guard let player else {
            return
        }
        if !player.isPlaying {
            player.play()
        }
    }

    func stop() {
        guard let player else {
            return
        }
        player.stop()
        player.currentTime = 0
    }
}

private struct NativeAudioSurface: View {
    @StateObject private var controller: NativeAudioController

    init(url: URL, volume: Float = 0.62, loops: Bool = true) {
        _controller = StateObject(wrappedValue: NativeAudioController(url: url, volume: volume, loops: loops))
    }

    var body: some View {
        Color.clear
            .frame(width: 1, height: 1)
            .onAppear {
                controller.play()
            }
            .onDisappear {
                controller.stop()
            }
    }
}

private func isNativeVideoURL(_ url: URL?) -> Bool {
    guard let url else {
        return false
    }
    switch url.pathExtension.lowercased() {
    case "mp4", "mov", "m4v":
        return true
    default:
        return false
    }
}

private let nativeDebugUIEnabled = ProcessInfo.processInfo.environment["DIVA_NATIVE_DEBUG_UI"] == "1"

private enum NativeMediaProbe {
    static func duration(for url: URL?) -> TimeInterval? {
        guard let url else {
            return nil
        }

        let asset = AVURLAsset(url: url)
        let seconds = CMTimeGetSeconds(asset.duration)
        guard seconds.isFinite, seconds > 0 else {
            return nil
        }
        return seconds
    }
}

struct DivaBootSliceRoot: View {
    let catalog: Catalog?
    let errorMessage: String?
    let playbackConfig: PlaybackLaunchConfig?

    @EnvironmentObject private var runtime: GameRuntime
    @EnvironmentObject private var saveStore: SaveStore

    @State private var phase: DivaSlicePhase = .segaLogo
    @State private var selectedDifficultyKey = "extreme"
    @State private var countdownValue = 3
    @State private var bootTask: Task<Void, Never>?
    @State private var stageTask: Task<Void, Never>?
    @State private var autoPlayTask: Task<Void, Never>?
    @State private var keyMonitor: Any?
    @State private var mainMenuSelection: MainMenuSelection = .gameStart
    @State private var songSelectActionSelection: SongSelectActionSelection = .start
    @State private var resultActionSelection: ResultActionSelection = .retry
    @State private var hasAutoPlayStarted = false
    @State private var isWeekenderReadyForStart = false

    private let profile = DivaSongProfile.weekenderGirl

    private var bootAssetMap: [String: BootAssetSummary] {
        var assetsByKey: [String: BootAssetSummary] = [:]
        for asset in catalog?.bootAssets ?? [] {
            assetsByKey[asset.key] = asset
        }
        return assetsByKey
    }

    private var weekenderSong: SongSummary? {
        if let autoPlaySongID = playbackConfig?.songID {
            return catalog?.songs.first(where: { $0.songID == autoPlaySongID })
        }
        return catalog?.songs.first(where: { $0.songID == "626" })
    }

    private var isPVOnlyMode: Bool {
        playbackConfig?.isPVOnly == true
    }

    private var bootRuntimeAssets: NativeBootRuntimeAssets {
        NativeAssetOverrideSupport.bootAssets()
    }

    private var weekenderRuntimeAssets: NativeSongRuntimeAssets {
        let songID = playbackConfig?.songID ?? "626"
        return NativeAssetOverrideSupport.songAssets(songID: songID)
    }

    private var hasSegaLogoPhase: Bool {
        bootRuntimeAssets.segaLogoMovieURL != nil
            || bootRuntimeAssets.segaLogoBgmURL != nil
            || bootAssetMap["sega_logo_movie"] != nil
            || bootAssetMap["sega_logo_bgm"] != nil
    }

    private var hasOpeningPhase: Bool {
        bootRuntimeAssets.openingMovieURL != nil
            || bootRuntimeAssets.openingBgmURL != nil
            || bootAssetMap["opening_movie"] != nil
            || bootAssetMap["opening_bgm"] != nil
    }

    private var bootSequencePhases: [DivaSlicePhase] {
        var phases: [DivaSlicePhase] = []
        if hasSegaLogoPhase {
            phases.append(.segaLogo)
        }
        if hasOpeningPhase {
            phases.append(.opening)
        }
        return phases
    }

    private var initialBootPhase: DivaSlicePhase {
        if isPVOnlyMode {
            return .stage
        }
        return bootSequencePhases.first ?? .title
    }

    private var uiAmbientAudioURL: URL? {
        switch phase {
        case .title, .mainMenu, .songSelect, .archiveLab:
            return bootRuntimeAssets.selectorLoopBgmURL
        case .result:
            if runtime.lastResult?.cleared == true {
                return bootRuntimeAssets.resultClearBgmURL ?? bootRuntimeAssets.resultFailBgmURL
            }
            return bootRuntimeAssets.resultFailBgmURL ?? bootRuntimeAssets.resultClearBgmURL
        default:
            return nil
        }
    }

    private var uiAmbientAudioVolume: Float {
        switch phase {
        case .result:
            return 0.7
        case .archiveLab:
            return 0.48
        default:
            return 0.56
        }
    }

    private var resultJingleAudioURL: URL? {
        guard phase == .result, let lastResult = runtime.lastResult, lastResult.cleared else {
            return nil
        }
        if lastResult.accuracy >= 0.97 {
            return bootRuntimeAssets.resultMaxRankUpJingleURL ?? bootRuntimeAssets.resultRankUpJingleURL
        }
        return bootRuntimeAssets.resultRankUpJingleURL
    }

    private var availableDifficulties: [ChartDifficultySummary] {
        if let weekenderSong, !weekenderSong.difficulties.isEmpty {
            return weekenderSong.difficulties
        }
        return [
            ChartDifficultySummary(
                key: "extreme",
                label: "Extreme",
                chartPath: "placeholder://pv_626_extreme.dsc",
                storedSize: 0,
                extractSize: 0,
                payloadProbe: nil,
                variantPaths: []
            ),
        ]
    }

    private var selectedDifficulty: ChartDifficultySummary? {
        availableDifficulties.first(where: { $0.key == selectedDifficultyKey }) ?? availableDifficulties.first
    }

    private var mainMenuSelections: [MainMenuSelection] {
        nativeDebugUIEnabled ? nativeDebugMainMenuSelections : nativeReleaseMainMenuSelections
    }

    private var songSelectActions: [SongSelectActionSelection] {
        nativeDebugUIEnabled ? nativeDebugSongSelectActions : nativeReleaseSongSelectActions
    }

    private var resultActions: [ResultActionSelection] {
        nativeDebugUIEnabled ? nativeDebugResultActions : nativeReleaseResultActions
    }

    var body: some View {
        ZStack {
            DivaAtmosphere(accent: profile.accent, secondary: profile.secondary, tertiary: profile.tertiary)

            switch phase {
            case .segaLogo:
                LogoSplashView(
                    title: "SEGA",
                    subtitle: "PROJECT DIVA",
                    asset: bootAssetMap["sega_logo_movie"],
                    overrideURL: bootRuntimeAssets.segaLogoMovieURL
                )
            case .opening:
                OpeningSequenceView(
                    profile: profile,
                    movieAsset: bootAssetMap["opening_movie"],
                    bgmAsset: bootAssetMap["opening_bgm"],
                    movieOverrideURL: bootRuntimeAssets.openingMovieURL,
                    bgmOverrideURL: bootRuntimeAssets.openingBgmURL
                )
            case .title:
                TitleScreenView(
                    profile: profile,
                    nativeSongAssets: weekenderRuntimeAssets,
                    bootTitleFrameURL: bootRuntimeAssets.titleFrameURL,
                    isCatalogReady: weekenderSong != nil,
                    onContinue: {
                        transition(to: .mainMenu)
                    }
                )
            case .mainMenu:
                MainMenuView(
                    profile: profile,
                    nativeSongAssets: weekenderRuntimeAssets,
                    bootTitleFrameURL: bootRuntimeAssets.titleFrameURL,
                    bestScore: saveStore.bestScore(for: "626"),
                    playCount: saveStore.playCount(for: "626"),
                    selectedEntry: mainMenuSelection,
                    showsArchiveLab: nativeDebugUIEnabled,
                    onGameStart: {
                        transition(to: .songSelect)
                    },
                    onArchiveLab: {
                        transition(to: .archiveLab)
                    },
                    onBackToTitle: {
                        transition(to: .title)
                    }
                )
            case .songSelect:
                SongSelectView(
                    profile: profile,
                    song: weekenderSong,
                    availableDifficulties: availableDifficulties,
                    selectedDifficultyKey: $selectedDifficultyKey,
                    canStartPlayback: isWeekenderReadyForStart,
                    bestScore: saveStore.bestScore(for: "626"),
                    isCleared: saveStore.isCleared(songID: "626"),
                    bootAssets: bootAssetMap,
                    openingMovieOverrideURL: bootRuntimeAssets.openingMovieURL,
                    nativeSongAssets: weekenderRuntimeAssets,
                    selectedAction: songSelectActionSelection,
                    showsArchiveLab: nativeDebugUIEnabled,
                    onStart: {
                        startWeekenderGirlRun()
                    },
                    onBack: {
                        runtime.stop()
                        transition(to: .mainMenu)
                    },
                    onArchiveLab: {
                        transition(to: .archiveLab)
                    }
                )
            case .stageIntro:
                StageIntroView(
                    profile: profile,
                    song: weekenderSong,
                    nativeSongAssets: weekenderRuntimeAssets,
                    countdownValue: countdownValue,
                    difficulty: selectedDifficulty
                )
            case .stage:
                if let weekenderSong {
                    StagePlayView(
                        profile: profile,
                        song: weekenderSong,
                        difficulty: selectedDifficulty,
                        onRetry: {
                            retryWeekenderGirlRun()
                        },
                        onReturnToMenu: {
                            runtime.stop()
                            transition(to: .songSelect)
                        }
                    )
                } else {
                    LoadingFallbackView(message: "Weekender Girl catalog entry を読み込み中...")
                }
            case .result:
                ResultScreenView(
                    profile: profile,
                    song: weekenderSong,
                    result: runtime.lastResult,
                    difficulty: selectedDifficulty,
                    bestScore: saveStore.bestScore(for: "626"),
                    selectedAction: resultActionSelection,
                    showsArchiveLab: nativeDebugUIEnabled,
                    onRetry: {
                        retryWeekenderGirlRun()
                    },
                    onSongSelect: {
                        runtime.stop()
                        transition(to: .songSelect)
                    },
                    onTitle: {
                        runtime.stop()
                        transition(to: .title)
                    },
                    onArchiveLab: {
                        transition(to: .archiveLab)
                    }
                )
            case .archiveLab:
                ArchiveLabContainer(
                    catalog: catalog,
                    errorMessage: errorMessage,
                    onBack: {
                        transition(to: .mainMenu)
                    }
                )
            }

            if nativeDebugUIEnabled {
                VStack {
                    SliceStatusOverlay(
                        phase: phase,
                        catalog: catalog,
                        errorMessage: errorMessage,
                        bootAssets: bootAssetMap,
                        isWeekenderReady: weekenderSong != nil,
                        overrideCount: bootRuntimeAssets.availableCount + weekenderRuntimeAssets.availableCount
                    )
                    Spacer()
                }
                .padding(24)
            }

            if let uiAmbientAudioURL {
                NativeAudioSurface(
                    url: uiAmbientAudioURL,
                    volume: uiAmbientAudioVolume,
                    loops: true
                )
                .id("ambient:\(uiAmbientAudioURL.path)")
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            }

            if let resultJingleAudioURL {
                NativeAudioSurface(
                    url: resultJingleAudioURL,
                    volume: 0.84,
                    loops: false
                )
                .id("result-jingle:\(resultJingleAudioURL.path):\(runtime.lastResult?.finishedAt.timeIntervalSince1970 ?? 0)")
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            }

            VStack {
                Spacer()
                if let guideItems = guideItems {
                    InputGuideBar(items: guideItems)
                        .padding(.horizontal, 24)
                        .padding(.bottom, 24)
                }
            }
        }
        .task(id: phase.rawValue) {
            divaMonitorLog("task.phase changed to \(phase.rawValue)")
            if phase == initialBootPhase, initialBootPhase != .title, !isPVOnlyMode {
                startBootSequence()
            }
        }
        .task(id: playbackConfig?.songID ?? "weekender") {
            await executeAutoPlayIfNeeded()
        }
        .task(id: "\(playbackConfig?.songID ?? "weekender")-\(catalog?.songs.count ?? 0)") {
            await executeAutoPlayIfNeeded()
        }
        .task(id: "\(phase.rawValue)-\(runtime.playbackState.rawValue)") {
            if phase == .stage && runtime.playbackState == .finished {
                transition(to: .result)
                await executeAutoPlayIfNeeded()
            }
        }
        .animation(.easeInOut(duration: 0.28), value: phase)
        .onChange(of: phase) { _, newValue in
            updateSelectionState(for: newValue)
            Task { await executeAutoPlayIfNeeded() }
        }
        .onChange(of: selectedDifficultyKey) { _, _ in
            if phase == .songSelect {
                refreshWeekenderStartReadiness()
            }
        }
        .onDisappear {
            bootTask?.cancel()
            stageTask?.cancel()
            autoPlayTask?.cancel()
            removeKeyMonitor()
        }
        .onAppear {
            divaMonitorLog("onAppear at phase=\(phase.rawValue) hasAutoPlayConfig=\(playbackConfig != nil)")
            if bootTask == nil, phase != initialBootPhase {
                phase = initialBootPhase
            }
            if let selectedDifficulty, !availableDifficulties.contains(where: { $0.key == selectedDifficultyKey }) {
                selectedDifficultyKey = selectedDifficulty.key
            } else if availableDifficulties.contains(where: { $0.key == "extreme" }) {
                selectedDifficultyKey = "extreme"
            } else if let fallback = availableDifficulties.first {
                selectedDifficultyKey = fallback.key
            }
            updateSelectionState(for: phase)
            refreshWeekenderStartReadiness()
            installKeyMonitor()
            applyAutoPlayDifficultyIfNeeded()
            Task { await executeAutoPlayIfNeeded() }
        }
    }

    private var guideItems: [InputGuideItem]? {
        switch phase {
        case .segaLogo, .opening:
            return [
                InputGuideItem(label: "RETURN", detail: "skip to title"),
                InputGuideItem(label: "ESC", detail: "skip to title"),
            ]
        case .title:
            return [
                InputGuideItem(label: "RETURN", detail: "press start"),
                InputGuideItem(label: "SPACE", detail: "press start"),
            ]
        case .mainMenu:
            return [
                InputGuideItem(label: "↑↓", detail: "select menu"),
                InputGuideItem(label: "RETURN", detail: "confirm"),
                InputGuideItem(label: "ESC", detail: "back to title"),
            ]
        case .songSelect:
            return [
                InputGuideItem(label: "←→", detail: "change difficulty"),
                InputGuideItem(label: "↑↓", detail: "select action"),
                InputGuideItem(label: "RETURN", detail: "confirm"),
                InputGuideItem(label: "ESC", detail: "back"),
            ]
        case .result:
            return [
                InputGuideItem(label: "←→", detail: "select result action"),
                InputGuideItem(label: "RETURN", detail: "confirm"),
                InputGuideItem(label: "ESC", detail: "song select"),
            ]
        case .archiveLab:
            return [
                InputGuideItem(label: "ESC", detail: "back to menu"),
            ]
        case .stageIntro, .stage:
            return nil
        }
    }

    private func transition(to newPhase: DivaSlicePhase) {
        if phase != newPhase {
            divaMonitorLog("phase: \(phase.rawValue) -> \(newPhase.rawValue)")
        }
        withAnimation(.easeInOut(duration: 0.28)) {
            phase = newPhase
        }
    }

    private func updateSelectionState(for newPhase: DivaSlicePhase) {
        switch newPhase {
        case .mainMenu:
            mainMenuSelection = mainMenuSelections.first ?? .gameStart
        case .songSelect:
            songSelectActionSelection = songSelectActions.first ?? .start
            refreshWeekenderStartReadiness()
        case .result:
            resultActionSelection = resultActions.first ?? .retry
        default:
            break
        }
    }

    private func refreshWeekenderStartReadiness() {
        guard let weekenderSong, let selectedDifficulty else {
            isWeekenderReadyForStart = false
            return
        }
        isWeekenderReadyForStart = runtime.canStartPlayback(song: weekenderSong, difficulty: selectedDifficulty)
    }

    private func applyAutoPlayDifficultyIfNeeded() {
        guard let preferredDifficulty = playbackConfig?.difficultyKey?.lowercased(),
              !availableDifficulties.isEmpty else {
            return
        }
        if availableDifficulties.contains(where: { $0.key == preferredDifficulty }) {
            selectedDifficultyKey = preferredDifficulty
            refreshWeekenderStartReadiness()
            return
        }
        if availableDifficulties.contains(where: { $0.key == "extreme" }) {
            selectedDifficultyKey = "extreme"
            refreshWeekenderStartReadiness()
        }
    }

    @MainActor
    private func executeAutoPlayIfNeeded() async {
        divaMonitorLog("autoPlayCheck start: phase=\(phase.rawValue) hasConfig=\(playbackConfig != nil)")
        guard playbackConfig != nil else {
            divaMonitorLog("autoPlayCheck skip: playbackConfig is nil")
            return
        }

        if isPVOnlyMode {
            if Task.isCancelled {
                divaMonitorLog("autoPlayCheck skip: task cancelled")
                return
            }
            if hasAutoPlayStarted {
                if phase == .result, playbackConfig?.autoStopAtResult == true {
                    autoPlayTask?.cancel()
                    autoPlayTask = Task { @MainActor in
                        try? await Task.sleep(for: .seconds(0.8))
                        if phase == .result {
                            divaMonitorLog("autoStop: phase is result, terminating")
                            NSApplication.shared.terminate(nil)
                        }
                    }
                }
                return
            }
            guard weekenderSong != nil else {
                divaMonitorLog("autoPlayCheck skip: weekenderSong not loaded yet")
                return
            }
            applyAutoPlayDifficultyIfNeeded()
            divaMonitorLog("autoPlayCheck pv-only -> startWeekenderGirlRun")
            startWeekenderGirlRun(pvOnly: true)
            return
        }

        guard weekenderSong != nil else {
            divaMonitorLog("autoPlayCheck skip: weekenderSong not loaded yet")
            return
        }
        if Task.isCancelled {
            divaMonitorLog("autoPlayCheck skip: task cancelled")
            return
        }
        guard !hasAutoPlayStarted else {
            if phase == .result, playbackConfig?.autoStopAtResult == true {
                autoPlayTask?.cancel()
                autoPlayTask = Task { @MainActor in
                    try? await Task.sleep(for: .seconds(0.8))
                    if phase == .result {
                        divaMonitorLog("autoStop: phase is result, terminating")
                        NSApplication.shared.terminate(nil)
                    }
                }
            }
            return
        }

        applyAutoPlayDifficultyIfNeeded()
        divaMonitorLog("autoPlayCheck apply difficulty done: selected=\(selectedDifficultyKey)")

        switch phase {
        case .title:
            divaMonitorLog("autoPlayCheck phase title -> mainMenu")
            transition(to: .mainMenu)
        case .mainMenu:
            mainMenuSelection = mainMenuSelections.first ?? .gameStart
            if mainMenuSelection == .gameStart {
                divaMonitorLog("autoPlayCheck phase mainMenu -> songSelect")
                transition(to: .songSelect)
            } else if let first = mainMenuSelections.first {
                mainMenuSelection = first
                if first == .gameStart {
                    divaMonitorLog("autoPlayCheck phase mainMenu fallback -> songSelect")
                    transition(to: .songSelect)
                }
            }
        case .songSelect:
            divaMonitorLog("autoPlayCheck phase songSelect -> startWeekenderGirlRun")
            songSelectActionSelection = songSelectActions.first ?? .start
            startWeekenderGirlRun()
        case .stageIntro:
            divaMonitorLog("autoPlayCheck phase stageIntro: hold")
            return
        default:
            divaMonitorLog("autoPlayCheck phase \(phase.rawValue): no action")
            return
        }
    }

    private func rotateSelection<T: Equatable>(current: T, options: [T], step: Int) -> T {
        guard !options.isEmpty else {
            return current
        }
        guard let currentIndex = options.firstIndex(of: current) else {
            return options[0]
        }
        let nextIndex = (currentIndex + step + options.count) % options.count
        return options[nextIndex]
    }

    private func installKeyMonitor() {
        guard keyMonitor == nil else {
            return
        }

        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: [.keyDown]) { event in
            guard let command = bootSliceCommand(for: event) else {
                return event
            }
            return handleBootCommand(command) ? nil : event
        }
    }

    private func removeKeyMonitor() {
        if let keyMonitor {
            NSEvent.removeMonitor(keyMonitor)
            self.keyMonitor = nil
        }
    }

    private func handleBootCommand(_ command: BootSliceCommand) -> Bool {
        switch phase {
        case .segaLogo, .opening:
            guard command == .confirm || command == .cancel else {
                return false
            }
            bootTask?.cancel()
            bootTask = nil
            transition(to: .title)
            return true
        case .title:
            guard command == .confirm else {
                return false
            }
            transition(to: .mainMenu)
            return true
        case .mainMenu:
            switch command {
            case .up, .left:
                mainMenuSelection = rotateSelection(current: mainMenuSelection, options: mainMenuSelections, step: -1)
                return true
            case .down, .right:
                mainMenuSelection = rotateSelection(current: mainMenuSelection, options: mainMenuSelections, step: 1)
                return true
            case .confirm:
                activateMainMenuSelection()
                return true
            case .cancel:
                transition(to: .title)
                return true
            }
        case .songSelect:
            switch command {
            case .left:
                moveDifficulty(step: -1)
                return true
            case .right:
                moveDifficulty(step: 1)
                return true
            case .up:
                songSelectActionSelection = rotateSelection(current: songSelectActionSelection, options: songSelectActions, step: -1)
                return true
            case .down:
                songSelectActionSelection = rotateSelection(current: songSelectActionSelection, options: songSelectActions, step: 1)
                return true
            case .confirm:
                activateSongSelectAction()
                return true
            case .cancel:
                runtime.stop()
                transition(to: .mainMenu)
                return true
            }
        case .result:
            switch command {
            case .left, .up:
                resultActionSelection = rotateSelection(current: resultActionSelection, options: resultActions, step: -1)
                return true
            case .right, .down:
                resultActionSelection = rotateSelection(current: resultActionSelection, options: resultActions, step: 1)
                return true
            case .confirm:
                activateResultAction()
                return true
            case .cancel:
                runtime.stop()
                transition(to: .songSelect)
                return true
            }
        case .archiveLab:
            if command == .cancel {
                transition(to: .mainMenu)
                return true
            }
            return false
        case .stageIntro:
            if command == .cancel {
                stageTask?.cancel()
                stageTask = nil
                runtime.stop()
                transition(to: .songSelect)
                return true
            }
            return false
        case .stage:
            if command == .cancel {
                runtime.stop()
                transition(to: .songSelect)
                return true
            }
            return false
        }
    }

    private func activateMainMenuSelection() {
        switch mainMenuSelection {
        case .gameStart:
            transition(to: .songSelect)
        case .archiveLab:
            transition(to: .archiveLab)
        case .title:
            transition(to: .title)
        }
    }

    private func activateSongSelectAction() {
        switch songSelectActionSelection {
        case .start:
            guard let weekenderSong else {
                return
            }
            guard runtime.canStartPlayback(song: weekenderSong, difficulty: selectedDifficulty) else {
                return
            }
            startWeekenderGirlRun()
        case .archiveLab:
            transition(to: .archiveLab)
        case .back:
            runtime.stop()
            transition(to: .mainMenu)
        }
    }

    private func activateResultAction() {
        switch resultActionSelection {
        case .retry:
            retryWeekenderGirlRun()
        case .songSelect:
            runtime.stop()
            transition(to: .songSelect)
        case .title:
            runtime.stop()
            transition(to: .title)
        case .archiveLab:
            transition(to: .archiveLab)
        }
    }

    private func moveDifficulty(step: Int) {
        guard !availableDifficulties.isEmpty else {
            return
        }
        guard let currentIndex = availableDifficulties.firstIndex(where: { $0.key == selectedDifficultyKey }) else {
            selectedDifficultyKey = availableDifficulties[0].key
            return
        }
        let nextIndex = (currentIndex + step + availableDifficulties.count) % availableDifficulties.count
        selectedDifficultyKey = availableDifficulties[nextIndex].key
    }

    private func startBootSequence() {
        guard bootTask == nil else {
            return
        }

        let sequence = bootSequencePhases
        guard !sequence.isEmpty else {
            transition(to: .title)
            return
        }

        bootTask = Task { @MainActor in
            if phase != sequence[0] {
                transition(to: sequence[0])
            }

            for (index, bootPhase) in sequence.enumerated() {
                try? await Task.sleep(for: .seconds(bootPhaseDuration(for: bootPhase)))
                guard !Task.isCancelled, phase == bootPhase else {
                    bootTask = nil
                    return
                }

                if index + 1 < sequence.count {
                    transition(to: sequence[index + 1])
                } else {
                    transition(to: .title)
                }
            }
            bootTask = nil
        }
    }

    private func bootPhaseDuration(for phase: DivaSlicePhase) -> TimeInterval {
        switch phase {
        case .segaLogo:
            return max(
                NativeMediaProbe.duration(for: bootRuntimeAssets.segaLogoMovieURL)
                    ?? NativeMediaProbe.duration(for: bootRuntimeAssets.segaLogoBgmURL)
                    ?? 2.5,
                0.8
            )
        case .opening:
            return max(
                NativeMediaProbe.duration(for: bootRuntimeAssets.openingMovieURL)
                    ?? NativeMediaProbe.duration(for: bootRuntimeAssets.openingBgmURL)
                    ?? 8.0,
                1.0
            )
        default:
            return 1.0
        }
    }

    private func startWeekenderGirlRun(pvOnly: Bool = false) {
        divaMonitorLog("startWeekenderGirlRun start: songLoaded=\(runtime.loadedSong?.songID ?? "none")")
        guard let weekenderSong else {
            divaMonitorLog("startWeekenderGirlRun skipped: no weekenderSong")
            return
        }
        runtime.stop()
        runtime.selectDifficulty(selectedDifficulty, for: weekenderSong)
        runtime.loadSong(weekenderSong)
        guard runtime.canStartPlayback(song: weekenderSong, difficulty: selectedDifficulty) else {
            divaMonitorLog("startWeekenderGirlRun blocked: canStartPlayback=false")
            return
        }
        divaMonitorLog("startWeekenderGirlRun ready: difficulty=\(selectedDifficultyKey)")

        hasAutoPlayStarted = true
        runtime.preparePlay()

        if pvOnly {
            divaMonitorLog("startWeekenderGirlRun pv-only start: skipping intro and countdown")
            countdownValue = 0
            transition(to: .stage)
            runtime.start()
            return
        }

        countdownValue = 3
        transition(to: .stageIntro)

        stageTask?.cancel()
        stageTask = Task { @MainActor in
            for value in stride(from: 3, through: 1, by: -1) {
                countdownValue = value
                divaMonitorLog("countdown value=\(value)")
                try? await Task.sleep(for: .seconds(0.72))
                guard !Task.isCancelled, phase == .stageIntro else { return }
            }
            divaMonitorLog("countdown complete -> stage")
            transition(to: .stage)
            runtime.start()
            stageTask = nil
        }
    }

    private func retryWeekenderGirlRun() {
        runtime.stop()
        startWeekenderGirlRun()
    }
}

private struct SliceStatusOverlay: View {
    let phase: DivaSlicePhase
    let catalog: Catalog?
    let errorMessage: String?
    let bootAssets: [String: BootAssetSummary]
    let isWeekenderReady: Bool
    let overrideCount: Int

    var body: some View {
        HStack(spacing: 12) {
            statusCapsule(text: "boot=\(phase.rawValue)", accent: .white.opacity(0.9))
            statusCapsule(text: catalog == nil ? "catalog loading" : "catalog ready", accent: .cyan)
            statusCapsule(text: isWeekenderReady ? "pv_626 ready" : "pv_626 pending", accent: .pink)
            statusCapsule(text: "boot assets \(bootAssets.count)", accent: .yellow)
            statusCapsule(text: "overrides \(overrideCount)", accent: .mint)
            Spacer()
            if let errorMessage {
                statusCapsule(text: errorMessage, accent: .red)
            }
        }
    }

    private func statusCapsule(text: String, accent: Color) -> some View {
        Text(text)
            .font(.system(size: 12, weight: .semibold, design: .monospaced))
            .foregroundStyle(.white)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                Capsule()
                    .fill(Color.black.opacity(0.28))
            )
            .overlay(
                Capsule()
                    .stroke(accent.opacity(0.9), lineWidth: 1)
            )
    }
}

private struct LogoSplashView: View {
    let title: String
    let subtitle: String
    let asset: BootAssetSummary?
    let overrideURL: URL?

    private var assetSignature: PayloadVisualSignature {
        payloadVisualSignature(from: asset?.probe, fallbackSeed: asset?.path ?? title)
    }

    var body: some View {
        if isNativeVideoURL(overrideURL), let overrideURL, !nativeDebugUIEnabled {
            ZStack {
                NativeVideoSurface(url: overrideURL, loops: false)
                LinearGradient(
                    colors: [
                        Color.black.opacity(0.04),
                        Color.black.opacity(0.18),
                        Color.black.opacity(0.52),
                    ],
                    startPoint: .top,
                    endPoint: .bottom
                )
            }
            .ignoresSafeArea()
        } else {
            TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
                let t = timeline.date.timeIntervalSinceReferenceDate
                let pulse = 0.9 + 0.1 * sin(t * 3.2)

                ZStack {
                    if isNativeVideoURL(overrideURL), let overrideURL {
                        NativeVideoSurface(url: overrideURL, loops: false)
                            .overlay(
                                LinearGradient(
                                    colors: [
                                        Color.black.opacity(0.18),
                                        Color.black.opacity(0.54),
                                        Color.black.opacity(0.82),
                                    ],
                                    startPoint: .top,
                                    endPoint: .bottom
                                )
                            )
                    } else {
                        LinearGradient(
                            colors: [
                                Color.black,
                                Color(red: 0.06, green: 0.08, blue: 0.14),
                                Color.black,
                            ],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    }

                    VStack(spacing: 26) {
                        Spacer()

                        ZStack {
                            Circle()
                                .fill(Color.white.opacity(0.08))
                                .frame(width: 340, height: 340)
                                .blur(radius: 24)
                            Circle()
                                .stroke(Color.white.opacity(0.18), lineWidth: 1)
                                .frame(width: 292, height: 292)

                            if title == "SEGA" {
                                StrokedWordmark(
                                    text: "SEGA",
                                    size: 98,
                                    gradient:
                                        LinearGradient(
                                            colors: [
                                                Color(red: 0.28, green: 0.72, blue: 1.0),
                                                Color(red: 0.12, green: 0.42, blue: 1.0),
                                            ],
                                            startPoint: .top,
                                            endPoint: .bottom
                                        )
                                )
                                    .shadow(color: Color.blue.opacity(0.42), radius: 24)
                                .scaleEffect(pulse)
                            } else {
                                VStack(spacing: 8) {
                                    Text(title)
                                        .font(.system(size: 52, weight: .black, design: .rounded))
                                        .foregroundStyle(.white)
                                    Text(subtitle)
                                        .font(.system(size: 13, weight: .bold, design: .monospaced))
                                        .foregroundStyle(.white.opacity(0.72))
                                }
                                .scaleEffect(pulse)
                            }
                        }
                        .frame(height: 260)

                        if nativeDebugUIEnabled || overrideURL == nil {
                            Text(subtitle)
                                .font(.headline)
                                .foregroundStyle(.white.opacity(0.82))
                        }

                        if nativeDebugUIEnabled {
                            HStack(spacing: 12) {
                                bootChip(text: "PHASE \(title == "SEGA" ? "01" : "02")")
                                bootChip(text: asset?.label ?? "native media")
                                bootChip(text: assetSignature.headline)
                                if let asset {
                                    bootChip(text: "\(asset.storedSize.formatted())B")
                                }
                                if let overrideURL {
                                    bootChip(text: "OVERRIDE \(overrideURL.pathExtension.uppercased())")
                                }
                            }

                            if let asset {
                                Text("\(asset.path)\n\(assetSignature.detail)")
                                    .font(.system(size: 13, weight: .medium, design: .monospaced))
                                    .foregroundStyle(.white.opacity(0.68))
                                    .padding(.top, 4)
                                    .multilineTextAlignment(.center)
                            }
                            if let overrideURL,
                               let overridePath = NativeAssetOverrideSupport.shortDisplayPath(overrideURL) {
                                Text("native media override: \(overridePath)")
                                    .font(.system(size: 12, weight: .bold, design: .monospaced))
                                    .foregroundStyle(.white.opacity(0.76))
                            }

                            HStack(spacing: 8) {
                                ForEach(0..<16, id: \.self) { index in
                                    Capsule()
                                        .fill(Color.white.opacity(index.isMultiple(of: 3) ? 0.88 : 0.24))
                                        .frame(width: 18, height: 5 + CGFloat((index % 4) * 3))
                                }
                            }
                            .padding(.top, 6)
                        } else if overrideURL == nil {
                            Text(assetSignature.headline)
                                .font(.system(size: 12, weight: .bold, design: .monospaced))
                                .foregroundStyle(.white.opacity(0.76))
                        }

                        Spacer()
                    }
                }
            }
        }
    }

    private func bootChip(text: String) -> some View {
        Text(text)
            .font(.system(size: 11, weight: .black, design: .monospaced))
            .foregroundStyle(.white.opacity(0.92))
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(
                Capsule()
                    .fill(Color.black.opacity(0.26))
            )
            .overlay(
                Capsule()
                    .stroke(Color.white.opacity(0.22), lineWidth: 1)
            )
    }
}

private struct StrokedWordmark: View {
    let text: String
    let size: CGFloat
    let gradient: LinearGradient

    var body: some View {
        Text(text)
            .font(.system(size: size, weight: .black, design: .rounded))
            .foregroundStyle(gradient)
            .overlay {
                Text(text)
                    .font(.system(size: size, weight: .black, design: .rounded))
                    .foregroundStyle(.white.opacity(0.88))
                    .blur(radius: 10)
                    .opacity(0.28)
            }
    }
}

private struct OpeningSequenceView: View {
    let profile: DivaSongProfile
    let movieAsset: BootAssetSummary?
    let bgmAsset: BootAssetSummary?
    let movieOverrideURL: URL?
    let bgmOverrideURL: URL?

    private var movieSignature: PayloadVisualSignature {
        payloadVisualSignature(from: movieAsset?.probe, fallbackSeed: movieAsset?.path ?? "opening_movie")
    }

    private var bgmSignature: PayloadVisualSignature {
        payloadVisualSignature(from: bgmAsset?.probe, fallbackSeed: bgmAsset?.path ?? "opening_bgm")
    }

    var body: some View {
        if isNativeVideoURL(movieOverrideURL), let movieOverrideURL, !nativeDebugUIEnabled {
            ZStack {
                NativeVideoSurface(url: movieOverrideURL, loops: false)
                LinearGradient(
                    colors: [
                        Color.black.opacity(0.08),
                        Color.black.opacity(0.2),
                        Color.black.opacity(0.72),
                    ],
                    startPoint: .top,
                    endPoint: .bottom
                )
            }
            .ignoresSafeArea()
        } else {
        TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
            let t = timeline.date.timeIntervalSinceReferenceDate
            let progress = (sin(t * 0.45) + 1.0) * 0.5
            VStack(alignment: .leading, spacing: 22) {
                Spacer()
                VStack(alignment: .leading, spacing: 12) {
                    Text("OPENING SEQUENCE")
                        .font(.system(size: 20, weight: .black, design: .rounded))
                        .foregroundStyle(.white.opacity(0.78))
                    StrokedWordmark(
                        text: "MEGA39's",
                        size: 74,
                        gradient: LinearGradient(
                            colors: [profile.secondary, .white, profile.accent],
                            startPoint: .leading,
                            endPoint: .trailing
                        )
                    )
                    HStack(spacing: 10) {
                        openingCapsule(text: "LOAD")
                        openingCapsule(text: "DANCE CUT")
                        openingCapsule(text: "TITLE CALL")
                        openingCapsule(text: String(format: "SYNC %.0f%%", progress * 100))
                    }
                }

                ZStack {
                    RoundedRectangle(cornerRadius: 34)
                        .fill(.ultraThinMaterial.opacity(0.5))
                        .overlay(
                            RoundedRectangle(cornerRadius: 34)
                                .stroke(Color.white.opacity(0.22), lineWidth: 1)
                        )

                    if isNativeVideoURL(movieOverrideURL), let movieOverrideURL {
                        ZStack(alignment: .bottomLeading) {
                            NativeVideoSurface(url: movieOverrideURL, loops: false)
                            LinearGradient(
                                colors: [
                                    Color.black.opacity(0.08),
                                    Color.black.opacity(0.18),
                                    Color.black.opacity(0.76),
                                ],
                                startPoint: .top,
                                endPoint: .bottom
                            )
                            VStack(alignment: .leading, spacing: 12) {
                                Text("REAL OPENING MOVIE")
                                    .font(.system(size: 16, weight: .black, design: .rounded))
                                    .foregroundStyle(.white)
                                Text(NativeAssetOverrideSupport.shortDisplayPath(movieOverrideURL) ?? movieAsset?.path ?? "opening override")
                                    .font(.system(size: 13, weight: .bold, design: .monospaced))
                                    .foregroundStyle(.white.opacity(0.82))
                                HStack(spacing: 10) {
                                    openingCapsule(text: "REAL VIDEO")
                                    openingCapsule(text: "VP9 -> H264")
                                    openingCapsule(text: String(format: "SYNC %.0f%%", progress * 100))
                                }
                            }
                            .padding(24)
                        }
                        .clipShape(RoundedRectangle(cornerRadius: 30))
                        .padding(18)
                    } else {
                        HStack(spacing: 18) {
                            ForEach(0..<3, id: \.self) { index in
                                let phase = t * 0.65 + Double(index) * 0.42
                                RoundedRectangle(cornerRadius: 28)
                                    .fill(
                                        LinearGradient(
                                            colors: [
                                                profile.secondary.opacity(0.9),
                                                profile.accent.opacity(0.72),
                                                profile.tertiary.opacity(0.85),
                                            ],
                                            startPoint: .topLeading,
                                            endPoint: .bottomTrailing
                                        )
                                    )
                                    .overlay(
                                        VStack(alignment: .leading, spacing: 10) {
                                            Text(index == 0 ? "TITLE SWEEP" : index == 1 ? "WEEKENDER CUT" : "RUNWAY LIGHT")
                                                .font(.title2.bold())
                                                .foregroundStyle(.white)
                                            Text(index == 0 ? (movieAsset?.path ?? "native opening substitute") : index == 1 ? "Weekender Girl neon runway montage" : (bgmAsset?.path ?? "audio sync placeholder"))
                                                .font(.system(size: 13, weight: .medium, design: .monospaced))
                                                .foregroundStyle(.white.opacity(0.8))
                                        }
                                        .padding(18),
                                        alignment: .topLeading
                                    )
                                    .rotationEffect(.degrees(sin(phase) * 4.0 + Double(index - 1) * 2.5))
                                    .offset(y: CGFloat(cos(phase) * 12.0))
                                    .scaleEffect(index == 1 ? 1.04 : 0.96 + CGFloat(progress) * 0.06)
                            }
                        }
                        .padding(24)
                    }
                }
                .frame(height: 320)

                HStack(spacing: 22) {
                    openingPanel(
                        title: "OPENING MOVIE",
                        detail: "\(NativeAssetOverrideSupport.shortDisplayPath(movieOverrideURL) ?? movieAsset?.path ?? "native camera rail + panel cut playback")\n\(movieSignature.headline) / \(movieOverrideURL != nil ? "decoded override" : movieSignature.detail)"
                    )
                    openingPanel(
                        title: "OPENING BGM",
                        detail: "\(NativeAssetOverrideSupport.shortDisplayPath(bgmOverrideURL) ?? bgmAsset?.path ?? "opening audio path not yet decoded")\n\(bgmSignature.headline) / \(bgmOverrideURL != nil ? "decoded override" : bgmSignature.detail)"
                    )
                    openingPanel(
                        title: "LIVE FLOW",
                        detail: "real opening assets を使って title までの流れと質感を維持"
                    )
                }

                Spacer()
            }
            .padding(.horizontal, 44)
            .padding(.bottom, 54)
        }
        }
    }

    private func openingCapsule(text: String) -> some View {
        Text(text)
            .font(.system(size: 11, weight: .black, design: .monospaced))
            .foregroundStyle(.white.opacity(0.9))
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(
                Capsule()
                    .fill(Color.black.opacity(0.26))
            )
            .overlay(
                Capsule()
                    .stroke(Color.white.opacity(0.16), lineWidth: 1)
            )
    }

    private func openingPanel(title: String, detail: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.system(size: 14, weight: .black, design: .rounded))
                .foregroundStyle(.white)
            Text(detail)
                .font(.system(size: 12, weight: .medium, design: .monospaced))
                .foregroundStyle(.white.opacity(0.78))
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 22)
                .fill(Color.black.opacity(0.28))
        )
    }
}

private struct TitleScreenView: View {
    let profile: DivaSongProfile
    let nativeSongAssets: NativeSongRuntimeAssets
    let bootTitleFrameURL: URL?
    let isCatalogReady: Bool
    let onContinue: () -> Void

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let t = timeline.date.timeIntervalSinceReferenceDate
            let pulse = 0.88 + 0.12 * sin(t * 2.6)

            ZStack {
                WeekenderChromeBackdrop(profile: profile, nativeSongAssets: nativeSongAssets)
                if let bootTitleFrameURL {
                    NativeArtworkSurface(
                        url: bootTitleFrameURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.2
                    )
                    .ignoresSafeArea()
                    .scaleEffect(1.08)
                    .blur(radius: 10)
                    .saturation(1.08)
                    .blendMode(.screen)
                    .overlay(
                        LinearGradient(
                            colors: [
                                Color.black.opacity(0.06),
                                Color.clear,
                                Color.black.opacity(0.22),
                            ],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                }

                VStack(alignment: .leading, spacing: 28) {
                    Spacer()
                    HStack(alignment: .top, spacing: 32) {
                        VStack(alignment: .leading, spacing: 22) {
                            VStack(alignment: .leading, spacing: 8) {
                                Text("HATSUNE MIKU")
                                    .font(.system(size: 24, weight: .heavy, design: .rounded))
                                    .foregroundStyle(profile.secondary)
                                StrokedWordmark(
                                    text: "PROJECT DIVA",
                                    size: 82,
                                    gradient: LinearGradient(
                                        colors: [.white, profile.secondary.opacity(0.92), profile.accent.opacity(0.86)],
                                        startPoint: .leading,
                                        endPoint: .trailing
                                    )
                                )
                                Text("MEGA39's / runway boot")
                                    .font(.system(size: 18, weight: .bold, design: .monospaced))
                                    .foregroundStyle(.white.opacity(0.8))
                            }

                            DivaChromePanel(
                                accent: profile.accent,
                                secondary: profile.secondary,
                                overlayURL: nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.selectionStripURL,
                                slant: 28,
                                padding: EdgeInsets(top: 18, leading: 22, bottom: 18, trailing: 22)
                            ) {
                                VStack(alignment: .leading, spacing: 16) {
                                    if let artworkURL = nativeSongAssets.artworkURL {
                                        NativeArtworkSurface(
                                            url: artworkURL,
                                            fallbackGradient: LinearGradient(
                                                colors: [profile.secondary, profile.accent],
                                                startPoint: .leading,
                                                endPoint: .trailing
                                            ),
                                            opacity: 0.98,
                                            contentMode: .fit
                                        )
                                        .frame(maxWidth: 620, minHeight: 148, maxHeight: 172, alignment: .leading)
                                        .shadow(color: .black.opacity(0.28), radius: 22, y: 10)
                                    } else {
                                        WeekenderLogoLockupView(profile: profile, nativeSongAssets: nativeSongAssets, compact: false)
                                            .frame(width: 620, height: 168)
                                    }

                                    HStack(spacing: 10) {
                                        titleCapsule(text: "PV 626")
                                        titleCapsule(text: "WEEKENDER GIRL")
                                        titleCapsule(text: "RUNWAY LIVE")
                                        titleCapsule(text: isCatalogReady ? "CATALOG READY" : "CATALOG SCANNING")
                                    }
                                }
                            }

                            DivaChromePanel(
                                accent: profile.secondary,
                                secondary: profile.accent,
                                overlayURL: nativeSongAssets.selectionStripURL ?? nativeSongAssets.selectionOrbitURL,
                                slant: 24,
                                padding: EdgeInsets(top: 16, leading: 18, bottom: 16, trailing: 18)
                            ) {
                                HStack(spacing: 16) {
                                    NativeControlGlyphView(
                                        assets: nativeSongAssets,
                                        spriteName: "BUTTON_MARU_SYNC",
                                        fallbackLabel: "START",
                                        accent: profile.accent,
                                        size: 42
                                    )

                                    VStack(alignment: .leading, spacing: 6) {
                                        Text("PRESS START")
                                            .font(.system(size: 18, weight: .black, design: .rounded))
                                            .foregroundStyle(.white)
                                        Text("title -> main menu -> song select -> Weekender Girl")
                                            .font(.system(size: 12, weight: .bold, design: .monospaced))
                                            .foregroundStyle(.white.opacity(0.76))
                                    }

                                    Spacer()

                                    VStack(alignment: .trailing, spacing: 6) {
                                        Text("RETURN / SPACE")
                                            .font(.system(size: 12, weight: .black, design: .monospaced))
                                            .foregroundStyle(profile.secondary)
                                        Text(isCatalogReady ? "WEEKENDER GIRL READY" : "NOW LOADING...")
                                            .font(.system(size: 12, weight: .bold, design: .monospaced))
                                            .foregroundStyle(.white.opacity(0.82))
                                    }
                                }
                            }
                            .scaleEffect(pulse)

                            HStack(spacing: 14) {
                                titleInfoCard(title: "MODE", value: "ARCADE / SONG SELECT")
                                titleInfoCard(title: "LIVE", value: "WEEKENDER GIRL")
                                titleInfoCard(title: "STYLE", value: "NEON RUNWAY / FUTURE POP")
                            }

                            Button("PRESS START") {
                                onContinue()
                            }
                            .buttonStyle(DivaPrimaryButtonStyle(accent: profile.accent))
                            .keyboardShortcut(.defaultAction)
                            .labelsHidden()
                            .opacity(0.001)
                            .accessibilityHidden(true)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)

                        VStack(alignment: .leading, spacing: 14) {
                            titleVisualPanel
                            DivaChromePanel(
                                accent: profile.tertiary,
                                secondary: profile.secondary,
                                overlayURL: nativeSongAssets.stageSceneTextureURL(index: 54) ?? nativeSongAssets.selectionBackgroundURL,
                                slant: 24
                            ) {
                                VStack(alignment: .leading, spacing: 12) {
                                    Text("BOOT CHROME")
                                        .font(.system(size: 11, weight: .black, design: .monospaced))
                                        .foregroundStyle(.white.opacity(0.7))
                                    NativeGameplayLaneSyncStripView(assets: nativeSongAssets, height: 30, spacing: 10)
                                    HStack(spacing: 12) {
                                        MetricCard(title: "Logo", value: nativeSongAssets.artworkURL != nil ? "REAL" : "SCAN", color: profile.secondary)
                                        MetricCard(title: "Module", value: nativeSongAssets.selectionModuleURL != nil ? "SELECT" : "READY", color: profile.accent)
                                        MetricCard(title: "Route", value: isCatalogReady ? "BOOT" : "LOAD", color: profile.tertiary)
                                    }
                                }
                            }
                        }
                        .frame(width: 440)
                    }
                    Spacer()
                }
                .padding(54)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            }
        }
    }

    private func titleCapsule(text: String) -> some View {
        Text(text)
            .font(.system(size: 11, weight: .black, design: .monospaced))
            .foregroundStyle(.white.opacity(0.92))
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                Capsule()
                    .fill(Color.black.opacity(0.28))
            )
            .overlay(
                Capsule()
                    .stroke(Color.white.opacity(0.16), lineWidth: 1)
            )
    }

    private func titleInfoCard(title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.system(size: 11, weight: .black, design: .rounded))
                .foregroundStyle(.white.opacity(0.66))
            Text(value)
                .font(.system(size: 14, weight: .bold, design: .rounded))
                .foregroundStyle(.white)
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 20)
                .fill(Color.black.opacity(0.24))
        )
    }

    private var titleVisualPanel: some View {
        WeekenderShowcasePanel(
            profile: profile,
            nativeSongAssets: nativeSongAssets,
            eyebrow: "PV 626 / SONG SELECT",
            title: "Weekender Girl",
            detail: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.selectionBackgroundURL) ?? "song select art",
            compact: false
        )
        .frame(height: 268)
    }
}

private struct WeekenderLogoLockupView: View {
    let profile: DivaSongProfile
    let nativeSongAssets: NativeSongRuntimeAssets
    let compact: Bool

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let t = timeline.date.timeIntervalSinceReferenceDate

            GeometryReader { geometry in
                let orbitSize = min(geometry.size.width, geometry.size.height) * (compact ? 0.84 : 0.94)
                let logoWidth = geometry.size.width * (compact ? 0.76 : 0.82)
                let logoHeight = geometry.size.height * (compact ? 0.42 : 0.46)
                let stripWidth = geometry.size.width * 0.94
                let stripHeight = geometry.size.height * (compact ? 0.18 : 0.2)

                ZStack {
                    RoundedRectangle(cornerRadius: compact ? 24 : 32)
                        .fill(Color.black.opacity(0.22))
                        .overlay(
                            RoundedRectangle(cornerRadius: compact ? 24 : 32)
                                .stroke(Color.white.opacity(0.12), lineWidth: 1)
                        )

                    Circle()
                        .fill(profile.accent.opacity(compact ? 0.16 : 0.2))
                        .frame(width: orbitSize * 0.78, height: orbitSize * 0.78)
                        .blur(radius: compact ? 18 : 26)

                    if let orbitURL = nativeSongAssets.selectionOrbitURL {
                        NativeArtworkSurface(
                            url: orbitURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: compact ? 0.24 : 0.3,
                            contentMode: .fit
                        )
                        .frame(width: orbitSize, height: orbitSize)
                        .rotationEffect(.degrees(t * (compact ? 12 : 16)))
                        .offset(x: compact ? 2 : 6, y: compact ? -6 : -10)
                        .blendMode(.screen)

                        NativeArtworkSurface(
                            url: orbitURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: compact ? 0.12 : 0.16,
                            contentMode: .fit
                        )
                        .frame(width: orbitSize * 0.72, height: orbitSize * 0.72)
                        .rotationEffect(.degrees(-t * (compact ? 18 : 24)))
                        .offset(x: compact ? -18 : -24, y: compact ? 12 : 16)
                        .blendMode(.screen)
                    }

                    if let songStampURL = nativeSongAssets.songStampURL {
                        NativeArtworkSurface(
                            url: songStampURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: compact ? 0.2 : 0.24,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * (compact ? 0.28 : 0.24), height: geometry.size.height * (compact ? 0.28 : 0.24))
                        .rotationEffect(.degrees(-9))
                        .offset(x: geometry.size.width * 0.26, y: geometry.size.height * (compact ? 0.22 : 0.24))
                        .blendMode(.screen)
                    }

                    if let artworkURL = nativeSongAssets.artworkURL {
                        NativeArtworkSurface(
                            url: artworkURL,
                            fallbackGradient: LinearGradient(colors: [profile.secondary, profile.accent], startPoint: .leading, endPoint: .trailing),
                            opacity: 0.98,
                            contentMode: .fit
                        )
                        .frame(width: logoWidth, height: logoHeight)
                        .shadow(color: .black.opacity(0.35), radius: 22, y: 8)
                        .offset(y: compact ? -6 : -10)
                    } else {
                        VStack(spacing: 4) {
                            Text("WEEKENDER")
                            Text("GIRL")
                        }
                        .font(.system(size: compact ? 28 : 36, weight: .black, design: .rounded))
                        .foregroundStyle(.white)
                    }

                    if let stripURL = nativeSongAssets.selectionStripURL {
                        NativeArtworkSurface(
                            url: stripURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: compact ? 0.78 : 0.86,
                            contentMode: .fit
                        )
                        .frame(width: stripWidth, height: stripHeight)
                        .offset(y: geometry.size.height * (compact ? 0.28 : 0.31))
                        .shadow(color: profile.secondary.opacity(0.24), radius: 12)
                    }
                }
                .frame(width: geometry.size.width, height: geometry.size.height)
            }
        }
    }
}

private struct WeekenderShowcasePanel: View {
    let profile: DivaSongProfile
    let nativeSongAssets: NativeSongRuntimeAssets
    let eyebrow: String
    let title: String
    let detail: String
    let compact: Bool

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let t = timeline.date.timeIntervalSinceReferenceDate

            GeometryReader { geometry in
                ZStack(alignment: .topLeading) {
                    NativeArtworkSurface(
                        url: nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.artworkURL,
                        fallbackGradient: LinearGradient(
                            colors: [profile.secondary.opacity(0.86), profile.accent.opacity(0.72), Color.black.opacity(0.62)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        opacity: 0.9
                    )
                    .overlay(
                        LinearGradient(
                            colors: [Color.black.opacity(0.06), Color.black.opacity(0.16), Color.black.opacity(0.62)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )

                    Circle()
                        .fill(profile.secondary.opacity(compact ? 0.14 : 0.18))
                        .frame(width: geometry.size.width * 0.48, height: geometry.size.width * 0.48)
                        .blur(radius: compact ? 32 : 44)
                        .offset(x: geometry.size.width * 0.38 + cos(t * 0.36) * 24, y: geometry.size.height * 0.08)

                    if let songStampURL = nativeSongAssets.songStampURL {
                        NativeArtworkSurface(
                            url: songStampURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: compact ? 0.18 : 0.22,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * (compact ? 0.26 : 0.22), height: geometry.size.height * (compact ? 0.26 : 0.22))
                        .rotationEffect(.degrees(-11))
                        .offset(
                            x: geometry.size.width * (compact ? 0.66 : 0.7),
                            y: geometry.size.height * (compact ? 0.16 : 0.14)
                        )
                        .blendMode(.screen)
                    }

                    if let portraitURL = nativeSongAssets.heroPortraitURL {
                        NativeArtworkSurface(
                            url: portraitURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.98,
                            contentMode: .fit
                        )
                        .frame(
                            width: geometry.size.width * (compact ? 0.28 : 0.24),
                            height: geometry.size.height * (compact ? 0.92 : 0.96)
                        )
                        .offset(
                            x: geometry.size.width * (compact ? 0.3 : 0.34),
                            y: geometry.size.height * (compact ? 0.09 : 0.08)
                        )
                        .shadow(color: profile.accent.opacity(0.34), radius: 22, y: 12)
                    }

                    if let thumbnailURL = nativeSongAssets.songThumbnailDisplayURL {
                        NativeArtworkSurface(
                            url: thumbnailURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.92,
                            contentMode: .fit
                        )
                        .frame(
                            width: geometry.size.width * (compact ? 0.22 : 0.18),
                            height: geometry.size.height * (compact ? 0.32 : 0.28)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 20))
                        .overlay(
                            RoundedRectangle(cornerRadius: 20)
                                .stroke(Color.white.opacity(0.18), lineWidth: 1)
                        )
                        .offset(
                            x: geometry.size.width * (compact ? 0.64 : 0.72),
                            y: geometry.size.height * (compact ? 0.54 : 0.58)
                        )
                        .shadow(color: .black.opacity(0.28), radius: 18, y: 8)
                    }

                    WeekenderLogoLockupView(profile: profile, nativeSongAssets: nativeSongAssets, compact: compact)
                        .frame(
                            width: geometry.size.width * (compact ? 0.56 : 0.54),
                            height: geometry.size.height * (compact ? 0.54 : 0.5)
                        )
                        .offset(x: geometry.size.width * 0.05, y: geometry.size.height * (compact ? 0.18 : 0.2))

                    VStack(alignment: .leading, spacing: 8) {
                        Text(eyebrow)
                            .font(.system(size: 11, weight: .black, design: .monospaced))
                            .foregroundStyle(.white.opacity(0.76))
                        Text(title)
                            .font(.system(size: compact ? 22 : 28, weight: .black, design: .rounded))
                            .foregroundStyle(.white)
                        Text(detail)
                            .font(.system(size: compact ? 11 : 12, weight: .bold, design: .monospaced))
                            .foregroundStyle(.white.opacity(0.78))
                            .lineLimit(2)
                    }
                    .padding(18)
                    .background(
                        RoundedRectangle(cornerRadius: 20)
                            .fill(Color.black.opacity(0.28))
                    )
                    .padding(18)
                }
                .frame(width: geometry.size.width, height: geometry.size.height)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: compact ? 24 : 28))
        .overlay(
            RoundedRectangle(cornerRadius: compact ? 24 : 28)
                .stroke(Color.white.opacity(0.16), lineWidth: 1)
        )
    }
}

private struct WeekenderChromeBackdrop: View {
    let profile: DivaSongProfile
    let nativeSongAssets: NativeSongRuntimeAssets

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let t = timeline.date.timeIntervalSinceReferenceDate

            GeometryReader { geometry in
                ZStack {
                    NativeArtworkSurface(
                        url: nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.artworkURL,
                        fallbackGradient: LinearGradient(
                            colors: [
                                profile.secondary.opacity(0.82),
                                profile.accent.opacity(0.72),
                                Color.black.opacity(0.88),
                            ],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        opacity: 0.82
                    )
                    .frame(width: geometry.size.width, height: geometry.size.height)
                    .scaleEffect(1.16)
                    .blur(radius: 24)
                    .overlay(
                        LinearGradient(
                            colors: [
                                Color.black.opacity(0.18),
                                Color.black.opacity(0.34),
                                Color.black.opacity(0.72),
                            ],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )

                    if let clearBackgroundURL = nativeSongAssets.selectionBackgroundURL {
                        NativeArtworkSurface(
                            url: clearBackgroundURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.22
                        )
                        .frame(width: geometry.size.width * 1.08, height: geometry.size.height * 1.08)
                        .scaleEffect(1.02 + CGFloat(sin(t * 0.18)) * 0.02)
                        .offset(x: geometry.size.width * 0.06, y: -geometry.size.height * 0.04)
                    }

                    if let orbitURL = nativeSongAssets.selectionOrbitURL {
                        NativeArtworkSurface(
                            url: orbitURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.2,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * 0.58, height: geometry.size.width * 0.58)
                        .rotationEffect(.degrees(t * 11))
                        .offset(x: geometry.size.width * 0.28, y: -geometry.size.height * 0.12)
                        .blendMode(.screen)

                        NativeArtworkSurface(
                            url: orbitURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.12,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * 0.42, height: geometry.size.width * 0.42)
                        .rotationEffect(.degrees(-t * 17))
                        .offset(x: -geometry.size.width * 0.22, y: geometry.size.height * 0.16)
                        .blendMode(.plusLighter)
                    }

                    if let stripURL = nativeSongAssets.selectionStripURL {
                        NativeArtworkSurface(
                            url: stripURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.2,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * 0.86, height: geometry.size.height * 0.16)
                        .rotationEffect(.degrees(-3.5))
                        .offset(x: geometry.size.width * 0.08, y: -geometry.size.height * 0.24)
                        .blendMode(.screen)

                        NativeArtworkSurface(
                            url: stripURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.14,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * 0.92, height: geometry.size.height * 0.16)
                        .rotationEffect(.degrees(4.5))
                        .offset(x: -geometry.size.width * 0.06, y: geometry.size.height * 0.28)
                        .blendMode(.plusLighter)
                    }

                    if let moduleURL = nativeSongAssets.selectionModuleURL ?? nativeSongAssets.heroPortraitURL {
                        NativeArtworkSurface(
                            url: moduleURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.42,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * 0.36, height: geometry.size.height * 0.86)
                        .offset(x: geometry.size.width * 0.24, y: geometry.size.height * 0.08)
                        .shadow(color: profile.accent.opacity(0.2), radius: 24, y: 10)
                    }

                    if let artworkURL = nativeSongAssets.artworkURL {
                        NativeArtworkSurface(
                            url: artworkURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.12,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * 0.42, height: geometry.size.height * 0.24)
                        .offset(x: -geometry.size.width * 0.24, y: -geometry.size.height * 0.18)
                        .blendMode(.screen)
                    }

                    if let songStampURL = nativeSongAssets.songStampURL {
                        NativeArtworkSurface(
                            url: songStampURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.18,
                            contentMode: .fit
                        )
                        .frame(width: geometry.size.width * 0.1, height: geometry.size.width * 0.1)
                        .rotationEffect(.degrees(-13))
                        .offset(x: geometry.size.width * 0.34, y: -geometry.size.height * 0.24)
                        .blendMode(.plusLighter)
                    }

                    if let sceneRingURL = nativeSongAssets.stageSceneTextureURL(index: 48) ?? nativeSongAssets.stageSceneTextureURL(index: 54) {
                        NativeArtworkSurface(
                            url: sceneRingURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.14
                        )
                        .frame(width: geometry.size.width * 0.72, height: geometry.size.width * 0.72)
                        .offset(x: -geometry.size.width * 0.24, y: geometry.size.height * 0.1)
                        .blendMode(.screen)
                    }

                    if let scenePatternURL = nativeSongAssets.stageSceneTextureURL(index: 52) ?? nativeSongAssets.stageSceneTextureURL(index: 57) {
                        NativeArtworkSurface(
                            url: scenePatternURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.08
                        )
                        .frame(width: geometry.size.width * 1.04, height: geometry.size.height * 0.32)
                        .offset(y: geometry.size.height * 0.32)
                        .blendMode(.plusLighter)
                    }

                    LinearGradient(
                        colors: [
                            Color.black.opacity(0.14),
                            Color.black.opacity(0.22),
                            Color.black.opacity(0.82),
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                }
                .ignoresSafeArea()
            }
        }
    }
}

private struct NativeControlGlyphView: View {
    let assets: NativeSongRuntimeAssets
    let spriteName: String?
    let fallbackLabel: String
    let accent: Color
    let size: CGFloat

    var body: some View {
        if let spriteName,
           let spriteURL = assets.gameplayCommonSpriteURL(named: spriteName) {
            NativeArtworkSurface(
                url: spriteURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.98,
                contentMode: .fit
            )
            .frame(width: size * 1.04, height: size)
            .shadow(color: accent.opacity(0.3), radius: 10)
        } else {
            Text(fallbackLabel)
                .font(.system(size: size * 0.32, weight: .black, design: .rounded))
                .foregroundStyle(.white)
                .frame(width: size, height: size)
                .background(
                    Circle()
                        .fill(accent.opacity(0.32))
                )
                .overlay(
                    Circle()
                        .stroke(accent.opacity(0.92), lineWidth: 1.2)
                )
        }
    }
}

private struct WeekenderActionTile: View {
    let assets: NativeSongRuntimeAssets
    let spriteName: String?
    let fallbackLabel: String
    let title: String
    let subtitle: String
    let accent: Color
    let isSelected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 16) {
                NativeControlGlyphView(
                    assets: assets,
                    spriteName: spriteName,
                    fallbackLabel: fallbackLabel,
                    accent: accent,
                    size: 38
                )
                VStack(alignment: .leading, spacing: 6) {
                    Text(title)
                        .font(.system(size: 23, weight: .black, design: .rounded))
                        .foregroundStyle(.white)
                    Text(subtitle)
                        .font(.system(size: 13, weight: .bold, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.76))
                }
                Spacer()
                NativeGameplayLaneSyncStripView(assets: assets, height: 20, spacing: 6)
                    .opacity(isSelected ? 0.96 : 0.34)
                Image(systemName: "chevron.right")
                    .font(.system(size: 18, weight: .black))
                    .foregroundStyle(.white.opacity(isSelected ? 0.94 : 0.38))
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 18)
            .background(
                DivaChromePanelBackground(
                    accent: accent,
                    secondary: .white,
                    overlayURL: assets.selectionStripURL ?? assets.selectionOrbitURL,
                    slant: 20
                )
            )
            .overlay(
                DivaSlantedPanelShape(slant: 20)
                    .stroke(accent.opacity(isSelected ? 0.96 : 0.64), lineWidth: isSelected ? 1.8 : 1.1)
            )
            .shadow(color: isSelected ? accent.opacity(0.24) : .clear, radius: 16, y: 8)
            .scaleEffect(isSelected ? 1.01 : 1.0)
        }
        .buttonStyle(.plain)
    }
}

private struct MainMenuView: View {
    let profile: DivaSongProfile
    let nativeSongAssets: NativeSongRuntimeAssets
    let bootTitleFrameURL: URL?
    let bestScore: Int
    let playCount: Int
    let selectedEntry: MainMenuSelection
    let showsArchiveLab: Bool
    let onGameStart: () -> Void
    let onArchiveLab: () -> Void
    let onBackToTitle: () -> Void

    var body: some View {
        ZStack {
            WeekenderChromeBackdrop(profile: profile, nativeSongAssets: nativeSongAssets)
            if let bootTitleFrameURL {
                NativeArtworkSurface(
                    url: bootTitleFrameURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.15
                )
                .ignoresSafeArea()
                .scaleEffect(1.06)
                .blur(radius: 12)
                .saturation(1.06)
                .blendMode(.screen)
                .overlay(
                    LinearGradient(
                        colors: [
                            Color.black.opacity(0.04),
                            Color.clear,
                            Color.black.opacity(0.18),
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
            }

            HStack(spacing: 32) {
                VStack(alignment: .leading, spacing: 18) {
                    Text("MAIN MENU")
                        .font(.system(size: 50, weight: .black, design: .rounded))
                        .foregroundStyle(.white)
                    Text("SELECT MODE / WEEKENDER GIRL ROUTE")
                        .font(.system(size: 15, weight: .bold, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.76))

                    DivaChromePanel(
                        accent: profile.secondary,
                        secondary: profile.accent,
                        overlayURL: nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.selectionStripURL,
                        slant: 26
                    ) {
                        VStack(alignment: .leading, spacing: 16) {
                            if let artworkURL = nativeSongAssets.artworkURL {
                                NativeArtworkSurface(
                                    url: artworkURL,
                                    fallbackGradient: LinearGradient(colors: [profile.secondary, profile.accent], startPoint: .leading, endPoint: .trailing),
                                    opacity: 0.98,
                                    contentMode: .fit
                                )
                                .frame(maxWidth: 520, minHeight: 110, maxHeight: 132, alignment: .leading)
                            }
                            Text("SONG SELECT / LIVE / DATA ROOM")
                                .font(.system(size: 20, weight: .bold, design: .rounded))
                                .foregroundStyle(.white)
                            NativeGameplayLaneSyncStripView(assets: nativeSongAssets, height: 26, spacing: 8)
                            HStack(spacing: 12) {
                                MetricCard(title: "Best", value: bestScore.formatted(), color: profile.secondary)
                                MetricCard(title: "Plays", value: playCount.formatted(), color: profile.accent)
                                if nativeSongAssets.selectionOrbitURL != nil {
                                    MetricCard(title: "UI", value: "REAL", color: profile.tertiary)
                                }
                                if nativeSongAssets.selectionModuleURL != nil {
                                    MetricCard(title: "MOD", value: "SELECT", color: .white)
                                }
                            }
                        }
                    }

                    menuVisualPanel

                    Spacer()
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                VStack(spacing: 16) {
                    WeekenderActionTile(
                        assets: nativeSongAssets,
                        spriteName: "BUTTON_MARU_SYNC",
                        fallbackLabel: "START",
                        title: "GAME START",
                        subtitle: "song select / live setup",
                        accent: profile.accent,
                        isSelected: selectedEntry == .gameStart,
                        action: onGameStart
                    )
                    if showsArchiveLab {
                        WeekenderActionTile(
                            assets: nativeSongAssets,
                            spriteName: "BUTTON_SANKAKU_SYNC",
                            fallbackLabel: "LAB",
                            title: "ARCHIVE LAB",
                            subtitle: "asset viewer / debug route",
                            accent: profile.secondary,
                            isSelected: selectedEntry == .archiveLab,
                            action: onArchiveLab
                        )
                    }
                    WeekenderActionTile(
                        assets: nativeSongAssets,
                        spriteName: "BUTTON_BATSU_SYNC",
                        fallbackLabel: "BACK",
                        title: "TITLE",
                        subtitle: "back to title",
                        accent: profile.tertiary,
                        isSelected: selectedEntry == .title,
                        action: onBackToTitle
                    )
                }
                .frame(width: 500)
            }
            .padding(56)
        }
    }

    private var menuVisualPanel: some View {
        WeekenderShowcasePanel(
            profile: profile,
            nativeSongAssets: nativeSongAssets,
            eyebrow: "WEEKENDER GIRL / MAIN MENU",
            title: "Weekender Girl / neon runway",
            detail: "logo / orbit / strip / portrait",
            compact: true
        )
        .frame(height: 228)
    }

}

private struct SongSelectView: View {
    let profile: DivaSongProfile
    let song: SongSummary?
    let availableDifficulties: [ChartDifficultySummary]
    @Binding var selectedDifficultyKey: String
    let canStartPlayback: Bool
    let bestScore: Int
    let isCleared: Bool
    let bootAssets: [String: BootAssetSummary]
    let openingMovieOverrideURL: URL?
    let nativeSongAssets: NativeSongRuntimeAssets
    let selectedAction: SongSelectActionSelection
    let showsArchiveLab: Bool
    let onStart: () -> Void
    let onBack: () -> Void
    let onArchiveLab: () -> Void

    var body: some View {
        ZStack {
            WeekenderChromeBackdrop(profile: profile, nativeSongAssets: nativeSongAssets)

            HStack(alignment: .top, spacing: 28) {
                VStack(alignment: .leading, spacing: 18) {
                    Text("SONG SELECT")
                        .font(.system(size: 42, weight: .black, design: .rounded))
                        .foregroundStyle(.white)
                    Text(profile.title)
                        .font(.system(size: 56, weight: .heavy, design: .rounded))
                        .foregroundStyle(profile.accent)
                    Text(profile.subtitle)
                        .font(.title3)
                        .foregroundStyle(.white.opacity(0.82))
                    Text(profile.tagline)
                        .font(.system(size: 14, weight: .semibold, design: .monospaced))
                        .foregroundStyle(profile.secondary)

                    songHeroCard

                    DivaChromePanel(
                        accent: profile.secondary,
                        secondary: profile.accent,
                        overlayURL: nativeSongAssets.selectionStripURL ?? nativeSongAssets.selectionOrbitURL,
                        slant: 22,
                        padding: EdgeInsets(top: 14, leading: 16, bottom: 14, trailing: 16)
                    ) {
                        HStack(spacing: 14) {
                            Button {
                                onStart()
                            } label: {
                                HStack(spacing: 10) {
                                    NativeControlGlyphView(
                                        assets: nativeSongAssets,
                                        spriteName: "BUTTON_MARU_SYNC",
                                        fallbackLabel: "START",
                                        accent: profile.accent,
                                        size: 28
                                    )
                                    Text("START")
                                }
                            }
                            .buttonStyle(DivaPrimaryButtonStyle(accent: profile.accent, selected: selectedAction == .start))
                            .disabled(song == nil || !canStartPlayback)

                            if showsArchiveLab {
                                Button {
                                    onArchiveLab()
                                } label: {
                                    HStack(spacing: 10) {
                                        NativeControlGlyphView(
                                            assets: nativeSongAssets,
                                            spriteName: "BUTTON_SANKAKU_SYNC",
                                            fallbackLabel: "LAB",
                                            accent: profile.secondary,
                                            size: 26
                                        )
                                        Text("ARCHIVE LAB")
                                    }
                                }
                                .buttonStyle(DivaSecondaryButtonStyle(accent: profile.secondary, selected: selectedAction == .archiveLab))
                            }

                            Button {
                                onBack()
                            } label: {
                                HStack(spacing: 10) {
                                    NativeControlGlyphView(
                                        assets: nativeSongAssets,
                                        spriteName: "BUTTON_BATSU_SYNC",
                                        fallbackLabel: "BACK",
                                        accent: profile.tertiary,
                                        size: 26
                                    )
                                    Text("BACK")
                                }
                            }
                            .buttonStyle(DivaSecondaryButtonStyle(accent: profile.tertiary, selected: selectedAction == .back))
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                VStack(alignment: .leading, spacing: 16) {
                    Text("Difficulty")
                        .font(.title2.bold())
                        .foregroundStyle(.white)

                    HStack(spacing: 10) {
                        ForEach(availableDifficulties) { difficulty in
                            difficultyCard(difficulty)
                        }
                    }

                    difficultyMeter
                    MetricCard(title: "Best", value: bestScore.formatted(), color: profile.secondary)
                    MetricCard(title: "Clear", value: isCleared ? "CLEAR" : "NEW", color: profile.accent)
                    MetricCard(title: "BPM", value: "132", color: profile.tertiary)

                    if nativeDebugUIEnabled {
                        assetCard(
                            title: "Opening Movie",
                            value: NativeAssetOverrideSupport.shortDisplayPath(openingMovieOverrideURL)
                                ?? bootAssets["opening_movie"]?.path
                                ?? "pending"
                        )
                        assetCard(
                            title: "Song Audio",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.audioURL)
                                ?? song?.audioPath
                                ?? "pending"
                        )
                        assetCard(
                            title: "Chart",
                            value: NativeAssetOverrideSupport.shortDisplayPath(chartOverrideURL)
                                ?? selectedDifficulty?.chartPath
                                ?? "pending"
                        )
                        assetCard(
                            title: "PV Scene",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.pvPresentationURL) ?? "native pv scene pending"
                        )
                        assetCard(
                            title: "Item Prop",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.itemObjectURL ?? nativeSongAssets.itemTextureURL(index: 0))
                                ?? "native item prop pending"
                        )
                        assetCard(
                            title: "Song Artwork",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.artworkURL) ?? "decoded artwork pending"
                        )
                        assetCard(
                            title: "Select BG",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.selectionBackgroundURL) ?? "decoded select art pending"
                        )
                        assetCard(
                            title: "Select Orbit",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.selectionOrbitURL) ?? "decoded orbit pending"
                        )
                        assetCard(
                            title: "Select Strip",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.selectionStripURL) ?? "decoded strip pending"
                        )
                        assetCard(
                            title: "Portrait",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.heroPortraitURL) ?? "decoded portrait pending"
                        )
                        assetCard(
                            title: "Thumb",
                            value: NativeAssetOverrideSupport.shortDisplayPath(nativeSongAssets.songThumbnailDisplayURL) ?? "decoded thumb pending"
                        )
                        assetCard(title: "Stored Size", value: "\(selectedDifficulty?.storedSize ?? 0) bytes")
                    } else {
                        assetCard(title: "Opening", value: openingMovieOverrideURL != nil ? "OPENING SET" : "BOOT LOAD")
                        assetCard(title: "Song Audio", value: nativeSongAssets.audioURL != nil ? "TRACK SET" : "TRACK LOAD")
                        assetCard(title: "Chart", value: canStartPlayback ? "\(selectedDifficulty?.label ?? "Chart") ROUTE" : "ROUTE CHECK")
                        assetCard(
                            title: "Select Chrome",
                            value: nativeSongAssets.selectionOrbitURL != nil && nativeSongAssets.selectionStripURL != nil
                                ? "ORBIT + STRIP"
                                : "CHROME TUNE"
                        )
                        assetCard(title: "Portrait", value: nativeSongAssets.heroPortraitURL != nil ? "MODULE SET" : "MODULE SCAN")
                        assetCard(title: "Thumb", value: nativeSongAssets.songThumbnailDisplayURL != nil ? "JACKET ART" : "JACKET SCAN")
                    }
                }
                .frame(width: 420)
            }
            .padding(44)
        }
    }

    private var selectedDifficulty: ChartDifficultySummary? {
        availableDifficulties.first(where: { $0.key == selectedDifficultyKey }) ?? availableDifficulties.first
    }

    private var chartOverrideURL: URL? {
        nativeSongAssets.chartURL(for: selectedDifficulty?.key)
    }

    private var selectedDifficultyLevel: Int {
        weekenderDifficultyLevel(for: selectedDifficulty?.key ?? "normal")
    }

    private var authoredReadinessCount: Int {
        [
            nativeSongAssets.audioURL != nil,
            chartOverrideURL != nil,
            nativeSongAssets.selectionBackgroundURL != nil,
            nativeSongAssets.selectionOrbitURL != nil,
            nativeSongAssets.selectionStripURL != nil,
            nativeSongAssets.heroPortraitURL != nil,
            nativeSongAssets.songThumbnailDisplayURL != nil,
            nativeSongAssets.pvPresentationURL != nil,
        ]
        .filter { $0 }
        .count
    }

    private var songHeroCard: some View {
        let audioSignature = payloadVisualSignature(from: song?.audioProbe, fallbackSeed: "pv_626_audio")
        let chartSignature = payloadVisualSignature(from: selectedDifficulty?.payloadProbe, fallbackSeed: selectedDifficulty?.chartPath ?? "pv_626_chart")

        return ZStack(alignment: .bottomLeading) {
            WeekenderShowcasePanel(
                profile: profile,
                nativeSongAssets: nativeSongAssets,
                eyebrow: "SONG SELECT / PV 626",
                title: profile.title,
                detail: profile.subtitle,
                compact: false
            )
            VStack {
                if nativeDebugUIEnabled {
                    HStack(spacing: 14) {
                        ProbeSpectrumView(signature: audioSignature, accent: profile.secondary, height: 94)
                        ProbeSpectrumView(signature: chartSignature, accent: profile.tertiary, height: 94)
                    }
                    .padding(.horizontal, 24)
                    .padding(.top, 24)
                } else {
                    HStack(alignment: .top, spacing: 14) {
                        DivaChromePanel(
                            accent: profile.secondary,
                            secondary: profile.accent,
                            overlayURL: nativeSongAssets.selectionStripURL ?? nativeSongAssets.selectionOrbitURL,
                            slant: 20,
                            padding: EdgeInsets(top: 12, leading: 14, bottom: 12, trailing: 14)
                        ) {
                            VStack(alignment: .leading, spacing: 10) {
                                Text("LIVE CONTROL")
                                    .font(.system(size: 10, weight: .black, design: .monospaced))
                                    .foregroundStyle(.white.opacity(0.68))
                                NativeGameplayLaneSyncStripView(assets: nativeSongAssets, height: 28, spacing: 8)
                                HStack(spacing: 10) {
                                    capsuleLabel(text: "TRACK SET", accent: profile.secondary)
                                    capsuleLabel(text: selectedDifficulty?.label.uppercased() ?? "EXTREME", accent: profile.tertiary)
                                }
                            }
                        }
                        .frame(width: 320)

                        Spacer()

                        HStack(spacing: 10) {
                            MetricCard(title: "Lv", value: "\(selectedDifficultyLevel)", color: profile.tertiary)
                            MetricCard(title: "BPM", value: "132", color: profile.secondary)
                            MetricCard(title: "Set", value: "\(authoredReadinessCount)", color: profile.accent)
                        }
                    }
                    .padding(.horizontal, 24)
                    .padding(.top, 24)
                }
                Spacer()
            }
            VStack(alignment: .leading, spacing: 12) {
                Text("PV 626 / Weekender Girl")
                    .font(.system(size: 18, weight: .black, design: .rounded))
                    .foregroundStyle(.white)
                Text(
                        nativeDebugUIEnabled
                            ? (song.map { "\($0.assetCount) assets / \($0.difficulties.count) difficulties / \($0.archiveHits.first?.name ?? "diva_main.cpk")" } ?? "catalog pending")
                            : (
                                song == nil
                                    ? "catalog sync / runway live prep"
                                    : (canStartPlayback ? "\(selectedDifficulty?.label ?? "Extreme") / BPM 132 / author live route" : "decode pending")
                            )
                )
                    .font(.system(size: 13, weight: .medium, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.82))
                Text("electro pop runway / neon chorus / Miku live")
                    .font(.headline)
                    .foregroundStyle(.white)
                HStack(spacing: 10) {
                    if nativeDebugUIEnabled {
                        capsuleLabel(
                            text: nativeSongAssets.audioURL != nil ? "SONG READY" : "AUDIO \(audioSignature.headline.uppercased())",
                            accent: profile.secondary
                        )
                        capsuleLabel(
                            text: canStartPlayback ? "CHART READY" : "CHART \(chartSignature.detail.uppercased())",
                            accent: profile.tertiary
                        )
                    } else {
                        capsuleLabel(text: nativeSongAssets.audioURL != nil ? "TRACK SET" : "TRACK LOAD", accent: profile.secondary)
                        capsuleLabel(text: canStartPlayback ? "READY TO START" : "ROUTE CHECK", accent: profile.tertiary)
                    }
                    if nativeSongAssets.artworkURL != nil {
                        capsuleLabel(text: "LOGO READY", accent: profile.secondary)
                    }
                    if nativeSongAssets.selectionBackgroundURL != nil {
                        capsuleLabel(text: "SELECT BG", accent: .white)
                    }
                    if nativeSongAssets.selectionOrbitURL != nil {
                        capsuleLabel(text: "ORBIT", accent: profile.secondary)
                    }
                    if nativeSongAssets.selectionStripURL != nil {
                        capsuleLabel(text: "STRIP", accent: profile.tertiary)
                    }
                    if nativeSongAssets.heroPortraitURL != nil {
                        capsuleLabel(text: nativeDebugUIEnabled ? "MODULE" : "MODULE SET", accent: profile.accent)
                    }
                    if nativeSongAssets.songThumbnailDisplayURL != nil {
                        capsuleLabel(text: nativeDebugUIEnabled ? "JACKET" : "JACKET ART", accent: .white)
                    }
                    if nativeSongAssets.pvPresentationURL != nil {
                        capsuleLabel(text: nativeDebugUIEnabled ? "PV SCENE" : "PV READY", accent: .white)
                    }
                    if nativeSongAssets.itemObjectURL != nil || nativeSongAssets.itemTextureURL(index: 0) != nil {
                        capsuleLabel(text: nativeDebugUIEnabled ? "PROP" : "STAGE PROP", accent: profile.secondary)
                    }
                }
            }
            .padding(26)
        }
        .frame(height: 280)
    }

    private var difficultyMeter: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("STYLE RATING")
                    .font(.system(size: 11, weight: .black, design: .rounded))
                    .foregroundStyle(.white.opacity(0.68))
                Spacer()
                Text("LV \(weekenderDifficultyLevel(for: selectedDifficulty?.key ?? "normal"))")
                    .font(.system(size: 12, weight: .bold, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.88))
            }
            HStack(spacing: 6) {
                ForEach(0..<10, id: \.self) { index in
                    Image(systemName: index < weekenderDifficultyLevel(for: selectedDifficulty?.key ?? "normal") ? "star.fill" : "star")
                        .font(.system(size: 12, weight: .black))
                        .foregroundStyle(index < weekenderDifficultyLevel(for: selectedDifficulty?.key ?? "normal") ? profile.tertiary : .white.opacity(0.18))
                }
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 18)
                .fill(Color.black.opacity(0.28))
        )
    }

    private func difficultyCard(_ difficulty: ChartDifficultySummary) -> some View {
        let isSelected = difficulty.key == selectedDifficultyKey
        let level = weekenderDifficultyLevel(for: difficulty.key)

        return Button {
            selectedDifficultyKey = difficulty.key
        } label: {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(difficulty.label.uppercased())
                            .font(.system(size: 13, weight: .black, design: .rounded))
                            .foregroundStyle(.white)
                        Text("PV 626")
                            .font(.system(size: 10, weight: .bold, design: .monospaced))
                            .foregroundStyle(.white.opacity(0.66))
                    }
                    Spacer()
                    NativeGameplayNumberStripView(
                        assets: nativeSongAssets,
                        prefix: "CHANCE_NUM",
                        value: "\(level)",
                        minDigits: 1,
                        spacing: 1,
                        height: 18
                    )
                }

                HStack(spacing: 4) {
                    ForEach(0..<10, id: \.self) { index in
                        RoundedRectangle(cornerRadius: 4)
                            .fill(index < level ? profile.tertiary.opacity(0.92) : Color.white.opacity(0.12))
                            .frame(height: index.isMultiple(of: 2) ? 10 : 7)
                    }
                }

                if isSelected {
                    NativeGameplayLaneSyncStripView(assets: nativeSongAssets, height: 18, spacing: 5)
                } else {
                    Text("SELECT")
                        .font(.system(size: 10, weight: .black, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.56))
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                DivaChromePanelBackground(
                    accent: isSelected ? profile.accent : profile.secondary,
                    secondary: profile.tertiary,
                    overlayURL: nativeSongAssets.selectionStripURL ?? nativeSongAssets.selectionOrbitURL,
                    slant: 18
                )
            )
            .overlay(
                DivaSlantedPanelShape(slant: 18)
                    .stroke((isSelected ? profile.accent : Color.white.opacity(0.2)).opacity(0.96), lineWidth: isSelected ? 1.8 : 1)
            )
            .shadow(color: isSelected ? profile.accent.opacity(0.28) : .clear, radius: 14, y: 8)
            .scaleEffect(isSelected ? 1.015 : 1.0)
        }
        .buttonStyle(.plain)
    }

    private func capsuleLabel(text: String, accent: Color) -> some View {
        Text(text)
            .font(.system(size: 11, weight: .bold, design: .monospaced))
            .foregroundStyle(.white.opacity(0.86))
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                Capsule()
                    .fill(Color.black.opacity(0.28))
            )
            .overlay(
                Capsule()
                    .stroke(accent.opacity(0.84), lineWidth: 1)
            )
    }

    private func assetCard(title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title.uppercased())
                .font(.system(size: 12, weight: .black, design: .rounded))
                .foregroundStyle(.white.opacity(0.72))
            Text(value)
                .font(.system(size: 13, weight: .medium, design: .monospaced))
                .foregroundStyle(.white)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 18)
                .fill(Color.black.opacity(0.28))
        )
    }
}

private struct StageIntroView: View {
    let profile: DivaSongProfile
    let song: SongSummary?
    let nativeSongAssets: NativeSongRuntimeAssets
    let countdownValue: Int
    let difficulty: ChartDifficultySummary?

    private var audioSignature: PayloadVisualSignature {
        payloadVisualSignature(from: song?.audioProbe, fallbackSeed: "pv_626_audio")
    }

    private var chartSignature: PayloadVisualSignature {
        payloadVisualSignature(from: difficulty?.payloadProbe, fallbackSeed: difficulty?.chartPath ?? "pv_626_chart")
    }

    private var difficultyLevel: Int {
        weekenderDifficultyLevel(for: difficulty?.key ?? "extreme")
    }

    var body: some View {
        ZStack {
            WeekenderChromeBackdrop(profile: profile, nativeSongAssets: nativeSongAssets)

            VStack(spacing: 28) {
                Spacer()
                HStack(alignment: .center, spacing: 28) {
                    VStack(alignment: .leading, spacing: 14) {
                        Text("LIVE START")
                            .font(.system(size: 22, weight: .black, design: .rounded))
                            .foregroundStyle(.white.opacity(0.84))
                        WeekenderLogoLockupView(profile: profile, nativeSongAssets: nativeSongAssets, compact: true)
                            .frame(width: 360, height: 156)
                        Text(difficulty?.label ?? "Extreme")
                            .font(.system(size: 24, weight: .heavy, design: .rounded))
                            .foregroundStyle(profile.secondary)
                        Text(nativeDebugUIEnabled ? "runway standby / live start" : "live start / neon runway standby")
                            .font(.headline)
                            .foregroundStyle(.white.opacity(0.72))

                        if nativeDebugUIEnabled {
                            HStack(spacing: 12) {
                                probeBadge(title: "AUDIO", signature: audioSignature, accent: profile.secondary)
                                probeBadge(title: "CHART", signature: chartSignature, accent: profile.accent)
                            }
                        } else {
                            HStack(spacing: 10) {
                                statusCapsule(text: nativeSongAssets.audioURL != nil ? "TRACK SET" : "TRACK LOAD", accent: profile.secondary)
                                statusCapsule(text: "BPM 132", accent: profile.tertiary)
                                statusCapsule(text: "LIVE READY", accent: profile.accent)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)

                    ZStack {
                        RoundedRectangle(cornerRadius: 34)
                            .fill(Color.black.opacity(0.26))
                        NativeArtworkSurface(
                            url: nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.artworkURL,
                            fallbackGradient: LinearGradient(
                                colors: [profile.secondary.opacity(0.78), profile.accent.opacity(0.62), Color.black.opacity(0.6)],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            ),
                            opacity: 0.9
                        )
                        .overlay(
                            LinearGradient(
                                colors: [Color.black.opacity(0.08), Color.black.opacity(0.24), Color.black.opacity(0.58)],
                                startPoint: .top,
                                endPoint: .bottom
                            )
                        )

                        if nativeSongAssets.heroPortraitURL != nil {
                            NativeArtworkSurface(
                                url: nativeSongAssets.heroPortraitURL,
                                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                                opacity: 0.95
                            )
                            .frame(width: 140, height: 228)
                            .offset(x: 78, y: 26)
                        }

                        Circle()
                            .fill(profile.accent.opacity(0.18))
                            .frame(width: 260, height: 260)
                            .blur(radius: 18)
                        Circle()
                            .stroke(profile.secondary.opacity(0.8), lineWidth: 3)
                            .frame(width: 228, height: 228)
                        if nativeSongAssets.gameplayCommonSpriteURL(named: "CHANCE_NUM_00") != nil {
                            NativeGameplayNumberStripView(
                                assets: nativeSongAssets,
                                prefix: "CHANCE_NUM",
                                value: "\(countdownValue)",
                                minDigits: 1,
                                spacing: 1,
                                height: 74
                            )
                        } else {
                            Text("\(countdownValue)")
                                .font(.system(size: 132, weight: .black, design: .rounded))
                                .foregroundStyle(profile.accent)
                        }
                    }
                    .frame(width: 320, height: 320)
                    .clipShape(RoundedRectangle(cornerRadius: 34))
                    .overlay(
                        RoundedRectangle(cornerRadius: 34)
                            .stroke(Color.white.opacity(0.18), lineWidth: 1)
                    )
                }

                if nativeDebugUIEnabled {
                    VStack(spacing: 14) {
                        ProbeSpectrumView(signature: audioSignature, accent: profile.secondary, height: 96)
                        ProbeSpectrumView(signature: chartSignature, accent: profile.accent, height: 72)
                        HStack(spacing: 10) {
                            ForEach(0..<4, id: \.self) { lane in
                                HStack(spacing: 8) {
                                    Text(laneGlyph(lane))
                                        .font(.system(size: 16, weight: .black, design: .rounded))
                                    Text(laneDivaName(lane))
                                        .font(.system(size: 11, weight: .black, design: .monospaced))
                                }
                                .foregroundStyle(.white)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 8)
                                .background(
                                    Capsule()
                                        .fill(laneColor(lane).opacity(0.26))
                                )
                                .overlay(
                                    Capsule()
                                        .stroke(laneColor(lane), lineWidth: 1)
                                )
                            }
                        }
                    }
                    .padding(24)
                    .background(
                        RoundedRectangle(cornerRadius: 30)
                            .fill(Color.black.opacity(0.24))
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 30)
                            .stroke(Color.white.opacity(0.14), lineWidth: 1)
                    )
                } else {
                    HStack(spacing: 18) {
                        DivaChromePanel(
                            accent: profile.secondary,
                            secondary: profile.accent,
                            overlayURL: nativeSongAssets.selectionStripURL ?? nativeSongAssets.selectionOrbitURL,
                            slant: 24
                        ) {
                            VStack(alignment: .leading, spacing: 12) {
                                Text("LIVE CONTROL")
                                    .font(.system(size: 11, weight: .black, design: .monospaced))
                                    .foregroundStyle(.white.opacity(0.68))
                                NativeGameplayLaneSyncStripView(assets: nativeSongAssets, height: 30, spacing: 10)
                                HStack(spacing: 12) {
                                    MetricCard(title: "Lv", value: "\(difficultyLevel)", color: profile.tertiary)
                                    MetricCard(title: "BPM", value: "132", color: profile.secondary)
                                    MetricCard(title: "Mode", value: "LIVE", color: profile.accent)
                                }
                            }
                        }

                        DivaChromePanel(
                            accent: profile.accent,
                            secondary: profile.tertiary,
                            overlayURL: nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.selectionStripURL,
                            slant: 24
                        ) {
                            HStack(spacing: 18) {
                                VStack(alignment: .leading, spacing: 6) {
                                    Text("COUNTDOWN")
                                        .font(.system(size: 11, weight: .black, design: .monospaced))
                                        .foregroundStyle(.white.opacity(0.68))
                                    Text("LIVE START")
                                        .font(.system(size: 22, weight: .black, design: .rounded))
                                        .foregroundStyle(.white)
                                }
                                Spacer()
                                NativeGameplayNumberStripView(
                                    assets: nativeSongAssets,
                                    prefix: "CHANCE_NUM",
                                    value: "\(countdownValue)",
                                    minDigits: 1,
                                    spacing: 1,
                                    height: 32
                                )
                            }
                        }
                        .frame(width: 320)
                    }
                }

                Spacer()
            }
            .padding(44)
        }
    }

    private func probeBadge(title: String, signature: PayloadVisualSignature, accent: Color) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.system(size: 11, weight: .black, design: .rounded))
                .foregroundStyle(.white.opacity(0.7))
            Text(signature.headline)
                .font(.system(size: 15, weight: .bold, design: .rounded))
                .foregroundStyle(.white)
            Text(signature.detail)
                .font(.system(size: 11, weight: .semibold, design: .monospaced))
                .foregroundStyle(.white.opacity(0.74))
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: 18)
                .fill(Color.black.opacity(0.26))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 18)
                .stroke(accent.opacity(0.85), lineWidth: 1)
        )
    }

    private func statusCapsule(text: String, accent: Color) -> some View {
        Text(text)
            .font(.system(size: 11, weight: .bold, design: .monospaced))
            .foregroundStyle(.white.opacity(0.86))
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                Capsule()
                    .fill(Color.black.opacity(0.28))
            )
            .overlay(
                Capsule()
                    .stroke(accent.opacity(0.84), lineWidth: 1)
            )
    }
}

private struct StagePlayView: View {
    let profile: DivaSongProfile
    let song: SongSummary
    let difficulty: ChartDifficultySummary?
    let onRetry: () -> Void
    let onReturnToMenu: () -> Void

    @EnvironmentObject private var runtime: GameRuntime
    @EnvironmentObject private var saveStore: SaveStore

    private var estimatedAccuracy: Double {
        let noteCount = max(runtime.timeline?.notes.count ?? 0, 1)
        return (
            Double(runtime.judgeTally.cool) * JudgeKind.cool.accuracyWeight +
            Double(runtime.judgeTally.fine) * JudgeKind.fine.accuracyWeight +
            Double(runtime.judgeTally.safe) * JudgeKind.safe.accuracyWeight +
            Double(runtime.judgeTally.sad) * JudgeKind.sad.accuracyWeight
        ) / Double(noteCount)
    }

    private var audioSignature: PayloadVisualSignature {
        payloadVisualSignature(from: song.audioProbe, fallbackSeed: "pv_626_audio")
    }

    private var chartSignature: PayloadVisualSignature {
        payloadVisualSignature(from: difficulty?.payloadProbe, fallbackSeed: difficulty?.chartPath ?? "pv_626_chart")
    }

    private var currentSectionLabel: String {
        runtime.currentSectionMarker?.label ?? "RUNWAY INTRO"
    }

    private var nativeSongAssets: NativeSongRuntimeAssets {
        NativeAssetOverrideSupport.songAssets(songID: song.songID)
    }

    private var chanceActiveVisualWeight: Double {
        if runtime.isChanceTimeActive {
            return max(0.48, runtime.chanceProgress)
        }
        if runtime.chanceSucceeded {
            return 0.72
        }
        return max(0, runtime.chanceProgress * 0.32)
    }

    private var chanceChromeTextureURL: URL? {
        guard chanceActiveVisualWeight > 0.02 else {
            return nil
        }
        return nativeSongAssets.chanceTextureURL(index: 13)
            ?? nativeSongAssets.chanceTextureURL(index: 15)
            ?? nativeSongAssets.selectionStripURL
    }

    private var chanceRingTextureURL: URL? {
        guard chanceActiveVisualWeight > 0.02 else {
            return nil
        }
        return nativeSongAssets.chanceTextureURL(index: 10)
            ?? nativeSongAssets.chanceTextureURL(index: 11)
            ?? nativeSongAssets.chanceTextureURL(index: 3)
            ?? nativeSongAssets.stageSceneTextureURL(index: 48)
    }

    var body: some View {
        ZStack {
            DivaPlayfieldView(song: song, profile: profile, chartProbe: difficulty?.payloadProbe)
                .frame(maxWidth: .infinity, maxHeight: .infinity)

            VStack(spacing: 18) {
                HStack(alignment: .top, spacing: 18) {
                    stageIdentityCard
                    Spacer()
                    stageStatCluster
                        .frame(maxWidth: 560)
                }

                Spacer()

                HStack(alignment: .bottom, spacing: 18) {
                    stageRhythmDeck
                    stageSupportDeck
                }
            }
            .padding(28)

            keyboardShortcutBridge
                .frame(width: 1, height: 1)
                .opacity(0.001)

            if nativeDebugUIEnabled {
                VStack {
                    Spacer()
                    HStack {
                        Spacer()
                        diagnosticsPanel
                            .frame(width: 360)
                    }
                }
                .padding(24)
            }
        }
        .padding(20)
    }

    private var stageIdentityCard: some View {
        HStack(spacing: 16) {
            WeekenderLogoLockupView(profile: profile, nativeSongAssets: nativeSongAssets, compact: true)
                .frame(width: 220, height: 132)

            VStack(alignment: .leading, spacing: 10) {
                Text(profile.title)
                    .font(.system(size: 42, weight: .black, design: .rounded))
                    .foregroundStyle(.white)
                Text(profile.subtitle)
                    .font(.title3.bold())
                    .foregroundStyle(profile.secondary)
                Text("PV \(song.songID) / \(difficulty?.label ?? runtime.timeline?.difficultyLabel ?? "Extreme")")
                    .font(.system(size: 13, weight: .bold, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.82))
                HStack(spacing: 10) {
                    runtimeBadge(text: currentSectionLabel, accent: profile.accent)
                    runtimeBadge(text: runtime.chanceWindowLabel, accent: runtime.isChanceTimeActive || runtime.chanceSucceeded ? profile.tertiary : .white.opacity(0.42))
                    runtimeBadge(text: "SPECIAL \(runtime.specialNoteHits)/\(runtime.specialNoteTotal)", accent: profile.secondary)
                }
                if nativeDebugUIEnabled {
                    HStack(spacing: 10) {
                        signalStamp(title: "AUDIO", signature: audioSignature, accent: profile.secondary)
                        signalStamp(title: "CHART", signature: chartSignature, accent: profile.accent)
                    }
                }
            }
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 18)
        .background(
            DivaChromePanelBackground(
                accent: profile.accent,
                secondary: profile.secondary,
                overlayURL: nativeSongAssets.selectionStripURL ?? nativeSongAssets.selectionBackgroundURL,
                slant: 26
            )
        )
    }

    private var stageStatCluster: some View {
        HStack(spacing: 12) {
            hudMetricPanel(
                title: "SCORE",
                value: runtime.score.formatted(),
                detail: "ACC \(Int(estimatedAccuracy * 100))%",
                accent: profile.secondary,
                overlayURL: nativeSongAssets.gameplayTextureURLs.first
            )
            hudMetricPanel(
                title: "COMBO",
                value: runtime.combo.formatted(),
                detail: runtime.lastJudgeFeedback?.kind.rawValue.uppercased() ?? "READY",
                accent: profile.accent,
                overlayURL: nativeSongAssets.selectionOrbitURL ?? nativeSongAssets.gameplayTextureURLs.dropFirst().first
            )
            hudMetricPanel(
                title: "LIFE",
                value: "\(runtime.life)",
                detail: runtime.life >= 70 ? "DIVA KEEP" : "RECOVER",
                accent: profile.tertiary,
                overlayURL: nativeSongAssets.stageSceneTextureURL(index: 52)
            )
            hudMetricPanel(
                title: "VOLTAGE",
                value: "\(Int(runtime.grooveGauge * 100))%",
                detail: runtime.chanceWindowLabel,
                accent: .white,
                overlayURL: chanceRingTextureURL ?? nativeSongAssets.stageSceneTextureURL(index: 48)
            )
        }
    }

    private var stageRhythmDeck: some View {
        DivaChromePanel(
            accent: profile.secondary,
            secondary: profile.accent,
            overlayURL: chanceChromeTextureURL ?? nativeSongAssets.selectionStripURL ?? nativeSongAssets.gameplayTextureURLs.first,
            slant: 24
        ) {
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("RUNWAY / VOLTAGE / CHANCE")
                            .font(.system(size: 12, weight: .black, design: .rounded))
                            .foregroundStyle(.white.opacity(0.72))
                        Text(currentSectionLabel)
                            .font(.system(size: 28, weight: .black, design: .rounded))
                            .foregroundStyle(.white)
                    }
                    Spacer()
                    VStack(alignment: .trailing, spacing: 4) {
                        Text("CAM \(runtime.currentSectionMarker?.kind.rawValue.uppercased() ?? "INTRO")")
                            .font(.system(size: 11, weight: .black, design: .monospaced))
                            .foregroundStyle(profile.secondary.opacity(0.9))
                        Text("\(Int(runtime.completionRatio * 100))% / C \(Int(runtime.chanceProgress * 100))")
                            .font(.system(size: 12, weight: .bold, design: .monospaced))
                            .foregroundStyle(.white.opacity(0.82))
                    }
                }

                segmentedStageTrack(
                    title: "SONG FLOW",
                    value: runtime.completionRatio,
                    accent: profile.secondary,
                    secondary: profile.accent,
                    detail: "\(Int(runtime.completionRatio * 100))%"
                )
                segmentedStageTrack(
                    title: "VOLTAGE",
                    value: runtime.grooveGauge,
                    accent: .white,
                    secondary: profile.secondary,
                    detail: "PEAK \(Int(runtime.grooveGauge * 100))%"
                )
                segmentedStageTrack(
                    title: runtime.chanceWindowLabel,
                    value: runtime.chanceProgress,
                    accent: profile.tertiary,
                    secondary: profile.accent,
                    detail: runtime.chanceSucceeded ? "CLEARED" : "\(Int(runtime.chanceProgress * 100))%"
                )
            }
        }
        .frame(maxWidth: 780)
    }

    private var stageSupportDeck: some View {
        DivaChromePanel(
            accent: profile.accent,
            secondary: profile.tertiary,
            overlayURL: chanceRingTextureURL ?? nativeSongAssets.selectionOrbitURL ?? nativeSongAssets.gameplayTextureURLs.dropFirst().first,
            slant: 22,
            padding: EdgeInsets(top: 16, leading: 18, bottom: 16, trailing: 18)
        ) {
            VStack(alignment: .leading, spacing: 12) {
                supportMeter(
                    title: runtime.playbackState == .playing ? "PLAYBACK" : "PLAYBACK",
                    value: runtime.playbackState == .playing ? "LIVE" : "HOLD",
                    accent: runtime.playbackState == .playing ? profile.secondary : profile.tertiary
                )
                supportMeter(
                    title: "SPECIAL",
                    value: "\(runtime.specialNoteHits)/\(runtime.specialNoteTotal)",
                    accent: profile.secondary
                )
                supportMeter(
                    title: "INPUT",
                    value: runtime.activeInputLabel.uppercased(),
                    accent: profile.accent
                )
                if nativeDebugUIEnabled {
                    HStack(spacing: 10) {
                        Button(runtime.playbackState == .playing ? "Pause" : "Resume") {
                            runtime.handle(action: .startPauseToggle, source: .keyboard)
                        }
                        .buttonStyle(DivaSecondaryButtonStyle(accent: profile.tertiary))
                        Button("Retry") { onRetry() }
                            .buttonStyle(DivaPrimaryButtonStyle(accent: profile.accent))
                        Button("Song Select") { onReturnToMenu() }
                            .buttonStyle(DivaSecondaryButtonStyle(accent: profile.secondary))
                    }
                }
            }
        }
        .frame(width: 270, alignment: .leading)
    }

    private func hudMetricPanel(title: String, value: String, detail: String, accent: Color, overlayURL: URL?) -> some View {
        DivaChromePanel(
            accent: accent,
            secondary: profile.secondary,
            overlayURL: overlayURL,
            slant: 20,
            padding: EdgeInsets(top: 14, leading: 16, bottom: 14, trailing: 16)
        ) {
            VStack(alignment: .leading, spacing: 6) {
                Text(title)
                    .font(.system(size: 11, weight: .black, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.68))
                hudMetricValue(title: title, value: value)
                Text(detail)
                    .font(.system(size: 11, weight: .bold, design: .monospaced))
                    .foregroundStyle(accent.opacity(0.92))
            }
        }
    }

    @ViewBuilder
    private func hudMetricValue(title: String, value: String) -> some View {
        let compactValue = value.replacingOccurrences(of: ",", with: "")

        switch title {
        case "SCORE":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "SCORE_NUM",
                value: compactValue,
                minDigits: 7,
                spacing: 1,
                height: 24
            )
        case "COMBO":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "CMB_NUM",
                value: compactValue,
                spacing: 1,
                height: 20
            )
        case "LIFE":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "LIFE_SAFE_NUM",
                value: compactValue,
                minDigits: 3,
                spacing: 1,
                height: 20
            )
        case "VOLTAGE":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "ENERGY_NUM",
                value: compactValue,
                spacing: 1,
                height: 20
            )
        default:
            Text(value)
                .font(.system(size: 30, weight: .black, design: .rounded))
                .foregroundStyle(.white)
        }
    }

    private func segmentedStageTrack(title: String, value: Double, accent: Color, secondary: Color, detail: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(title)
                    .font(.system(size: 10, weight: .black, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.68))
                Spacer()
                Text(detail)
                    .font(.system(size: 12, weight: .bold, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.86))
            }

            let clampedValue = min(max(value, 0), 1)
            let activeSegments = Int((clampedValue * 18).rounded(.up))
            HStack(spacing: 5) {
                ForEach(0..<18, id: \.self) { index in
                    RoundedRectangle(cornerRadius: 4)
                        .fill(
                            LinearGradient(
                                colors: index < activeSegments
                                    ? [accent.opacity(0.86), secondary.opacity(0.92), .white.opacity(0.96)]
                                    : [Color.white.opacity(0.06), Color.white.opacity(0.14)],
                                startPoint: .leading,
                                endPoint: .trailing
                            )
                        )
                        .frame(height: index.isMultiple(of: 3) ? 16 : 12)
                }
            }
        }
    }

    private func supportMeter(title: String, value: String, accent: Color) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(title)
                    .font(.system(size: 10, weight: .black, design: .rounded))
                    .foregroundStyle(.white.opacity(0.64))
                Spacer()
                Circle()
                    .fill(accent)
                    .frame(width: 10, height: 10)
                    .shadow(color: accent.opacity(0.45), radius: 8)
            }
            Text(value)
                .font(.system(size: 17, weight: .black, design: .rounded))
                .foregroundStyle(.white)
                .lineLimit(1)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(
            DivaChromePanelBackground(
                accent: accent,
                secondary: .white,
                overlayURL: nil,
                slant: 16
            )
        )
    }

    private func laneButton(title: String, lane: Int) -> some View {
        Button {
            runtime.handle(action: .lane(lane), source: .keyboard)
        } label: {
            VStack(spacing: 6) {
                Text(laneGlyph(lane))
                    .font(.system(size: 26, weight: .black, design: .rounded))
                Text(laneDivaName(lane))
                    .font(.system(size: 10, weight: .black, design: .rounded))
                Text(title)
                    .font(.system(size: 13, weight: .bold, design: .monospaced))
            }
            .foregroundStyle(.white)
            .frame(width: 90, height: 76)
            .background(
                RoundedRectangle(cornerRadius: 20)
                    .fill(laneColor(lane).opacity(0.28))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 20)
                    .stroke(laneColor(lane), lineWidth: 1.2)
            )
        }
        .buttonStyle(.plain)
        .keyboardShortcut(keyEquivalent(for: lane), modifiers: [])
    }

    private var keyboardShortcutBridge: some View {
        HStack(spacing: 0) {
            keyboardShortcutButton("lane-0") { runtime.handle(action: .lane(0), source: .keyboard) }
                .keyboardShortcut(keyEquivalent(for: 0), modifiers: [])
            keyboardShortcutButton("lane-1") { runtime.handle(action: .lane(1), source: .keyboard) }
                .keyboardShortcut(keyEquivalent(for: 1), modifiers: [])
            keyboardShortcutButton("lane-2") { runtime.handle(action: .lane(2), source: .keyboard) }
                .keyboardShortcut(keyEquivalent(for: 2), modifiers: [])
            keyboardShortcutButton("lane-3") { runtime.handle(action: .lane(3), source: .keyboard) }
                .keyboardShortcut(keyEquivalent(for: 3), modifiers: [])
            keyboardShortcutButton("pause") { runtime.handle(action: .startPauseToggle, source: .keyboard) }
                .keyboardShortcut(.space, modifiers: [])
            keyboardShortcutButton("retry") { onRetry() }
                .keyboardShortcut("r", modifiers: [])
        }
    }

    private func keyboardShortcutButton(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 1))
                .frame(width: 1, height: 1)
        }
        .buttonStyle(.plain)
        .labelsHidden()
        .accessibilityHidden(true)
    }

    private var diagnosticsPanel: some View {
        VStack(alignment: .leading, spacing: 12) {
            MetricCard(title: "Acc", value: "\(Int(estimatedAccuracy * 100))%", color: profile.secondary)
            MetricCard(title: "Notes", value: "\(runtime.judgeTally.total)/\(runtime.timeline?.notes.count ?? 0)", color: profile.accent)
            MetricCard(title: "Chance", value: "\(Int(runtime.chanceProgress * 100))%", color: profile.tertiary)
            MetricCard(title: "Special", value: "\(runtime.specialNoteHits)", color: .white)
            statusCard(title: "Chart Source", value: runtime.timeline?.sourceDescription ?? "pending")
            statusCard(
                title: "Audio Path",
                value: NativeAssetOverrideSupport.shortDisplayPath(runtime.activeAudioOverrideURL) ?? song.audioPath ?? "pending"
            )
            statusCard(
                title: "Chart Path",
                value: NativeAssetOverrideSupport.shortDisplayPath(runtime.activeChartOverrideURL) ?? difficulty?.chartPath ?? "pending"
            )
            statusCard(
                title: "PV Override",
                value: NativeAssetOverrideSupport.shortDisplayPath(runtime.activeStageMovieOverrideURL) ?? "native pv scene pending"
            )
            statusCard(title: "Audio Probe", value: "\(audioSignature.headline) / \(audioSignature.detail)")
            statusCard(title: "Chart Probe", value: "\(chartSignature.headline) / \(chartSignature.detail)")
            statusCard(title: "Input", value: runtime.activeInputLabel)
            statusCard(title: "Event", value: runtime.lastEvent)
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 22)
                .fill(Color.black.opacity(0.42))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 22)
                .stroke(Color.white.opacity(0.1), lineWidth: 1)
        )
    }

    private func keyEquivalent(for lane: Int) -> KeyEquivalent {
        switch lane {
        case 0: return "a"
        case 1: return "s"
        case 2: return "d"
        default: return "f"
        }
    }

    private func statusCard(title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title.uppercased())
                .font(.system(size: 12, weight: .black, design: .rounded))
                .foregroundStyle(.white.opacity(0.72))
            Text(value)
                .font(.system(size: 12, weight: .medium, design: .monospaced))
                .foregroundStyle(.white)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 18)
                .fill(Color.black.opacity(0.28))
        )
    }

    private func signalStamp(title: String, signature: PayloadVisualSignature, accent: Color) -> some View {
        HStack(spacing: 8) {
            Circle()
                .fill(accent)
                .frame(width: 8, height: 8)
            Text("\(title) \(signature.headline)")
                .font(.system(size: 11, weight: .bold, design: .monospaced))
                .foregroundStyle(.white.opacity(0.84))
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(
            Capsule()
                .fill(Color.black.opacity(0.28))
        )
    }

    private func runtimeBadge(text: String, accent: Color) -> some View {
        Text(text)
            .font(.system(size: 11, weight: .black, design: .rounded))
            .foregroundStyle(.white.opacity(0.9))
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                Capsule()
                    .fill(Color.black.opacity(0.26))
            )
            .overlay(
                Capsule()
                    .stroke(accent.opacity(0.9), lineWidth: 1)
            )
    }
}

private struct NativePVEffectRenderLayer: Identifiable {
    let objectState: NativePVEffectObjectState
    let textureURL: URL
    let weight: Double

    var id: String {
        "\(objectState.id):\(textureURL.lastPathComponent)"
    }
}

private struct DivaPlayfieldView: View {
    let song: SongSummary
    let profile: DivaSongProfile
    let chartProbe: AssetProbe?

    @EnvironmentObject private var runtime: GameRuntime
    @EnvironmentObject private var saveStore: SaveStore
    @StateObject private var cameraRigLoader: NativeStageCameraRigLoader
    @StateObject private var aetProgramLoader: NativeAETProgramLoader

    private let nativeSongAssets: NativeSongRuntimeAssets
    private let performerMotionManifest: NativePerformerMotionManifest?
    private let performerCostumeProfile: NativePerformerCostumeProfile?
    private let performerBoneProfile: NativePerformerBoneProfile?
    private let performerMeshProfile: NativePerformerMeshProfile?
    private let performerMaterialPack: NativePerformerMaterialPack
    private let stageSceneCatalog: NativeStageSceneCatalog?
    private let stageLightingCatalog: NativeStageLightingCatalog?
    private let pvEffectPrograms: [NativePVEffectProgram]

    init(song: SongSummary, profile: DivaSongProfile, chartProbe: AssetProbe?) {
        self.song = song
        self.profile = profile
        self.chartProbe = chartProbe
        let assets = NativeAssetOverrideSupport.songAssets(songID: song.songID)
        nativeSongAssets = assets
        performerMotionManifest = NativePerformerMotionManifest.load(
            songID: assets.songID,
            manifestURL: assets.motionManifestURL,
            headerURL: assets.motionHeaderURL,
            binaryURL: assets.motionBinaryURL
        )
        performerCostumeProfile = NativePerformerCostumeProfile.load(url: assets.itemObjectURL)
        performerBoneProfile = NativePerformerBoneProfile.load(url: assets.boneDataURL)
        performerMeshProfile = NativePerformerMeshProfile.load(url: assets.itemObjectURL)
        performerMaterialPack = NativePerformerMaterialPack.make(for: assets)
        stageSceneCatalog = NativeStageSceneCatalog.make(assets: assets)
        stageLightingCatalog = NativeStageLightingCatalog.make(assets: assets)
        pvEffectPrograms = NativePVEffectParser.parsePrograms(urls: assets.pvEffectURLs)
        _cameraRigLoader = StateObject(
            wrappedValue: NativeStageCameraRigLoader(
                baseURL: assets.cameraScriptURL,
                partURLs: assets.cameraPartURLs
            )
        )
        _aetProgramLoader = StateObject(wrappedValue: NativeAETProgramLoader(url: assets.gameplayAETURL))
    }

    private var timeline: ChartTimeline? {
        if runtime.loadedSong?.songID == song.songID {
            return runtime.timeline
        }
        return ChartTimeline.placeholder(for: song, difficulty: song.difficulties.first)
    }

    private var elapsed: TimeInterval {
        runtime.loadedSong?.songID == song.songID ? runtime.elapsed : 0
    }

    private var audioSignature: PayloadVisualSignature {
        payloadVisualSignature(from: song.audioProbe, fallbackSeed: "pv_626_audio")
    }

    private var chartSignature: PayloadVisualSignature {
        payloadVisualSignature(from: chartProbe, fallbackSeed: "pv_626_chart")
    }

    private var cameraState: NativeStageCameraState {
        cameraRigLoader.sequence?.sample(progress: runtime.completionRatio) ?? .neutral
    }

    private var stageSceneSample: NativeStageSceneSample? {
        stageSceneCatalog?.sample(progress: runtime.completionRatio)
    }

    private var performerMotionSample: NativePerformerMotionSample? {
        performerMotionManifest?.sample(
            progress: runtime.completionRatio,
            cutIndex: cameraState.cutIndex,
            sectionCode: stageSceneSample?.currentSectionCode
        )
    }

    private var performerRigSample: NativePerformerRigSample? {
        guard let performerMotionSample else {
            return nil
        }
        return performerMotionManifest?.rigSample(
            from: performerMotionSample,
            cutIndex: cameraState.cutIndex,
            sectionCode: stageSceneSample?.currentSectionCode
        )
    }

    private var stageLightingSample: NativeStageLightingProfile {
        stageLightingCatalog?.sample(
            progress: runtime.completionRatio,
            sectionCode: stageSceneSample?.currentSectionCode,
            chanceProgress: runtime.chanceProgress,
            chanceActive: runtime.isChanceTimeActive,
            chanceCleared: runtime.chanceSucceeded
        ) ?? .neutral
    }

    private var chanceTextureIntensity: Double {
        if runtime.isChanceTimeActive {
            return max(0.32, runtime.chanceProgress)
        }
        if runtime.chanceSucceeded {
            return max(0.18, 0.62 - runtime.completionRatio * 0.18)
        }
        return max(0, runtime.chanceProgress * 0.24)
    }

    private var activePVEffectLayers: [NativePVEffectRenderLayer] {
        let sceneSample = stageSceneSample
        return pvEffectPrograms
            .filter { shouldRender($0, sceneSample: sceneSample) }
            .flatMap { program -> [NativePVEffectRenderLayer] in
                let programWeight = pvEffectWeight(for: program, sceneSample: sceneSample)
                guard programWeight > 0.02 else {
                    return []
                }
                return program.sample(progress: runtime.completionRatio).compactMap { objectState in
                    guard let textureURL = pvEffectTextureURL(for: objectState.role) else {
                        return nil
                    }
                    return NativePVEffectRenderLayer(objectState: objectState, textureURL: textureURL, weight: programWeight)
                }
            }
    }

    var body: some View {
        GeometryReader { geometry in
            let laneWidth = geometry.size.width / 4.0
            let hitY = geometry.size.height - 96
            let travelHeight = geometry.size.height - 140
            let travelTime = max(saveStore.settings.noteTravelTime, 1.4)

            ZStack {
                RoundedRectangle(cornerRadius: 34)
                    .fill(
                        LinearGradient(
                            colors: [
                                Color(red: 0.03, green: 0.05, blue: 0.12),
                                Color(red: 0.08, green: 0.1, blue: 0.18),
                                Color.black.opacity(0.9),
                            ],
                            startPoint: .top,
                            endPoint: .bottom
                    )
                    )

                stageBackdrop(in: geometry, laneWidth: laneWidth, hitY: hitY, cameraState: cameraState)

                ForEach(0..<4, id: \.self) { lane in
                    RoundedRectangle(cornerRadius: 24)
                        .fill(laneColor(lane).opacity(lane.isMultiple(of: 2) ? 0.11 : 0.08))
                        .frame(width: laneWidth - 18)
                        .position(x: laneWidth * (Double(lane) + 0.5), y: geometry.size.height / 2)
                }

                if let timeline {
                    ForEach(timeline.notes.filter { note in
                        let delta = note.timestamp - elapsed
                        return delta >= -0.25 && delta <= travelTime
                    }) { note in
                        let delta = note.timestamp - elapsed
                        let normalized = max(0.0, min(1.0, delta / travelTime))
                        let y = hitY - CGFloat(1.0 - normalized) * travelHeight
                        DivaNoteGlyph(
                            assets: nativeSongAssets,
                            lane: note.lane,
                            accent: note.accent,
                            style: note.style,
                            visualState: runtime.noteVisualState(for: note, songID: song.songID)
                        )
                        .position(x: laneWidth * (CGFloat(note.lane) + 0.5), y: y)
                    }
                }

                ForEach(0..<4, id: \.self) { lane in
                    DivaLaneTargetView(
                        assets: nativeSongAssets,
                        lane: lane,
                        chanceActive: runtime.isChanceTimeActive || runtime.chanceSucceeded
                    )
                    .position(x: laneWidth * (CGFloat(lane) + 0.5), y: hitY)
                }

                if let feedback = runtime.lastJudgeFeedback,
                   Date().timeIntervalSince(feedback.issuedAt) < 0.75 {
                    VStack(spacing: 6) {
                        if let judgeURL = nativeSongAssets.gameplayCommonSpriteURL(named: gameplayJudgeSpriteName(feedback.kind)) {
                            NativeArtworkSurface(
                                url: judgeURL,
                                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                                opacity: 0.98,
                                contentMode: .fit
                            )
                            .frame(width: 178, height: 48)
                        } else {
                            Text(feedback.kind.rawValue.uppercased())
                                .font(.system(size: 34, weight: .black, design: .rounded))
                                .foregroundStyle(judgeColor(feedback.kind))
                        }
                        if feedback.combo > 1 {
                            NativeGameplayNumberStripView(
                                assets: nativeSongAssets,
                                prefix: "CMB_NUM",
                                value: "\(feedback.combo)",
                                height: 24
                            )
                        }
                        if nativeDebugUIEnabled {
                            Text(feedback.noteStyle.statusLabel.uppercased())
                                .font(.system(size: 12, weight: .black, design: .rounded))
                                .foregroundStyle(noteStyleAccent(feedback.noteStyle, lane: feedback.lane).opacity(0.92))
                            Text(feedback.automatic ? "auto input" : "manual input")
                                .font(.system(size: 12, weight: .bold, design: .monospaced))
                                .foregroundStyle(.white.opacity(0.82))
                        }
                    }
                    .padding(.horizontal, 26)
                    .padding(.vertical, 14)
                    .background(
                        RoundedRectangle(cornerRadius: 28)
                            .fill(Color.black.opacity(0.45))
                    )
                    .position(x: geometry.size.width / 2, y: 72)
                }

                VStack {
                    HStack(alignment: .top) {
                        if nativeDebugUIEnabled {
                            VStack(alignment: .leading, spacing: 6) {
                                Text(audioSignature.headline.uppercased())
                                    .font(.system(size: 11, weight: .black, design: .rounded))
                                    .foregroundStyle(.white.opacity(0.7))
                                Text(audioSignature.detail)
                                    .font(.system(size: 11, weight: .semibold, design: .monospaced))
                                    .foregroundStyle(.white.opacity(0.84))
                            }
                            .padding(.horizontal, 14)
                            .padding(.vertical, 10)
                            .background(
                                RoundedRectangle(cornerRadius: 16)
                                    .fill(Color.black.opacity(0.34))
                            )
                        }
                        Spacer()
                        if nativeDebugUIEnabled {
                            VStack(alignment: .trailing, spacing: 6) {
                                Text(runtime.currentSectionMarker?.label ?? "RUNWAY INTRO")
                                    .font(.system(size: 12, weight: .black, design: .rounded))
                                    .foregroundStyle(.white)
                                if let stageSceneSample {
                                    Text("STAGE SEC \(stageSceneSample.currentSectionCode)")
                                        .font(.system(size: 10, weight: .black, design: .monospaced))
                                        .foregroundStyle(profile.secondary.opacity(0.9))
                                }
                                if let performerRigSample {
                                    Text(performerRigSample.displayLabel)
                                        .font(.system(size: 10, weight: .black, design: .monospaced))
                                        .foregroundStyle(profile.accent.opacity(0.96))
                                    if let performerCostumeProfile {
                                        Text("COSTUME \(performerCostumeProfile.shortLabel)")
                                            .font(.system(size: 10, weight: .black, design: .monospaced))
                                            .foregroundStyle(profile.secondary.opacity(0.9))
                                    }
                                    if let performerBoneProfile {
                                        Text("BONE \(performerBoneProfile.shortLabel)")
                                            .font(.system(size: 10, weight: .black, design: .monospaced))
                                            .foregroundStyle(.white.opacity(0.78))
                                    }
                                    if let performerMeshProfile {
                                        Text("MESH \(performerMeshProfile.shortLabel) \(performerMeshProfile.bindingShortLabel) \(performerMeshProfile.bindPoseShortLabel)")
                                            .font(.system(size: 10, weight: .black, design: .monospaced))
                                            .foregroundStyle(profile.tertiary.opacity(0.84))
                                        if performerMeshProfile.actualMeshCount > 0 {
                                            Text("ACT \(performerMeshProfile.actualMeshShortLabel)")
                                                .font(.system(size: 10, weight: .black, design: .monospaced))
                                                .foregroundStyle(profile.accent.opacity(0.78))
                                        }
                                    }
                                } else if let performerMotionSample {
                                    Text(performerMotionSample.displayLabel)
                                        .font(.system(size: 10, weight: .black, design: .monospaced))
                                        .foregroundStyle(profile.accent.opacity(0.92))
                                }
                                Text("LIGHT \(stageLightingSample.label)")
                                    .font(.system(size: 10, weight: .black, design: .monospaced))
                                    .foregroundStyle(stageLightingSample.keyColor.swiftUIColor.opacity(0.94))
                                Text(runtime.chanceWindowLabel)
                                    .font(.system(size: 11, weight: .bold, design: .monospaced))
                                    .foregroundStyle(runtime.isChanceTimeActive || runtime.chanceSucceeded ? profile.tertiary : .white.opacity(0.72))
                            }
                            .padding(.horizontal, 14)
                            .padding(.vertical, 10)
                            .background(
                                RoundedRectangle(cornerRadius: 16)
                                    .fill(Color.black.opacity(0.34))
                            )
                        }
                    }
                    .padding(.top, 18)
                    .padding(.horizontal, 18)

                    weekenderGameplayHUDOverlay(in: geometry)
                        .padding(.horizontal, 18)

                    if nativeDebugUIEnabled, let timeline {
                        sectionRibbon(markers: timeline.markers.filter { $0.kind != .chanceTime })
                            .padding(.horizontal, 18)
                    }

                    if runtime.combo >= 5 {
                        NativeGameplayNumberStripView(
                            assets: nativeSongAssets,
                            prefix: "CMB_NUM",
                            value: "\(runtime.combo)",
                            height: min(CGFloat(56), 28 + CGFloat(runtime.combo / 10))
                        )
                        .shadow(color: profile.accent.opacity(0.42), radius: 18)
                            .padding(.top, 52)
                    }

                    if runtime.isChanceTimeActive {
                        weekenderChanceBanner
                            .padding(.top, 18)
                    }
                    Spacer()
                }
            }
            .overlay(
                RoundedRectangle(cornerRadius: 34)
                    .stroke(Color.white.opacity(0.16), lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 34))
        }
    }

    @ViewBuilder
    private func stageBackdrop(in geometry: GeometryProxy, laneWidth: CGFloat, hitY: CGFloat, cameraState: NativeStageCameraState) -> some View {
        let camera = cameraState.sample
        let t = elapsed * 2.4 + audioSignature.phaseOffset
        let railHeight = geometry.size.height - 164
        let grooveBoost = 0.12 + runtime.grooveGauge * 0.24
        let panX = CGFloat(camera.panX)
        let panY = CGFloat(camera.panY)
        let focusX = CGFloat(camera.focusX)
        let flare = CGFloat(camera.flare)
        let zoom = CGFloat(camera.zoom)
        let cutPulse = CGFloat(sin(cameraState.cutProgress * .pi))
        let sceneEffect = stageSceneSample?.effect ?? .neutral
        let lighting = stageLightingSample
        let lightingCenter = UnitPoint(
            x: (0.5 + lighting.keyDirectionX * 0.18).clamped(to: 0.1...0.9),
            y: (0.3 - lighting.keyDirectionY * 0.16).clamped(to: 0.08...0.82)
        )

        LinearGradient(
            colors: [
                lighting.ambientColor.swiftUIColor.opacity(0.1 + lighting.exposure * 0.05),
                lighting.fogColor.swiftUIColor.opacity(0.06 + lighting.fogDensity * 0.16),
                lighting.shadowColor.swiftUIColor.opacity(0.22 + lighting.contrast * 0.08),
            ],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
        .frame(width: geometry.size.width, height: geometry.size.height)
        .blendMode(.screen)

        RadialGradient(
            colors: [
                lighting.rimColor.swiftUIColor.opacity(0.1 + lighting.flare * 0.22 + lighting.bloom * 0.12),
                lighting.keyColor.swiftUIColor.opacity(0.05 + lighting.bloom * 0.12),
                Color.clear,
            ],
            center: lightingCenter,
            startRadius: 24,
            endRadius: geometry.size.width * (0.34 + lighting.exposure * 0.08)
        )
        .frame(width: geometry.size.width, height: geometry.size.height)
        .blendMode(.plusLighter)

        if nativeSongAssets.selectionBackgroundURL != nil || nativeSongAssets.artworkURL != nil {
            NativeArtworkSurface(
                url: nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.artworkURL,
                fallbackGradient: LinearGradient(
                    colors: [Color.clear, Color.clear],
                    startPoint: .top,
                    endPoint: .bottom
                ),
                opacity: (nativeSongAssets.selectionBackgroundURL != nil ? 0.3 : 0.38) * lighting.contrast
            )
            .frame(width: geometry.size.width, height: geometry.size.height)
            .scaleEffect((nativeSongAssets.selectionBackgroundURL != nil ? 1.04 : 1.1) * zoom)
            .offset(x: panX * 90, y: panY * 70)
            .blur(radius: (nativeSongAssets.selectionBackgroundURL != nil ? 4 : 8) - lighting.flare * 1.8)
            .colorMultiply(lighting.ambientColor.swiftUIColor)
            .overlay(
                LinearGradient(
                    colors: [
                        Color.black.opacity(0.06),
                        lighting.shadowColor.swiftUIColor.opacity(0.12 + lighting.fogDensity * 0.08),
                        Color.black.opacity(0.38 + lighting.fogDensity * 0.12),
                    ],
                    startPoint: .top,
                    endPoint: .bottom
                )
            )
        }

        if let stageTexture = nativeSongAssets.stageTextureURLs.first {
            NativeArtworkSurface(
                url: stageTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.42 + lighting.exposure * 0.08
            )
            .frame(width: geometry.size.width * 1.18, height: geometry.size.height * 1.16)
            .scaleEffect(1.02 * zoom)
            .offset(x: panX * 150, y: panY * 100)
            .blur(radius: 11 - flare * 4)
            .colorMultiply(lighting.keyColor.swiftUIColor)
            .blendMode(.screen)
        }

        if nativeSongAssets.stageTextureURLs.count > 1 {
            NativeArtworkSurface(
                url: nativeSongAssets.stageTextureURLs[1],
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.18 + Double(camera.flare) * 0.12 + lighting.bloom * 0.08
            )
            .frame(width: geometry.size.width * 1.06, height: geometry.size.height * 0.28)
            .scaleEffect(1.08 + flare * 0.08)
            .offset(x: focusX * 36, y: -geometry.size.height * 0.27 + panY * 20)
            .colorMultiply(lighting.rimColor.swiftUIColor)
            .blendMode(.plusLighter)
            .mask(
                LinearGradient(
                    colors: [Color.clear, Color.white, Color.clear],
                    startPoint: .leading,
                    endPoint: .trailing
                )
            )
        }

        if nativeSongAssets.stageTextureURLs.count > 2 {
            NativeArtworkSurface(
                url: nativeSongAssets.stageTextureURLs[2],
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.12 + Double(runtime.isChanceTimeActive ? 0.16 : 0.04) + lighting.fogDensity * 0.14
            )
            .frame(width: geometry.size.width * 1.12, height: geometry.size.height * 0.22)
            .rotationEffect(.degrees(-7 + camera.focusX * 3.5))
            .offset(x: panX * -60, y: geometry.size.height * 0.3)
            .colorMultiply(lighting.fillColor.swiftUIColor)
            .blendMode(.screen)
        }

        if let itemTexture = nativeSongAssets.itemTextureURL(index: 0) {
            NativeArtworkSurface(
                url: itemTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.06 + grooveBoost * 0.14 + sceneEffect.bush * 0.08 + lighting.bloom * 0.06
            )
            .frame(width: geometry.size.width * 0.56, height: geometry.size.height * 0.42)
            .scaleEffect(0.92 + zoom * 0.06)
            .rotationEffect(.degrees(-5 + Double(cutPulse) * 4 + Double(panX) * 5))
            .position(
                x: geometry.size.width * 0.52 + focusX * 42,
                y: geometry.size.height * 0.46 + panY * 24
            )
            .blur(radius: 4 - flare * 1.8)
            .colorMultiply(lighting.fillColor.swiftUIColor)
            .blendMode(.screen)
        }

        if let itemGlowTexture = nativeSongAssets.itemTextureURL(index: 1) {
            NativeArtworkSurface(
                url: itemGlowTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.05 + grooveBoost * 0.12 + sceneEffect.cloud * 0.08 + lighting.flare * 0.08
            )
            .frame(width: geometry.size.width * 0.34, height: geometry.size.width * 0.34)
            .scaleEffect(1.02 + flare * 0.12)
            .position(
                x: geometry.size.width * 0.54 + focusX * 28,
                y: geometry.size.height * 0.44 + panY * 18
            )
            .blur(radius: 10)
            .colorMultiply(lighting.rimColor.swiftUIColor)
            .blendMode(.plusLighter)
        }

        weekenderStageSceneOverlay(in: geometry, cameraState: cameraState)
        weekenderPerformerOverlay(in: geometry, cameraState: cameraState)
        weekenderPVEffectOverlay(in: geometry, cameraState: cameraState)
        weekenderChanceTimeOverlay(in: geometry, cameraState: cameraState)

        weekenderTitleRibbonOverlay(in: geometry, cameraState: cameraState)

        if let titleFragmentURL = nativeSongAssets.gameplayTextureURLs.first {
            NativeArtworkSurface(
                url: titleFragmentURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.08 + Double(cutPulse) * 0.1
            )
            .frame(width: geometry.size.width * 0.38, height: geometry.size.height * 0.18)
            .rotationEffect(.degrees(-6 + Double((cameraState.partNumber ?? 0) % 7) * 2.0))
            .position(x: geometry.size.width * 0.5 + panX * 42, y: geometry.size.height * 0.18 + panY * 18)
            .blendMode(.screen)
        }

        if aetProgramLoader.program?.hasLightEffect == true {
            RadialGradient(
                colors: [
                    lighting.rimColor.swiftUIColor.opacity(0.18 + Double(flare) * 0.2 + Double(cutPulse) * 0.08),
                    lighting.keyColor.swiftUIColor.opacity(0.22 + Double(cutPulse) * 0.04),
                    Color.clear,
                ],
                center: .center,
                startRadius: 24,
                endRadius: geometry.size.width * 0.44
            )
            .frame(width: geometry.size.width * 0.86, height: geometry.size.height * 0.56)
            .rotationEffect(.degrees(-18 + camera.focusX * 14))
            .offset(x: -geometry.size.width * 0.16 + focusX * 50, y: -geometry.size.height * 0.3 + panY * 24)
            .blendMode(.screen)
        }

        if nativeSongAssets.heroPortraitURL != nil {
            NativeArtworkSurface(
                url: nativeSongAssets.heroPortraitURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.24
            )
            .frame(width: geometry.size.width * 0.28, height: geometry.size.height * 0.84)
            .scaleEffect(1.08 + flare * 0.04 + cutPulse * 0.03)
            .blur(radius: 0.8)
            .colorMultiply(lighting.fillColor.swiftUIColor)
            .position(x: geometry.size.width * 0.86 + panX * 28, y: geometry.size.height * 0.56 + panY * 20)
        }

        weekenderAccentOrbit(in: geometry, cameraState: cameraState)

        if nativeDebugUIEnabled {
            ForEach(Array(chartSignature.bars.enumerated()), id: \.offset) { index, value in
                RoundedRectangle(cornerRadius: 18)
                    .fill(laneColor((index + chartSignature.laneBias) % 4).opacity(grooveBoost + value * 0.16))
                    .frame(width: 72, height: 120 + value * 220)
                    .rotationEffect(.degrees(Double(index.isMultiple(of: 2) ? -18 : 18) + chartSignature.orbitDegrees))
                    .position(
                        x: CGFloat(Double(index) / Double(max(chartSignature.bars.count - 1, 1))) * geometry.size.width,
                        y: railHeight * 0.36 + CGFloat(sin(t + Double(index) * 0.4) * 36.0)
                    )
            }
        }

        Path { path in
            path.move(to: CGPoint(x: geometry.size.width * 0.28, y: 0))
            path.addLine(to: CGPoint(x: geometry.size.width * 0.45, y: hitY))
            path.addLine(to: CGPoint(x: geometry.size.width * 0.55, y: hitY))
            path.addLine(to: CGPoint(x: geometry.size.width * 0.72, y: 0))
        }
        .fill(
            LinearGradient(
                colors: [profile.secondary.opacity(0.16), profile.accent.opacity(0.28), runtime.isChanceTimeActive ? profile.tertiary.opacity(0.28) : .clear],
                startPoint: .top,
                endPoint: .bottom
            )
        )

        if runtime.isChanceTimeActive {
            RoundedRectangle(cornerRadius: 28)
                .stroke(profile.tertiary.opacity(0.78), lineWidth: 3)
                .padding(.horizontal, 18)
                .padding(.vertical, 18)
        }

        if nativeDebugUIEnabled {
            ForEach(Array(audioSignature.pulses.enumerated()), id: \.offset) { index, value in
                RoundedRectangle(cornerRadius: 5)
                    .fill(profile.secondary.opacity(0.24 + value * 0.32))
                    .frame(width: 12, height: 30 + value * 70)
                    .position(
                        x: CGFloat(Double(index) / Double(max(audioSignature.pulses.count - 1, 1))) * geometry.size.width,
                        y: geometry.size.height - 26 - CGFloat((0.5 + 0.5 * sin(t + Double(index) * 0.24)) * value * 22.0)
                    )
            }

            VStack {
                HStack(spacing: 10) {
                    Capsule()
                        .fill(profile.tertiary.opacity(0.78))
                        .frame(width: max(24, geometry.size.width * runtime.completionRatio), height: 8)
                    Spacer()
                }
                .padding(.horizontal, 24)
                .padding(.top, 20)

                Spacer()
            }
        }
    }

    @ViewBuilder
    private func weekenderGameplayHUDOverlay(in geometry: GeometryProxy) -> some View {
        let gaugePalette: NativeGameplayGaugePalette = runtime.isChanceTimeActive
            ? .chance
            : (runtime.life <= 30 ? .caution : .voltage)
        let gaugeLabelName = runtime.grooveGauge >= 0.75 ? "ENERGY_CLR_TXT" : "ENERGY_NOCLR_TXT"

        HStack(alignment: .top, spacing: 18) {
            ZStack(alignment: .leading) {
                if let hudBaseURL = nativeSongAssets.gameplayCommonSpriteURL(named: "ENE_BASE_BG_F") {
                    NativeArtworkSurface(
                        url: hudBaseURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.86,
                        contentMode: .fit
                    )
                    .frame(width: min(geometry.size.width * 0.5, 460), height: 30)
                    .blendMode(.screen)
                }

                HStack(spacing: 10) {
                    if let lifeLabelURL = nativeSongAssets.gameplayCommonSpriteURL(named: "LIFE_INFO_BASE_LIFE_FT") {
                        NativeArtworkSurface(
                            url: lifeLabelURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.96,
                            contentMode: .fit
                        )
                        .frame(width: 42, height: 16)
                    }

                    NativeGameplayNumberStripView(
                        assets: nativeSongAssets,
                        prefix: "LIFE_SAFE_NUM",
                        value: "\(max(runtime.life, 0))",
                        minDigits: 3,
                        spacing: 1,
                        height: 16
                    )

                    NativeGameplayGaugeBarView(
                        assets: nativeSongAssets,
                        progress: runtime.grooveGauge,
                        segmentCount: 24,
                        height: 14,
                        palette: gaugePalette,
                        opacity: 0.98
                    )

                    if let gaugeLabelURL = nativeSongAssets.gameplayCommonSpriteURL(named: gaugeLabelName) {
                        NativeArtworkSurface(
                            url: gaugeLabelURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.96,
                            contentMode: .fit
                        )
                        .frame(width: 94, height: 14)
                    }

                    NativeGameplayNumberStripView(
                        assets: nativeSongAssets,
                        prefix: "ENERGY_NUM",
                        value: "\(Int((runtime.grooveGauge * 100).rounded()))%",
                        minDigits: 3,
                        spacing: 1,
                        height: 16
                    )
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
            }

            Spacer()

            VStack(alignment: .trailing, spacing: 6) {
                NativeGameplayNumberStripView(
                    assets: nativeSongAssets,
                    prefix: "SCORE_NUM",
                    value: "\(runtime.score)",
                    minDigits: 7,
                    spacing: 1,
                    height: 26
                )

                if runtime.combo >= 2 {
                    NativeGameplayNumberStripView(
                        assets: nativeSongAssets,
                        prefix: "CMB_NUM",
                        value: "\(runtime.combo)",
                        spacing: 1,
                        height: 18,
                        opacity: 0.92
                    )
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                RoundedRectangle(cornerRadius: 16)
                    .fill(Color.black.opacity(0.24))
            )
        }
    }

    private var weekenderChanceBanner: some View {
        ZStack {
            if let chanceBaseURL = nativeSongAssets.gameplayCommonSpriteURL(named: "CHANCE_BASE") {
                NativeArtworkSurface(
                    url: chanceBaseURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.98,
                    contentMode: .fit
                )
                .frame(width: 310, height: 38)
            }

            HStack(spacing: 10) {
                if let chanceTextURL = nativeSongAssets.gameplayCommonSpriteURL(named: "CHANCE_TXT01") {
                    NativeArtworkSurface(
                        url: chanceTextURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.98,
                        contentMode: .fit
                    )
                    .frame(width: 180, height: 18)
                }

                NativeGameplayNumberStripView(
                    assets: nativeSongAssets,
                    prefix: "CHANCE_NUM",
                    value: "\(Int((runtime.chanceProgress * 100).rounded()))",
                    minDigits: 3,
                    spacing: 1,
                    height: 20
                )
            }
            .padding(.horizontal, 16)
        }
    }

    @ViewBuilder
    private func weekenderTitleRibbonOverlay(in geometry: GeometryProxy, cameraState: NativeStageCameraState) -> some View {
        let titleLayerCount = aetProgramLoader.program?.titleTextLayers.count ?? 0
        let titleEffectCount = aetProgramLoader.program?.titleEffectLayers.count ?? 0

        if titleLayerCount > 0 {
            let phase = runtime.completionRatio * Double(titleLayerCount)

            ForEach(0..<titleLayerCount, id: \.self) { index in
                let local = max(0.0, 1.0 - abs(phase - Double(index) - 0.35))
                let isUpper = index.isMultiple(of: 2)
                let direction = isUpper ? 1.0 : -1.0
                let baseY = geometry.size.height * (isUpper ? 0.16 : 0.84)
                let ribbonWidth = geometry.size.width * (isUpper ? 0.74 : 0.86)
                let ribbonHeight = geometry.size.height * (isUpper ? 0.08 : 0.1)

                if let ribbonURL = weekenderRibbonTexture(for: index) {
                    NativeArtworkSurface(
                        url: ribbonURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.04 + local * (isUpper ? 0.14 : 0.2)
                    )
                    .frame(width: ribbonWidth, height: ribbonHeight)
                    .scaleEffect(1.0 + CGFloat(local) * 0.08)
                    .rotationEffect(.degrees((isUpper ? -3 : 4) + cameraState.sample.focusX * 3.2))
                    .offset(
                        x: CGFloat(direction * (1.0 - local)) * geometry.size.width * 0.24 + CGFloat(cameraState.sample.panX) * 48,
                        y: CGFloat((cameraState.cutProgress - 0.5) * (isUpper ? 14 : -18))
                    )
                    .position(
                        x: geometry.size.width * 0.5,
                        y: baseY + CGFloat(sin(Double(index) * 0.7 + elapsed * 1.2) * 8.0)
                    )
                    .blendMode(.screen)
                }
            }
        }

        if titleEffectCount > 0,
           let effectURL = nativeSongAssets.gameplayTextureURLs.dropFirst(2).first {
            NativeArtworkSurface(
                url: effectURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.06 + Double(titleEffectCount) * 0.01 + Double(cameraState.sample.flare) * 0.08
            )
            .frame(width: geometry.size.width * 0.2, height: geometry.size.width * 0.2)
            .rotationEffect(.degrees(elapsed * 18 + Double(cameraState.cutIndex * 12)))
            .position(
                x: geometry.size.width * 0.84 + CGFloat(cameraState.sample.focusX) * 32,
                y: geometry.size.height * 0.22 + CGFloat(cameraState.sample.panY) * 18
            )
            .blendMode(.plusLighter)
        }
    }

    @ViewBuilder
    private func weekenderAccentOrbit(in geometry: GeometryProxy, cameraState: NativeStageCameraState) -> some View {
        let iconTexture = nativeSongAssets.gameplayTextureURLs.count > 2 ? nativeSongAssets.gameplayTextureURLs[2] : nil
        let sparkTexture = nativeSongAssets.gameplayTextureURLs.count > 3 ? nativeSongAssets.gameplayTextureURLs[3] : nativeSongAssets.gameplayTextureURLs.dropFirst().first

        if iconTexture != nil || sparkTexture != nil {
            ForEach(0..<6, id: \.self) { index in
                let usesPrimaryTexture = index < 4
                let baseAngle = elapsed * (usesPrimaryTexture ? 0.46 : -0.34) + Double(index) * 0.92 + Double(cameraState.cutIndex) * 0.24
                let radiusX = geometry.size.width * (usesPrimaryTexture ? 0.26 : 0.18)
                let radiusY = geometry.size.height * (usesPrimaryTexture ? 0.18 : 0.12)
                let centerX = geometry.size.width * 0.5 + CGFloat(cameraState.sample.focusX) * 90
                let centerY = geometry.size.height * 0.48 + CGFloat(cameraState.sample.panY) * 64

                NativeArtworkSurface(
                    url: usesPrimaryTexture ? iconTexture : sparkTexture,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.05 + (runtime.isChanceTimeActive ? 0.12 : 0.04) + Double(cameraState.sample.flare) * 0.05
                )
                .frame(
                    width: geometry.size.width * (usesPrimaryTexture ? 0.11 : 0.08),
                    height: geometry.size.width * (usesPrimaryTexture ? 0.11 : 0.08)
                )
                .rotationEffect(.degrees(baseAngle * 36))
                .position(
                    x: centerX + CGFloat(cos(baseAngle)) * radiusX,
                    y: centerY + CGFloat(sin(baseAngle * 1.15)) * radiusY
                )
                .blendMode(.screen)
            }
        }
    }

    @ViewBuilder
    private func weekenderChanceTimeOverlay(in geometry: GeometryProxy, cameraState: NativeStageCameraState) -> some View {
        let intensity = chanceTextureIntensity
        let panX = CGFloat(cameraState.sample.panX)
        let panY = CGFloat(cameraState.sample.panY)
        let focusX = CGFloat(cameraState.sample.focusX)
        let flare = CGFloat(cameraState.sample.flare)
        let particleTextureURLs = [
            nativeSongAssets.chanceTextureURL(index: 19),
            nativeSongAssets.chanceTextureURL(index: 24),
            nativeSongAssets.chanceTextureURL(index: 26),
            nativeSongAssets.chanceTextureURL(index: 27),
        ].compactMap { $0 }

        if intensity > 0.02 {
            if let backdropURL = nativeSongAssets.chanceTextureURL(index: 10) ?? nativeSongAssets.chanceTextureURL(index: 11) {
                NativeArtworkSurface(
                    url: backdropURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.08 + intensity * 0.18 + Double(flare) * 0.06
                )
                .frame(width: geometry.size.width * 0.82, height: geometry.size.width * 0.82)
                .rotationEffect(.degrees(elapsed * 9 + Double(cameraState.cutIndex * 16)))
                .position(
                    x: geometry.size.width * 0.5 + focusX * 38,
                    y: geometry.size.height * 0.48 + panY * 24
                )
                .blendMode(.plusLighter)
            }

            if let ringURL = nativeSongAssets.chanceTextureURL(index: 3) ?? nativeSongAssets.chanceTextureURL(index: 7) {
                ForEach(0..<2, id: \.self) { orbit in
                    let direction = orbit == 0 ? 1.0 : -1.0
                    NativeArtworkSurface(
                        url: ringURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.04 + intensity * (orbit == 0 ? 0.18 : 0.12)
                    )
                    .frame(
                        width: geometry.size.width * (orbit == 0 ? 0.46 : 0.34),
                        height: geometry.size.width * (orbit == 0 ? 0.46 : 0.34)
                    )
                    .rotationEffect(.degrees(direction * (elapsed * 26 + Double(cameraState.cutIndex * 10))))
                    .position(
                        x: geometry.size.width * 0.5 + panX * CGFloat(orbit == 0 ? 42 : -34),
                        y: geometry.size.height * 0.49 + panY * CGFloat(orbit == 0 ? 18 : -22)
                    )
                    .blendMode(.plusLighter)
                }
            }

            if let floorURL = nativeSongAssets.chanceTextureURL(index: 1) ?? nativeSongAssets.chanceTextureURL(index: 16) {
                NativeArtworkSurface(
                    url: floorURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.05 + intensity * 0.16
                )
                .frame(width: geometry.size.width * 1.1, height: geometry.size.height * 0.22)
                .rotationEffect(.degrees(-4 + Double(focusX) * 4.5))
                .position(
                    x: geometry.size.width * 0.5 + panX * 54,
                    y: geometry.size.height * 0.78 + panY * 18
                )
                .blendMode(.screen)
            }

            if let ribbonURL = nativeSongAssets.chanceTextureURL(index: 13) ?? nativeSongAssets.chanceTextureURL(index: 15) {
                ForEach(0..<2, id: \.self) { band in
                    let upper = band == 0
                    NativeArtworkSurface(
                        url: ribbonURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.04 + intensity * (upper ? 0.16 : 0.12)
                    )
                    .frame(width: geometry.size.width * 0.78, height: geometry.size.height * 0.1)
                    .rotationEffect(.degrees(upper ? -6 + Double(panX) * 4 : 5 - Double(panX) * 3))
                    .position(
                        x: geometry.size.width * 0.5 + CGFloat(upper ? 1 : -1) * focusX * 42,
                        y: geometry.size.height * (upper ? 0.22 : 0.72) + CGFloat(upper ? -1 : 1) * panY * 16
                    )
                    .blendMode(.screen)
                }
            }

            if let columnURL = nativeSongAssets.chanceTextureURL(index: 20) ?? nativeSongAssets.chanceTextureURL(index: 21) ?? nativeSongAssets.chanceTextureURL(index: 22) {
                ForEach(0..<2, id: \.self) { side in
                    let left = side == 0
                    NativeArtworkSurface(
                        url: columnURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.04 + intensity * 0.12
                    )
                    .frame(width: geometry.size.width * 0.13, height: geometry.size.height * 0.36)
                    .rotationEffect(.degrees(left ? -8 : 8))
                    .position(
                        x: geometry.size.width * (left ? 0.14 : 0.86) + panX * CGFloat(left ? -18 : 18),
                        y: geometry.size.height * 0.52 + panY * 12
                    )
                    .blendMode(.screen)
                }
            }

            ForEach(Array(particleTextureURLs.enumerated()), id: \.offset) { index, textureURL in
                let phase = elapsed * 0.82 + Double(index) * 0.9 + Double(cameraState.cutIndex) * 0.22
                let centerX = geometry.size.width * 0.5 + focusX * 46
                let centerY = geometry.size.height * 0.48 + panY * 20

                NativeArtworkSurface(
                    url: textureURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.06 + intensity * 0.18 + Double(flare) * 0.04
                )
                .frame(
                    width: geometry.size.width * (index.isMultiple(of: 2) ? 0.08 : 0.05),
                    height: geometry.size.width * (index.isMultiple(of: 2) ? 0.08 : 0.05)
                )
                .rotationEffect(.degrees(phase * 34))
                .position(
                    x: centerX + CGFloat(cos(phase)) * geometry.size.width * (index.isMultiple(of: 2) ? 0.2 : 0.14),
                    y: centerY + CGFloat(sin(phase * 1.2)) * geometry.size.height * (index.isMultiple(of: 2) ? 0.16 : 0.1)
                )
                .blendMode(.plusLighter)
            }
        }
    }

    @ViewBuilder
    private func weekenderStageSceneOverlay(in geometry: GeometryProxy, cameraState: NativeStageCameraState) -> some View {
        if let stageSceneSample {
            ForEach(stageSceneSample.layers) { layer in
                weekenderStageSceneLayer(layer, in: geometry, cameraState: cameraState, effect: stageSceneSample.effect)
            }

            if stageSceneSample.effect.kage > 0.04 {
                LinearGradient(
                    colors: [
                        Color.black.opacity(0.08 + stageSceneSample.effect.kage * 0.1),
                        Color.clear,
                        Color.black.opacity(0.06 + stageSceneSample.effect.kage * 0.08),
                    ],
                    startPoint: .top,
                    endPoint: .bottom
                )
                .frame(width: geometry.size.width, height: geometry.size.height)
                .blendMode(.multiply)
            }
        }
    }

    @ViewBuilder
    private func weekenderPerformerOverlay(in geometry: GeometryProxy, cameraState: NativeStageCameraState) -> some View {
        if let performerMotionSample {
            let camera = cameraState.sample
            let lighting = stageLightingSample
            let panY = CGFloat(camera.panY)
            let focusX = CGFloat(camera.focusX)
            let focusY = CGFloat(camera.focusY)
            let flare = CGFloat(camera.flare)
            let primaryURL = nativeSongAssets.selectionModuleURL
                ?? nativeSongAssets.heroPortraitURL
                ?? nativeSongAssets.songThumbnailDisplayURL
            let portraitURL = nativeSongAssets.heroPortraitURL
                ?? nativeSongAssets.selectionModuleURL
                ?? nativeSongAssets.songThumbnailDisplayURL
            let accentURL = nativeSongAssets.thumbnailURL
                ?? nativeSongAssets.alternateThumbnailURL
                ?? nativeSongAssets.selectionStripURL
            let anchorX = geometry.size.width * 0.67
                + focusX * 92
                + CGFloat(performerMotionSample.sway) * geometry.size.width * 0.05
            let anchorY = geometry.size.height * 0.57
                + panY * 26
                - CGFloat(performerMotionSample.lift) * geometry.size.height * 0.09
            let baseWidth = geometry.size.width * (0.24 + performerMotionSample.stride * 0.06)
            let baseHeight = geometry.size.height * (0.48 + performerMotionSample.stride * 0.1)
            let tilt = performerMotionSample.tiltDegrees
                + Double(camera.focusX) * 7
                + Double(camera.panX) * 3

            if let floorURL = nativeSongAssets.stageSceneTextureURL(index: 57) ?? nativeSongAssets.itemTextureURL(index: 1) {
                NativeArtworkSurface(
                    url: floorURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.06 + performerMotionSample.energy * 0.12 + lighting.fogDensity * 0.08
                )
                .frame(width: geometry.size.width * 0.42, height: geometry.size.height * 0.14)
                .rotationEffect(.degrees(-4 + tilt * 0.14))
                .position(
                    x: anchorX - CGFloat(performerMotionSample.focus) * 36,
                    y: anchorY + baseHeight * 0.34 + focusY * 12
                )
                .blur(radius: 8 - flare * 2)
                .colorMultiply(lighting.shadowColor.swiftUIColor)
                .blendMode(.screen)
            }

            if let performerRigSample {
                WeekenderPerformerRigView(
                    primaryURL: primaryURL,
                    portraitURL: portraitURL,
                    accentURL: accentURL,
                    costumeProfile: performerCostumeProfile,
                    boneProfile: performerBoneProfile,
                    meshProfile: performerMeshProfile,
                    materialPack: performerMaterialPack,
                    costumeBaseURL: performerMaterialPack.bodyDiffuseURL,
                    costumeGlowURL: performerMaterialPack.bodyNormalURL ?? performerMaterialPack.detailNormalURL,
                    costumeNeutralURL: performerMaterialPack.skinDiffuseURL,
                    costumeAccentURL: performerMaterialPack.detailDiffuseURL ?? performerMaterialPack.ornamentDiffuseURL,
                    lighting: lighting,
                    camera: camera,
                    motionSample: performerMotionSample,
                    rigSample: performerRigSample,
                    elapsed: elapsed,
                    frameSize: geometry.size,
                    anchor: CGPoint(x: anchorX, y: anchorY),
                    bodySize: CGSize(width: baseWidth, height: baseHeight)
                )
            } else if let primaryURL {
                NativeArtworkSurface(
                    url: primaryURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.9
                )
                .frame(width: baseWidth, height: baseHeight)
                .scaleEffect(1.0 + CGFloat(performerMotionSample.pulse) * 0.05 + flare * 0.03)
                .rotationEffect(.degrees(tilt))
                .colorMultiply(lighting.keyColor.swiftUIColor)
                .position(x: anchorX, y: anchorY)
                .shadow(color: lighting.rimColor.swiftUIColor.opacity(0.2 + performerMotionSample.energy * 0.18), radius: 26, y: 18)
            }
        }
    }

    @ViewBuilder
    private func weekenderStageSceneLayer(
        _ layer: NativeStageSceneLayerState,
        in geometry: GeometryProxy,
        cameraState: NativeStageCameraState,
        effect: NativeStageEffectSample
    ) -> some View {
        let camera = cameraState.sample
        let panX = CGFloat(camera.panX)
        let panY = CGFloat(camera.panY)
        let focusX = CGFloat(camera.focusX)
        let focusY = CGFloat(camera.focusY)
        let overlayOpacity = max(0.04, layer.weight)

        switch layer.textureIndex {
        case 54:
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.08 + overlayOpacity * (0.14 + effect.chou * 0.12)
            )
            .frame(width: geometry.size.width * 0.9, height: geometry.size.height * 0.2)
            .rotationEffect(.degrees(-4 + Double(focusX) * 3.6))
            .position(
                x: geometry.size.width * 0.54 + panX * 64,
                y: geometry.size.height * 0.18 + panY * 18
            )
            .blendMode(.screen)

        case 48:
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.06 + overlayOpacity * (0.22 + effect.cloud * 0.16)
            )
            .frame(width: min(geometry.size.width, geometry.size.height) * 0.58, height: min(geometry.size.width, geometry.size.height) * 0.58)
            .rotationEffect(.degrees(Double(runtime.completionRatio * 22) + Double(focusX) * 6))
            .position(
                x: geometry.size.width * 0.5 + focusX * 46,
                y: geometry.size.height * 0.52 + panY * 26
            )
            .blendMode(.screen)

        case 52:
            ForEach(0..<2, id: \.self) { index in
                let upper = index == 0
                NativeArtworkSurface(
                    url: layer.textureURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.05 + overlayOpacity * (0.1 + effect.bush * 0.2)
                )
                .frame(width: geometry.size.width * 0.76, height: geometry.size.height * 0.14)
                .rotationEffect(.degrees(upper ? -7 + Double(focusX) * 2.5 : 6 - Double(focusX) * 2.0))
                .position(
                    x: geometry.size.width * 0.5 + CGFloat(upper ? 1 : -1) * panX * 58,
                    y: geometry.size.height * (upper ? 0.26 : 0.78) + CGFloat(upper ? -1 : 1) * panY * 18
                )
                .blendMode(.screen)
            }

        case 57:
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.06 + overlayOpacity * (0.12 + effect.bush * 0.14)
            )
            .frame(width: geometry.size.width * 0.68, height: geometry.size.height * 0.11)
            .rotationEffect(.degrees(-3 + Double(panX) * 6))
            .position(
                x: geometry.size.width * 0.52 + focusX * 48,
                y: geometry.size.height * 0.84 + panY * 14
            )
            .blendMode(.plusLighter)

        case 16:
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.04 + overlayOpacity * (0.16 + effect.cloud * 0.12)
            )
            .frame(width: geometry.size.width * 0.54, height: geometry.size.width * 0.54)
            .scaleEffect(0.92 + CGFloat(effect.cloud) * 0.08)
            .position(
                x: geometry.size.width * 0.54 + focusX * 44,
                y: geometry.size.height * 0.5 + focusY * -22
            )
            .blendMode(.screen)

        case 30, 3:
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.04 + overlayOpacity * (0.1 + effect.bush * 0.18)
            )
            .frame(width: geometry.size.width * 0.84, height: geometry.size.height * (layer.textureIndex == 30 ? 0.1 : 0.08))
            .rotationEffect(.degrees(layer.textureIndex == 30 ? -2.4 : 2.8))
            .position(
                x: geometry.size.width * 0.5 + panX * (layer.textureIndex == 30 ? -52 : 38),
                y: geometry.size.height * (layer.textureIndex == 30 ? 0.7 : 0.34) + panY * 18
            )
            .blendMode(.screen)

        default:
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.03 + overlayOpacity * 0.08
            )
            .frame(width: geometry.size.width * 0.34, height: geometry.size.height * 0.18)
            .position(
                x: geometry.size.width * 0.5 + panX * 24,
                y: geometry.size.height * 0.22 + panY * 14
            )
            .blendMode(.screen)
        }
    }

    @ViewBuilder
    private func weekenderPVEffectOverlay(in geometry: GeometryProxy, cameraState: NativeStageCameraState) -> some View {
        if !activePVEffectLayers.isEmpty {
            ForEach(activePVEffectLayers) { layer in
                weekenderPVEffectLayer(layer, in: geometry, cameraState: cameraState)
            }
        }
    }

    @ViewBuilder
    private func weekenderPVEffectLayer(
        _ layer: NativePVEffectRenderLayer,
        in geometry: GeometryProxy,
        cameraState: NativeStageCameraState
    ) -> some View {
        let objectState = layer.objectState
        let baseSize = pvEffectBaseSize(for: objectState.role, geometry: geometry)
        let width = baseSize.width * CGFloat(min(max(0.55, objectState.scaleX * 0.42), 1.8))
        let height = baseSize.height * CGFloat(min(max(0.55, objectState.scaleY * 0.42), 1.8))
        let opacity = pvEffectOpacity(for: objectState.role) * objectState.opacity * layer.weight

        if opacity > 0.02 {
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: opacity
            )
            .frame(width: width, height: height)
            .rotationEffect(.degrees(objectState.rotationDegrees + Double(cameraState.sample.focusX) * 8))
            .position(
                x: geometry.size.width * objectState.x + CGFloat(cameraState.sample.panX) * 54.0,
                y: geometry.size.height * objectState.y + CGFloat(cameraState.sample.panY) * 26.0
            )
            .blendMode(pvEffectBlendMode(for: objectState.role))
        }
    }

    private func shouldRender(_ program: NativePVEffectProgram, sceneSample: NativeStageSceneSample?) -> Bool {
        guard let sceneSample else {
            return false
        }
        return program.sectionCode == sceneSample.currentSectionCode || program.sectionCode == sceneSample.nextSectionCode
    }

    private func pvEffectWeight(for program: NativePVEffectProgram, sceneSample: NativeStageSceneSample?) -> Double {
        guard let sceneSample else {
            return 0
        }
        if program.sectionCode == sceneSample.currentSectionCode {
            return sceneSample.nextSectionCode == nil ? 1 : max(0.36, 1.0 - sceneSample.transitionProgress)
        }
        if program.sectionCode == sceneSample.nextSectionCode {
            return max(0.18, sceneSample.transitionProgress)
        }
        return 0
    }

    private func pvEffectTextureURL(for role: NativePVEffectRole) -> URL? {
        switch role {
        case .floor:
            return nativeSongAssets.stageSceneTextureURL(index: 57) ?? nativeSongAssets.stageTextureURLs.first
        case .wall:
            return nativeSongAssets.stageSceneTextureURL(index: 52) ?? nativeSongAssets.selectionBackgroundURL
        case .ring:
            return nativeSongAssets.stageSceneTextureURL(index: 48) ?? nativeSongAssets.selectionOrbitURL
        case .glyph:
            return nativeSongAssets.selectionStripURL ?? nativeSongAssets.gameplayTextureURLs.first
        case .light:
            return nativeSongAssets.gameplayTextureURLs.dropFirst(2).first ?? nativeSongAssets.selectionOrbitURL
        case .accent:
            return nativeSongAssets.songThumbnailDisplayURL
                ?? nativeSongAssets.heroPortraitURL
                ?? nativeSongAssets.gameplayTextureURLs.dropFirst().first
        }
    }

    private func pvEffectBaseSize(for role: NativePVEffectRole, geometry: GeometryProxy) -> CGSize {
        switch role {
        case .floor:
            return CGSize(width: geometry.size.width * 0.44, height: geometry.size.height * 0.12)
        case .wall:
            return CGSize(width: geometry.size.width * 0.34, height: geometry.size.height * 0.22)
        case .ring:
            return CGSize(width: geometry.size.width * 0.22, height: geometry.size.width * 0.22)
        case .glyph:
            return CGSize(width: geometry.size.width * 0.24, height: geometry.size.height * 0.16)
        case .light:
            return CGSize(width: geometry.size.width * 0.18, height: geometry.size.width * 0.18)
        case .accent:
            return CGSize(width: geometry.size.width * 0.18, height: geometry.size.height * 0.24)
        }
    }

    private func pvEffectOpacity(for role: NativePVEffectRole) -> Double {
        switch role {
        case .floor:
            return 0.14
        case .wall:
            return 0.16
        case .ring:
            return 0.18
        case .glyph:
            return 0.22
        case .light:
            return 0.2
        case .accent:
            return 0.16
        }
    }

    private func pvEffectBlendMode(for role: NativePVEffectRole) -> BlendMode {
        switch role {
        case .light, .ring:
            return .plusLighter
        case .glyph, .wall, .floor, .accent:
            return .screen
        }
    }

    private func weekenderRibbonTexture(for index: Int) -> URL? {
        if index.isMultiple(of: 2), nativeSongAssets.stageTextureURLs.count > 1 {
            return nativeSongAssets.stageTextureURLs[1]
        }
        if nativeSongAssets.stageTextureURLs.count > 2 {
            return nativeSongAssets.stageTextureURLs[2]
        }
        return nativeSongAssets.gameplayTextureURLs.first
    }

    private func sectionRibbon(markers: [ChartMarker]) -> some View {
        HStack(spacing: 8) {
            ForEach(markers) { marker in
                let active = marker.id == runtime.currentSectionMarker?.id
                Text(marker.label)
                    .font(.system(size: 10, weight: .black, design: .rounded))
                    .foregroundStyle(active ? Color.white : Color.white.opacity(0.72))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 6)
                    .background(
                        Capsule()
                            .fill(active ? profile.accent.opacity(0.92) : Color.black.opacity(0.24))
                    )
                    .overlay(
                        Capsule()
                            .stroke(active ? profile.secondary.opacity(0.96) : Color.white.opacity(0.08), lineWidth: 1)
                    )
            }
            Spacer()
        }
    }
}

private struct DivaNoteGlyph: View {
    let assets: NativeSongRuntimeAssets
    let lane: Int
    let accent: Bool
    let style: ChartNoteStyle
    let visualState: TimelineNoteVisualState

    var body: some View {
        let accentColor = noteStyleAccent(style, lane: lane)
        let pendingColor = notePendingFill(style: style, lane: lane)
        let primaryName = gameplayPrimaryNoteSpriteName(lane: lane, style: style, accent: accent)
        let glowName = gameplayGlowNoteSpriteName(lane: lane, style: style)
        let accentName = gameplayAccentNoteSpriteName(lane: lane, style: style, accent: accent)
        let primaryURL = assets.gameplayCommonSpriteURL(named: primaryName)
        let glowURL = glowName.flatMap { assets.gameplayCommonSpriteURL(named: $0) }
        let accentURL = accentName.flatMap { assets.gameplayCommonSpriteURL(named: $0) }
        let usesSpriteRendering = primaryURL != nil || glowURL != nil || accentURL != nil
        let baseSize = gameplayNoteSize(style: style, accent: accent)

        Group {
            if usesSpriteRendering {
                ZStack {
                    if let glowURL {
                        NativeArtworkSurface(
                            url: glowURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.42,
                            contentMode: .fit
                        )
                        .frame(width: baseSize * 1.24, height: baseSize * 1.24)
                        .blendMode(.screen)
                    }

                    if let accentURL, accent {
                        NativeArtworkSurface(
                            url: accentURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.34,
                            contentMode: .fit
                        )
                        .frame(width: baseSize * 1.3, height: baseSize * 1.3)
                        .blendMode(.screen)
                    }

                    if let primaryURL {
                        NativeArtworkSurface(
                            url: primaryURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: visualState == .pending ? 0.98 : 0.72,
                            contentMode: .fit
                        )
                        .frame(width: baseSize, height: baseSize)
                    }
                }
            } else {
                ZStack {
                    if accent {
                        Circle()
                            .stroke(accentColor.opacity(0.72), lineWidth: 3)
                            .frame(width: 58, height: 58)
                    }
                    Circle()
                        .fill((visualState == .pending ? pendingColor : visualState.fillColor).opacity(0.34))
                        .frame(width: accent ? 52 : 44, height: accent ? 52 : 44)
                    Circle()
                        .stroke(accentColor, lineWidth: 2)
                        .frame(width: accent ? 52 : 44, height: accent ? 52 : 44)
                    switch style {
                    case .tap:
                        Text(laneGlyph(lane))
                            .font(.system(size: accent ? 22 : 18, weight: .black, design: .rounded))
                            .foregroundStyle(.white)
                    case .hold:
                        RoundedRectangle(cornerRadius: 16)
                            .fill(accentColor.opacity(0.22))
                            .frame(width: accent ? 76 : 68, height: accent ? 30 : 26)
                        RoundedRectangle(cornerRadius: 16)
                            .stroke(accentColor, lineWidth: 2)
                            .frame(width: accent ? 76 : 68, height: accent ? 30 : 26)
                        Text(laneGlyph(lane))
                            .font(.system(size: accent ? 18 : 16, weight: .black, design: .rounded))
                            .foregroundStyle(.white)
                    case .star:
                        Image(systemName: "star.fill")
                            .font(.system(size: accent ? 24 : 20, weight: .black))
                            .foregroundStyle(.white)
                    case .rush:
                        HStack(spacing: 2) {
                            Image(systemName: "chevron.right")
                            Image(systemName: "chevron.right")
                        }
                        .font(.system(size: accent ? 16 : 14, weight: .black))
                        .foregroundStyle(.white)
                    }
                }
            }
        }
        .scaleEffect(visualState.scale)
        .shadow(color: accentColor.opacity(usesSpriteRendering ? 0.28 : 0.38), radius: accent ? 14 : 8)
    }
}

private struct DivaLaneTargetView: View {
    let assets: NativeSongRuntimeAssets
    let lane: Int
    let chanceActive: Bool

    var body: some View {
        let targetName = gameplayLaneTargetSpriteName(lane: lane, accent: chanceActive)
        let glowName = gameplayLaneGlowSpriteName(lane: lane)

        ZStack {
            if let handURL = assets.gameplayCommonSpriteURL(named: "TARGET_HAND") {
                NativeArtworkSurface(
                    url: handURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.3,
                    contentMode: .fit
                )
                .frame(width: 18, height: 54)
                .offset(y: 10)
                .blendMode(.screen)
            }

            if let glowURL = glowName.flatMap({ assets.gameplayCommonSpriteURL(named: $0) }) {
                NativeArtworkSurface(
                    url: glowURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.34,
                    contentMode: .fit
                )
                .frame(width: 82, height: 82)
                .blendMode(.screen)
            }

            if let targetURL = assets.gameplayCommonSpriteURL(named: targetName) {
                NativeArtworkSurface(
                    url: targetURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.98,
                    contentMode: .fit
                )
                .frame(width: 76, height: 76)
            } else {
                ZStack {
                    Circle()
                        .fill(laneColor(lane).opacity(0.22))
                        .frame(width: 72, height: 72)
                    Circle()
                        .stroke(laneColor(lane), lineWidth: 3)
                        .frame(width: 72, height: 72)
                    Text(laneGlyph(lane))
                        .font(.system(size: 26, weight: .black, design: .rounded))
                        .foregroundStyle(.white)
                }
            }
        }
    }
}

private func gameplayLaneBaseName(_ lane: Int) -> String {
    switch lane {
    case 0: return "SHIKAKU"
    case 1: return "SANKAKU"
    case 2: return "BATSU"
    default: return "MARU"
    }
}

private func gameplayPrimaryNoteSpriteName(lane: Int, style: ChartNoteStyle, accent: Bool) -> String {
    let base = gameplayLaneBaseName(lane)
    switch style {
    case .tap:
        return accent ? "BUTTON_\(base)_SYNC" : "BUTTON_\(base)"
    case .hold:
        return "BUTTON_WHT_\(base)"
    case .star:
        return lane.isMultiple(of: 2)
            ? (accent ? "BUTTON_SLIDE20_L_SYNC" : "BUTTON_SLIDE20_L")
            : (accent ? "BUTTON_SLIDE20_R_SYNC" : "BUTTON_SLIDE20_R")
    case .rush:
        return lane.isMultiple(of: 2) ? "BUTTON_SLIDE20_L" : "BUTTON_SLIDE20_R"
    }
}

private func gameplayGlowNoteSpriteName(lane: Int, style: ChartNoteStyle) -> String? {
    let base = gameplayLaneBaseName(lane)
    switch style {
    case .tap, .hold:
        return "BUTTON_SDW_\(base)"
    case .star, .rush:
        return "BUTTON_SDW_SLD_M03"
    }
}

private func gameplayAccentNoteSpriteName(lane: Int, style: ChartNoteStyle, accent: Bool) -> String? {
    guard accent else {
        return nil
    }
    switch style {
    case .tap, .hold:
        return gameplayLaneTargetSpriteName(lane: lane, accent: true)
    case .star:
        return "TGT_SLIDE20_S"
    case .rush:
        return "TGT_SLIDE20B"
    }
}

private func gameplayLaneTargetSpriteName(lane: Int, accent: Bool) -> String {
    let base = gameplayLaneBaseName(lane)
    return accent ? "TGT_\(base)_S" : "TGT_\(base)"
}

private func gameplayLaneGlowSpriteName(lane: Int) -> String? {
    "BUTTON_SDW_\(gameplayLaneBaseName(lane))"
}

private func gameplayJudgeSpriteName(_ judge: JudgeKind) -> String {
    switch judge {
    case .cool:
        return "VALU_COOL01"
    case .fine:
        return "VALU_FINE01"
    case .safe:
        return "VALU_SAFE"
    case .sad:
        return "VALU_SAD"
    case .worst:
        return "VALU_WORST"
    }
}

private func gameplayNoteSize(style: ChartNoteStyle, accent: Bool) -> CGFloat {
    switch style {
    case .tap:
        return accent ? 66 : 56
    case .hold:
        return accent ? 78 : 64
    case .star:
        return accent ? 86 : 72
    case .rush:
        return accent ? 84 : 70
    }
}

private struct ResultScreenView: View {
    let profile: DivaSongProfile
    let song: SongSummary?
    let result: RunResult?
    let difficulty: ChartDifficultySummary?
    let bestScore: Int
    let selectedAction: ResultActionSelection
    let showsArchiveLab: Bool
    let onRetry: () -> Void
    let onSongSelect: () -> Void
    let onTitle: () -> Void
    let onArchiveLab: () -> Void

    private var audioSignature: PayloadVisualSignature {
        payloadVisualSignature(from: song?.audioProbe, fallbackSeed: "pv_626_audio")
    }

    private var chartSignature: PayloadVisualSignature {
        payloadVisualSignature(from: difficulty?.payloadProbe, fallbackSeed: difficulty?.chartPath ?? "pv_626_chart")
    }

    private var nativeSongAssets: NativeSongRuntimeAssets {
        NativeAssetOverrideSupport.songAssets(songID: song?.songID ?? "626")
    }

    private var chanceBackdropTextureURL: URL? {
        guard result?.chanceSuccess == true else {
            return nil
        }
        return nativeSongAssets.chanceTextureURL(index: 10)
            ?? nativeSongAssets.chanceTextureURL(index: 11)
            ?? nativeSongAssets.stageSceneTextureURL(index: 48)
    }

    private var chanceChromeTextureURL: URL? {
        guard result?.chanceSuccess == true else {
            return nil
        }
        return nativeSongAssets.chanceTextureURL(index: 13)
            ?? nativeSongAssets.chanceTextureURL(index: 15)
            ?? nativeSongAssets.selectionStripURL
    }

    private var chanceOrbitTextureURL: URL? {
        guard result?.chanceSuccess == true else {
            return nil
        }
        return nativeSongAssets.chanceTextureURL(index: 3)
            ?? nativeSongAssets.chanceTextureURL(index: 7)
            ?? nativeSongAssets.selectionOrbitURL
    }

    var body: some View {
        ZStack {
            resultBackdrop

            VStack(alignment: .leading, spacing: 24) {
                HStack(alignment: .top, spacing: 22) {
                    resultHeroPanel
                    Spacer()
                    resultRankPanel
                }

                resultMetricBand

                HStack(alignment: .top, spacing: 22) {
                    resultJudgeBreakdown
                        .frame(width: 340)
                    resultFactDeck
                        .frame(maxWidth: .infinity, alignment: .leading)
                    resultPortraitDeck
                        .frame(width: 320)
                }

                resultActionRail
            }
            .padding(44)
        }
    }

    private var resultHeroPanel: some View {
        DivaChromePanel(
            accent: profile.secondary,
            secondary: profile.accent,
            overlayURL: nativeSongAssets.selectionStripURL ?? nativeSongAssets.selectionBackgroundURL,
            slant: 28
        ) {
            HStack(spacing: 18) {
                WeekenderLogoLockupView(profile: profile, nativeSongAssets: nativeSongAssets, compact: true)
                    .frame(width: 260, height: 156)

                VStack(alignment: .leading, spacing: 8) {
                    NativeGameplayNamedStripView(
                        assets: nativeSongAssets,
                        spriteNames: result?.cleared == true
                            ? ["SUC_TXT_S", "SUC_TXT_U", "SUC_TXT_C", "SUC_TXT_C", "SUC_TXT_E", "SUC_TXT_S", "SUC_TXT_S"]
                            : ["FAIL_INFO_TXT_F", "FAIL_INFO_TXT_A", "FAIL_INFO_TXT_I", "FAIL_INFO_TXT_L", "FAIL_INFO_TXT_E", "FAIL_INFO_TXT_D"],
                        spacing: 1,
                        height: 34,
                        opacity: 0.98
                    )
                    Text("Weekender Girl / \(difficulty?.label ?? result?.difficultyLabel ?? "Extreme")")
                        .font(.title2.bold())
                        .foregroundStyle(profile.secondary)
                    Text("PV 626 / Weekender Girl live result")
                        .font(.system(size: 13, weight: .bold, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.78))
                    HStack(spacing: 10) {
                        resultHeaderTag(text: result?.verdictLabel.uppercased() ?? "NO RESULT", accent: profile.accent)
                        resultHeaderTag(
                            text: result?.chanceSuccess == true ? "CHANCE CLEARED" : "CHANCE MISS",
                            accent: profile.tertiary
                        )
                        resultHeaderTag(text: "BEST \(bestScore.formatted())", accent: .white)
                    }
                    if let songStampURL = nativeSongAssets.songStampURL {
                        NativeArtworkSurface(
                            url: songStampURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.18,
                            contentMode: .fit
                        )
                        .frame(width: 76, height: 76)
                        .rotationEffect(.degrees(-12))
                        .blendMode(.screen)
                    }
                }
            }
        }
    }

    private var resultRankPanel: some View {
        DivaChromePanel(
            accent: profile.accent,
            secondary: .white,
            overlayURL: chanceOrbitTextureURL ?? nativeSongAssets.selectionOrbitURL ?? nativeSongAssets.stageSceneTextureURL(index: 48),
            slant: 26
        ) {
            VStack(alignment: .center, spacing: 10) {
                Text(rankLabel(for: result))
                    .font(.system(size: 38, weight: .black, design: .rounded))
                    .foregroundStyle(.white)
                ZStack {
                    if let syncBaseURL = nativeSongAssets.gameplayCommonSpriteURL(named: "SYNC_INFO_BASE_M")
                        ?? nativeSongAssets.gameplayCommonSpriteURL(named: "SYNC_INFO_BASE") {
                        NativeArtworkSurface(
                            url: syncBaseURL,
                            fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                            opacity: 0.96,
                            contentMode: .fit
                        )
                        .frame(width: 214, height: 38)
                    }
                    NativeGameplayNumberStripView(
                        assets: nativeSongAssets,
                        prefix: "SYNC_NUM",
                        value: "\(Int(((result?.accuracy ?? 0) * 100).rounded()))",
                        minDigits: 3,
                        spacing: 1,
                        height: 22
                    )
                }
                if let chanceTextURL = nativeSongAssets.gameplayCommonSpriteURL(
                    named: result?.chanceSuccess == true ? "CHANCE_TXT04_2" : "CHANCE_TXT02"
                ) {
                    NativeArtworkSurface(
                        url: chanceTextURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.98,
                        contentMode: .fit
                    )
                    .frame(width: 182, height: 18)
                } else {
                    Text(result?.chanceSuccess == true ? "CHANCE CLEARED" : "CHANCE MISS")
                        .font(.system(size: 12, weight: .black, design: .monospaced))
                        .foregroundStyle(profile.tertiary)
                }
                segmentedResultMeter(
                    title: "ACCURACY",
                    value: result?.accuracy ?? 0,
                    accent: profile.secondary,
                    secondary: profile.accent
                )
                segmentedResultMeter(
                    title: "VOLTAGE",
                    value: result?.voltagePeak ?? 0,
                    accent: .white,
                    secondary: profile.secondary
                )
            }
        }
        .frame(width: 300)
    }

    private var resultMetricBand: some View {
        HStack(spacing: 14) {
            resultMetricPanel(title: "RANK", value: rankLabel(for: result), detail: result?.verdictLabel ?? "No Result", accent: profile.accent)
            resultMetricPanel(title: "SCORE", value: (result?.score ?? 0).formatted(), detail: "BEST \(bestScore.formatted())", accent: profile.secondary)
            resultMetricPanel(title: "COMBO", value: (result?.maxCombo ?? 0).formatted(), detail: "MAX", accent: profile.tertiary)
            resultMetricPanel(title: "VOLTAGE", value: "\(Int((result?.voltagePeak ?? 0) * 100))%", detail: "PEAK", accent: .white)
            resultMetricPanel(title: "LIFE", value: "\(result?.remainingLife ?? 0)", detail: "END", accent: profile.secondary)
        }
    }

    private var resultJudgeBreakdown: some View {
        let totalNotes = max(result?.judgeTally.total ?? 0, 1)

        return DivaChromePanel(
            accent: profile.secondary,
            secondary: profile.accent,
            overlayURL: nativeSongAssets.stageSceneTextureURL(index: 57) ?? nativeSongAssets.stageSceneTextureURL(index: 54),
            slant: 24
        ) {
            VStack(alignment: .leading, spacing: 14) {
                Text("JUDGE BREAKDOWN")
                    .font(.system(size: 12, weight: .black, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.72))
                judgeBar(title: "COOL", value: result?.judgeTally.cool ?? 0, total: totalNotes, accent: .mint)
                judgeBar(title: "FINE", value: result?.judgeTally.fine ?? 0, total: totalNotes, accent: .blue)
                judgeBar(title: "SAFE", value: result?.judgeTally.safe ?? 0, total: totalNotes, accent: .orange)
                judgeBar(title: "SAD", value: result?.judgeTally.sad ?? 0, total: totalNotes, accent: .pink)
                judgeBar(title: "WORST", value: result?.judgeTally.worst ?? 0, total: totalNotes, accent: .red)
            }
        }
    }

    private var resultFactDeck: some View {
        DivaChromePanel(
            accent: profile.tertiary,
            secondary: profile.accent,
            overlayURL: chanceChromeTextureURL ?? nativeSongAssets.stageSceneTextureURL(index: 52) ?? nativeSongAssets.selectionBackgroundURL,
            slant: 24
        ) {
            VStack(alignment: .leading, spacing: 14) {
                Text("LIVE SUMMARY")
                    .font(.system(size: 12, weight: .black, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.72))
                resultFactRow(title: "Accuracy", value: "\(Int((result?.accuracy ?? 0) * 100))%")
                resultFactRow(title: "Profile", value: result?.profile.label ?? "Manual")
                resultFactRow(title: "Chance", value: result?.chanceSuccess == true ? "CLEARED" : "MISS")
                resultFactRow(title: "Special", value: "\(result?.specialNoteCount ?? 0)")
                resultFactRow(title: "Sections", value: "\(result?.sectionCount ?? 0)")
                resultFactRow(title: "Finished", value: result?.finishedAt.formatted(date: .omitted, time: .shortened) ?? "--:--")
                if nativeDebugUIEnabled {
                    probePanel(title: "AUDIO PAYLOAD", signature: audioSignature, accent: profile.secondary)
                    probePanel(title: "CHART PAYLOAD", signature: chartSignature, accent: profile.accent)
                }
            }
        }
    }

    private var resultPortraitDeck: some View {
        DivaChromePanel(
            accent: profile.accent,
            secondary: profile.secondary,
            overlayURL: nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.stageSceneTextureURL(index: 48),
            slant: 24
        ) {
            VStack(alignment: .leading, spacing: 14) {
                if let portraitURL = nativeSongAssets.heroPortraitURL {
                    NativeArtworkSurface(
                        url: portraitURL,
                        fallbackGradient: LinearGradient(colors: [profile.accent, profile.secondary], startPoint: .topLeading, endPoint: .bottomTrailing)
                    )
                    .frame(width: 280, height: 352)
                    .clipShape(RoundedRectangle(cornerRadius: 26))
                    .overlay(
                        RoundedRectangle(cornerRadius: 26)
                            .stroke(Color.white.opacity(0.18), lineWidth: 1)
                    )
                }
                resultFactRow(title: "Song", value: "Weekender Girl")
                resultFactRow(title: "Difficulty", value: difficulty?.label ?? result?.difficultyLabel ?? "Extreme")
            }
        }
    }

    private var resultActionRail: some View {
        DivaChromePanel(
            accent: profile.secondary,
            secondary: .white,
            overlayURL: chanceChromeTextureURL ?? nativeSongAssets.selectionStripURL ?? nativeSongAssets.selectionOrbitURL,
            slant: 20,
            padding: EdgeInsets(top: 14, leading: 16, bottom: 14, trailing: 16)
        ) {
            HStack(spacing: 14) {
                Button("Retry") { onRetry() }
                    .buttonStyle(DivaPrimaryButtonStyle(accent: profile.accent, selected: selectedAction == .retry))
                Button("Song Select") { onSongSelect() }
                    .buttonStyle(DivaSecondaryButtonStyle(accent: profile.secondary, selected: selectedAction == .songSelect))
                Button("Title") { onTitle() }
                    .buttonStyle(DivaSecondaryButtonStyle(accent: profile.tertiary, selected: selectedAction == .title))
                if showsArchiveLab {
                    Button("Archive Lab") { onArchiveLab() }
                        .buttonStyle(DivaSecondaryButtonStyle(accent: .white, selected: selectedAction == .archiveLab))
                }
            }
        }
    }

    private func rankLabel(for result: RunResult?) -> String {
        guard let result else {
            return "--"
        }
        if result.accuracy >= 0.97 {
            return "PERFECT"
        }
        if result.accuracy >= 0.92 {
            return "EXCELLENT"
        }
        if result.accuracy >= 0.85 {
            return "GREAT"
        }
        if result.cleared {
            return "CLEAR"
        }
        return "FAILED"
    }

    private func resultMetricPanel(title: String, value: String, detail: String, accent: Color) -> some View {
        DivaChromePanel(
            accent: accent,
            secondary: profile.secondary,
            overlayURL: nativeSongAssets.stageSceneTextureURL(index: 54),
            slant: 18,
            padding: EdgeInsets(top: 12, leading: 14, bottom: 12, trailing: 14)
        ) {
            VStack(alignment: .leading, spacing: 5) {
                Text(title)
                    .font(.system(size: 11, weight: .black, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.68))
                resultMetricValue(title: title, value: value)
                Text(detail)
                    .font(.system(size: 11, weight: .bold, design: .monospaced))
                    .foregroundStyle(accent.opacity(0.92))
            }
        }
    }

    @ViewBuilder
    private func resultMetricValue(title: String, value: String) -> some View {
        let compactValue = value.replacingOccurrences(of: ",", with: "")
        switch title {
        case "SCORE":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "SCORE_NUM",
                value: compactValue,
                minDigits: 7,
                spacing: 1,
                height: 22
            )
        case "COMBO":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "CMB_NUM",
                value: compactValue,
                spacing: 1,
                height: 18
            )
        case "VOLTAGE":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "ENERGY_NUM",
                value: compactValue,
                spacing: 1,
                height: 18
            )
        case "LIFE":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "LIFE_SAFE_NUM",
                value: compactValue,
                minDigits: 3,
                spacing: 1,
                height: 18
            )
        default:
            Text(value)
                .font(.system(size: 27, weight: .black, design: .rounded))
                .foregroundStyle(.white)
        }
    }

    private func resultHeaderTag(text: String, accent: Color) -> some View {
        Text(text)
            .font(.system(size: 11, weight: .black, design: .monospaced))
            .foregroundStyle(.white.opacity(0.9))
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                Capsule()
                    .fill(Color.black.opacity(0.28))
            )
            .overlay(
                Capsule()
                    .stroke(accent.opacity(0.9), lineWidth: 1)
            )
    }

    private func segmentedResultMeter(title: String, value: Double, accent: Color, secondary: Color) -> some View {
        let clampedValue = min(max(value, 0), 1)
        return VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(title)
                    .font(.system(size: 10, weight: .black, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.68))
                Spacer()
                Text("\(Int(clampedValue * 100))%")
                    .font(.system(size: 11, weight: .bold, design: .monospaced))
                    .foregroundStyle(.white.opacity(0.84))
            }
            HStack(spacing: 5) {
                let activeSegments = Int((clampedValue * 14).rounded(.up))
                ForEach(0..<14, id: \.self) { index in
                    RoundedRectangle(cornerRadius: 4)
                        .fill(
                            LinearGradient(
                                colors: index < activeSegments
                                    ? [accent.opacity(0.86), secondary.opacity(0.92), .white.opacity(0.96)]
                                    : [Color.white.opacity(0.06), Color.white.opacity(0.14)],
                                startPoint: .leading,
                                endPoint: .trailing
                            )
                        )
                        .frame(height: 12)
                }
            }
        }
    }

    private func judgeBar(title: String, value: Int, total: Int, accent: Color) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(title)
                    .font(.system(size: 15, weight: .black, design: .rounded))
                    .foregroundStyle(.white)
                Spacer()
                if value < 1000 {
                    NativeGameplayNumberStripView(
                        assets: nativeSongAssets,
                        prefix: "CHANCE_RSLT_NUM",
                        value: "\(value)",
                        minDigits: 2,
                        spacing: 1,
                        height: 16
                    )
                } else {
                    Text(value.formatted())
                        .font(.system(size: 18, weight: .black, design: .rounded))
                        .foregroundStyle(accent)
                }
            }
            GeometryReader { geometry in
                let clamped = Double(value) / Double(max(total, 1))
                ZStack(alignment: .leading) {
                    Capsule()
                        .fill(Color.white.opacity(0.08))
                    Capsule()
                        .fill(
                            LinearGradient(
                                colors: [accent.opacity(0.86), .white.opacity(0.96)],
                                startPoint: .leading,
                                endPoint: .trailing
                            )
                        )
                        .frame(width: max(16, geometry.size.width * clamped))
                }
            }
            .frame(height: 14)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(
            DivaChromePanelBackground(
                accent: accent,
                secondary: .white,
                overlayURL: nil,
                slant: 16
            )
        )
    }

    private func resultFactRow(title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title.uppercased())
                .font(.system(size: 11, weight: .black, design: .monospaced))
                .foregroundStyle(.white.opacity(0.72))
            resultFactValue(title: title, value: value)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            DivaChromePanelBackground(
                accent: profile.tertiary,
                secondary: profile.secondary,
                overlayURL: nil,
                slant: 16
            )
        )
    }

    @ViewBuilder
    private func resultFactValue(title: String, value: String) -> some View {
        let upperTitle = title.uppercased()
        let compactValue = value.replacingOccurrences(of: ",", with: "")

        switch upperTitle {
        case "ACCURACY":
            NativeGameplayNumberStripView(
                assets: nativeSongAssets,
                prefix: "SYNC_NUM",
                value: compactValue,
                minDigits: 3,
                spacing: 1,
                height: 18
            )
        case "SPECIAL", "SECTIONS":
            if compactValue.allSatisfy(\.isNumber) {
                NativeGameplayNumberStripView(
                    assets: nativeSongAssets,
                    prefix: "CHANCE_RSLT_NUM",
                    value: compactValue,
                    minDigits: 2,
                    spacing: 1,
                    height: 18
                )
            } else {
                Text(value)
                    .font(.system(size: 20, weight: .bold, design: .rounded))
                    .foregroundStyle(.white)
            }
        case "CHANCE":
            if let chanceTextURL = nativeSongAssets.gameplayCommonSpriteURL(named: value == "CLEARED" ? "CHANCE_TXT04_2" : "CHANCE_TXT02") {
                NativeArtworkSurface(
                    url: chanceTextURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.98,
                    contentMode: .fit
                )
                .frame(width: 176, height: 18)
            } else {
                Text(value)
                    .font(.system(size: 20, weight: .bold, design: .rounded))
                    .foregroundStyle(.white)
            }
        default:
            Text(value)
                .font(.system(size: 20, weight: .bold, design: .rounded))
                .foregroundStyle(.white)
        }
    }

    private func probePanel(title: String, signature: PayloadVisualSignature, accent: Color) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title)
                .font(.system(size: 12, weight: .black, design: .rounded))
                .foregroundStyle(.white.opacity(0.72))
            Text(signature.label)
                .font(.system(size: 17, weight: .bold, design: .rounded))
                .foregroundStyle(.white)
            Text("\(signature.headline) / \(signature.detail)")
                .font(.system(size: 11, weight: .semibold, design: .monospaced))
                .foregroundStyle(.white.opacity(0.82))
            ProbeSpectrumView(signature: signature, accent: accent, height: 58)
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 20)
                .fill(Color.black.opacity(0.28))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 20)
                .stroke(accent.opacity(0.86), lineWidth: 1)
        )
    }

    @ViewBuilder
    private var resultBackdrop: some View {
        if let selectionBackgroundURL = nativeSongAssets.selectionBackgroundURL ?? nativeSongAssets.artworkURL {
            NativeArtworkSurface(
                url: selectionBackgroundURL,
                fallbackGradient: LinearGradient(colors: [Color.black, Color.black], startPoint: .top, endPoint: .bottom),
                opacity: 0.3
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .ignoresSafeArea()
            .scaleEffect(1.08)
            .blur(radius: 10)
        }

        if let stageTexture = nativeSongAssets.stageTextureURLs.first {
            NativeArtworkSurface(
                url: stageTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.4
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .ignoresSafeArea()
            .scaleEffect(1.12)
            .blur(radius: 14)
            .blendMode(.screen)
        }

        if nativeSongAssets.stageTextureURLs.count > 1 {
            NativeArtworkSurface(
                url: nativeSongAssets.stageTextureURLs[1],
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.18
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(1.08)
            .offset(y: -180)
            .blendMode(.plusLighter)
        }

        if let chanceBackdropTextureURL {
            NativeArtworkSurface(
                url: chanceBackdropTextureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.16
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(0.92)
            .offset(x: -180, y: 36)
            .blendMode(.plusLighter)
        }

        if let chanceOrbitTextureURL {
            NativeArtworkSurface(
                url: chanceOrbitTextureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.12
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(0.88)
            .offset(x: 240, y: -48)
            .blendMode(.screen)
        }

        if let chanceChromeTextureURL {
            NativeArtworkSurface(
                url: chanceChromeTextureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.1
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(1.05)
            .offset(y: 210)
            .blendMode(.screen)
        }

        if let itemTexture = nativeSongAssets.itemTextureURL(index: 0) {
            NativeArtworkSurface(
                url: itemTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.1
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(0.78)
            .offset(x: 220, y: -24)
            .blur(radius: 6)
            .blendMode(.screen)
        }

        if let itemGlowTexture = nativeSongAssets.itemTextureURL(index: 1) {
            NativeArtworkSurface(
                url: itemGlowTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.08
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(0.64)
            .offset(x: 250, y: -48)
            .blendMode(.plusLighter)
        }

        if let songStampURL = nativeSongAssets.songStampURL {
            NativeArtworkSurface(
                url: songStampURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.14,
                contentMode: .fit
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(0.94)
            .offset(x: 320, y: -210)
            .blendMode(.screen)
        }

        if let titleTexture = nativeSongAssets.stageSceneTextureURL(index: 54) {
            NativeArtworkSurface(
                url: titleTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.12
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(1.04)
            .offset(y: -210)
            .blendMode(.screen)
        }

        if let ringTexture = nativeSongAssets.stageSceneTextureURL(index: 48) {
            NativeArtworkSurface(
                url: ringTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.12
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(0.86)
            .offset(x: -260, y: 90)
            .blendMode(.screen)
        }

        if let patternTexture = nativeSongAssets.stageSceneTextureURL(index: 52) {
            NativeArtworkSurface(
                url: patternTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.08
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .scaleEffect(1.05)
            .offset(y: 240)
            .blendMode(.plusLighter)
        }

        LinearGradient(
            colors: [
                Color.black.opacity(0.08),
                Color.black.opacity(0.38),
                Color.black.opacity(0.76),
            ],
            startPoint: .top,
            endPoint: .bottom
        )
        .ignoresSafeArea()
    }
}

private struct ArchiveLabContainer: View {
    let catalog: Catalog?
    let errorMessage: String?
    let onBack: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Button("Back to Menu") { onBack() }
                    .buttonStyle(DivaSecondaryButtonStyle(accent: .white))
                Spacer()
                Text("ARCHIVE LAB")
                    .font(.system(size: 22, weight: .black, design: .rounded))
                    .foregroundStyle(.white)
                Spacer()
            }
            .padding(20)
            if let catalog {
                ArchiveExplorerView(catalog: catalog)
            } else if let errorMessage {
                ContentUnavailableView("読み込み失敗", systemImage: "exclamationmark.triangle", description: Text(errorMessage))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                LoadingFallbackView(message: "catalog.json を読み込み中...")
            }
        }
    }
}

private struct NativeGameplayLaneSyncStripView: View {
    let assets: NativeSongRuntimeAssets
    let height: CGFloat
    let spacing: CGFloat

    init(assets: NativeSongRuntimeAssets, height: CGFloat = 28, spacing: CGFloat = 10) {
        self.assets = assets
        self.height = height
        self.spacing = spacing
    }

    private let spriteNames = [
        "BUTTON_SHIKAKU_SYNC",
        "BUTTON_SANKAKU_SYNC",
        "BUTTON_BATSU_SYNC",
        "BUTTON_MARU_SYNC",
    ]

    var body: some View {
        HStack(spacing: spacing) {
            ForEach(Array(spriteNames.enumerated()), id: \.offset) { index, name in
                if let spriteURL = assets.gameplayCommonSpriteURL(named: name) {
                    NativeArtworkSurface(
                        url: spriteURL,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: 0.98,
                        contentMode: .fit
                    )
                    .frame(width: height * 1.08, height: height)
                    .shadow(color: laneColor(index).opacity(0.32), radius: 10)
                } else {
                    Text(laneGlyph(index))
                        .font(.system(size: height * 0.48, weight: .black, design: .rounded))
                        .foregroundStyle(.white)
                        .frame(width: height, height: height)
                        .background(
                            Circle()
                                .fill(laneColor(index).opacity(0.34))
                        )
                        .overlay(
                            Circle()
                                .stroke(laneColor(index), lineWidth: 1)
                        )
                }
            }
        }
    }
}

private struct ProbeSpectrumView: View {
    let signature: PayloadVisualSignature
    let accent: Color
    let height: CGFloat

    var body: some View {
        GeometryReader { geometry in
            let values = signature.bars
            let count = max(values.count, 1)
            let width = geometry.size.width / CGFloat(count)

            ZStack(alignment: .bottomLeading) {
                RoundedRectangle(cornerRadius: 18)
                    .fill(Color.black.opacity(0.18))

                HStack(alignment: .bottom, spacing: 6) {
                    ForEach(Array(values.enumerated()), id: \.offset) { index, value in
                        RoundedRectangle(cornerRadius: 8)
                            .fill(
                                LinearGradient(
                                    colors: [
                                        accent.opacity(0.32),
                                        accent.opacity(0.94),
                                        Color.white.opacity(0.95),
                                    ],
                                    startPoint: .bottom,
                                    endPoint: .top
                                )
                            )
                            .frame(width: max(8, width - 6), height: max(14, height * value))
                    }
                }
                .padding(.horizontal, 14)
                .padding(.bottom, 12)

                VStack(alignment: .leading, spacing: 4) {
                    Text(signature.label)
                        .font(.system(size: 11, weight: .black, design: .rounded))
                        .foregroundStyle(.white.opacity(0.74))
                    Text(signature.headline)
                        .font(.system(size: 13, weight: .bold, design: .rounded))
                        .foregroundStyle(.white)
                }
                .padding(.horizontal, 14)
                .padding(.top, 12)
            }
        }
        .frame(height: height)
    }
}

private struct InputGuideBar: View {
    let items: [InputGuideItem]

    var body: some View {
        HStack(spacing: 12) {
            ForEach(items) { item in
                HStack(spacing: 8) {
                    Text(item.label)
                        .font(.system(size: 11, weight: .black, design: .monospaced))
                        .foregroundStyle(.white)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(
                            Capsule()
                                .fill(Color.white.opacity(0.16))
                        )
                    Text(item.detail)
                        .font(.system(size: 12, weight: .bold, design: .rounded))
                        .foregroundStyle(.white.opacity(0.84))
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
                .background(
                    Capsule()
                        .fill(Color.black.opacity(0.34))
                )
                .overlay(
                    Capsule()
                        .stroke(Color.white.opacity(0.12), lineWidth: 1)
                )
            }
            Spacer(minLength: 0)
        }
    }
}

private struct LoadingFallbackView: View {
    let message: String

    var body: some View {
        ProgressView(message)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .tint(.white)
    }
}

private struct DivaAtmosphere: View {
    let accent: Color
    let secondary: Color
    let tertiary: Color

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let t = timeline.date.timeIntervalSinceReferenceDate

            ZStack {
                LinearGradient(
                    colors: [
                        Color(red: 0.02, green: 0.04, blue: 0.11),
                        Color(red: 0.05, green: 0.06, blue: 0.14),
                        Color(red: 0.01, green: 0.01, blue: 0.03),
                    ],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
                .ignoresSafeArea()

                Circle()
                    .fill(accent.opacity(0.24))
                    .frame(width: 520, height: 520)
                    .blur(radius: 60)
                    .offset(x: cos(t * 0.22) * 240, y: sin(t * 0.18) * 130)

                Circle()
                    .fill(secondary.opacity(0.22))
                    .frame(width: 460, height: 460)
                    .blur(radius: 80)
                    .offset(x: sin(t * 0.28) * -260, y: cos(t * 0.24) * 180)

                Rectangle()
                    .fill(
                        LinearGradient(
                            colors: [tertiary.opacity(0.08), .clear, accent.opacity(0.06)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .rotationEffect(.degrees(-12))
                    .scaleEffect(1.4)
                    .blur(radius: 16)
            }
        }
    }
}

private struct DivaSlantedPanelShape: Shape {
    let slant: CGFloat

    func path(in rect: CGRect) -> Path {
        let resolvedSlant = min(max(6, slant), rect.width * 0.18)
        var path = Path()
        path.move(to: CGPoint(x: rect.minX + resolvedSlant, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX - resolvedSlant, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.minX, y: rect.maxY))
        path.closeSubpath()
        return path
    }
}

private struct DivaChromePanelBackground: View {
    let accent: Color
    let secondary: Color
    let overlayURL: URL?
    let slant: CGFloat

    var body: some View {
        ZStack {
            DivaSlantedPanelShape(slant: slant)
                .fill(
                    LinearGradient(
                        colors: [
                            Color.black.opacity(0.82),
                            accent.opacity(0.14),
                            Color.black.opacity(0.94),
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )

            if let overlayURL {
                NativeArtworkSurface(
                    url: overlayURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.1
                )
                .scaleEffect(1.08)
                .blendMode(.screen)
                .clipShape(DivaSlantedPanelShape(slant: slant))
            }

            LinearGradient(
                colors: [
                    Color.white.opacity(0.08),
                    Color.clear,
                    secondary.opacity(0.06),
                ],
                startPoint: .top,
                endPoint: .bottom
            )
            .clipShape(DivaSlantedPanelShape(slant: slant))
        }
        .overlay(
            DivaSlantedPanelShape(slant: slant)
                .stroke(
                    LinearGradient(
                        colors: [accent.opacity(0.96), secondary.opacity(0.42)],
                        startPoint: .leading,
                        endPoint: .trailing
                    ),
                    lineWidth: 1.2
                )
        )
        .shadow(color: accent.opacity(0.18), radius: 18, y: 8)
    }
}

private struct DivaChromePanel<Content: View>: View {
    let accent: Color
    let secondary: Color
    let overlayURL: URL?
    let slant: CGFloat
    let padding: EdgeInsets
    let content: Content

    init(
        accent: Color,
        secondary: Color,
        overlayURL: URL? = nil,
        slant: CGFloat = 18,
        padding: EdgeInsets = EdgeInsets(top: 16, leading: 18, bottom: 16, trailing: 18),
        @ViewBuilder content: () -> Content
    ) {
        self.accent = accent
        self.secondary = secondary
        self.overlayURL = overlayURL
        self.slant = slant
        self.padding = padding
        self.content = content()
    }

    var body: some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                DivaChromePanelBackground(
                    accent: accent,
                    secondary: secondary,
                    overlayURL: overlayURL,
                    slant: slant
                )
            )
    }
}

private struct DivaPrimaryButtonStyle: ButtonStyle {
    let accent: Color
    let selected: Bool

    init(accent: Color, selected: Bool = false) {
        self.accent = accent
        self.selected = selected
    }

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 18, weight: .black, design: .rounded))
            .foregroundStyle(.white)
            .padding(.horizontal, 24)
            .padding(.vertical, 14)
            .background(
                RoundedRectangle(cornerRadius: 18)
                    .fill(accent.opacity(configuration.isPressed || selected ? 0.78 : 0.92))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 18)
                    .stroke(Color.white.opacity(selected ? 0.82 : 0.18), lineWidth: selected ? 1.6 : 0.6)
            )
            .scaleEffect(selected ? 1.02 : 1.0)
            .shadow(color: selected ? accent.opacity(0.32) : .clear, radius: 18)
    }
}

private struct DivaSecondaryButtonStyle: ButtonStyle {
    let accent: Color
    let selected: Bool

    init(accent: Color, selected: Bool = false) {
        self.accent = accent
        self.selected = selected
    }

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 16, weight: .bold, design: .rounded))
            .foregroundStyle(.white)
            .padding(.horizontal, 22)
            .padding(.vertical, 12)
            .background(
                RoundedRectangle(cornerRadius: 16)
                    .fill(selected ? accent.opacity(0.22) : Color.black.opacity(configuration.isPressed ? 0.42 : 0.28))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 16)
                    .stroke(accent.opacity(0.92), lineWidth: selected ? 1.8 : 1)
            )
            .scaleEffect(selected ? 1.02 : 1.0)
            .shadow(color: selected ? accent.opacity(0.24) : .clear, radius: 14)
    }
}

private func laneGlyph(_ lane: Int) -> String {
    switch lane {
    case 0: return "□"
    case 1: return "△"
    case 2: return "×"
    default: return "○"
    }
}

private func laneDivaName(_ lane: Int) -> String {
    switch lane {
    case 0: return "SQUARE"
    case 1: return "TRIANGLE"
    case 2: return "CROSS"
    default: return "CIRCLE"
    }
}

private func laneColor(_ lane: Int) -> Color {
    switch lane {
    case 0: return Color(red: 1.0, green: 0.42, blue: 0.72)
    case 1: return Color(red: 0.46, green: 1.0, blue: 0.58)
    case 2: return Color(red: 0.28, green: 0.78, blue: 1.0)
    default: return Color(red: 1.0, green: 0.38, blue: 0.32)
    }
}

private func weekenderDifficultyLevel(for key: String) -> Int {
    switch key {
    case "easy":
        return 2
    case "normal":
        return 4
    case "hard":
        return 6
    case "extreme":
        return 8
    case "extreme_1":
        return 10
    default:
        return 5
    }
}

private func noteStyleAccent(_ style: ChartNoteStyle, lane: Int) -> Color {
    switch style {
    case .tap:
        return laneColor(lane)
    case .hold:
        return laneColor(lane).opacity(0.92)
    case .star:
        return Color(red: 1.0, green: 0.86, blue: 0.34)
    case .rush:
        return Color(red: 0.94, green: 0.94, blue: 1.0)
    }
}

private func notePendingFill(style: ChartNoteStyle, lane: Int) -> Color {
    switch style {
    case .tap:
        return laneColor(lane)
    case .hold:
        return laneColor(lane).opacity(0.76)
    case .star:
        return Color(red: 1.0, green: 0.78, blue: 0.24)
    case .rush:
        return Color(red: 0.76, green: 0.94, blue: 1.0)
    }
}

private func judgeColor(_ judge: JudgeKind) -> Color {
    switch judge {
    case .cool: return .mint
    case .fine: return .blue
    case .safe: return .orange
    case .sad: return .pink
    case .worst: return .red
    }
}

private func bootSliceCommand(for event: NSEvent) -> BootSliceCommand? {
    switch Int(event.keyCode) {
    case 123:
        return .left
    case 124:
        return .right
    case 125:
        return .down
    case 126:
        return .up
    case 36, 49:
        return .confirm
    case 53:
        return .cancel
    default:
        switch event.charactersIgnoringModifiers?.lowercased() {
        case "z", "x":
            return .confirm
        case "q":
            return .cancel
        default:
            return nil
        }
    }
}

private extension Double {
    func clamped(to range: ClosedRange<Double>) -> Double {
        min(max(self, range.lowerBound), range.upperBound)
    }
}

private extension MainMenuSelection {
    func next() -> MainMenuSelection {
        MainMenuSelection(rawValue: (rawValue + 1) % MainMenuSelection.allCases.count) ?? self
    }

    func previous() -> MainMenuSelection {
        MainMenuSelection(rawValue: (rawValue - 1 + MainMenuSelection.allCases.count) % MainMenuSelection.allCases.count) ?? self
    }
}

private extension SongSelectActionSelection {
    func next() -> SongSelectActionSelection {
        SongSelectActionSelection(rawValue: (rawValue + 1) % SongSelectActionSelection.allCases.count) ?? self
    }

    func previous() -> SongSelectActionSelection {
        SongSelectActionSelection(rawValue: (rawValue - 1 + SongSelectActionSelection.allCases.count) % SongSelectActionSelection.allCases.count) ?? self
    }
}

private extension ResultActionSelection {
    func next() -> ResultActionSelection {
        ResultActionSelection(rawValue: (rawValue + 1) % ResultActionSelection.allCases.count) ?? self
    }

    func previous() -> ResultActionSelection {
        ResultActionSelection(rawValue: (rawValue - 1 + ResultActionSelection.allCases.count) % ResultActionSelection.allCases.count) ?? self
    }
}
