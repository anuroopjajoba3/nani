// Speaks a sentence with one of this Mac's own voices, and says when each word really starts. It costs nothing, and
// nobody's voice is recorded. probe.py builds and runs it.
//     voice <language> <out.wav> <text>     prints {"voice": "Geeta", "words": [{"text": "మా", "start": 0.0}, …]}
import AVFoundation

let (language, out, text) = (CommandLine.arguments[1], CommandLine.arguments[2], CommandLine.arguments[3])
guard let voice = AVSpeechSynthesisVoice.speechVoices().first(where: { $0.language == language }) else {
    fatalError("This Mac has no voice for \(language).")
}
let utterance = AVSpeechUtterance(string: text)
utterance.voice = voice
let synthesizer = AVSpeechSynthesizer()
var file: AVAudioFile?
var bytesPerSecond = 1.0
var marks: [(String, Int)] = []
var finished = false

synthesizer.write(utterance, toBufferCallback: { buffer in
    guard let sound = buffer as? AVAudioPCMBuffer, sound.frameLength > 0 else { finished = true; return }
    if file == nil {
        bytesPerSecond = sound.format.sampleRate * Double(sound.format.streamDescription.pointee.mBytesPerFrame)
        file = try! AVAudioFile(forWriting: URL(fileURLWithPath: out), settings: [
            AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: sound.format.sampleRate, AVNumberOfChannelsKey: 1,
            AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false,
        ], commonFormat: sound.format.commonFormat, interleaved: sound.format.isInterleaved)
    }
    try! file!.write(from: sound)
}, toMarkerCallback: { markers in
    for m in markers where m.mark == .word {
        marks.append(((text as NSString).substring(with: m.textRange), Int(m.byteSampleOffset)))
    }
})
let limit = Date().addingTimeInterval(20)
while !finished && Date() < limit { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
file = nil  // closes it
let words = marks.map { ["text": $0.0, "start": (Double($0.1) / bytesPerSecond * 1000).rounded() / 1000] }
print(String(data: try! JSONSerialization.data(withJSONObject: ["voice": voice.name, "words": words]), encoding: .utf8)!)
