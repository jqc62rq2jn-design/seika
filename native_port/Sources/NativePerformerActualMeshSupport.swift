import CoreGraphics
import Foundation

enum NativePerformerActualMeshRole: String, Hashable {
    case body
    case outer
    case skirt
    case tie
    case sleeve
    case belt
    case legs
    case ornament
    case effect
    case underlay
}

struct NativePerformerActualMeshBand: Identifiable, Hashable {
    let meshName: String
    let ordinal: Int
    let uvBounds: CGRect
    let normalizedHull: [CGPoint]
    let centerXNormalized: Double
    let centerYNormalized: Double
    let widthNormalized: Double
    let heightNormalized: Double
    let depthNormalized: Double
    let horizontalBias: Double
    let verticalProgress: Double

    var id: String {
        "\(meshName)-band-\(ordinal)"
    }
}

struct NativePerformerActualMeshGeometry: Identifiable, Hashable {
    let name: String
    let role: NativePerformerActualMeshRole
    let materialIndex: Int
    let vertexCount: Int
    let triangleCount: Int
    let uvBounds: CGRect
    let normalizedHull: [CGPoint]
    let deformationBands: [NativePerformerActualMeshBand]
    let centerXNormalized: Double
    let centerYNormalized: Double
    let widthNormalized: Double
    let heightNormalized: Double
    let depthNormalized: Double

    var id: String {
        name
    }

    var isEffectLayer: Bool {
        let lower = name.lowercased()
        return role == .effect
            || lower.contains("flash")
            || lower.contains("light")
            || lower.contains("alpha")
    }

    var isHeadAccessory: Bool {
        let lower = name.lowercased()
        return lower.contains("tail")
            || lower.contains("front")
            || lower.contains("back")
            || lower.contains("ribbon")
            || lower.contains("atam")
    }

    var layerIndex: Int {
        switch role {
        case .legs:
            return 0
        case .underlay:
            return 1
        case .body:
            return 2
        case .outer:
            return 3
        case .belt:
            return 4
        case .tie:
            return 5
        case .skirt:
            return 6
        case .sleeve:
            return 7
        case .ornament:
            return 8
        case .effect:
            return 9
        }
    }

    var shortLabel: String {
        "\(name):\(triangleCount)"
    }

    var bandCount: Int {
        deformationBands.count
    }
}

