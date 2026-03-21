import Foundation
import SwiftUI

struct NativeStageLightingColor {
    let red: Double
    let green: Double
    let blue: Double
    let alpha: Double

    static let clear = NativeStageLightingColor(red: 0, green: 0, blue: 0, alpha: 0)
    static let neutral = NativeStageLightingColor(red: 0.5, green: 0.5, blue: 0.5, alpha: 1)

    var swiftUIColor: Color {
        Color(
            red: red.clamped(to: 0...1),
            green: green.clamped(to: 0...1),
            blue: blue.clamped(to: 0...1),
            opacity: alpha.clamped(to: 0...1)
        )
    }

    func mixed(with other: NativeStageLightingColor, weight: Double) -> NativeStageLightingColor {
        let clampedWeight = weight.clamped(to: 0...1)
        return NativeStageLightingColor(
            red: red + (other.red - red) * clampedWeight,
            green: green + (other.green - green) * clampedWeight,
            blue: blue + (other.blue - blue) * clampedWeight,
            alpha: alpha + (other.alpha - alpha) * clampedWeight
        )
    }

    func scaled(by factor: Double, alphaScale: Double = 1.0) -> NativeStageLightingColor {
        NativeStageLightingColor(
            red: red * factor,
            green: green * factor,
            blue: blue * factor,
            alpha: alpha * alphaScale
        )
    }

    static func average(_ colors: [NativeStageLightingColor], fallback: NativeStageLightingColor = .neutral) -> NativeStageLightingColor {
        guard !colors.isEmpty else {
            return fallback
        }
        let count = Double(colors.count)
        return NativeStageLightingColor(
            red: colors.reduce(0) { $0 + $1.red } / count,
            green: colors.reduce(0) { $0 + $1.green } / count,
            blue: colors.reduce(0) { $0 + $1.blue } / count,
            alpha: colors.reduce(0) { $0 + $1.alpha } / count
        )
    }
}

struct NativeStageLightingProfile {
    let label: String
    let ambientColor: NativeStageLightingColor
    let keyColor: NativeStageLightingColor
    let fillColor: NativeStageLightingColor
    let rimColor: NativeStageLightingColor
    let fogColor: NativeStageLightingColor
    let shadowColor: NativeStageLightingColor
    let keyDirectionX: Double
    let keyDirectionY: Double
    let exposure: Double
    let gamma: Double
    let bloom: Double
    let flare: Double
    let fogDensity: Double
    let contrast: Double

    static let neutral = NativeStageLightingProfile(
        label: "BASE",
        ambientColor: .neutral,
        keyColor: .neutral,
        fillColor: .neutral,
        rimColor: .neutral,
        fogColor: .clear,
        shadowColor: NativeStageLightingColor(red: 0.04, green: 0.05, blue: 0.08, alpha: 1),
        keyDirectionX: 0,
        keyDirectionY: 0,
        exposure: 1,
        gamma: 1,
        bloom: 0.28,
        flare: 0.2,
        fogDensity: 0.06,
        contrast: 1
    )

    func mixed(with other: NativeStageLightingProfile, weight: Double) -> NativeStageLightingProfile {
        let clampedWeight = weight.clamped(to: 0...1)
        return NativeStageLightingProfile(
            label: clampedWeight >= 0.5 ? other.label : label,
            ambientColor: ambientColor.mixed(with: other.ambientColor, weight: clampedWeight),
            keyColor: keyColor.mixed(with: other.keyColor, weight: clampedWeight),
            fillColor: fillColor.mixed(with: other.fillColor, weight: clampedWeight),
            rimColor: rimColor.mixed(with: other.rimColor, weight: clampedWeight),
            fogColor: fogColor.mixed(with: other.fogColor, weight: clampedWeight),
            shadowColor: shadowColor.mixed(with: other.shadowColor, weight: clampedWeight),
            keyDirectionX: keyDirectionX + (other.keyDirectionX - keyDirectionX) * clampedWeight,
            keyDirectionY: keyDirectionY + (other.keyDirectionY - keyDirectionY) * clampedWeight,
            exposure: exposure + (other.exposure - exposure) * clampedWeight,
            gamma: gamma + (other.gamma - gamma) * clampedWeight,
            bloom: bloom + (other.bloom - bloom) * clampedWeight,
            flare: flare + (other.flare - flare) * clampedWeight,
            fogDensity: fogDensity + (other.fogDensity - fogDensity) * clampedWeight,
            contrast: contrast + (other.contrast - contrast) * clampedWeight
        )
    }
}

