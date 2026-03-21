import Foundation

struct NativePerformerMotionRoleMetrics: Codable, Hashable {
    let coreSway: Double
    let coreLift: Double
    let coreTwist: Double
    let headTilt: Double
    let headTurn: Double
    let leftArmSwing: Double
    let rightArmSwing: Double
    let leftLegDrive: Double
    let rightLegDrive: Double
    let skirtWave: Double
    let tieSwing: Double
    let ornamentPulse: Double
    let meshDeform: Double

    static let neutral = NativePerformerMotionRoleMetrics(
        coreSway: 0,
        coreLift: 0.22,
        coreTwist: 0,
        headTilt: 0,
        headTurn: 0,
        leftArmSwing: 0,
        rightArmSwing: 0,
        leftLegDrive: 0,
        rightLegDrive: 0,
        skirtWave: 0.18,
        tieSwing: 0,
        ornamentPulse: 0.18,
        meshDeform: 0.18
    )

    func interpolated(to next: NativePerformerMotionRoleMetrics, progress: Double) -> NativePerformerMotionRoleMetrics {
        NativePerformerMotionRoleMetrics(
            coreSway: interpolate(coreSway, next.coreSway, progress: progress),
            coreLift: interpolate(coreLift, next.coreLift, progress: progress),
            coreTwist: interpolate(coreTwist, next.coreTwist, progress: progress),
            headTilt: interpolate(headTilt, next.headTilt, progress: progress),
            headTurn: interpolate(headTurn, next.headTurn, progress: progress),
            leftArmSwing: interpolate(leftArmSwing, next.leftArmSwing, progress: progress),
            rightArmSwing: interpolate(rightArmSwing, next.rightArmSwing, progress: progress),
            leftLegDrive: interpolate(leftLegDrive, next.leftLegDrive, progress: progress),
            rightLegDrive: interpolate(rightLegDrive, next.rightLegDrive, progress: progress),
            skirtWave: interpolate(skirtWave, next.skirtWave, progress: progress),
            tieSwing: interpolate(tieSwing, next.tieSwing, progress: progress),
            ornamentPulse: interpolate(ornamentPulse, next.ornamentPulse, progress: progress),
            meshDeform: interpolate(meshDeform, next.meshDeform, progress: progress)
        )
    }

    private func interpolate(_ start: Double, _ end: Double, progress: Double) -> Double {
        start + (end - start) * progress
    }
}

struct NativePerformerMotionManifest: Decodable {
    let songID: String
    let presentationMode: String
    let motionHeader: String?
    let motionBinary: String?
    let descriptorCount: Int
    let metaOffset: Int
    let poseGroupCount: Int
    let posePalette: [Int]
    let clipCount: Int
    let clips: [NativePerformerMotionClip]
    let sourceMode: String?

    static func load(url: URL?) -> NativePerformerMotionManifest? {
        guard let url, let data = try? Data(contentsOf: url) else {
            return nil
        }
        return try? JSONDecoder().decode(NativePerformerMotionManifest.self, from: data)
    }

    static func load(
        songID: String,
        manifestURL: URL?,
        headerURL: URL?,
        binaryURL: URL?
    ) -> NativePerformerMotionManifest? {
        if let headerURL,
           let binaryURL,
           let headerData = try? Data(contentsOf: headerURL),
           let motionData = try? Data(contentsOf: binaryURL),
           let directManifest = makeDirectBinaryManifest(
               songID: songID,
               headerData: headerData,
               motionData: motionData,
               motionHeaderName: headerURL.lastPathComponent,
               motionBinaryName: binaryURL.lastPathComponent
           ) {
            return directManifest
        }
        return load(url: manifestURL)
    }

    var usesDirectBinaryChannels: Bool {
        sourceMode == "direct-binary"
    }

    var directChannelClipCount: Int {
        clips.reduce(into: 0) { partialResult, clip in
            if clip.roleMetrics != nil {
                partialResult += 1
            }
        }
    }