extension NativePerformerMeshProfile {
    static func parseActualMeshes(from data: Data) -> [NativePerformerActualMeshGeometry] {
        guard data.count >= 0x40 else {
            return []
        }

        let signature = data.meshU32LE(at: 0)
        guard signature == 0x05062500 || signature == 0x05062501 else {
            return []
        }

        let objectCount = Int(data.meshI32LE(at: 4))
        let objectsOffset = Int(data.meshU32LE(at: 12))
        guard objectCount > 0,
              objectsOffset > 0,
              objectsOffset + objectCount * 4 <= data.count else {
            return []
        }

        struct RawMeshGeometry {
            let name: String
            let role: NativePerformerActualMeshRole
            let materialIndex: Int
            let vertexCount: Int
            let triangleCount: Int
            let minX: Double
            let maxX: Double
            let minY: Double
            let maxY: Double
            let minZ: Double
            let maxZ: Double
            let uvBounds: CGRect
            let normalizedHull: [CGPoint]
            let deformationBands: [NativePerformerActualMeshBand]
        }

        var rawMeshes: [RawMeshGeometry] = []

        for objectIndex in 0..<objectCount {
            let objectOffset = Int(data.meshU32LE(at: objectsOffset + objectIndex * 4))
            guard objectOffset > 0,
                  objectOffset + 0x28 <= data.count else {
                continue
            }

            let meshCount = Int(data.meshI32LE(at: objectOffset + 24))
            let meshesOffset = Int(data.meshU32LE(at: objectOffset + 28))
            guard meshCount > 0 else {
                continue
            }

            for meshIndex in 0..<meshCount {
                let meshOffset = objectOffset + meshesOffset + meshIndex * 0xD8
                guard meshOffset + 0xD8 <= data.count else {
                    continue
                }

                let vertexFormat = data.meshU32LE(at: meshOffset + 28)
                if (vertexFormat & 0x8000_0000) != 0 {
                    continue
                }

                let subMeshCount = Int(data.meshI32LE(at: meshOffset + 20))
                let subMeshesOffset = Int(data.meshU32LE(at: meshOffset + 24))
                let vertexCount = Int(data.meshI32LE(at: meshOffset + 36))
                guard subMeshCount > 0, vertexCount > 0 else {
                    continue
                }

                let name = data.meshFixedCString(at: meshOffset + 0x98, length: 64)
                guard !name.isEmpty else {
                    continue
                }

                let positionAttributeOffset = Int(data.meshU32LE(at: meshOffset + 40))
                let texCoord0AttributeOffset = Int(data.meshU32LE(at: meshOffset + 56))
                guard positionAttributeOffset > 0,
                      texCoord0AttributeOffset > 0,
                      objectOffset + positionAttributeOffset + vertexCount * 12 <= data.count,
                      objectOffset + texCoord0AttributeOffset + vertexCount * 8 <= data.count else {
                    continue
                }

                let positions = (0..<vertexCount).map { vertexIndex -> SIMD3<Double> in
                    let base = objectOffset + positionAttributeOffset + vertexIndex * 12
                    return SIMD3<Double>(
                        Double(data.meshF32LE(at: base)),
                        Double(data.meshF32LE(at: base + 4)),
                        Double(data.meshF32LE(at: base + 8))
                    )
                }

                let uvs = (0..<vertexCount).map { vertexIndex -> CGPoint in
                    let base = objectOffset + texCoord0AttributeOffset + vertexIndex * 8
                    let u = Double(data.meshF32LE(at: base))
                    let v = 1.0 - Double(data.meshF32LE(at: base + 4))
                    return CGPoint(x: max(0, min(1, u)), y: max(0, min(1, v)))
                }

                var usedVertexIndices = Set<Int>()
                var triangleCount = 0
                var dominantMaterialIndex = 0
                var dominantTriangleCount = -1

                for subMeshIndex in 0..<subMeshCount {
                    let subMeshOffset = objectOffset + subMeshesOffset + subMeshIndex * 0x5C
                    guard subMeshOffset + 0x5C <= data.count else {
                        continue
                    }

                    let materialIndex = Int(data.meshU32LE(at: subMeshOffset + 20))
                    let primitiveType = Int(data.meshU32LE(at: subMeshOffset + 44))
                    let indexFormat = Int(data.meshI32LE(at: subMeshOffset + 48))
                    let indexCount = Int(data.meshI32LE(at: subMeshOffset + 52))
                    let indicesOffset = Int(data.meshU32LE(at: subMeshOffset + 56))
                    guard indexCount >= 3,
                          indicesOffset > 0 else {
                        continue
                    }

                    let indices = parseMeshIndices(
                        data: data,
                        objectOffset: objectOffset,
                        indicesOffset: indicesOffset,
                        indexCount: indexCount,
                        indexFormat: indexFormat
                    )
                    guard !indices.isEmpty else {
                        continue
                    }

                    let triangles = unstripifyOrTriangles(indices: indices, primitiveType: primitiveType)
                    guard !triangles.isEmpty else {
                        continue
                    }

                    for index in triangles where index >= 0 && index < vertexCount {
                        usedVertexIndices.insert(index)
                    }
                    triangleCount += triangles.count / 3
                    if triangles.count / 3 > dominantTriangleCount {
                        dominantTriangleCount = triangles.count / 3
                        dominantMaterialIndex = materialIndex
                    }
                }

                guard !usedVertexIndices.isEmpty, triangleCount > 0 else {
                    continue
                }

                var minX = Double.greatestFiniteMagnitude
                var maxX = -Double.greatestFiniteMagnitude
                var minY = Double.greatestFiniteMagnitude
                var maxY = -Double.greatestFiniteMagnitude
                var minZ = Double.greatestFiniteMagnitude
                var maxZ = -Double.greatestFiniteMagnitude
                var minU = Double.greatestFiniteMagnitude
                var maxU = -Double.greatestFiniteMagnitude
                var minV = Double.greatestFiniteMagnitude
                var maxV = -Double.greatestFiniteMagnitude
                var hullSeed: [CGPoint] = []

                for index in usedVertexIndices.sorted() {
                    let position = positions[index]
                    minX = min(minX, position.x)
                    maxX = max(maxX, position.x)
                    minY = min(minY, position.y)
                    maxY = max(maxY, position.y)
                    minZ = min(minZ, position.z)
                    maxZ = max(maxZ, position.z)

                    let uv = uvs[index]
                    minU = min(minU, uv.x)
                    maxU = max(maxU, uv.x)
                    minV = min(minV, uv.y)
                    maxV = max(maxV, uv.y)
                    hullSeed.append(uv)
                }

                let uvWidth = max(0.0001, maxU - minU)
                let uvHeight = max(0.0001, maxV - minV)
                let hull = simplifiedHull(points: hullSeed)
                let normalizedHull = hull.map { point in
                    CGPoint(
                        x: max(0, min(1, (point.x - minU) / uvWidth)),
                        y: max(0, min(1, (point.y - minV) / uvHeight))
                    )
                }
                let role = actualMeshRole(forMeshName: name)
                let usedVertexList = usedVertexIndices.sorted()
                let deformationBands = makeActualMeshBands(
                    meshName: name,
                    role: role,
                    usedVertexIndices: usedVertexList,
                    positions: positions,
                    uvs: uvs,
                    minX: minX,
                    maxX: maxX,
                    minY: minY,
                    maxY: maxY,
                    minZ: minZ,
                    maxZ: maxZ,
                    minU: minU,
                    maxU: maxU,
                    minV: minV,
                    maxV: maxV
                )

                rawMeshes.append(
                    RawMeshGeometry(
                        name: name,
                        role: role,
                        materialIndex: dominantMaterialIndex,
                        vertexCount: usedVertexIndices.count,
                        triangleCount: triangleCount,
                        minX: minX,
                        maxX: maxX,
                        minY: minY,
                        maxY: maxY,
                        minZ: minZ,
                        maxZ: maxZ,
                        uvBounds: CGRect(x: minU, y: minV, width: uvWidth, height: uvHeight),
                        normalizedHull: normalizedHull.count >= 3 ? normalizedHull : [
                            CGPoint(x: 0, y: 0),
                            CGPoint(x: 1, y: 0),
                            CGPoint(x: 1, y: 1),
                            CGPoint(x: 0, y: 1),
                        ],
                        deformationBands: deformationBands
                    )
                )
            }
        }

        guard !rawMeshes.isEmpty else {
            return []
        }

        let globalMinX = rawMeshes.map(\.minX).min() ?? 0
        let globalMaxX = rawMeshes.map(\.maxX).max() ?? 1
        let globalMinY = rawMeshes.map(\.minY).min() ?? 0
        let globalMaxY = rawMeshes.map(\.maxY).max() ?? 1
        let globalMinZ = rawMeshes.map(\.minZ).min() ?? 0
        let globalMaxZ = rawMeshes.map(\.maxZ).max() ?? 1
        let globalWidth = max(0.0001, globalMaxX - globalMinX)
        let globalHeight = max(0.0001, globalMaxY - globalMinY)
        let globalDepth = max(0.0001, globalMaxZ - globalMinZ)
        let globalCenterX = (globalMinX + globalMaxX) * 0.5
        let globalCenterY = (globalMinY + globalMaxY) * 0.5
        let globalCenterZ = (globalMinZ + globalMaxZ) * 0.5

        return rawMeshes.map { mesh in
            let centerX = (mesh.minX + mesh.maxX) * 0.5
            let centerY = (mesh.minY + mesh.maxY) * 0.5
            let centerZ = (mesh.minZ + mesh.maxZ) * 0.5
            return NativePerformerActualMeshGeometry(
                name: mesh.name,
                role: mesh.role,
                materialIndex: mesh.materialIndex,
                vertexCount: mesh.vertexCount,
                triangleCount: mesh.triangleCount,
                uvBounds: mesh.uvBounds,
                normalizedHull: mesh.normalizedHull,
                deformationBands: mesh.deformationBands,
                centerXNormalized: (centerX - globalCenterX) / globalWidth,
                centerYNormalized: -((centerY - globalCenterY) / globalHeight),
                widthNormalized: (mesh.maxX - mesh.minX) / globalWidth,
                heightNormalized: (mesh.maxY - mesh.minY) / globalHeight,
                depthNormalized: (centerZ - globalCenterZ) / globalDepth
            )
        }
    }

