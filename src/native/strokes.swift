// Collect short, individually stroked axis-aligned rules in crop-box points.
// Ignore complex paths and forms. Raster analysis still sees the original ink.
import Foundation
import CoreGraphics

final class Paths {
    var matrix = CGAffineTransform.identity
    var stack: [CGAffineTransform] = []
    var points: [CGPoint] = []
    var complex = false
    var lines: [[CGFloat]] = []
    let box: CGRect

    init(_ rect: CGRect) { box = rect }
    func reset() {
        points.removeAll(keepingCapacity: true)
        complex = false
    }
    func point(_ scanner: CGPDFScannerRef) {
        var x: CGFloat = 0, y: CGFloat = 0
        guard points.count < 2, CGPDFScannerPopNumber(scanner, &y),
              CGPDFScannerPopNumber(scanner, &x) else { complex = true; return }
        points.append(CGPoint(x:x, y:y).applying(matrix))
    }
    func stroke() {
        defer { reset() }
        guard !complex, points.count == 2 else { return }
        let a = points[0], b = points[1]
        let w = abs(a.x-b.x), h = abs(a.y-b.y)
        guard min(w,h) < 0.03, max(w,h) >= 1, max(w,h) <= 36,
              box.contains(a), box.contains(b) else { return }
        lines.append([min(a.x,b.x)-box.minX, box.maxY-max(a.y,b.y),
                      max(a.x,b.x)-box.minX, box.maxY-min(a.y,b.y)])
    }
}

func state(_ ptr: UnsafeMutableRawPointer?) -> Paths {
    Unmanaged<Paths>.fromOpaque(ptr!).takeUnretainedValue()
}
let table = CGPDFOperatorTableCreate()!
CGPDFOperatorTableSetCallback(table, "q") { _, p in
    let s = state(p)
    s.stack.append(s.matrix)
}
CGPDFOperatorTableSetCallback(table, "Q") { _, p in
    let s = state(p)
    s.matrix = s.stack.popLast() ?? .identity
}
CGPDFOperatorTableSetCallback(table, "cm") { scanner, p in
    var v = [CGFloat](repeating: 0, count: 6)
    for i in (0..<6).reversed() {
        guard CGPDFScannerPopNumber(scanner, &v[i]) else { return }
    }
    let s = state(p)
    s.matrix = CGAffineTransform(a:v[0], b:v[1], c:v[2], d:v[3], tx:v[4], ty:v[5]).concatenating(s.matrix)
}
CGPDFOperatorTableSetCallback(table, "m") { scanner, p in
    let s = state(p)
    if !s.points.isEmpty { s.complex = true }
    s.point(scanner)
}
CGPDFOperatorTableSetCallback(table, "l") { scanner, p in
    let s = state(p)
    if s.points.count != 1 { s.complex = true }
    s.point(scanner)
}
CGPDFOperatorTableSetCallback(table, "S") { _, p in state(p).stroke() }
for op in ["c","v","y","re","h","W","W*"] {
    CGPDFOperatorTableSetCallback(table, op) { _, p in state(p).complex = true }
}
for op in ["n","f","f*","F","B","B*","b","b*","s"] {
    CGPDFOperatorTableSetCallback(table, op) { _, p in state(p).reset() }
}
let pdf = CGPDFDocument(URL(fileURLWithPath:CommandLine.arguments[1]) as CFURL)!
var pages: [[[CGFloat]]] = []
for index in 1...pdf.numberOfPages {
    let page = pdf.page(at:index)!
    let s = Paths(page.getBoxRect(.cropBox))
    let stream = CGPDFContentStreamCreateWithPage(page)
    let scanner = CGPDFScannerCreate(stream, table, Unmanaged.passUnretained(s).toOpaque())
    let ok = page.rotationAngle == 0 && CGPDFScannerScan(scanner)
    CGPDFScannerRelease(scanner)
    CGPDFContentStreamRelease(stream)
    pages.append(ok ? s.lines : [])
}
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:pages))
