import Foundation
import AppKit
import PDFKit

// Display coordinates use the visible crop box, including the page rotation.
guard let pdf = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[1])) else {
    fatalError("Cannot open PDF")
}
func rectangle(_ rect: CGRect, _ page: PDFPage) -> [CGFloat] {
    let box = page.bounds(for: .cropBox)
    let x = rect.minX - box.minX, y = rect.minY - box.minY
    let r = x + rect.width, t = y + rect.height
    switch page.rotation {
    case 90: return [y, x, t, r]
    case 180: return [box.width-r, y, box.width-x, t]
    case 270: return [box.height-t, box.width-r, box.height-y, box.width-x]
    default: return [x, box.height-t, r, box.height-y]
    }
}
var outline = [[String:Any]]()
func visit(_ item: PDFOutline, _ level: Int) {
    if let page = item.destination?.page, let name = item.label {
        outline.append(["title": name, "level": level, "page": pdf.index(for: page)+1])
    }
    for i in 0..<item.numberOfChildren {
        if let child = item.child(at: i) { visit(child, level+1) }
    }
}
if let root = pdf.outlineRoot { visit(root, 0) }
var pages = [[String:Any]]()
for i in 0..<pdf.pageCount {
    guard let page = pdf.page(at: i) else { fatalError("Page missing") }
    var links = [[String:Any]]()
    for a in page.annotations where a.type == "Link" {
        var link: [String:Any] = ["box": rectangle(a.bounds, page)]
        if let dest = (a.action as? PDFActionGoTo)?.destination ?? a.destination, let target = dest.page {
            link["page"] = pdf.index(for: target)+1
            if target.bounds(for: .cropBox).contains(dest.point) {
                link["position"] = Array(rectangle(CGRect(origin: dest.point, size: .zero), target).prefix(2))
            }
        } else if let url = (a.action as? PDFActionURL)?.url ?? a.url {
            link["url"] = url.absoluteString
        }
        links.append(link)
    }
    var fixed = [[CGFloat]]()
    if page.rotation == 0, let text = page.attributedString {
        text.enumerateAttribute(.font, in: NSRange(location: 0, length: text.length)) { value, range, _ in
            guard let font = value as? NSFont else { return }
            let name = font.fontName.lowercased()
            if font.isFixedPitch || name.contains("mono") || name.contains("courier") {
                if let selection = page.selection(for: range) {
                    fixed.append(rectangle(selection.bounds(for: page), page))
                }
            }
        }
    }
    let box = rectangle(page.bounds(for: .cropBox), page)
    pages.append(["width":box[2], "height":box[3], "rotation":page.rotation,
                  "interactive":!page.annotations.isEmpty,
                  "label":page.label ?? String(i+1), "links":links, "fixed":fixed])
}
let attributes = pdf.documentAttributes
let result: [String:Any] = ["pages":pages, "outline":outline,
    "title":attributes?[PDFDocumentAttribute.titleAttribute] as? String ?? "",
    "author":attributes?[PDFDocumentAttribute.authorAttribute] as? String ?? ""]
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: result))
