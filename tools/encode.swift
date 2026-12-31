// swift tools/encode.swift <folder of demo.py> <out.mp4>   H.264 at 30 pictures per second, with music.wav if it is there. Uses what macOS has.
import AVFoundation
import AppKit

let folder = URL(fileURLWithPath: CommandLine.arguments[1]), out = URL(fileURLWithPath: CommandLine.arguments[2])
let times = try JSONDecoder().decode([Double].self, from: Data(contentsOf: folder.appendingPathComponent("times.json")))
// macOS leaves temporary files beside what it writes, so only the finished video goes to its place.
var done = folder.appendingPathComponent("silent.mp4")
for name in ["silent.mp4", "whole.mp4"] { try? FileManager.default.removeItem(at: folder.appendingPathComponent(name)) }
func frame(_ i: Int) -> CGImage {
    let source = CGImageSourceCreateWithURL(folder.appendingPathComponent(String(format: "frames/%05d.jpg", i)) as CFURL, nil)!
    return CGImageSourceCreateImageAtIndex(source, 0, nil)!
}
let width = 1920, height = 1080, rate = 30.0
let writer = try AVAssetWriter(outputURL: done, fileType: .mp4)
writer.shouldOptimizeForNetworkUse = true
let input = AVAssetWriterInput(mediaType: .video, outputSettings: [
    AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: width, AVVideoHeightKey: height,
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 1_500_000, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel, AVVideoMaxKeyFrameIntervalKey: 90]])
let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: width, kCVPixelBufferHeightKey as String: height])
writer.add(input)
writer.startWriting()
writer.startSession(atSourceTime: .zero)
var at = -1, buffer: CVPixelBuffer!
for n in 0..<Int(times.last! * rate) {
    var i = max(at, 0)
    while i + 1 < times.count - 1 && times[i + 1] <= Double(n) / rate { i += 1 }
    if i != at {
        at = i
        CVPixelBufferPoolCreatePixelBuffer(nil, adaptor.pixelBufferPool!, &buffer)
        CVPixelBufferLockBaseAddress(buffer, [])
        let context = CGContext(data: CVPixelBufferGetBaseAddress(buffer), width: width, height: height, bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(buffer),
                                space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
        context.interpolationQuality = .high
        context.draw(frame(i), in: CGRect(x: 0, y: 0, width: width, height: height))
        CVPixelBufferUnlockBaseAddress(buffer, [])
    }
    while !input.isReadyForMoreMediaData { usleep(1000) }
    adaptor.append(buffer, withPresentationTime: CMTime(value: Int64(n), timescale: Int32(rate)))
}
input.markAsFinished()
await writer.finishWriting()
guard writer.status == .completed else { fatalError("\(writer.error!)") }

let music = folder.appendingPathComponent("music.wav")
if FileManager.default.fileExists(atPath: music.path) {
    let sound = folder.appendingPathComponent("music.m4a")
    let convert = try Process.run(URL(fileURLWithPath: "/usr/bin/afconvert"), arguments: ["-f", "m4af", "-d", "aac", "-b", "160000", music.path, sound.path])
    convert.waitUntilExit()
    let both = AVMutableComposition()
    for (url, kind) in [(done, AVMediaType.video), (sound, .audio)] {
        let asset = AVURLAsset(url: url), track = try await asset.loadTracks(withMediaType: kind)[0]
        try both.addMutableTrack(withMediaType: kind, preferredTrackID: kCMPersistentTrackID_Invalid)!
            .insertTimeRange(try await track.load(.timeRange), of: track, at: .zero)
    }
    let export = AVAssetExportSession(asset: both, presetName: AVAssetExportPresetPassthrough)!
    export.shouldOptimizeForNetworkUse = true
    let whole = folder.appendingPathComponent("whole.mp4")
    try await export.export(to: whole, as: .mp4)
    done = whole
}
try? FileManager.default.removeItem(at: out)
try FileManager.default.copyItem(at: done, to: out)
print("wrote \(out.path)")
