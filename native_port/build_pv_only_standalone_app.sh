#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT_DIR="$ROOT_DIR/native_port"
OUTPUT_DIR="$ROOT_DIR/native_dist"
APP_NAME="Project DIVA Native Prototype PV Only"
OUTPUT_APP="${1:-$OUTPUT_DIR/$APP_NAME.app}"
DEFAULT_SONG_ID="${2:-626}"
DEFAULT_DIFFICULTY="${3:-extreme}"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

BASE_APP="$TMP_DIR/base.app"
TMP_SOURCES="$TMP_DIR/Sources"
TMP_PROJECT_FILE="$TMP_SOURCES/ProjectDivaNativePrototypeApp.swift"
TMP_BOOT_FILE="$TMP_SOURCES/DivaBootSliceView.swift"
TMP_RIG_FILE="$TMP_SOURCES/NativePerformerRigView.swift"
TMP_ACTUAL_MESH_FILE="$TMP_SOURCES/NativePerformerActualMeshSupport.swift"

mkdir -p "$TMP_SOURCES" "$OUTPUT_DIR"

"$PROJECT_DIR/build_native_prototype.sh" "$BASE_APP" >/dev/null
/usr/bin/rsync -a --delete "$BASE_APP/" "$OUTPUT_APP/"

python3 - "$PROJECT_DIR/Sources/ProjectDivaNativePrototypeApp.swift" "$TMP_PROJECT_FILE" "$DEFAULT_SONG_ID" "$DEFAULT_DIFFICULTY" <<'PY'
from pathlib import Path
import sys

source_path = Path(sys.argv[1])
output_path = Path(sys.argv[2])
default_song_id = sys.argv[3]
default_difficulty = sys.argv[4]

source = source_path.read_text(encoding="utf-8")
marker = "@main\nstruct ProjectDivaNativePrototypeApp: App {"
start = source.find(marker)
if start == -1:
    raise SystemExit("Failed to find original @main app block")

brace_depth = 0
end = None
for index in range(start, len(source)):
    char = source[index]
    if char == "{":
        brace_depth += 1
    elif char == "}":
        brace_depth -= 1
        if brace_depth == 0:
            end = index + 1
            break

if end is None:
    raise SystemExit("Failed to parse original @main app block")

replacement = f'''

struct PVOnlyStandaloneLaunchConfig {{
    let songID: String
    let difficultyKey: String
    let autoStopAtResult: Bool

    static func fromArguments(_ arguments: [String]) -> PVOnlyStandaloneLaunchConfig {{
        func value(after flag: String) -> String? {{
            guard let index = arguments.firstIndex(of: flag), arguments.indices.contains(index + 1) else {{
                return nil
            }}
            return arguments[index + 1]
        }}

        return PVOnlyStandaloneLaunchConfig(
            songID: value(after: "--song") ?? "{default_song_id}",
            difficultyKey: value(after: "--difficulty")?.lowercased() ?? "{default_difficulty}",
            autoStopAtResult: arguments.contains("--auto-stop-at-result")
        )
    }}
}}

@main
struct ProjectDivaPVOnlyStandaloneApp: App {{
    @StateObject private var store: CatalogStore
    @StateObject private var saveStore: SaveStore
    @StateObject private var runtime: GameRuntime
    private let launchConfig: PVOnlyStandaloneLaunchConfig

    init() {{
        let launchConfig = PVOnlyStandaloneLaunchConfig.fromArguments(ProcessInfo.processInfo.arguments)
        let saveStore = SaveStore()
        self.launchConfig = launchConfig
        _store = StateObject(wrappedValue: CatalogStore())
        _saveStore = StateObject(wrappedValue: saveStore)
        _runtime = StateObject(wrappedValue: GameRuntime(saveStore: saveStore))
    }}

    var body: some Scene {{
        WindowGroup("Project DIVA PV Only") {{
            PVOnlyStandaloneRootView(
                catalog: store.catalog,
                errorMessage: store.errorMessage,
                launchConfig: launchConfig
            )
            .environmentObject(store)
            .environmentObject(saveStore)
            .environmentObject(runtime)
            .frame(minWidth: 1280, minHeight: 760)
        }}
        .windowResizability(.contentSize)
    }}
}}
'''

output_path.write_text(source[:start] + replacement + source[end:], encoding="utf-8")
PY

python3 - "$PROJECT_DIR/Sources/DivaBootSliceView.swift" "$TMP_BOOT_FILE" <<'PY'
from pathlib import Path
import sys

source_path = Path(sys.argv[1])
output_path = Path(sys.argv[2])
source = source_path.read_text(encoding="utf-8")

