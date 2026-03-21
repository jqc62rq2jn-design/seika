import Foundation

enum RuntimeCatalogBuilder {
    static func makeCatalogIfPossible() throws -> Catalog? {
        guard let gameDirectory = locateGameDirectory() else {
            return nil
        }

        let archiveNames = [
            "diva_main.cpk",
            "diva_main_region.cpk",
            "diva_dlc00.cpk",
            "diva_dlc00_region.cpk",
        ]

        var archiveSummaries: [ArchiveSummary] = []
        var songAccumulator: [String: SongAccumulator] = [:]
        var databaseAccumulator: [String: DatabaseAccumulator] = [:]
        var bootAccumulator: [String: BootAssetSummary] = [:]
        var globalExtensions = Counter<String>()
        var totalFiles = 0

        for archiveName in archiveNames {
            let archiveURL = gameDirectory.appendingPathComponent(archiveName)
            guard FileManager.default.fileExists(atPath: archiveURL.path) else {
                continue
            }

            let archive = try CPKReader.loadArchive(from: archiveURL)
            let rows = archive.rows
            totalFiles += rows.count

            var extCounter = Counter<String>()
            var dirCounter = Counter<String>()
            var totalBytes = 0
            var representativePaths: [String] = []

            for row in rows {
                totalBytes += row.fileSize
                let suffix = URL(fileURLWithPath: row.fullPath).pathExtension.lowercased()
                let normalizedSuffix = suffix.isEmpty ? "<noext>" : ".\(suffix)"
                extCounter[normalizedSuffix] += 1
                globalExtensions[normalizedSuffix] += 1
                dirCounter[row.dirName] += 1
                if representativePaths.count < 8 {
                    representativePaths.append(row.fullPath)
                }

                if let databaseName = databaseAssetName(for: row.fullPath) {
                    let canonicalPath = canonicalAssetPath(row.fullPath)
                    var databaseEntry = databaseAccumulator[canonicalPath, default: DatabaseAccumulator(name: databaseName, canonicalPath: canonicalPath)]
                    let variant = makeVariantSummary(
                        archiveName: archiveName,
                        archiveURL: archiveURL,
                        row: row,
                        includeProbe: true
                    )
                    if !databaseEntry.variants.contains(where: { $0.id == variant.id }) {
                        databaseEntry.variants.append(variant)
                    }
                    databaseAccumulator[canonicalPath] = databaseEntry
                }

                if let descriptor = bootAssetDescriptor(for: row.fullPath) {
                    let candidate = BootAssetSummary(
                        key: descriptor.key,
                        label: descriptor.label,
                        archiveName: archiveName,
                        path: row.fullPath,
                        storedSize: row.fileSize,
                        extractSize: row.extractSize,
                        probe: try? CPKReader.probeAsset(in: archiveURL, row: row)
                    )
                    if let existing = bootAccumulator[descriptor.key] {
                        let prefersCurrent = assetPathPriority(candidate.path) < assetPathPriority(existing.path)
                        if prefersCurrent {
                            bootAccumulator[descriptor.key] = candidate
                        }
                    } else {
                        bootAccumulator[descriptor.key] = candidate
                    }
                }

                for songID in songIDs(in: row.fullPath) {
                    var entry = songAccumulator[songID, default: SongAccumulator(songID: songID)]
                    entry.assetCount += 1
                    entry.categories[classify(path: row.fullPath)] += 1
                    entry.archiveHits[archiveName] += 1
                    if let difficultyKey = chartDifficultyKey(from: row.fullPath, songID: songID) {
                        let probe = try? CPKReader.probeAsset(in: archiveURL, row: row)
                        if let existing = entry.difficulties[difficultyKey] {
                            var variantPaths = Set(existing.variantPaths)
                            variantPaths.insert(row.fullPath)
                            let prefersCurrent = assetPathPriority(row.fullPath) < assetPathPriority(existing.chartPath)
                            entry.difficulties[difficultyKey] = ChartDifficultySummary(
                                key: difficultyKey,
                                label: difficultyLabel(for: difficultyKey),
                                chartPath: prefersCurrent ? row.fullPath : existing.chartPath,
                                storedSize: prefersCurrent ? row.fileSize : existing.storedSize,
                                extractSize: prefersCurrent ? row.extractSize : existing.extractSize,
                                payloadProbe: prefersCurrent ? probe : existing.payloadProbe,
                                variantPaths: variantPaths.sorted(by: variantPathSort)
                            )
                        } else {
                            entry.difficulties[difficultyKey] = ChartDifficultySummary(
                                key: difficultyKey,
                                label: difficultyLabel(for: difficultyKey),
                                chartPath: row.fullPath,
                                storedSize: row.fileSize,
                                extractSize: row.extractSize,
                                payloadProbe: probe,
                                variantPaths: [row.fullPath]
                            )
                        }
                    }
                    if row.fullPath.contains("/sound/song/pv_"),
                       row.fullPath.hasSuffix(".ogg") {
                        let variant = makeVariantSummary(
                            archiveName: archiveName,
                            archiveURL: archiveURL,
                            row: row,
                            includeProbe: true
                        )
                        if !entry.audioVariants.contains(where: { $0.id == variant.id }) {
                            entry.audioVariants.append(variant)
                        }
                        if entry.audioPath == nil || assetPathPriority(row.fullPath) < assetPathPriority(entry.audioPath ?? "") {
                            entry.audioPath = row.fullPath
                            entry.audioProbe = variant.probe
                        }
                    }
                    if entry.representativePaths.count < 10 && !entry.representativePaths.contains(row.fullPath) {
                        entry.representativePaths.append(row.fullPath)
                    }
                    songAccumulator[songID] = entry
                }
            }

            archiveSummaries.append(
                ArchiveSummary(
                    name: archiveName,
                    fileCount: rows.count,
                    totalBytes: totalBytes,
                    metadata: archive.metadata,
                    topExtensions: extCounter.mostCommon(limit: 8).map(NamedCount.init),
                    topDirectories: dirCounter.mostCommon(limit: 8).map(NamedCount.init),
                    representativePaths: representativePaths
                )
            )
        }

        guard !archiveSummaries.isEmpty else {
            return nil
        }

        let databaseAssets = databaseAccumulator.values
            .sorted { lhs, rhs in
                if lhs.name == rhs.name {
                    return lhs.canonicalPath < rhs.canonicalPath
                }
                return lhs.name < rhs.name
            }
            .map { entry in
                DatabaseAssetSummary(
                    name: entry.name,
                    canonicalPath: entry.canonicalPath,
                    variants: entry.variants.sorted(by: variantSort)
                )
            }

        let bootAssets = bootAccumulator.values.sorted { lhs, rhs in
            if lhs.key == rhs.key {
                return lhs.path < rhs.path
            }
            return lhs.key < rhs.key
        }

        let songs = songAccumulator.values
            .sorted { Int($0.songID) ?? 0 < Int($1.songID) ?? 0 }
            .map { entry in
                SongSummary(
                    songID: entry.songID,
                    assetCount: entry.assetCount,
                    audioPath: entry.audioPath,
                    audioProbe: entry.audioProbe,
                    audioVariants: entry.audioVariants.sorted(by: variantSort),
                    difficulties: entry.difficulties.values.sorted(by: difficultySort),
                    categories: entry.categories.mostCommon(limit: 6).map(NamedCount.init),
                    archiveHits: entry.archiveHits.mostCommon(limit: archiveSummaries.count).map(NamedCount.init),
                    representativePaths: entry.representativePaths
                )
            }

        return Catalog(
            generatedAt: ISO8601DateFormatter().string(from: .now),
            source: "Live CPK scan: \(gameDirectory.path)",
            totals: Totals(
                fileCount: totalFiles,
                archiveCount: archiveSummaries.count,
                songCount: songs.count,
                topExtensions: globalExtensions.mostCommon(limit: 10).map(NamedCount.init)
            ),
            archives: archiveSummaries,
            databaseAssets: databaseAssets,
            bootAssets: bootAssets,
            songs: songs
        )
    }

