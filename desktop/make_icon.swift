import AppKit
import CoreGraphics
import Foundation

// Renders a crisp 1024x1024 macOS app icon for English Player (obsidian-emerald squircle + play/repeat waves)
let size = 1024
let outPath = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon_1024.png"

guard let ctx = CGContext(
    data: nil,
    width: size,
    height: size,
    bitsPerComponent: 8,
    bytesPerRow: 0,
    space: CGColorSpaceCreateDeviceRGB(),
    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
) else {
    fatalError("Failed to create CGContext")
}

let rect = CGRect(x: 0, y: 0, width: size, height: size)
let pad: CGFloat = 88
let cardRect = rect.insetBy(dx: pad, dy: pad)
let radius: CGFloat = 196

// Clip rounded macOS squircle
let cardPath = CGPath(roundedRect: cardRect, cornerWidth: radius, cornerHeight: radius, transform: nil)
ctx.saveGState()
ctx.addPath(cardPath)
ctx.clip()

// Deep obsidian-to-forest gradient background
let bgColors = [
    CGColor(red: 0.055, green: 0.075, blue: 0.095, alpha: 1.0),
    CGColor(red: 0.045, green: 0.135, blue: 0.105, alpha: 1.0),
    CGColor(red: 0.030, green: 0.050, blue: 0.065, alpha: 1.0),
] as CFArray
let bgGrad = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: bgColors, locations: [0.0, 0.55, 1.0])!
ctx.drawLinearGradient(
    bgGrad,
    start: CGPoint(x: cardRect.minX, y: cardRect.maxY),
    end: CGPoint(x: cardRect.maxX, y: cardRect.minY),
    options: []
)

// Subtle top-left emerald glow
let glowColors = [
    CGColor(red: 0.35, green: 0.85, blue: 0.45, alpha: 0.28),
    CGColor(red: 0.35, green: 0.85, blue: 0.45, alpha: 0.0),
] as CFArray
let glowGrad = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: glowColors, locations: [0.0, 1.0])!
ctx.drawRadialGradient(
    glowGrad,
    startCenter: CGPoint(x: 512, y: 540),
    startRadius: 20,
    endCenter: CGPoint(x: 512, y: 540),
    endRadius: 380,
    options: []
)
ctx.restoreGState()

// Subtle inner rim highlight
ctx.saveGState()
ctx.addPath(cardPath)
ctx.setStrokeColor(CGColor(red: 0.35, green: 0.85, blue: 0.46, alpha: 0.35))
ctx.setLineWidth(8)
ctx.strokePath()
ctx.restoreGState()

// Outer repeat arc ring (symbolizing "repeat, repeat, repeat")
let center = CGPoint(x: 512, y: 512)
let ringRadius: CGFloat = 250
ctx.saveGState()
ctx.setLineWidth(38)
ctx.setLineCap(.round)
ctx.setStrokeColor(CGColor(red: 0.35, green: 0.85, blue: 0.45, alpha: 0.26))
ctx.addArc(center: center, radius: ringRadius, startAngle: 0, endAngle: .pi * 2, clockwise: false)
ctx.strokePath()

// Active bright emerald repeat arc (270 degrees)
ctx.setStrokeColor(CGColor(red: 0.35, green: 0.85, blue: 0.45, alpha: 0.95))
ctx.addArc(center: center, radius: ringRadius, startAngle: .pi * 0.18, endAngle: .pi * 1.72, clockwise: false)
ctx.strokePath()
ctx.restoreGState()

// Crisp rounded play triangle in center
ctx.saveGState()
let playPath = CGMutablePath()
let p1 = CGPoint(x: 446, y: 632)
let p2 = CGPoint(x: 446, y: 392)
let p3 = CGPoint(x: 656, y: 512)
playPath.move(to: p1)
playPath.addLine(to: p2)
playPath.addLine(to: p3)
playPath.closeSubpath()

ctx.setFillColor(CGColor(red: 0.95, green: 0.98, blue: 0.96, alpha: 1.0))
ctx.setLineJoin(.round)
ctx.setLineWidth(32)
ctx.setStrokeColor(CGColor(red: 0.95, green: 0.98, blue: 0.96, alpha: 1.0))
ctx.addPath(playPath)
ctx.drawPath(using: .fillStroke)
ctx.restoreGState()

guard let image = ctx.makeImage() else { fatalError("makeImage failed") }
let rep = NSBitmapImageRep(cgImage: image)
guard let png = rep.representation(using: .png, properties: [:]) else { fatalError("PNG failed") }
try png.write(to: URL(fileURLWithPath: outPath))
print("Wrote icon PNG: \(outPath)")