    func sample(progress: Double, cutIndex: Int, sectionCode: String?) -> NativePerformerMotionSample? {
        guard !clips.isEmpty else {
            return nil
        }

        let normalizedProgress = min(max(progress, 0), 1)
        let sectionBias = Double((Int(sectionCode ?? "") ?? 0) % max(clips.count, 1)) / Double(max(clips.count, 1))
        let cutBias = Double(cutIndex % max(clips.count, 1)) * 0.015
        let scaled = min(
            Double(max(clips.count - 1, 0)),
            normalizedProgress * Double(max(clips.count - 1, 1)) + sectionBias * 0.1 + cutBias
        )
        let currentIndex = min(max(Int(floor(scaled)), 0), clips.count - 1)
        let nextIndex = min(currentIndex + 1, clips.count - 1)
        let transitionProgress = min(max(scaled - Double(currentIndex), 0), 1)
        let currentClip = clips[currentIndex]
        let nextClip = clips[nextIndex]
        let roleMetrics = interpolatedRoleMetrics(
            from: currentClip.roleMetrics,
            to: nextClip.roleMetrics,
            progress: transitionProgress
        )

        let baseSway = interpolate(currentClip.sway, nextClip.sway, progress: transitionProgress)
        let baseLift = interpolate(currentClip.lift, nextClip.lift, progress: transitionProgress)
        let baseTilt = interpolate(currentClip.tiltDegrees, nextClip.tiltDegrees, progress: transitionProgress)
        let baseFocus = interpolate(currentClip.focus, nextClip.focus, progress: transitionProgress)
        let baseStride = interpolate(currentClip.stride, nextClip.stride, progress: transitionProgress)
        let baseTrail = interpolate(currentClip.trail, nextClip.trail, progress: transitionProgress)
        let basePulse = interpolate(currentClip.pulse, nextClip.pulse, progress: transitionProgress)
        let baseEnergy = interpolate(currentClip.energy, nextClip.energy, progress: transitionProgress)
        let baseLayerSplit = interpolate(currentClip.layerSplit, nextClip.layerSplit, progress: transitionProgress)

        let sway: Double
        let lift: Double
        let tiltDegrees: Double
        let focus: Double
        let stride: Double
        let trail: Double
        let pulse: Double
        let energy: Double
        let layerSplit: Double

        if let roleMetrics {
            sway = mix(
                baseSway,
                roleMetrics.coreSway + (roleMetrics.rightArmSwing - roleMetrics.leftArmSwing) * 0.22,
                weight: 0.72
            )
            lift = mix(baseLift, roleMetrics.coreLift, weight: 0.78)
            tiltDegrees = mix(
                baseTilt,
                roleMetrics.coreTwist * 12.0 + roleMetrics.headTilt * 4.0,
                weight: 0.76
            )
            focus = mix(baseFocus, roleMetrics.headTurn, weight: 0.74)
            stride = clampUnit(
                mix(
                    baseStride,
                    (abs(roleMetrics.leftLegDrive) + abs(roleMetrics.rightLegDrive)) * 0.5,
                    weight: 0.7
                )
            )
            trail = clampUnit(
                mix(
                    baseTrail,
                    0.16 + roleMetrics.skirtWave * 0.5 + abs(roleMetrics.tieSwing) * 0.18,
                    weight: 0.72
                )
            )
            pulse = clampUnit(mix(basePulse, roleMetrics.ornamentPulse, weight: 0.8))
            energy = clampUnit(
                mix(
                    baseEnergy,
                    0.24 + roleMetrics.meshDeform * 0.46 + roleMetrics.skirtWave * 0.16,
                    weight: 0.72
                )
            )
            layerSplit = clampUnit(
                mix(
                    baseLayerSplit,
                    0.16
                        + abs(roleMetrics.rightArmSwing - roleMetrics.leftArmSwing) * 0.18
                        + roleMetrics.skirtWave * 0.18
                        + roleMetrics.meshDeform * 0.14,
                    weight: 0.68
                )
            )
        } else {
            sway = baseSway
            lift = baseLift
            tiltDegrees = baseTilt
            focus = baseFocus
            stride = baseStride
            trail = baseTrail
            pulse = basePulse
            energy = baseEnergy
            layerSplit = baseLayerSplit
        }

        return NativePerformerMotionSample(
            currentClip: currentClip,
            nextClip: nextClip,
            transitionProgress: transitionProgress,
            sway: sway,
            lift: lift,
            tiltDegrees: tiltDegrees,
            focus: focus,
            stride: stride,
            trail: trail,
            pulse: pulse,
            energy: energy,
            layerSplit: layerSplit,
            roleMetrics: roleMetrics,
            displayLabel: usesDirectBinaryChannels ? "ROB \(currentIndex + 1)/\(clipCount)" : "MOT \(currentIndex + 1)/\(clipCount)"
        )
    }