appendix = r'''

struct PVOnlyStandaloneRootView: View {
    let catalog: Catalog?
    let errorMessage: String?
    let launchConfig: PVOnlyStandaloneLaunchConfig

    @EnvironmentObject private var runtime: GameRuntime
    @State private var selectedDifficulty: ChartDifficultySummary?
    @State private var launchError: String?
    @State private var didStartPlayback = false
    @State private var autoStopTask: Task<Void, Never>?

    private let profile = DivaSongProfile.weekenderGirl

    private var song: SongSummary? {
        catalog?.songs.first(where: { $0.songID == launchConfig.songID })
    }

    var body: some View {
        ZStack {
            DivaAtmosphere(accent: profile.accent, secondary: profile.secondary, tertiary: profile.tertiary)

            if let song {
                PVOnlyStandaloneSceneView(
                    profile: profile,
                    song: song,
                    chartProbe: selectedDifficulty?.payloadProbe
                )
            } else {
                loadingCard(
                    title: "PV \(launchConfig.songID) を解決中",
                    detail: errorMessage ?? "catalog の読み込み完了を待っています。"
                )
            }

            if let message = overlayMessage {
                VStack {
                    Spacer()
                    loadingCard(title: "PV Only", detail: message)
                        .padding(.bottom, 28)
                }
            }
        }
        .task(id: "\(launchConfig.songID)-\(launchConfig.difficultyKey)-\(catalog?.songs.count ?? 0)") {
            await startPlaybackIfNeeded()
        }
        .onChange(of: runtime.playbackState) { _, newValue in
            guard launchConfig.autoStopAtResult, newValue == .finished else {
                return
            }
            autoStopTask?.cancel()
            autoStopTask = Task { @MainActor in
                try? await Task.sleep(for: .seconds(0.8))
                if runtime.playbackState == .finished {
                    divaMonitorLog("pvOnlyStandalone autoStop: finished, terminating")
                    NSApplication.shared.terminate(nil)
                }
            }
        }
        .onDisappear {
            autoStopTask?.cancel()
        }
    }

    private var overlayMessage: String? {
        if let errorMessage {
            return errorMessage
        }
        if let launchError {
            return launchError
        }
        if didStartPlayback {
            return nil
        }
        if song == nil {
            return "PV \(launchConfig.songID) の曲情報を待っています。"
        }
        return "PV \(launchConfig.songID) / \(selectedDifficulty?.label ?? "Extreme") を起動しています。"
    }

    @MainActor
    private func startPlaybackIfNeeded() async {
        guard errorMessage == nil else {
            launchError = errorMessage
            return
        }
        guard !didStartPlayback else {
            return
        }
        guard let song else {
            if catalog != nil {
                launchError = "PV \(launchConfig.songID) が catalog に見つかりません。"
            }
            return
        }

        let difficulty = resolveDifficulty(for: song)
        selectedDifficulty = difficulty
        divaMonitorLog("pvOnlyStandalone start requested: song=\(song.songID) difficulty=\(difficulty?.key ?? "nil")")

        runtime.stop()
        runtime.selectDifficulty(difficulty, for: song)
        runtime.loadSong(song)

        guard runtime.canStartPlayback(song: song, difficulty: difficulty) else {
            launchError = "PV \(song.songID) の再生準備に失敗しました。"
            divaMonitorLog("pvOnlyStandalone start blocked: canStartPlayback=false")
            return
        }

        launchError = nil
        didStartPlayback = true
        runtime.preparePlay()
        runtime.start()
        divaMonitorLog("pvOnlyStandalone start complete: song=\(song.songID)")
    }

    private func restartPlayback() {
        autoStopTask?.cancel()
        didStartPlayback = false
        launchError = nil
        Task { @MainActor in
            await startPlaybackIfNeeded()
        }
    }

    private func resolveDifficulty(for song: SongSummary) -> ChartDifficultySummary? {
        guard !song.difficulties.isEmpty else {
            return nil
        }
        if let match = song.difficulties.first(where: { $0.key == launchConfig.difficultyKey }) {
            return match
        }
        if let extreme = song.difficulties.first(where: { $0.key == "extreme" }) {
            return extreme
        }
        return song.difficulties.first
    }

    private func loadingCard(title: String, detail: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title)
                .font(.system(size: 24, weight: .black, design: .rounded))
                .foregroundStyle(.white)
            Text(detail)
                .font(.system(size: 13, weight: .medium, design: .rounded))
                .foregroundStyle(.white.opacity(0.82))
        }
        .padding(.horizontal, 22)
        .padding(.vertical, 18)
        .background(
            RoundedRectangle(cornerRadius: 24)
                .fill(Color.black.opacity(0.34))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 24)
                .stroke(profile.secondary.opacity(0.72), lineWidth: 1)
        )
    }
}

private struct PVOnlyStandaloneSceneView: View {
    let profile: DivaSongProfile
    let song: SongSummary
    let chartProbe: AssetProbe?

    @EnvironmentObject private var runtime: GameRuntime
    @StateObject private var cameraRigLoader: NativeStageCameraRigLoader

    private let nativeSongAssets: NativeSongRuntimeAssets
    private let performerMotionManifest: NativePerformerMotionManifest?
    private let performerCostumeProfile: NativePerformerCostumeProfile?
    private let performerBoneProfile: NativePerformerBoneProfile?
    private let performerMeshProfile: NativePerformerMeshProfile?
    private let performerMaterialPack: NativePerformerMaterialPack
    private let stageSceneCatalog: NativeStageSceneCatalog?
    private let stageLightingCatalog: NativeStageLightingCatalog?
    private let pvEffectPrograms: [NativePVEffectProgram]

    init(profile: DivaSongProfile, song: SongSummary, chartProbe: AssetProbe?) {
        self.profile = profile
        self.song = song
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
    }

    private var elapsed: TimeInterval {
        runtime.loadedSong?.songID == song.songID ? runtime.elapsed : 0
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
                    return NativePVEffectRenderLayer(
                        objectState: objectState,
                        textureURL: textureURL,
                        weight: programWeight
                    )
                }
            }
    }

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                Rectangle()
                    .fill(Color.black)

                stageBackdrop(in: geometry)
            }
            .ignoresSafeArea()
        }
    }

    @ViewBuilder
    private func stageBackdrop(in geometry: GeometryProxy) -> some View {
        let camera = cameraState.sample
        let sceneEffect = stageSceneSample?.effect ?? .neutral
        let lighting = stageLightingSample
        let panX = CGFloat(camera.panX)
        let panY = CGFloat(camera.panY)
        let focusX = CGFloat(camera.focusX)
        let flare = CGFloat(camera.flare)
        let zoom = CGFloat(camera.zoom)
        let cutPulse = CGFloat(sin(cameraState.cutProgress * .pi))
        let lightingCenter = UnitPoint(
            x: (0.5 + lighting.keyDirectionX * 0.18).clamped(to: 0.1...0.9),
            y: (0.3 - lighting.keyDirectionY * 0.16).clamped(to: 0.08...0.82)
        )

        LinearGradient(
            colors: [
                lighting.ambientColor.swiftUIColor.opacity(0.12 + lighting.exposure * 0.06),
                lighting.fogColor.swiftUIColor.opacity(0.08 + lighting.fogDensity * 0.18),
                lighting.shadowColor.swiftUIColor.opacity(0.24 + lighting.contrast * 0.1),
            ],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
        .frame(width: geometry.size.width, height: geometry.size.height)
        .blendMode(.screen)

        RadialGradient(
            colors: [
                lighting.rimColor.swiftUIColor.opacity(0.14 + lighting.flare * 0.24 + lighting.bloom * 0.12),
                lighting.keyColor.swiftUIColor.opacity(0.08 + lighting.bloom * 0.12),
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
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: (nativeSongAssets.selectionBackgroundURL != nil ? 0.28 : 0.36) * lighting.contrast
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
                opacity: 0.4 + lighting.exposure * 0.08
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
                opacity: 0.16 + Double(camera.flare) * 0.1 + lighting.bloom * 0.08
            )
            .frame(width: geometry.size.width * 1.04, height: geometry.size.height * 0.26)
            .scaleEffect(1.06 + flare * 0.08)
            .offset(x: focusX * 36, y: -geometry.size.height * 0.28 + panY * 20)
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
                opacity: 0.1 + lighting.fogDensity * 0.14
            )
            .frame(width: geometry.size.width * 1.08, height: geometry.size.height * 0.22)
            .rotationEffect(.degrees(-7 + camera.focusX * 3.5))
            .offset(x: panX * -60, y: geometry.size.height * 0.3)
            .colorMultiply(lighting.fillColor.swiftUIColor)
            .blendMode(.screen)
        }

        if let itemTexture = nativeSongAssets.itemTextureURL(index: 0) {
            NativeArtworkSurface(
                url: itemTexture,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.06 + sceneEffect.bush * 0.08 + lighting.bloom * 0.06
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
                opacity: 0.05 + sceneEffect.cloud * 0.08 + lighting.flare * 0.08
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

        if let stageSceneSample, !stageSceneSample.layers.isEmpty {
            stageSceneOverlay(stageSceneSample, in: geometry)
        } else {
            fallbackStageScene(in: geometry)
        }

        performerOverlay(in: geometry)
        pvEffectOverlay(in: geometry)

        LinearGradient(
            colors: [
                Color.black.opacity(0.08),
                Color.clear,
                Color.black.opacity(0.3 + lighting.fogDensity * 0.16),
            ],
            startPoint: .top,
            endPoint: .bottom
        )
        .blendMode(.multiply)
    }

    @ViewBuilder
    private func fallbackStageScene(in geometry: GeometryProxy) -> some View {
        let fallbackTextures = Array(nativeSongAssets.stageTextureURLs.prefix(3))
        ForEach(Array(fallbackTextures.enumerated()), id: \.offset) { index, textureURL in
            NativeArtworkSurface(
                url: textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: index == 0 ? 0.24 : 0.08
            )
            .frame(width: geometry.size.width * (index == 0 ? 1.08 : 0.82), height: geometry.size.height * (index == 0 ? 1.04 : 0.28))
            .rotationEffect(.degrees(index == 0 ? 0 : (index == 1 ? -4 : 5)))
            .position(
                x: geometry.size.width * 0.5,
                y: geometry.size.height * (index == 0 ? 0.5 : (index == 1 ? 0.22 : 0.8))
            )
            .blendMode(index == 0 ? .normal : .screen)
        }
    }

    @ViewBuilder
    private func stageSceneOverlay(_ sample: NativeStageSceneSample, in geometry: GeometryProxy) -> some View {
        ForEach(sample.layers) { layer in
            stageSceneLayer(layer, in: geometry, effect: sample.effect)
        }
    }

    @ViewBuilder
    private func stageSceneLayer(
        _ layer: NativeStageSceneLayerState,
        in geometry: GeometryProxy,
        effect: NativeStageEffectSample
    ) -> some View {
        let camera = cameraState.sample
        let lighting = stageLightingSample
        let overlayOpacity = max(0.04, layer.weight)

        switch layer.textureIndex {
        case 54:
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.08 + overlayOpacity * (0.14 + effect.chou * 0.12)
            )
            .frame(width: geometry.size.width * 0.9, height: geometry.size.height * 0.2)
            .rotationEffect(.degrees(-4 + Double(camera.focusX) * 3.6))
            .position(
                x: geometry.size.width * 0.54 + CGFloat(camera.panX) * 64,
                y: geometry.size.height * 0.18 + CGFloat(camera.panY) * 18
            )
            .blendMode(.screen)

        case 48:
            NativeArtworkSurface(
                url: layer.textureURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.06 + overlayOpacity * (0.22 + effect.cloud * 0.16)
            )
            .frame(width: min(geometry.size.width, geometry.size.height) * 0.58, height: min(geometry.size.width, geometry.size.height) * 0.58)
            .rotationEffect(.degrees(runtime.completionRatio * 22 + Double(camera.focusX) * 6))
            .position(
                x: geometry.size.width * 0.5 + CGFloat(camera.focusX) * 46,
                y: geometry.size.height * 0.52 + CGFloat(camera.panY) * 26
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
                .rotationEffect(.degrees(upper ? -7 + Double(camera.focusX) * 2.5 : 6 - Double(camera.focusX) * 2.0))
                .position(
                    x: geometry.size.width * 0.5 + CGFloat(upper ? 1 : -1) * CGFloat(camera.panX) * 58,
                    y: geometry.size.height * (upper ? 0.26 : 0.78) + CGFloat(upper ? -1 : 1) * CGFloat(camera.panY) * 18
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
            .rotationEffect(.degrees(-3 + Double(camera.panX) * 6))
            .position(
                x: geometry.size.width * 0.52 + CGFloat(camera.focusX) * 48,
                y: geometry.size.height * 0.84 + CGFloat(camera.panY) * 14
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
                x: geometry.size.width * 0.54 + CGFloat(camera.focusX) * 44,
                y: geometry.size.height * 0.5 + CGFloat(camera.focusY) * -18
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
                x: geometry.size.width * 0.5 + CGFloat(camera.panX) * (layer.textureIndex == 30 ? -52 : 38),
                y: geometry.size.height * (layer.textureIndex == 30 ? 0.7 : 0.34) + CGFloat(camera.panY) * 18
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
                x: geometry.size.width * 0.5 + CGFloat(camera.panX) * 24,
                y: geometry.size.height * 0.22 + CGFloat(camera.panY) * 14
            )
            .blendMode(.screen)
        }

        if layer.textureIndex == 48 {
            RadialGradient(
                colors: [
                    lighting.rimColor.swiftUIColor.opacity(0.16 + overlayOpacity * 0.08),
                    lighting.keyColor.swiftUIColor.opacity(0.08 + overlayOpacity * 0.06),
                    Color.clear,
                ],
                center: .center,
                startRadius: 18,
                endRadius: geometry.size.width * 0.3
            )
            .frame(width: geometry.size.width, height: geometry.size.height)
            .blendMode(.plusLighter)
        }
    }

    @ViewBuilder
    private func performerOverlay(in geometry: GeometryProxy) -> some View {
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
    private func pvEffectOverlay(in geometry: GeometryProxy) -> some View {
        if !activePVEffectLayers.isEmpty {
            ForEach(activePVEffectLayers) { layer in
                pvEffectLayer(layer, in: geometry)
            }
        }
    }

    @ViewBuilder
    private func pvEffectLayer(_ layer: NativePVEffectRenderLayer, in geometry: GeometryProxy) -> some View {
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
}
'''

