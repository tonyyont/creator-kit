import AVFoundation
import CoreImage
import CoreVideo
import Foundation
import Vision

guard CommandLine.arguments.count >= 3 else {
    fputs("Usage: segment_person <input.mp4> <output_matte.mp4>\n", stderr)
    exit(1)
}

let inputURL = URL(fileURLWithPath: CommandLine.arguments[1])
let outputURL = URL(fileURLWithPath: CommandLine.arguments[2])
try? FileManager.default.removeItem(at: outputURL)

let asset = AVURLAsset(url: inputURL)
guard let videoTrack = asset.tracks(withMediaType: .video).first else {
    fputs("No video track found\n", stderr)
    exit(1)
}

let size = videoTrack.naturalSize.applying(videoTrack.preferredTransform)
let width = Int(abs(size.width))
let height = Int(abs(size.height))
let fps = videoTrack.nominalFrameRate > 0 ? videoTrack.nominalFrameRate : 30.0

let reader = try AVAssetReader(asset: asset)
let readerSettings: [String: Any] = [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA
]
let readerOutput = AVAssetReaderTrackOutput(track: videoTrack, outputSettings: readerSettings)
readerOutput.alwaysCopiesSampleData = false
reader.add(readerOutput)

let writer = try AVAssetWriter(outputURL: outputURL, fileType: .mp4)
let writerSettings: [String: Any] = [
    AVVideoCodecKey: AVVideoCodecType.h264,
    AVVideoWidthKey: width,
    AVVideoHeightKey: height,
    AVVideoCompressionPropertiesKey: [
        AVVideoAverageBitRateKey: 4_000_000,
        AVVideoExpectedSourceFrameRateKey: fps
    ]
]
let writerInput = AVAssetWriterInput(mediaType: .video, outputSettings: writerSettings)
writerInput.expectsMediaDataInRealTime = false
let adaptor = AVAssetWriterInputPixelBufferAdaptor(
    assetWriterInput: writerInput,
    sourcePixelBufferAttributes: [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
        kCVPixelBufferWidthKey as String: width,
        kCVPixelBufferHeightKey as String: height
    ]
)
writer.add(writerInput)

reader.startReading()
writer.startWriting()
writer.startSession(atSourceTime: .zero)

let ciContext = CIContext()
let request = VNGeneratePersonSegmentationRequest()
request.qualityLevel = .balanced
request.outputPixelFormat = kCVPixelFormatType_OneComponent8

var frameCount = 0
while reader.status == .reading {
    guard let sampleBuffer = readerOutput.copyNextSampleBuffer() else { break }
    let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
    guard let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { continue }

    let handler = VNImageRequestHandler(cvPixelBuffer: pixelBuffer, orientation: .up, options: [:])
    try handler.perform([request])

    guard let maskBuffer = request.results?.first?.pixelBuffer else { continue }
    let maskCI = CIImage(cvPixelBuffer: maskBuffer)
    let sx = CGFloat(width) / maskCI.extent.width
    let sy = CGFloat(height) / maskCI.extent.height
    let scaledMask = maskCI
        .transformed(by: CGAffineTransform(scaleX: sx, y: sy))
        .cropped(to: CGRect(x: 0, y: 0, width: width, height: height))

    var outBuffer: CVPixelBuffer?
    if let pool = adaptor.pixelBufferPool {
        CVPixelBufferPoolCreatePixelBuffer(nil, pool, &outBuffer)
    }
    guard let dst = outBuffer else { continue }

    ciContext.render(scaledMask, to: dst)
    while !writerInput.isReadyForMoreMediaData {
        Thread.sleep(forTimeInterval: 0.002)
    }
    adaptor.append(dst, withPresentationTime: pts)
    frameCount += 1
}

writerInput.markAsFinished()
let sem = DispatchSemaphore(value: 0)
writer.finishWriting { sem.signal() }
sem.wait()

print("SEGMENT_OK frames=\(frameCount) size=\(width)x\(height)")