    private static func locateGameDirectory() -> URL? {
        let bundleParent = Bundle.main.bundleURL.deletingLastPathComponent()
        let workspaceRoot = bundleParent.deletingLastPathComponent()
        let candidates = [
            workspaceRoot.appendingPathComponent("Hatsune Miku Project DIVA Mega Mix Plus"),
            bundleParent.appendingPathComponent("Hatsune Miku Project DIVA Mega Mix Plus"),
            URL(fileURLWithPath: "/Users/tamakuwa/project_diva_mac/Hatsune Miku Project DIVA Mega Mix Plus"),
        ]
        return candidates.first(where: { FileManager.default.fileExists(atPath: $0.path) })
    }

    private static func classify(path: String) -> String {
        let checks = [
            ("sound", "/sound/"),
            ("movie", "/movie/"),
            ("script", "/script/"),
            ("lighting", "/light_param/"),
            ("objset", "/objset/"),
            ("ui-2d", "/2d/"),
            ("auth-3d", "/auth_3d/"),
            ("shader", "shader/"),
            ("rob", "/rob/"),
        ]

        for (name, token) in checks {
            if path.contains(token) || path.hasPrefix(token) {
                return name
            }
        }

        let suffix = URL(fileURLWithPath: path).pathExtension.lowercased()
        return suffix.isEmpty ? "other" : suffix
    }

