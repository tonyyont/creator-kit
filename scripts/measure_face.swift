import AVFoundation
import Foundation
import Vision

guard CommandLine.arguments.count >= 2 else {
    fputs("Usage: measure_face <video.mp4> [timestamp_s]\n", stderr)
    exit(1)
}

let path = CommandLine.arguments[1]
let reqTs = CommandLine.arguments.count >= 3 ? Double(CommandLine.arguments[2]) : nil

let asset = AVURLAsset(url: URL(fileURLWithPath: path))
let dur = CMTimeGetSeconds(asset.duration)
let ts = reqTs ?? min(max(dur * 0.25, 0.5), max(dur - 0.5, 0.1))

let gen = AVAssetImageGenerator(asset: asset)
gen.appliesPreferredTrackTransform = true
gen.requestedTimeToleranceBefore = .zero
gen.requestedTimeToleranceAfter = .zero

guard let cg = try? gen.copyCGImage(at: CMTime(seconds: ts, preferredTimescale: 600), actualTime: nil) else {
    fputs("{\"error\":\"frame_extract_failed\"}\n", stderr)
    exit(1)
}

let w = cg.width
let h = cg.height
let req = VNDetectFaceLandmarksRequest()
try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])

guard let obs = req.results?.max(by: { $0.boundingBox.width * $0.boundingBox.height < $1.boundingBox.width * $1.boundingBox.height }) else {
    print("{\"width\":\(w),\"height\":\(h),\"found\":false,\"eye_x\":0.5,\"eye_y\":0.38,\"face_h\":0.24,\"hair_y\":0.28}")
    exit(0)
}

let bb = obs.boundingBox
let topFromTop = 1.0 - (bb.origin.y + bb.height)
let faceH = bb.height
var eyeY = topFromTop + 0.35 * faceH
var eyeX = bb.origin.x + 0.5 * bb.width

if let le = obs.landmarks?.leftEye, let re = obs.landmarks?.rightEye {
    let lx = le.normalizedPoints.map { Double($0.x) }.reduce(0, +) / Double(max(le.normalizedPoints.count, 1))
    let rx = re.normalizedPoints.map { Double($0.x) }.reduce(0, +) / Double(max(re.normalizedPoints.count, 1))
    let ly = le.normalizedPoints.map { Double($0.y) }.reduce(0, +) / Double(max(le.normalizedPoints.count, 1))
    let ry = re.normalizedPoints.map { Double($0.y) }.reduce(0, +) / Double(max(re.normalizedPoints.count, 1))
    eyeX = Double(bb.origin.x) + ((lx + rx) * 0.5) * Double(bb.width)
    eyeY = 1.0 - (Double(bb.origin.y) + ((ly + ry) * 0.5) * Double(bb.height))
}
let hairY = max(0.0, topFromTop - 0.28 * faceH)
print(String(format: "{\"width\":%d,\"height\":%d,\"found\":true,\"eye_x\":%.4f,\"eye_y\":%.4f,\"face_h\":%.4f,\"hair_y\":%.4f}",
             w, h, eyeX, eyeY, faceH, hairY))
