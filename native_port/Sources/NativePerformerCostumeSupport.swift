import Foundation

enum NativePerformerCostumeRole: String, CaseIterable, Hashable {
    case body
    case skirt
    case sleeve
    case legs
    case accent
    case ornament

    var keywords: [String] {
        switch self {
        case .body:
            ["outer", "body", "joha", "divskn", "alpha"]
        case .skirt:
            ["skirt", "shorts"]
        case .sleeve:
            ["sleeve", "arm"]
        case .legs:
            ["leg", "tights", "shorts"]
        case .accent:
            ["tie", "green", "flash"]
        case .ornament:
            ["sakura", "ball", "tsuru"]
        }
    }

    var shortLabel: String {
        rawValue.uppercased()
    }
}

struct NativePerformerCostumeProfile {
    let sourceLabel: String
    let labelsByRole: [NativePerformerCostumeRole: [String]]
    let allLabels: [String]

    static func load(url: URL?) -> NativePerformerCostumeProfile? {
        guard let url,
              let data = try? Data(contentsOf: url) else {
            return nil
        }

        let allLabels = extractSemanticLabels(from: data)
        guard !allLabels.isEmpty else {
            return nil
        }

        let sourceLabel = allLabels.first(where: { label in
            let lower = label.lowercased()
            return lower.contains("mikitm") || lower.contains("divskn")
        }) ?? allLabels[0]

        var labelsByRole: [NativePerformerCostumeRole: [String]] = [:]
        for role in NativePerformerCostumeRole.allCases {
            let labels = allLabels.filter { label in
                let lower = label.lowercased()
                return role.keywords.contains(where: { lower.contains($0) })
            }
            if !labels.isEmpty {
                labelsByRole[role] = Array(labels.prefix(6))
            }
        }

        return NativePerformerCostumeProfile(
            sourceLabel: sourceLabel,
            labelsByRole: labelsByRole,
            allLabels: allLabels
        )
    }

    var roleCount: Int {
        labelsByRole.values.filter { !$0.isEmpty }.count
    }

    var shortLabel: String {
        let availableRoles = NativePerformerCostumeRole.allCases.filter(hasRole)
        if availableRoles.isEmpty {
            return sourceLabel.uppercased()
        }
        return availableRoles.map(\.shortLabel).joined(separator: "/")
    }

    func hasRole(_ role: NativePerformerCostumeRole) -> Bool {
        !(labelsByRole[role] ?? []).isEmpty
    }

    func labels(for role: NativePerformerCostumeRole) -> [String] {
        labelsByRole[role] ?? []
    }

    private static func extractSemanticLabels(from data: Data) -> [String] {
        let rawLabels = extractASCIIStrings(from: data)
        let filtered = rawLabels.filter { candidate in
            let lower = candidate.lowercased()
            guard candidate.rangeOfCharacter(from: .letters) != nil else {
                return false
            }
            if lower.contains("mikitm") || lower.contains("divskn") {
                return true
            }
            return NativePerformerCostumeRole.allCases.contains { role in
                role.keywords.contains(where: { lower.contains($0) })
            }
        }

        var seen = Set<String>()
        return filtered.compactMap { label in
            guard seen.insert(label).inserted else {
                return nil
            }
            return label
        }
    }

    private static func extractASCIIStrings(from data: Data) -> [String] {
        var values: [String] = []
        var current: [UInt8] = []

        func flush() {
            defer { current.removeAll(keepingCapacity: true) }
            guard current.count >= 4 else {
                return
            }

            let candidate = String(decoding: current, as: UTF8.self)
                .trimmingCharacters(in: CharacterSet(charactersIn: "_-"))
            guard candidate.count >= 4 else {
                return
            }

            let isAllowed = candidate.unicodeScalars.allSatisfy { scalar in
                CharacterSet.alphanumerics.contains(scalar)
                    || scalar == "_"
                    || scalar == "-"
                    || scalar == "."
            }
            guard isAllowed else {
                return
            }

            values.append(candidate)
        }

        for byte in data {
            switch byte {
            case 0x30...0x39, 0x41...0x5A, 0x61...0x7A, 0x5F, 0x2D, 0x2E:
                current.append(byte)
            default:
                flush()
            }
        }
        flush()

        return values
    }
}