    private static func songIDs(in path: String) -> [String] {
        var values: [String] = []
        if let regex = try? NSRegularExpression(pattern: "pv[_]?(\\d{3})", options: [.caseInsensitive]) {
            let range = NSRange(path.startIndex..<path.endIndex, in: path)
            for match in regex.matches(in: path, options: [], range: range) {
                guard let captureRange = Range(match.range(at: 1), in: path) else {
                    continue
                }
                values.append(String(path[captureRange]))
            }
        }
        return values
    }

    private static func chartDifficultyKey(from path: String, songID: String) -> String? {
        let pattern = "pv_\(songID)_(easy|normal|hard|extreme(?:_1)?)\\.dsc$"
        guard let regex = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) else {
            return nil
        }
        let range = NSRange(path.startIndex..<path.endIndex, in: path)
        guard let match = regex.firstMatch(in: path, options: [], range: range),
              let capture = Range(match.range(at: 1), in: path) else {
            return nil
        }
        return String(path[capture]).lowercased()
    }

    private static func difficultyLabel(for key: String) -> String {
        switch key {
        case "easy":
            return "Easy"
        case "normal":
            return "Normal"
        case "hard":
            return "Hard"
        case "extreme":
            return "Extreme"
        case "extreme_1":
            return "Extra Extreme"
        default:
            return key.capitalized
        }
    }

    private static func difficultySort(_ lhs: ChartDifficultySummary, _ rhs: ChartDifficultySummary) -> Bool {
        let order = ["easy": 0, "normal": 1, "hard": 2, "extreme": 3, "extreme_1": 4]
        let left = order[lhs.key, default: 99]
        let right = order[rhs.key, default: 99]
        if left == right {
            return lhs.chartPath < rhs.chartPath
        }
        return left < right
    }

    private static func assetPathPriority(_ path: String) -> Int {
        let prefixes = [
            "rom_steam_region_dlc/rom/",
            "rom_steam_dlc/rom/",
            "rom_steam_region/rom/",
            "rom_steam/rom/",
            "rom_switch/rom/",
            "rom_ps4_patch/rom/",
            "rom_ps4_dlc/rom/",
            "rom_ps4/rom/",
            "rom/",
        ]

        for (index, prefix) in prefixes.enumerated() where path.hasPrefix(prefix) {
            return index
        }
        return prefixes.count
    }

    private static func variantPathSort(_ lhs: String, _ rhs: String) -> Bool {
        let left = assetPathPriority(lhs)
        let right = assetPathPriority(rhs)
        if left == right {
            return lhs < rhs
        }
        return left < right
    }

    private static func variantSort(_ lhs: PayloadVariantSummary, _ rhs: PayloadVariantSummary) -> Bool {
        let left = assetPathPriority(lhs.path)
        let right = assetPathPriority(rhs.path)
        if left == right {
            if lhs.archiveName == rhs.archiveName {
                return lhs.path < rhs.path
            }
            return lhs.archiveName < rhs.archiveName
        }
        return left < right
    }

    private static func platformLabel(for path: String) -> String {
        let labels = [
            ("rom_steam_region_dlc/rom/", "steam-region-dlc"),
            ("rom_steam_dlc/rom/", "steam-dlc"),
            ("rom_steam_region/rom/", "steam-region"),
            ("rom_steam/rom/", "steam"),
            ("rom_switch/rom/", "switch"),
            ("rom_ps4_patch/rom/", "ps4-patch"),
            ("rom_ps4_dlc/rom/", "ps4-dlc"),
            ("rom_ps4/rom/", "ps4"),
            ("rom/", "base"),
        ]

        for (prefix, label) in labels where path.hasPrefix(prefix) {
            return label
        }
        return "other"
    }

    private static func canonicalAssetPath(_ path: String) -> String {
        let prefixes = [
            "rom_steam_region_dlc/rom/",
            "rom_steam_dlc/rom/",
            "rom_steam_region/rom/",
            "rom_steam/rom/",
            "rom_switch/rom/",
            "rom_ps4_patch/rom/",
            "rom_ps4_dlc/rom/",
            "rom_ps4/rom/",
            "rom/",
        ]

        for prefix in prefixes where path.hasPrefix(prefix) {
            return String(path.dropFirst(prefix.count))
        }
        return path
    }

    private static func databaseAssetName(for path: String) -> String? {
        let fileName = URL(fileURLWithPath: path).lastPathComponent
        switch fileName {
        case "game_db.txt", "pv_db.txt", "module_info.txt", "mdata_pv_db.txt":
            return fileName
        default:
            break
        }
        if path.hasSuffix("/mixmode/pv_TimingAdjust.csv") {
            return "pv_TimingAdjust.csv"
        }
        return nil
    }

    private static func bootAssetDescriptor(for path: String) -> (key: String, label: String)? {
        let fileName = URL(fileURLWithPath: path).lastPathComponent
        switch fileName {
        case "SEGAlogo_Attack_White_Ver.4.usm":
            return ("sega_logo_movie", "SEGA Logo Movie")
        case "SEGAlogo_Attack_White_Ver.4.ogg":
            return ("sega_logo_bgm", "SEGA Logo BGM")
        case "MEGA39sOP.usm":
            return ("opening_movie", "Opening Movie")
        case "MEGA39sOP.ogg":
            return ("opening_bgm", "Opening BGM")
        default:
            return nil
        }
    }

    private static func makeVariantSummary(
        archiveName: String,
        archiveURL: URL,
        row: CPKRow,
        includeProbe: Bool
    ) -> PayloadVariantSummary {
        PayloadVariantSummary(
            archiveName: archiveName,
            platform: platformLabel(for: row.fullPath),
            path: row.fullPath,
            rawFileOffset: row.rawFileOffset,
            fileOffset: row.resolvedFileOffset,
            offsetMode: row.offsetMode,
            storedSize: row.fileSize,
            extractSize: row.extractSize,
            probe: includeProbe ? (try? CPKReader.probeAsset(in: archiveURL, row: row)) : nil
        )
    }
}

