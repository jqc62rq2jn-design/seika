import Foundation

enum NativePerformerMeshMaterialRole: String, Hashable {
    case body
    case outer
    case skirt
    case sleeve
    case tie
    case belt
    case skin
    case ornament
}

enum NativePerformerMeshPanelCategory: String, Hashable {
    case sleeve
    case chest
    case tie
    case skirtFront
    case skirtLeft
    case skirtRight
    case belt
    case jacketLeft
    case jacketRight
    case sakura
}

enum NativePerformerMeshPanelSide: String, Hashable {
    case left
    case center
    case right
}

struct NativePerformerMeshControlSignal: Hashable {
    let sourceLabel: String
    let scalar: Double
}

enum NativePerformerMeshNodeTransformType: String, Hashable {
    case exp = "EXP"
    case osg = "OSG"
}

struct NativePerformerMeshNodeTransform: Hashable {
    let name: String
    let type: NativePerformerMeshNodeTransformType
    let positionX: Double
    let positionY: Double
    let positionZ: Double
    let rotationXDegrees: Double
    let rotationYDegrees: Double
    let rotationZDegrees: Double
    let scaleX: Double
    let scaleY: Double
    let scaleZ: Double
}

struct NativePerformerMeshBindPose: Hashable {
    let offsetX: Double
    let offsetY: Double
    let depth: Double
    let pitchDegrees: Double
    let yawDegrees: Double
    let rollDegrees: Double
    let widthScale: Double
    let heightScale: Double
    let sourceCount: Int
}

enum NativePerformerMeshAnchorRole: String, CaseIterable, Hashable {
    case core
    case head
    case leftShoulder
    case rightShoulder
    case leftLeg
    case rightLeg

    var shortLabel: String {
        switch self {
        case .core:
            return "CORE"
        case .head:
            return "HEAD"
        case .leftShoulder:
            return "LSH"
        case .rightShoulder:
            return "RSH"
        case .leftLeg:
            return "LLEG"
        case .rightLeg:
            return "RLEG"
        }
    }
}

struct NativePerformerMeshAnchorPose: Hashable {
    let role: NativePerformerMeshAnchorRole
    let sourceName: String
    let offsetX: Double
    let offsetY: Double
    let depth: Double
    let pitchDegrees: Double
    let yawDegrees: Double
    let rollDegrees: Double
    let scaleX: Double
    let scaleY: Double
}

struct NativePerformerMeshPanelDescriptor: Identifiable, Hashable {
    let meshName: String
    let stem: String
    let category: NativePerformerMeshPanelCategory
    let side: NativePerformerMeshPanelSide
    let ordinal: Int?
    let materialRole: NativePerformerMeshMaterialRole
    let jointNames: [String]
    let controlNodeNames: [String]
    let edgeNames: [String]
    let controlSignals: [NativePerformerMeshControlSignal]
    let expressionCount: Int
    let bindPose: NativePerformerMeshBindPose?

    var id: String {
        meshName
    }

    var jointInfluence: Double {
        let divisor: Double = category == .tie ? 5.0 : 2.0
        return min(1.0, Double(jointNames.count) / divisor)
    }

    var controlInfluence: Double {
        let scalarAverage: Double
        if controlSignals.isEmpty {
            scalarAverage = 0
        } else {
            scalarAverage = controlSignals.map(\.scalar).reduce(0, +) / Double(controlSignals.count)
        }
        return min(
            1.0,
            scalarAverage * 0.72
                + Double(controlNodeNames.count) * 0.18
                + Double(expressionCount) * 0.06
        )
    }

    var liftBias: Double {
        let legBias = signalBias(matching: ["momo", "asi", "toe", "hiza", "sune"])
        let armBias = signalBias(matching: ["te_", "waki", "ude", "kata"])
        return min(1.0, max(0.14, legBias * 0.72 + armBias * 0.32 + controlInfluence * 0.18))
    }

    var swayBias: Double {
        let directionalSignal = controlSignals.reduce(0.0) { partialResult, signal in
            let lower = signal.sourceLabel.lowercased()
            let signedScalar: Double
            if lower.contains("_l_") || lower.hasSuffix("_l") {
                signedScalar = -signal.scalar
            } else if lower.contains("_r_") || lower.hasSuffix("_r") {
                signedScalar = signal.scalar
            } else {
                signedScalar = signal.scalar * 0.18
            }
            return partialResult + signedScalar
        }
        if directionalSignal != 0 {
            return max(-1.0, min(1.0, directionalSignal))
        }
        switch side {
        case .left:
            return -0.36
        case .center:
            return 0
        case .right:
            return 0.36
        }
    }

    var spreadBias: Double {
        let categoryBias: Double
        switch category {
        case .skirtFront, .skirtLeft, .skirtRight:
            categoryBias = 0.22
        case .jacketLeft, .jacketRight:
            categoryBias = 0.16
        case .tie:
            categoryBias = 0.12
        case .sleeve:
            categoryBias = 0.1
        case .sakura:
            categoryBias = 0.28
        case .belt, .chest:
            categoryBias = 0.08
        }
        return min(1.0, categoryBias + jointInfluence * 0.34 + controlInfluence * 0.42)
    }

    var shimmerBias: Double {
        let ornamentBoost = materialRole == .ornament ? 0.24 : 0
        return min(1.0, Double(edgeNames.count) * 0.16 + controlInfluence * 0.24 + ornamentBoost)
    }

    private func signalBias(matching keywords: [String]) -> Double {
        let matchingSignals = controlSignals.filter { signal in
            let lower = signal.sourceLabel.lowercased()
            return keywords.contains(where: { lower.contains($0) })
        }
        guard !matchingSignals.isEmpty else {
            return 0
        }
        return min(1.0, matchingSignals.map(\.scalar).reduce(0, +))
    }

    func withBindPose(_ bindPose: NativePerformerMeshBindPose?) -> NativePerformerMeshPanelDescriptor {
        NativePerformerMeshPanelDescriptor(
            meshName: meshName,
            stem: stem,
            category: category,
            side: side,
            ordinal: ordinal,
            materialRole: materialRole,
            jointNames: jointNames,
            controlNodeNames: controlNodeNames,
            edgeNames: edgeNames,
            controlSignals: controlSignals,
            expressionCount: expressionCount,
            bindPose: bindPose
        )
    }
}