output_path.write_text(source + appendix, encoding="utf-8")
PY

python3 - "$PROJECT_DIR/Sources/NativePerformerActualMeshSupport.swift" "$TMP_ACTUAL_MESH_FILE" <<'PY'
from pathlib import Path
import sys

source_path = Path(sys.argv[1])
output_path = Path(sys.argv[2])
source = source_path.read_text(encoding="utf-8")

source = source.replace(
    """struct NativePerformerActualMeshBand: Identifiable, Hashable {\n    let meshName: String\n    let ordinal: Int\n    let uvBounds: CGRect\n    let normalizedHull: [CGPoint]\n    let centerXNormalized: Double\n    let centerYNormalized: Double\n    let widthNormalized: Double\n    let heightNormalized: Double\n    let depthNormalized: Double\n    let horizontalBias: Double\n    let verticalProgress: Double\n\n    var id: String {\n        \"\\(meshName)-band-\\(ordinal)\"\n    }\n}\n\nstruct NativePerformerActualMeshGeometry: Identifiable, Hashable {\n""",
    """struct NativePerformerActualMeshBand: Identifiable, Hashable {\n    let meshName: String\n    let ordinal: Int\n    let uvBounds: CGRect\n    let normalizedHull: [CGPoint]\n    let centerXNormalized: Double\n    let centerYNormalized: Double\n    let widthNormalized: Double\n    let heightNormalized: Double\n    let depthNormalized: Double\n    let horizontalBias: Double\n    let verticalProgress: Double\n\n    var id: String {\n        \"\\(meshName)-band-\\(ordinal)\"\n    }\n}\n\nstruct NativePerformerActualMeshTriangle: Hashable {\n    let destinationPoints: [CGPoint]\n    let texturePoints: [CGPoint]\n}\n\nstruct NativePerformerActualMeshGeometry: Identifiable, Hashable {\n""",
    1,
)

