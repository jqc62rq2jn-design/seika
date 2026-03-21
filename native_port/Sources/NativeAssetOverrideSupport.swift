import Foundation

struct NativeBootRuntimeAssets {
    let segaLogoMovieURL: URL?
    let segaLogoBgmURL: URL?
    let openingMovieURL: URL?
    let openingBgmURL: URL?
    let selectorLoopBgmURL: URL?
    let resultClearBgmURL: URL?
    let resultFailBgmURL: URL?
    let resultRankUpJingleURL: URL?
    let resultMaxRankUpJingleURL: URL?
    let titleFrameURL: URL?

    var availableCount: Int {
        [
            segaLogoMovieURL,
            segaLogoBgmURL,
            openingMovieURL,
            openingBgmURL,
            selectorLoopBgmURL,
            resultClearBgmURL,
            resultFailBgmURL,
            resultRankUpJingleURL,
            resultMaxRankUpJingleURL,
            titleFrameURL,
        ]
            .compactMap { $0 }
            .count
    }
}

struct NativeSongRuntimeAssets {
    let songID: String
    let audioURL: URL?
    let pvMovieURL: URL?
    let pvSceneDescriptorURL: URL?
    let artworkURL: URL?
    let songStampURL: URL?
    let selectionBackgroundURL: URL?
    let selectionOrbitURL: URL?
    let selectionStripURL: URL?
    let selectionModuleURL: URL?
    let thumbnailURL: URL?
    let alternateThumbnailURL: URL?
    let portraitURL: URL?
    let hairOsageManifestURL: URL?
    let motionManifestURL: URL?
    let motionHeaderURL: URL?
    let motionBinaryURL: URL?
    let boneDataURL: URL?
    let cameraScriptURL: URL?
    let cameraPartURLs: [URL]
    let gameplayAETURL: URL?
    let gameplayCommonSpriteURLsByName: [String: URL]
    let itemObjectURL: URL?
    let itemTextureURLs: [URL]
    let chanceObjectURL: URL?
    let chanceTextureURLs: [URL]
    let stageObjectURL: URL?
    let stageSectionObjectURLs: [URL]
    let stageEffectURL: URL?
    let pvEffectURLs: [URL]
    let gameplayTextureURLs: [URL]
    let stageTextureURLs: [URL]
    let stageSceneTextureURLs: [URL]
    let baseLightURL: URL?
    let sectionLightURLs: [URL]
    let baseGlowURL: URL?
    let sectionGlowURLs: [URL]
    let baseFogURL: URL?
    let sectionFogURLs: [URL]
    let fogRingURL: URL?
    let baseIBLURL: URL?
    let sectionIBLURLs: [URL]
    let chartURLsByDifficulty: [String: URL]

    var heroPortraitURL: URL? {
        selectionModuleURL ?? portraitURL ?? alternateThumbnailURL ?? thumbnailURL
    }

    var pvPresentationURL: URL? {
        pvMovieURL
            ?? pvSceneDescriptorURL
            ?? cameraScriptURL
            ?? pvEffectURLs.first
            ?? stageEffectURL
    }

    var pvPresentationMode: String {
        if pvMovieURL != nil {
            return "video"
        }
        if pvSceneDescriptorURL != nil {
            return "auth3d-stage-scene"
        }
        if cameraScriptURL != nil || !cameraPartURLs.isEmpty || !pvEffectURLs.isEmpty {
            return "auth3d-fragments"
        }
        return "pending"
    }

    var songThumbnailDisplayURL: URL? {
        alternateThumbnailURL ?? thumbnailURL ?? artworkURL
    }

    func chartURL(for difficultyKey: String?) -> URL? {
        guard let difficultyKey else {
            return chartURLsByDifficulty.values.sorted { $0.lastPathComponent < $1.lastPathComponent }.first
        }
        return chartURLsByDifficulty[difficultyKey]
    }

    func stageSceneTextureURL(index: Int) -> URL? {
        let expectedStem = String(format: "pv_%@_stage_tex_%02d", songID, index).lowercased()
        return stageSceneTextureURLs.first(where: { $0.deletingPathExtension().lastPathComponent.lowercased() == expectedStem })
    }

