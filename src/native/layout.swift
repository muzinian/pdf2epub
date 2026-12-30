import AppKit
import WebKit

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let config = WKWebViewConfiguration()
config.websiteDataStore = .nonPersistent()
let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 1000, height: 800), configuration: config)
let css = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
let page = """
<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>\(css)</style><body></body>
"""
let measurements = """
(() => {
  for (const size of [16, 28]) for (const width of [320, 840]) {
    document.body.style = 'width:'+width+'px;font-size:'+size+'px';
    let start;
    for (const [role, label] of [['item','(i)'], ['hanging','(iii)'], ['indent','']]) {
      const p = document.createElement('p');
      document.body.replaceChildren(p);
      p.className = role;
      p.innerHTML = (label ? '<span class="marker">'+label+'</span>' : '') +
        '<span class="before">Let</span> <math display="inline"><mrow><mo>(</mo><mi>a</mi><mo>,</mo><mi>b</mi><mo>)</mo></mrow></math> <span class="after">be</span>';
      const rect = selector => p.querySelector(selector).getBoundingClientRect();
      const left = rect('.before'), right = rect('.after');
      if (rect('mo').left < left.right || rect('mo:last-child').right > right.left)
        return 'Inline formula overlaps text at '+size+'px in '+role;
      if (label && (rect('.marker').right > left.left || (start && Math.abs(start-left.left) > 1)))
        return 'Inconsistent marker column at '+size+'px';
      start = left.left;
    }
  }
  return 'ok';
})()
"""
class Probe: NSObject, WKNavigationDelegate {
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.evaluateJavaScript(measurements) { value, error in
            guard let result = value as? String else {
                fputs("WebKit measurement failed\n", stderr)
                exit(2)
            }
            print(result)
            exit(result == "ok" ? 0 : 3)
        }
    }
}
let probe = Probe()
view.navigationDelegate = probe
view.loadHTMLString(page, baseURL: nil)
DispatchQueue.main.asyncAfter(deadline: .now() + 15) {
    fputs("WebKit did not finish loading\n", stderr)
    exit(2)
}
RunLoop.main.run()