    func rigSample(
        from motionSample: NativePerformerMotionSample,
        cutIndex: Int,
        sectionCode: String?
    ) -> NativePerformerRigSample {
        let paletteWord = posePalette.isEmpty
            ? 0
            : posePalette[(motionSample.currentClip.index + cutIndex) % max(posePalette.count, 1)]
        let paletteLow = Double(paletteWord & 0xFFFF) / 65535.0
        let paletteHigh = Double((paletteWord >> 16) & 0xFFFF) / 65535.0
        let paletteSwing = (paletteHigh - paletteLow) * 2.0 - 1.0
        let sectionValue = Double((Int(sectionCode ?? "") ?? 0) % 100) / 100.0
        let descriptorBias = Double(min(descriptorCount, 512)) / 512.0
        let bindingBias = Double(min(motionSample.currentClip.bindingCount, 1024)) / 1024.0
        let metadataBias = Double(min(motionSample.currentClip.metadataCount, 256)) / 256.0
        let poseBias = Double(min(poseGroupCount, 64)) / 64.0
        let motion = motionSample
        let direct = motion.roleMetrics
        let directWeight = direct == nil ? 0.0 : 0.76

        let baseTorsoLean = (
            motion.tiltDegrees * 0.58
                + motion.sway * 7.5
                + paletteSwing * 4.5
                + (sectionValue - 0.5) * 6.0
        )
        let baseShoulderTilt = (
            motion.sway * 9.0
                + motion.focus * 5.0
                + paletteSwing * 3.2
        )
        let baseHipRotation = (
            motion.tiltDegrees * 0.34
                - motion.sway * 5.6
                + motion.layerSplit * 6.5
        )
        let baseHeadTilt = (
            motion.tiltDegrees * 0.24
                + motion.sway * 4.2
                + (paletteLow - 0.5) * 10.0
        )
        let baseHeadTurn = (
            motion.focus * 16.0
                + paletteSwing * 6.0
        )
        let baseHairFan = (
            4.0
                + motion.trail * 12.0
                + motion.pulse * 6.0
                + descriptorBias * 8.0
        )
        let baseHairDrift = (
            motion.sway * 0.18
                + paletteSwing * 0.06
                + (sectionValue - 0.5) * 0.08
        )
        let baseSkirtFlare = (
            0.08
                + motion.trail * 0.14
                + motion.energy * 0.1
                + poseBias * 0.08
        )
        let baseLeadLeg = (
            -6.0
                + motion.stride * 24.0
                + motion.lift * 12.0
                + paletteHigh * 6.0
        )
        let baseTrailLeg = (
            10.0
                - motion.stride * 18.0
                - motion.sway * 7.0
                - paletteLow * 8.0
        )
        let baseArmReach = (
            -10.0
                + motion.energy * 20.0
                + motion.trail * 14.0
                + bindingBias * 10.0
        )
        let baseArmLift = (
            8.0
                + motion.lift * 18.0
                + metadataBias * 10.0
                - motion.focus * 4.0
        )
        let baseBodyScaleX = (
            0.96
                + motion.stride * 0.08
                + poseBias * 0.04
        )
        let baseBodyScaleY = (
            0.97
                + motion.lift * 0.08
                + motion.energy * 0.05
        )
        let baseEchoSpread = (
            0.08
                + motion.layerSplit * 0.18
                + paletteHigh * 0.06
        )
        let basePulseBloom = (
            0.12
                + motion.pulse * 0.24
                + descriptorBias * 0.12
        )
        let baseStanceOffsetX = (
            motion.sway * 0.12
                + motion.focus * 0.04
                + paletteSwing * 0.03
        )
        let baseStanceOffsetY = (
            motion.lift * 0.08
                + poseBias * 0.03
        )

        let armAsymmetry = direct.map { $0.rightArmSwing - $0.leftArmSwing } ?? 0
        let legAsymmetry = direct.map { $0.rightLegDrive - $0.leftLegDrive } ?? 0

        let torsoLeanDegrees = mix(
            baseTorsoLean,
            (direct?.coreSway ?? 0) * 13.0
                + (direct?.coreTwist ?? 0) * 8.0
                + armAsymmetry * 3.0,
            weight: directWeight
        )
        let shoulderTiltDegrees = mix(
            baseShoulderTilt,
            armAsymmetry * 11.0 + (direct?.coreTwist ?? 0) * 4.0,
            weight: directWeight
        )
        let hipRotationDegrees = mix(
            baseHipRotation,
            (direct?.coreTwist ?? 0) * 12.0
                + (direct?.skirtWave ?? 0) * 7.0
                + legAsymmetry * 4.0,
            weight: directWeight
        )
        let headTiltDegrees = mix(
            baseHeadTilt,
            (direct?.headTilt ?? 0) * 18.0 + (direct?.coreTwist ?? 0) * 2.5,
            weight: directWeight
        )
        let headTurnDegrees = mix(
            baseHeadTurn,
            (direct?.headTurn ?? 0) * 18.0 + armAsymmetry * 4.0,
            weight: directWeight
        )
        let hairFanDegrees = mix(
            baseHairFan,
            6.0 + (direct?.ornamentPulse ?? 0) * 10.0 + (direct?.meshDeform ?? 0) * 7.0,
            weight: directWeight * 0.84
        )
        let hairDrift = mix(
            baseHairDrift,
            (direct?.headTurn ?? 0) * 0.11 + (direct?.coreSway ?? 0) * 0.08,
            weight: directWeight
        )
        let skirtFlare = clampUnit(
            mix(
                baseSkirtFlare,
                0.12 + (direct?.skirtWave ?? 0) * 0.36 + (direct?.meshDeform ?? 0) * 0.14,
                weight: directWeight
            )
        )
        let rightLegDegrees = mix(
            baseLeadLeg,
            -6.0
                + (direct?.rightLegDrive ?? 0) * 28.0
                + (direct?.coreLift ?? 0) * 6.0
                - (direct?.coreSway ?? 0) * 4.0,
            weight: directWeight
        )
        let leftLegDegrees = mix(
            baseTrailLeg,
            8.0
                - (direct?.leftLegDrive ?? 0) * 24.0
                + (direct?.coreLift ?? 0) * 4.0
                + (direct?.coreSway ?? 0) * 5.0,
            weight: directWeight
        )
        let leftArmDegrees = mix(
            -abs(baseArmReach),
            -10.0
                - (direct?.leftArmSwing ?? 0) * 28.0
                + (direct?.coreTwist ?? 0) * 3.0,
            weight: directWeight
        )
        let rightArmDegrees = mix(
            baseArmLift,
            8.0
                + (direct?.rightArmSwing ?? 0) * 26.0
                + (direct?.coreLift ?? 0) * 4.0,
            weight: directWeight
        )
        let bodyScaleX = mix(
            baseBodyScaleX,
            0.95 + (direct?.meshDeform ?? 0) * 0.08 + abs(legAsymmetry) * 0.02,
            weight: directWeight * 0.72
        )
        let bodyScaleY = mix(
            baseBodyScaleY,
            0.96 + (direct?.coreLift ?? 0) * 0.09 + (direct?.meshDeform ?? 0) * 0.04,
            weight: directWeight * 0.72
        )
        let echoSpread = mix(
            baseEchoSpread,
            0.08 + abs(armAsymmetry) * 0.14 + (direct?.meshDeform ?? 0) * 0.04,
            weight: directWeight * 0.7
        )
        let pulseBloom = clampUnit(
            mix(
                basePulseBloom,
                0.14 + (direct?.ornamentPulse ?? 0) * 0.28 + (direct?.meshDeform ?? 0) * 0.12,
                weight: directWeight * 0.82
            )
        )
        let stanceOffsetX = mix(
            baseStanceOffsetX,
            (direct?.coreSway ?? 0) * 0.14
                + armAsymmetry * 0.02
                + legAsymmetry * 0.04,
            weight: directWeight
        )
        let stanceOffsetY = mix(
            baseStanceOffsetY,
            (direct?.coreLift ?? 0) * 0.1 + (direct?.meshDeform ?? 0) * 0.03,
            weight: directWeight
        )
        let torsoTwistDegrees = mix(
            hipRotationDegrees * 0.82,
            (direct?.coreTwist ?? 0) * 18.0 + armAsymmetry * 4.0,
            weight: directWeight
        )
        let skirtWave = mix(motion.trail, direct?.skirtWave ?? motion.trail, weight: directWeight)
        let tieSwingDegrees = mix(
            motion.sway * 10.0,
            (direct?.tieSwing ?? 0) * 24.0,
            weight: directWeight
        )
        let ornamentPulse = mix(
            motion.pulse,
            direct?.ornamentPulse ?? motion.pulse,
            weight: directWeight
        )
        let meshDeform = mix(
            0.18 + motion.energy * 0.18,
            0.18 + (direct?.meshDeform ?? 0.18) * 0.54,
            weight: directWeight
        )

        return NativePerformerRigSample(
            torsoLeanDegrees: torsoLeanDegrees,
            shoulderTiltDegrees: shoulderTiltDegrees,
            hipRotationDegrees: hipRotationDegrees,
            headTiltDegrees: headTiltDegrees,
            headTurnDegrees: headTurnDegrees,
            hairFanDegrees: hairFanDegrees,
            hairDrift: hairDrift,
            skirtFlare: skirtFlare,
            leadLegDegrees: rightLegDegrees,
            trailLegDegrees: leftLegDegrees,
            armReachDegrees: abs(leftArmDegrees),
            armLiftDegrees: rightArmDegrees,
            bodyScaleX: bodyScaleX,
            bodyScaleY: bodyScaleY,
            echoSpread: echoSpread,
            pulseBloom: pulseBloom,
            stanceOffsetX: stanceOffsetX,
            stanceOffsetY: stanceOffsetY,
            leftArmDegrees: leftArmDegrees,
            rightArmDegrees: rightArmDegrees,
            leftLegDegrees: leftLegDegrees,
            rightLegDegrees: rightLegDegrees,
            torsoTwistDegrees: torsoTwistDegrees,
            skirtWave: skirtWave,
            tieSwingDegrees: tieSwingDegrees,
            ornamentPulse: ornamentPulse,
            meshDeform: meshDeform,
            displayLabel: usesDirectBinaryChannels
                ? "ROB CH \(motionSample.currentClip.index + 1) / palette \(posePalette.isEmpty ? 0 : (motionSample.currentClip.index + cutIndex) % posePalette.count)"
                : "POSE \(motionSample.currentClip.index + 1) / palette \(posePalette.isEmpty ? 0 : (motionSample.currentClip.index + cutIndex) % posePalette.count)"
        )
    }

