import Foundation
import Vision
let data = FileHandle.standardInput.readDataToEndOfFile()
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
try VNImageRequestHandler(data: data).perform([request])
for token in request.results ?? [] {
    if let candidate = token.topCandidates(1).first {
        let b = token.boundingBox
        print(b.minX,1-b.midY,b.maxX,b.height,candidate.string)
    }
}
