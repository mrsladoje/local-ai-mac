import AppKit
let size = 1024.0
let img = NSImage(size: NSSize(width: size, height: size))
img.lockFocus()
let rect = NSRect(x: 100, y: 100, width: 824, height: 824)   // macOS icon grid: 824pt body
let path = NSBezierPath(roundedRect: rect, xRadius: 185, yRadius: 185)
NSGradient(colors: [NSColor(red: 0.42, green: 0.36, blue: 0.95, alpha: 1),
                    NSColor(red: 0.16, green: 0.12, blue: 0.42, alpha: 1)])!.draw(in: path, angle: -90)
NSColor(white: 1, alpha: 0.10).setStroke(); path.lineWidth = 4; path.stroke()
let cfg = NSImage.SymbolConfiguration(pointSize: 430, weight: .regular)
  .applying(NSImage.SymbolConfiguration(paletteColors: [.white]))
if let sym = NSImage(systemSymbolName: "cpu", accessibilityDescription: nil)?.withSymbolConfiguration(cfg) {
  let s = sym.size
  sym.draw(in: NSRect(x: (size - s.width)/2, y: (size - s.height)/2, width: s.width, height: s.height))
}
img.unlockFocus()
let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "icon.png"))