private struct SongAccumulator {
    let songID: String
    var assetCount = 0
    var audioPath: String?
    var audioProbe: AssetProbe?
    var audioVariants: [PayloadVariantSummary] = []
    var difficulties: [String: ChartDifficultySummary] = [:]
    var categories = Counter<String>()
    var archiveHits = Counter<String>()
    var representativePaths: [String] = []
}

private struct DatabaseAccumulator {
    let name: String
    let canonicalPath: String
    var variants: [PayloadVariantSummary] = []
}

private struct CPKRow {
    let dirName: String
    let fileName: String
    let fileSize: Int
    let extractSize: Int
    let rawFileOffset: Int64
    let resolvedFileOffset: Int64
    let offsetMode: String
    let fullPath: String
}

private struct CPKArchive {
    let metadata: [ArchiveMetadataEntry]
    let rows: [CPKRow]
}

private enum UTFValue {
    case string(String)
    case unsigned(UInt64)
    case signed(Int64)
    case float(Float)
    case pair(UInt32, UInt32)
    case none

    var stringValue: String? {
        if case .string(let value) = self {
            return value
        }
        return nil
    }

    var intValue: Int64? {
        switch self {
        case .unsigned(let value):
            return Int64(value)
        case .signed(let value):
            return value
        default:
            return nil
        }
    }
}

private struct UTFColumn {
    let storage: UInt8
    let valueType: UInt8
    let name: String
    let defaultValue: UTFValue
}

private enum CPKReader {
    private static let metadataKeys = [
        "ContentOffset",
        "ContentSize",
        "TocOffset",
        "TocSize",
        "EtocOffset",
        "EtocSize",
        "GtocOffset",
        "GtocSize",
        "Codec",
        "CpkMode",
        "EnableTocCrc",
        "EnableFileCrc",
        "CrcMode",
        "Files",
        "Version",
        "Revision",
    ]

    static func loadArchive(from url: URL) throws -> CPKArchive {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }

        let headerPayload = try readChunkPayload(handle: handle, offset: 0).payload
        let headerRows = try parseUTFTable(payload: headerPayload).rows
        guard let header = headerRows.first,
              let tocOffset = header["TocOffset"]?.intValue else {
            throw NSError(domain: "RuntimeCPKCatalog", code: 1, userInfo: [NSLocalizedDescriptionKey: "TocOffset を読めません"])
        }
        let contentOffset: Int64 = header["ContentOffset"]?.intValue ?? 0
        let align: Int64 = header["Align"]?.intValue ?? 1
        let baseOffset: Int64 = [contentOffset, tocOffset].filter { $0 > 0 }.min() ?? 0
        let archiveSize = archiveByteSize(url: url)
        let metadata = metadataEntries(from: header)

        let tocPayload = try readChunkPayload(handle: handle, offset: UInt64(tocOffset)).payload
        let rows = try parseUTFTable(payload: tocPayload).rows