struct NativePerformerMaterialPack {
    let bodyDiffuseURL: URL?
    let bodyNormalURL: URL?
    let detailDiffuseURL: URL?
    let detailNormalURL: URL?
    let tieDiffuseURL: URL?
    let tieNormalURL: URL?
    let skirtDiffuseURL: URL?
    let skirtNormalURL: URL?
    let skinDiffuseURL: URL?
    let beltDiffuseURL: URL?
    let beltNormalURL: URL?
    let ornamentDiffuseURL: URL?
    let indexedItemTextureURLs: [Int: URL]

    static func make(for assets: NativeSongRuntimeAssets) -> NativePerformerMaterialPack {
        var indexedItemTextureURLs: [Int: URL] = [:]
        for url in assets.itemTextureURLs {
            guard let index = itemTextureIndex(from: url) else {
                continue
            }
            indexedItemTextureURLs[index] = url
        }
        return NativePerformerMaterialPack(
            bodyDiffuseURL: assets.itemTextureURL(index: 8) ?? assets.itemTextureURL(index: 10) ?? assets.itemTextureURL(index: 0),
            bodyNormalURL: assets.itemTextureURL(index: 9) ?? assets.itemTextureURL(index: 11) ?? assets.itemTextureURL(index: 1),
            detailDiffuseURL: assets.itemTextureURL(index: 12) ?? assets.itemTextureURL(index: 14) ?? assets.itemTextureURL(index: 3),
            detailNormalURL: assets.itemTextureURL(index: 13) ?? assets.itemTextureURL(index: 16) ?? assets.itemTextureURL(index: 1),
            tieDiffuseURL: assets.itemTextureURL(index: 15) ?? assets.itemTextureURL(index: 29) ?? assets.itemTextureURL(index: 3),
            tieNormalURL: assets.itemTextureURL(index: 17) ?? assets.itemTextureURL(index: 1),
            skirtDiffuseURL: assets.itemTextureURL(index: 21) ?? assets.itemTextureURL(index: 29) ?? assets.itemTextureURL(index: 0),
            skirtNormalURL: assets.itemTextureURL(index: 23) ?? assets.itemTextureURL(index: 27) ?? assets.itemTextureURL(index: 1),
            skinDiffuseURL: assets.itemTextureURL(index: 7) ?? assets.itemTextureURL(index: 18) ?? assets.itemTextureURL(index: 2),
            beltDiffuseURL: assets.itemTextureURL(index: 29) ?? assets.itemTextureURL(index: 12) ?? assets.itemTextureURL(index: 0),
            beltNormalURL: assets.itemTextureURL(index: 30) ?? assets.itemTextureURL(index: 13) ?? assets.itemTextureURL(index: 1),
            ornamentDiffuseURL: assets.itemTextureURL(index: 12) ?? assets.itemTextureURL(index: 24) ?? assets.itemTextureURL(index: 3),
            indexedItemTextureURLs: indexedItemTextureURLs
        )
    }

    var authoredTextureCount: Int {
        var seen = Set<String>()
        for url in [
            bodyDiffuseURL,
            bodyNormalURL,
            detailDiffuseURL,
            detailNormalURL,
            tieDiffuseURL,
            tieNormalURL,
            skirtDiffuseURL,
            skirtNormalURL,
            skinDiffuseURL,
            beltDiffuseURL,
            beltNormalURL,
            ornamentDiffuseURL,
        ].compactMap({ $0 }) {
            seen.insert(url.path)
        }
        return seen.count
    }

    func diffuseURL(for role: NativePerformerMeshMaterialRole) -> URL? {
        switch role {
        case .body:
            return bodyDiffuseURL
        case .outer:
            return detailDiffuseURL ?? bodyDiffuseURL
        case .skirt:
            return skirtDiffuseURL ?? bodyDiffuseURL
        case .sleeve:
            return detailDiffuseURL ?? bodyDiffuseURL
        case .tie:
            return tieDiffuseURL ?? detailDiffuseURL
        case .belt:
            return beltDiffuseURL ?? detailDiffuseURL
        case .skin:
            return skinDiffuseURL ?? bodyDiffuseURL
        case .ornament:
            return ornamentDiffuseURL ?? detailDiffuseURL
        }
    }

    func highlightURL(for role: NativePerformerMeshMaterialRole) -> URL? {
        switch role {
        case .body:
            return bodyNormalURL ?? detailNormalURL
        case .outer:
            return detailNormalURL ?? bodyNormalURL
        case .skirt:
            return skirtNormalURL ?? detailNormalURL
        case .sleeve:
            return detailNormalURL ?? bodyNormalURL
        case .tie:
            return tieNormalURL ?? detailNormalURL
        case .belt:
            return beltNormalURL ?? detailNormalURL
        case .skin:
            return bodyNormalURL ?? detailNormalURL
        case .ornament:
            return detailNormalURL ?? tieNormalURL
        }
    }

    func directTextureURL(materialIndex: Int) -> URL? {
        indexedItemTextureURLs[materialIndex]
    }

    private static func itemTextureIndex(from url: URL) -> Int? {
        let stem = url.deletingPathExtension().lastPathComponent
        guard let suffix = stem.split(separator: "_").last else {
            return nil
        }
        return Int(suffix)
    }
}

struct NativePerformerMeshProfile {
    let meshPartNames: [String]
    let jointNames: [String]
    let controlNodeNames: [String]
    let materialLabels: [String]
    let panels: [NativePerformerMeshPanelDescriptor]
    let nodeTransforms: [NativePerformerMeshNodeTransform]
    let anchorPosesByRole: [NativePerformerMeshAnchorRole: NativePerformerMeshAnchorPose]
    let actualMeshes: [NativePerformerActualMeshGeometry]

    let leftSleeveMeshes: [String]
    let rightSleeveMeshes: [String]
    let chestMeshes: [String]
    let skirtFrontMeshes: [String]
    let skirtLeftMeshes: [String]
    let skirtRightMeshes: [String]
    let beltMeshes: [String]
    let jacketLeftMeshes: [String]
    let jacketRightMeshes: [String]
    let sakuraMeshes: [String]
    let tieJoints: [String]
    let sleeveJoints: [String]

