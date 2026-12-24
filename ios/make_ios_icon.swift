import Cocoa
import CoreGraphics

let px = 1024
let size = CGFloat(px)

guard let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: px,
    pixelsHigh: px,
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
) else { fatalError("Failed to create bitmap") }

rep.size = NSSize(width: size, height: size)
guard let nsCtx = NSGraphicsContext(bitmapImageRep: rep) else { fatalError("Failed to create context") }
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = nsCtx
let ctx = nsCtx.cgContext
let cs = CGColorSpaceCreateDeviceRGB()

func cgColor(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1.0) -> CGColor {
    CGColor(colorSpace: cs, components: [r, g, b, a])!
}

// 1. Rich obsidian-indigo studio gradient background
let bgGrad = CGGradient(
    colorsSpace: cs,
    colors: [
        cgColor(0.090, 0.145, 0.290, 1.0),
        cgColor(0.047, 0.070, 0.145, 1.0),
        cgColor(0.024, 0.031, 0.063, 1.0),
    ] as CFArray,
    locations: [0.0, 0.55, 1.0]
)!
ctx.drawLinearGradient(
    bgGrad,
    start: CGPoint(x: size * 0.15, y: size * 0.95),
    end: CGPoint(x: size * 0.85, y: size * 0.05),
    options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
)

// 2. Soft ambient aurora studio blooms (upper-left cyan-blue + lower-right warm gold)
let cyanGlow = CGGradient(
    colorsSpace: cs,
    colors: [
        cgColor(0.22, 0.74, 0.97, 0.34),
        cgColor(0.39, 0.40, 0.95, 0.14),
        cgColor(0.22, 0.74, 0.97, 0.0),
    ] as CFArray,
    locations: [0.0, 0.5, 1.0]
)!
ctx.drawRadialGradient(
    cyanGlow,
    startCenter: CGPoint(x: size * 0.28, y: size * 0.76),
    startRadius: 0,
    endCenter: CGPoint(x: size * 0.28, y: size * 0.76),
    endRadius: size * 0.58,
    options: []
)

let goldGlow = CGGradient(
    colorsSpace: cs,
    colors: [
        cgColor(0.98, 0.75, 0.14, 0.22),
        cgColor(0.96, 0.52, 0.22, 0.07),
        cgColor(0.98, 0.75, 0.14, 0.0),
    ] as CFArray,
    locations: [0.0, 0.45, 1.0]
)!
ctx.drawRadialGradient(
    goldGlow,
    startCenter: CGPoint(x: size * 0.78, y: size * 0.22),
    startRadius: 0,
    endCenter: CGPoint(x: size * 0.78, y: size * 0.22),
    endRadius: size * 0.52,
    options: []
)

let center = CGPoint(x: size * 0.5, y: size * 0.5)

// 3. Sculpted dark frosted-glass inner disc with depth shadow
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -24), blur: 64, color: cgColor(0, 0, 0, 0.65))
let discR: CGFloat = 315
let discRect = CGRect(x: center.x - discR, y: center.y - discR, width: discR * 2, height: discR * 2)
ctx.addEllipse(in: discRect)
ctx.setFillColor(cgColor(0.08, 0.12, 0.22, 0.78))
ctx.fillPath()
ctx.restoreGState()

// Subtle glass inner sheen on the disc
ctx.saveGState()
ctx.addEllipse(in: discRect)
ctx.clip()
let discSheen = CGGradient(
    colorsSpace: cs,
    colors: [
        cgColor(1.0, 1.0, 1.0, 0.15),
        cgColor(0.55, 0.75, 1.0, 0.04),
        cgColor(0.0, 0.0, 0.0, 0.12),
    ] as CFArray,
    locations: [0.0, 0.45, 1.0]
)!
ctx.drawLinearGradient(
    discSheen,
    start: CGPoint(x: center.x - discR * 0.5, y: center.y + discR),
    end: CGPoint(x: center.x + discR * 0.5, y: center.y - discR),
    options: []
)
ctx.restoreGState()

// Hairline specular border on glass disc
ctx.saveGState()
ctx.addEllipse(in: discRect)
ctx.setLineWidth(3.0)
ctx.setStrokeColor(cgColor(1.0, 1.0, 1.0, 0.18))
ctx.strokePath()
ctx.restoreGState()

// 4. Luminous sweeping gradient repeat-loop arc around the glass disc
let arcRadius: CGFloat = 315
let arcPath = CGMutablePath()
arcPath.addArc(
    center: center,
    radius: arcRadius,
    startAngle: -28 * .pi / 180,
    endAngle: 252 * .pi / 180,
    clockwise: false
)
let strokedArc = arcPath.copy(strokingWithWidth: 34, lineCap: .round, lineJoin: .round, miterLimit: 4)