        let resolvedRows: [CPKRow] = rows.compactMap { row -> CPKRow? in
            guard
                let dirName = row["DirName"]?.stringValue,
                let fileName = row["FileName"]?.stringValue,
                let fileSize = row["FileSize"]?.intValue,
                let extractSize = row["ExtractSize"]?.intValue,
                let fileOffset = row["FileOffset"]?.intValue
            else {
                return nil
            }

            let fullPath = dirName.isEmpty ? fileName : "\(dirName)/\(fileName)"
            let resolvedOffset = resolveFileOffset(
                rawFileOffset: fileOffset,
                baseOffset: baseOffset,
                align: align,
                fileSize: fileSize,
                archiveSize: archiveSize
            )
            return CPKRow(
                dirName: dirName,
                fileName: fileName,
                fileSize: Int(fileSize),
                extractSize: Int(extractSize),
                rawFileOffset: fileOffset,
                resolvedFileOffset: resolvedOffset.offset,
                offsetMode: resolvedOffset.mode,
                fullPath: fullPath
            )
        }

        return CPKArchive(metadata: metadata, rows: resolvedRows)
    }

    static func probeAsset(
        in url: URL,
        row: CPKRow,
        headerLength: Int = 16,
        sampleLength: Int = 4096,
        layoutScanLength: Int = 65536
    ) throws -> AssetProbe {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }

        try handle.seek(toOffset: UInt64(row.resolvedFileOffset))
        let readLength = max(headerLength, sampleLength, layoutScanLength)
        let boundedReadLength = row.fileSize > 0 ? min(readLength, row.fileSize) : readLength
        let sample = try handle.read(upToCount: max(1, boundedReadLength)) ?? Data()
        let prefix = sample.prefix(max(1, headerLength))
        let entropySample = sample.prefix(max(sampleLength, headerLength))
        let expectedMagic = expectedMagicLabel(for: row.fullPath)
        let rawHeaderHex = prefix.map { String(format: "%02X", $0) }.joined(separator: " ")
        let asciiPreview = prefix.map(printableCharacter).joined()
        let matchesExpectedMagic = expectedMagic?.bytes.elementsEqual(prefix.prefix(expectedMagic?.bytes.count ?? 0)) ?? false
        let sampleEntropy = shannonEntropy(entropySample)
        let layout = analyzePayloadLayout(sample)
        let headerMaskCandidate = headerMaskCandidate(
            sample: sample,
            expectedMagic: expectedMagic,
            headerLength: headerLength
        )

        let note: String
        if expectedMagic != nil {
            if matchesExpectedMagic {
                note = "期待したシグネチャと一致しています。ここは平文、または少なくとも先頭は復号済みです。"
            } else {
                note = "期待したシグネチャと一致しません。少なくとも先頭 payload は暗号化または別形式です。"
            }
        } else {
            note = "この拡張子用の既知シグネチャは未定義です。"
        }

        return AssetProbe(
            path: row.fullPath,
            rawFileOffset: row.rawFileOffset,
            fileOffset: row.resolvedFileOffset,
            offsetMode: row.offsetMode,
            storedSize: row.fileSize,
            extractSize: row.extractSize,
            sampleEntropy: sampleEntropy,
            rawHeaderHex: rawHeaderHex,
            asciiPreview: asciiPreview,
            expectedMagic: expectedMagic?.label,
            matchesExpectedMagic: matchesExpectedMagic,
            layout: layout,
            headerMaskCandidate: headerMaskCandidate,
            note: note
        )
    }

    private static func readChunkPayload(handle: FileHandle, offset: UInt64) throws -> (chunkType: String, payload: Data) {
        try handle.seek(toOffset: offset)
        guard let header = try handle.read(upToCount: 16), header.count == 16 else {
            throw NSError(domain: "RuntimeCPKCatalog", code: 2, userInfo: [NSLocalizedDescriptionKey: "chunk header を読めません"])
        }

        let chunkType = String(decoding: header.prefix(4), as: UTF8.self)
        let payloadSize = Int(header.u64LE(at: 8))
        guard let payload = try handle.read(upToCount: payloadSize), payload.count == payloadSize else {
            throw NSError(domain: "RuntimeCPKCatalog", code: 3, userInfo: [NSLocalizedDescriptionKey: "chunk payload を読めません"])
        }

        if payload.starts(with: Data("@UTF".utf8)) {
            return (chunkType, payload)
        }

        return (chunkType, decryptUTF(payload))
    }

    private static func decryptUTF(_ data: Data) -> Data {
        var seed: UInt32 = 0x655F
        let multiplier: UInt32 = 0x4115
        var out = Data(count: data.count)

        for index in 0..<data.count {
            out[index] = data[index] ^ UInt8(seed & 0xFF)
            seed = seed &* multiplier
        }

        return out
    }

    private static func archiveByteSize(url: URL) -> Int64 {
        let attributes = try? FileManager.default.attributesOfItem(atPath: url.path)
        return (attributes?[.size] as? NSNumber)?.int64Value ?? 0
    }

    private static func metadataEntries(from header: [String: UTFValue]) -> [ArchiveMetadataEntry] {
        metadataKeys.compactMap { key in
            guard let value = header[key], let formatted = formatMetadataValue(key: key, value: value) else {
                return nil
            }
            return ArchiveMetadataEntry(name: key, value: formatted)
        }
    }

    private static func formatMetadataValue(key: String, value: UTFValue) -> String? {
        switch value {
        case .string(let text):
            return text.isEmpty ? nil : text
        case .unsigned(let number):
            return formatNumericMetadata(key: key, value: Int64(bitPattern: number))
        case .signed(let number):
            return formatNumericMetadata(key: key, value: number)
        case .float(let number):
            return String(format: "%.4f", number)
        case .pair(let left, let right):
            return "\(left), \(right)"
        case .none:
            return nil
        }
    }

    private static func formatNumericMetadata(key: String, value: Int64) -> String {
        if key.hasSuffix("Offset") || key.hasSuffix("Size") {
            return "0x\(String(value, radix: 16, uppercase: true)) (\(value))"
        }
        return "\(value)"
    }

    private static func resolveFileOffset(
        rawFileOffset: Int64,
        baseOffset: Int64,
        align: Int64,
        fileSize: Int64,
        archiveSize: Int64
    ) -> (offset: Int64, mode: String) {
        let absoluteOffset = rawFileOffset
        var baseRelativeOffset = baseOffset + rawFileOffset
        if align > 1 {
            let remainder = baseRelativeOffset % align
            if remainder != 0 {
                baseRelativeOffset += align - remainder
            }
        }

        func isValid(_ offset: Int64) -> Bool {
            guard offset >= 0 else {
                return false
            }
            guard archiveSize > 0 else {
                return true
            }
            return offset + max(fileSize, 0) <= archiveSize
        }

        if isValid(baseRelativeOffset) {
            return (baseRelativeOffset, "base-relative-aligned")
        }
        if isValid(absoluteOffset) {
            return (absoluteOffset, "absolute-fallback")
        }
        return (baseRelativeOffset, "base-relative-fallback")
    }

    private static func parseUTFTable(payload: Data) throws -> (tableName: String, rows: [[String: UTFValue]]) {
        guard payload.starts(with: Data("@UTF".utf8)) else {
            throw NSError(domain: "RuntimeCPKCatalog", code: 4, userInfo: [NSLocalizedDescriptionKey: "@UTF payload ではありません"])
        }

        let rowsOffset = Int(payload.u32BE(at: 8)) + 8
        let stringsOffset = Int(payload.u32BE(at: 12)) + 8
        let dataOffset = Int(payload.u32BE(at: 16)) + 8
        let tableNameOffset = Int(payload.u32BE(at: 20))

        let numberOfColumns = Int(payload.u16BE(at: 0x18))
        let rowLength = Int(payload.u16BE(at: 0x1A))
        let numberOfRows = Int(payload.u32BE(at: 0x1C))

        let strings = payload.subdata(in: stringsOffset..<dataOffset)

        func string(at offset: Int) -> String {
            guard offset >= 0 && offset < strings.count else {
                return ""
            }
            let suffix = strings[offset...]
            let endIndex = suffix.firstIndex(of: 0) ?? strings.endIndex
            return String(decoding: strings[offset..<endIndex], as: UTF8.self)
        }

        var columns: [UTFColumn] = []
        var cursor = 0x20

        for _ in 0..<numberOfColumns {
            let flag = payload[cursor]
            cursor += 1
            let nameOffset = Int(payload.u32BE(at: cursor))
            cursor += 4

            let storage = flag & 0xF0
            let valueType = flag & 0x0F
            var defaultValue: UTFValue = .none

            if storage == 0x30 {
                let result = try decodeValue(valueType: valueType, data: payload, offset: cursor, stringLookup: string)
                defaultValue = result.value
                cursor += result.length
            }

            columns.append(
                UTFColumn(
                    storage: storage,
                    valueType: valueType,
                    name: string(at: nameOffset),
                    defaultValue: defaultValue
                )
            )
        }

        var rows: [[String: UTFValue]] = []
        var rowCursor = rowsOffset

        for _ in 0..<numberOfRows {
            var fieldCursor = rowCursor
            var row: [String: UTFValue] = [:]
            for column in columns {
                switch column.storage {
                case 0x10:
                    row[column.name] = UTFValue.none
                case 0x30:
                    row[column.name] = column.defaultValue
                case 0x50:
                    let result = try decodeValue(valueType: column.valueType, data: payload, offset: fieldCursor, stringLookup: string)
                    row[column.name] = result.value
                    fieldCursor += result.length
                default:
                    throw NSError(domain: "RuntimeCPKCatalog", code: 5, userInfo: [NSLocalizedDescriptionKey: "未対応 storage: \(column.storage)"])
                }
            }
            rows.append(row)
            rowCursor += rowLength
        }

        return (string(at: tableNameOffset), rows)
    }

    private static func decodeValue(
        valueType: UInt8,
        data: Data,
        offset: Int,
        stringLookup: (Int) -> String
    ) throws -> (value: UTFValue, length: Int) {
        switch valueType {
        case 0x0:
            return (.unsigned(UInt64(data[offset])), 1)
        case 0x1:
            return (.signed(Int64(Int8(bitPattern: data[offset]))), 1)
        case 0x2:
            return (.unsigned(UInt64(data.u16BE(at: offset))), 2)
        case 0x3:
            return (.signed(Int64(Int16(bitPattern: data.u16BE(at: offset)))), 2)
        case 0x4:
            return (.unsigned(UInt64(data.u32BE(at: offset))), 4)
        case 0x5:
            return (.signed(Int64(Int32(bitPattern: data.u32BE(at: offset)))), 4)
        case 0x6:
            return (.unsigned(data.u64BE(at: offset)), 8)
        case 0x7:
            return (.signed(Int64(bitPattern: data.u64BE(at: offset))), 8)
        case 0x8:
            return (.float(Float(bitPattern: data.u32BE(at: offset))), 4)
        case 0xA:
            return (.string(stringLookup(Int(data.u32BE(at: offset)))), 4)
        case 0xB:
            return (.pair(data.u32BE(at: offset), data.u32BE(at: offset + 4)), 8)
        default:
            throw NSError(domain: "RuntimeCPKCatalog", code: 6, userInfo: [NSLocalizedDescriptionKey: "未対応 value type: \(valueType)"])
        }
    }
}

