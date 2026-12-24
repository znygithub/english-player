import SwiftUI

enum EPTheme {
    static let canvas = Color(red: 0.043, green: 0.055, blue: 0.078)        // #0B0E14
    static let card = Color(red: 0.082, green: 0.102, blue: 0.141)          // #151A24
    static let cardElevated = Color(red: 0.114, green: 0.141, blue: 0.196)  // #1D2432
    static let border = Color.white.opacity(0.08)
    static let primary = Color(red: 0.231, green: 0.510, blue: 0.965)       // #3B82F6
    static let green = Color(red: 0.133, green: 0.773, blue: 0.369)         // #22C55E
    static let gold = Color(red: 0.961, green: 0.620, blue: 0.043)          // #F59E0B
    static let red = Color(red: 0.937, green: 0.267, blue: 0.267)           // #EF4444
    static let subtitleEn = Color(red: 0.969, green: 0.961, blue: 0.949)    // #F7F5F2
    static let subtitleZh = Color(red: 1.000, green: 0.894, blue: 0.612)    // #FFE49C
    static let textPrimary = Color(red: 0.945, green: 0.957, blue: 0.976)
    static let textSecondary = Color(red: 0.580, green: 0.639, blue: 0.722)
}

enum TimeFmt {
    static func mmss(_ seconds: Double) -> String {
        guard seconds.isFinite && seconds >= 0 else { return "00:00" }
        let total = Int(seconds.rounded(.down))
        let h = total / 3600
        let m = (total % 3600) / 60
        let s = total % 60
        if h > 0 {
            return String(format: "%d:%02d:%02d", h, m, s)
        }
        return String(format: "%02d:%02d", m, s)
    }

    static func durationShort(_ seconds: Double) -> String {
        let total = Int(seconds.rounded())
        let m = total / 60
        let s = total % 60
        if m > 0 {
            return "\(m)m\(String(format: "%02d", s))s"
        }
        return "\(s)s"
    }

    static func bytesHuman(_ bytes: Int64) -> String {
        let formatter = ByteCountFormatter()
        formatter.allowedUnits = [.useMB, .useGB]
        formatter.countStyle = .file
        return formatter.string(fromByteCount: bytes)
    }
}