source = source.replace(
    """    let uvBounds: CGRect\n    let normalizedHull: [CGPoint]\n    let deformationBands: [NativePerformerActualMeshBand]\n    let centerXNormalized: Double\n""",
    """    let uvBounds: CGRect\n    let normalizedHull: [CGPoint]\n    let deformationBands: [NativePerformerActualMeshBand]\n    let triangles: [NativePerformerActualMeshTriangle]\n    let centerXNormalized: Double\n""",
    1,
)

source = source.replace(
    """            let uvBounds: CGRect\n            let normalizedHull: [CGPoint]\n            let deformationBands: [NativePerformerActualMeshBand]\n""",
    """            let uvBounds: CGRect\n            let normalizedHull: [CGPoint]\n            let deformationBands: [NativePerformerActualMeshBand]\n            let triangles: [NativePerformerActualMeshTriangle]\n""",
    1,
)

source = source.replace(
    """                var usedVertexIndices = Set<Int>()\n                var triangleCount = 0\n                var dominantMaterialIndex = 0\n                var dominantTriangleCount = -1\n""",
    """                var usedVertexIndices = Set<Int>()\n                var meshTriangles: [[Int]] = []\n                var triangleCount = 0\n                var dominantMaterialIndex = 0\n                var dominantTriangleCount = -1\n                let clampedUVs = uvs.map { uv in\n                    CGPoint(\n                        x: max(0.0, min(1.0, uv.x)),\n                        y: max(0.0, min(1.0, uv.y))\n                    )\n                }\n""",
    1,
)

source = source.replace(
    """                    for index in triangles where index >= 0 && index < vertexCount {\n                        usedVertexIndices.insert(index)\n                    }\n                    triangleCount += triangles.count / 3\n""",
    """                    for index in triangles where index >= 0 && index < vertexCount {\n                        usedVertexIndices.insert(index)\n                    }\n                    for triangleStart in stride(from: 0, to: triangles.count - 2, by: 3) {\n                        let a = triangles[triangleStart]\n                        let b = triangles[triangleStart + 1]\n                        let c = triangles[triangleStart + 2]\n                        guard a >= 0, b >= 0, c >= 0,\n                              a < vertexCount, b < vertexCount, c < vertexCount else {\n                            continue\n                        }\n                        meshTriangles.append([a, b, c])\n                    }\n                    triangleCount += triangles.count / 3\n""",
    1,
)

source = source.replace(
    """                let role = actualMeshRole(forMeshName: name)\n                let usedVertexList = usedVertexIndices.sorted()\n                let deformationBands = makeActualMeshBands(\n""",
    """                let role = actualMeshRole(forMeshName: name)\n                let usedVertexList = usedVertexIndices.sorted()\n                let deformationBands = makeActualMeshBands(\n""",
    1,
)

