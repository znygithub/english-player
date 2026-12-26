import Foundation

/// 60-second rolling-window progressive subtitle unlock engine.
///
/// Rules (exact match with refined desktop player.lua):
/// - Default: 0 subtitles (pure blind listening).
/// - Within a rolling 60s window:
///   - Blind listens 1, 2, 3 -> stay blind (shows subtle progress dots in thumb console).
///   - Listen 4 -> automatically unlocks & reveals English subtitle (fixed upper slot).
///   - Listen 5 (re-listening while English is unlocked & not manually hidden) -> automatically unlocks & reveals Chinese subtitle (fixed lower slot, zero vertical jump).
/// - Explicit replays (Enter / Replay / Slow Replay / Prev jump back to EN-unlocked sentence) use a 0.15s key-bounce guard;
///   passive playback passes use a 0.50s debounce.
/// - Tracks `pendingSeekTargetIdx` so async AVPlayer seek ticks never wipe newly-revealed subtitles.
struct SentenceUnlockState: Equatable {
    var listenTimestamps: [TimeInterval] = []
    var lastRecordAt: TimeInterval = -999
    var enUnlocked: Bool = false
    var enVisible: Bool = false
    var enManuallyHidden: Bool = false
    var enShownAt: TimeInterval? = nil
    var enRelistenCount: Int = 0
    var zhUnlocked: Bool = false
    var zhVisible: Bool = false
    var countedThisPass: Bool = false
}

struct UnlockEventResult: Equatable {
    let recorded: Bool
    let newlyUnlockedEnglish: Bool
    let newlyUnlockedChinese: Bool
    let toastMessage: String?
}

final class ProgressiveUnlockEngine {
    static let requiredListensForEnglish = 4
    static let requiredRelistensForChinese = 2
    static let rollingWindowSec: TimeInterval = 60.0
    static let passiveDebounceSec: TimeInterval = 0.50
    static let replayDebounceSec: TimeInterval = 0.15

    private let autoRevealOnUnlock: Bool
    private(set) var states: [Int: SentenceUnlockState] = [:]
    private(set) var activeIndex: Int? = nil
    private(set) var pendingSeekTargetIndex: Int? = nil
    private(set) var pendingSeekUntil: TimeInterval = 0

    init(autoRevealOnUnlock: Bool = true) {
        self.autoRevealOnUnlock = autoRevealOnUnlock
    }

    func reset() {
        states.removeAll()
        activeIndex = nil
        pendingSeekTargetIndex = nil
        pendingSeekUntil = 0
    }

    func state(for index: Int) -> SentenceUnlockState {
        states[index] ?? SentenceUnlockState()
    }

    func activePendingSeekIndex(now: TimeInterval) -> Int? {
        guard let target = pendingSeekTargetIndex, now < pendingSeekUntil else {
            return nil
        }
        return target
    }

    func recentListenCount(for index: Int, now: TimeInterval) -> Int {
        var st = state(for: index)
        let count = prune(&st, now: now)
        states[index] = st
        return count
    }

    @discardableResult
    private func prune(_ st: inout SentenceUnlockState, now: TimeInterval) -> Int {
        st.listenTimestamps = st.listenTimestamps.filter { (now - $0) <= Self.rollingWindowSec }
        if st.listenTimestamps.isEmpty && !st.enVisible {
            st.enUnlocked = false
            st.zhUnlocked = false
            st.enManuallyHidden = false
            st.enShownAt = nil
            st.enRelistenCount = 0
        }
        return st.listenTimestamps.count
    }

    @discardableResult
    func recordListen(index: Int, fromReplay: Bool, now: TimeInterval) -> UnlockEventResult {
        var st = state(for: index)
        let minGap = fromReplay ? Self.replayDebounceSec : Self.passiveDebounceSec
        if (now - st.lastRecordAt) < minGap {
            return UnlockEventResult(recorded: false, newlyUnlockedEnglish: false, newlyUnlockedChinese: false, toastMessage: nil)
        }

        st.lastRecordAt = now
        _ = prune(&st, now: now)
        st.listenTimestamps.append(now)
        let recentCount = st.listenTimestamps.count

        var newEn = false
        var newZh = false
        var toast: String? = nil

        if !st.enUnlocked && recentCount >= Self.requiredListensForEnglish {
            st.enUnlocked = true
            st.enVisible = autoRevealOnUnlock
            st.enManuallyHidden = false
            st.enShownAt = now
            st.enRelistenCount = 0
            newEn = true
            toast = "已盲听 3 遍 · 第 4 遍自动显示英文字幕（再重听 2 遍出中文）"
        } else if st.enUnlocked && !st.zhUnlocked && (!st.enManuallyHidden || !autoRevealOnUnlock) {
            let elapsed = st.enShownAt.map { now - $0 } ?? 999
            if fromReplay || elapsed >= 0.4 {
                st.enRelistenCount += 1
                if autoRevealOnUnlock {
                    st.enVisible = true
                }
                if st.enRelistenCount >= Self.requiredRelistensForChinese {
                    st.zhUnlocked = true
                    if autoRevealOnUnlock {
                        st.enVisible = true
                        st.zhVisible = true
                    }
                    newZh = true
                    toast = "已带英字再听 2 遍 · 自动显示中文字幕"
                }
            }
        }

        states[index] = st
        if newEn || newZh {
            activeIndex = index
        }
        return UnlockEventResult(
            recorded: true,
            newlyUnlockedEnglish: newEn,
            newlyUnlockedChinese: newZh,
            toastMessage: toast
        )
    }

