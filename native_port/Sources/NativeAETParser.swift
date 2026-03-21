import Combine
import Foundation

struct NativeAETLayer {
    let name: String
    let assetName: String?
    let ordinal: Int?

    var isTitleText: Bool {
        name.contains("TIT_TXT") && !name.contains("TIT_TXT_EFF")
    }

    var isTitleEffect: Bool {
        name.contains("TIT_TXT_EFF")
    }

    var isLightEffect: Bool {
        name.contains("EFF_LIGHT")
    }
}

struct NativeAETProgram {
    let compositionName: String
    let layers: [NativeAETLayer]

    var titleTextLayers: [NativeAETLayer] {
        orderedLayers(matching: \.isTitleText)
    }

    var titleEffectLayers: [NativeAETLayer] {
        orderedLayers(matching: \.isTitleEffect)
    }

    var hasLightEffect: Bool {
        layers.contains(where: \.isLightEffect)
    }

    private func orderedLayers(matching keyPath: KeyPath<NativeAETLayer, Bool>) -> [NativeAETLayer] {
        layers
            .filter { $0[keyPath: keyPath] }
            .sorted {
                let lhsOrdinal = $0.ordinal ?? 0
                let rhsOrdinal = $1.ordinal ?? 0
                if lhsOrdinal == rhsOrdinal {
                    return $0.name.localizedStandardCompare($1.name) == .orderedAscending
                }
                return lhsOrdinal < rhsOrdinal
            }
    }
}

final class NativeAETProgramLoader: ObservableObject {
    @Published var program: NativeAETProgram?

    init(url: URL?) {
        guard let url else {
            return
        }
        program = try? NativeAETParser.parse(url: url)
    }
}

enum NativeAETParser {
    static func parse(url: URL) throws -> NativeAETProgram {
        parse(data: try Data(contentsOf: url))
    }

    static func parse(data: Data) -> NativeAETProgram {
        let tokens = extractTokens(from: data)
        let layerNames = tokens.filter { $0.hasPrefix("GAM_") }
        let assetNames = tokens.filter { $0.hasSuffix(".pic") }

        var layers: [NativeAETLayer] = []
        var assetCursor = 0
        for layerName in layerNames {
            let assetName = assetCursor < assetNames.count ? assetNames[assetCursor] : nil
            if assetCursor < assetNames.count {
                assetCursor += 1
            }
            layers.append(
                NativeAETLayer(
                    name: layerName,
                    assetName: assetName,
                    ordinal: ordinal(from: layerName)
                )
            )
        }

        let compositionName = tokens.first(where: { $0 == "MAIN" || $0.lowercased().contains("title") }) ?? "MAIN"
        return NativeAETProgram(compositionName: compositionName, layers: layers)
    }

    private static func extractTokens(from data: Data) -> [String] {
        let source = String(decoding: data, as: UTF8.self)
        let regex = try? NSRegularExpression(pattern: #"[A-Za-z0-9_\.]{4,}"#)
        let range = NSRange(source.startIndex..., in: source)
        let matches = regex?.matches(in: source, range: range) ?? []

        var tokens: [String] = []
        var seen = Set<String>()
        for match in matches {
            guard let tokenRange = Range(match.range, in: source) else {
                continue
            }
            let token = String(source[tokenRange])
            guard seen.insert(token).inserted else {
                continue
            }
            tokens.append(token)
        }
        return tokens
    }

    private static func ordinal(from token: String) -> Int? {
        let digitRuns = token.split(whereSeparator: { !$0.isNumber })
        guard let lastRun = digitRuns.last else {
            return nil
        }
        return Int(lastRun)
    }
}