    private static func actualMeshRole(forMeshName name: String) -> NativePerformerActualMeshRole {
        let lower = name.lowercased()
        if lower.contains("sakura") || lower.contains("green_") {
            return .ornament
        }
        if lower.contains("flash") || lower.contains("light") || lower.contains("alpha") {
            return .effect
        }
        if lower.contains("belt") {
            return .belt
        }
        if lower.contains("tie") {
            return .tie
        }
        if lower.contains("skirt") {
            return .skirt
        }
        if lower.contains("sleeve") || lower.contains("arm_") {
            return .sleeve
        }
        if lower.contains("tights") || lower.contains("shorts") || lower.contains("leg") {
            return .legs
        }
        if lower.contains("outer") {
            return .outer
        }
        if lower.contains("body") {
            return .body
        }
        return .underlay
    }
}

private extension NativePerformerMeshProfile {
    static func parseMeshIndices(
        data: Data,
        objectOffset: Int,
        indicesOffset: Int,
        indexCount: Int,
        indexFormat: Int
    ) -> [Int] {
        let absoluteOffset = objectOffset + indicesOffset
        switch indexFormat {
        case 0:
            guard absoluteOffset + indexCount <= data.count else {
                return []
            }
            return (0..<indexCount).map { index in
                let value = Int(data[absoluteOffset + index])
                return value == 0xFF ? -1 : value
            }
        case 1:
            guard absoluteOffset + indexCount * 2 <= data.count else {
                return []
            }
            return (0..<indexCount).map { index in
                let value = Int(data.meshU16LE(at: absoluteOffset + index * 2))
                return value == 0xFFFF ? -1 : value
            }
        case 2:
            guard absoluteOffset + indexCount * 4 <= data.count else {
                return []
            }
            return (0..<indexCount).map { index in
                let value = Int(data.meshU32LE(at: absoluteOffset + index * 4))
                return value == Int(UInt32.max) ? -1 : value
            }
        default:
            return []
        }
    }

