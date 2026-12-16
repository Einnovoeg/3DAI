// Spatial media helper for 3DAI.
//
// This command-line tool uses Apple frameworks to write and verify native
// spatial media:
//   - photo: a two-image HEIC spatial photo with an ImageIO stereo pair group,
//     camera extrinsics, intrinsics and disparity adjustment (macOS 14+).
//   - video: an MV-HEVC QuickTime movie with left/right eye layers and spatial
//     metadata written through AVAssetWriter/VideoToolbox (macOS 15+).
//   - verify-photo / verify-video: read the output back with ImageIO /
//     AVFoundation and report stereo tags, both eyes, dimensions and duration.
//
// Every command prints one JSON object to stdout. A non-zero exit code means
// the JSON contains an error message. The Python engine compiles this helper
// on first use when swiftc is available.

import Foundation
import AVFoundation
import CoreMedia
import CoreVideo
import ImageIO
import UniformTypeIdentifiers
import VideoToolbox

struct SpatialError: Error, CustomStringConvertible {
    let message: String
    var description: String { message }
    init(_ message: String) { self.message = message }
}

struct Arguments {
    var values: [String: String] = [:]
    var switches: Set<String> = []

    init(_ argv: [String]) {
        var index = 0
        while index < argv.count {
            let arg = argv[index]
            if arg.hasPrefix("--") {
                if index + 1 < argv.count, !argv[index + 1].hasPrefix("--") {
                    values[arg] = argv[index + 1]
                    index += 2
                } else {
                    switches.insert(arg)
                    index += 1
                }
            } else {
                index += 1
            }
        }
    }

    func string(_ name: String, required: Bool = true, default fallback: String = "") throws -> String {
        if let value = values["--\(name)"] { return value }
        if required { throw SpatialError("Missing required option --\(name).") }
        return fallback
    }

    func double(_ name: String, default fallback: Double) throws -> Double {
        guard let raw = values["--\(name)"] else { return fallback }
        guard let value = Double(raw), value.isFinite else {
            throw SpatialError("Option --\(name) must be a number.")
        }
        return value
    }

    func int(_ name: String, default fallback: Int) throws -> Int {
        guard let raw = values["--\(name)"] else { return fallback }
        guard let value = Int(raw) else {
            throw SpatialError("Option --\(name) must be an integer.")
        }
        return value
    }
}

struct EyeImage {
    let path: String
    let source: CGImageSource
    let index: Int
    let image: CGImage
    let width: Int
    let height: Int

    init(_ path: String) throws {
        self.path = path
        let url = URL(fileURLWithPath: path)
        guard FileManager.default.fileExists(atPath: path) else {
            throw SpatialError("Eye image not found: \(path)")
        }
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
            throw SpatialError("Could not open image: \(path)")
        }
        let index = max(0, CGImageSourceGetPrimaryImageIndex(source))
        guard let image = CGImageSourceCreateImageAtIndex(source, index, nil) else {
            throw SpatialError("Could not decode image: \(path)")
        }
        self.source = source
        self.index = index
        self.image = image
        self.width = image.width
        self.height = image.height
        if width <= 0 || height <= 0 {
            throw SpatialError("Image has no pixels: \(path)")
        }
    }
}

func fourCC(_ value: UInt32) -> String {
    let bytes: [UInt8] = [
        UInt8((value >> 24) & 0xff),
        UInt8((value >> 16) & 0xff),
        UInt8((value >> 8) & 0xff),
        UInt8(value & 0xff),
    ]
    return String(bytes: bytes, encoding: .ascii) ?? String(format: "0x%08x", value)
}

func jsonSafe(_ value: Any) -> Any {
    switch value {
    case let value as String: return value
    case let value as NSNumber: return value
    case let value as Bool: return value
    case let value as Int: return value
    case let value as Double: return value
    case let value as [Any]:
        return value.map(jsonSafe)
    case let value as [String: Any]:
        return Dictionary(uniqueKeysWithValues: value.map { ($0.key, jsonSafe($0.value)) })
    case let value as [CFString: Any]:
        return Dictionary(uniqueKeysWithValues: value.map { (String(describing: $0.key), jsonSafe($0.value)) })
    default:
        return String(describing: value)
    }
}

func printJSON(_ object: Any) {
    let safe = jsonSafe(object)
    if let data = try? JSONSerialization.data(withJSONObject: safe, options: [.sortedKeys]),
       let text = String(data: data, encoding: .utf8) {
        print(text)
    } else {
        print("{\"ok\":false,\"error\":\"Could not encode JSON output.\"}")
    }
}

func errorDictionary(_ error: Error, stage: String) -> [String: Any] {
    if let spatial = error as? SpatialError {
        return ["ok": false, "stage": stage, "error": spatial.message]
    }
    let ns = error as NSError
    return [
        "ok": false,
        "stage": stage,
        "error": ns.localizedDescription,
        "domain": ns.domain,
        "code": ns.code,
    ]
}

// MARK: - Spatial photo (ImageIO / HEIC)

func cameraIntrinsics(width: Int, height: Int, horizontalFOVDegrees: Double) throws -> [Double] {
    guard horizontalFOVDegrees > 1.0, horizontalFOVDegrees < 170.0 else {
        throw SpatialError("Horizontal field of view must be between 1 and 170 degrees.")
    }
    let radians = horizontalFOVDegrees / 180.0 * Double.pi
    let focalX = (Double(width) * 0.5) / tan(radians * 0.5)
    let focalY = focalX
    let cx = 0.5 * Double(width)
    let cy = 0.5 * Double(height)
    return [focalX, 0.0, cx, 0.0, focalY, cy, 0.0, 0.0, 1.0]
}