    private func interpolate(_ start: Double, _ end: Double, progress: Double) -> Double {
        start + (end - start) * progress
    }

    private func mix(_ start: Double, _ end: Double, weight: Double) -> Double {
        let clampedWeight = min(max(weight, 0), 1)
        return start + (end - start) * clampedWeight
    }

    private func clampUnit(_ value: Double) -> Double {
        min(max(value, 0), 1)
    }

    private func interpolatedRoleMetrics(
        from current: NativePerformerMotionRoleMetrics?,
        to next: NativePerformerMotionRoleMetrics?,
        progress: Double
    ) -> NativePerformerMotionRoleMetrics? {
        switch (current, next) {
        case let (current?, next?):
            return current.interpolated(to: next, progress: progress)
        case let (current?, nil):
            return current
        case let (nil, next?):
            return next
        case (nil, nil):
            return nil
        }
    }

    private static func makeDirectBinaryManifest(
        songID: String,
        headerData: Data,
        motionData: Data,
        motionHeaderName: String,
        motionBinaryName: String
    ) -> NativePerformerMotionManifest? {
        guard motionData.count >= 16 else {
            return nil
        }

        let descriptorCount = Int(headerData.motionU32LE(at: 32))
        let metaOffset = Int(headerData.motionU32LE(at: 36))
        let poseGroupCount = Int(headerData.motionU32LE(at: 64))
        let posePalette = parsePosePalette(from: headerData, poseGroupCount: poseGroupCount)
        let clipGroups = parseClipGroups(from: motionData)
        guard !clipGroups.isEmpty else {
            return nil
        }

        let clips = clipGroups.enumerated().compactMap { index, group -> NativePerformerMotionClip? in
            let nextStart = index + 1 < clipGroups.count ? clipGroups[index + 1].start0 : motionData.count
            let block0Range = group.start0..<group.start1
            let block1Range = group.start1..<group.start2
            let block2Range = group.start2..<group.start3
            let block3Range = group.start3..<nextStart
            guard block0Range.upperBound <= motionData.count,
                  block1Range.upperBound <= motionData.count,
                  block2Range.upperBound <= motionData.count,
                  block3Range.upperBound <= motionData.count,
                  block0Range.lowerBound < block0Range.upperBound,
                  block2Range.lowerBound < block2Range.upperBound else {
                return nil
            }

            let block0 = motionData.subdata(in: block0Range)
            let block1 = motionData.subdata(in: block1Range)
            let block2 = motionData.subdata(in: block2Range)
            let block3 = motionData.subdata(in: block3Range)
            let metadataWords = stride(from: 0, to: block1.count - block1.count % 4, by: 4).map {
                block1.motionU32LE(at: $0)
            }
            let windowStats = motionWindowStats(from: block2, windowCount: 10)
            let controlWord = block0.motionU32LE(at: 0)
            let curveHintCount = Int(block2.motionU32LE(at: 0))
            let bindingCount = block3.count / 2
            let roleMetrics = buildRoleMetrics(
                windowStats: windowStats,
                controlWord: controlWord,
                metadataWords: metadataWords
            )
            let aggregateRange = windowStats.reduce(0.0) { partialResult, stat in
                partialResult + stat.range
            } / Double(max(windowStats.count, 1))
            let aggregateEnergy = windowStats.reduce(0.0) { partialResult, stat in
                partialResult + stat.energy
            } / Double(max(windowStats.count, 1))

            return NativePerformerMotionClip(
                index: index,
                controlWordHex: String(format: "0x%08X", controlWord),
                curveHintCount: curveHintCount,
                metadataCount: metadataWords.count,
                bindingCount: bindingCount,
                curvePayloadSize: block2.count,
                bindingPayloadSize: block3.count,
                energy: min(1.0, max(0.18, 0.22 + roleMetrics.meshDeform * 0.52 + aggregateEnergy * 0.18)),
                sway: roleMetrics.coreSway,
                lift: min(1.0, max(0.0, roleMetrics.coreLift)),
                tiltDegrees: roleMetrics.coreTwist * 16.0 + roleMetrics.headTilt * 3.0,
                focus: roleMetrics.headTurn,
                stride: min(1.0, max(0.0, (abs(roleMetrics.leftLegDrive) + abs(roleMetrics.rightLegDrive)) * 0.5)),
                trail: min(1.0, max(0.0, 0.16 + roleMetrics.skirtWave * 0.54 + abs(roleMetrics.tieSwing) * 0.12)),
                pulse: min(1.0, max(0.0, roleMetrics.ornamentPulse)),
                layerSplit: min(
                    1.0,
                    max(
                        0.0,
                        0.16
                            + abs(roleMetrics.rightArmSwing - roleMetrics.leftArmSwing) * 0.18
                            + aggregateRange / 18.0
                    )
                ),
                seedHex: String(format: "%08X", controlWord ^ UInt32(index * 0x45D9) ^ block1.motionU32LE(at: 0)),
                roleMetrics: roleMetrics
            )
        }

        guard !clips.isEmpty else {
            return nil
        }

        return NativePerformerMotionManifest(
            songID: songID,
            presentationMode: "rob-motion-direct",
            motionHeader: motionHeaderName,
            motionBinary: motionBinaryName,
            descriptorCount: descriptorCount,
            metaOffset: metaOffset,
            poseGroupCount: poseGroupCount,
            posePalette: posePalette,
            clipCount: clips.count,
            clips: clips,
            sourceMode: "direct-binary"
        )
    }