    static func unstripifyOrTriangles(indices: [Int], primitiveType: Int) -> [Int] {
        switch primitiveType {
        case 4:
            var triangles: [Int] = []
            triangles.reserveCapacity(indices.count)
            for index in stride(from: 0, to: indices.count - 2, by: 3) {
                let a = indices[index]
                let b = indices[index + 1]
                let c = indices[index + 2]
                guard a >= 0, b >= 0, c >= 0,
                      a != b, b != c, c != a else {
                    continue
                }
                triangles.append(contentsOf: [a, b, c])
            }
            return triangles
        case 5:
            guard indices.count >= 3 else {
                return []
            }
            var triangles: [Int] = []
            triangles.reserveCapacity((indices.count - 2) * 3)
            var a = indices[0]
            var b = indices[1]
            var direction = false
            var cursor = 2

            while cursor < indices.count {
                let c = indices[cursor]
                if c < 0 {
                    if cursor + 2 >= indices.count {
                        break
                    }
                    a = indices[cursor + 1]
                    b = indices[cursor + 2]
                    direction = false
                    cursor += 3
                    continue
                }

                direction.toggle()
                if a >= 0, b >= 0, c >= 0, a != b, b != c, c != a {
                    if direction {
                        triangles.append(contentsOf: [a, b, c])
                    } else {
                        triangles.append(contentsOf: [a, c, b])
                    }
                }
                a = b
                b = c
                cursor += 1
            }
            return triangles
        default:
            return []
        }
    }

    static func simplifiedHull(points: [CGPoint]) -> [CGPoint] {
        guard !points.isEmpty else {
            return []
        }
        let hull = convexHull(points: points)
        guard hull.count > 14 else {
            return hull
        }
        let step = Double(hull.count) / 14.0
        return (0..<14).map { index in
            hull[min(hull.count - 1, Int((Double(index) * step).rounded(.down)))]
        }
    }