func spatialPhotoProperties(
    isLeft: Bool,
    disparityAdjustment: Double,
    baselineMeters: Double,
    intrinsics: [Double]
) -> [CFString: Any] {
    let encodedDisparity = Int((disparityAdjustment * 10_000.0).rounded())
    let group: [CFString: Any] = [
        kCGImagePropertyGroupIndex: 0,
        kCGImagePropertyGroupType: kCGImagePropertyGroupTypeStereoPair,
        (isLeft ? kCGImagePropertyGroupImageIsLeftImage : kCGImagePropertyGroupImageIsRightImage): true,
        kCGImagePropertyGroupImageDisparityAdjustment: encodedDisparity,
    ]
    let position = isLeft ? [0.0, 0.0, 0.0] : [baselineMeters, 0.0, 0.0]
    let extrinsics: [CFString: Any] = [
        kIIOCameraExtrinsics_Position: position,
        kIIOCameraExtrinsics_Rotation: [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
    ]
    let cameraModel: [CFString: Any] = [
        kIIOCameraModel_ModelType: kIIOCameraModelType_SimplifiedPinhole,
        kIIOCameraModel_Intrinsics: intrinsics,
    ]
    return [
        kCGImagePropertyGroups: group,
        kCGImagePropertyHEIFDictionary: [
            kIIOMetadata_CameraExtrinsicsKey: extrinsics,
            kIIOMetadata_CameraModelKey: cameraModel,
        ],
        kCGImagePropertyHasAlpha: false,
    ]
}

func writeSpatialPhoto(_ args: Arguments) throws -> [String: Any] {
    let leftPath = try args.string("left")
    let rightPath = try args.string("right")
    let outputPath = try args.string("output")
    let baselineMM = try args.double("baseline-mm", default: 4.0)
    let fovDeg = try args.double("fov-deg", default: 32.0)
    let disparity = try args.double("disparity-adjustment", default: 0.02)
    guard baselineMM > 0, baselineMM < 10_000 else {
        throw SpatialError("Baseline must be between 0 and 10000 mm.")
    }
    guard disparity >= -1.0, disparity <= 1.0 else {
        throw SpatialError("Disparity adjustment must be between -1.0 and 1.0.")
    }
    let left = try EyeImage(leftPath)
    let right = try EyeImage(rightPath)
    guard left.width == right.width, left.height == right.height else {
        throw SpatialError(
            "Left and right images must have the same size (got \(left.width)x\(left.height) and \(right.width)x\(right.height))."
        )
    }
    let outputURL = URL(fileURLWithPath: outputPath)
    try FileManager.default.createDirectory(
        at: outputURL.deletingLastPathComponent(), withIntermediateDirectories: true
    )
    try? FileManager.default.removeItem(at: outputURL)
    let intrinsics = try cameraIntrinsics(
        width: left.width, height: left.height, horizontalFOVDegrees: fovDeg
    )
    let baselineMeters = baselineMM / 1000.0
    let leftProps = spatialPhotoProperties(
        isLeft: true, disparityAdjustment: disparity,
        baselineMeters: baselineMeters, intrinsics: intrinsics
    )
    let rightProps = spatialPhotoProperties(
        isLeft: false, disparityAdjustment: disparity,
        baselineMeters: baselineMeters, intrinsics: intrinsics
    )
    guard let destination = CGImageDestinationCreateWithURL(
        outputURL as CFURL,
        UTType.heic.identifier as CFString,
        2,
        [kCGImagePropertyPrimaryImage: 0] as CFDictionary
    ) else {
        throw SpatialError("ImageIO could not create a HEIC destination. This macOS may lack a HEIC encoder.")
    }
    CGImageDestinationAddImageFromSource(
        destination, left.source, left.index, leftProps as CFDictionary
    )
    CGImageDestinationAddImageFromSource(
        destination, right.source, right.index, rightProps as CFDictionary
    )
    guard CGImageDestinationFinalize(destination) else {
        throw SpatialError("ImageIO failed to finalize the spatial HEIC photo.")
    }
    let size = (try? FileManager.default.attributesOfItem(atPath: outputPath)[.size] as? NSNumber)?.int64Value ?? 0
    guard size > 0 else {
        throw SpatialError("ImageIO wrote an empty spatial photo.")
    }
    return [
        "ok": true,
        "path": outputPath,
        "size": size,
        "width": left.width,
        "height": left.height,
        "baseline_mm": baselineMM,
        "baseline_m": baselineMeters,
        "fov_deg": fovDeg,
        "disparity_adjustment": disparity,
        "encoded_disparity_adjustment": Int((disparity * 10_000.0).rounded()),
    ]
}

// MARK: - HEIF container inspection

struct HEIFBox {
    let type: String
    let start: Int
    let payload: Int
    let end: Int
}

struct HEIFContainerInfo {
    var items: [[String: Any]] = []
    var itemIDs: [Int] = []
    var primaryItemID = 0
    var propertyCount = 0
    var stereoGroupType = ""
    var stereoGroupEntityIDs: [Int] = []
    var disparityPropertyIndex = -1
    var disparityValue = 0
    var disparityAssociatedItems: [Int] = []
    var hasDisparityUUID = false
}

func readUIntBE(_ data: Data, _ offset: Int, _ length: Int) -> UInt64 {
    var value: UInt64 = 0
    for i in 0..<length where offset + i < data.count {
        value = (value << 8) | UInt64(data[offset + i])
    }
    return value
}

func fourCharString(_ data: Data, _ offset: Int) -> String {
    guard offset + 4 <= data.count else { return "" }
    let bytes = (0..<4).map { data[offset + $0] }
    return String(bytes: bytes, encoding: .isoLatin1) ?? ""
}

func parseHEIFBoxes(_ data: Data, _ start: Int, _ end: Int) -> [HEIFBox] {
    var boxes: [HEIFBox] = []
    var position = start
    while position + 8 <= end {
        let size32 = UInt32(readUIntBE(data, position, 4))
        let type = fourCharString(data, position + 4)
        var headerLength = 8
        var size = Int(size32)
        if size32 == 1 {
            guard position + 16 <= end else { break }
            size = Int(readUIntBE(data, position + 8, 8))
            headerLength = 16
        } else if size32 == 0 {
            size = end - position
        }
        guard size >= headerLength, position + size <= end else { break }
        boxes.append(HEIFBox(type: type, start: position, payload: position + headerLength, end: position + size))
        position += size
    }
    return boxes
}

func parseHEICContainer(_ data: Data) -> HEIFContainerInfo {
    var info = HEIFContainerInfo()
    // Apple stores the spatial photo disparity adjustment (percent * 10000) in a UUID property.
    let disparityUUID: [UInt8] = [
        0xde, 0x22, 0x50, 0x85, 0x36, 0xcb, 0x43, 0x65,
        0x87, 0x43, 0x2f, 0x87, 0x05, 0xe7, 0xc7, 0x8a,
    ]
    let top = parseHEIFBoxes(data, 0, data.count)
    guard let meta = top.first(where: { $0.type == "meta" }), meta.payload + 4 <= meta.end else {
        return info
    }
    let children = parseHEIFBoxes(data, meta.payload + 4, meta.end)
    if let pitm = children.first(where: { $0.type == "pitm" }), pitm.payload + 4 <= pitm.end {
        let version = Int(data[pitm.payload])
        info.primaryItemID = Int(readUIntBE(data, pitm.payload + 4, version == 0 ? 2 : 4))
    }
    if let iinf = children.first(where: { $0.type == "iinf" }), iinf.payload + 4 <= iinf.end {
        let version = Int(data[iinf.payload])
        let countLength = version == 0 ? 2 : 4
        let infeStart = iinf.payload + 4 + countLength
        if infeStart <= iinf.end {
            for box in parseHEIFBoxes(data, infeStart, iinf.end) where box.type == "infe" {
                let ver = Int(data[box.payload])
                let idLength = ver == 3 ? 4 : 2
                let idOffset = box.payload + 4
                let id = Int(readUIntBE(data, idOffset, idLength))
                let typeOffset = idOffset + idLength + 2
                let itemType = fourCharString(data, typeOffset)
                info.itemIDs.append(id)
                info.items.append(["id": id, "type": itemType])
            }
        }
    }
    var associations: [Int: [Int]] = [:]
    if let iprp = children.first(where: { $0.type == "iprp" }) {
        let iprpChildren = parseHEIFBoxes(data, iprp.payload, iprp.end)
        if let ipco = iprpChildren.first(where: { $0.type == "ipco" }) {
            let properties = parseHEIFBoxes(data, ipco.payload, ipco.end)
            info.propertyCount = properties.count
            for (index, property) in properties.enumerated() where property.type == "uuid" {
                let payloadLength = property.end - property.payload
                guard payloadLength >= 16 else { continue }
                let uuid = (0..<16).map { data[property.payload + $0] }
                if uuid == disparityUUID {
                    info.hasDisparityUUID = true
                    info.disparityPropertyIndex = index + 1
                    if payloadLength >= 20 {
                        let raw = UInt32(readUIntBE(data, property.payload + 16, 4))
                        info.disparityValue = Int(Int32(bitPattern: raw))
                    }
                }
            }
        }
        if let ipma = iprpChildren.first(where: { $0.type == "ipma" }), ipma.payload + 8 <= ipma.end {
            let version = Int(data[ipma.payload])
            let flags = Int(readUIntBE(data, ipma.payload + 1, 3))
            var cursor = ipma.payload + 4
            let entryCount = Int(readUIntBE(data, cursor, 4))
            cursor += 4
            for _ in 0..<entryCount {
                guard cursor < ipma.end else { break }
                let itemID: Int
                if version < 1 {
                    guard cursor + 2 <= ipma.end else { break }
                    itemID = Int(readUIntBE(data, cursor, 2))
                    cursor += 2
                } else {
                    guard cursor + 4 <= ipma.end else { break }
                    itemID = Int(readUIntBE(data, cursor, 4))
                    cursor += 4
                }
                guard cursor < ipma.end else { break }
                let count = Int(data[cursor])
                cursor += 1
                var propertyIndices: [Int] = []
                for _ in 0..<count {
                    if (flags & 1) != 0 {
                        guard cursor + 2 <= ipma.end else { break }
                        let value = Int(readUIntBE(data, cursor, 2))
                        cursor += 2
                        propertyIndices.append(value & 0x7fff)
                    } else {
                        guard cursor < ipma.end else { break }
                        let value = Int(data[cursor])
                        cursor += 1
                        propertyIndices.append(value & 0x7f)
                    }
                }
                associations[itemID] = propertyIndices
            }
        }
    }
    if let grpl = children.first(where: { $0.type == "grpl" }) {
        // grpl is a plain container box: its payload starts directly with EntityToGroup boxes.
        let groups = parseHEIFBoxes(data, grpl.payload, grpl.end)
        if let stereo = groups.first(where: { $0.type == "ster" }), stereo.payload + 12 <= stereo.end {
            info.stereoGroupType = "ster"
            let version = Int(data[stereo.payload])
            let entityCount = Int(readUIntBE(data, stereo.payload + 8, 4))
            let idLength = version == 0 ? 4 : 2
            var entityCursor = stereo.payload + 12
            for _ in 0..<entityCount {
                guard entityCursor + idLength <= stereo.end else { break }
                info.stereoGroupEntityIDs.append(Int(readUIntBE(data, entityCursor, idLength)))
                entityCursor += idLength
            }
        }
    }
    if info.disparityPropertyIndex > 0 {
        for entityID in info.stereoGroupEntityIDs {
            if associations[entityID]?.contains(info.disparityPropertyIndex) == true {
                info.disparityAssociatedItems.append(entityID)
            }
        }
    }
    return info
}

func verifySpatialPhoto(path: String) throws -> [String: Any] {
    guard FileManager.default.fileExists(atPath: path) else {
        throw SpatialError("Spatial photo not found: \(path)")
    }
    let url = URL(fileURLWithPath: path)
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
        throw SpatialError("ImageIO could not open the spatial photo.")
    }
    let count = CGImageSourceGetCount(source)
    let primary = CGImageSourceGetPrimaryImageIndex(source)
    let type = (CGImageSourceGetType(source) as String?) ?? ""
    let fileData = (try? Data(contentsOf: url)) ?? Data()
    let container = parseHEICContainer(fileData)
    var images: [[String: Any]] = []
    var leftIndex = -1
    var rightIndex = -1
    var decodedWidth = 0
    var decodedHeight = 0
    var baselineMeters = 0.0
    var fovDegrees = 0.0
    var cameraModel = ""
    var intrinsics: [Double] = []
    var decodedBoth = true
    var positions: [(index: Int, x: Double)] = []
    for index in 0..<count {
        guard let image = CGImageSourceCreateImageAtIndex(source, index, nil) else {
            decodedBoth = false
            continue
        }
        if decodedWidth == 0 { decodedWidth = image.width; decodedHeight = image.height }
        let props = (CGImageSourceCopyPropertiesAtIndex(source, index, nil) as? [CFString: Any]) ?? [:]
        let heif = (props[kCGImagePropertyHEIFDictionary] as? [CFString: Any]) ?? [:]
        let extrinsics = (heif[kIIOMetadata_CameraExtrinsicsKey] as? [CFString: Any]) ?? [:]
        let position = (extrinsics[kIIOCameraExtrinsics_Position] as? [NSNumber])?.map { $0.doubleValue } ?? []
        let rotation = (extrinsics[kIIOCameraExtrinsics_Rotation] as? [NSNumber])?.map { $0.doubleValue } ?? []
        let model = (heif[kIIOMetadata_CameraModelKey] as? [CFString: Any]) ?? [:]
        let modelType = (model[kIIOCameraModel_ModelType] as? String) ?? ""
        let matrix = (model[kIIOCameraModel_Intrinsics] as? [NSNumber])?.map { $0.doubleValue } ?? []
        if !modelType.isEmpty { cameraModel = modelType }
        if !matrix.isEmpty { intrinsics = matrix }
        if let x = position.first { positions.append((index, x)) }
        if matrix.count >= 3 && matrix[0] > 0 {
            let radians = 2.0 * atan(Double(image.width) * 0.5 / matrix[0])
            fovDegrees = radians * 180.0 / Double.pi
        }
        images.append([
            "index": index,
            "width": image.width,
            "height": image.height,
            "camera_model": modelType,
            "extrinsics_position": position,
            "extrinsics_rotation": rotation,
            "intrinsics": matrix,
            "has_heif_dictionary": !heif.isEmpty,
        ])
    }
    if positions.count == 2 {
        let sorted = positions.sorted { $0.x < $1.x }
        leftIndex = sorted[0].index
        rightIndex = sorted[1].index
        baselineMeters = sorted[1].x - sorted[0].x
    }
    let itemIDsInGroup = Set(container.stereoGroupEntityIDs)
    let itemIDsInFile = Set(container.itemIDs)
    let groupMatchesItems = !container.stereoGroupEntityIDs.isEmpty
        && itemIDsInGroup.count == 2
        && itemIDsInGroup == itemIDsInFile
    let disparityOnBothEyes = container.disparityPropertyIndex > 0
        && Set(container.disparityAssociatedItems).isSuperset(of: itemIDsInGroup)
        && container.disparityAssociatedItems.count >= 2
    let stereoPair = count == 2
        && decodedBoth
        && leftIndex >= 0
        && rightIndex >= 0
        && leftIndex != rightIndex
        && container.stereoGroupType == "ster"
        && groupMatchesItems
        && disparityOnBothEyes
        && cameraModel == (kIIOCameraModelType_SimplifiedPinhole as String)
        && baselineMeters > 0
        && fovDegrees > 0
    let containerReport: [String: Any] = [
        "items": container.items,
        "primary_item_id": container.primaryItemID,
        "property_count": container.propertyCount,
        "stereo_group_type": container.stereoGroupType,
        "stereo_group_entity_ids": container.stereoGroupEntityIDs,
        "stereo_group_matches_items": groupMatchesItems,
        "disparity_property_index": container.disparityPropertyIndex,
        "disparity_property_value": container.disparityValue,
        "disparity_associated_items": container.disparityAssociatedItems,
        "disparity_on_both_eyes": disparityOnBothEyes,
        "has_disparity_uuid": container.hasDisparityUUID,
    ]
    return [
        "ok": true,
        "path": path,
        "type": type,
        "count": count,
        "primary_index": primary,
        "left_index": leftIndex,
        "right_index": rightIndex,
        "width": decodedWidth,
        "height": decodedHeight,
        "stereo_pair": stereoPair,
        "decoded_both": decodedBoth,
        "group_type": container.stereoGroupType,
        "group_count": container.stereoGroupEntityIDs.isEmpty ? 0 : 1,
        "group_source": "heif_grpl_box",
        "camera_model": cameraModel,
        "baseline_m": baselineMeters,
        "baseline_mm": baselineMeters * 1000.0,
        "fov_deg": fovDegrees,
        "disparity_adjustment_encoded": container.disparityValue,
        "disparity_adjustment": Double(container.disparityValue) / 10_000.0,
        "intrinsics": intrinsics,
        "container": containerReport,
        "images": images,
    ]
}