    func gameplayCommonSpriteURL(named name: String) -> URL? {
        gameplayCommonSpriteURLsByName[name.lowercased()]
    }

    func stageSectionObjectURL(sectionCode: String) -> URL? {
        let normalized = String(format: "%02d", Int(sectionCode) ?? 0)
        let expectedStem = "pv_\(songID)_stage_section_\(normalized)_obj".lowercased()
        return stageSectionObjectURLs.first(where: { $0.deletingPathExtension().lastPathComponent.lowercased() == expectedStem })
    }

    func lightURL(sectionCode: String? = nil) -> URL? {
        guard let sectionCode else {
            return baseLightURL
        }
        let normalized = String(format: "pv_%@_light_s%02d", songID, Int(sectionCode) ?? 0).lowercased()
        return sectionLightURLs.first(where: { $0.deletingPathExtension().lastPathComponent.lowercased() == normalized }) ?? baseLightURL
    }

    func glowURL(sectionCode: String? = nil) -> URL? {
        guard let sectionCode else {
            return baseGlowURL
        }
        let normalized = String(format: "pv_%@_glow_s%02d", songID, Int(sectionCode) ?? 0).lowercased()
        return sectionGlowURLs.first(where: { $0.deletingPathExtension().lastPathComponent.lowercased() == normalized }) ?? baseGlowURL
    }

    func fogURL(sectionCode: String? = nil) -> URL? {
        guard let sectionCode else {
            return baseFogURL
        }
        let normalized = String(format: "pv_%@_fog_s%02d", songID, Int(sectionCode) ?? 0).lowercased()
        return sectionFogURLs.first(where: { $0.deletingPathExtension().lastPathComponent.lowercased() == normalized }) ?? baseFogURL
    }

    func iblURL(sectionCode: String? = nil) -> URL? {
        guard let sectionCode else {
            return baseIBLURL
        }
        let normalized = String(format: "pv_%@_ibl_s%02d", songID, Int(sectionCode) ?? 0).lowercased()
        return sectionIBLURLs.first(where: { $0.deletingPathExtension().lastPathComponent.lowercased() == normalized }) ?? baseIBLURL
    }

    func chanceTextureURL(index: Int) -> URL? {
        let expectedStem = String(format: "pv_%@_chance_tex_%02d", songID, index).lowercased()
        return chanceTextureURLs.first(where: { $0.deletingPathExtension().lastPathComponent.lowercased() == expectedStem })
    }

    func itemTextureURL(index: Int) -> URL? {
        let expectedStem = String(format: "pv_%@_item_tex_%02d", songID, index).lowercased()
        return itemTextureURLs.first(where: { $0.deletingPathExtension().lastPathComponent.lowercased() == expectedStem })
    }

    var availableCount: Int {
        var total = chartURLsByDifficulty.count
        if audioURL != nil {
            total += 1
        }
        if pvMovieURL != nil {
            total += 1
        }
        if pvSceneDescriptorURL != nil {
            total += 1
        }
        if artworkURL != nil {
            total += 1
        }
        if songStampURL != nil {
            total += 1
        }
        if selectionBackgroundURL != nil {
            total += 1
        }
        if selectionOrbitURL != nil {
            total += 1
        }
        if selectionStripURL != nil {
            total += 1
        }
        if selectionModuleURL != nil {
            total += 1
        }
        if thumbnailURL != nil {
            total += 1
        }
        if alternateThumbnailURL != nil {
            total += 1
        }
        if portraitURL != nil {
            total += 1
        }
        if hairOsageManifestURL != nil {
            total += 1
        }
        if motionManifestURL != nil {
            total += 1
        }
        if motionHeaderURL != nil {
            total += 1
        }
        if motionBinaryURL != nil {
            total += 1
        }
        if boneDataURL != nil {
            total += 1
        }
        if cameraScriptURL != nil {
            total += 1
        }
        if gameplayAETURL != nil {
            total += 1
        }
        total += gameplayCommonSpriteURLsByName.count
        if itemObjectURL != nil {
            total += 1
        }
        if chanceObjectURL != nil {
            total += 1
        }
        if stageObjectURL != nil {
            total += 1
        }
        if stageEffectURL != nil {
            total += 1
        }
        total += pvEffectURLs.count
        total += cameraPartURLs.count
        total += itemTextureURLs.count
        total += chanceTextureURLs.count
        total += stageSectionObjectURLs.count
        total += gameplayTextureURLs.count
        total += stageTextureURLs.count
        total += stageSceneTextureURLs.count
        if baseLightURL != nil {
            total += 1
        }
        total += sectionLightURLs.count
        if baseGlowURL != nil {
            total += 1
        }
        total += sectionGlowURLs.count
        if baseFogURL != nil {
            total += 1
        }
        total += sectionFogURLs.count
        if fogRingURL != nil {
            total += 1
        }
        if baseIBLURL != nil {
            total += 1
        }
        total += sectionIBLURLs.count
        return total
    }
}