    private static func parsePosePalette(from headerData: Data, poseGroupCount: Int) -> [Int] {
        guard headerData.count >= 80, poseGroupCount > 0 else {
            return []
        }

        let paletteEnd = min(headerData.count, 80 + poseGroupCount * 8)
        return stride(from: 80, to: paletteEnd, by: 8).map {
            Int(headerData.motionU32LE(at: $0))
        }
    }

    private static func parseClipGroups(from motionData: Data) -> [MotionClipGroup] {
        let headerSize = Int(motionData.motionU32LE(at: 0))
        guard headerSize > 0, headerSize <= motionData.count else {
            return []
        }

        return stride(from: 0, to: headerSize, by: 16).compactMap { offset in
            guard offset + 16 <= motionData.count else {
                return nil
            }
            let start0 = Int(motionData.motionU32LE(at: offset))
            let start1 = Int(motionData.motionU32LE(at: offset + 4))
            let start2 = Int(motionData.motionU32LE(at: offset + 8))
            let start3 = Int(motionData.motionU32LE(at: offset + 12))
            guard start0 >= headerSize,
                  start0 < start1,
                  start1 <= start2,
                  start2 < start3,
                  start3 <= motionData.count else {
                return nil
            }
            return MotionClipGroup(start0: start0, start1: start1, start2: start2, start3: start3)
        }
    }