// Soft outer neon halo behind the arc
ctx.saveGState()
ctx.setShadow(offset: .zero, blur: 36, color: cgColor(0.22, 0.74, 0.97, 0.55))
ctx.addPath(strokedArc)
ctx.setFillColor(cgColor(0.22, 0.74, 0.97, 0.5))
ctx.fillPath()
ctx.restoreGState()

// Vibrant cyan -> sapphire -> warm-gold gradient fill on the arc
ctx.saveGState()
ctx.addPath(strokedArc)
ctx.clip()
let arcGrad = CGGradient(
    colorsSpace: cs,
    colors: [
        cgColor(0.22, 0.80, 0.98, 1.0),  // luminous cyan
        cgColor(0.26, 0.52, 0.98, 1.0),  // electric sapphire
        cgColor(0.55, 0.44, 0.98, 1.0),  // soft indigo-violet
        cgColor(0.99, 0.77, 0.24, 1.0),  // warm cinema gold
    ] as CFArray,
    locations: [0.0, 0.36, 0.70, 1.0]
)!
ctx.drawLinearGradient(
    arcGrad,
    start: CGPoint(x: center.x - arcRadius, y: center.y + arcRadius),
    end: CGPoint(x: center.x + arcRadius, y: center.y - arcRadius),
    options: []
)
ctx.restoreGState()

// Glowing warm-gold accent orb at the leading tip of the repeat loop (modern minimalist!)
let tipAngle: CGFloat = -28 * .pi / 180
let tipPt = CGPoint(x: center.x + arcRadius * cos(tipAngle), y: center.y + arcRadius * sin(tipAngle))
ctx.saveGState()
ctx.setShadow(offset: .zero, blur: 28, color: cgColor(0.99, 0.77, 0.24, 0.9))
let orbR: CGFloat = 24
ctx.addEllipse(in: CGRect(x: tipPt.x - orbR, y: tipPt.y - orbR, width: orbR * 2, height: orbR * 2))
ctx.setFillColor(cgColor(1.0, 0.92, 0.62, 1.0))
ctx.fillPath()
ctx.restoreGState()

// Subtle secondary acoustic soundwave dots along the open gap (268..318 deg)
for deg in [272.0, 290.0, 308.0] {
    let a = CGFloat(deg) * .pi / 180
    let p = CGPoint(x: center.x + arcRadius * cos(a), y: center.y + arcRadius * sin(a))
    let r: CGFloat = deg == 290.0 ? 11.5 : 8.5
    ctx.setFillColor(cgColor(0.75, 0.88, 1.0, deg == 290.0 ? 0.75 : 0.45))
    ctx.fillEllipse(in: CGRect(x: p.x - r, y: p.y - r, width: r * 2, height: r * 2))
}

// 5. Crisp, generously rounded sculptural pearl-white Play emblem (optically centered)
func roundedTrianglePath(p1: CGPoint, p2: CGPoint, p3: CGPoint, radius: CGFloat) -> CGPath {
    let path = CGMutablePath()
    let mid12 = CGPoint(x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2)
    path.move(to: mid12)
    path.addArc(tangent1End: p2, tangent2End: p3, radius: radius)
    path.addArc(tangent1End: p3, tangent2End: p1, radius: radius)
    path.addArc(tangent1End: p1, tangent2End: p2, radius: radius)
    path.closeSubpath()
    return path
}

let playCx = center.x + 22 // optical horizontal balance for triangle
let playCy = center.y
let triPath = roundedTrianglePath(
    p1: CGPoint(x: playCx - 118, y: playCy + 148),
    p2: CGPoint(x: playCx + 144, y: playCy),
    p3: CGPoint(x: playCx - 118, y: playCy - 148),
    radius: 34
)

ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -14), blur: 36, color: cgColor(0.02, 0.05, 0.16, 0.72))
ctx.addPath(triPath)
ctx.setFillColor(cgColor(1, 1, 1, 1))
ctx.fillPath()
ctx.restoreGState()

ctx.saveGState()
ctx.addPath(triPath)
ctx.clip()
let playGrad = CGGradient(
    colorsSpace: cs,
    colors: [
        cgColor(1.00, 1.00, 1.00, 1.0),
        cgColor(0.91, 0.95, 1.00, 1.0),
        cgColor(0.79, 0.88, 1.00, 1.0),
    ] as CFArray,
    locations: [0.0, 0.55, 1.0]
)!
ctx.drawLinearGradient(
    playGrad,
    start: CGPoint(x: playCx - 80, y: playCy + 150),
    end: CGPoint(x: playCx + 100, y: playCy - 150),
    options: []
)
ctx.restoreGState()

NSGraphicsContext.restoreGraphicsState()

guard let png = rep.representation(using: .png, properties: [:]) else {
    fatalError("Failed to encode PNG")
}

let outPath = CommandLine.arguments[1]
try png.write(to: URL(fileURLWithPath: outPath))
print("Sculpted icon generated at \(outPath)")