    /// Called when user explicitly seeks to a sentence via Replay, Slow Replay, Prev, or Next.
    @discardableResult
    func handleExplicitSeek(
        to index: Int,
        isReplay: Bool,
        isPreviousJump: Bool,
        now: TimeInterval
    ) -> UnlockEventResult {
        if let prevActive = activeIndex, prevActive != index, var oldState = states[prevActive] {
            oldState.enVisible = false
            oldState.zhVisible = false
            states[prevActive] = oldState
        }

        var st = state(for: index)
        st.countedThisPass = false
        states[index] = st

        activeIndex = index
        pendingSeekTargetIndex = index
        pendingSeekUntil = now + 0.35

        let shouldCountImmediately = isReplay || (isPreviousJump && st.enUnlocked && !st.zhUnlocked && !st.enManuallyHidden)
        if shouldCountImmediately {
            let res = recordListen(index: index, fromReplay: true, now: now)
            var updated = state(for: index)
            updated.countedThisPass = res.recorded
            states[index] = updated
            return res
        }
        return UnlockEventResult(recorded: false, newlyUnlockedEnglish: false, newlyUnlockedChinese: false, toastMessage: nil)
    }

    /// Called continuously on playback progress ticks (~30Hz).
    @discardableResult
    func handlePlaybackTick(
        timePos: Double,
        isPaused: Bool,
        sentences: [SentenceSegment],
        now: TimeInterval
    ) -> UnlockEventResult? {
        guard !sentences.isEmpty else { return nil }
        let ctx = SentenceEngine.context(at: timePos, in: sentences)
        guard let insideIdx = ctx.insideIndex else { return nil }

        // Ignore stale pre-seek ticks while AVPlayer finishes an async seek
        if let target = pendingSeekTargetIndex {
            if insideIdx == target {
                pendingSeekTargetIndex = nil
            } else if now < pendingSeekUntil {
                return nil
            } else {
                pendingSeekTargetIndex = nil
            }
        }

        if insideIdx != activeIndex {
            if let oldIdx = activeIndex, var oldState = states[oldIdx] {
                oldState.enVisible = false
                oldState.zhVisible = false
                states[oldIdx] = oldState
            }
            activeIndex = insideIdx
            var newState = state(for: insideIdx)
            newState.countedThisPass = false
            states[insideIdx] = newState
        }

        if isPaused { return nil }

        let seg = sentences[insideIdx]
        var st = state(for: insideIdx)
        let threshold = seg.start + min(0.4, max(0.2, seg.duration) * 0.4)
        if timePos >= threshold && !st.countedThisPass {
            let res = recordListen(index: insideIdx, fromReplay: false, now: now)
            if res.recorded {
                st = state(for: insideIdx)
                st.countedThisPass = true
                states[insideIdx] = st
            }
            return res
        }
        return nil
    }

    /// Toggle English subtitle visibility (returns optional feedback message if still locked).
    func toggleEnglish(for index: Int, now: TimeInterval) -> String? {
        activeIndex = index
        var st = state(for: index)
        let recent = prune(&st, now: now)
        if !st.enUnlocked {
            states[index] = st
            return "盲听中：60 秒内已听 \(min(recent, 3))/3 遍，第 4 遍自动出英字"
        }
        st.enVisible.toggle()
        st.enManuallyHidden = !st.enVisible
        if st.enVisible {
            if st.enShownAt == nil { st.enShownAt = now }
        } else {
            st.zhVisible = false
        }
        states[index] = st
        return nil
    }

    /// Toggle Chinese subtitle visibility (returns optional feedback message if still locked).
    func toggleChinese(for index: Int, now: TimeInterval) -> String? {
        activeIndex = index
        var st = state(for: index)
        let recent = prune(&st, now: now)
        if !st.enUnlocked {
            states[index] = st
            return "盲听中：60 秒内已听 \(min(recent, 3))/3 遍，第 4 遍自动出英字"
        }
        if !st.zhUnlocked {
            states[index] = st
            return "带着英文字幕再重听 1 遍将自动显示中文"
        }
        st.zhVisible.toggle()
        if st.zhVisible {
            st.enVisible = true
            st.enManuallyHidden = false
        }
        states[index] = st
        return nil
    }

    /// Single unified subtitle toggle:
    /// - Nothing unlocked -> returns blind-listening progress hint.
    /// - Only English unlocked -> toggles English on/off.
    /// - Both English & Chinese unlocked -> shows BOTH at once if either is hidden; hides both if both visible.
    func toggleAllUnlocked(for index: Int, now: TimeInterval) -> String? {
        activeIndex = index
        var st = state(for: index)
        let recent = prune(&st, now: now)
        if !st.enUnlocked {
            states[index] = st
            return "盲听中：60 秒内已听 \(min(recent, 3))/3 遍，第 4 遍自动出英字"
        }
        if st.zhUnlocked {
            if st.enVisible && st.zhVisible {
                st.enVisible = false
                st.zhVisible = false
                st.enManuallyHidden = true
            } else {
                st.enVisible = true
                st.zhVisible = true
                st.enManuallyHidden = false
                if st.enShownAt == nil { st.enShownAt = now }
            }
        } else {
            if st.enVisible {
                st.enVisible = false
                st.zhVisible = false
                st.enManuallyHidden = true
            } else {
                st.enVisible = true
                st.enManuallyHidden = false
                if st.enShownAt == nil { st.enShownAt = now }
            }
        }
        states[index] = st
        return nil
    }
}