    static func load(url: URL?) -> NativePerformerMeshProfile? {
        guard let url,
              let data = try? Data(contentsOf: url) else {
            return nil
        }

        let tokens = extractASCIIStrings(from: data)
        let values = tokens.map(\.value)
        let meshPartNames = uniqueStrings(
            values.filter { $0.hasPrefix("c_") && $0.hasSuffix("_osg") }
        ).sorted(by: stableCompare)
        let jointNames = uniqueStrings(
            values.filter { value in
                let lower = value.lowercased()
                return value.hasPrefix("j_") && lower.contains("wj")
            }
        ).sorted(by: stableCompare)
        let controlNodeNames = uniqueStrings(
            values.filter { value in
                let lower = value.lowercased()
                return value.hasPrefix("n_") && lower.contains("wj")
            }
        ).sorted(by: stableCompare)
        let materialLabels = uniqueStrings(
            values.filter(isMaterialLabel(_:))
        ).sorted(by: stableCompare)

        guard !meshPartNames.isEmpty || !jointNames.isEmpty else {
            return nil
        }

        let nodeTransforms = parseNodeTransforms(from: data)
        let anchorPosesByRole = parseAnchorPoses(from: data)
        let actualMeshes = parseActualMeshes(from: data)
        let panels = bindPanels(
            meshPartNames
            .compactMap { buildPanel(meshName: $0, tokens: tokens, jointNames: jointNames, controlNodeNames: controlNodeNames) }
            .sorted(by: panelCompare),
            using: nodeTransforms
        )

        return NativePerformerMeshProfile(
            meshPartNames: meshPartNames,
            jointNames: jointNames,
            controlNodeNames: controlNodeNames,
            materialLabels: materialLabels,
            panels: panels,
            nodeTransforms: nodeTransforms,
            anchorPosesByRole: anchorPosesByRole,
            actualMeshes: actualMeshes,
            leftSleeveMeshes: panels.filter { $0.category == .sleeve && $0.side == .left }.map(\.meshName),
            rightSleeveMeshes: panels.filter { $0.category == .sleeve && $0.side == .right }.map(\.meshName),
            chestMeshes: panels.filter { $0.category == .chest }.map(\.meshName),
            skirtFrontMeshes: panels.filter { $0.category == .skirtFront }.map(\.meshName),
            skirtLeftMeshes: panels.filter { $0.category == .skirtLeft }.map(\.meshName),
            skirtRightMeshes: panels.filter { $0.category == .skirtRight }.map(\.meshName),
            beltMeshes: panels.filter { $0.category == .belt }.map(\.meshName),
            jacketLeftMeshes: panels.filter { $0.category == .jacketLeft }.map(\.meshName),
            jacketRightMeshes: panels.filter { $0.category == .jacketRight }.map(\.meshName),
            sakuraMeshes: panels.filter { $0.category == .sakura }.map(\.meshName),
            tieJoints: jointNames.filter { $0.lowercased().contains("necktie") },
            sleeveJoints: jointNames.filter { $0.lowercased().contains("sleeve") }
        )
    }

    var meshPartCount: Int {
        meshPartNames.count
    }

    var jointCount: Int {
        jointNames.count
    }

    var controlNodeCount: Int {
        controlNodeNames.count
    }

    var formulaCount: Int {
        panels.reduce(0) { $0 + $1.expressionCount }
    }

    var panelCount: Int {
        panels.count
    }

    var nodeTransformCount: Int {
        nodeTransforms.count
    }

    var bindPoseCount: Int {
        panels.reduce(0) { $0 + ($1.bindPose != nil ? 1 : 0) }
    }

    var anchorRoleCount: Int {
        anchorPosesByRole.count
    }

    var actualMeshCount: Int {
        actualMeshes.count
    }

    var actualMeshDeformationBandCount: Int {
        actualMeshes.reduce(0) { partialResult, mesh in
            partialResult + mesh.bandCount
        }
    }

    var headAccessoryMeshCount: Int {
        actualMeshes.filter(\.isHeadAccessory).count
    }

    var headAccessoryMeshBandCount: Int {
        actualMeshes
            .filter(\.isHeadAccessory)
            .reduce(0) { partialResult, mesh in
                partialResult + mesh.bandCount
            }
    }

    var hasAuthoredMeshPanels: Bool {
        panelCount >= 12
    }

    var hasAuthoredBindPoses: Bool {
        bindPoseCount >= 12 && nodeTransformCount >= 24
    }

    var hasDynamicBindings: Bool {
        controlNodeCount >= 8 && formulaCount >= 8
    }

    var hasAnchoredSkeleton: Bool {
        anchorPosesByRole[.core] != nil
            && anchorPosesByRole[.leftShoulder] != nil
            && anchorPosesByRole[.rightShoulder] != nil
            && anchorPosesByRole[.leftLeg] != nil
            && anchorPosesByRole[.rightLeg] != nil
    }

    var hasActualMeshPlayback: Bool {
        actualMeshes.count >= 8
            && actualMeshes.contains(where: { $0.role == .body })
            && actualMeshes.contains(where: { $0.role == .skirt })
            && actualMeshes.contains(where: { $0.role == .tie })
    }

    var hasBandedActualMeshPlayback: Bool {
        hasActualMeshPlayback && actualMeshDeformationBandCount >= actualMeshes.count * 2
    }

    var hasHeadAccessoryActualMeshPlayback: Bool {
        headAccessoryMeshCount >= 2 && anchorPosesByRole[.head] != nil
    }

    var hasBandedHeadAccessoryActualMeshPlayback: Bool {
        hasHeadAccessoryActualMeshPlayback && headAccessoryMeshBandCount >= headAccessoryMeshCount * 2
    }

    var hasRenderableActualMeshPlayback: Bool {
        hasActualMeshPlayback || hasHeadAccessoryActualMeshPlayback
    }

    var shortLabel: String {
        let parts = [
            "SKT\(skirtFrontMeshes.count + skirtLeftMeshes.count + skirtRightMeshes.count)",
            "JKT\(jacketLeftMeshes.count + jacketRightMeshes.count)",
            "TIE\(tieJoints.count)",
            "SLV\(leftSleeveMeshes.count + rightSleeveMeshes.count)",
            "SAK\(sakuraMeshes.count)",
        ]
        return parts.joined(separator: "/")
    }

    var bindingShortLabel: String {
        "CTRL\(controlNodeCount)/FX\(formulaCount)"
    }

    var bindPoseShortLabel: String {
        "BIND\(bindPoseCount)/NODE\(nodeTransformCount)"
    }

    var anchorShortLabel: String {
        let roles = NativePerformerMeshAnchorRole.allCases.filter { anchorPosesByRole[$0] != nil }
        guard !roles.isEmpty else {
            return "ANCH0"
        }
        return roles.map(\.shortLabel).joined(separator: "/")
    }

