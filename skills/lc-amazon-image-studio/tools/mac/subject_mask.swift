// lc-subject-mask: macOS 14+ Vision foreground mask for the lc-amazon-image-studio layout drafts.
// Usage: lc-subject-mask <in.jpg> <out-mask.png> [<in> <out> ...]
// Writes an 8-bit grey mask the size of each input (white = product). One line per pair:
//   OK <out> instances=<n>   |   NONE <out>   |   ERR <out> <message>
import CoreImage
import Foundation
import Vision

let args = CommandLine.arguments
guard args.count >= 3, (args.count - 1) % 2 == 0 else {
    FileHandle.standardError.write("usage: lc-subject-mask <in> <out-mask.png> [...]\n".data(using: .utf8)!)
    exit(2)
}
let context = CIContext(options: [.workingColorSpace: NSNull()])
var index = 1
while index + 1 < args.count {
    let source = URL(fileURLWithPath: args[index]), target = URL(fileURLWithPath: args[index + 1])
    index += 2
    autoreleasepool {
        let handler = VNImageRequestHandler(url: source, options: [:])
        let request = VNGenerateForegroundInstanceMaskRequest()
        do {
            try handler.perform([request])
            guard let result = request.results?.first, !result.allInstances.isEmpty else {
                print("NONE \(target.path)")
                return
            }
            let buffer = try result.generateScaledMaskForImage(forInstances: result.allInstances, from: handler)
            let image = CIImage(cvPixelBuffer: buffer, options: [.colorSpace: NSNull()])
            try context.writePNGRepresentation(of: image, to: target, format: .L8,
                                               colorSpace: CGColorSpace(name: CGColorSpace.linearGray)!)
            print("OK \(target.path) instances=\(result.allInstances.count)")
        } catch {
            print("ERR \(target.path) \(error.localizedDescription.replacingOccurrences(of: "\n", with: " "))")
        }
    }
}
