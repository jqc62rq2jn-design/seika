import Foundation
import SwiftUI

enum NativeGameplayGaugePalette: Equatable {
    case voltage
    case caution
    case chance
}

struct NativeGameplayNumberStripView: View {
    let assets: NativeSongRuntimeAssets
    let prefix: String
    let value: String
    let minDigits: Int
    let spacing: CGFloat
    let height: CGFloat
    let opacity: Double

    init(
        assets: NativeSongRuntimeAssets,
        prefix: String,
        value: String,
        minDigits: Int = 0,
        spacing: CGFloat = 2,
        height: CGFloat,
        opacity: Double = 1.0
    ) {
        self.assets = assets
        self.prefix = prefix
        self.value = value
        self.minDigits = minDigits
        self.spacing = spacing
        self.height = height
        self.opacity = opacity
    }

    var body: some View {
        let names = spriteNames()
        HStack(spacing: spacing) {
            ForEach(Array(names.enumerated()), id: \.offset) { index, name in
                NativeArtworkSurface(
                    url: assets.gameplayCommonSpriteURL(named: name),
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: opacity,
                    contentMode: .fit
                )
                .frame(width: height * widthMultiplier(for: name), height: height)
                .fixedSize()
            }
        }
    }

    private func spriteNames() -> [String] {
        let numericOnly = value.allSatisfy { $0.isNumber }
        let paddedValue: String
        if numericOnly, value.count < minDigits {
            paddedValue = String(repeating: "0", count: minDigits - value.count) + value
        } else {
            paddedValue = value
        }
        return paddedValue.compactMap { spriteName(for: $0) }
    }

    private func spriteName(for character: Character) -> String? {
        if let digit = character.wholeNumberValue {
            return "\(prefix)_\(String(format: "%02d", digit))"
        }
        switch character {
        case ".":
            return "\(prefix)_DOT"
        case "%":
            return "\(prefix)_PER"
        case "+":
            return "\(prefix)_PLUS"
        default:
            return nil
        }
    }

    private func widthMultiplier(for name: String) -> CGFloat {
        if name.contains("_DOT") {
            return 0.42
        }
        if name.contains("_PER") {
            return 0.68
        }
        if name.contains("_PLUS") {
            return 0.84
        }

        switch prefix {
        case "CMB_NUM":
            return 0.6
        case "SCORE_NUM":
            return 0.96
        case "ENERGY_NUM", "ENERGY_RCH_NUM":
            return 0.68
        case "CHANCE_NUM", "CHANCE_RSLT_NUM":
            return 0.92
        case "SYNC_NUM":
            return 0.95
        case "LIFE_SAFE_NUM", "LIFE_BONUS_NUM":
            return 0.82
        case "SLIDE_NUM":
            return 0.82
        default:
            return 0.84
        }
    }
}

struct NativeGameplayGaugeBarView: View {
    let assets: NativeSongRuntimeAssets
    let progress: Double
    let segmentCount: Int
    let height: CGFloat
    let spacing: CGFloat
    let palette: NativeGameplayGaugePalette
    let opacity: Double

    init(
        assets: NativeSongRuntimeAssets,
        progress: Double,
        segmentCount: Int = 22,
        height: CGFloat = 16,
        spacing: CGFloat = 0,
        palette: NativeGameplayGaugePalette = .voltage,
        opacity: Double = 1.0
    ) {
        self.assets = assets
        self.progress = progress
        self.segmentCount = max(segmentCount, 2)
        self.height = height
        self.spacing = spacing
        self.palette = palette
        self.opacity = opacity
    }

    var body: some View {
        let clampedProgress = min(max(progress, 0), 1)
        let filledSegments = Int((clampedProgress * Double(segmentCount)).rounded(.down))

        HStack(spacing: spacing) {
            ForEach(0..<segmentCount, id: \.self) { index in
                let isFilled = index < filledSegments
                let isEdge = index == 0 || index == segmentCount - 1
                NativeArtworkSurface(
                    url: assets.gameplayCommonSpriteURL(named: spriteName(isFilled: isFilled, isEdge: isEdge)),
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: opacity,
                    contentMode: .fit
                )
                .frame(width: isEdge ? height * 0.54 : height * 0.5, height: height)
            }
        }
    }

    private func spriteName(isFilled: Bool, isEdge: Bool) -> String {
        let stem: String
        switch palette {
        case .voltage:
            stem = isFilled ? "SAFE" : ""
        case .caution:
            stem = isFilled ? "RED" : ""
        case .chance:
            stem = isFilled ? "BLUE" : ""
        }

        if isFilled {
            if isEdge {
                return stem.isEmpty ? "GAUGE_BAR_EDGE" : "GAUGE_BAR_EDGE_\(stem)"
            }
            return stem.isEmpty ? "GAUGE_BAR_MID" : "GAUGE_BAR_MID_\(stem)"
        }

        if palette == .caution {
            return isEdge ? "GAUGE_BAR_EDGE_RED" : "GAUGE_BAR_MID_RED"
        }
        if isEdge {
            return "GAUGE_BAR_EDGE"
        }
        return "GAUGE_INSU_MID"
    }
}

struct NativeGameplayNamedStripView: View {
    let assets: NativeSongRuntimeAssets
    let spriteNames: [String]
    let spacing: CGFloat
    let height: CGFloat
    let opacity: Double

    init(
        assets: NativeSongRuntimeAssets,
        spriteNames: [String],
        spacing: CGFloat = 2,
        height: CGFloat,
        opacity: Double = 1.0
    ) {
        self.assets = assets
        self.spriteNames = spriteNames
        self.spacing = spacing
        self.height = height
        self.opacity = opacity
    }

    var body: some View {
        HStack(spacing: spacing) {
            ForEach(Array(spriteNames.enumerated()), id: \.offset) { index, name in
                NativeArtworkSurface(
                    url: assets.gameplayCommonSpriteURL(named: name),
                    fallbackGradient: LinearGradient(colors: [Color.clear, Color.clear], startPoint: .top, endPoint: .bottom),
                    opacity: opacity,
                    contentMode: .fit
                )
                .frame(width: height * widthMultiplier(for: name), height: height)
                .fixedSize()
            }
        }
    }

    private func widthMultiplier(for name: String) -> CGFloat {
        if name.hasPrefix("SUC_TXT_") {
            return 0.72
        }
        if name.hasPrefix("FAIL_INFO_TXT_") {
            return 0.66
        }
        return 0.84
    }
}