enum NativeAssetOverrideSupport {
    private static let fileManager = FileManager.default
    private static let audioExtensions = ["wav", "aiff", "aif", "caf", "m4a", "mp3", "aac", "ogg", "opus"]
    private static let videoExtensions = ["mp4", "mov", "m4v"]
    private static let chartExtensions = ["dsc", "bin", "txt"]
    private static let imageExtensions = ["png", "jpg", "jpeg", "tga", "tif", "tiff", "bmp"]
    private static let chartDifficultyKeys = ["easy", "normal", "hard", "extreme", "extreme_1"]

    static func bootAssets() -> NativeBootRuntimeAssets {
        let roots = runtimeAssetRoots()
        return NativeBootRuntimeAssets(
            segaLogoMovieURL: locate(named: ["SEGAlogo_Attack_White_Ver.4", "sega_logo", "sega_logo_movie"], extensions: videoExtensions, roots: roots),
            segaLogoBgmURL: locate(named: ["SEGAlogo_Attack_White_Ver.4", "sega_logo", "sega_logo_bgm"], extensions: audioExtensions, roots: roots),
            openingMovieURL: locate(named: ["MEGA39sOP", "opening_movie", "opening"], extensions: videoExtensions, roots: roots),
            openingBgmURL: locate(named: ["MEGA39sOP", "opening_bgm", "opening"], extensions: audioExtensions, roots: roots),
            selectorLoopBgmURL: locate(
                named: [
                    "selector_ft_lp",
                    "selector_verB_a_lp",
                    "selector_vox_lp",
                    "selector_loop",
                ],
                extensions: audioExtensions,
                roots: roots
            ),
            resultClearBgmURL: locate(
                named: [
                    "result_ft_clear",
                    "result_verB_clear",
                    "result_clear",
                ],
                extensions: audioExtensions,
                roots: roots
            ),
            resultFailBgmURL: locate(
                named: [
                    "result_lp",
                    "result_shu_t2",
                    "result_fail",
                ],
                extensions: audioExtensions,
                roots: roots
            ),
            resultRankUpJingleURL: locate(
                named: [
                    "jingle_ft_rank_up",
                    "result_rank_up",
                ],
                extensions: audioExtensions,
                roots: roots
            ),
            resultMaxRankUpJingleURL: locate(
                named: [
                    "jingle_ft_rank_up_max",
                    "result_rank_up_max",
                ],
                extensions: audioExtensions,
                roots: roots
            ),
            titleFrameURL: locate(
                named: [
                    "MEGA39s_title_frame",
                    "opening_title_frame",
                    "title_frame",
                    "frame_20s",
                ],
                extensions: imageExtensions,
                roots: roots
            )
        )
    }