struct NativeStageLightingCatalog {
    let baseProfile: NativeStageLightingProfile
    let sectionProfiles: [String: NativeStageLightingProfile]

    func sample(progress: Double, sectionCode: String?, chanceProgress: Double, chanceActive: Bool, chanceCleared: Bool) -> NativeStageLightingProfile {
        var activeProfile = baseProfile
        if let sectionCode, let sectionProfile = sectionProfiles[sectionCode] {
            activeProfile = activeProfile.mixed(with: sectionProfile, weight: 0.34)
        }

        let chanceIntensity = chanceActive ? chanceProgress.clamped(to: 0...1) : (chanceCleared ? 1.0 : 0.0)
        guard chanceIntensity > 0.02 else {
            return activeProfile
        }

        let phaseProfiles = ["61", "62", "63"].compactMap { sectionProfiles[$0] }
        guard !phaseProfiles.isEmpty else {
            return activeProfile
        }

        let scaled = chanceIntensity * Double(max(phaseProfiles.count - 1, 1))
        let currentIndex = min(Int(floor(scaled)), phaseProfiles.count - 1)
        let nextIndex = min(currentIndex + 1, phaseProfiles.count - 1)
        let localProgress = scaled - Double(currentIndex)
        let chanceProfile = phaseProfiles[currentIndex].mixed(with: phaseProfiles[nextIndex], weight: localProgress)
        let blendWeight = 0.28 + chanceIntensity * 0.64 + progress.clamped(to: 0...1) * 0.04
        return activeProfile.mixed(with: chanceProfile, weight: blendWeight.clamped(to: 0...1))
    }

    static func make(assets: NativeSongRuntimeAssets) -> NativeStageLightingCatalog? {
        NativeStageLightingParser.parseCatalog(assets: assets)
    }
}

enum NativeStageLightingParser {
    static func parseCatalog(assets: NativeSongRuntimeAssets) -> NativeStageLightingCatalog? {
        let baseProfile = parseProfile(
            label: "D2NS",
            lightURL: assets.baseLightURL,
            glowURL: assets.baseGlowURL,
            fogURL: assets.baseFogURL,
            iblURL: assets.baseIBLURL
        ) ?? .neutral

        var sectionProfiles: [String: NativeStageLightingProfile] = [:]
        for code in ["61", "62", "63"] {
            let profile = parseProfile(
                label: "S\(code)",
                lightURL: assets.lightURL(sectionCode: code),
                glowURL: assets.glowURL(sectionCode: code),
                fogURL: assets.fogURL(sectionCode: code),
                iblURL: assets.iblURL(sectionCode: code)
            ) ?? baseProfile
            sectionProfiles[code] = profile
        }

        return NativeStageLightingCatalog(baseProfile: baseProfile, sectionProfiles: sectionProfiles)
    }