    var actualMeshShortLabel: String {
        guard !actualMeshes.isEmpty else {
            return "ACT0"
        }
        let bodyCount = actualMeshes.filter { $0.role == .body || $0.role == .outer }.count
        let skirtCount = actualMeshes.filter { $0.role == .skirt }.count
        let sleeveCount = actualMeshes.filter { $0.role == .sleeve }.count
        let ornamentCount = actualMeshes.filter { $0.role == .ornament || $0.role == .effect }.count
        return "ACT\(actualMeshes.count)/BND\(actualMeshDeformationBandCount)/HED\(headAccessoryMeshCount)/BDY\(bodyCount)/SKT\(skirtCount)/SLV\(sleeveCount)/ORN\(ornamentCount)"
    }

    var sleevePanels: [NativePerformerMeshPanelDescriptor] {
        panels.filter { $0.category == .sleeve }
    }

    var chestPanels: [NativePerformerMeshPanelDescriptor] {
        panels.filter { $0.category == .chest }
    }

    var skirtFrontPanels: [NativePerformerMeshPanelDescriptor] {
        panels.filter { $0.category == .skirtFront }
    }

    var skirtLeftPanels: [NativePerformerMeshPanelDescriptor] {
        panels.filter { $0.category == .skirtLeft }
    }

    var skirtRightPanels: [NativePerformerMeshPanelDescriptor] {
        panels.filter { $0.category == .skirtRight }
    }

    var leftJacketPanels: [NativePerformerMeshPanelDescriptor] {
        panels.filter { $0.category == .jacketLeft }
    }

    var rightJacketPanels: [NativePerformerMeshPanelDescriptor] {
        panels.filter { $0.category == .jacketRight }
    }

    var sakuraPanels: [NativePerformerMeshPanelDescriptor] {
        panels.filter { $0.category == .sakura }
    }

    var tiePanel: NativePerformerMeshPanelDescriptor? {
        panels.first { $0.category == .tie }
    }

    var beltPanel: NativePerformerMeshPanelDescriptor? {
        panels.first { $0.category == .belt }
    }

    func anchorPose(for role: NativePerformerMeshAnchorRole) -> NativePerformerMeshAnchorPose? {
        anchorPosesByRole[role]
    }

    var renderPlaybackMeshes: [NativePerformerActualMeshGeometry] {
        let candidateMeshes: [NativePerformerActualMeshGeometry]
        if hasActualMeshPlayback {
            candidateMeshes = actualMeshes
        } else if hasHeadAccessoryActualMeshPlayback {
            candidateMeshes = actualMeshes.filter(\.isHeadAccessory)
        } else {
            candidateMeshes = []
        }

        return candidateMeshes.sorted {
            if $0.layerIndex != $1.layerIndex {
                return $0.layerIndex < $1.layerIndex
            }
            if $0.triangleCount != $1.triangleCount {
                return $0.triangleCount < $1.triangleCount
            }
            return $0.name < $1.name
        }
    }

    private struct ASCIIStringToken {
        let offset: Int
        let value: String
    }

    private struct AnchorRecord {
        let name: String
        let positionX: Double
        let positionY: Double
        let positionZ: Double
        let rotationXDegrees: Double
        let rotationYDegrees: Double
        let rotationZDegrees: Double
        let scaleX: Double
        let scaleY: Double
        let scaleZ: Double
    }

    private static func buildPanel(
        meshName: String,
        tokens: [ASCIIStringToken],
        jointNames: [String],
        controlNodeNames: [String]
    ) -> NativePerformerMeshPanelDescriptor? {
        let stem = meshName
            .replacingOccurrences(of: "c_", with: "")
            .replacingOccurrences(of: "_osg", with: "")
        guard let category = category(for: stem) else {
            return nil
        }

        let side = side(for: stem)
        let ordinal = ordinal(for: stem)
        let controlNodes = controlNodeNames.filter { controlName in
            controlName == "n_\(stem)_wj_ex" || controlName.hasPrefix("n_\(stem)_")
        }
        let expressions = controlNodes.flatMap { controlNode in
            formulas(near: controlNode, tokens: tokens)
        }
        let controlSignals = extractControlSignals(from: expressions)

        return NativePerformerMeshPanelDescriptor(
            meshName: meshName,
            stem: stem,
            category: category,
            side: side,
            ordinal: ordinal,
            materialRole: materialRole(for: category),
            jointNames: jointNames.filter { $0.hasPrefix("j_\(stem)") },
            controlNodeNames: controlNodes,
            edgeNames: uniqueStrings(
                tokens
                    .map(\.value)
                    .filter { $0.hasPrefix("e_\(stem)") }
            ),
            controlSignals: controlSignals,
            expressionCount: expressions.count,
            bindPose: nil
        )
    }

    private static func category(for stem: String) -> NativePerformerMeshPanelCategory? {
        if stem.hasPrefix("sleeve_") {
            return .sleeve
        }
        if stem.hasPrefix("opai_") {
            return .chest
        }
        if stem.hasPrefix("necktie") {
            return .tie
        }
        if stem == "skirt_f" {
            return .skirtFront
        }
        if stem.hasPrefix("skirt_l_") {
            return .skirtLeft
        }
        if stem.hasPrefix("skirt_r_") {
            return .skirtRight
        }
        if stem == "belt" {
            return .belt
        }
        if stem.hasPrefix("jacket_l_") {
            return .jacketLeft
        }
        if stem.hasPrefix("jacket_r_") {
            return .jacketRight
        }
        if stem.hasPrefix("sakura_") {
            return .sakura
        }
        return nil
    }

    private static func side(for stem: String) -> NativePerformerMeshPanelSide {
        let lower = stem.lowercased()
        if lower.contains("_l_") || lower.hasSuffix("_l") {
            return .left
        }
        if lower.contains("_r_") || lower.hasSuffix("_r") {
            return .right
        }
        return .center
    }

    private static func ordinal(for stem: String) -> Int? {
        let components = stem.split(separator: "_")
        guard let suffix = components.last,
              suffix.allSatisfy(\.isNumber) else {
            return nil
        }
        return Int(suffix)
    }

    private static func materialRole(for category: NativePerformerMeshPanelCategory) -> NativePerformerMeshMaterialRole {
        switch category {
        case .sleeve:
            return .sleeve
        case .chest:
            return .body
        case .tie:
            return .tie
        case .skirtFront, .skirtLeft, .skirtRight:
            return .skirt
        case .belt:
            return .belt
        case .jacketLeft, .jacketRight:
            return .outer
        case .sakura:
            return .ornament
        }
    }