    static func songAssets(songID: String) -> NativeSongRuntimeAssets {
        let roots = runtimeAssetRoots()
        var chartURLsByDifficulty: [String: URL] = [:]
        var gameplayCommonSpriteURLs: [String: URL] = [:]
        for url in locateAll(
            matchingPrefixes: ["gam_cmn_"],
            extensions: imageExtensions,
            roots: roots
        ) {
            let key = url.deletingPathExtension().lastPathComponent
                .replacingOccurrences(of: "gam_cmn_", with: "")
                .lowercased()
            gameplayCommonSpriteURLs[key] = url
        }
        for difficultyKey in chartDifficultyKeys {
            guard let url = locate(
                named: [
                    "pv_\(songID)_\(difficultyKey)",
                    "song_\(songID)_\(difficultyKey)",
                ],
                extensions: chartExtensions,
                roots: roots
            ) else {
                continue
            }
            chartURLsByDifficulty[difficultyKey] = url
        }

        return NativeSongRuntimeAssets(
            songID: songID,
            audioURL: locate(
                named: [
                    "pv_\(songID)",
                    "song_\(songID)",
                    "weekender_girl",
                    "weekendergirl",
                ],
                extensions: audioExtensions,
                roots: roots
            ),
            pvMovieURL: locate(
                named: [
                    "pv_\(songID)",
                    "song_\(songID)",
                    "weekender_girl",
                    "weekendergirl",
                ],
                extensions: videoExtensions,
                roots: roots
            ),
            pvSceneDescriptorURL: locate(
                named: [
                    "pv_\(songID)_pv_scene_manifest",
                    "pv_\(songID)_pv_scene",
                    "weekender_girl_pv_scene_manifest",
                ],
                extensions: ["json", "txt"],
                roots: roots
            ),
            artworkURL: locate(
                named: [
                    "pv_\(songID)_logo",
                    "pv_\(songID)_artwork",
                    "weekender_girl_logo",
                    "weekendergirl_logo",
                    "stamp_pv\(songID)_logo\(songID)_00",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            songStampURL: locate(
                named: [
                    "pv_\(songID)_stamp",
                    "pv_\(songID)_song_stamp",
                    "weekender_girl_stamp",
                    "stamp\(songID)_00",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            selectionBackgroundURL: locate(
                named: [
                    "pv_\(songID)_select_bg",
                    "pv_\(songID)_song_select",
                    "weekender_girl_select_bg",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            selectionOrbitURL: locate(
                named: [
                    "pv_\(songID)_select_orbit",
                    "pv_\(songID)_song_select_orbit",
                    "weekender_girl_select_orbit",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            selectionStripURL: locate(
                named: [
                    "pv_\(songID)_select_strip",
                    "pv_\(songID)_song_select_strip",
                    "weekender_girl_select_strip",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            selectionModuleURL: locate(
                named: [
                    "pv_\(songID)_select_module",
                    "pv_\(songID)_module_select",
                    "weekender_girl_select_module",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            thumbnailURL: locate(
                named: [
                    "pv_\(songID)_thumb",
                    "pv_\(songID)_thumbnail",
                    "weekender_girl_thumb",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            alternateThumbnailURL: locate(
                named: [
                    "pv_\(songID)_thumb_alt",
                    "pv_\(songID)_thumbnail_alt",
                    "weekender_girl_thumb_alt",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            portraitURL: locate(
                named: [
                    "pv_\(songID)_module_portrait",
                    "pv_\(songID)_portrait",
                    "weekender_girl_portrait",
                    "stamp_md_sub_\(songID)_00",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            hairOsageManifestURL: locate(
                named: [
                    "pv_\(songID)_hair_osage_manifest",
                    "weekender_girl_hair_osage_manifest",
                ],
                extensions: ["json"],
                roots: roots
            ),
            motionManifestURL: locate(
                named: [
                    "pv_\(songID)_motion_manifest",
                    "pv_\(songID)_performer_motion",
                    "weekender_girl_motion_manifest",
                ],
                extensions: ["json"],
                roots: roots
            ),
            motionHeaderURL: locate(
                named: [
                    "pv_\(songID)_mothead",
                    "pv_\(songID)_motion_header",
                    "weekender_girl_mothead",
                ],
                extensions: ["bin"],
                roots: roots
            ),
            motionBinaryURL: locate(
                named: [
                    "pv_\(songID)_motion",
                    "pv_\(songID)_mot",
                    "weekender_girl_motion",
                ],
                extensions: ["bin"],
                roots: roots
            ),
            boneDataURL: locate(
                named: [
                    "bone_data",
                ],
                extensions: ["bin"],
                roots: roots
            ),
            cameraScriptURL: locate(
                named: [
                    "pv_\(songID)_camera_base",
                    "pv_\(songID)_camera",
                    "weekender_girl_camera",
                ],
                extensions: ["a3da", "txt"],
                roots: roots
            ),
            cameraPartURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_camera_parts_",
                    "weekender_girl_camera_parts_",
                ],
                extensions: ["a3da", "txt"],
                roots: roots
            ),
            gameplayAETURL: locate(
                named: [
                    "pv_\(songID)_gameplay_aet",
                    "pv_\(songID)_aet",
                    "weekender_girl_gameplay_aet",
                ],
                extensions: ["bin", "txt"],
                roots: roots
            ),
            gameplayCommonSpriteURLsByName: gameplayCommonSpriteURLs,
            itemObjectURL: locate(
                named: [
                    "pv_\(songID)_item_obj",
                    "pv_\(songID)_prop_obj",
                    "weekender_girl_item_obj",
                ],
                extensions: ["bin", "txt"],
                roots: roots
            ),
            itemTextureURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_item_tex_",
                    "weekender_girl_item_tex_",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            chanceObjectURL: locate(
                named: [
                    "pv_\(songID)_chance_obj",
                    "pv_\(songID)_chance_stage_obj",
                    "weekender_girl_chance_obj",
                ],
                extensions: ["bin", "txt"],
                roots: roots
            ),
            chanceTextureURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_chance_tex_",
                    "weekender_girl_chance_tex_",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            stageObjectURL: locate(
                named: [
                    "pv_\(songID)_stage_obj",
                    "pv_\(songID)_stage_object",
                    "weekender_girl_stage_obj",
                ],
                extensions: ["bin", "txt"],
                roots: roots
            ),
            stageSectionObjectURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_stage_section_",
                    "weekender_girl_stage_section_",
                ],
                extensions: ["bin", "txt"],
                roots: roots
            ),
            stageEffectURL: locate(
                named: [
                    "pv_\(songID)_stage_effect",
                    "pv_\(songID)_stage_eff",
                    "weekender_girl_stage_effect",
                ],
                extensions: ["a3da", "txt"],
                roots: roots
            ),
            pvEffectURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_pv_effect_",
                    "weekender_girl_pv_effect_",
                ],
                extensions: ["a3da", "txt"],
                roots: roots
            ),
            gameplayTextureURLs: locateAll(
                named: [
                    "pv_\(songID)_gameplay_tex_00",
                    "pv_\(songID)_gameplay_tex_01",
                    "pv_\(songID)_gameplay_tex_02",
                    "pv_\(songID)_gameplay_tex_03",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            stageTextureURLs: locateAll(
                named: [
                    "pv_\(songID)_stage_tex_16",
                    "pv_\(songID)_stage_tex_30",
                    "pv_\(songID)_stage_tex_03",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            stageSceneTextureURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_stage_tex_",
                    "weekender_girl_stage_tex_",
                ],
                extensions: imageExtensions,
                roots: roots
            ),
            baseLightURL: locate(
                named: [
                    "pv_\(songID)_light_d2ns",
                    "light_d2ns\(songID)",
                ],
                extensions: ["txt"],
                roots: roots
            ),
            sectionLightURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_light_s",
                ],
                extensions: ["txt"],
                roots: roots
            ),
            baseGlowURL: locate(
                named: [
                    "pv_\(songID)_glow_d2ns",
                    "glow_d2ns\(songID)",
                ],
                extensions: ["txt"],
                roots: roots
            ),
            sectionGlowURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_glow_s",
                ],
                extensions: ["txt"],
                roots: roots
            ),
            baseFogURL: locate(
                named: [
                    "pv_\(songID)_fog_d2ns",
                    "fog_d2ns\(songID)",
                ],
                extensions: ["txt"],
                roots: roots
            ),
            sectionFogURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_fog_s",
                ],
                extensions: ["txt"],
                roots: roots
            ),
            fogRingURL: locate(
                named: [
                    "pv_\(songID)_fog_ring_d2ns",
                    "fog_ring_d2ns\(songID)",
                ],
                extensions: ["txt"],
                roots: roots
            ),
            baseIBLURL: locate(
                named: [
                    "pv_\(songID)_ibl_d2ns",
                    "d2ns\(songID)",
                ],
                extensions: ["ibl"],
                roots: roots
            ),
            sectionIBLURLs: locateAll(
                matchingPrefixes: [
                    "pv_\(songID)_ibl_s",
                ],
                extensions: ["ibl"],
                roots: roots
            ),
            chartURLsByDifficulty: chartURLsByDifficulty
        )
    }

    static func shortDisplayPath(_ url: URL?) -> String? {
        guard let url else {
            return nil
        }

        let components = url.pathComponents
        if let index = components.lastIndex(of: "NativeOverrides"), components.count > index + 1 {
            return components[index...].joined(separator: "/")
        }
        if let index = components.lastIndex(of: "native_runtime_assets"), components.count > index + 1 {
            return components[index...].joined(separator: "/")
        }
        return url.lastPathComponent
    }

    static func runtimeAssetRoots() -> [URL] {
        var roots: [URL] = []

        if let resourceURL = Bundle.main.resourceURL?.appendingPathComponent("NativeOverrides"),
           fileManager.fileExists(atPath: resourceURL.path) {
            roots.append(resourceURL)
        }

        let bundleSibling = Bundle.main.bundleURL
            .deletingLastPathComponent()
            .appendingPathComponent("native_runtime_assets", isDirectory: true)
        if fileManager.fileExists(atPath: bundleSibling.path) {
            roots.append(bundleSibling)
        }

        let workspaceNativeDist = URL(fileURLWithPath: "/Users/tamakuwa/project_diva_mac/native_dist/native_runtime_assets", isDirectory: true)
        if fileManager.fileExists(atPath: workspaceNativeDist.path) {
            roots.append(workspaceNativeDist)
        }

        let workspaceRoot = URL(fileURLWithPath: "/Users/tamakuwa/project_diva_mac/native_runtime_assets", isDirectory: true)
        if fileManager.fileExists(atPath: workspaceRoot.path) {
            roots.append(workspaceRoot)
        }

        return roots.uniqued(by: \.path)
    }

    private static func locate(named stems: [String], extensions: [String], roots: [URL]) -> URL? {
        let targetNames = Set(
            stems.flatMap { stem in
                extensions.map { ext in
                    "\(stem).\(ext)".lowercased()
                }
            }
        )

        for root in roots {
            guard let enumerator = fileManager.enumerator(
                at: root,
                includingPropertiesForKeys: [.isRegularFileKey],
                options: [.skipsHiddenFiles, .skipsPackageDescendants]
            ) else {
                continue
            }

            for case let candidateURL as URL in enumerator {
                guard targetNames.contains(candidateURL.lastPathComponent.lowercased()) else {
                    continue
                }
                return candidateURL
            }
        }

        return nil
    }

    private static func locateAll(named stems: [String], extensions: [String], roots: [URL]) -> [URL] {
        stems.compactMap { stem in
            locate(named: [stem], extensions: extensions, roots: roots)
        }
    }

    private static func locateAll(matchingPrefixes prefixes: [String], extensions: [String], roots: [URL]) -> [URL] {
        let lowercasedPrefixes = prefixes.map { $0.lowercased() }
        var matchesByName: [String: URL] = [:]

        for root in roots {
            guard let enumerator = fileManager.enumerator(
                at: root,
                includingPropertiesForKeys: [.isRegularFileKey],
                options: [.skipsHiddenFiles, .skipsPackageDescendants]
            ) else {
                continue
            }

            for case let candidateURL as URL in enumerator {
                let fileName = candidateURL.lastPathComponent.lowercased()
                guard extensions.contains(candidateURL.pathExtension.lowercased()) else {
                    continue
                }
                guard lowercasedPrefixes.contains(where: { fileName.hasPrefix($0) }) else {
                    continue
                }
                if matchesByName[fileName] == nil {
                    matchesByName[fileName] = candidateURL
                }
            }
        }

        return Array(matchesByName.values)
            .sorted {
                $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending
            }
    }
}

private extension Array {
    func uniqued<Value: Hashable>(by keyPath: KeyPath<Element, Value>) -> [Element] {
        var seen = Set<Value>()
        return filter { element in
            let value = element[keyPath: keyPath]
            return seen.insert(value).inserted
        }
    }
}
