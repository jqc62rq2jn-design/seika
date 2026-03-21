import Foundation

enum NativePerformerBoneRole: String, CaseIterable, Hashable {
    case core
    case face
    case leftArm
    case rightArm
    case leftLeg
    case rightLeg

    var keywords: [String] {
        switch self {
        case .core:
            ["hara", "mune", "kubi", "kao", "ago"]
        case .face:
            ["eye", "eyelid", "mabu", "mayu", "kuti", "eyelashes", "tooth", "kao"]
        case .leftArm:
            ["waki_l", "kata_l", "ude_l", "hiji_l", "te_l", "hito_l", "ko_l", "kusu_l", "naka_l", "oya_l", "sude_l"]
        case .rightArm:
            ["waki_r", "kata_r", "ude_r", "hiji_r", "te_r", "hito_r", "ko_r", "kusu_r", "naka_r", "oya_r", "sude_r"]
        case .leftLeg:
            ["momo_l", "hiza_l", "asi_l", "toe_l", "sune_l"]
        case .rightLeg:
            ["momo_r", "hiza_r", "asi_r", "toe_r", "sune_r"]
        }
    }

    var shortLabel: String {
        switch self {
        case .core: "CORE"
        case .face: "FACE"
        case .leftArm: "L-ARM"
        case .rightArm: "R-ARM"
        case .leftLeg: "L-LEG"
        case .rightLeg: "R-LEG"
        }
    }
}

struct NativePerformerBoneProfile {
    let sourceLabel: String
    let boneNames: [String]
    let labelsByRole: [NativePerformerBoneRole: [String]]

    static func load(url: URL?) -> NativePerformerBoneProfile? {
        guard let url,
              let data = try? Data(contentsOf: url) else {
            return nil
        }

        let boneNames = extractBoneNames(from: data)
        guard !boneNames.isEmpty else {
            return nil
        }

        var labelsByRole: [NativePerformerBoneRole: [String]] = [:]
        for role in NativePerformerBoneRole.allCases {
            let labels = boneNames.filter { name in
                let lower = name.lowercased()
                return role.keywords.contains(where: { lower.contains($0) })
            }
            if !labels.isEmpty {
                labelsByRole[role] = Array(labels.prefix(12))
            }
        }

        return NativePerformerBoneProfile(
            sourceLabel: "bone_data.bin",
            boneNames: boneNames,
            labelsByRole: labelsByRole
        )
    }

    var boneCount: Int {
        boneNames.count
    }

    var shortLabel: String {
        let roles = NativePerformerBoneRole.allCases.filter(hasRole)
        guard !roles.isEmpty else {
            return sourceLabel.uppercased()
        }
        return roles.map(\.shortLabel).joined(separator: "/")
    }

    var armSwingScale: Double {
        hasRole(.leftArm) && hasRole(.rightArm) ? 1.12 : 1.0
    }

    var legSwingScale: Double {
        hasRole(.leftLeg) && hasRole(.rightLeg) ? 1.1 : 1.0
    }

    var faceTiltScale: Double {
        hasRole(.face) ? 1.08 : 1.0
    }

    var torsoLeanScale: Double {
        hasRole(.core) ? 1.06 : 1.0
    }

    func hasRole(_ role: NativePerformerBoneRole) -> Bool {
        !(labelsByRole[role] ?? []).isEmpty
    }

    private static func extractBoneNames(from data: Data) -> [String] {
        let allowedPrefixes = ["n_", "cl_", "kl_", "tl_", "nl_", "j_", "e_", "c_", "kg_"]
        var values: [String] = []
        var current: [UInt8] = []

        func flush() {
            defer { current.removeAll(keepingCapacity: true) }
            guard current.count >= 4 else {
                return
            }
            let candidate = String(decoding: current, as: UTF8.self)
            guard candidate.contains("_"),
                  candidate.rangeOfCharacter(from: .letters) != nil,
                  allowedPrefixes.contains(where: { candidate.hasPrefix($0) }) else {
                return
            }
            values.append(candidate)
        }

        for byte in data {
            switch byte {
            case 0x30...0x39, 0x41...0x5A, 0x61...0x7A, 0x5F:
                current.append(byte)
            default:
                flush()
            }
        }
        flush()

        var seen = Set<String>()
        return values.compactMap { value in
            guard seen.insert(value).inserted else {
                return nil
            }
            return value
        }
    }
}