    private static func motionWindowStats(from block: Data, windowCount: Int) -> [MotionWindowStats] {
        guard !block.isEmpty else {
            return Array(repeating: .zero, count: windowCount)
        }

        return (0..<windowCount).map { windowIndex in
            let start = block.count * windowIndex / windowCount
            let end = block.count * (windowIndex + 1) / windowCount
            let alignedEnd = end - ((end - start) % 4)
            guard start < alignedEnd else {
                return .zero
            }

            var values: [Double] = []
            var zeroCount = 0

            for offset in stride(from: start, to: alignedEnd, by: 4) {
                let bits = block.motionU32LE(at: offset)
                let value = Double(block.motionF32LE(at: offset))
                guard value.isFinite, abs(value) <= 32 else {
                    continue
                }
                if abs(value) < 0.0005 {
                    if bits == 0 {
                        zeroCount += 1
                    }
                    continue
                }
                values.append(value)
            }

            if values.count < 6 {
                let bytes = Array(block[start..<end])
                guard !bytes.isEmpty else {
                    return .zero
                }
                let normalized = bytes.map { (Double($0) / 255.0) * 2.0 - 1.0 }
                let mean = normalized.reduce(0, +) / Double(normalized.count)
                let energy = normalized.map { abs($0) }.reduce(0, +) / Double(normalized.count)
                let range = (normalized.max() ?? 0) - (normalized.min() ?? 0)
                let balance = normalized.reduce(0.0) { partialResult, value in
                    partialResult + (value >= 0 ? 1.0 : -1.0)
                } / Double(normalized.count)
                let deltas = zip(normalized, normalized.dropFirst()).map { abs($1 - $0) }
                let deltaEnergy = deltas.isEmpty ? energy : deltas.reduce(0, +) / Double(deltas.count)
                return MotionWindowStats(
                    mean: mean,
                    energy: energy,
                    range: range,
                    balance: balance,
                    deltaEnergy: deltaEnergy
                )
            }

            let mean = values.reduce(0, +) / Double(values.count)
            let energy = values.map { abs($0) }.reduce(0, +) / Double(values.count)
            let range = (values.max() ?? 0) - (values.min() ?? 0)
            let balance = values.reduce(0.0) { partialResult, value in
                partialResult + (value >= 0 ? 1.0 : -1.0)
            } / Double(values.count)
            let deltas = zip(values, values.dropFirst()).map { abs($1 - $0) }
            let deltaEnergy = deltas.isEmpty ? energy : deltas.reduce(0, +) / Double(deltas.count)
            let zeroBias = Double(zeroCount) / Double(max(values.count + zeroCount, 1))

            return MotionWindowStats(
                mean: mean,
                energy: energy,
                range: range,
                balance: balance * (1.0 - zeroBias * 0.25),
                deltaEnergy: deltaEnergy
            )
        }
    }