// MARK: - Spatial video (AVFoundation / MV-HEVC)

func fillPixelBuffer(_ pixelBuffer: CVPixelBuffer, image: CGImage, width: Int, height: Int) throws {
    CVPixelBufferLockBaseAddress(pixelBuffer, [])
    defer { CVPixelBufferUnlockBaseAddress(pixelBuffer, []) }
    guard let base = CVPixelBufferGetBaseAddress(pixelBuffer) else {
        throw SpatialError("Could not access the pixel buffer memory.")
    }
    let bytesPerRow = CVPixelBufferGetBytesPerRow(pixelBuffer)
    let bitmapInfo = CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.noneSkipFirst.rawValue
    guard let context = CGContext(
        data: base,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: bytesPerRow,
        space: CGColorSpaceCreateDeviceRGB(),
        bitmapInfo: bitmapInfo
    ) else {
        throw SpatialError("Could not create a bitmap context for the eye image.")
    }
    context.interpolationQuality = .high
    // CVPixelBuffer rows are top-down; draw without an extra flip so eye images stay upright.
    context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
}

func writeSpatialVideo(_ args: Arguments) throws -> [String: Any] {
    if #available(macOS 15.0, *) {
        // Supported below.
    } else {
        throw SpatialError(
            "Spatial video needs macOS 15 or newer because rectilinear MV-HEVC spatial metadata is not available on this OS."
        )
    }
    let leftPath = try args.string("left")
    let rightPath = try args.string("right")
    let outputPath = try args.string("output")
    let duration = try args.double("duration", default: 2.0)
    let fps = try args.int("fps", default: 30)
    let baselineMM = try args.double("baseline-mm", default: 4.0)
    let fovDeg = try args.double("fov-deg", default: 32.0)
    let disparity = try args.double("disparity-adjustment", default: 0.02)
    guard duration >= 0.2, duration <= 60.0 else {
        throw SpatialError("Video duration must be between 0.2 and 60 seconds.")
    }
    guard fps >= 1, fps <= 120 else {
        throw SpatialError("Frame rate must be between 1 and 120 fps.")
    }
    guard baselineMM > 0, baselineMM < 10_000 else {
        throw SpatialError("Baseline must be between 0 and 10000 mm.")
    }
    guard disparity >= -1.0, disparity <= 1.0 else {
        throw SpatialError("Disparity adjustment must be between -1.0 and 1.0.")
    }
    guard fovDeg > 1.0, fovDeg < 170.0 else {
        throw SpatialError("Horizontal field of view must be between 1 and 170 degrees.")
    }
    let left = try EyeImage(leftPath)
    let right = try EyeImage(rightPath)
    guard left.width == right.width, left.height == right.height else {
        throw SpatialError(
            "Left and right images must have the same size (got \(left.width)x\(left.height) and \(right.width)x\(right.height))."
        )
    }
    guard left.width % 2 == 0, left.height % 2 == 0 else {
        throw SpatialError("MV-HEVC eye frames must have even width and height.")
    }
    guard left.width <= 4096, left.height <= 4096 else {
        throw SpatialError("MV-HEVC eye frames are limited to 4096 pixels on each side.")
    }
    let outputURL = URL(fileURLWithPath: outputPath)
    try FileManager.default.createDirectory(
        at: outputURL.deletingLastPathComponent(), withIntermediateDirectories: true
    )
    try? FileManager.default.removeItem(at: outputURL)

    let baselineUM = UInt32(min(max((baselineMM * 1000.0).rounded(), 1), Double(UInt32.max)))
    let fovMillidegrees = UInt32(min(max((fovDeg * 1000.0).rounded(), 1), Double(UInt32.max)))
    let encodedDisparity = Int32(min(max((disparity * 10_000.0).rounded(), -10_000), 10_000))
    var compression: [String: Any] = [
        kVTCompressionPropertyKey_MVHEVCVideoLayerIDs as String: [0, 1],
        kVTCompressionPropertyKey_MVHEVCViewIDs as String: [0, 1],
        kVTCompressionPropertyKey_MVHEVCLeftAndRightViewIDs as String: [0, 1],
        kVTCompressionPropertyKey_HasLeftStereoEyeView as String: true,
        kVTCompressionPropertyKey_HasRightStereoEyeView as String: true,
        kVTCompressionPropertyKey_StereoCameraBaseline as String: NSNumber(value: baselineUM),
        kVTCompressionPropertyKey_HorizontalFieldOfView as String: NSNumber(value: fovMillidegrees),
        kVTCompressionPropertyKey_HorizontalDisparityAdjustment as String: NSNumber(value: encodedDisparity),
    ]
    if #available(macOS 15.0, *) {
        compression[kVTCompressionPropertyKey_ProjectionKind as String] =
            kCMFormatDescriptionProjectionKind_Rectilinear
    }
    let settings: [String: Any] = [
        AVVideoCodecKey: AVVideoCodecType.hevc,
        AVVideoWidthKey: left.width,
        AVVideoHeightKey: left.height,
        AVVideoCompressionPropertiesKey: compression,
    ]
    let writer: AVAssetWriter
    do {
        writer = try AVAssetWriter(outputURL: outputURL, fileType: .mov)
    } catch {
        throw SpatialError("Could not create the QuickTime writer: \(error.localizedDescription)")
    }
    guard writer.canApply(outputSettings: settings, forMediaType: .video) else {
        throw SpatialError(
            "AVAssetWriter rejected the MV-HEVC spatial settings on this Mac (macOS \(ProcessInfo.processInfo.operatingSystemVersionString))."
        )
    }
    let input = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
    input.expectsMediaDataInRealTime = false
    let pixelAttributes: [String: Any] = [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32ARGB,
        kCVPixelBufferWidthKey as String: left.width,
        kCVPixelBufferHeightKey as String: left.height,
        kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any](),
    ]
    let adaptor = AVAssetWriterInputTaggedPixelBufferGroupAdaptor(
        assetWriterInput: input, sourcePixelBufferAttributes: pixelAttributes
    )
    guard writer.canAdd(input) else {
        throw SpatialError("AVAssetWriter could not add the MV-HEVC video input.")
    }
    writer.add(input)
    guard writer.startWriting() else {
        let detail = writer.error?.localizedDescription ?? "unknown writer error"
        throw SpatialError("Could not start the MV-HEVC writer: \(detail)")
    }
    writer.startSession(atSourceTime: .zero)
    guard let pool = adaptor.pixelBufferPool else {
        writer.cancelWriting()
        throw SpatialError("VideoToolbox did not provide a pixel buffer pool for MV-HEVC.")
    }
    let frameCount = max(1, Int((duration * Double(fps)).rounded()))
    do {
        for frame in 0..<frameCount {
            while !input.isReadyForMoreMediaData {
                if writer.status == .failed || writer.status == .cancelled {
                    let detail = writer.error?.localizedDescription ?? "writer stopped"
                    throw SpatialError("MV-HEVC encoding stopped before frame \(frame): \(detail)")
                }
                Thread.sleep(forTimeInterval: 0.004)
            }
            var leftBuffer: CVPixelBuffer?
            var rightBuffer: CVPixelBuffer?
            let leftStatus = CVPixelBufferPoolCreatePixelBuffer(kCFAllocatorDefault, pool, &leftBuffer)
            let rightStatus = CVPixelBufferPoolCreatePixelBuffer(kCFAllocatorDefault, pool, &rightBuffer)
            guard leftStatus == kCVReturnSuccess, rightStatus == kCVReturnSuccess,
                  let leftBuffer, let rightBuffer else {
                throw SpatialError("Could not allocate MV-HEVC eye pixel buffers.")
            }
            try fillPixelBuffer(leftBuffer, image: left.image, width: left.width, height: left.height)
            try fillPixelBuffer(rightBuffer, image: right.image, width: right.width, height: left.height)
            let tagged: [CMTaggedBuffer] = [
                CMTaggedBuffer(
                    tags: [.videoLayerID(0), .stereoView(.leftEye)],
                    buffer: .pixelBuffer(leftBuffer)
                ),
                CMTaggedBuffer(
                    tags: [.videoLayerID(1), .stereoView(.rightEye)],
                    buffer: .pixelBuffer(rightBuffer)
                ),
            ]
            let pts = CMTime(value: Int64(frame), timescale: Int32(fps))
            guard adaptor.appendTaggedBuffers(tagged, withPresentationTime: pts) else {
                let detail = writer.error?.localizedDescription ?? "append failed"
                throw SpatialError("MV-HEVC encoder rejected frame \(frame): \(detail)")
            }
        }
        input.markAsFinished()
        writer.endSession(atSourceTime: CMTime(value: Int64(frameCount), timescale: Int32(fps)))
        let semaphore = DispatchSemaphore(value: 0)
        writer.finishWriting { semaphore.signal() }
        while semaphore.wait(timeout: .now() + 0.05) == .timedOut {
            // Wait for AVAssetWriter to finish muxing; the timeout keeps the run loop alive.
        }
    } catch {
        input.markAsFinished()
        writer.cancelWriting()
        throw error
    }
    if writer.status != .completed {
        let detail = writer.error?.localizedDescription ?? "unknown writer error"
        throw SpatialError("MV-HEVC writing did not complete: \(detail)")
    }
    let size = (try? FileManager.default.attributesOfItem(atPath: outputPath)[.size] as? NSNumber)?.int64Value ?? 0
    guard size > 0 else {
        throw SpatialError("AVAssetWriter wrote an empty spatial video.")
    }
    return [
        "ok": true,
        "path": outputPath,
        "size": size,
        "width": left.width,
        "height": left.height,
        "frames": frameCount,
        "fps": fps,
        "duration_seconds": Double(frameCount) / Double(fps),
        "requested_duration_seconds": duration,
        "baseline_mm": baselineMM,
        "baseline_um": baselineUM,
        "fov_deg": fovDeg,
        "horizontal_fov_millidegrees": fovMillidegrees,
        "disparity_adjustment": disparity,
        "encoded_disparity_adjustment": encodedDisparity,
    ]
}