    private static func parseProfile(label: String, lightURL: URL?, glowURL: URL?, fogURL: URL?, iblURL: URL?) -> NativeStageLightingProfile? {
        let lights = parseLightEntries(url: lightURL)
        let glow = parseGlowProfile(url: glowURL)
        let fog = parseFogProfile(url: fogURL)
        let ibl = parseIBLProfile(url: iblURL)

        guard !lights.isEmpty || glow != nil || fog != nil || ibl != nil else {
            return nil
        }

        let keyLights = lights.filter { $0.type == 1 }
        let resolvedLights = keyLights.isEmpty ? lights : keyLights
        let ambientColor = NativeStageLightingColor.average(
            resolvedLights.map(\.ambientColor) + [ibl?.averageColor ?? .neutral],
            fallback: .neutral
        )
        let keyColor = NativeStageLightingColor.average(
            resolvedLights.map(\.diffuseColor) + [ibl?.brightColor ?? ambientColor],
            fallback: ambientColor
        )
        let fillColor = NativeStageLightingColor.average(
            resolvedLights.map(\.specularColor) + [ibl?.averageColor ?? ambientColor],
            fallback: keyColor
        )
        let fogColor = fog?.color ?? ambientColor.mixed(with: NativeStageLightingColor.clear, weight: 0.45)
        let glowBloom = glow.map { ($0.intensity.average + $0.sigma.average * 0.18).clamped(to: 0.12...2.2) } ?? 0.32
        let rimColor = keyColor
            .mixed(with: ibl?.brightColor ?? fillColor, weight: 0.42)
            .scaled(by: 0.92 + glowBloom * 0.18)
        let shadowColor = fogColor
            .mixed(with: ambientColor.scaled(by: 0.32), weight: 0.56)
            .mixed(with: NativeStageLightingColor(red: 0.02, green: 0.03, blue: 0.05, alpha: 1), weight: 0.42)
        let keyDirection = resolvedLights.max(by: { $0.intensity < $1.intensity })?.direction
        let exposure = (glow?.exposure ?? 1.0).clamped(to: 0.85...2.4)
        let gamma = (glow?.gamma ?? 1.0).clamped(to: 0.72...1.38)
        let flare = ((glow?.flare.average ?? 0.6) * 0.34 + (ibl?.thresholdAverage ?? 0.24) * 0.02).clamped(to: 0.08...0.82)
        let fogDensity = ((fog?.density ?? 0.08) * 0.12 + (fog?.farPlane ?? 0) * 0.0004).clamped(to: 0.04...0.42)
        let contrast = (0.92 + Double(glow?.toneMapMethod ?? 0) * 0.08 + flare * 0.12).clamped(to: 0.86...1.24)

        return NativeStageLightingProfile(
            label: label,
            ambientColor: ambientColor,
            keyColor: keyColor,
            fillColor: fillColor,
            rimColor: rimColor,
            fogColor: fogColor,
            shadowColor: shadowColor,
            keyDirectionX: keyDirection?.x ?? 0,
            keyDirectionY: keyDirection?.y ?? -0.08,
            exposure: exposure,
            gamma: gamma,
            bloom: glowBloom.clamped(to: 0.16...0.96),
            flare: flare,
            fogDensity: fogDensity,
            contrast: contrast
        )
    }

    private static func parseLightEntries(url: URL?) -> [NativeParsedLightEntry] {
        guard let url, let source = try? String(contentsOf: url, encoding: .utf8) else {
            return []
        }

        var entries: [NativeParsedLightEntry] = []
        var currentID: Int?
        var currentType = 0
        var ambient = NativeStageLightingColor.clear
        var diffuse = NativeStageLightingColor.clear
        var specular = NativeStageLightingColor.clear
        var position = NativeStageLightingVector(x: 0, y: 0, z: 0)

        for rawLine in source.split(whereSeparator: \.isNewline) {
            let line = String(rawLine).trimmingCharacters(in: .whitespacesAndNewlines)
            if line.hasPrefix("id_start "), let value = Int(line.dropFirst("id_start ".count)) {
                currentID = value
                currentType = 0
                ambient = .clear
                diffuse = .clear
                specular = .clear
                position = NativeStageLightingVector(x: 0, y: 0, z: 0)
            } else if line.hasPrefix("type "), let value = Int(line.dropFirst("type ".count)) {
                currentType = value
            } else if line.hasPrefix("ambient ") {
                ambient = parseLightingColor(String(line.dropFirst("ambient ".count)))
            } else if line.hasPrefix("diffuse ") {
                diffuse = parseLightingColor(String(line.dropFirst("diffuse ".count)))
            } else if line.hasPrefix("specular ") {
                specular = parseLightingColor(String(line.dropFirst("specular ".count)))
            } else if line.hasPrefix("position ") {
                position = parseLightingVector(String(line.dropFirst("position ".count)))
            } else if line.hasPrefix("id_end "), currentID != nil {
                entries.append(
                    NativeParsedLightEntry(
                        id: currentID ?? entries.count,
                        type: currentType,
                        ambientColor: ambient,
                        diffuseColor: diffuse,
                        specularColor: specular,
                        direction: position.normalized2D,
                        intensity: diffuse.red + diffuse.green + diffuse.blue + specular.red * 0.3 + specular.green * 0.3 + specular.blue * 0.3
                    )
                )
                currentID = nil
            }
        }

        return entries
    }