source = source.replace(
    """                let deformationBands = makeActualMeshBands(\n                    meshName: name,\n                    role: role,\n                    usedVertexIndices: usedVertexList,\n                    positions: positions,\n                    uvs: uvs,\n                    minX: minX,\n                    maxX: maxX,\n                    minY: minY,\n                    maxY: maxY,\n                    minZ: minZ,\n                    maxZ: maxZ,\n                    minU: minU,\n                    maxU: maxU,\n                    minV: minV,\n                    maxV: maxV\n                )\n\n                rawMeshes.append(\n""",
    """                let deformationBands = makeActualMeshBands(\n                    meshName: name,\n                    role: role,\n                    usedVertexIndices: usedVertexList,\n                    positions: positions,\n                    uvs: uvs,\n                    minX: minX,\n                    maxX: maxX,\n                    minY: minY,\n                    maxY: maxY,\n                    minZ: minZ,\n                    maxZ: maxZ,\n                    minU: minU,\n                    maxU: maxU,\n                    minV: minV,\n                    maxV: maxV\n                )\n                let positionWidth = max(0.0001, maxX - minX)\n                let positionHeight = max(0.0001, maxY - minY)\n                let normalizedTriangles = meshTriangles.compactMap { triangle -> NativePerformerActualMeshTriangle? in\n                    guard triangle.count == 3 else {\n                        return nil\n                    }\n                    let destinationPoints = triangle.map { index in\n                        let position = positions[index]\n                        return CGPoint(\n                            x: max(0, min(1, (position.x - minX) / positionWidth)),\n                            y: max(0, min(1, 1.0 - (position.y - minY) / positionHeight))\n                        )\n                    }\n                    let texturePoints = triangle.map { index in\n                        let uv = uvs[index]\n                        return CGPoint(\n                            x: max(0, min(1, uv.x)),\n                            y: max(0, min(1, uv.y))\n                        )\n                    }\n                    return NativePerformerActualMeshTriangle(\n                        destinationPoints: destinationPoints,\n                        texturePoints: texturePoints\n                    )\n                }\n\n                rawMeshes.append(\n""",
    1,
)

source = source.replace(
    """                        uvBounds: CGRect(x: minU, y: minV, width: uvWidth, height: uvHeight),\n                        normalizedHull: normalizedHull.count >= 3 ? normalizedHull : [\n""",
    """                        uvBounds: CGRect(x: minU, y: minV, width: uvWidth, height: uvHeight),\n                        normalizedHull: normalizedHull.count >= 3 ? normalizedHull : [\n""",
    1,
)

source = source.replace(
    """                    let uv = uvs[index]""",
    """                    let uv = clampedUVs[index]""",
    1,
)


source = source.replace(
    """                    let texturePoints = triangle.map { index in\n                        let uv = clampedUVs[index]\n                        return CGPoint(\n                            x: uv.x,\n                            y: uv.y\n                        )\n                    }""",
    """                    let texturePoints = triangle.map { index in\n                        let uv = clampedUVs[index]\n                        return CGPoint(\n                            x: uv.x,\n                            y: uv.y\n                        )\n                    }""",
    1,
)

source = source.replace(
    """                    uvs: uvs,\n                    minX: minX,\n""",
    """                    uvs: clampedUVs,\n                    minX: minX,\n""",
    1,
)

band_block_snippets = [
    """            let bandMinU = Double(bandSamples.map(\\.uv.x).min() ?? CGFloat(minU))\n            let bandMaxU = Double(bandSamples.map(\\.uv.x).max() ?? CGFloat(maxU))\n            let bandMinV = Double(bandSamples.map(\\.uv.y).min() ?? CGFloat(minV + fullHeight * lower))\n            let bandMaxV = Double(bandSamples.map(\\.uv.y).max() ?? CGFloat(minV + fullHeight * upper))\n            let bandWidth = max(0.02, bandMaxU - bandMinU)\n            let bandHeight = max(0.03, bandMaxV - bandMinV)\n            let hull = simplifiedHull(points: bandSamples.map(\\.uv))\n""",
    """            let bandMinU = Double(bandSamples.map(\\\\.uv.x).min() ?? CGFloat(minU))\n            let bandMaxU = Double(bandSamples.map(\\\\.uv.x).max() ?? CGFloat(maxU))\n            let bandMinV = Double(bandSamples.map(\\\\.uv.y).min() ?? CGFloat(minV + fullHeight * lower))\n            let bandMaxV = Double(bandSamples.map(\\\\.uv.y).max() ?? CGFloat(minV + fullHeight * upper))\n            let bandWidth = max(0.02, bandMaxU - bandMinU)\n            let bandHeight = max(0.03, bandMaxV - bandMinV)\n            let hull = simplifiedHull(points: bandSamples.map(\\\\.uv))\n""",
]

for old_band_stats in band_block_snippets:
    source = source.replace(old_band_stats, """            let bandUVXs = bandSamples.map { $0.uv.x }\n            let bandUVYs = bandSamples.map { $0.uv.y }\n            let bandUVPoints = bandSamples.map { $0.uv }\n\n            let bandMinU = Double(bandUVXs.min() ?? CGFloat(minU))\n            let bandMaxU = Double(bandUVXs.max() ?? CGFloat(maxU))\n            let bandMinV = Double(bandUVYs.min() ?? CGFloat(minV + fullHeight * lower))\n            let bandMaxV = Double(bandUVYs.max() ?? CGFloat(minV + fullHeight * upper))\n            let bandWidth = max(0.02, bandMaxU - bandMinU)\n            let bandHeight = max(0.03, bandMaxV - bandMinV)\n            let hull = simplifiedHull(points: bandUVPoints)\n""", 1)

source = source.replace(
    """                        deformationBands: deformationBands\n                    )\n""",
    """                        deformationBands: deformationBands,\n                        triangles: normalizedTriangles\n                    )\n""",
    1,
)

source = source.replace(
    """                uvBounds: mesh.uvBounds,\n                normalizedHull: mesh.normalizedHull,\n                deformationBands: mesh.deformationBands,\n                centerXNormalized: (centerX - globalCenterX) / globalWidth,\n""",
    """                uvBounds: mesh.uvBounds,\n                normalizedHull: mesh.normalizedHull,\n                deformationBands: mesh.deformationBands,\n                triangles: mesh.triangles,\n                centerXNormalized: (centerX - globalCenterX) / globalWidth,\n""",
    1,
)

