import Foundation

struct PayloadVisualSignature {
    let label: String
    let headline: String
    let detail: String
    let bars: [Double]
    let pulses: [Double]
    let laneBias: Int
    let orbitDegrees: Double
    let phaseOffset: Double
}

struct PayloadSliceSeed {
    let laneRotation: Int
    let accentStride: Int
    let swingBias: Double
    let burstWindow: Int
}

func payloadHeaderBytes(from hex: String?, fallbackSeed: String) -> [UInt8] {
    let bytes = (hex ?? "")
        .split(separator: " ")
        .compactMap { UInt8($0, radix: 16) }
    if !bytes.isEmpty {
        return bytes
    }

    let fallback = Array(fallbackSeed.utf8)
    if !fallback.isEmpty {
        return fallback
    }
    return [0x50, 0x56, 0x30, 0x38, 0x32]
}

func payloadVisualSignature(from probe: AssetProbe?, fallbackSeed: String) -> PayloadVisualSignature {
    let bytes = payloadHeaderBytes(from: probe?.rawHeaderHex, fallbackSeed: fallbackSeed)
    let layout = probe?.layout
    let headerMaskCandidate = probe?.headerMaskCandidate
    let laneBias = (Int(bytes.first ?? 0) + (layout?.nonZeroRangeCount ?? 0)) % 4
    let orbitDegrees = Double((Int(bytes.dropFirst().first ?? 0) + (layout?.leadingDataBytes ?? 0)) % 12) - 6.0
    let phaseOffset = Double(bytes.reduce(0, { $0 + Int($1) }) % 360) / 180.0 * .pi

    let bars = (0..<18).map { index in
        let primary = Double(bytes[index % bytes.count])
        let companion = Double(bytes[(index * 5 + 3) % bytes.count])
        let layoutMix = Double(((layout?.largestNonZeroRange ?? 128) + index * 29) % 256)
        return min(1.0, 0.18 + ((primary * 0.52 + companion * 0.24 + layoutMix * 0.24) / 255.0) * 0.82)
    }

    let pulses = (0..<24).map { index in
        let primary = Double(bytes[(index * 3 + 1) % bytes.count])
        let secondary = Double(bytes[(index * 7 + 2) % bytes.count])
        let zeroRun = Double(((layout?.longestZeroRunLength ?? 96) + index * 17) % 256)
        return min(1.0, 0.12 + ((primary * 0.44 + secondary * 0.36 + zeroRun * 0.20) / 255.0) * 0.92)
    }

    let headline: String
    if probe?.matchesExpectedMagic == true {
        headline = "decoded head ready"
    } else if headerMaskCandidate != nil {
        headline = "header xor hint"
    } else if probe != nil {
        headline = "payload head anchored"
    } else {
        headline = "catalog fallback"
    }

    let detail: String
    if let headerMaskCandidate {
        let keySuffix = headerMaskCandidate.derivedKeyHex.map { " / key \($0)" } ?? ""
        detail = "\(headerMaskCandidate.name)\(keySuffix)"
    } else if let suspectedDataOffset = layout?.suspectedDataOffset {
        detail = String(format: "data resumes near 0x%X", suspectedDataOffset)
    } else if let layout {
        detail = "zero-run \(layout.longestZeroRunLength)B / entropy seed"
    } else {
        detail = "no probe available"
    }

    let label = probe.map { URL(fileURLWithPath: $0.path).lastPathComponent } ?? fallbackSeed
    return PayloadVisualSignature(
        label: label,
        headline: headline,
        detail: detail,
        bars: bars,
        pulses: pulses,
        laneBias: laneBias,
        orbitDegrees: orbitDegrees,
        phaseOffset: phaseOffset
    )
}

func payloadSliceSeed(from probe: AssetProbe?, fallbackSeed: String) -> PayloadSliceSeed {
    let bytes = payloadHeaderBytes(from: probe?.rawHeaderHex, fallbackSeed: fallbackSeed)
    let layout = probe?.layout
    return PayloadSliceSeed(
        laneRotation: (Int(bytes[0]) + (layout?.nonZeroRangeCount ?? 0)) % 12,
        accentStride: max(5, (Int(bytes.dropFirst().first ?? 0) % 6) + 5),
        swingBias: Double((Int(bytes.dropFirst(2).first ?? 0) + (layout?.leadingDataBytes ?? 0)) % 7) * 0.007,
        burstWindow: max(6, ((layout?.largestNonZeroRange ?? 80) % 10) + 6)
    )
}