    private static func parseGlowProfile(url: URL?) -> NativeParsedGlowProfile? {
        guard let url, let source = try? String(contentsOf: url, encoding: .utf8) else {
            return nil
        }

        var exposure = 1.0
        var gamma = 1.0
        var flare = NativeTripleValues()
        var sigma = NativeTripleValues()
        var intensity = NativeTripleValues(first: 1.0, second: 1.0, third: 1.0)
        var toneMapMethod = 0

        for rawLine in source.split(whereSeparator: \.isNewline) {
            let line = String(rawLine).trimmingCharacters(in: .whitespacesAndNewlines)
            if line.hasPrefix("exposure ") {
                exposure = Double(line.dropFirst("exposure ".count)) ?? exposure
            } else if line.hasPrefix("gamma ") {
                gamma = Double(line.dropFirst("gamma ".count)) ?? gamma
            } else if line.hasPrefix("flare ") {
                flare = parseTripleValues(String(line.dropFirst("flare ".count)))
            } else if line.hasPrefix("sigma ") {
                sigma = parseTripleValues(String(line.dropFirst("sigma ".count)))
            } else if line.hasPrefix("intensity ") {
                intensity = parseTripleValues(String(line.dropFirst("intensity ".count)))
            } else if line.hasPrefix("tone_map_method ") {
                toneMapMethod = Int(line.dropFirst("tone_map_method ".count)) ?? toneMapMethod
            }
        }

        return NativeParsedGlowProfile(
            exposure: exposure,
            gamma: gamma,
            flare: flare,
            sigma: sigma,
            intensity: intensity,
            toneMapMethod: toneMapMethod
        )
    }

    private static func parseFogProfile(url: URL?) -> NativeParsedFogProfile? {
        guard let url, let source = try? String(contentsOf: url, encoding: .utf8) else {
            return nil
        }

        var densities: [Double] = []
        var nearPlanes: [Double] = []
        var farPlanes: [Double] = []
        var colors: [NativeStageLightingColor] = []

        for rawLine in source.split(whereSeparator: \.isNewline) {
            let line = String(rawLine).trimmingCharacters(in: .whitespacesAndNewlines)
            if line.hasPrefix("density ") {
                densities.append(Double(line.dropFirst("density ".count)) ?? 0)
            } else if line.hasPrefix("linear ") {
                let values = numericValues(from: String(line.dropFirst("linear ".count)))
                nearPlanes.append(values[safe: 0] ?? 0)
                farPlanes.append(values[safe: 1] ?? 0)
            } else if line.hasPrefix("color ") {
                colors.append(parseLightingColor(String(line.dropFirst("color ".count))))
            }
        }

        return NativeParsedFogProfile(
            density: densities.average,
            nearPlane: nearPlanes.average,
            farPlane: farPlanes.average,
            color: NativeStageLightingColor.average(colors, fallback: .clear)
        )
    }