    private static func buildRoleMetrics(
        windowStats: [MotionWindowStats],
        controlWord: UInt32,
        metadataWords: [UInt32]
    ) -> NativePerformerMotionRoleMetrics {
        func stat(_ index: Int) -> MotionWindowStats {
            guard !windowStats.isEmpty else {
                return .zero
            }
            return windowStats[min(max(index, 0), windowStats.count - 1)]
        }

        let controlBiasA = signedUnit16(from: controlWord, shift: 0)
        let controlBiasB = signedUnit16(from: controlWord, shift: 8)
        let metadata0 = metadataWords.indices.contains(0) ? metadataWords[0] : 0
        let metadata1 = metadataWords.indices.contains(1) ? metadataWords[1] : 0
        let metadata2 = metadataWords.indices.contains(2) ? metadataWords[2] : 0
        let metadata3 = metadataWords.indices.contains(3) ? metadataWords[3] : 0
        let metadata4 = metadataWords.indices.contains(4) ? metadataWords[4] : 0
        let metadata19 = metadataWords.indices.contains(19) ? metadataWords[19] : 0
        let metadata20 = metadataWords.indices.contains(20) ? metadataWords[20] : 0
        let metadata21 = metadataWords.indices.contains(21) ? metadataWords[21] : 0

        let earlyEnergy = (stat(0).energy + stat(1).energy) * 0.5
        let bodyRange = (stat(0).range + stat(1).range) * 0.5
        let lateDelta = (stat(8).deltaEnergy + stat(9).deltaEnergy) * 0.5

        let coreSway = normalizedSigned(
            stat(0).mean * 1.08 + stat(1).balance * 0.42 + controlBiasA * 0.38,
            scale: 1.3
        )
        let coreLift = normalizedUnit(
            0.18
                + earlyEnergy * 0.36
                + stat(0).deltaEnergy * 0.12
                + unit16(from: metadata4, shift: 2) * 0.22,
            scale: 1.0
        )
        let coreTwist = normalizedSigned(
            stat(1).mean * 1.12
                + stat(1).balance * 0.24
                + signedUnit16(from: metadata3, shift: 4) * 0.36,
            scale: 1.45
        )
        let headTilt = normalizedSigned(
            stat(2).mean * 1.18 + stat(2).balance * 0.28 + controlBiasB * 0.16,
            scale: 1.3
        )
        let headTurn = normalizedSigned(
            stat(2).deltaEnergy * 0.52
                + signedUnit16(from: metadata19, shift: 4) * 0.48
                - stat(2).balance * 0.14,
            scale: 1.05
        )
        let leftArmSwing = normalizedSigned(
            stat(3).mean * 1.06
                - stat(3).balance * 0.18
                + signedUnit16(from: metadata0, shift: 4) * 0.28,
            scale: 1.4
        )
        let rightArmSwing = normalizedSigned(
            stat(4).mean * 1.06
                + stat(4).balance * 0.18
                + signedUnit16(from: metadata1, shift: 12) * 0.28,
            scale: 1.4
        )
        let leftLegDrive = normalizedSigned(
            stat(7).mean * 0.94
                - stat(7).deltaEnergy * 0.16
                + signedUnit16(from: metadata2, shift: 0) * 0.22,
            scale: 1.55
        )
        let rightLegDrive = normalizedSigned(
            stat(8).mean * 0.94
                + stat(8).deltaEnergy * 0.16
                + signedUnit16(from: metadata2, shift: 12) * 0.22,
            scale: 1.55
        )
        let skirtWave = normalizedUnit(
            0.1
                + ((stat(5).energy + stat(6).energy) * 0.5) * 0.34
                + ((stat(5).range + stat(6).range) * 0.5) / 14.0 * 0.22
                + unit16(from: metadata20, shift: 8) * 0.14,
            scale: 1.0
        )
        let tieSwing = normalizedSigned(
            stat(6).mean * 0.94
                + stat(6).deltaEnergy * 0.2
                + signedUnit16(from: metadata21, shift: 0) * 0.22,
            scale: 1.22
        )
        let ornamentPulse = normalizedUnit(
            0.12
                + stat(9).deltaEnergy * 0.32
                + stat(9).energy * 0.18
                + unit16(from: metadata19, shift: 12) * 0.16,
            scale: 1.0
        )
        let meshDeform = normalizedUnit(
            0.16
                + earlyEnergy * 0.12
                + bodyRange / 16.0 * 0.22
                + lateDelta * 0.2
                + unit16(from: metadata0 ^ metadata1, shift: 2) * 0.14,
            scale: 1.0
        )

        return NativePerformerMotionRoleMetrics(
            coreSway: coreSway,
            coreLift: coreLift,
            coreTwist: coreTwist,
            headTilt: headTilt,
            headTurn: headTurn,
            leftArmSwing: leftArmSwing,
            rightArmSwing: rightArmSwing,
            leftLegDrive: leftLegDrive,
            rightLegDrive: rightLegDrive,
            skirtWave: skirtWave,
            tieSwing: tieSwing,
            ornamentPulse: ornamentPulse,
            meshDeform: meshDeform
        )
    }