source = source.replace(
    """    private static func actualMeshRole(forMeshName name: String) -> NativePerformerActualMeshRole {\n        let lower = name.lowercased()\n        if lower.contains(\"sakura\") || lower.contains(\"green_\") {\n            return .ornament\n        }\n        if lower.contains(\"flash\") || lower.contains(\"light\") || lower.contains(\"alpha\") {\n            return .effect\n        }\n        if lower.contains(\"belt\") {\n            return .belt\n        }\n        if lower.contains(\"tie\") {\n            return .tie\n        }\n        if lower.contains(\"skirt\") {\n            return .skirt\n        }\n        if lower.contains(\"sleeve\") || lower.contains(\"arm_\") {\n            return .sleeve\n        }\n        if lower.contains(\"tights\") || lower.contains(\"shorts\") || lower.contains(\"leg\") {\n            return .legs\n        }\n        if lower.contains(\"outer\") {\n            return .outer\n        }\n        if lower.contains(\"body\") {\n            return .body\n        }\n        return .underlay\n    }\n""",
    """    private static func actualMeshRole(forMeshName name: String) -> NativePerformerActualMeshRole {\n        let lower = name.lowercased()\n        let tokens = Set(\n            lower\n                .split { !$0.isLetter && !$0.isNumber }\n                .map(String.init)\n                .filter { !$0.isEmpty }\n        )\n\n        func isToken(_ token: String) -> Bool {\n            return tokens.contains(token)\n                || tokens.contains(where: { candidate in\n                    candidate == token\n                        || candidate.hasPrefix(\"\\(token)_\")\n                        || candidate.hasSuffix(\"_\\(token)\")\n                        || candidate.contains(\"_\\(token)_\")\n                })\n        }\n\n        func isAny(_ values: [String]) -> Bool {\n            return values.contains(where: isToken)\n        }\n\n        if isAny([\"sakura\", \"flower\", \"leaf\", \"petal\", \"ribbon\", \"tail\", \"flash\", \"light\", \"alpha\", \"spark\", \"glow\", \"flare\", \"particle\"]) {\n            return .ornament\n        }\n        if isAny([\"belt\", \"waist\", \"knot\"]) {\n            return .belt\n        }\n        if isAny([\"tie\", \"bow\", \"necktie\"]) {\n            return .tie\n        }\n        if isAny([\"skirt\", \"dress\", \"bottom\", \"shorts\"]) {\n            return .skirt\n        }\n        if isAny([\"sleeve\", \"arm\", \"upper\", \"lower\", \"forearm\", \"bicep\"]) {\n            return .sleeve\n        }\n        if isAny([\"tights\", \"leg\", \"thigh\", \"stocking\", \"pant\"]) {\n            return .legs\n        }\n        if isAny([\"outer\", \"cover\", \"overlay\"]) {\n            return .outer\n        }\n        if isAny([\"body\", \"torso\", \"trunk\", \"chest\", \"waist\", \"front\", \"back\"]) {\n            return .body\n        }\n        return .underlay\n    }\n""",
    1,
)

output_path.write_text(source, encoding="utf-8")
PY

python3 - "$PROJECT_DIR/Sources/NativePerformerRigView.swift" "$TMP_RIG_FILE" <<'PY'
from pathlib import Path
import sys

source_path = Path(sys.argv[1])
output_path = Path(sys.argv[2])
source = source_path.read_text(encoding="utf-8")

source = source.replace("import SwiftUI\n", "import AppKit\nimport Foundation\nimport SwiftUI\n", 1)

source = source.replace(
    """        if let url {\n            if mesh.deformationBands.isEmpty {\n""",
    """        if let url {\n            if !mesh.triangles.isEmpty {\n                NativeTriangleMeshSurface(\n                    url: url,\n                    triangles: mesh.triangles,\n                    opacity: opacity\n                )\n                .frame(width: size.width, height: size.height)\n                .rotationEffect(.degrees(rotation))\n                .position(position)\n                .colorMultiply(colorMultiply)\n                .blendMode(blendMode)\n            } else if mesh.deformationBands.isEmpty {\n""",
    1,
)

source = source.replace(
    """    @ViewBuilder\n    private func actualMeshPlaybackFragments(anchor: CGPoint, rimColor: Color, shadowColor: Color) -> some View {\n        if let meshProfile, meshProfile.hasRenderableActualMeshPlayback {\n            ForEach(meshProfile.renderPlaybackMeshes) { mesh in\n""",
    """    @ViewBuilder\n    private func actualMeshPlaybackFragments(anchor: CGPoint, rimColor: Color, shadowColor: Color) -> some View {\n        if let meshProfile, meshProfile.hasRenderableActualMeshPlayback || !meshProfile.actualMeshes.isEmpty {\n            let playbackMeshes = (meshProfile.renderPlaybackMeshes.isEmpty ? meshProfile.actualMeshes : meshProfile.renderPlaybackMeshes).sorted { left, right in\n                if left.layerIndex != right.layerIndex {\n                    return left.layerIndex < right.layerIndex\n                }\n                if left.triangleCount != right.triangleCount {\n                    return left.triangleCount > right.triangleCount\n                }\n                return left.name < right.name\n            }\n            EmptyView()\n                .frame(width: 0, height: 0)\n                .onAppear {\n                    NativeActualMeshRuntimeDiagnostics.logProfile(meshProfile)\n                    playbackMeshes.forEach { mesh in\n                        NativeActualMeshRuntimeDiagnostics.logMesh(mesh)\n                    }\n                }\n            ForEach(playbackMeshes) { mesh in\n""",
    1,
)