    private static func parseIBLProfile(url: URL?) -> NativeParsedIBLProfile? {
        guard let url, let source = try? String(contentsOf: url, encoding: .utf8) else {
            return nil
        }

        let lines = source.split(whereSeparator: \.isNewline).map(String.init)
        var lightColors: [NativeStageLightingColor] = []
        var thresholds: [Double] = []
        var index = 0

        while index < lines.count {
            let line = lines[index].trimmingCharacters(in: .whitespacesAndNewlines)
            if line.hasPrefix("#[thre_chara] ") || line.hasPrefix("#[thre_stage] ") {
                thresholds.append(Double(line.split(separator: " ").last ?? "") ?? 0)
            } else if line == "LIT_COL", index + 2 < lines.count {
                let colorLine = lines[index + 2]
                lightColors.append(parseLightingColor(colorLine))
                index += 2
            }
            index += 1
        }

        guard !lightColors.isEmpty else {
            return nil
        }
        let averageColor = NativeStageLightingColor.average(lightColors)
        let brightColor = lightColors.max(by: { ($0.red + $0.green + $0.blue) < ($1.red + $1.green + $1.blue) }) ?? averageColor
        return NativeParsedIBLProfile(
            averageColor: averageColor,
            brightColor: brightColor,
            thresholdAverage: thresholds.average
        )
    }

    private static func numericValues(from source: String) -> [Double] {
        source
            .split(whereSeparator: { $0 == " " || $0 == "\t" || $0 == "," })
            .compactMap { Double($0) }
    }

    private static func parseLightingColor(_ source: String) -> NativeStageLightingColor {
        let values = numericValues(from: source)
        return NativeStageLightingColor(
            red: values[safe: 0] ?? 0,
            green: values[safe: 1] ?? 0,
            blue: values[safe: 2] ?? 0,
            alpha: values[safe: 3] ?? 1
        )
    }

    private static func parseLightingVector(_ source: String) -> NativeStageLightingVector {
        let values = numericValues(from: source)
        return NativeStageLightingVector(
            x: values[safe: 0] ?? 0,
            y: values[safe: 1] ?? 0,
            z: values[safe: 2] ?? 0
        )
    }

    private static func parseTripleValues(_ source: String) -> NativeTripleValues {
        let values = numericValues(from: source)
        return NativeTripleValues(
            first: values[safe: 0] ?? 0,
            second: values[safe: 1] ?? 0,
            third: values[safe: 2] ?? 0
        )
    }
}

private struct NativeParsedLightEntry {
    let id: Int
    let type: Int
    let ambientColor: NativeStageLightingColor
    let diffuseColor: NativeStageLightingColor
    let specularColor: NativeStageLightingColor
    let direction: NativeStageLightingVector2D
    let intensity: Double
}

private struct NativeParsedGlowProfile {
    let exposure: Double
    let gamma: Double
    let flare: NativeTripleValues
    let sigma: NativeTripleValues
    let intensity: NativeTripleValues
    let toneMapMethod: Int
}

private struct NativeParsedFogProfile {
    let density: Double
    let nearPlane: Double
    let farPlane: Double
    let color: NativeStageLightingColor
}

private struct NativeParsedIBLProfile {
    let averageColor: NativeStageLightingColor
    let brightColor: NativeStageLightingColor
    let thresholdAverage: Double
}

private struct NativeTripleValues {
    var first: Double = 0
    var second: Double = 0
    var third: Double = 0

    var average: Double {
        (first + second + third) / 3.0
    }
}

private struct NativeStageLightingVector {
    let x: Double
    let y: Double
    let z: Double

    var normalized2D: NativeStageLightingVector2D {
        let length = max((x * x + y * y).squareRoot(), 0.0001)
        return NativeStageLightingVector2D(x: x / length, y: y / length)
    }
}

private struct NativeStageLightingVector2D {
    let x: Double
    let y: Double
}

private extension Double {
    func clamped(to range: ClosedRange<Double>) -> Double {
        min(max(self, range.lowerBound), range.upperBound)
    }
}

private extension Array where Element == Double {
    var average: Double {
        guard !isEmpty else {
            return 0
        }
        return reduce(0, +) / Double(count)
    }
}

private extension Array {
    subscript(safe index: Int) -> Element? {
        guard indices.contains(index) else {
            return nil
        }
        return self[index]
    }
}
