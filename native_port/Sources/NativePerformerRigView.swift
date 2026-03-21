import SwiftUI

struct WeekenderPerformerRigView: View {
    let primaryURL: URL?
    let portraitURL: URL?
    let accentURL: URL?
    let costumeProfile: NativePerformerCostumeProfile?
    let boneProfile: NativePerformerBoneProfile?
    let meshProfile: NativePerformerMeshProfile?
    let materialPack: NativePerformerMaterialPack
    let costumeBaseURL: URL?
    let costumeGlowURL: URL?
    let costumeNeutralURL: URL?
    let costumeAccentURL: URL?
    let lighting: NativeStageLightingProfile
    let camera: NativeStageCameraSample
    let motionSample: NativePerformerMotionSample
    let rigSample: NativePerformerRigSample
    let elapsed: TimeInterval
    let frameSize: CGSize
    let anchor: CGPoint
    let bodySize: CGSize

    var body: some View {
        let torsoScale = boneProfile?.torsoLeanScale ?? 1.0
        let usesAuthoredActualMeshRig = meshProfile?.hasActualMeshPlayback == true && materialPack.authoredTextureCount >= 5
        let bodyAnchor = CGPoint(
            x: anchor.x + bodySize.width * CGFloat(rigSample.stanceOffsetX),
            y: anchor.y - bodySize.height * CGFloat(rigSample.stanceOffsetY)
        )
        let portraitAnchor = CGPoint(
            x: frameSize.width * 0.86 + CGFloat(camera.panX) * 32 + bodySize.width * CGFloat(rigSample.echoSpread * 0.34),
            y: frameSize.height * 0.54 + CGFloat(camera.panY) * 18 - bodySize.height * CGFloat(motionSample.lift * 0.04)
        )
        let rimColor = lighting.rimColor.swiftUIColor
        let shadowColor = lighting.shadowColor.swiftUIColor

        ZStack {
            if !usesAuthoredActualMeshRig {
                portraitSlices(anchor: portraitAnchor, rimColor: rimColor)
                echoLayers(anchor: bodyAnchor, rimColor: rimColor)
                performerFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor, torsoScale: torsoScale)
            }
            actualMeshPlaybackFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor)
            meshMaterialFragments(anchor: bodyAnchor, rimColor: rimColor, shadowColor: shadowColor, torsoScale: torsoScale)
            if !usesAuthoredActualMeshRig {
                costumeFragments(anchor: bodyAnchor, rimColor: rimColor)
            }
            costumeOrnaments(anchor: bodyAnchor, rimColor: rimColor)
            accentOrbit(anchor: bodyAnchor, rimColor: rimColor)
        }
        .frame(width: frameSize.width, height: frameSize.height)
    }

    @ViewBuilder
    private func portraitSlices(anchor: CGPoint, rimColor: Color) -> some View {
        if let portraitURL {
            ForEach(0..<3, id: \.self) { slice in
                let normalizedSlice = Double(slice) - 1.0
                let sliceOffset = bodySize.width * CGFloat(0.2 + rigSample.echoSpread * 0.22) * CGFloat(normalizedSlice)
                NativeArtworkSurface(
                    url: portraitURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.08 + motionSample.energy * 0.08 + rigSample.pulseBloom * 0.05,
                    contentMode: .fit
                )
                .frame(width: bodySize.width * 0.9, height: bodySize.height * 1.1)
                .rotationEffect(.degrees(-9 + rigSample.torsoLeanDegrees * 0.08 + normalizedSlice * 2.6))
                .colorMultiply(rimColor.opacity(0.9))
                .position(
                    x: anchor.x + sliceOffset,
                    y: anchor.y
                )
                .blendMode(.screen)
                .mask(
                    RoundedRectangle(cornerRadius: 22)
                        .frame(width: bodySize.width * 0.26, height: bodySize.height * 1.02)
                        .rotationEffect(.degrees(-10 + normalizedSlice * 4))
                        .offset(x: sliceOffset)
                )
            }
        }
    }

    @ViewBuilder
    private func echoLayers(anchor: CGPoint, rimColor: Color) -> some View {
        if primaryURL != nil {
            ForEach(0..<2, id: \.self) { echo in
                let direction = echo == 0 ? -1.0 : 1.0
                performerFragment(
                    url: primaryURL,
                    crop: CGRect(x: 0.22, y: 0.03, width: 0.56, height: 0.92),
                    size: bodySize,
                    position: anchor,
                    rotation: rigSample.torsoLeanDegrees + direction * motionSample.trail * 8.0,
                    anchor: UnitPoint(x: 0.5, y: 0.36),
                    scaleX: CGFloat(1.0 + rigSample.bodyScaleX * 0.02),
                    scaleY: CGFloat(1.0 + rigSample.bodyScaleY * 0.02),
                    opacity: 0.12 + motionSample.energy * 0.07,
                    colorMultiply: rimColor.opacity(echo == 0 ? 0.95 : 0.72),
                    blur: max(1.5, 7.0 - CGFloat(camera.flare) * 2.2),
                    blendMode: .screen,
                    offset: CGSize(
                        width: direction * bodySize.width * CGFloat(0.14 + rigSample.echoSpread),
                        height: -direction * bodySize.height * CGFloat(0.03 + motionSample.trail * 0.05)
                    ),
                    shadowColor: Color.clear
                )
            }
        }
    }

    @ViewBuilder
    private func performerFragments(anchor: CGPoint, rimColor: Color, shadowColor: Color, torsoScale: Double) -> some View {
        if primaryURL != nil {
            let armScale = boneProfile?.armSwingScale ?? 1.0
            let legScale = boneProfile?.legSwingScale ?? 1.0
            let faceScale = boneProfile?.faceTiltScale ?? 1.0
            let coreAnchor = meshProfile?.anchorPose(for: .core)
            let headAnchor = meshProfile?.anchorPose(for: .head)
            let leftShoulderAnchor = meshProfile?.anchorPose(for: .leftShoulder)
            let rightShoulderAnchor = meshProfile?.anchorPose(for: .rightShoulder)
            let leftLegAnchor = meshProfile?.anchorPose(for: .leftLeg)
            let rightLegAnchor = meshProfile?.anchorPose(for: .rightLeg)
            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.22, y: 0.03, width: 0.56, height: 0.92),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0,
                    fallbackY: -0.1,
                    anchorPose: coreAnchor,
                    blend: 0.72
                ),
                rotation: meshAnchorAdjustedRotation(
                    rigSample.torsoLeanDegrees * 0.18 * torsoScale,
                    anchorPose: coreAnchor,
                    rollWeight: 0.08,
                    pitchWeight: 0.03,
                    yawWeight: 0.03
                ),
                anchor: UnitPoint(x: 0.5, y: 0.38),
                scaleX: CGFloat(rigSample.bodyScaleX) * meshAnchorScaleFactor(coreAnchor?.scaleX, weight: 0.18),
                scaleY: CGFloat(rigSample.bodyScaleY) * meshAnchorScaleFactor(coreAnchor?.scaleY, weight: 0.16),
                opacity: 0.22,
                colorMultiply: shadowColor.opacity(0.92),
                blur: 2.4,
                blendMode: .multiply,
                offset: CGSize(width: 0, height: bodySize.height * 0.024 + meshAnchorDepthOffset(coreAnchor, weight: 0.018)),
                shadowColor: Color.clear
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.5, y: 0.54, width: 0.18, height: 0.38),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: -0.014,
                    fallbackY: 0.02,
                    anchorPose: leftLegAnchor,
                    blend: 0.78
                ),
                rotation: meshAnchorAdjustedRotation(
                    rigSample.leftLegDegrees * legScale,
                    anchorPose: leftLegAnchor,
                    rollWeight: 0.1,
                    pitchWeight: 0.06,
                    yawWeight: 0.04
                ),
                anchor: UnitPoint(x: 0.58, y: 0.56),
                scaleX: CGFloat(rigSample.bodyScaleX) * meshAnchorScaleFactor(leftLegAnchor?.scaleX, weight: 0.12),
                scaleY: CGFloat(0.98 + rigSample.bodyScaleY * 0.04) * meshAnchorScaleFactor(leftLegAnchor?.scaleY, weight: 0.16),
                opacity: 0.96,
                colorMultiply: .white,
                blur: 0,
                blendMode: .normal,
                offset: CGSize(width: -bodySize.width * 0.014, height: bodySize.height * 0.02),
                shadowColor: shadowColor.opacity(0.18)
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.34, y: 0.54, width: 0.18, height: 0.4),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0.018,
                    fallbackY: 0,
                    anchorPose: rightLegAnchor,
                    blend: 0.78
                ),
                rotation: meshAnchorAdjustedRotation(
                    rigSample.rightLegDegrees * legScale,
                    anchorPose: rightLegAnchor,
                    rollWeight: 0.1,
                    pitchWeight: 0.06,
                    yawWeight: 0.04
                ),
                anchor: UnitPoint(x: 0.46, y: 0.56),
                scaleX: CGFloat(rigSample.bodyScaleX) * meshAnchorScaleFactor(rightLegAnchor?.scaleX, weight: 0.12),
                scaleY: CGFloat(1.0 + motionSample.lift * 0.04) * meshAnchorScaleFactor(rightLegAnchor?.scaleY, weight: 0.16),
                opacity: 0.98,
                colorMultiply: .white,
                blur: 0,
                blendMode: .normal,
                offset: CGSize(width: bodySize.width * 0.018, height: -bodySize.height * CGFloat(motionSample.lift * 0.02)),
                shadowColor: shadowColor.opacity(0.18)
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.28, y: 0.39, width: 0.44, height: 0.18),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0,
                    fallbackY: 0.014,
                    anchorPose: coreAnchor,
                    blend: 0.74
                ),
                rotation: meshAnchorAdjustedRotation(
                    rigSample.hipRotationDegrees * torsoScale,
                    anchorPose: coreAnchor,
                    rollWeight: 0.06,
                    pitchWeight: 0.02,
                    yawWeight: 0.04
                ),
                anchor: UnitPoint(x: 0.5, y: 0.45),
                scaleX: CGFloat(1.0 + rigSample.skirtFlare) * meshAnchorScaleFactor(coreAnchor?.scaleX, weight: 0.08),
                scaleY: CGFloat(1.0 + rigSample.skirtFlare * 0.32) * meshAnchorScaleFactor(coreAnchor?.scaleY, weight: 0.08),
                opacity: 0.98,
                colorMultiply: .white,
                blur: 0.3,
                blendMode: .normal,
                shadowColor: shadowColor.opacity(0.16)
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.27, y: 0.17, width: 0.46, height: 0.34),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: rigSample.stanceOffsetX * 0.2,
                    fallbackY: 0,
                    anchorPose: coreAnchor,
                    blend: 0.76
                ),
                rotation: meshAnchorAdjustedRotation(
                    rigSample.torsoLeanDegrees * torsoScale,
                    anchorPose: coreAnchor,
                    rollWeight: 0.1,
                    pitchWeight: 0.04,
                    yawWeight: 0.03
                ),
                anchor: UnitPoint(x: 0.5, y: 0.36),
                scaleX: CGFloat(rigSample.bodyScaleX) * meshAnchorScaleFactor(coreAnchor?.scaleX, weight: 0.18),
                scaleY: CGFloat(rigSample.bodyScaleY) * meshAnchorScaleFactor(coreAnchor?.scaleY, weight: 0.18),
                opacity: 1.0,
                colorMultiply: .white,
                blur: 0,
                blendMode: .normal,
                offset: CGSize(
                    width: bodySize.width * CGFloat(rigSample.stanceOffsetX * 0.2),
                    height: meshAnchorDepthOffset(coreAnchor, weight: 0.02)
                ),
                shadowColor: shadowColor.opacity(0.2)
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.57, y: 0.12, width: 0.18, height: 0.34),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0.036 + motionSample.focus * 0.014,
                    fallbackY: -(0.012 + abs(rigSample.rightArmDegrees) / 280.0),
                    anchorPose: rightShoulderAnchor,
                    blend: 0.82
                ),
                rotation: meshAnchorAdjustedRotation(
                    (rigSample.rightArmDegrees * 0.48 + rigSample.shoulderTiltDegrees * 0.2) * armScale,
                    anchorPose: rightShoulderAnchor,
                    rollWeight: 0.12,
                    pitchWeight: 0.05,
                    yawWeight: 0.08
                ),
                anchor: UnitPoint(x: 0.72, y: 0.28),
                scaleX: meshAnchorScaleFactor(rightShoulderAnchor?.scaleX, weight: 0.12),
                scaleY: meshAnchorScaleFactor(rightShoulderAnchor?.scaleY, weight: 0.14),
                opacity: 0.96,
                colorMultiply: .white,
                blur: 0,
                blendMode: .normal,
                offset: CGSize(
                    width: bodySize.width * CGFloat(0.036 + motionSample.focus * 0.014),
                    height: -bodySize.height * CGFloat(0.012 + abs(rigSample.rightArmDegrees) / 280.0)
                ),
                shadowColor: shadowColor.opacity(0.14)
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.12, y: 0.14, width: 0.26, height: 0.36),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: -(0.05 + motionSample.focus * 0.02),
                    fallbackY: -(0.02 + abs(rigSample.leftArmDegrees) / 260.0),
                    anchorPose: leftShoulderAnchor,
                    blend: 0.82
                ),
                rotation: meshAnchorAdjustedRotation(
                    rigSample.leftArmDegrees * armScale,
                    anchorPose: leftShoulderAnchor,
                    rollWeight: 0.12,
                    pitchWeight: 0.05,
                    yawWeight: 0.08
                ),
                anchor: UnitPoint(x: 0.28, y: 0.3),
                scaleX: meshAnchorScaleFactor(leftShoulderAnchor?.scaleX, weight: 0.12),
                scaleY: meshAnchorScaleFactor(leftShoulderAnchor?.scaleY, weight: 0.14),
                opacity: 0.98,
                colorMultiply: .white,
                blur: 0,
                blendMode: .normal,
                offset: CGSize(
                    width: -bodySize.width * CGFloat(0.05 + motionSample.focus * 0.02),
                    height: -bodySize.height * CGFloat(0.02 + abs(rigSample.leftArmDegrees) / 260.0)
                ),
                shadowColor: shadowColor.opacity(0.14)
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.58, y: 0.05, width: 0.2, height: 0.26),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0.042 - rigSample.hairDrift * 0.5,
                    fallbackY: -(0.022 + motionSample.lift * 0.02),
                    anchorPose: headAnchor,
                    blend: 0.78
                ),
                rotation: -rigSample.hairFanDegrees * 0.82,
                anchor: UnitPoint(x: 0.74, y: 0.18),
                scaleX: CGFloat(1.0 + motionSample.trail * 0.06) * meshAnchorScaleFactor(headAnchor?.scaleX, weight: 0.06),
                scaleY: CGFloat(1.0 + rigSample.pulseBloom * 0.04) * meshAnchorScaleFactor(headAnchor?.scaleY, weight: 0.08),
                opacity: 0.62,
                colorMultiply: rimColor.opacity(0.9),
                blur: 1.4,
                blendMode: .screen,
                offset: CGSize(
                    width: bodySize.width * CGFloat(0.042 - rigSample.hairDrift * 0.5),
                    height: -bodySize.height * CGFloat(0.022 + motionSample.lift * 0.02)
                ),
                shadowColor: Color.clear
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.16, y: 0.06, width: 0.33, height: 0.28),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: -0.04 + rigSample.hairDrift,
                    fallbackY: -(0.02 + motionSample.lift * 0.02),
                    anchorPose: headAnchor,
                    blend: 0.78
                ),
                rotation: rigSample.hairFanDegrees * (motionSample.sway >= 0 ? 1 : -1),
                anchor: UnitPoint(x: 0.42, y: 0.18),
                scaleX: CGFloat(1.0 + motionSample.trail * 0.08) * meshAnchorScaleFactor(headAnchor?.scaleX, weight: 0.06),
                scaleY: CGFloat(1.0 + rigSample.pulseBloom * 0.05) * meshAnchorScaleFactor(headAnchor?.scaleY, weight: 0.08),
                opacity: 0.72,
                colorMultiply: rimColor.opacity(0.96),
                blur: 1.2,
                blendMode: .screen,
                offset: CGSize(
                    width: bodySize.width * CGFloat(-0.04 + rigSample.hairDrift),
                    height: -bodySize.height * CGFloat(0.02 + motionSample.lift * 0.02)
                ),
                shadowColor: Color.clear
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.32, y: 0.03, width: 0.28, height: 0.24),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: rigSample.headTurnDegrees / 160.0,
                    fallbackY: -(0.025 + motionSample.lift * 0.025),
                    anchorPose: headAnchor,
                    blend: 0.8
                ),
                rotation: meshAnchorAdjustedRotation(
                    rigSample.headTiltDegrees * faceScale,
                    anchorPose: headAnchor,
                    rollWeight: 0.12,
                    pitchWeight: 0.03,
                    yawWeight: 0.08
                ),
                anchor: UnitPoint(x: 0.5, y: 0.22),
                scaleX: meshAnchorScaleFactor(headAnchor?.scaleX, weight: 0.1),
                scaleY: meshAnchorScaleFactor(headAnchor?.scaleY, weight: 0.1),
                opacity: 1.0,
                colorMultiply: .white,
                blur: 0,
                blendMode: .normal,
                offset: CGSize(
                    width: bodySize.width * CGFloat(rigSample.headTurnDegrees / 160.0),
                    height: -bodySize.height * CGFloat(0.025 + motionSample.lift * 0.025)
                ),
                shadowColor: shadowColor.opacity(0.16)
            )

            performerFragment(
                url: primaryURL,
                crop: CGRect(x: 0.27, y: 0.17, width: 0.46, height: 0.34),
                size: bodySize,
                position: meshAnchorAdjustedPoint(
                    anchor: anchor,
                    fallbackX: rigSample.stanceOffsetX * 0.18,
                    fallbackY: -0.008,
                    anchorPose: coreAnchor,
                    blend: 0.76
                ),
                rotation: meshAnchorAdjustedRotation(
                    rigSample.torsoLeanDegrees * torsoScale,
                    anchorPose: coreAnchor,
                    rollWeight: 0.1,
                    pitchWeight: 0.04,
                    yawWeight: 0.03
                ),
                anchor: UnitPoint(x: 0.5, y: 0.36),
                scaleX: CGFloat(rigSample.bodyScaleX * 1.01) * meshAnchorScaleFactor(coreAnchor?.scaleX, weight: 0.16),
                scaleY: CGFloat(rigSample.bodyScaleY * 1.01) * meshAnchorScaleFactor(coreAnchor?.scaleY, weight: 0.16),
                opacity: 0.12 + rigSample.pulseBloom * 0.1,
                colorMultiply: rimColor.opacity(0.96),
                blur: 1.6,
                blendMode: .screen,
                offset: CGSize(
                    width: bodySize.width * CGFloat(rigSample.stanceOffsetX * 0.18),
                    height: -bodySize.height * 0.008 + meshAnchorDepthOffset(coreAnchor, weight: 0.016)
                ),
                shadowColor: Color.clear
            )
        }
    }

    @ViewBuilder
    private func meshMaterialFragments(anchor: CGPoint, rimColor: Color, shadowColor: Color, torsoScale: Double) -> some View {
        if let meshProfile, meshProfile.hasAuthoredMeshPanels {
            let bodyDiffuseURL = materialPack.bodyDiffuseURL ?? costumeBaseURL
            let bodyNormalURL = materialPack.bodyNormalURL ?? costumeGlowURL
            let detailDiffuseURL = materialPack.detailDiffuseURL ?? costumeAccentURL
            let detailNormalURL = materialPack.detailNormalURL ?? costumeGlowURL
            let tieDiffuseURL = materialPack.tieDiffuseURL ?? detailDiffuseURL
            let tieNormalURL = materialPack.tieNormalURL ?? detailNormalURL
            let skirtDiffuseURL = materialPack.skirtDiffuseURL ?? costumeBaseURL
            let skirtNormalURL = materialPack.skirtNormalURL ?? costumeGlowURL
            let skinDiffuseURL = materialPack.skinDiffuseURL ?? costumeNeutralURL
            let beltDiffuseURL = materialPack.beltDiffuseURL ?? detailDiffuseURL ?? costumeBaseURL
            let beltNormalURL = materialPack.beltNormalURL ?? detailNormalURL
            let ornamentDiffuseURL = materialPack.ornamentDiffuseURL ?? detailDiffuseURL ?? accentURL
            let chestDiffuseURL = materialPack.diffuseURL(for: .body) ?? bodyDiffuseURL
            let chestNormalURL = materialPack.highlightURL(for: .body) ?? bodyNormalURL
            let jacketDiffuseURL = materialPack.diffuseURL(for: .outer) ?? detailDiffuseURL
            let jacketNormalURL = materialPack.highlightURL(for: .outer) ?? detailNormalURL
            let sleeveDiffuseURL = materialPack.diffuseURL(for: .sleeve) ?? detailDiffuseURL
            let sleeveNormalURL = materialPack.highlightURL(for: .sleeve) ?? detailNormalURL
            let chestPanels = meshProfile.chestPanels
            let frontPanels = meshProfile.skirtFrontPanels
            let leftSkirtPanels = meshProfile.skirtLeftPanels
            let rightSkirtPanels = meshProfile.skirtRightPanels
            let leftJacketPanels = meshProfile.leftJacketPanels
            let rightJacketPanels = meshProfile.rightJacketPanels
            let sleevePanels = meshProfile.sleevePanels
            let ornamentPanels = meshProfile.sakuraPanels
            let tieBindPose = meshProfile.tiePanel?.bindPose
            let beltBindPose = meshProfile.beltPanel?.bindPose

            if let bodyDiffuseURL {
                performerFragment(
                    url: bodyDiffuseURL,
                    crop: CGRect(x: 0, y: 0, width: 1, height: 1),
                    size: CGSize(width: bodySize.width * 0.46, height: bodySize.height * 0.34),
                    position: CGPoint(x: anchor.x, y: anchor.y - bodySize.height * 0.1),
                    rotation: rigSample.torsoLeanDegrees * torsoScale,
                    anchor: UnitPoint(x: 0.5, y: 0.18),
                    scaleX: CGFloat(rigSample.bodyScaleX * 1.02),
                    scaleY: CGFloat(rigSample.bodyScaleY * 1.01),
                    opacity: 0.82,
                    colorMultiply: .white,
                    blur: 0.2,
                    blendMode: .multiply,
                    offset: CGSize(width: bodySize.width * CGFloat(rigSample.stanceOffsetX * 0.18), height: -bodySize.height * 0.008),
                    shadowColor: shadowColor.opacity(0.08)
                )
            }

            if let bodyNormalURL {
                performerFragment(
                    url: bodyNormalURL,
                    crop: CGRect(x: 0, y: 0, width: 1, height: 1),
                    size: CGSize(width: bodySize.width * 0.48, height: bodySize.height * 0.34),
                    position: CGPoint(x: anchor.x, y: anchor.y - bodySize.height * 0.1),
                    rotation: rigSample.torsoLeanDegrees * torsoScale,
                    anchor: UnitPoint(x: 0.5, y: 0.18),
                    scaleX: CGFloat(rigSample.bodyScaleX * 1.02),
                    scaleY: CGFloat(rigSample.bodyScaleY * 1.02),
                    opacity: 0.2 + rigSample.pulseBloom * 0.06,
                    colorMultiply: rimColor.opacity(0.94),
                    blur: 0.8,
                    blendMode: .screen,
                    offset: CGSize(width: bodySize.width * CGFloat(rigSample.stanceOffsetX * 0.16), height: -bodySize.height * 0.01),
                    shadowColor: Color.clear
                )
            }

            chestMeshFragments(
                panels: chestPanels,
                diffuseURL: chestDiffuseURL,
                highlightURL: chestNormalURL,
                anchor: anchor,
                rimColor: rimColor,
                shadowColor: shadowColor
            )

            if let skinDiffuseURL {
                performerFragment(
                    url: skinDiffuseURL,
                    crop: CGRect(x: 0.02, y: 0.0, width: 0.96, height: 1.0),
                    size: CGSize(width: bodySize.width * 0.18, height: bodySize.height * 0.38),
                    position: CGPoint(x: anchor.x - bodySize.width * 0.03, y: anchor.y + bodySize.height * 0.15),
                    rotation: rigSample.rightLegDegrees * 0.42,
                    anchor: UnitPoint(x: 0.5, y: 0.04),
                    scaleX: 1.0,
                    scaleY: CGFloat(1.0 + motionSample.lift * 0.05),
                    opacity: 0.18,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .overlay,
                    offset: CGSize(width: bodySize.width * 0.03, height: -bodySize.height * CGFloat(motionSample.lift * 0.01)),
                    shadowColor: Color.clear
                )

                performerFragment(
                    url: skinDiffuseURL,
                    crop: CGRect(x: 0.02, y: 0.0, width: 0.96, height: 1.0),
                    size: CGSize(width: bodySize.width * 0.18, height: bodySize.height * 0.38),
                    position: CGPoint(x: anchor.x + bodySize.width * 0.04, y: anchor.y + bodySize.height * 0.16),
                    rotation: rigSample.leftLegDegrees * 0.36,
                    anchor: UnitPoint(x: 0.5, y: 0.04),
                    scaleX: 1.0,
                    scaleY: CGFloat(0.98 + rigSample.bodyScaleY * 0.06),
                    opacity: 0.14,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .overlay,
                    offset: CGSize(width: -bodySize.width * 0.024, height: bodySize.height * 0.01),
                    shadowColor: Color.clear
                )
            }

            skirtMeshFragments(
                frontPanels: frontPanels,
                leftPanels: leftSkirtPanels,
                rightPanels: rightSkirtPanels,
                diffuseURL: skirtDiffuseURL,
                highlightURL: skirtNormalURL,
                anchor: anchor,
                rimColor: rimColor,
                shadowColor: shadowColor
            )

            jacketMeshFragments(
                leftPanels: leftJacketPanels,
                rightPanels: rightJacketPanels,
                diffuseURL: jacketDiffuseURL,
                highlightURL: jacketNormalURL,
                anchor: anchor,
                rimColor: rimColor,
                shadowColor: shadowColor
            )

            let tieSegmentCount = max(meshProfile.tieJoints.count, 1)
            if let tieDiffuseURL {
                ForEach(0..<tieSegmentCount, id: \.self) { segmentIndex in
                    let phase = panelPhase(index: segmentIndex, count: tieSegmentCount)
                    let position = bindAdjustedPoint(
                        anchor: anchor,
                        fallbackX: 0.004 + phase * 0.006,
                        fallbackY: -(0.12 - phase * 0.06),
                        bindPose: tieBindPose,
                        blend: 0.76
                    )
                    performerFragment(
                        url: tieDiffuseURL,
                        crop: CGRect(x: 0.18, y: 0.02 + phase * 0.72, width: 0.64, height: 0.2),
                        size: CGSize(
                            width: bodySize.width * CGFloat(0.07 + phase * 0.03) * bindScaleFactor(tieBindPose?.widthScale, weight: 0.18),
                            height: bodySize.height * CGFloat(0.08 + phase * 0.06) * bindScaleFactor(tieBindPose?.heightScale, weight: 0.2)
                        ),
                        position: position,
                        rotation: bindAdjustedRotation(
                            rigSample.torsoLeanDegrees * 0.28 + motionSample.sway * 5 + phase * 10,
                            bindPose: tieBindPose,
                            rollWeight: 0.16,
                            pitchWeight: 0.08,
                            yawWeight: 0.06
                        ),
                        anchor: UnitPoint(x: 0.5, y: 0.02),
                        scaleX: CGFloat(1.0 + motionSample.pulse * 0.03),
                        scaleY: CGFloat(1.0 + motionSample.lift * 0.04),
                        opacity: 0.86,
                        colorMultiply: .white,
                        blur: 0,
                        blendMode: .screen,
                        offset: CGSize(width: bodySize.width * CGFloat(motionSample.focus * 0.004), height: bodySize.height * CGFloat(phase * 0.012)),
                        shadowColor: shadowColor.opacity(0.08)
                    )
                }
            }

            if let tieNormalURL {
                let tiePosition = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0.008,
                    fallbackY: -0.07,
                    bindPose: tieBindPose,
                    blend: 0.72
                )
                performerFragment(
                    url: tieNormalURL,
                    crop: CGRect(x: 0.18, y: 0.02, width: 0.64, height: 0.92),
                    size: CGSize(
                        width: bodySize.width * 0.12 * bindScaleFactor(tieBindPose?.widthScale, weight: 0.16),
                        height: bodySize.height * 0.22 * bindScaleFactor(tieBindPose?.heightScale, weight: 0.18)
                    ),
                    position: tiePosition,
                    rotation: bindAdjustedRotation(
                        rigSample.torsoLeanDegrees * 0.28 + motionSample.sway * 4,
                        bindPose: tieBindPose,
                        rollWeight: 0.14,
                        pitchWeight: 0.08,
                        yawWeight: 0.06
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.02),
                    scaleX: CGFloat(1.0 + motionSample.pulse * 0.03),
                    scaleY: CGFloat(1.0 + motionSample.lift * 0.04),
                    opacity: 0.14,
                    colorMultiply: rimColor.opacity(0.84),
                    blur: 0.6,
                    blendMode: .screen,
                    shadowColor: Color.clear
                )
            }

            if let beltDiffuseURL {
                let beltPosition = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0,
                    fallbackY: 0.015,
                    bindPose: beltBindPose,
                    blend: 0.8
                )
                performerFragment(
                    url: beltDiffuseURL,
                    crop: CGRect(x: 0.04, y: 0.0, width: 0.92, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * 0.22 * bindScaleFactor(beltBindPose?.widthScale, weight: 0.2),
                        height: bodySize.height * 0.08 * bindScaleFactor(beltBindPose?.heightScale, weight: 0.14)
                    ),
                    position: beltPosition,
                    rotation: bindAdjustedRotation(
                        rigSample.hipRotationDegrees * 0.44,
                        bindPose: beltBindPose,
                        rollWeight: 0.16,
                        pitchWeight: 0.04,
                        yawWeight: 0.04
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.5),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * 0.22),
                    scaleY: 1.0,
                    opacity: 0.76,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .multiply,
                    shadowColor: shadowColor.opacity(0.08)
                )
            }

            if let beltNormalURL {
                let beltPosition = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0,
                    fallbackY: 0.014,
                    bindPose: beltBindPose,
                    blend: 0.8
                )
                performerFragment(
                    url: beltNormalURL,
                    crop: CGRect(x: 0.04, y: 0.0, width: 0.92, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * 0.22 * bindScaleFactor(beltBindPose?.widthScale, weight: 0.18),
                        height: bodySize.height * 0.08 * bindScaleFactor(beltBindPose?.heightScale, weight: 0.12)
                    ),
                    position: beltPosition,
                    rotation: bindAdjustedRotation(
                        rigSample.hipRotationDegrees * 0.44,
                        bindPose: beltBindPose,
                        rollWeight: 0.14,
                        pitchWeight: 0.04,
                        yawWeight: 0.04
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.5),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * 0.22),
                    scaleY: 1.0,
                    opacity: 0.14,
                    colorMultiply: rimColor.opacity(0.78),
                    blur: 0.6,
                    blendMode: .screen,
                    shadowColor: Color.clear
                )
            }

            sleeveMeshFragments(
                panels: sleevePanels,
                diffuseURL: sleeveDiffuseURL,
                highlightURL: sleeveNormalURL,
                anchor: anchor,
                rimColor: rimColor,
                shadowColor: shadowColor
            )

            sakuraMeshFragments(
                panels: ornamentPanels,
                diffuseURL: ornamentDiffuseURL,
                anchor: anchor,
                rimColor: rimColor
            )
        }
    }

    @ViewBuilder
    private func chestMeshFragments(
        panels: [NativePerformerMeshPanelDescriptor],
        diffuseURL: URL?,
        highlightURL: URL?,
        anchor: CGPoint,
        rimColor: Color,
        shadowColor: Color
    ) -> some View {
        if let diffuseURL {
            ForEach(panels) { panel in
                let direction = panel.side == .left ? -1.0 : 1.0
                let phase = panelPhase(index: panel.ordinal, count: panels.count)
                let position = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: direction * (0.05 + phase * 0.024),
                    fallbackY: -(0.115 - panel.liftBias * 0.012),
                    bindPose: panel.bindPose,
                    blend: 0.68
                )
                meshPanelFragment(
                    url: diffuseURL,
                    crop: CGRect(x: direction < 0 ? 0.12 : 0.52, y: 0.06, width: 0.18, height: 0.24),
                    size: CGSize(
                        width: bodySize.width * 0.14 * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.22),
                        height: bodySize.height * 0.18 * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.2)
                    ),
                    position: position,
                    rotation: bindAdjustedRotation(
                        rigSample.torsoLeanDegrees * (0.24 + panel.jointInfluence * 0.12)
                            + panel.swayBias * motionSample.sway * 8,
                        bindPose: panel.bindPose,
                        rollWeight: 0.1,
                        pitchWeight: 0.05,
                        yawWeight: 0.03
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.18),
                    scaleX: CGFloat(0.96 + rigSample.bodyScaleX * 0.04 + panel.spreadBias * 0.05) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.14),
                    scaleY: CGFloat(0.96 + rigSample.bodyScaleY * 0.04 + panel.liftBias * 0.04) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.16),
                    opacity: 0.22 + panel.controlInfluence * 0.18,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .overlay,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(width: bodySize.width * CGFloat(direction * phase * 0.006), height: bindDepthOffset(panel.bindPose, weight: 0.02)),
                    shadowColor: shadowColor.opacity(0.06)
                )
            }
        }

        if let highlightURL {
            ForEach(panels) { panel in
                let direction = panel.side == .left ? -1.0 : 1.0
                let phase = panelPhase(index: panel.ordinal, count: panels.count)
                let position = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: direction * (0.05 + phase * 0.024),
                    fallbackY: -(0.117 - panel.liftBias * 0.012),
                    bindPose: panel.bindPose,
                    blend: 0.68
                )
                meshPanelFragment(
                    url: highlightURL,
                    crop: CGRect(x: direction < 0 ? 0.12 : 0.52, y: 0.06, width: 0.18, height: 0.24),
                    size: CGSize(
                        width: bodySize.width * 0.14 * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.22),
                        height: bodySize.height * 0.18 * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.2)
                    ),
                    position: position,
                    rotation: bindAdjustedRotation(
                        rigSample.torsoLeanDegrees * (0.24 + panel.jointInfluence * 0.12)
                            + panel.swayBias * motionSample.sway * 8,
                        bindPose: panel.bindPose,
                        rollWeight: 0.1,
                        pitchWeight: 0.05,
                        yawWeight: 0.03
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.18),
                    scaleX: CGFloat(0.96 + rigSample.bodyScaleX * 0.04 + panel.spreadBias * 0.05) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.14),
                    scaleY: CGFloat(0.96 + rigSample.bodyScaleY * 0.04 + panel.liftBias * 0.04) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.16),
                    opacity: 0.08 + panel.shimmerBias * 0.14,
                    colorMultiply: rimColor.opacity(0.9),
                    blur: 0.6,
                    blendMode: .screen,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(width: bodySize.width * CGFloat(direction * phase * 0.006), height: bindDepthOffset(panel.bindPose, weight: 0.02)),
                    shadowColor: Color.clear
                )
            }
        }
    }

    @ViewBuilder
    private func skirtMeshFragments(
        frontPanels: [NativePerformerMeshPanelDescriptor],
        leftPanels: [NativePerformerMeshPanelDescriptor],
        rightPanels: [NativePerformerMeshPanelDescriptor],
        diffuseURL: URL?,
        highlightURL: URL?,
        anchor: CGPoint,
        rimColor: Color,
        shadowColor: Color
    ) -> some View {
        if let diffuseURL {
            ForEach(frontPanels) { panel in
                let phase = panelPhase(index: panel.ordinal, count: frontPanels.count)
                let position = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: (phase - 0.5) * 0.26,
                    fallbackY: 0.085 + phase * 0.02 - panel.liftBias * 0.012,
                    bindPose: panel.bindPose,
                    blend: 0.78
                )
                meshPanelFragment(
                    url: diffuseURL,
                    crop: CGRect(x: 0.08 + phase * 0.78, y: 0.0, width: 0.12, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * CGFloat(0.094 + panel.controlInfluence * 0.02) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.26),
                        height: bodySize.height * CGFloat(0.2 + panel.spreadBias * 0.06) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.28)
                    ),
                    position: position,
                    rotation: bindAdjustedRotation(
                        rigSample.hipRotationDegrees * (0.18 + panel.jointInfluence * 0.12)
                            + (phase - 0.5) * (14 + panel.spreadBias * 10)
                            + motionSample.sway * (6 + panel.controlInfluence * 12)
                            + panel.swayBias * 6,
                        bindPose: panel.bindPose,
                        rollWeight: 0.18,
                        pitchWeight: 0.08,
                        yawWeight: 0.05
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.02),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * (0.22 + panel.spreadBias * 0.18)) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.18),
                    scaleY: CGFloat(1.0 + rigSample.skirtFlare * (0.34 + panel.spreadBias * 0.24) + motionSample.lift * (0.03 + panel.liftBias * 0.05)) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.2),
                    opacity: 0.74 + panel.controlInfluence * 0.12,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .overlay,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(width: 0, height: bodySize.height * CGFloat(phase * 0.012 - panel.liftBias * 0.01) + bindDepthOffset(panel.bindPose, weight: 0.025)),
                    shadowColor: shadowColor.opacity(0.1)
                )
            }

            ForEach(leftPanels) { panel in
                let phase = panelPhase(index: panel.ordinal, count: leftPanels.count)
                let position = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: -(0.1 + phase * 0.1),
                    fallbackY: 0.08 + phase * 0.03 - panel.liftBias * 0.012,
                    bindPose: panel.bindPose,
                    blend: 0.82
                )
                meshPanelFragment(
                    url: diffuseURL,
                    crop: CGRect(x: 0.02 + phase * 0.32, y: 0.0, width: 0.08, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * CGFloat(0.108 + panel.controlInfluence * 0.02) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.24),
                        height: bodySize.height * CGFloat(0.19 + phase * 0.05 + panel.spreadBias * 0.05) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.3)
                    ),
                    position: position,
                    rotation: bindAdjustedRotation(
                        rigSample.hipRotationDegrees * (0.24 + panel.jointInfluence * 0.14)
                            - 8
                            - phase * (12 + panel.spreadBias * 10)
                            - motionSample.trail * (8 + panel.controlInfluence * 10)
                            + panel.swayBias * 8,
                        bindPose: panel.bindPose,
                        rollWeight: 0.18,
                        pitchWeight: 0.1,
                        yawWeight: 0.06
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.02),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * (0.26 + phase * 0.12 + panel.spreadBias * 0.1)) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.18),
                    scaleY: CGFloat(1.0 + rigSample.skirtFlare * (0.34 + phase * 0.18 + panel.liftBias * 0.1)) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.2),
                    opacity: 0.72 + panel.controlInfluence * 0.12,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .overlay,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(
                        width: -bodySize.width * CGFloat(phase * 0.016 + panel.spreadBias * 0.01),
                        height: bodySize.height * CGFloat(phase * 0.016 - motionSample.lift * (0.014 + panel.liftBias * 0.02)) + bindDepthOffset(panel.bindPose, weight: 0.025)
                    ),
                    shadowColor: shadowColor.opacity(0.1)
                )
            }

            ForEach(rightPanels) { panel in
                let phase = panelPhase(index: panel.ordinal, count: rightPanels.count)
                let position = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0.1 + phase * 0.1,
                    fallbackY: 0.08 + phase * 0.03 - panel.liftBias * 0.012,
                    bindPose: panel.bindPose,
                    blend: 0.82
                )
                meshPanelFragment(
                    url: diffuseURL,
                    crop: CGRect(x: 0.56 + phase * 0.32, y: 0.0, width: 0.08, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * CGFloat(0.108 + panel.controlInfluence * 0.02) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.24),
                        height: bodySize.height * CGFloat(0.19 + phase * 0.05 + panel.spreadBias * 0.05) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.3)
                    ),
                    position: position,
                    rotation: bindAdjustedRotation(
                        rigSample.hipRotationDegrees * (0.24 + panel.jointInfluence * 0.14)
                            + 8
                            + phase * (12 + panel.spreadBias * 10)
                            + motionSample.trail * (8 + panel.controlInfluence * 10)
                            + panel.swayBias * 8,
                        bindPose: panel.bindPose,
                        rollWeight: 0.18,
                        pitchWeight: 0.1,
                        yawWeight: 0.06
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.02),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * (0.26 + phase * 0.12 + panel.spreadBias * 0.1)) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.18),
                    scaleY: CGFloat(1.0 + rigSample.skirtFlare * (0.34 + phase * 0.18 + panel.liftBias * 0.1)) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.2),
                    opacity: 0.72 + panel.controlInfluence * 0.12,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .overlay,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(
                        width: bodySize.width * CGFloat(phase * 0.016 + panel.spreadBias * 0.01),
                        height: bodySize.height * CGFloat(phase * 0.016 - motionSample.lift * (0.014 + panel.liftBias * 0.02)) + bindDepthOffset(panel.bindPose, weight: 0.025)
                    ),
                    shadowColor: shadowColor.opacity(0.1)
                )
            }
        }

        if let highlightURL {
            ForEach(frontPanels) { panel in
                let phase = panelPhase(index: panel.ordinal, count: frontPanels.count)
                meshPanelFragment(
                    url: highlightURL,
                    crop: CGRect(x: 0.08 + phase * 0.78, y: 0.0, width: 0.12, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * CGFloat(0.094 + panel.controlInfluence * 0.02),
                        height: bodySize.height * CGFloat(0.2 + panel.spreadBias * 0.06)
                    ),
                    position: CGPoint(
                        x: anchor.x + bodySize.width * CGFloat((phase - 0.5) * 0.26),
                        y: anchor.y + bodySize.height * CGFloat(0.086 + phase * 0.02 - panel.liftBias * 0.012)
                    ),
                    rotation: rigSample.hipRotationDegrees * (0.18 + panel.jointInfluence * 0.12)
                        + (phase - 0.5) * (14 + panel.spreadBias * 10)
                        + motionSample.sway * (6 + panel.controlInfluence * 12)
                        + panel.swayBias * 6,
                    anchor: UnitPoint(x: 0.5, y: 0.02),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * (0.24 + panel.spreadBias * 0.18)),
                    scaleY: CGFloat(1.0 + rigSample.skirtFlare * (0.32 + panel.spreadBias * 0.22) + motionSample.lift * (0.02 + panel.liftBias * 0.04)),
                    opacity: 0.1 + panel.shimmerBias * 0.16,
                    colorMultiply: rimColor.opacity(0.88),
                    blur: 0.6,
                    blendMode: .screen,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(width: 0, height: bodySize.height * CGFloat(phase * 0.012 - panel.liftBias * 0.01)),
                    shadowColor: Color.clear
                )
            }
        }
    }

    @ViewBuilder
    private func jacketMeshFragments(
        leftPanels: [NativePerformerMeshPanelDescriptor],
        rightPanels: [NativePerformerMeshPanelDescriptor],
        diffuseURL: URL?,
        highlightURL: URL?,
        anchor: CGPoint,
        rimColor: Color,
        shadowColor: Color
    ) -> some View {
        if let diffuseURL {
            ForEach(leftPanels) { panel in
                let phase = panelPhase(index: panel.ordinal, count: leftPanels.count)
                let position = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: -(0.11 + phase * 0.08),
                    fallbackY: -(0.01 - phase * 0.04 + panel.liftBias * 0.01),
                    bindPose: panel.bindPose,
                    blend: 0.8
                )
                meshPanelFragment(
                    url: diffuseURL,
                    crop: CGRect(x: 0.06 + phase * 0.28, y: 0.0, width: 0.08, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * CGFloat(0.076 + panel.controlInfluence * 0.016) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.18),
                        height: bodySize.height * CGFloat(0.15 + phase * 0.04 + panel.spreadBias * 0.04) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.2)
                    ),
                    position: position,
                    rotation: bindAdjustedRotation(
                        rigSample.leftArmDegrees * (0.1 + panel.controlInfluence * 0.08)
                            - phase * (10 + panel.spreadBias * 8)
                            + motionSample.sway * (4 + panel.controlInfluence * 4),
                        bindPose: panel.bindPose,
                        rollWeight: 0.16,
                        pitchWeight: 0.08,
                        yawWeight: 0.08
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.04),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * (0.12 + panel.spreadBias * 0.1)) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.12),
                    scaleY: CGFloat(1.0 + rigSample.pulseBloom * (0.02 + panel.shimmerBias * 0.06)) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.14),
                    opacity: 0.68 + panel.shimmerBias * 0.12,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .screen,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(
                        width: -bodySize.width * CGFloat(phase * 0.01 + panel.spreadBias * 0.006),
                        height: bodySize.height * CGFloat(phase * 0.01 - panel.liftBias * 0.006) + bindDepthOffset(panel.bindPose, weight: 0.02)
                    ),
                    shadowColor: shadowColor.opacity(0.08)
                )
            }

            ForEach(rightPanels) { panel in
                let phase = panelPhase(index: panel.ordinal, count: rightPanels.count)
                let position = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: 0.11 + phase * 0.08,
                    fallbackY: -(0.01 - phase * 0.04 + panel.liftBias * 0.01),
                    bindPose: panel.bindPose,
                    blend: 0.8
                )
                meshPanelFragment(
                    url: diffuseURL,
                    crop: CGRect(x: 0.52 + phase * 0.28, y: 0.0, width: 0.08, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * CGFloat(0.076 + panel.controlInfluence * 0.016) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.18),
                        height: bodySize.height * CGFloat(0.15 + phase * 0.04 + panel.spreadBias * 0.04) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.2)
                    ),
                    position: position,
                    rotation: bindAdjustedRotation(
                        rigSample.rightArmDegrees * (0.1 + panel.controlInfluence * 0.08)
                            + phase * (10 + panel.spreadBias * 8)
                            + motionSample.sway * (4 + panel.controlInfluence * 4),
                        bindPose: panel.bindPose,
                        rollWeight: 0.16,
                        pitchWeight: 0.08,
                        yawWeight: 0.08
                    ),
                    anchor: UnitPoint(x: 0.5, y: 0.04),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * (0.12 + panel.spreadBias * 0.1)) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.12),
                    scaleY: CGFloat(1.0 + rigSample.pulseBloom * (0.02 + panel.shimmerBias * 0.06)) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.14),
                    opacity: 0.68 + panel.shimmerBias * 0.12,
                    colorMultiply: .white,
                    blur: 0,
                    blendMode: .screen,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(
                        width: bodySize.width * CGFloat(phase * 0.01 + panel.spreadBias * 0.006),
                        height: bodySize.height * CGFloat(phase * 0.01 - panel.liftBias * 0.006) + bindDepthOffset(panel.bindPose, weight: 0.02)
                    ),
                    shadowColor: shadowColor.opacity(0.08)
                )
            }
        }

        if let highlightURL {
            ForEach(leftPanels + rightPanels) { panel in
                let isLeft = panel.side == .left
                let panelSet = isLeft ? leftPanels : rightPanels
                let phase = panelPhase(index: panel.ordinal, count: panelSet.count)
                meshPanelFragment(
                    url: highlightURL,
                    crop: CGRect(x: isLeft ? (0.06 + phase * 0.28) : (0.52 + phase * 0.28), y: 0.0, width: 0.08, height: 1.0),
                    size: CGSize(
                        width: bodySize.width * CGFloat(0.076 + panel.controlInfluence * 0.016),
                        height: bodySize.height * CGFloat(0.15 + phase * 0.04 + panel.spreadBias * 0.04)
                    ),
                    position: CGPoint(
                        x: anchor.x + bodySize.width * CGFloat(isLeft ? -(0.11 + phase * 0.08) : (0.11 + phase * 0.08)),
                        y: anchor.y - bodySize.height * CGFloat(0.01 - phase * 0.04 + panel.liftBias * 0.01)
                    ),
                    rotation: (isLeft ? rigSample.leftArmDegrees : rigSample.rightArmDegrees) * (0.1 + panel.controlInfluence * 0.08)
                        + (isLeft ? -1 : 1) * phase * (10 + panel.spreadBias * 8)
                        + motionSample.sway * (4 + panel.controlInfluence * 4),
                    anchor: UnitPoint(x: 0.5, y: 0.04),
                    scaleX: CGFloat(1.0 + rigSample.skirtFlare * (0.12 + panel.spreadBias * 0.1)),
                    scaleY: CGFloat(1.0 + rigSample.pulseBloom * (0.02 + panel.shimmerBias * 0.06)),
                    opacity: 0.06 + panel.shimmerBias * 0.12,
                    colorMultiply: rimColor.opacity(0.82),
                    blur: 0.7,
                    blendMode: .screen,
                    panel: panel,
                    phase: phase,
                    offset: CGSize(
                        width: bodySize.width * CGFloat((isLeft ? -1 : 1) * (phase * 0.01 + panel.spreadBias * 0.006)),
                        height: bodySize.height * CGFloat(phase * 0.01 - panel.liftBias * 0.006)
                    ),
                    shadowColor: Color.clear
                )
            }
        }
    }

    @ViewBuilder
    private func sleeveMeshFragments(
        panels: [NativePerformerMeshPanelDescriptor],
        diffuseURL: URL?,
        highlightURL: URL?,
        anchor: CGPoint,
        rimColor: Color,
        shadowColor: Color
    ) -> some View {
        if let diffuseURL {
            ForEach(panels) { panel in
                sleevePanelFragment(
                    panel: panel,
                    panels: panels,
                    url: diffuseURL,
                    anchor: anchor,
                    colorMultiply: .white,
                    opacity: 0.66 + panel.controlInfluence * 0.14,
                    blur: 0,
                    blendMode: .screen,
                    shadowColor: shadowColor.opacity(0.08)
                )
            }
        }

        if let highlightURL {
            ForEach(panels) { panel in
                sleevePanelFragment(
                    panel: panel,
                    panels: panels,
                    url: highlightURL,
                    anchor: anchor,
                    colorMultiply: rimColor.opacity(0.84),
                    opacity: 0.06 + panel.shimmerBias * 0.14,
                    blur: 0.7,
                    blendMode: .screen,
                    shadowColor: Color.clear
                )
            }
        }
    }

    private func sleevePanelFragment(
        panel: NativePerformerMeshPanelDescriptor,
        panels: [NativePerformerMeshPanelDescriptor],
        url: URL,
        anchor: CGPoint,
        colorMultiply: Color,
        opacity: Double,
        blur: CGFloat,
        blendMode: BlendMode,
        shadowColor: Color
    ) -> some View {
        let isLeft = panel.side == .left
        let panelSet = panels.filter { $0.side == panel.side }
        let phase = panelPhase(index: panel.ordinal, count: panelSet.count)
        let crop = CGRect(x: isLeft ? 0.0 : 0.3, y: 0.0, width: 0.18, height: 0.34)
        let size = CGSize(
            width: bodySize.width * CGFloat(0.096 + panel.controlInfluence * 0.016) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.2),
            height: bodySize.height * CGFloat(0.11 + panel.spreadBias * 0.04) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.24)
        )
        let position = bindAdjustedPoint(
            anchor: anchor,
            fallbackX: isLeft ? -(0.19 + phase * 0.03) : (0.2 + phase * 0.02),
            fallbackY: -(0.04 + phase * 0.03 + panel.liftBias * 0.01),
            bindPose: panel.bindPose,
            blend: 0.84
        )
        let baseRotation = isLeft
            ? rigSample.leftArmDegrees * (0.62 + phase * 0.08 + panel.controlInfluence * 0.18)
            : rigSample.rightArmDegrees * (0.3 + phase * 0.08 + panel.controlInfluence * 0.18)
        let rotation = bindAdjustedRotation(
            baseRotation,
            bindPose: panel.bindPose,
            rollWeight: 0.16,
            pitchWeight: 0.08,
            yawWeight: 0.12
        )
        let scaleX = CGFloat(1.0 + motionSample.pulse * (0.02 + panel.controlInfluence * 0.03))
        let scaleY = CGFloat(1.0 + rigSample.pulseBloom * (0.02 + panel.shimmerBias * 0.04)) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.14)
        let offset = CGSize(
            width: bodySize.width * CGFloat(isLeft ? -(phase * 0.01 + panel.spreadBias * 0.008) : (phase * 0.012 + panel.spreadBias * 0.008)),
            height: -bodySize.height * CGFloat(phase * 0.008 + panel.liftBias * 0.008) + bindDepthOffset(panel.bindPose, weight: 0.02)
        )
        return meshPanelFragment(
            url: url,
            crop: crop,
            size: size,
            position: position,
            rotation: rotation,
            anchor: UnitPoint(x: 0.5, y: 0.12),
            scaleX: scaleX,
            scaleY: scaleY,
            opacity: opacity,
            colorMultiply: colorMultiply,
            blur: blur,
            blendMode: blendMode,
            panel: panel,
            phase: phase,
            offset: offset,
            shadowColor: shadowColor
        )
    }

    @ViewBuilder
    private func sakuraMeshFragments(
        panels: [NativePerformerMeshPanelDescriptor],
        diffuseURL: URL?,
        anchor: CGPoint,
        rimColor: Color
    ) -> some View {
        if let diffuseURL {
            ForEach(panels) { panel in
                let phase = panelPhase(index: panel.ordinal, count: panels.count)
                let direction = panel.side == .left ? -1.0 : 1.0
                let position = bindAdjustedPoint(
                    anchor: anchor,
                    fallbackX: direction * (0.08 + phase * 0.04 + panel.spreadBias * 0.02),
                    fallbackY: 0.2 + sin(elapsed * (1.2 + panel.controlInfluence * 0.4) + phase * 2.4) * (0.016 + panel.liftBias * 0.02),
                    bindPose: panel.bindPose,
                    blend: 0.86
                )
                NativeArtworkSurface(
                    url: diffuseURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.08 + rigSample.pulseBloom * 0.06 + panel.shimmerBias * 0.08
                )
                .frame(
                    width: bodySize.width * CGFloat(0.05 + panel.spreadBias * 0.03) * bindScaleFactor(panel.bindPose?.widthScale, weight: 0.08),
                    height: bodySize.width * CGFloat(0.05 + panel.spreadBias * 0.03) * bindScaleFactor(panel.bindPose?.heightScale, weight: 0.08)
                )
                .rotationEffect(.degrees((elapsed * (18 + panel.controlInfluence * 12) + phase * 90) * direction))
                .position(position)
                .colorMultiply(rimColor.opacity(0.92))
                .blendMode(.plusLighter)
            }
        }
    }

    @ViewBuilder
    private func costumeFragments(anchor: CGPoint, rimColor: Color) -> some View {
        if let costumeBaseURL, costumeProfile?.hasRole(.body) != false {
            performerFragment(
                url: costumeBaseURL,
                crop: CGRect(x: 0.27, y: 0.18, width: 0.44, height: 0.34),
                size: bodySize,
                position: anchor,
                rotation: rigSample.torsoLeanDegrees,
                anchor: UnitPoint(x: 0.5, y: 0.36),
                scaleX: CGFloat(rigSample.bodyScaleX),
                scaleY: CGFloat(rigSample.bodyScaleY),
                opacity: 0.16,
                colorMultiply: .white,
                blur: 0,
                blendMode: .overlay,
                shadowColor: Color.clear
            )
        }

        if let costumeBaseURL, costumeProfile?.hasRole(.skirt) != false {
            performerFragment(
                url: costumeBaseURL,
                crop: CGRect(x: 0.29, y: 0.38, width: 0.42, height: 0.2),
                size: bodySize,
                position: anchor,
                rotation: rigSample.hipRotationDegrees,
                anchor: UnitPoint(x: 0.5, y: 0.45),
                scaleX: CGFloat(1.0 + rigSample.skirtFlare * 1.06),
                scaleY: CGFloat(1.0 + rigSample.skirtFlare * 0.36),
                opacity: 0.22,
                colorMultiply: .white,
                blur: 0,
                blendMode: .softLight,
                shadowColor: Color.clear
            )
        }

        if let costumeGlowURL, costumeProfile?.hasRole(.sleeve) == true {
            performerFragment(
                url: costumeGlowURL,
                crop: CGRect(x: 0.12, y: 0.14, width: 0.26, height: 0.36),
                size: bodySize,
                position: anchor,
                rotation: rigSample.leftArmDegrees,
                anchor: UnitPoint(x: 0.28, y: 0.3),
                scaleX: 1.0,
                scaleY: 1.0,
                opacity: 0.18,
                colorMultiply: rimColor,
                blur: 0.8,
                blendMode: .screen,
                offset: CGSize(
                    width: -bodySize.width * CGFloat(0.05 + motionSample.focus * 0.02),
                    height: -bodySize.height * CGFloat(0.02 + abs(rigSample.leftArmDegrees) / 260.0)
                ),
                shadowColor: Color.clear
            )

            performerFragment(
                url: costumeGlowURL,
                crop: CGRect(x: 0.57, y: 0.12, width: 0.18, height: 0.34),
                size: bodySize,
                position: anchor,
                rotation: rigSample.rightArmDegrees * 0.48 + rigSample.shoulderTiltDegrees * 0.2,
                anchor: UnitPoint(x: 0.72, y: 0.28),
                scaleX: 1.0,
                scaleY: 1.0,
                opacity: 0.16,
                colorMultiply: rimColor.opacity(0.92),
                blur: 0.8,
                blendMode: .screen,
                offset: CGSize(
                    width: bodySize.width * CGFloat(0.036 + motionSample.focus * 0.014),
                    height: -bodySize.height * CGFloat(0.012 + abs(rigSample.rightArmDegrees) / 280.0)
                ),
                shadowColor: Color.clear
            )
        }

        if let costumeNeutralURL, costumeProfile?.hasRole(.legs) == true {
            performerFragment(
                url: costumeNeutralURL,
                crop: CGRect(x: 0.34, y: 0.54, width: 0.18, height: 0.4),
                size: bodySize,
                position: anchor,
                rotation: rigSample.rightLegDegrees,
                anchor: UnitPoint(x: 0.46, y: 0.56),
                scaleX: CGFloat(rigSample.bodyScaleX),
                scaleY: CGFloat(1.0 + motionSample.lift * 0.04),
                opacity: 0.14,
                colorMultiply: .white,
                blur: 0,
                blendMode: .overlay,
                offset: CGSize(width: bodySize.width * 0.018, height: -bodySize.height * CGFloat(motionSample.lift * 0.02)),
                shadowColor: Color.clear
            )

            performerFragment(
                url: costumeGlowURL ?? costumeNeutralURL,
                crop: CGRect(x: 0.5, y: 0.54, width: 0.18, height: 0.38),
                size: bodySize,
                position: anchor,
                rotation: rigSample.leftLegDegrees,
                anchor: UnitPoint(x: 0.58, y: 0.56),
                scaleX: CGFloat(rigSample.bodyScaleX),
                scaleY: CGFloat(0.98 + rigSample.bodyScaleY * 0.04),
                opacity: 0.1,
                colorMultiply: rimColor.opacity(0.88),
                blur: 0.4,
                blendMode: .screen,
                offset: CGSize(width: -bodySize.width * 0.014, height: bodySize.height * 0.02),
                shadowColor: Color.clear
            )
        }

        if let costumeAccentURL, costumeProfile?.hasRole(.accent) != false {
            performerFragment(
                url: costumeAccentURL,
                crop: CGRect(x: 0.455, y: 0.24, width: 0.085, height: 0.18),
                size: bodySize,
                position: anchor,
                rotation: rigSample.torsoLeanDegrees * 0.34 + rigSample.shoulderTiltDegrees * 0.18,
                anchor: UnitPoint(x: 0.5, y: 0.24),
                scaleX: CGFloat(1.0 + motionSample.pulse * 0.03),
                scaleY: CGFloat(1.0 + motionSample.lift * 0.02),
                opacity: 0.78,
                colorMultiply: .white,
                blur: 0,
                blendMode: .screen,
                offset: CGSize(width: bodySize.width * 0.006, height: -bodySize.height * 0.012),
                shadowColor: Color.clear
            )

            performerFragment(
                url: costumeAccentURL,
                crop: CGRect(x: 0.3, y: 0.42, width: 0.16, height: 0.06),
                size: bodySize,
                position: anchor,
                rotation: rigSample.hipRotationDegrees,
                anchor: UnitPoint(x: 0.38, y: 0.45),
                scaleX: CGFloat(1.0 + rigSample.skirtFlare * 0.4),
                scaleY: 1.0,
                opacity: 0.42,
                colorMultiply: rimColor.opacity(0.88),
                blur: 0.6,
                blendMode: .screen,
                shadowColor: Color.clear
            )
        }
    }

    private func panelPhase(index: Int?, count: Int) -> Double {
        guard count > 1 else {
            return 0.5
        }
        if let index {
            let clamped = min(max(index - 1, 0), count - 1)
            return Double(clamped) / Double(count - 1)
        }
        return 0.5
    }

    private func bindAdjustedPoint(
        anchor: CGPoint,
        fallbackX: Double,
        fallbackY: Double,
        bindPose: NativePerformerMeshBindPose?,
        blend: Double
    ) -> CGPoint {
        guard let bindPose else {
            return CGPoint(
                x: anchor.x + bodySize.width * CGFloat(fallbackX),
                y: anchor.y + bodySize.height * CGFloat(fallbackY)
            )
        }

        let resolvedX = fallbackX * (1.0 - blend) + bindPose.offsetX * blend
        let resolvedY = fallbackY * (1.0 - blend) + bindPose.offsetY * blend
        return CGPoint(
            x: anchor.x + bodySize.width * CGFloat(resolvedX),
            y: anchor.y + bodySize.height * CGFloat(resolvedY)
        )
    }

    private func bindAdjustedRotation(
        _ base: Double,
        bindPose: NativePerformerMeshBindPose?,
        rollWeight: Double,
        pitchWeight: Double,
        yawWeight: Double
    ) -> Double {
        guard let bindPose else {
            return base
        }
        return base
            + bindPose.rollDegrees * rollWeight
            + bindPose.pitchDegrees * pitchWeight
            + bindPose.yawDegrees * yawWeight
    }

    private func bindScaleFactor(_ bindScale: Double?, weight: Double) -> CGFloat {
        guard let bindScale else {
            return 1.0
        }
        return CGFloat(max(0.72, 1.0 + (bindScale - 1.0) * weight))
    }

    private func meshAnchorAdjustedPoint(
        anchor: CGPoint,
        fallbackX: Double,
        fallbackY: Double,
        anchorPose: NativePerformerMeshAnchorPose?,
        blend: Double
    ) -> CGPoint {
        guard let anchorPose else {
            return CGPoint(
                x: anchor.x + bodySize.width * CGFloat(fallbackX),
                y: anchor.y + bodySize.height * CGFloat(fallbackY)
            )
        }

        let resolvedX = fallbackX * (1.0 - blend) + anchorPose.offsetX * blend
        let resolvedY = fallbackY * (1.0 - blend) + anchorPose.offsetY * blend
        return CGPoint(
            x: anchor.x + bodySize.width * CGFloat(resolvedX),
            y: anchor.y + bodySize.height * CGFloat(resolvedY)
        )
    }

    private func meshAnchorAdjustedRotation(
        _ base: Double,
        anchorPose: NativePerformerMeshAnchorPose?,
        rollWeight: Double,
        pitchWeight: Double,
        yawWeight: Double
    ) -> Double {
        guard let anchorPose else {
            return base
        }
        return base
            + anchorPose.rollDegrees * rollWeight
            + anchorPose.pitchDegrees * pitchWeight
            + anchorPose.yawDegrees * yawWeight
    }

    private func meshAnchorScaleFactor(_ meshScale: Double?, weight: Double) -> CGFloat {
        guard let meshScale else {
            return 1.0
        }
        return CGFloat(max(0.74, 1.0 + (meshScale - 1.0) * weight))
    }

    private func meshAnchorDepthOffset(_ anchorPose: NativePerformerMeshAnchorPose?, weight: Double) -> CGFloat {
        guard let anchorPose else {
            return 0
        }
        return bodySize.height * CGFloat(anchorPose.depth * weight)
    }

    private func bindDepthOffset(_ bindPose: NativePerformerMeshBindPose?, weight: Double) -> CGFloat {
        guard let bindPose else {
            return 0
        }
        return bodySize.height * CGFloat(bindPose.depth * weight)
    }

    @ViewBuilder
    private func actualMeshPlaybackFragments(anchor: CGPoint, rimColor: Color, shadowColor: Color) -> some View {
        if let meshProfile, meshProfile.hasRenderableActualMeshPlayback {
            ForEach(meshProfile.renderPlaybackMeshes) { mesh in
                let position = actualMeshPlaybackPosition(for: mesh, anchor: anchor)
                let size = actualMeshPlaybackSize(for: mesh)
                let rotation = actualMeshPlaybackRotation(for: mesh)
                let blendMode: BlendMode = mesh.isEffectLayer ? .screen : .normal
                let opacity = actualMeshPlaybackOpacity(for: mesh)
                let phase = Double(mesh.layerIndex) * 0.11

                actualMeshFragment(
                    url: actualMeshDiffuseURL(for: mesh),
                    mesh: mesh,
                    size: size,
                    position: position,
                    rotation: rotation,
                    opacity: opacity,
                    colorMultiply: actualMeshColor(for: mesh, rimColor: rimColor),
                    blur: mesh.isEffectLayer ? 0.8 : 0,
                    blendMode: blendMode,
                    phase: phase,
                    shadowColor: mesh.isEffectLayer ? Color.clear : shadowColor.opacity(0.12)
                )

                if let highlightURL = actualMeshHighlightURL(for: mesh) {
                    actualMeshFragment(
                        url: highlightURL,
                        mesh: mesh,
                        size: size,
                        position: position,
                        rotation: rotation,
                        opacity: mesh.isEffectLayer ? 0.16 : 0.1,
                        colorMultiply: rimColor.opacity(mesh.isEffectLayer ? 0.92 : 0.76),
                        blur: mesh.isEffectLayer ? 1.0 : 0.55,
                        blendMode: .screen,
                        phase: phase,
                        shadowColor: Color.clear
                    )
                }
            }
        }
    }

    private func actualMeshPlaybackPosition(for mesh: NativePerformerActualMeshGeometry, anchor: CGPoint) -> CGPoint {
        let anchorPose = actualMeshAnchorPose(for: mesh)
        let fallbackX = mesh.centerXNormalized * actualMeshHorizontalWeight(for: mesh)
        let fallbackY = mesh.centerYNormalized * actualMeshVerticalWeight(for: mesh)
        return meshAnchorAdjustedPoint(
            anchor: anchor,
            fallbackX: fallbackX,
            fallbackY: fallbackY,
            anchorPose: anchorPose,
            blend: actualMeshAnchorBlend(for: mesh)
        )
    }

    private func actualMeshPlaybackSize(for mesh: NativePerformerActualMeshGeometry) -> CGSize {
        let widthScale = max(0.05, mesh.widthNormalized * actualMeshWidthWeight(for: mesh))
        let heightScale = max(0.05, mesh.heightNormalized * actualMeshHeightWeight(for: mesh))
        return CGSize(
            width: bodySize.width * widthScale,
            height: bodySize.height * heightScale
        )
    }

    private func actualMeshPlaybackRotation(for mesh: NativePerformerActualMeshGeometry) -> Double {
        let anchorPose = actualMeshAnchorPose(for: mesh)
        let lower = mesh.name.lowercased()
        if mesh.isHeadAccessory {
            let tailSwing = lower.contains("tail") ? rigSample.hairFanDegrees * 0.78 : 0
            let ribbonPulse = lower.contains("ribbon") ? rigSample.ornamentPulse * 12.0 : 0
            let turnWeight = lower.contains("front") ? 0.18 : (lower.contains("back") ? 0.32 : 0.22)
            return meshAnchorAdjustedRotation(
                tailSwing
                    + rigSample.headTurnDegrees * turnWeight
                    + rigSample.headTiltDegrees * 0.14
                    + motionSample.trail * 6.0
                    + ribbonPulse,
                anchorPose: anchorPose,
                rollWeight: 0.22,
                pitchWeight: 0.08,
                yawWeight: 0.14
            )
        }
        switch mesh.role {
        case .body, .outer, .underlay:
            return meshAnchorAdjustedRotation(
                rigSample.torsoLeanDegrees * 0.32 + rigSample.torsoTwistDegrees * 0.24,
                anchorPose: anchorPose,
                rollWeight: 0.12,
                pitchWeight: 0.05,
                yawWeight: 0.05
            )
        case .skirt, .belt:
            return meshAnchorAdjustedRotation(
                rigSample.hipRotationDegrees * 0.4 + motionSample.sway * 5.0 + rigSample.skirtWave * 14.0,
                anchorPose: anchorPose,
                rollWeight: 0.14,
                pitchWeight: 0.05,
                yawWeight: 0.04
            )
        case .tie:
            return meshAnchorAdjustedRotation(
                rigSample.torsoLeanDegrees * 0.18 + motionSample.sway * 7.0 + rigSample.tieSwingDegrees,
                anchorPose: anchorPose,
                rollWeight: 0.16,
                pitchWeight: 0.06,
                yawWeight: 0.04
            )
        case .sleeve:
            let lead = mesh.centerXNormalized >= 0 ? rigSample.rightArmDegrees : rigSample.leftArmDegrees
            return meshAnchorAdjustedRotation(
                lead * 0.36 + motionSample.trail * 6.0,
                anchorPose: anchorPose,
                rollWeight: 0.18,
                pitchWeight: 0.08,
                yawWeight: 0.08
            )
        case .legs:
            let lead = lower.contains("tight") || lower.contains("short") || mesh.centerXNormalized < 0
                ? rigSample.leftLegDegrees
                : rigSample.rightLegDegrees
            return meshAnchorAdjustedRotation(
                lead * 0.28 + motionSample.sway * 4.0,
                anchorPose: anchorPose,
                rollWeight: 0.16,
                pitchWeight: 0.08,
                yawWeight: 0.05
            )
        case .ornament, .effect:
            return meshAnchorAdjustedRotation(
                motionSample.pulse * 14.0 + motionSample.sway * 4.0 + rigSample.ornamentPulse * 18.0,
                anchorPose: anchorPose,
                rollWeight: 0.1,
                pitchWeight: 0.04,
                yawWeight: 0.03
            )
        }
    }

    private func actualMeshAnchorPose(for mesh: NativePerformerActualMeshGeometry) -> NativePerformerMeshAnchorPose? {
        guard let meshProfile else {
            return nil
        }
        if mesh.isHeadAccessory {
            return meshProfile.anchorPose(for: .head) ?? meshProfile.anchorPose(for: .core)
        }
        switch mesh.role {
        case .body, .outer, .underlay, .tie, .belt, .ornament, .effect, .skirt:
            return meshProfile.anchorPose(for: .core)
        case .sleeve:
            return mesh.centerXNormalized >= 0
                ? meshProfile.anchorPose(for: .rightShoulder)
                : meshProfile.anchorPose(for: .leftShoulder)
        case .legs:
            return mesh.centerXNormalized >= 0
                ? meshProfile.anchorPose(for: .rightLeg)
                : meshProfile.anchorPose(for: .leftLeg)
        }
    }

    private func actualMeshDiffuseURL(for mesh: NativePerformerActualMeshGeometry) -> URL? {
        if mesh.isHeadAccessory {
            return materialPack.directTextureURL(materialIndex: mesh.materialIndex)
                ?? materialPack.detailDiffuseURL
                ?? materialPack.bodyDiffuseURL
        }
        switch mesh.role {
        case .body:
            return materialPack.bodyDiffuseURL ?? costumeBaseURL ?? primaryURL
        case .outer, .underlay:
            return materialPack.detailDiffuseURL ?? materialPack.bodyDiffuseURL ?? costumeBaseURL ?? primaryURL
        case .skirt:
            return materialPack.skirtDiffuseURL ?? materialPack.detailDiffuseURL ?? costumeBaseURL
        case .tie:
            return materialPack.tieDiffuseURL ?? materialPack.detailDiffuseURL ?? costumeAccentURL ?? costumeBaseURL
        case .sleeve:
            return materialPack.detailDiffuseURL ?? materialPack.bodyDiffuseURL ?? costumeBaseURL
        case .belt:
            return materialPack.beltDiffuseURL ?? materialPack.detailDiffuseURL ?? costumeAccentURL
        case .legs:
            return materialPack.bodyDiffuseURL ?? materialPack.skinDiffuseURL ?? costumeNeutralURL
        case .ornament:
            return materialPack.ornamentDiffuseURL ?? costumeAccentURL ?? accentURL
        case .effect:
            return materialPack.detailDiffuseURL ?? accentURL ?? costumeAccentURL
        }
    }

    private func actualMeshHighlightURL(for mesh: NativePerformerActualMeshGeometry) -> URL? {
        if mesh.isHeadAccessory {
            return nil
        }
        switch mesh.role {
        case .body:
            return materialPack.bodyNormalURL ?? materialPack.detailNormalURL
        case .outer, .underlay:
            return materialPack.detailNormalURL ?? materialPack.bodyNormalURL
        case .skirt:
            return materialPack.skirtNormalURL ?? materialPack.detailNormalURL
        case .tie:
            return materialPack.tieNormalURL ?? materialPack.detailNormalURL
        case .sleeve:
            return materialPack.detailNormalURL ?? materialPack.bodyNormalURL
        case .belt:
            return materialPack.beltNormalURL ?? materialPack.detailNormalURL
        case .legs:
            return materialPack.bodyNormalURL ?? materialPack.detailNormalURL
        case .ornament:
            return materialPack.detailNormalURL ?? materialPack.tieNormalURL
        case .effect:
            return materialPack.detailNormalURL ?? materialPack.bodyNormalURL
        }
    }

    private func actualMeshColor(for mesh: NativePerformerActualMeshGeometry, rimColor: Color) -> Color {
        if mesh.isEffectLayer {
            return rimColor.opacity(0.94)
        }
        return .white
    }

    private func actualMeshPlaybackOpacity(for mesh: NativePerformerActualMeshGeometry) -> Double {
        if mesh.isEffectLayer {
            return 0.16 + motionSample.energy * 0.12 + rigSample.pulseBloom * 0.08
        }
        if mesh.isHeadAccessory {
            let baseOpacity = mesh.name.lowercased().contains("tail") ? 0.9 : 0.82
            return min(1.0, baseOpacity + Double(mesh.bandCount) * 0.01 + rigSample.pulseBloom * 0.04)
        }
        switch mesh.role {
        case .body, .outer, .underlay:
            return mesh.bandCount > 0 ? 0.84 : 0.52
        case .skirt:
            return mesh.bandCount > 0 ? 0.9 : 0.56
        case .tie:
            return mesh.bandCount > 0 ? 0.88 : 0.5
        case .sleeve:
            return mesh.bandCount > 0 ? 0.82 : 0.48
        case .belt:
            return mesh.bandCount > 0 ? 0.78 : 0.44
        case .legs:
            return mesh.bandCount > 0 ? 0.76 : 0.42
        case .ornament:
            return mesh.bandCount > 0 ? 0.54 : 0.28
        case .effect:
            return 0.2
        }
    }

    private func actualMeshHorizontalWeight(for mesh: NativePerformerActualMeshGeometry) -> Double {
        if mesh.isHeadAccessory {
            return mesh.name.lowercased().contains("tail") ? 0.38 : 0.22
        }
        switch mesh.role {
        case .sleeve, .legs:
            return 0.9
        case .skirt:
            return 0.52
        case .ornament, .effect:
            return 0.46
        default:
            return 0.42
        }
    }

    private func actualMeshVerticalWeight(for mesh: NativePerformerActualMeshGeometry) -> Double {
        if mesh.isHeadAccessory {
            return mesh.name.lowercased().contains("tail") ? 0.34 : 0.2
        }
        switch mesh.role {
        case .legs:
            return 0.94
        case .skirt, .belt:
            return 0.78
        case .sleeve:
            return 0.72
        case .ornament, .effect:
            return 0.62
        default:
            return 0.68
        }
    }

    private func actualMeshWidthWeight(for mesh: NativePerformerActualMeshGeometry) -> CGFloat {
        if mesh.isHeadAccessory {
            return mesh.name.lowercased().contains("tail") ? 0.92 : 0.52
        }
        switch mesh.role {
        case .sleeve:
            return 0.62
        case .skirt:
            return 0.74
        case .ornament, .effect:
            return 0.5
        default:
            return 0.7
        }
    }

    private func actualMeshHeightWeight(for mesh: NativePerformerActualMeshGeometry) -> CGFloat {
        if mesh.isHeadAccessory {
            return mesh.name.lowercased().contains("tail") ? 0.76 : 0.34
        }
        switch mesh.role {
        case .legs:
            return 0.92
        case .sleeve:
            return 0.68
        case .ornament, .effect:
            return 0.52
        default:
            return 0.78
        }
    }

    private func actualMeshAnchorBlend(for mesh: NativePerformerActualMeshGeometry) -> Double {
        if mesh.isHeadAccessory {
            return 0.56
        }
        switch mesh.role {
        case .sleeve, .legs:
            return 0.42
        case .body, .outer, .underlay:
            return 0.26
        case .skirt, .belt, .tie:
            return 0.3
        case .ornament, .effect:
            return 0.2
        }
    }

    private func actualMeshAnchorPose(
        for mesh: NativePerformerActualMeshGeometry,
        verticalProgress: Double? = nil
    ) -> NativePerformerMeshAnchorPose? {
        if mesh.isHeadAccessory {
            return meshProfile?.anchorPose(for: .head) ?? meshProfile?.anchorPose(for: .core)
        }
        guard meshProfile?.hasAnchoredSkeleton == true else {
            return nil
        }

        let resolvedVertical = max(0, min(1, verticalProgress ?? Double(mesh.uvBounds.midY)))
        let role: NativePerformerMeshAnchorRole

        switch mesh.role {
        case .body, .outer, .underlay:
            if resolvedVertical < 0.18 {
                role = .head
            } else if resolvedVertical < 0.42 {
                role = mesh.centerXNormalized >= 0 ? .rightShoulder : .leftShoulder
            } else if resolvedVertical > 0.82 {
                role = mesh.centerXNormalized >= 0 ? .rightLeg : .leftLeg
            } else {
                role = .core
            }
        case .skirt, .belt:
            role = resolvedVertical > 0.38
                ? (mesh.centerXNormalized >= 0 ? .rightLeg : .leftLeg)
                : .core
        case .tie:
            role = resolvedVertical < 0.26 ? .head : .core
        case .sleeve:
            role = mesh.centerXNormalized >= 0 ? .rightShoulder : .leftShoulder
        case .legs:
            role = mesh.centerXNormalized >= 0 ? .rightLeg : .leftLeg
        case .ornament, .effect:
            if resolvedVertical < 0.34 {
                role = mesh.centerXNormalized >= 0 ? .rightShoulder : .leftShoulder
            } else if resolvedVertical > 0.78 {
                role = mesh.centerXNormalized >= 0 ? .rightLeg : .leftLeg
            } else {
                role = .core
            }
        }

        return meshProfile?.anchorPose(for: role) ?? meshProfile?.anchorPose(for: .core)
    }

    private struct ActualMeshBandTransform {
        let offset: CGSize
        let rotationDegrees: Double
        let scaleX: CGFloat
        let scaleY: CGFloat
        let opacityWeight: Double
    }

    @ViewBuilder
    private func actualMeshFragment(
        url: URL?,
        mesh: NativePerformerActualMeshGeometry,
        size: CGSize,
        position: CGPoint,
        rotation: Double,
        opacity: Double,
        colorMultiply: Color,
        blur: CGFloat,
        blendMode: BlendMode,
        phase: Double,
        shadowColor: Color
    ) -> some View {
        if let url {
            if mesh.deformationBands.isEmpty {
                NativeArtworkSurface(
                    url: url,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: opacity,
                    contentMode: .fit
                )
                .frame(width: size.width, height: size.height)
                .mask(
                    NativeMeshPolygonShape(points: actualMeshMaskPoints(for: mesh, phase: phase))
                        .frame(width: size.width * mesh.uvBounds.width, height: size.height * mesh.uvBounds.height)
                        .offset(
                            x: size.width * (mesh.uvBounds.midX - 0.5),
                            y: size.height * (mesh.uvBounds.midY - 0.5)
                        )
                )
                .rotationEffect(.degrees(rotation))
                .position(position)
                .colorMultiply(colorMultiply)
                .blur(radius: blur)
                .shadow(color: shadowColor, radius: blur > 0 ? 12 : 6, y: 8)
                .blendMode(blendMode)
            } else {
                ForEach(mesh.deformationBands) { band in
                    let transform = actualMeshBandTransform(for: mesh, band: band, phase: phase)
                    NativeArtworkSurface(
                        url: url,
                        fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                        opacity: opacity * transform.opacityWeight,
                        contentMode: .fit
                    )
                    .frame(width: size.width, height: size.height)
                    .mask(
                        NativeMeshPolygonShape(points: actualMeshBandMaskPoints(for: band, in: mesh, phase: phase))
                            .frame(width: size.width * band.uvBounds.width, height: size.height * band.uvBounds.height)
                            .offset(
                                x: size.width * (band.uvBounds.midX - 0.5),
                                y: size.height * (band.uvBounds.midY - 0.5)
                            )
                    )
                    .scaleEffect(
                        x: transform.scaleX,
                        y: transform.scaleY,
                        anchor: UnitPoint(x: band.uvBounds.midX, y: band.uvBounds.midY)
                    )
                    .rotationEffect(
                        .degrees(rotation + transform.rotationDegrees),
                        anchor: UnitPoint(x: band.uvBounds.midX, y: band.uvBounds.midY)
                    )
                    .offset(transform.offset)
                    .position(position)
                    .colorMultiply(colorMultiply)
                    .blur(radius: blur)
                    .shadow(color: shadowColor, radius: blur > 0 ? 12 : 6, y: 8)
                    .blendMode(blendMode)
                }
            }
        }
    }

    private func actualMeshMaskPoints(for mesh: NativePerformerActualMeshGeometry, phase: Double) -> [CGPoint] {
        let directSway: Double
        let directLift: Double
        let directTrail: Double
        let directPulse: Double
        let anchorPose = actualMeshAnchorPose(for: mesh)
        let anchorBlend = actualMeshAnchorBlend(for: mesh)
        let anchorSway = CGFloat((anchorPose?.yawDegrees ?? 0) / 360.0 * anchorBlend)
        let anchorLift = CGFloat((anchorPose?.offsetY ?? 0) * 0.06 * anchorBlend)
        let anchorRoll = CGFloat((anchorPose?.rollDegrees ?? 0) / 520.0 * anchorBlend)

        if mesh.isHeadAccessory {
            let lower = mesh.name.lowercased()
            let tailBias = lower.contains("tail") ? 1.0 : 0.0
            directSway = rigSample.hairFanDegrees / 96.0 * (0.72 + tailBias * 0.48)
                + rigSample.headTurnDegrees / 280.0
            directLift = rigSample.hairDrift * (0.12 + tailBias * 0.08)
            directTrail = rigSample.hairFanDegrees / 74.0 * (0.3 + tailBias * 0.42)
                + motionSample.trail * 0.14
            directPulse = rigSample.pulseBloom * 0.06 + rigSample.ornamentPulse * 0.03
        } else {
        switch mesh.role {
        case .body, .outer, .underlay:
            directSway = rigSample.torsoTwistDegrees / 180.0
            directLift = rigSample.meshDeform * 0.16
            directTrail = rigSample.torsoTwistDegrees / 220.0
            directPulse = rigSample.meshDeform * 0.08
        case .skirt, .belt:
            directSway = rigSample.skirtWave * 0.24
            directLift = rigSample.skirtFlare * 0.16
            directTrail = rigSample.skirtWave * 0.32
            directPulse = rigSample.meshDeform * 0.06
        case .tie:
            directSway = rigSample.tieSwingDegrees / 90.0
            directLift = rigSample.meshDeform * 0.06
            directTrail = rigSample.tieSwingDegrees / 74.0
            directPulse = rigSample.ornamentPulse * 0.04
        case .sleeve:
            let armDegrees = mesh.centerXNormalized >= 0 ? rigSample.rightArmDegrees : rigSample.leftArmDegrees
            directSway = armDegrees / 120.0
            directLift = abs(armDegrees) / 220.0
            directTrail = armDegrees / 96.0
            directPulse = rigSample.meshDeform * 0.05
        case .legs:
            let legDegrees = mesh.centerXNormalized >= 0 ? rigSample.rightLegDegrees : rigSample.leftLegDegrees
            directSway = legDegrees / 180.0
            directLift = abs(legDegrees) / 260.0
            directTrail = legDegrees / 220.0
            directPulse = rigSample.meshDeform * 0.04
        case .ornament, .effect:
            directSway = rigSample.ornamentPulse * 0.18
            directLift = rigSample.ornamentPulse * 0.12
            directTrail = rigSample.ornamentPulse * 0.2
            directPulse = rigSample.ornamentPulse * 0.08
        }
        }

        let sway = CGFloat(motionSample.sway * (mesh.isEffectLayer ? 0.05 : 0.03) + directSway)
        let lift = CGFloat(motionSample.lift * (mesh.role == .legs ? 0.02 : 0.03) + directLift)
        let trail = CGFloat(motionSample.trail * (mesh.role == .skirt ? 0.05 : 0.025) + directTrail)
        let pulse = CGFloat((motionSample.pulse - 0.5) * 0.02 + directPulse)
        let phaseBias = CGFloat(phase - 0.5) * 0.012

        return mesh.normalizedHull.map { point in
            let horizontal = CGFloat(point.x - 0.5)
            let vertical = CGFloat(0.5 - point.y)
            let xBias = vertical * sway
                + horizontal * phaseBias
                + vertical * anchorSway
                + horizontal * anchorRoll
            let yBias = CGFloat(point.y - 0.5) * lift
                + horizontal * trail
                + pulse
                + (0.55 - abs(horizontal)) * anchorLift
            return CGPoint(
                x: max(0, min(1, point.x + xBias)),
                y: max(0, min(1, point.y + yBias))
            )
        }
    }

    private func actualMeshBandTransform(
        for mesh: NativePerformerActualMeshGeometry,
        band: NativePerformerActualMeshBand,
        phase: Double
    ) -> ActualMeshBandTransform {
        let vertical = band.verticalProgress
        let centeredVertical = vertical * 2.0 - 1.0
        let lowerBias = max(0.0, centeredVertical)
        let upperBias = max(0.0, -centeredVertical)
        let lateral = band.horizontalBias
        let depthBias = band.depthNormalized * 2.0 - 1.0
        let phaseBias = phase - 0.5
        let anchorPose = actualMeshAnchorPose(for: mesh, verticalProgress: vertical)
        let anchorBlend = actualMeshAnchorBlend(for: mesh)

        let offsetX: Double
        let offsetY: Double
        let rotationDegrees: Double
        let scaleX: CGFloat
        let scaleY: CGFloat
        let opacityWeight: Double

        if mesh.isHeadAccessory {
            let lower = mesh.name.lowercased()
            let tailBias = lower.contains("tail") ? 1.0 : 0.0
            offsetX = lateral * (0.006 + tailBias * 0.018)
                + rigSample.hairDrift * (0.02 + lowerBias * 0.03)
                + motionSample.sway * 0.006
            offsetY = -upperBias * (0.012 + tailBias * 0.02)
                + lowerBias * rigSample.hairDrift * 0.028
                + depthBias * 0.006
            rotationDegrees = rigSample.hairFanDegrees * (0.2 + lowerBias * (0.4 + tailBias * 0.32))
                + rigSample.headTurnDegrees * lateral * 0.28
                + motionSample.trail * 5.0
            scaleX = CGFloat(1.0 + tailBias * 0.04 + abs(lateral) * 0.04)
            scaleY = CGFloat(1.0 + lowerBias * 0.07 + tailBias * 0.06)
            opacityWeight = 0.9 + lowerBias * 0.08
        } else {
        switch mesh.role {
        case .body, .outer, .underlay:
            offsetX = motionSample.sway * (0.006 + upperBias * 0.01)
                + rigSample.torsoTwistDegrees / 420.0 * (0.24 + upperBias * 0.72)
                + lateral * rigSample.meshDeform * 0.006
                + phaseBias * 0.002
            offsetY = -upperBias * rigSample.meshDeform * 0.02
                + lowerBias * motionSample.lift * 0.01
                + depthBias * 0.004
            rotationDegrees = rigSample.torsoTwistDegrees * (0.06 + upperBias * 0.14)
                + motionSample.sway * 2.0 * lateral
            scaleX = CGFloat(1.0 + rigSample.meshDeform * (0.018 + (1.0 - abs(centeredVertical)) * 0.014))
            scaleY = CGFloat(1.0 + rigSample.meshDeform * (lowerBias * 0.03 - upperBias * 0.012))
            opacityWeight = 0.9 + (1.0 - abs(centeredVertical)) * 0.1
        case .skirt, .belt:
            offsetX = lateral * (0.012 + lowerBias * 0.028) * (0.7 + rigSample.skirtWave * 0.8)
                + motionSample.sway * 0.012
            offsetY = lowerBias * (rigSample.skirtFlare * 0.046 + rigSample.meshDeform * 0.018)
                - upperBias * 0.006
            rotationDegrees = lateral * rigSample.skirtWave * (6.0 + lowerBias * 10.0)
                + motionSample.sway * 3.2
            scaleX = CGFloat(1.0 + lowerBias * (rigSample.skirtFlare * 0.08 + 0.02))
            scaleY = CGFloat(1.0 + lowerBias * (rigSample.skirtFlare * 0.12 + 0.03))
            opacityWeight = 0.92 + lowerBias * 0.08
        case .tie:
            offsetX = rigSample.tieSwingDegrees / 360.0 * (0.24 + vertical * 1.36)
                + motionSample.sway * 0.006
            offsetY = vertical * rigSample.meshDeform * 0.02 + depthBias * 0.006
            rotationDegrees = rigSample.tieSwingDegrees * (0.08 + vertical * 0.28)
            scaleX = CGFloat(1.0 - vertical * 0.04 + rigSample.meshDeform * 0.02)
            scaleY = CGFloat(1.0 + vertical * 0.05 + motionSample.lift * 0.02)
            opacityWeight = 0.9 + vertical * 0.08
        case .sleeve:
            let armDegrees = band.horizontalBias >= 0 ? rigSample.rightArmDegrees : rigSample.leftArmDegrees
            offsetX = armDegrees / 420.0 * (0.18 + vertical * 0.44) + lateral * 0.008
            offsetY = -abs(armDegrees) / 960.0 * (0.3 + vertical * 0.7) + motionSample.lift * 0.008
            rotationDegrees = armDegrees * (0.08 + vertical * 0.18) + motionSample.trail * 4.0
            scaleX = CGFloat(1.0 + abs(armDegrees) / 720.0 * 0.05)
            scaleY = CGFloat(1.0 + vertical * 0.04 + rigSample.meshDeform * 0.016)
            opacityWeight = 0.9 + vertical * 0.06
        case .legs:
            let legDegrees = band.horizontalBias >= 0 ? rigSample.rightLegDegrees : rigSample.leftLegDegrees
            offsetX = legDegrees / 520.0 * (0.16 + vertical * 0.32)
            offsetY = vertical * 0.01 + motionSample.lift * 0.006 + depthBias * 0.004
            rotationDegrees = legDegrees * (0.06 + vertical * 0.14)
            scaleX = CGFloat(1.0 + rigSample.meshDeform * 0.012)
            scaleY = CGFloat(1.0 + vertical * 0.03 + motionSample.lift * 0.02)
            opacityWeight = 0.88 + vertical * 0.08
        case .ornament, .effect:
            offsetX = lateral * (0.01 + rigSample.ornamentPulse * 0.016)
            offsetY = sin(elapsed * 1.6 + Double(band.ordinal) * 0.4) * (0.006 + rigSample.ornamentPulse * 0.01)
            rotationDegrees = rigSample.ornamentPulse * 14.0 + phaseBias * 8.0
            scaleX = CGFloat(1.0 + rigSample.ornamentPulse * 0.04)
            scaleY = CGFloat(1.0 + rigSample.ornamentPulse * 0.04)
            opacityWeight = 0.72 + rigSample.ornamentPulse * 0.18
        }
        }

        let anchorOffsetX = (anchorPose?.offsetX ?? 0) * anchorBlend * (0.08 + (1.0 - abs(centeredVertical)) * 0.12)
        let anchorOffsetY = (anchorPose?.offsetY ?? 0) * anchorBlend * (0.06 + vertical * 0.12)
        let anchorDepth = (anchorPose?.depth ?? 0) * anchorBlend * 0.02
        let anchorYawDegrees = (anchorPose?.yawDegrees ?? 0) * anchorBlend
        let anchorRollDegrees = (anchorPose?.rollDegrees ?? 0) * anchorBlend
        let anchorScaleX = 1.0 + ((anchorPose?.scaleX ?? 1.0) - 1.0) * anchorBlend * 0.24
        let anchorScaleY = 1.0 + ((anchorPose?.scaleY ?? 1.0) - 1.0) * anchorBlend * 0.24

        return ActualMeshBandTransform(
            offset: CGSize(
                width: bodySize.width * CGFloat(offsetX + anchorOffsetX + anchorYawDegrees / 620.0 * (0.12 + abs(lateral) * 0.16)),
                height: bodySize.height * CGFloat(offsetY - anchorOffsetY + anchorDepth)
            ),
            rotationDegrees: rotationDegrees + anchorRollDegrees * (0.08 + vertical * 0.14) + anchorYawDegrees * lateral * 0.05,
            scaleX: CGFloat(Double(scaleX) * anchorScaleX),
            scaleY: CGFloat(Double(scaleY) * anchorScaleY),
            opacityWeight: min(1.0, opacityWeight + anchorBlend * 0.04)
        )
    }

    private func actualMeshBandMaskPoints(
        for band: NativePerformerActualMeshBand,
        in mesh: NativePerformerActualMeshGeometry,
        phase: Double
    ) -> [CGPoint] {
        let vertical = band.verticalProgress
        let centeredVertical = vertical * 2.0 - 1.0
        let lowerBias = max(0.0, centeredVertical)
        let upperBias = max(0.0, -centeredVertical)
        let lateral = band.horizontalBias
        let phaseBias = CGFloat(phase - 0.5)
        let anchorPose = actualMeshAnchorPose(for: mesh, verticalProgress: vertical)
        let anchorBlend = actualMeshAnchorBlend(for: mesh)

        let sway: CGFloat
        let lift: CGFloat
        let trail: CGFloat
        let pulse: CGFloat

        if mesh.isHeadAccessory {
            let lower = mesh.name.lowercased()
            let tailBias = lower.contains("tail") ? 1.0 : 0.0
            sway = CGFloat(rigSample.hairFanDegrees / 180.0 * (0.1 + vertical * (0.18 + tailBias * 0.16)))
            lift = CGFloat(rigSample.hairDrift * (0.04 + vertical * (0.06 + tailBias * 0.04)))
            trail = CGFloat(rigSample.hairFanDegrees / 220.0 * (0.08 + vertical * 0.12) + motionSample.trail * 0.012)
            pulse = CGFloat(rigSample.pulseBloom * 0.018 + rigSample.ornamentPulse * 0.008)
        } else {
        switch mesh.role {
        case .body, .outer, .underlay:
            sway = CGFloat(motionSample.sway * 0.018 + rigSample.torsoTwistDegrees / 280.0 * (0.18 + upperBias * 0.32))
            lift = CGFloat(rigSample.meshDeform * (0.02 + lowerBias * 0.016))
            trail = CGFloat(rigSample.torsoTwistDegrees / 320.0 * 0.12)
            pulse = CGFloat((motionSample.pulse - 0.5) * 0.014 + rigSample.meshDeform * 0.02)
        case .skirt, .belt:
            sway = CGFloat(lateral * (0.02 + lowerBias * 0.05) + rigSample.skirtWave * 0.02)
            lift = CGFloat(rigSample.skirtFlare * (0.02 + lowerBias * 0.03))
            trail = CGFloat(rigSample.skirtWave * (0.03 + lowerBias * 0.04))
            pulse = CGFloat(rigSample.meshDeform * 0.016)
        case .tie:
            sway = CGFloat(rigSample.tieSwingDegrees / 140.0 * (0.16 + vertical * 0.36))
            lift = CGFloat(vertical * 0.02 + rigSample.meshDeform * 0.014)
            trail = CGFloat(rigSample.tieSwingDegrees / 180.0 * (0.18 + vertical * 0.24))
            pulse = CGFloat(rigSample.ornamentPulse * 0.012)
        case .sleeve:
            let armDegrees = band.horizontalBias >= 0 ? rigSample.rightArmDegrees : rigSample.leftArmDegrees
            sway = CGFloat(armDegrees / 180.0 * (0.08 + vertical * 0.12))
            lift = CGFloat(abs(armDegrees) / 320.0 * (0.04 + vertical * 0.04))
            trail = CGFloat(armDegrees / 220.0 * (0.08 + vertical * 0.12))
            pulse = CGFloat(rigSample.meshDeform * 0.012)
        case .legs:
            let legDegrees = band.horizontalBias >= 0 ? rigSample.rightLegDegrees : rigSample.leftLegDegrees
            sway = CGFloat(legDegrees / 260.0 * (0.06 + vertical * 0.08))
            lift = CGFloat(abs(legDegrees) / 360.0 * (0.03 + vertical * 0.03))
            trail = CGFloat(legDegrees / 320.0 * (0.08 + vertical * 0.08))
            pulse = CGFloat(rigSample.meshDeform * 0.01)
        case .ornament, .effect:
            sway = CGFloat(rigSample.ornamentPulse * 0.05 + lateral * 0.01)
            lift = CGFloat(rigSample.ornamentPulse * 0.03)
            trail = CGFloat(rigSample.ornamentPulse * 0.04)
            pulse = CGFloat(rigSample.ornamentPulse * 0.02)
        }
        }

        let anchorSway = CGFloat((anchorPose?.yawDegrees ?? 0) / 420.0 * anchorBlend)
        let anchorLift = CGFloat((anchorPose?.offsetY ?? 0) * 0.04 * anchorBlend)
        let anchorRoll = CGFloat((anchorPose?.rollDegrees ?? 0) / 420.0 * anchorBlend)

        return band.normalizedHull.map { point in
            let localX = CGFloat(point.x - 0.5)
            let localY = CGFloat(point.y - 0.5)
            let xBias = -localY * sway
                + localX * phaseBias * 0.04
                + CGFloat(lateral) * CGFloat(1.0 - abs(centeredVertical)) * 0.012
                - localY * anchorSway
                + localX * anchorRoll * 0.04
            let yBias = localY * lift
                + localX * trail
                + pulse * (0.5 + abs(localX))
                - CGFloat(upperBias) * 0.01
                + (0.52 - abs(localX)) * anchorLift
            return CGPoint(
                x: max(0, min(1, point.x + xBias)),
                y: max(0, min(1, point.y + yBias))
            )
        }
    }

    @ViewBuilder
    private func costumeOrnaments(anchor: CGPoint, rimColor: Color) -> some View {
        let ornamentURL = costumeAccentURL ?? accentURL
        if let ornamentURL, costumeProfile?.hasRole(.ornament) == true {
            ForEach(0..<3, id: \.self) { orb in
                let baseAngle = elapsed * (0.72 + Double(orb) * 0.08) + Double(orb) * 1.18
                let radiusX = bodySize.width * (0.18 + CGFloat(orb) * 0.04)
                let radiusY = bodySize.height * (0.08 + CGFloat(orb) * 0.02)
                NativeArtworkSurface(
                    url: ornamentURL,
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: 0.06 + motionSample.pulse * 0.08 + rigSample.pulseBloom * 0.05,
                    contentMode: .fit
                )
                .frame(width: bodySize.width * 0.08, height: bodySize.width * 0.08)
                .rotationEffect(.degrees(baseAngle * 42))
                .colorMultiply(rimColor.opacity(0.92))
                .position(
                    x: anchor.x + CGFloat(cos(baseAngle)) * radiusX,
                    y: anchor.y + bodySize.height * 0.16 + CGFloat(sin(baseAngle * 1.2)) * radiusY
                )
                .blendMode(.plusLighter)
            }
        }
    }

    @ViewBuilder
    private func accentOrbit(anchor: CGPoint, rimColor: Color) -> some View {
        if let accentURL = costumeAccentURL ?? accentURL {
            NativeArtworkSurface(
                url: accentURL,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: 0.08 + motionSample.pulse * 0.12 + rigSample.pulseBloom * 0.08,
                contentMode: .fit
            )
            .frame(width: bodySize.width * 0.38, height: bodySize.width * 0.38)
            .rotationEffect(.degrees(elapsed * (18 + motionSample.pulse * 12)))
            .colorMultiply(rimColor)
            .position(
                x: anchor.x - bodySize.width * 0.56 - CGFloat(camera.focusX) * 16,
                y: anchor.y - bodySize.height * 0.16 - CGFloat(camera.panY) * 12
            )
            .blendMode(.plusLighter)
        }
    }

    @ViewBuilder
    private func performerFragment(
        url: URL?,
        crop: CGRect,
        size: CGSize,
        position: CGPoint,
        rotation: Double,
        anchor: UnitPoint,
        scaleX: CGFloat,
        scaleY: CGFloat,
        opacity: Double,
        colorMultiply: Color,
        blur: CGFloat,
        blendMode: BlendMode,
        offset: CGSize = .zero,
        shadowColor: Color? = nil
    ) -> some View {
        if let url {
            NativeArtworkSurface(
                url: url,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: opacity,
                contentMode: .fit
            )
            .frame(width: size.width, height: size.height)
            .mask(
                Rectangle()
                    .frame(width: size.width * crop.width, height: size.height * crop.height)
                    .offset(
                        x: size.width * (crop.midX - 0.5),
                        y: size.height * (crop.midY - 0.5)
                    )
            )
            .scaleEffect(x: scaleX, y: scaleY, anchor: anchor)
            .rotationEffect(.degrees(rotation), anchor: anchor)
            .offset(offset)
            .position(position)
            .colorMultiply(colorMultiply)
            .blur(radius: blur)
            .shadow(
                color: (shadowColor ?? rimColorForShadow(base: colorMultiply)),
                radius: blur > 0 ? 16 : 8,
                y: 10
            )
            .blendMode(blendMode)
        }
    }

    @ViewBuilder
    private func meshPanelFragment(
        url: URL?,
        crop: CGRect,
        size: CGSize,
        position: CGPoint,
        rotation: Double,
        anchor: UnitPoint,
        scaleX: CGFloat,
        scaleY: CGFloat,
        opacity: Double,
        colorMultiply: Color,
        blur: CGFloat,
        blendMode: BlendMode,
        panel: NativePerformerMeshPanelDescriptor,
        phase: Double,
        offset: CGSize = .zero,
        shadowColor: Color? = nil
    ) -> some View {
        if let url {
            let normalizedPoints = meshMaskPoints(for: panel, phase: phase)
            NativeArtworkSurface(
                url: url,
                fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                opacity: opacity,
                contentMode: .fit
            )
            .frame(width: size.width, height: size.height)
            .mask(
                NativeMeshPolygonShape(points: normalizedPoints)
                    .frame(width: size.width * crop.width, height: size.height * crop.height)
                    .offset(
                        x: size.width * (crop.midX - 0.5),
                        y: size.height * (crop.midY - 0.5)
                    )
            )
            .scaleEffect(x: scaleX, y: scaleY, anchor: anchor)
            .rotationEffect(.degrees(rotation), anchor: anchor)
            .offset(offset)
            .position(position)
            .colorMultiply(colorMultiply)
            .blur(radius: blur)
            .shadow(
                color: (shadowColor ?? rimColorForShadow(base: colorMultiply)),
                radius: blur > 0 ? 16 : 8,
                y: 10
            )
            .blendMode(blendMode)
        }
    }

    private func meshMaskPoints(for panel: NativePerformerMeshPanelDescriptor, phase: Double) -> [CGPoint] {
        let directSway: Double
        let directTrail: Double
        let directSpread: Double
        let directShimmer: Double

        switch panel.category {
        case .sleeve:
            let armDegrees = panel.side == .left ? rigSample.leftArmDegrees : rigSample.rightArmDegrees
            directSway = armDegrees / 120.0
            directTrail = armDegrees / 100.0
            directSpread = rigSample.meshDeform * 0.03
            directShimmer = rigSample.ornamentPulse * 0.02
        case .skirtFront, .skirtLeft, .skirtRight:
            directSway = rigSample.skirtWave * 0.28
            directTrail = rigSample.skirtWave * 0.34
            directSpread = rigSample.skirtWave * 0.04 + rigSample.meshDeform * 0.03
            directShimmer = rigSample.ornamentPulse * 0.02
        case .tie:
            directSway = rigSample.tieSwingDegrees / 88.0
            directTrail = rigSample.tieSwingDegrees / 74.0
            directSpread = rigSample.meshDeform * 0.02
            directShimmer = rigSample.ornamentPulse * 0.02
        case .jacketLeft, .jacketRight:
            let armDegrees = panel.side == .left ? rigSample.leftArmDegrees : rigSample.rightArmDegrees
            directSway = armDegrees / 150.0
            directTrail = armDegrees / 128.0
            directSpread = rigSample.meshDeform * 0.03
            directShimmer = rigSample.ornamentPulse * 0.02
        case .sakura:
            directSway = rigSample.ornamentPulse * 0.18
            directTrail = rigSample.ornamentPulse * 0.2
            directSpread = rigSample.ornamentPulse * 0.04
            directShimmer = rigSample.ornamentPulse * 0.06
        case .belt:
            directSway = rigSample.torsoTwistDegrees / 240.0
            directTrail = rigSample.skirtWave * 0.12
            directSpread = rigSample.meshDeform * 0.02
            directShimmer = rigSample.ornamentPulse * 0.02
        case .chest:
            directSway = rigSample.torsoTwistDegrees / 220.0
            directTrail = rigSample.meshDeform * 0.08
            directSpread = rigSample.meshDeform * 0.03
            directShimmer = rigSample.ornamentPulse * 0.02
        }

        let sway = panel.swayBias * motionSample.sway + directSway
        let lift = motionSample.lift * (0.4 + panel.liftBias * 0.6)
        let trail = motionSample.trail * (0.28 + panel.controlInfluence * 0.24) + directTrail
        let spread = panel.spreadBias * 0.16 + directSpread
        let shimmer = panel.shimmerBias * 0.08 + directShimmer
        let yaw = CGFloat((panel.bindPose?.yawDegrees ?? 0) / 90.0) * 0.08
        let roll = CGFloat((panel.bindPose?.rollDegrees ?? 0) / 90.0) * 0.06
        let phaseOffset = CGFloat(phase - 0.5)

        let topInset: CGFloat
        let bottomInset: CGFloat
        let topSkew: CGFloat
        let bottomSkew: CGFloat
        let verticalBias: CGFloat

        switch panel.category {
        case .chest:
            topInset = 0.24 - CGFloat(spread) * 0.4
            bottomInset = 0.08 + CGFloat(shimmer) * 0.4
            topSkew = CGFloat(sway) * 0.06 + yaw
            bottomSkew = CGFloat(sway) * 0.04 + roll
            verticalBias = -CGFloat(lift) * 0.04
        case .skirtFront, .skirtLeft, .skirtRight:
            topInset = 0.34 - CGFloat(spread) * 0.32
            bottomInset = 0.02 + CGFloat(panel.controlInfluence) * 0.04
            topSkew = CGFloat(sway) * 0.08 + phaseOffset * 0.06 + yaw
            bottomSkew = CGFloat(sway) * 0.22 + CGFloat(trail) * 0.12 + roll
            verticalBias = CGFloat(lift) * 0.06
        case .jacketLeft, .jacketRight:
            topInset = 0.22 - CGFloat(spread) * 0.18
            bottomInset = 0.06 + CGFloat(panel.controlInfluence) * 0.03
            topSkew = CGFloat(sway) * 0.08 + phaseOffset * 0.08 + yaw
            bottomSkew = CGFloat(sway) * 0.12 + CGFloat(trail) * 0.08 + roll
            verticalBias = -CGFloat(lift) * 0.02
        case .sleeve:
            topInset = 0.28 - CGFloat(spread) * 0.18
            bottomInset = 0.12 + CGFloat(panel.controlInfluence) * 0.04
            topSkew = CGFloat(sway) * 0.1 + phaseOffset * 0.1 + yaw
            bottomSkew = CGFloat(sway) * 0.18 + CGFloat(trail) * 0.16 + roll
            verticalBias = CGFloat(lift) * 0.02
        case .tie:
            topInset = 0.3
            bottomInset = 0.2
            topSkew = CGFloat(sway) * 0.08 + yaw
            bottomSkew = CGFloat(sway) * 0.1 + roll
            verticalBias = CGFloat(lift) * 0.02
        case .belt:
            topInset = 0.08
            bottomInset = 0.08
            topSkew = CGFloat(sway) * 0.04 + yaw
            bottomSkew = CGFloat(sway) * 0.04 + roll
            verticalBias = 0
        case .sakura:
            topInset = 0.22
            bottomInset = 0.18
            topSkew = CGFloat(sway) * 0.12 + phaseOffset * 0.08
            bottomSkew = CGFloat(sway) * 0.16 + CGFloat(trail) * 0.12
            verticalBias = -CGFloat(lift) * 0.03
        }

        let topY = max(0.0, min(0.4, 0.04 + verticalBias - CGFloat(panel.liftBias) * 0.02))
        let bottomY = max(0.6, min(1.0, 0.96 + verticalBias + CGFloat(panel.liftBias) * 0.04))
        let leftTop = max(0.0, min(0.45, topInset + topSkew))
        let rightTop = max(0.55, min(1.0, 1.0 - topInset + topSkew))
        let leftBottom = max(0.0, min(0.45, bottomInset + bottomSkew))
        let rightBottom = max(0.55, min(1.0, 1.0 - bottomInset + bottomSkew))

        return [
            CGPoint(x: leftTop, y: topY),
            CGPoint(x: rightTop, y: topY + CGFloat(panel.shimmerBias) * 0.02),
            CGPoint(x: rightBottom, y: bottomY),
            CGPoint(x: leftBottom, y: bottomY - CGFloat(panel.shimmerBias) * 0.02),
        ]
    }

    private func rimColorForShadow(base: Color) -> Color {
        base.opacity(0.14 + motionSample.energy * 0.1 + rigSample.pulseBloom * 0.08)
    }
}

private struct NativeMeshPolygonShape: Shape {
    let points: [CGPoint]

    func path(in rect: CGRect) -> Path {
        guard points.count >= 3 else {
            return Path(rect)
        }

        var path = Path()
        let resolved = points.map { point in
            CGPoint(
                x: rect.minX + rect.width * point.x,
                y: rect.minY + rect.height * point.y
            )
        }

        path.move(to: resolved[0])
        for point in resolved.dropFirst() {
            path.addLine(to: point)
        }
        path.closeSubpath()
        return path
    }
}