private struct ExpectedMagic {
    let label: String
    let bytes: Data
}

private func headerMaskCandidate(
    sample: Data,
    expectedMagic: ExpectedMagic?,
    headerLength: Int
) -> HeaderMaskCandidate? {
    guard let expectedMagic else {
        return nil
    }
    let expectedBytes = Array(expectedMagic.bytes)
    guard sample.count >= expectedBytes.count else {
        return nil
    }

    let rawBytes = Array(sample)
    let keyBytes = zip(rawBytes.prefix(expectedBytes.count), expectedBytes).map { pair in
        pair.0 ^ pair.1
    }
    guard keyBytes.contains(where: { $0 != 0 }) else {
        return nil
    }

    let transformedPrefix = rawBytes.prefix(max(expectedBytes.count, headerLength)).enumerated().map { index, byte in
        byte ^ keyBytes[index % keyBytes.count]
    }
    guard transformedPrefix.starts(with: expectedBytes) else {
        return nil
    }

    let headerBytes = transformedPrefix.prefix(headerLength)
    return HeaderMaskCandidate(
        name: "repeat_xor_expected",
        note: "expected magic 由来の repeat-xor 候補。full decode 未確認の header hint です。",
        rawHeaderHex: headerBytes.map { String(format: "%02X", $0) }.joined(separator: " "),
        asciiPreview: headerBytes.map(printableCharacter).joined(),
        derivedKeyHex: keyBytes.map { String(format: "%02X", $0) }.joined()
    )
}