    private static func formulas(near controlNode: String, tokens: [ASCIIStringToken]) -> [String] {
        guard let controlIndex = tokens.firstIndex(where: { $0.value == controlNode }) else {
            return []
        }

        var results: [String] = []
        var cursor = controlIndex + 1
        while cursor < tokens.count {
            let candidate = tokens[cursor].value
            if candidate.hasPrefix("=") {
                results.append(candidate)
                cursor += 1
                continue
            }
            if candidate.hasPrefix("n_") || candidate.hasPrefix("j_") || candidate.hasPrefix("c_") || candidate.hasPrefix("e_") {
                break
            }
            cursor += 1
        }
        return results
    }

    private static func parseNodeTransforms(from data: Data) -> [NativePerformerMeshNodeTransform] {
        guard let pointers = locateNodeTransformTypePointers(in: data),
              let tableStart = locateNodeTransformTableStart(in: data, typePointers: pointers) else {
            return []
        }

        var transforms: [NativePerformerMeshNodeTransform] = []
        var cursor = tableStart
        while cursor + 8 <= data.count {
            let typePointer = Int(data.u32LE(at: cursor))
            let recordOffset = Int(data.u32LE(at: cursor + 4))
            guard let type = pointers.type(for: typePointer),
                  recordOffset >= 0,
                  recordOffset + 40 <= data.count else {
                break
            }

            let namePointer = Int(data.u32LE(at: recordOffset))
            guard let name = cString(at: namePointer, in: data),
                  !name.isEmpty else {
                cursor += 8
                continue
            }

            let positionX = Double(data.f32LE(at: recordOffset + 4))
            let positionY = Double(data.f32LE(at: recordOffset + 8))
            let positionZ = Double(data.f32LE(at: recordOffset + 12))
            let rotationXDegrees = Double(data.f32LE(at: recordOffset + 16)) * 180.0 / .pi
            let rotationYDegrees = Double(data.f32LE(at: recordOffset + 20)) * 180.0 / .pi
            let rotationZDegrees = Double(data.f32LE(at: recordOffset + 24)) * 180.0 / .pi
            let scaleX = Double(data.f32LE(at: recordOffset + 28))
            let scaleY = Double(data.f32LE(at: recordOffset + 32))
            let scaleZ = Double(data.f32LE(at: recordOffset + 36))

            let isScaleReasonable = (0.1...4.0).contains(scaleX) && (0.1...4.0).contains(scaleY) && (0.1...4.0).contains(scaleZ)
            guard isScaleReasonable else {
                cursor += 8
                continue
            }

            transforms.append(
                NativePerformerMeshNodeTransform(
                    name: name,
                    type: type,
                    positionX: positionX,
                    positionY: positionY,
                    positionZ: positionZ,
                    rotationXDegrees: rotationXDegrees,
                    rotationYDegrees: rotationYDegrees,
                    rotationZDegrees: rotationZDegrees,
                    scaleX: scaleX,
                    scaleY: scaleY,
                    scaleZ: scaleZ
                )
            )
            cursor += 8
        }

        return transforms
    }

    private static func parseAnchorPoses(from data: Data) -> [NativePerformerMeshAnchorRole: NativePerformerMeshAnchorPose] {
        let records = extractAnchorRecords(from: data)
        guard !records.isEmpty else {
            return [:]
        }

        var grouped: [NativePerformerMeshAnchorRole: [AnchorRecord]] = [:]
        for record in records {
            guard let role = anchorRole(for: record.name) else {
                continue
            }
            grouped[role, default: []].append(record)
        }

        var results: [NativePerformerMeshAnchorRole: NativePerformerMeshAnchorPose] = [:]
        for role in NativePerformerMeshAnchorRole.allCases {
            guard let records = grouped[role], !records.isEmpty else {
                continue
            }
            results[role] = makeAnchorPose(role: role, records: records)
        }

        if results[.head] == nil, let core = results[.core] {
            results[.head] = NativePerformerMeshAnchorPose(
                role: .head,
                sourceName: "\(core.sourceName):fallback-head",
                offsetX: core.offsetX,
                offsetY: core.offsetY - 0.12,
                depth: core.depth - 0.02,
                pitchDegrees: core.pitchDegrees * 0.16,
                yawDegrees: core.yawDegrees * 0.12,
                rollDegrees: core.rollDegrees * 0.2,
                scaleX: 0.94,
                scaleY: 0.94
            )
        }

        return results
    }

    private static func extractAnchorRecords(from data: Data) -> [AnchorRecord] {
        let scanLimit = min(data.count - 40, 0x40_000)
        var recordsByName: [String: AnchorRecord] = [:]

        for offset in stride(from: 0, through: scanLimit, by: 4) {
            let namePointer = Int(data.u32LE(at: offset))
            guard let name = cString(at: namePointer, in: data),
                  name.hasPrefix("j_") || name.hasPrefix("kl_") || name.hasPrefix("e_") else {
                continue
            }

            let values = (0..<9).map { Double(data.f32LE(at: offset + 4 + $0 * 4)) }
            guard values.allSatisfy({ $0.isFinite && abs($0) < 10_000 }),
                  (0.1...4.0).contains(values[6]),
                  (0.1...4.0).contains(values[7]),
                  (0.1...4.0).contains(values[8]) else {
                continue
            }

            let motionMagnitude = values[0...5].reduce(0.0) { $0 + abs($1) }
            guard motionMagnitude > 0.0005 else {
                continue
            }

            let candidate = AnchorRecord(
                name: name,
                positionX: values[0],
                positionY: values[1],
                positionZ: values[2],
                rotationXDegrees: values[3] * 180.0 / .pi,
                rotationYDegrees: values[4] * 180.0 / .pi,
                rotationZDegrees: values[5] * 180.0 / .pi,
                scaleX: values[6],
                scaleY: values[7],
                scaleZ: values[8]
            )

            if let existing = recordsByName[name] {
                let existingMagnitude = abs(existing.positionX) + abs(existing.positionY) + abs(existing.positionZ)
                let candidateMagnitude = abs(candidate.positionX) + abs(candidate.positionY) + abs(candidate.positionZ)
                if candidateMagnitude <= existingMagnitude {
                    continue
                }
            }
            recordsByName[name] = candidate
        }

        return recordsByName.values.sorted { $0.name < $1.name }
    }

    private static func anchorRole(for name: String) -> NativePerformerMeshAnchorRole? {
        let lower = name.lowercased()
        if lower.contains("mune_b") || lower.contains("kosi_etc") {
            return .core
        }
        if lower.contains("kao") || lower.contains("kubi") {
            return .head
        }
        if lower.contains("waki_l") || lower.contains("ude_l") {
            return .leftShoulder
        }
        if lower.contains("waki_r") || lower.contains("ude_r") {
            return .rightShoulder
        }
        if lower.contains("sune_l") || lower.contains("asi_l") || lower.contains("toe_l") || lower.contains("momo_l") {
            return .leftLeg
        }
        if lower.contains("sune_r") || lower.contains("asi_r") || lower.contains("toe_r") || lower.contains("momo_r") {
            return .rightLeg
        }
        return nil
    }