    private static func normalizedSigned(_ value: Double, scale: Double) -> Double {
        let resolvedScale = max(0.0001, scale)
        return min(max(value / resolvedScale, -1.0), 1.0)
    }

    private static func normalizedUnit(_ value: Double, scale: Double) -> Double {
        let resolvedScale = max(0.0001, scale)
        return min(max(value / resolvedScale, 0.0), 1.0)
    }

    private static func unit16(from value: UInt32, shift: Int) -> Double {
        Double((value >> shift) & 0xFFFF) / 65535.0
    }

    private static func signedUnit16(from value: UInt32, shift: Int) -> Double {
        unit16(from: value, shift: shift) * 2.0 - 1.0
    }
}

struct NativePerformerMotionClip: Decodable, Identifiable {
    let index: Int
    let controlWordHex: String
    let curveHintCount: Int
    let metadataCount: Int
    let bindingCount: Int
    let curvePayloadSize: Int
    let bindingPayloadSize: Int
    let energy: Double
    let sway: Double
    let lift: Double
    let tiltDegrees: Double
    let focus: Double
    let stride: Double
    let trail: Double
    let pulse: Double
    let layerSplit: Double
    let seedHex: String
    let roleMetrics: NativePerformerMotionRoleMetrics?

    var id: Int { index }
}

struct NativePerformerMotionSample {
    let currentClip: NativePerformerMotionClip
    let nextClip: NativePerformerMotionClip
    let transitionProgress: Double
    let sway: Double
    let lift: Double
    let tiltDegrees: Double
    let focus: Double
    let stride: Double
    let trail: Double
    let pulse: Double
    let energy: Double
    let layerSplit: Double
    let roleMetrics: NativePerformerMotionRoleMetrics?
    let displayLabel: String
}

struct NativePerformerRigSample {
    let torsoLeanDegrees: Double
    let shoulderTiltDegrees: Double
    let hipRotationDegrees: Double
    let headTiltDegrees: Double
    let headTurnDegrees: Double
    let hairFanDegrees: Double
    let hairDrift: Double
    let skirtFlare: Double
    let leadLegDegrees: Double
    let trailLegDegrees: Double
    let armReachDegrees: Double
    let armLiftDegrees: Double
    let bodyScaleX: Double
    let bodyScaleY: Double
    let echoSpread: Double
    let pulseBloom: Double
    let stanceOffsetX: Double
    let stanceOffsetY: Double
    let leftArmDegrees: Double
    let rightArmDegrees: Double
    let leftLegDegrees: Double
    let rightLegDegrees: Double
    let torsoTwistDegrees: Double
    let skirtWave: Double
    let tieSwingDegrees: Double
    let ornamentPulse: Double
    let meshDeform: Double
    let displayLabel: String
}

private struct MotionClipGroup {
    let start0: Int
    let start1: Int
    let start2: Int
    let start3: Int
}

private struct MotionWindowStats {
    let mean: Double
    let energy: Double
    let range: Double
    let balance: Double
    let deltaEnergy: Double

    static let zero = MotionWindowStats(mean: 0, energy: 0, range: 0, balance: 0, deltaEnergy: 0)
}

private extension Data {
    func motionU32LE(at offset: Int) -> UInt32 {
        guard offset >= 0, offset + 4 <= count else {
            return 0
        }
        var value: UInt32 = 0
        _ = Swift.withUnsafeMutableBytes(of: &value) { destination in
            copyBytes(to: destination, from: offset..<(offset + 4))
        }
        return UInt32(littleEndian: value)
    }

    func motionF32LE(at offset: Int) -> Float {
        Float(bitPattern: motionU32LE(at: offset))
    }
}