private func expectedMagicLabel(for path: String) -> ExpectedMagic? {
    let suffix = URL(fileURLWithPath: path).pathExtension.lowercased()
    switch suffix {
    case "ogg":
        return ExpectedMagic(label: "OggS", bytes: Data("OggS".utf8))
    case "usm":
        return ExpectedMagic(label: "CRID", bytes: Data("CRID".utf8))
    case "jpg", "jpeg":
        return ExpectedMagic(label: "FF D8 FF", bytes: Data([0xFF, 0xD8, 0xFF]))
    case "bntx":
        return ExpectedMagic(label: "BNTX", bytes: Data("BNTX".utf8))
    case "cso":
        return ExpectedMagic(label: "DXBC", bytes: Data("DXBC".utf8))
    default:
        return nil
    }
}

private func printableCharacter(for byte: UInt8) -> String {
    if byte == 0x0A {
        return "\\n"
    }
    if byte == 0x0D {
        return "\\r"
    }
    if byte == 0x09 {
        return "\\t"
    }
    if (0x20...0x7E).contains(byte) {
        return String(UnicodeScalar(byte))
    }
    return "."
}

private func shannonEntropy(_ data: Data) -> Double {
    guard !data.isEmpty else {
        return 0
    }

    var counts = Array(repeating: 0, count: 256)
    for byte in data {
        counts[Int(byte)] += 1
    }

    let total = Double(data.count)
    return counts.reduce(into: 0.0) { partial, count in
        guard count > 0 else {
            return
        }
        let probability = Double(count) / total
        partial -= probability * log2(probability)
    }
}