    private static func makeAnchorPose(role: NativePerformerMeshAnchorRole, records: [AnchorRecord]) -> NativePerformerMeshAnchorPose {
        var weightedX = 0.0
        var weightedY = 0.0
        var weightedZ = 0.0
        var weightedPitch = 0.0
        var weightedYaw = 0.0
        var weightedRoll = 0.0
        var weightedScaleX = 0.0
        var weightedScaleY = 0.0
        var totalWeight = 0.0

        for record in records {
            let weight = anchorWeight(for: role, name: record.name)
            totalWeight += weight
            weightedX += record.positionX * weight
            weightedY += record.positionY * weight
            weightedZ += record.positionZ * weight
            weightedPitch += record.rotationXDegrees * weight
            weightedYaw += record.rotationYDegrees * weight
            weightedRoll += record.rotationZDegrees * weight
            weightedScaleX += record.scaleX * weight
            weightedScaleY += record.scaleY * weight
        }

        let leadRecord = records.max { anchorWeight(for: role, name: $0.name) < anchorWeight(for: role, name: $1.name) } ?? records[0]
        return NativePerformerMeshAnchorPose(
            role: role,
            sourceName: leadRecord.name,
            offsetX: weightedX / max(totalWeight, 0.0001),
            offsetY: -(weightedY / max(totalWeight, 0.0001)) * 1.8,
            depth: weightedZ / max(totalWeight, 0.0001),
            pitchDegrees: weightedPitch / max(totalWeight, 0.0001),
            yawDegrees: weightedYaw / max(totalWeight, 0.0001),
            rollDegrees: weightedRoll / max(totalWeight, 0.0001),
            scaleX: weightedScaleX / max(totalWeight, 0.0001),
            scaleY: weightedScaleY / max(totalWeight, 0.0001)
        )
    }

    private static func anchorWeight(for role: NativePerformerMeshAnchorRole, name: String) -> Double {
        let lower = name.lowercased()
        switch role {
        case .core:
            if lower.contains("mune_b") {
                return 1.2
            }
            if lower.contains("kosi_etc") {
                return 1.0
            }
        case .head:
            if lower.contains("kao") {
                return 1.2
            }
            if lower.contains("kubi") {
                return 1.0
            }
        case .leftShoulder:
            if lower.contains("waki_l") {
                return 1.15
            }
            if lower.contains("ude_l") {
                return 1.0
            }
        case .rightShoulder:
            if lower.contains("waki_r") {
                return 1.15
            }
            if lower.contains("ude_r") {
                return 1.0
            }
        case .leftLeg:
            if lower.contains("asi_l") {
                return 1.1
            }
            if lower.contains("sune_l") {
                return 1.0
            }
            if lower.contains("toe_l") {
                return 0.92
            }
            if lower.contains("momo_l") {
                return 0.86
            }
        case .rightLeg:
            if lower.contains("asi_r") {
                return 1.1
            }
            if lower.contains("sune_r") {
                return 1.0
            }
            if lower.contains("toe_r") {
                return 0.92
            }
            if lower.contains("momo_r") {
                return 0.86
            }
        }
        return 0.8
    }

    private struct NodeTransformTypePointers {
        let exp: Int
        let osg: Int

        func type(for pointer: Int) -> NativePerformerMeshNodeTransformType? {
            switch pointer {
            case exp:
                return .exp
            case osg:
                return .osg
            default:
                return nil
            }
        }
    }

    private static func locateNodeTransformTypePointers(in data: Data) -> NodeTransformTypePointers? {
        guard let expRange = data.range(of: Data("EXP\0".utf8)),
              let osgRange = data.range(of: Data("OSG\0".utf8)) else {
            return nil
        }
        return NodeTransformTypePointers(exp: expRange.lowerBound, osg: osgRange.lowerBound)
    }

    private static func locateNodeTransformTableStart(in data: Data, typePointers: NodeTransformTypePointers) -> Int? {
        let scanLimit = min(data.count - 8, 0x40_000)
        var bestStart: Int?
        var bestCount = 0

        for offset in stride(from: 0, through: scanLimit, by: 4) {
            let typePointer = Int(data.u32LE(at: offset))
            let recordOffset = Int(data.u32LE(at: offset + 4))
            guard typePointers.type(for: typePointer) != nil,
                  recordOffset >= 0,
                  recordOffset < data.count,
                  recordOffset.isMultiple(of: 0x20) else {
                continue
            }

            var count = 0
            var cursor = offset
            while cursor + 8 <= data.count {
                let candidateType = Int(data.u32LE(at: cursor))
                let candidateRecord = Int(data.u32LE(at: cursor + 4))
                guard typePointers.type(for: candidateType) != nil,
                      candidateRecord >= 0,
                      candidateRecord < data.count,
                      candidateRecord.isMultiple(of: 0x20) else {
                    break
                }
                count += 1
                cursor += 8
            }

            if count > bestCount {
                bestStart = offset
                bestCount = count
            }
        }

        guard bestCount >= 12 else {
            return nil
        }
        return bestStart
    }

    private static func cString(at offset: Int, in data: Data) -> String? {
        guard offset >= 0, offset < data.count else {
            return nil
        }
        let suffix = data[offset...]
        guard let endIndex = suffix.firstIndex(of: 0) else {
            return nil
        }
        let bytes = data[offset..<endIndex]
        guard !bytes.isEmpty else {
            return nil
        }
        let candidate = String(decoding: bytes, as: UTF8.self)
        return candidate.isEmpty ? nil : candidate
    }

    private static func bindPanels(
        _ panels: [NativePerformerMeshPanelDescriptor],
        using nodeTransforms: [NativePerformerMeshNodeTransform]
    ) -> [NativePerformerMeshPanelDescriptor] {
        panels.map { panel in
            panel.withBindPose(makeBindPose(for: panel, using: nodeTransforms))
        }
    }