    static func convexHull(points: [CGPoint]) -> [CGPoint] {
        let unique = Array(Set(points.map { point in
            CGPoint(
                x: (point.x * 10000).rounded() / 10000,
                y: (point.y * 10000).rounded() / 10000
            )
        }))
        guard unique.count >= 3 else {
            return unique
        }

        let sorted = unique.sorted {
            if $0.x == $1.x {
                return $0.y < $1.y
            }
            return $0.x < $1.x
        }

        func cross(_ o: CGPoint, _ a: CGPoint, _ b: CGPoint) -> CGFloat {
            (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x)
        }

        var lower: [CGPoint] = []
        for point in sorted {
            while lower.count >= 2 && cross(lower[lower.count - 2], lower[lower.count - 1], point) <= 0 {
                lower.removeLast()
            }
            lower.append(point)
        }

        var upper: [CGPoint] = []
        for point in sorted.reversed() {
            while upper.count >= 2 && cross(upper[upper.count - 2], upper[upper.count - 1], point) <= 0 {
                upper.removeLast()
            }
            upper.append(point)
        }

        lower.removeLast()
        upper.removeLast()
        return lower + upper
    }

    static func makeActualMeshBands(
        meshName: String,
        role: NativePerformerActualMeshRole,
        usedVertexIndices: [Int],
        positions: [SIMD3<Double>],
        uvs: [CGPoint],
        minX: Double,
        maxX: Double,
        minY: Double,
        maxY: Double,
        minZ: Double,
        maxZ: Double,
        minU: Double,
        maxU: Double,
        minV: Double,
        maxV: Double
    ) -> [NativePerformerActualMeshBand] {
        guard !usedVertexIndices.isEmpty else {
            return []
        }

        struct VertexSample {
            let uv: CGPoint
            let bandCoordinate: Double
            let centerXNormalized: Double
            let centerYNormalized: Double
            let depthNormalized: Double
        }

        let uvWidth = max(0.0001, maxU - minU)
        let uvHeight = max(0.0001, maxV - minV)
        let posWidth = max(0.0001, maxX - minX)
        let posHeight = max(0.0001, maxY - minY)
        let posDepth = max(0.0001, maxZ - minZ)
        let preferredBandCount = actualMeshBandCount(for: role, vertexCount: usedVertexIndices.count)
        let overlap = max(0.12, 1.0 / Double(max(preferredBandCount, 1)) * 0.55)

        let samples = usedVertexIndices.compactMap { index -> VertexSample? in
            guard positions.indices.contains(index), uvs.indices.contains(index) else {
                return nil
            }
            let position = positions[index]
            let uv = uvs[index]
            let normalizedPositionY = 1.0 - max(0, min(1, (position.y - minY) / posHeight))
            let normalizedPositionX = max(0, min(1, (position.x - minX) / posWidth))
            let bandCoordinate = max(
                0,
                min(
                    1,
                    ((uv.y - minV) / uvHeight) * 0.62 + normalizedPositionY * 0.38
                )
            )
            let centerXNormalized = ((uv.x - minU) / uvWidth) * 0.58 + normalizedPositionX * 0.42
            let depthNormalized = (position.z - minZ) / posDepth
            return VertexSample(
                uv: uv,
                bandCoordinate: bandCoordinate,
                centerXNormalized: max(0, min(1, centerXNormalized)),
                centerYNormalized: bandCoordinate,
                depthNormalized: max(0, min(1, depthNormalized))
            )
        }

        guard samples.count >= 6 else {
            return []
        }

        let fullWidth = max(0.06, maxU - minU)
        let fullHeight = max(0.08, maxV - minV)
        var bands: [NativePerformerActualMeshBand] = []
        bands.reserveCapacity(preferredBandCount)

        for bandIndex in 0..<preferredBandCount {
            let lower = Double(bandIndex) / Double(preferredBandCount)
            let upper = Double(bandIndex + 1) / Double(preferredBandCount)
            let center = (lower + upper) * 0.5
            let bandSamples = samples.filter {
                ($0.bandCoordinate >= lower && $0.bandCoordinate <= upper)
                    || abs($0.bandCoordinate - center) <= overlap
            }
            guard bandSamples.count >= 3 else {
                continue
            }

            let bandMinU = Double(bandSamples.map(\.uv.x).min() ?? CGFloat(minU))
            let bandMaxU = Double(bandSamples.map(\.uv.x).max() ?? CGFloat(maxU))
            let bandMinV = Double(bandSamples.map(\.uv.y).min() ?? CGFloat(minV + fullHeight * lower))
            let bandMaxV = Double(bandSamples.map(\.uv.y).max() ?? CGFloat(minV + fullHeight * upper))
            let bandWidth = max(0.02, bandMaxU - bandMinU)
            let bandHeight = max(0.03, bandMaxV - bandMinV)
            let hull = simplifiedHull(points: bandSamples.map(\.uv))
            let normalizedHull = hull.map { point in
                CGPoint(
                    x: max(0, min(1, (point.x - bandMinU) / bandWidth)),
                    y: max(0, min(1, (point.y - bandMinV) / bandHeight))
                )
            }
            let fallbackHull = [
                CGPoint(x: 0, y: 0),
                CGPoint(x: 1, y: 0),
                CGPoint(x: 1, y: 1),
                CGPoint(x: 0, y: 1),
            ]
            let meanCenterX = bandSamples.reduce(0.0) { $0 + $1.centerXNormalized } / Double(max(bandSamples.count, 1))
            let meanCenterY = bandSamples.reduce(0.0) { $0 + $1.centerYNormalized } / Double(max(bandSamples.count, 1))
            let meanDepth = bandSamples.reduce(0.0) { $0 + $1.depthNormalized } / Double(max(bandSamples.count, 1))

            bands.append(
                NativePerformerActualMeshBand(
                    meshName: meshName,
                    ordinal: bandIndex,
                    uvBounds: CGRect(x: bandMinU, y: bandMinV, width: bandWidth, height: bandHeight),
                    normalizedHull: normalizedHull.count >= 3 ? normalizedHull : fallbackHull,
                    centerXNormalized: meanCenterX,
                    centerYNormalized: meanCenterY,
                    widthNormalized: bandWidth / fullWidth,
                    heightNormalized: bandHeight / fullHeight,
                    depthNormalized: meanDepth,
                    horizontalBias: meanCenterX * 2.0 - 1.0,
                    verticalProgress: meanCenterY
                )
            )
        }

        if bands.count >= 2 {
            return bands.sorted { lhs, rhs in
                if lhs.verticalProgress != rhs.verticalProgress {
                    return lhs.verticalProgress < rhs.verticalProgress
                }
                return lhs.ordinal < rhs.ordinal
            }
        }
        return []
    }