private func analyzePayloadLayout(_ data: Data) -> PayloadLayoutSummary {
    guard !data.isEmpty else {
        return PayloadLayoutSummary(
            scanLength: 0,
            leadingDataBytes: 0,
            longestZeroRunOffset: nil,
            longestZeroRunLength: 0,
            suspectedDataOffset: nil,
            nonZeroRangeCount: 0,
            largestNonZeroRange: 0,
            note: "payload sample is empty"
        )
    }

    var leadingDataBytes = 0
    while leadingDataBytes < data.count, data[leadingDataBytes] != 0 {
        leadingDataBytes += 1
    }

    var longestZeroRunOffset: Int?
    var longestZeroRunLength = 0
    var suspectedDataOffset: Int?
    var suspectedGapLength = 0
    var nonZeroRangeCount = 0
    var largestNonZeroRange = 0
    var cursor = 0

    while cursor < data.count {
        if data[cursor] == 0 {
            let start = cursor
            while cursor < data.count, data[cursor] == 0 {
                cursor += 1
            }
            let length = cursor - start
            if length > longestZeroRunLength {
                longestZeroRunLength = length
                longestZeroRunOffset = start
            }
            if suspectedDataOffset == nil,
               start == leadingDataBytes,
               length >= 64,
               cursor < data.count {
                suspectedDataOffset = cursor
                suspectedGapLength = length
            }
        } else {
            let start = cursor
            while cursor < data.count, data[cursor] != 0 {
                cursor += 1
            }
            let length = cursor - start
            nonZeroRangeCount += 1
            largestNonZeroRange = max(largestNonZeroRange, length)
        }
    }

    let note: String
    if let suspectedDataOffset {
        note = String(
            format: "leading %dB data -> %dB zero gap -> payload resumes near 0x%X within %dB scan",
            leadingDataBytes,
            suspectedGapLength,
            suspectedDataOffset,
            data.count
        )
    } else if let longestZeroRunOffset {
        note = String(
            format: "longest zero run %dB at 0x%X within %dB scan",
            longestZeroRunLength,
            longestZeroRunOffset,
            data.count
        )
    } else {
        note = "no aligned zero-gap pattern seen in sampled payload"
    }

    return PayloadLayoutSummary(
        scanLength: data.count,
        leadingDataBytes: leadingDataBytes,
        longestZeroRunOffset: longestZeroRunOffset,
        longestZeroRunLength: longestZeroRunLength,
        suspectedDataOffset: suspectedDataOffset,
        nonZeroRangeCount: nonZeroRangeCount,
        largestNonZeroRange: largestNonZeroRange,
        note: note
    )
}

private struct Counter<Key: Hashable> {
    private var storage: [Key: Int] = [:]

    subscript(key: Key) -> Int {
        get { storage[key, default: 0] }
        set { storage[key] = newValue }
    }

    mutating func increment(_ key: Key) {
        storage[key, default: 0] += 1
    }

    func mostCommon(limit: Int) -> [(key: Key, value: Int)] {
        Array(storage.sorted { lhs, rhs in
            if lhs.value == rhs.value {
                return String(describing: lhs.key) < String(describing: rhs.key)
            }
            return lhs.value > rhs.value
        }.prefix(limit))
    }
}

private extension NamedCount {
    init(_ pair: (key: String, value: Int)) {
        self.init(name: pair.key, count: pair.value)
    }
}

private extension Data {
    func u16BE(at offset: Int) -> UInt16 {
        let slice = self[offset..<(offset + 2)]
        return slice.reduce(0) { ($0 << 8) | UInt16($1) }
    }

    func u32BE(at offset: Int) -> UInt32 {
        let slice = self[offset..<(offset + 4)]
        return slice.reduce(0) { ($0 << 8) | UInt32($1) }
    }

    func u64BE(at offset: Int) -> UInt64 {
        let slice = self[offset..<(offset + 8)]
        return slice.reduce(0) { ($0 << 8) | UInt64($1) }
    }

    func u64LE(at offset: Int) -> UInt64 {
        let slice = self[offset..<(offset + 8)]
        return slice.enumerated().reduce(0) { partial, item in
            partial | (UInt64(item.element) << (UInt64(item.offset) * 8))
        }
    }
}