func verifySpatialVideo(path: String) async throws -> [String: Any] {
    guard FileManager.default.fileExists(atPath: path) else {
        throw SpatialError("Spatial video not found: \(path)")
    }
    let url = URL(fileURLWithPath: path)
    let asset = AVURLAsset(url: url)
    let videoTracks = try await asset.loadTracks(withMediaType: .video)
    guard !videoTracks.isEmpty else {
        throw SpatialError("The movie has no video track.")
    }
    let duration = try await asset.load(.duration)
    let playable = try await asset.load(.isPlayable)
    var trackReports: [[String: Any]] = []
    var mainReport: [String: Any] = [:]
    var thumbnailInfo: [String: Any] = [:]
    for track in videoTracks {
        let naturalSize = try await track.load(.naturalSize)
        let nominalFPS = try await track.load(.nominalFrameRate)
        let timeRange = try await track.load(.timeRange)
        let descriptions = try await track.load(.formatDescriptions)
        var formatReports: [[String: Any]] = []
        for description in descriptions {
            let subtype = CMFormatDescriptionGetMediaSubType(description)
            let dimensions = CMVideoFormatDescriptionGetDimensions(description)
            let rawExtensions = (CMFormatDescriptionGetExtensions(description) as? [String: Any]) ?? [:]
            var extensions: [String: Any] = [:]
            for (key, value) in rawExtensions {
                extensions[key] = jsonSafe(value)
            }
            let hasLeft = (rawExtensions[kCMFormatDescriptionExtension_HasLeftStereoEyeView as String] as? Bool) ?? false
            let hasRight = (rawExtensions[kCMFormatDescriptionExtension_HasRightStereoEyeView as String] as? Bool) ?? false
            let baseline = (rawExtensions[kCMFormatDescriptionExtension_StereoCameraBaseline as String] as? NSNumber)?.uint32Value ?? 0
            let disparity = (rawExtensions[kCMFormatDescriptionExtension_HorizontalDisparityAdjustment as String] as? NSNumber)?.int32Value ?? 0
            let fov = (rawExtensions[kCMFormatDescriptionExtension_HorizontalFieldOfView as String] as? NSNumber)?.uint32Value ?? 0
            let projection = (rawExtensions[kCMFormatDescriptionExtension_ProjectionKind as String] as? String) ?? ""
            let codec = fourCC(subtype)
            let isHEVC = codec == "hvc1" || codec == "hev1"
            let hasStereoEyes = hasLeft && hasRight
            let report: [String: Any] = [
                "codec": codec,
                "is_hevc": isHEVC,
                "width": Int(dimensions.width),
                "height": Int(dimensions.height),
                "has_left_stereo_eye": hasLeft,
                "has_right_stereo_eye": hasRight,
                "has_stereo_eyes": hasStereoEyes,
                "baseline_um": baseline,
                "baseline_mm": Double(baseline) / 1000.0,
                "horizontal_fov_millidegrees": fov,
                "fov_deg": Double(fov) / 1000.0,
                "disparity_adjustment_encoded": disparity,
                "disparity_adjustment": Double(disparity) / 10_000.0,
                "projection_kind": projection,
                "extension_keys": extensions.keys.sorted(),
                "extensions": extensions,
            ]
            formatReports.append(report)
        }
        let trackReport: [String: Any] = [
            "natural_width": Int(naturalSize.width),
            "natural_height": Int(naturalSize.height),
            "nominal_fps": Double(nominalFPS),
            "time_range_start_seconds": CMTimeGetSeconds(timeRange.start),
            "time_range_duration_seconds": CMTimeGetSeconds(timeRange.duration),
            "format_descriptions": formatReports,
        ]
        trackReports.append(trackReport)
        if mainReport.isEmpty, let first = formatReports.first {
            mainReport = first
        }
    }
    // Decode a frame with AVAssetImageGenerator to prove the movie opens and decodes.
    let generator = AVAssetImageGenerator(asset: asset)
    generator.appliesPreferredTrackTransform = true
    generator.requestedTimeToleranceBefore = CMTime(seconds: 0.05, preferredTimescale: 600)
    generator.requestedTimeToleranceAfter = CMTime(seconds: 0.05, preferredTimescale: 600)
    let sampleTime = CMTimeMultiplyByFloat64(
        duration, multiplier: duration.seconds > 0.2 ? 0.5 : 0.0
    )
    do {
        let result = try await generator.image(at: sampleTime)
        thumbnailInfo = [
            "decoded": true,
            "decoded_width": result.image.width,
            "decoded_height": result.image.height,
            "decoded_at_seconds": result.actualTime.seconds,
        ]
    } catch {
        thumbnailInfo = [
            "decoded": false,
            "decode_error": error.localizedDescription,
        ]
    }
    // Try counting decoded samples with AVAssetReader as an extra playback check.
    var readerFrames = -1
    var readerError = ""
    if let track = videoTracks.first {
        do {
            let reader = try AVAssetReader(asset: asset)
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: nil)
            if reader.canAdd(output) {
                reader.add(output)
                if reader.startReading() {
                    var count = 0
                    while let sample = output.copyNextSampleBuffer() {
                        let ptsSeconds = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sample))
                        let durationSeconds = CMTimeGetSeconds(CMSampleBufferGetDuration(sample))
                        if ptsSeconds.isFinite && durationSeconds.isFinite && durationSeconds > 0 {
                            count += 1
                        }
                    }
                    if reader.status == .completed { readerFrames = count } else { readerError = reader.error?.localizedDescription ?? "reader status \(reader.status.rawValue)" }
                } else {
                    readerError = reader.error?.localizedDescription ?? "reader did not start"
                }
            }
        } catch {
            readerError = error.localizedDescription
        }
    }
    let hasLeft = (mainReport["has_left_stereo_eye"] as? Bool) ?? false
    let hasRight = (mainReport["has_right_stereo_eye"] as? Bool) ?? false
    let isHEVC = (mainReport["is_hevc"] as? Bool) ?? false
    let decoded = (thumbnailInfo["decoded"] as? Bool) ?? false
    let mvhevcStereo = isHEVC && hasLeft && hasRight
    return [
        "ok": true,
        "path": path,
        "playable": playable,
        "duration_seconds": CMTimeGetSeconds(duration),
        "video_tracks": trackReports.count,
        "tracks": trackReports,
        "codec": mainReport["codec"] ?? "",
        "is_hevc": isHEVC,
        "mvhevc_stereo": mvhevcStereo,
        "has_left_stereo_eye": hasLeft,
        "has_right_stereo_eye": hasRight,
        "width": mainReport["width"] ?? 0,
        "height": mainReport["height"] ?? 0,
        "nominal_fps": trackReports.first?["nominal_fps"] ?? 0,
        "baseline_um": mainReport["baseline_um"] ?? 0,
        "baseline_mm": mainReport["baseline_mm"] ?? 0,
        "horizontal_fov_millidegrees": mainReport["horizontal_fov_millidegrees"] ?? 0,
        "fov_deg": mainReport["fov_deg"] ?? 0,
        "disparity_adjustment_encoded": mainReport["disparity_adjustment_encoded"] ?? 0,
        "disparity_adjustment": mainReport["disparity_adjustment"] ?? 0,
        "projection_kind": mainReport["projection_kind"] ?? "",
        "format": mainReport,
        "decode": thumbnailInfo,
        "reader_frames": readerFrames,
        "reader_error": readerError,
    ]
}