    static func actualMeshBandCount(for role: NativePerformerActualMeshRole, vertexCount: Int) -> Int {
        let denseMesh = vertexCount >= 180 ? 1 : 0
        let extraDenseMesh = vertexCount >= 260 ? 1 : 0
        switch role {
        case .body, .outer, .underlay:
            return 4 + denseMesh + extraDenseMesh
        case .skirt, .sleeve:
            return 5 + denseMesh + extraDenseMesh
        case .tie, .legs:
            return 4 + extraDenseMesh
        case .belt:
            return 3 + extraDenseMesh
        case .ornament, .effect:
            return 2 + denseMesh
        }
    }
}

private extension Data {
    func meshU16LE(at offset: Int) -> UInt16 {
        guard offset >= 0, offset + 2 <= count else {
            return 0
        }
        var value: UInt16 = 0
        _ = Swift.withUnsafeMutableBytes(of: &value) { destination in
            copyBytes(to: destination, from: offset..<(offset + 2))
        }
        return UInt16(littleEndian: value)
    }

    func meshU32LE(at offset: Int) -> UInt32 {
        guard offset >= 0, offset + 4 <= count else {
            return 0
        }
        var value: UInt32 = 0
        _ = Swift.withUnsafeMutableBytes(of: &value) { destination in
            copyBytes(to: destination, from: offset..<(offset + 4))
        }
        return UInt32(littleEndian: value)
    }

    func meshI32LE(at offset: Int) -> Int32 {
        guard offset >= 0, offset + 4 <= count else {
            return 0
        }
        var value: Int32 = 0
        _ = Swift.withUnsafeMutableBytes(of: &value) { destination in
            copyBytes(to: destination, from: offset..<(offset + 4))
        }
        return Int32(littleEndian: value)
    }

    func meshF32LE(at offset: Int) -> Float {
        Float(bitPattern: meshU32LE(at: offset))
    }

    func meshFixedCString(at offset: Int, length: Int) -> String {
        guard offset >= 0, offset + length <= count else {
            return ""
        }
        let bytes = self[offset..<(offset + length)]
        let slice = bytes.prefix { $0 != 0 }
        return String(decoding: slice, as: UTF8.self)
    }
}
