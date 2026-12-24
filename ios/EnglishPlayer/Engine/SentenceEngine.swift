import Foundation

/// Exact, non-overlapping sentence locator and navigator.
/// Direct port of our refined `player.lua` logic:
/// - Zero `+0.05s` end-bleed into adjacent sentences
/// - 50ms pre-roll recognition right before `segment.start`
/// - 30ms clean audio pre-roll when >= 0.12s silence precedes a sentence
/// - Pending-seek anchor so rapid prev/next taps never read stale playback timestamps
struct SentenceContext: Equatable {
    let insideIndex: Int?
    let previousIndex: Int?
}

enum SentenceEngine {
    /// Locate which sentence contains `timePos` (0-based array index into `sentences`).
    static func context(at timePos: Double, in sentences: [SentenceSegment]) -> SentenceContext {
        var insideIdx: Int? = nil
        var previousIdx: Int? = nil

        for (idx, seg) in sentences.enumerated() {
            if timePos >= seg.start && timePos <= seg.end {
                insideIdx = idx
                previousIdx = idx > 0 ? idx - 1 : nil
            } else if timePos > seg.end {
                previousIdx = idx
            } else if timePos < seg.start {
                if insideIdx == nil && (seg.start - timePos) <= 0.05 {
                    insideIdx = idx
                    previousIdx = idx > 0 ? idx - 1 : nil
                }
                break
            }
        }
        return SentenceContext(insideIndex: insideIdx, previousIndex: previousIdx)
    }

    /// Optimal seek timestamp for jumping to `index`:
    /// gives 30ms clean pre-roll if preceded by >= 120ms silence so AAC decode never clips the first consonant.
    static func seekPosition(for index: Int, in sentences: [SentenceSegment]) -> Double {
        guard sentences.indices.contains(index) else { return 0 }
        let seg = sentences[index]
        if index == 0 {
            return max(0, seg.start - 0.03)
        }
        let prev = sentences[index - 1]
        if (seg.start - prev.end) >= 0.12 {
            return max(0, seg.start - 0.03)
        }
        return seg.start
    }

    static func replayTargetIndex(
        at timePos: Double,
        pendingTargetIndex: Int?,
        in sentences: [SentenceSegment]
    ) -> Int? {
        guard !sentences.isEmpty else { return nil }
        if let pending = pendingTargetIndex, sentences.indices.contains(pending) {
            return pending
        }
        let ctx = context(at: timePos, in: sentences)
        return ctx.insideIndex ?? ctx.previousIndex ?? 0
    }

    static func previousTargetIndex(
        at timePos: Double,
        pendingTargetIndex: Int?,
        in sentences: [SentenceSegment]
    ) -> Int? {
        guard !sentences.isEmpty else { return nil }
        if let pending = pendingTargetIndex, sentences.indices.contains(pending) {
            return pending > 0 ? pending - 1 : nil
        }
        let ctx = context(at: timePos, in: sentences)
        if let inside = ctx.insideIndex {
            return inside > 0 ? inside - 1 : nil
        }
        return ctx.previousIndex
    }

    static func nextTargetIndex(
        at timePos: Double,
        pendingTargetIndex: Int?,
        in sentences: [SentenceSegment]
    ) -> Int? {
        guard !sentences.isEmpty else { return nil }
        if let pending = pendingTargetIndex, sentences.indices.contains(pending) {
            return pending + 1 < sentences.count ? pending + 1 : nil
        }
        let ctx = context(at: timePos, in: sentences)
        let candidate: Int
        if let inside = ctx.insideIndex {
            candidate = inside + 1
        } else if let prev = ctx.previousIndex {
            candidate = prev + 1
        } else {
            candidate = 0
        }
        return candidate < sentences.count ? candidate : nil
    }
}