source = source.replace(
    """        ZStack {\n            if !usesAuthoredActualMeshRig {\n                portraitSlices(anchor: portraitAnchor, rimColor: rimColor)\n                echoLayers(anchor: bodyAnchor, rimColor: rimColor)\n                performerFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor, torsoScale: torsoScale)\n            }\n            actualMeshPlaybackFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor)\n            meshMaterialFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor, torsoScale: torsoScale)\n            if !usesAuthoredActualMeshRig {\n                costumeFragments(anchor: bodyAnchor, rimColor: rimColor)\n            }\n            costumeOrnaments(anchor: bodyAnchor, rimColor: rimColor)\n            accentOrbit(anchor: bodyAnchor, rimColor: rimColor)\n        }\n""",
    """        let meshPlaybackOnly = meshProfile?.hasRenderableActualMeshPlayback == true\n\n        ZStack {\n            if !usesAuthoredActualMeshRig && !meshPlaybackOnly {\n                portraitSlices(anchor: portraitAnchor, rimColor: rimColor)\n                echoLayers(anchor: bodyAnchor, rimColor: rimColor)\n                performerFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor, torsoScale: torsoScale)\n            }\n            actualMeshPlaybackFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor)\n            if !meshPlaybackOnly {\n                meshMaterialFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor, torsoScale: torsoScale)\n                if !usesAuthoredActualMeshRig {\n                    costumeFragments(anchor: bodyAnchor, rimColor: rimColor)\n                }\n                costumeOrnaments(anchor: bodyAnchor, rimColor: rimColor)\n                accentOrbit(anchor: bodyAnchor, rimColor: rimColor)\n            }\n        }\n""",
    1,
)

source = source.replace(
    """            return materialPack.bodyDiffuseURL ?? costumeBaseURL\n""",
    """            return materialPack.directTextureURL(materialIndex: mesh.materialIndex)\n                ?? materialPack.bodyDiffuseURL\n                ?? materialPack.detailDiffuseURL\n                ?? costumeBaseURL\n""",
    1,
)

source = source.replace(
    """            return materialPack.detailDiffuseURL ?? materialPack.bodyDiffuseURL ?? costumeBaseURL\n""",
    """            return materialPack.directTextureURL(materialIndex: mesh.materialIndex)\n                ?? materialPack.detailDiffuseURL\n                ?? materialPack.bodyDiffuseURL\n                ?? costumeBaseURL\n""",
    1,
)

source = source.replace(
    """            return materialPack.ornamentDiffuseURL ?? costumeAccentURL\n""",
    """            return materialPack.directTextureURL(materialIndex: mesh.materialIndex)\n                ?? materialPack.ornamentDiffuseURL\n                ?? materialPack.detailDiffuseURL\n                ?? costumeAccentURL\n""",
    2,
)

source = source.replace(
    """            return materialPack.detailDiffuseURL ?? costumeAccentURL\n""",
    """            return materialPack.directTextureURL(materialIndex: mesh.materialIndex)\n                ?? materialPack.detailDiffuseURL\n                ?? costumeAccentURL\n""",
    1,
)