// MARK: - Entry point

@main
struct SpatialExportCLI {
    static func main() async {
        let argv = Array(CommandLine.arguments.dropFirst())
        guard let command = argv.first else {
            printJSON(["ok": false, "stage": "args", "error": "Usage: spatial_export photo|video|verify-photo|verify-video|capabilities [options]"])
            exit(2)
        }
        let args = Arguments(Array(argv.dropFirst()))
        do {
            let result: [String: Any]
            switch command {
            case "photo":
                result = try writeSpatialPhoto(args)
            case "verify-photo":
                result = try verifySpatialPhoto(path: try args.string("path"))
            case "video":
                result = try writeSpatialVideo(args)
            case "verify-video":
                result = try await verifySpatialVideo(path: try args.string("path"))
            case "capabilities":
                let os = ProcessInfo.processInfo.operatingSystemVersion
                result = [
                    "ok": true,
                    "platform": ProcessInfo.processInfo.operatingSystemVersionString,
                    "macos_major": os.majorVersion,
                    "macos_minor": os.minorVersion,
                    "architecture": ProcessInfo.processInfo.machineHardwareName,
                    "avfoundation_tagged_adaptor": true,
                    "hevc_hardware_decode": VTIsHardwareDecodeSupported(kCMVideoCodecType_HEVC),
                    "spatial_video_min_macos": 15,
                    "spatial_photo_min_macos": 14,
                    "imageio_heic_type": UTType.heic.identifier,
                ]
            default:
                throw SpatialError("Unknown command: \(command)")
            }
            printJSON(result)
        } catch {
            printJSON(errorDictionary(error, stage: command))
            exit(1)
        }
    }
}

extension ProcessInfo {
    var machineHardwareName: String {
        var systemInfo = utsname()
        uname(&systemInfo)
        let mirror = Mirror(reflecting: systemInfo.machine)
        var value = ""
        for child in mirror.children {
            if let part = child.value as? Int8, part != 0 {
                value.append(Character(UnicodeScalar(UInt8(part))))
            }
        }
        return value.isEmpty ? "unknown" : value
    }
}