    private static func makeBindPose(
        for panel: NativePerformerMeshPanelDescriptor,
        using nodeTransforms: [NativePerformerMeshNodeTransform]
    ) -> NativePerformerMeshBindPose? {
        let matchedTransforms = matchingNodeTransforms(for: panel, in: nodeTransforms)
        guard !matchedTransforms.isEmpty else {
            return nil
        }

        let exactJoints = Set(panel.jointNames)
        let exactControls = Set(panel.controlNodeNames)
        let exactEdges = Set(panel.edgeNames)
        var totalWeight = 0.0
        var weightedX = 0.0
        var weightedY = 0.0
        var weightedZ = 0.0
        var weightedPitch = 0.0
        var weightedYaw = 0.0
        var weightedRoll = 0.0
        var weightedScaleX = 0.0
        var weightedScaleY = 0.0
        var minX = Double.greatestFiniteMagnitude
        var maxX = -Double.greatestFiniteMagnitude
        var minY = Double.greatestFiniteMagnitude
        var maxY = -Double.greatestFiniteMagnitude

        for transform in matchedTransforms {
            let weight = bindWeight(
                for: transform,
                panel: panel,
                exactJoints: exactJoints,
                exactControls: exactControls,
                exactEdges: exactEdges
            )
            totalWeight += weight
            weightedX += transform.positionX * weight
            weightedY += transform.positionY * weight
            weightedZ += transform.positionZ * weight
            weightedPitch += transform.rotationXDegrees * weight
            weightedYaw += transform.rotationYDegrees * weight
            weightedRoll += transform.rotationZDegrees * weight
            weightedScaleX += transform.scaleX * weight
            weightedScaleY += transform.scaleY * weight
            minX = min(minX, transform.positionX)
            maxX = max(maxX, transform.positionX)
            minY = min(minY, transform.positionY)
            maxY = max(maxY, transform.positionY)
        }

        guard totalWeight > 0 else {
            return nil
        }

        let averageX = weightedX / totalWeight
        let averageY = weightedY / totalWeight
        let averageZ = weightedZ / totalWeight
        let averagePitch = weightedPitch / totalWeight
        let averageYaw = weightedYaw / totalWeight
        let averageRoll = weightedRoll / totalWeight
        let averageScaleX = weightedScaleX / totalWeight
        let averageScaleY = weightedScaleY / totalWeight
        let spreadX = max(0, maxX - minX)
        let spreadY = max(0, maxY - minY)
        let categoryScaleBias = bindScaleBias(for: panel.category)

        return NativePerformerMeshBindPose(
            offsetX: averageX * 1.16,
            offsetY: -averageY * 1.82,
            depth: averageZ,
            pitchDegrees: averagePitch,
            yawDegrees: averageYaw,
            rollDegrees: averageRoll,
            widthScale: max(0.82, min(1.42, averageScaleX + spreadX * 1.8 + categoryScaleBias.0)),
            heightScale: max(0.84, min(1.52, averageScaleY + spreadY * 2.8 + categoryScaleBias.1)),
            sourceCount: matchedTransforms.count
        )
    }

    private static func matchingNodeTransforms(
        for panel: NativePerformerMeshPanelDescriptor,
        in nodeTransforms: [NativePerformerMeshNodeTransform]
    ) -> [NativePerformerMeshNodeTransform] {
        let exactNames = Set(panel.jointNames + panel.controlNodeNames + panel.edgeNames)
        var results: [NativePerformerMeshNodeTransform] = []
        var seen = Set<String>()

        func append(_ transform: NativePerformerMeshNodeTransform) {
            let key = "\(transform.type.rawValue):\(transform.name):\(transform.positionX):\(transform.positionY):\(transform.positionZ)"
            guard seen.insert(key).inserted else {
                return
            }
            results.append(transform)
        }

        for transform in nodeTransforms where exactNames.contains(transform.name) {
            append(transform)
        }

        let fallbackKeywords = bindFallbackKeywords(for: panel)
        if results.count < 2 && !fallbackKeywords.isEmpty {
            for transform in nodeTransforms {
                let lower = transform.name.lowercased()
                guard fallbackKeywords.contains(where: { lower.contains($0) }) else {
                    continue
                }
                append(transform)
            }
        }

        return results
    }

    private static func bindFallbackKeywords(for panel: NativePerformerMeshPanelDescriptor) -> [String] {
        switch panel.category {
        case .sleeve:
            switch panel.side {
            case .left:
                return ["ude_l", "waki_l", "sude_l"]
            case .right:
                return ["ude_r", "waki_r", "sude_r"]
            case .center:
                return ["ude", "waki", "sude"]
            }
        case .chest:
            return ["mune"]
        case .tie:
            return ["mune"]
        case .skirtFront:
            return ["skirt_f", "kosi"]
        case .skirtLeft:
            return ["skirt_l", "kosi"]
        case .skirtRight:
            return ["skirt_r", "kosi"]
        case .belt:
            return ["kosi"]
        case .jacketLeft:
            return ["jacket_l", "kosi"]
        case .jacketRight:
            return ["jacket_r", "kosi"]
        case .sakura:
            return ["jacket", "kosi"]
        }
    }

    private static func bindWeight(
        for transform: NativePerformerMeshNodeTransform,
        panel: NativePerformerMeshPanelDescriptor,
        exactJoints: Set<String>,
        exactControls: Set<String>,
        exactEdges: Set<String>
    ) -> Double {
        var weight = transform.type == .osg ? 1.08 : 0.94
        if exactControls.contains(transform.name) {
            weight += 0.8
        }
        if exactJoints.contains(transform.name) {
            weight += 0.58
        }
        if exactEdges.contains(transform.name) {
            weight += 0.34
        }

        let lower = transform.name.lowercased()
        switch panel.category {
        case .sleeve:
            if panel.side == .left && (lower.contains("ude_l") || lower.contains("waki_l") || lower.contains("sude_l")) {
                weight += 0.42
            }
            if panel.side == .right && (lower.contains("ude_r") || lower.contains("waki_r") || lower.contains("sude_r")) {
                weight += 0.42
            }
        case .chest:
            if lower.contains("mune") {
                weight += 0.52
            }
        case .tie:
            if lower.contains("mune") {
                weight += 0.46
            }
        case .skirtFront:
            if lower.contains("skirt_f") || lower.contains("kosi") {
                weight += 0.46
            }
        case .skirtLeft:
            if lower.contains("skirt_l") {
                weight += 0.56
            } else if lower.contains("kosi") {
                weight += 0.34
            }
        case .skirtRight:
            if lower.contains("skirt_r") {
                weight += 0.56
            } else if lower.contains("kosi") {
                weight += 0.34
            }
        case .belt:
            if lower.contains("kosi") {
                weight += 0.44
            }
        case .jacketLeft:
            if lower.contains("jacket_l") {
                weight += 0.6
            } else if lower.contains("kosi") {
                weight += 0.28
            }
        case .jacketRight:
            if lower.contains("jacket_r") {
                weight += 0.6
            } else if lower.contains("kosi") {
                weight += 0.28
            }
        case .sakura:
            if lower.contains("jacket") || lower.contains("kosi") {
                weight += 0.2
            }
        }

        return weight
    }