appendix = r"""

private let pvActualMeshDiagEnabled = ProcessInfo.processInfo.environment["PV_MESH_RENDER_DIAG"] == "1"

private func pvActualMeshDiagLog(_ message: String) {
    guard pvActualMeshDiagEnabled else {
        return
    }

    let timestamp = ISO8601DateFormatter().string(from: Date())
    let line = "[\(timestamp)] [PVActualMeshDiag] \(message)\\n"
    print(line, terminator: "")
    NSLog("%@", line)
    if let data = line.data(using: .utf8) {
        do {
            let homeLogPath = NSHomeDirectory() + "/Library/Logs/ProjectDivaPVOnly/mesh_diag.log"
            let homeLogURL = URL(fileURLWithPath: homeLogPath)
            let homeLogDirectory = homeLogURL.deletingLastPathComponent()
            if FileManager.default.fileExists(atPath: homeLogDirectory.path) == false {
                try FileManager.default.createDirectory(at: homeLogDirectory, withIntermediateDirectories: true)
            }
            if FileManager.default.fileExists(atPath: homeLogPath) == false {
                FileManager.default.createFile(atPath: homeLogPath, contents: nil)
            }
            let fileHandle = try FileHandle(forWritingTo: homeLogURL)
            if #available(macOS 10.15, *) {
                try fileHandle.seekToEnd()
                try fileHandle.write(contentsOf: data)
            } else {
                fileHandle.seekToEndOfFile()
                fileHandle.write(data)
            }
            try fileHandle.close()
        } catch {
            // best effort logging only
        }
    }
}

private enum NativeActualMeshRuntimeDiagnostics {
    private static var loggedProfile: String?
    private static var loggedMeshNames: Set<String> = []

    static func logProfile(_ meshProfile: NativePerformerMeshProfile) {
        let summary = meshProfile.actualMeshShortLabel
        guard loggedProfile != summary else {
            return
        }
        loggedProfile = summary
        let totalTriangles = meshProfile.actualMeshes.reduce(0) { $0 + $1.triangleCount }
        let hasBands = meshProfile.actualMeshDeformationBandCount
        let roleSummary: [String: Int] = [
            "body": meshProfile.actualMeshes.filter { $0.role == .body }.count,
            "outer": meshProfile.actualMeshes.filter { $0.role == .outer }.count,
            "skirt": meshProfile.actualMeshes.filter { $0.role == .skirt }.count,
            "sleeve": meshProfile.actualMeshes.filter { $0.role == .sleeve }.count,
            "belt": meshProfile.actualMeshes.filter { $0.role == .belt }.count,
            "tie": meshProfile.actualMeshes.filter { $0.role == .tie }.count,
            "legs": meshProfile.actualMeshes.filter { $0.role == .legs }.count,
            "ornament": meshProfile.actualMeshes.filter { $0.role == .ornament }.count,
            "effect": meshProfile.actualMeshes.filter { $0.role == .effect }.count,
            "underlay": meshProfile.actualMeshes.filter { $0.role == .underlay }.count,
        ]
        let keys = roleSummary.keys.sorted()
        let roleText = keys.map { "\($0)=\(roleSummary[$0] ?? 0)" }.joined(separator: ",")
        pvActualMeshDiagLog("actualMeshProfile short=\(summary) totalTriangles=\(totalTriangles) totalBands=\(hasBands) hasRenderable=\(meshProfile.hasRenderableActualMeshPlayback) roles=\(roleText)")
    }

    static func logMesh(_ mesh: NativePerformerActualMeshGeometry) {
        guard !loggedMeshNames.contains(mesh.name) else {
            return
        }
        loggedMeshNames.insert(mesh.name)
        pvActualMeshDiagLog("actualMesh name=\(mesh.name) role=\(mesh.role) material=\(mesh.materialIndex) tri=\(mesh.triangleCount) band=\(mesh.bandCount) uv=(\(mesh.uvBounds.origin.x),\(mesh.uvBounds.origin.y))-w\(mesh.uvBounds.size.width)h\(mesh.uvBounds.size.height) center=(\(mesh.centerXNormalized),\(mesh.centerYNormalized)) size=(\(mesh.widthNormalized),\(mesh.heightNormalized))")
    }
}

private struct NativeTriangleMeshSurface: NSViewRepresentable {
    let url: URL
    let triangles: [NativePerformerActualMeshTriangle]
    let opacity: Double

    func makeNSView(context: Context) -> NativeTriangleMeshRasterView {
        NativeTriangleMeshRasterView()
    }

    func updateNSView(_ nsView: NativeTriangleMeshRasterView, context: Context) {
        nsView.url = url
        nsView.triangles = triangles
        nsView.opacity = opacity
        nsView.needsDisplay = true
    }
}

private final class NativeTriangleMeshRasterView: NSView {
    var url: URL?
    var triangles: [NativePerformerActualMeshTriangle] = []
    var opacity: Double = 1

    override var isOpaque: Bool { false }
    override var isFlipped: Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)

        guard let url,
              let image = NativeTriangleMeshImageCache.image(for: url),
              let cgImage = image.cgImage(forProposedRect: nil, context: nil, hints: nil),
              let context = NSGraphicsContext.current?.cgContext else {
            return
        }

        let sourceSize = CGSize(width: cgImage.width, height: cgImage.height)
        context.saveGState()
        context.setAlpha(CGFloat(opacity))
        context.interpolationQuality = .high
        context.setShouldAntialias(true)

        for triangle in triangles where triangle.destinationPoints.count == 3 && triangle.texturePoints.count == 3 {
            let source = triangle.texturePoints.map {
                CGPoint(x: $0.x * sourceSize.width, y: $0.y * sourceSize.height)
            }
            let destination = triangle.destinationPoints.map {
                CGPoint(x: $0.x * bounds.width, y: $0.y * bounds.height)
            }
            guard let transform = NativeTriangleMeshMath.affineTransform(source: source, destination: destination) else {
                continue
            }

            let path = CGMutablePath()
            path.move(to: destination[0])
            path.addLine(to: destination[1])
            path.addLine(to: destination[2])
            path.closeSubpath()

            context.saveGState()
            context.addPath(path)
            context.clip()
            context.concatenate(transform)
            context.draw(cgImage, in: CGRect(origin: .zero, size: sourceSize))
            context.restoreGState()
        }

        context.restoreGState()
    }
}

private enum NativeTriangleMeshImageCache {
    private static var cache: [String: NSImage] = [:]

    static func image(for url: URL) -> NSImage? {
        let key = url.path
        if let cached = cache[key] {
            return cached
        }
        guard let image = NSImage(contentsOf: url) else {
            return nil
        }
        cache[key] = image
        return image
    }
}

private enum NativeTriangleMeshMath {
    static func affineTransform(source: [CGPoint], destination: [CGPoint]) -> CGAffineTransform? {
        guard source.count == 3, destination.count == 3 else {
            return nil
        }

        let x1 = source[0].x
        let y1 = source[0].y
        let x2 = source[1].x
        let y2 = source[1].y
        let x3 = source[2].x
        let y3 = source[2].y

        let u1 = destination[0].x
        let v1 = destination[0].y
        let u2 = destination[1].x
        let v2 = destination[1].y
        let u3 = destination[2].x
        let v3 = destination[2].y

        let det = x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2)
        guard abs(det) > 0.000001 else {
            return nil
        }

        let a = (u1 * (y2 - y3) + u2 * (y3 - y1) + u3 * (y1 - y2)) / det
        let c = (u1 * (x3 - x2) + u2 * (x1 - x3) + u3 * (x2 - x1)) / det
        let tx = (u1 * (x2 * y3 - x3 * y2) + u2 * (x3 * y1 - x1 * y3) + u3 * (x1 * y2 - x2 * y1)) / det

        let b = (v1 * (y2 - y3) + v2 * (y3 - y1) + v3 * (y1 - y2)) / det
        let d = (v1 * (x3 - x2) + v2 * (x1 - x3) + v3 * (x2 - x1)) / det
        let ty = (v1 * (x2 * y3 - x3 * y2) + v2 * (x3 * y1 - x1 * y3) + v3 * (x1 * y2 - x2 * y1)) / det

        return CGAffineTransform(a: a, b: b, c: c, d: d, tx: tx, ty: ty)
    }
}
"""

output_path.write_text(source + appendix, encoding="utf-8")
PY

SOURCE_FILES=()
for source_file in "$PROJECT_DIR"/Sources/*.swift; do
  base_name="$(basename "$source_file")"
  case "$base_name" in
    ProjectDivaNativePrototypeApp.swift|DivaBootSliceView.swift|NativePerformerRigView.swift|NativePerformerActualMeshSupport.swift)
      ;;
    *)
      SOURCE_FILES+=("$source_file")
      ;;
  esac
done

SOURCE_FILES+=("$TMP_PROJECT_FILE" "$TMP_BOOT_FILE" "$TMP_RIG_FILE" "$TMP_ACTUAL_MESH_FILE")

EXECUTABLE_NAME="ProjectDivaPVOnly"
swiftc \
  -parse-as-library \
  "${SOURCE_FILES[@]}" \
  -o "$OUTPUT_APP/Contents/MacOS/$EXECUTABLE_NAME" \
  -framework SwiftUI \
  -framework AppKit \
  -framework AVFoundation \
  -framework AVKit

/usr/bin/plutil -replace CFBundleExecutable -string "$EXECUTABLE_NAME" "$OUTPUT_APP/Contents/Info.plist" >/dev/null
/usr/bin/plutil -replace CFBundleName -string "$APP_NAME" "$OUTPUT_APP/Contents/Info.plist" >/dev/null
/usr/bin/plutil -replace CFBundleDisplayName -string "$APP_NAME" "$OUTPUT_APP/Contents/Info.plist" >/dev/null

printf '%s\n' "$OUTPUT_APP"