    private static func bindScaleBias(for category: NativePerformerMeshPanelCategory) -> (Double, Double) {
        switch category {
        case .sleeve:
            return (0.06, 0.08)
        case .chest:
            return (0.02, 0.02)
        case .tie:
            return (-0.06, 0.12)
        case .skirtFront:
            return (0.08, 0.14)
        case .skirtLeft, .skirtRight:
            return (0.12, 0.14)
        case .belt:
            return (0.02, -0.08)
        case .jacketLeft, .jacketRight:
            return (0.08, 0.08)
        case .sakura:
            return (-0.12, -0.08)
        }
    }

    private static func extractControlSignals(from expressions: [String]) -> [NativePerformerMeshControlSignal] {
        let numberPattern = try? NSRegularExpression(pattern: #"(?<![A-Za-z0-9_])([01](?:\.\d+)?)"#)
        let sourcePattern = try? NSRegularExpression(pattern: #"[A-Za-z]_[A-Za-z0-9_]*wj(?:_[A-Za-z0-9]+)*"#)
        var results: [NativePerformerMeshControlSignal] = []
        var seen = Set<String>()

        for expression in expressions {
            let nsRange = NSRange(expression.startIndex..<expression.endIndex, in: expression)
            let weights = numberPattern?.matches(in: expression, range: nsRange).compactMap { match -> Double? in
                guard let range = Range(match.range(at: 1), in: expression),
                      let value = Double(expression[range]),
                      value > 0,
                      value <= 1.0 else {
                    return nil
                }
                return value
            } ?? []
            let labels = sourcePattern?.matches(in: expression, range: nsRange).compactMap { match -> String? in
                guard let range = Range(match.range, in: expression) else {
                    return nil
                }
                return String(expression[range])
            } ?? []

            if labels.isEmpty {
                continue
            }

            for (index, label) in labels.enumerated() {
                let scalar = weights.isEmpty ? 1.0 : weights[min(index, weights.count - 1)]
                let key = "\(label):\(scalar)"
                guard seen.insert(key).inserted else {
                    continue
                }
                results.append(
                    NativePerformerMeshControlSignal(
                        sourceLabel: label,
                        scalar: scalar
                    )
                )
            }
        }

        return results
    }

    private static func isMaterialLabel(_ value: String) -> Bool {
        let lower = value.lowercased()
        if lower.contains("_ch_") {
            return true
        }
        let keywords = [
            "outer_mz",
            "skirt_flash",
            "sleevelight",
            "leglight",
            "body_mz",
            "skirt_mz",
            "tie_mz",
            "tights",
            "shorts",
            "arm_01_mz",
            "sleeve_mz1",
            "alpha_mz1",
            "belt",
            "green_bar",
            "green_tsuru",
            "sakura_ball",
            "cloth",
            "skin",
            "item",
            "lace",
        ]
        return keywords.contains(where: { lower.contains($0) })
    }

    private static func extractASCIIStrings(from data: Data) -> [ASCIIStringToken] {
        var values: [ASCIIStringToken] = []
        var current: [UInt8] = []
        var startOffset = 0

        func flush(at offset: Int) {
            defer { current.removeAll(keepingCapacity: true) }
            guard current.count >= 4 else {
                return
            }

            let candidate = String(decoding: current, as: UTF8.self)
                .trimmingCharacters(in: CharacterSet(charactersIn: "_-"))
            guard candidate.count >= 4 else {
                return
            }

            let isFormula = candidate.hasPrefix("=")
            let isAllowed = isFormula || candidate.unicodeScalars.allSatisfy { scalar in
                CharacterSet.alphanumerics.contains(scalar)
                    || scalar == "_"
                    || scalar == "-"
                    || scalar == "."
                    || scalar == "="
                    || scalar == " "
            }
            guard isAllowed else {
                return
            }

            values.append(
                ASCIIStringToken(
                    offset: startOffset,
                    value: candidate
                )
            )
        }

        for (offset, byte) in data.enumerated() {
            switch byte {
            case 0x20...0x7E:
                if current.isEmpty {
                    startOffset = offset
                }
                current.append(byte)
            default:
                flush(at: offset)
            }
        }
        flush(at: data.count)

        return values
    }

    private static func panelCompare(_ lhs: NativePerformerMeshPanelDescriptor, _ rhs: NativePerformerMeshPanelDescriptor) -> Bool {
        let categoryOrder: [NativePerformerMeshPanelCategory] = [
            .sleeve,
            .chest,
            .tie,
            .skirtFront,
            .skirtLeft,
            .skirtRight,
            .belt,
            .jacketLeft,
            .jacketRight,
            .sakura,
        ]
        let lhsCategoryIndex = categoryOrder.firstIndex(of: lhs.category) ?? categoryOrder.count
        let rhsCategoryIndex = categoryOrder.firstIndex(of: rhs.category) ?? categoryOrder.count
        if lhsCategoryIndex != rhsCategoryIndex {
            return lhsCategoryIndex < rhsCategoryIndex
        }
        if lhs.side != rhs.side {
            return lhs.side.rawValue < rhs.side.rawValue
        }
        if lhs.ordinal != rhs.ordinal {
            return (lhs.ordinal ?? 0) < (rhs.ordinal ?? 0)
        }
        return stableCompare(lhs.meshName, rhs.meshName)
    }

    private static func stableCompare(_ lhs: String, _ rhs: String) -> Bool {
        lhs.localizedStandardCompare(rhs) == .orderedAscending
    }

    private static func uniqueStrings(_ values: [String]) -> [String] {
        var seen = Set<String>()
        return values.compactMap { value in
            guard seen.insert(value).inserted else {
                return nil
            }
            return value
        }
    }
}

private extension Data {
    func u32LE(at offset: Int) -> UInt32 {
        guard offset >= 0, offset + 4 <= count else {
            return 0
        }
        var value: UInt32 = 0
        _ = Swift.withUnsafeMutableBytes(of: &value) { destination in
            copyBytes(to: destination, from: offset..<(offset + 4))
        }
        return UInt32(littleEndian: value)
    }

    func f32LE(at offset: Int) -> Float {
        let bits = u32LE(at: offset)
        return Float(bitPattern: bits)
    }
}
