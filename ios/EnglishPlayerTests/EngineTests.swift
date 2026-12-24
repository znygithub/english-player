import XCTest
@testable import EnglishPlayer

final class EngineTests: XCTestCase {
    private let sampleSentences: [SentenceSegment] = [
        SentenceSegment(idx: 0, start: 1.10, end: 5.03, textEn: "Hello, sir, welcome to the Fairmont...", textZh: "先生 您好 欢迎光临费尔蒙特……"),
        SentenceSegment(idx: 1, start: 5.06, end: 6.06, textEn: "I'm driving.", textZh: "我来开车"),
        SentenceSegment(idx: 2, start: 6.23, end: 7.69, textEn: "No, you're not... Katy.", textZh: "不行 凯蒂"),
        SentenceSegment(idx: 3, start: 12.36, end: 14.70, textEn: "Please open the door.", textZh: "请开门"),
    ]

    func testSentenceContextNoAdjacentBleed() {
        // 5.03 -> 5.06 is only a 30ms gap; 5.06 MUST resolve to idx 1, NEVER bleed from idx 0!
        XCTAssertEqual(SentenceEngine.context(at: 5.02, in: sampleSentences).insideIndex, 0)
        XCTAssertEqual(SentenceEngine.context(at: 5.06, in: sampleSentences).insideIndex, 1)
        XCTAssertEqual(SentenceEngine.context(at: 5.04, in: sampleSentences).insideIndex, 1) // 20ms before seg 1 start

        // Silent gap between idx 2 (7.69) and idx 3 (12.36)
        let gapCtx = SentenceEngine.context(at: 9.0, in: sampleSentences)
        XCTAssertNil(gapCtx.insideIndex)
        XCTAssertEqual(gapCtx.previousIndex, 2)
    }

    func testSentenceSeekPrerollAndNavigation() {
        // Tight 30ms gap before idx 1 -> exact seek to 5.06 (no tail bleed from idx 0)
        XCTAssertEqual(SentenceEngine.seekPosition(for: 1, in: sampleSentences), 5.06, accuracy: 0.001)
        // Wide gap before idx 3 -> 30ms pre-roll (12.33) so first consonant is never clipped
        XCTAssertEqual(SentenceEngine.seekPosition(for: 3, in: sampleSentences), 12.33, accuracy: 0.001)

        // Rapid double-tap previous using pendingSeek anchor
        XCTAssertEqual(SentenceEngine.previousTargetIndex(at: 13.0, pendingTargetIndex: nil, in: sampleSentences), 2)
        XCTAssertEqual(SentenceEngine.previousTargetIndex(at: 13.0, pendingTargetIndex: 2, in: sampleSentences), 1)
        XCTAssertEqual(SentenceEngine.previousTargetIndex(at: 13.0, pendingTargetIndex: 1, in: sampleSentences), 0)
        XCTAssertNil(SentenceEngine.previousTargetIndex(at: 13.0, pendingTargetIndex: 0, in: sampleSentences))
    }

    func testProgressiveUnlock4thEnglish5thChinese() {
        let engine = ProgressiveUnlockEngine()
        var t: TimeInterval = 100.0

        // Listen 1 (passive playback)
        let r1 = engine.recordListen(index: 1, fromReplay: false, now: t)
        XCTAssertTrue(r1.recorded)
        XCTAssertFalse(engine.state(for: 1).enUnlocked)

        // Listen 2 & 3 (blind replays)
        t += 2.0
        _ = engine.recordListen(index: 1, fromReplay: true, now: t)
        t += 2.0
        _ = engine.recordListen(index: 1, fromReplay: true, now: t)
        XCTAssertFalse(engine.state(for: 1).enUnlocked)
        XCTAssertFalse(engine.state(for: 1).zhUnlocked)

        // Listen 4 -> auto-unlocks & reveals English
        t += 2.0
        let r4 = engine.recordListen(index: 1, fromReplay: true, now: t)
        XCTAssertTrue(r4.newlyUnlockedEnglish)
        XCTAssertTrue(engine.state(for: 1).enUnlocked)
        XCTAssertTrue(engine.state(for: 1).enVisible)
        XCTAssertFalse(engine.state(for: 1).zhUnlocked)

        // Listen 5 (short sentence: only 0.25s later!) -> MUST unlock Chinese immediately!
        t += 0.25
        let r5 = engine.recordListen(index: 1, fromReplay: true, now: t)
        XCTAssertTrue(r5.newlyUnlockedChinese)
        XCTAssertTrue(engine.state(for: 1).zhUnlocked)
        XCTAssertTrue(engine.state(for: 1).zhVisible)
        XCTAssertTrue(engine.state(for: 1).enVisible)
    }

    func testRolling60sWindowExpiresOldListens() {
        let engine = ProgressiveUnlockEngine()
        // 2 listens at t=10, t=12
        _ = engine.recordListen(index: 0, fromReplay: true, now: 10)
        _ = engine.recordListen(index: 0, fromReplay: true, now: 12)

        // 70 seconds later -> old 2 listens expired, so 2 new listens only count as 2/4 (still blind!)
        _ = engine.recordListen(index: 0, fromReplay: true, now: 82)
        _ = engine.recordListen(index: 0, fromReplay: true, now: 84)
        XCTAssertFalse(engine.state(for: 0).enUnlocked)
        XCTAssertEqual(engine.recentListenCount(for: 0, now: 85), 2)
    }

    func testPrevJumpBackToEnglishUnlockedUnlocksChineseEvenAfterLeaving() {
        let engine = ProgressiveUnlockEngine()
        // Unlock English on sentence 1
        _ = engine.recordListen(index: 1, fromReplay: true, now: 10)
        _ = engine.recordListen(index: 1, fromReplay: true, now: 12)
        _ = engine.recordListen(index: 1, fromReplay: true, now: 14)
        _ = engine.recordListen(index: 1, fromReplay: true, now: 16)
        XCTAssertTrue(engine.state(for: 1).enUnlocked)
        XCTAssertFalse(engine.state(for: 1).zhUnlocked)

        // Playback naturally rolls into sentence 2 (hiding sentence 1's overlay)
        _ = engine.handlePlaybackTick(timePos: 6.5, isPaused: false, sentences: sampleSentences, now: 18)
        XCTAssertFalse(engine.state(for: 1).enVisible)

        // User hits Previous Sentence to re-listen to sentence 1 -> immediately unlocks Chinese!
        let res = engine.handleExplicitSeek(to: 1, isReplay: false, isPreviousJump: true, now: 19)
        XCTAssertTrue(res.newlyUnlockedChinese)
        XCTAssertTrue(engine.state(for: 1).enVisible)
        XCTAssertTrue(engine.state(for: 1).zhVisible)

        // Stale pre-seek tick still inside sentence 2 50ms later MUST NOT wipe sentence 1's subtitles!
        _ = engine.handlePlaybackTick(timePos: 6.6, isPaused: false, sentences: sampleSentences, now: 19.05)
        XCTAssertTrue(engine.state(for: 1).enVisible)
        XCTAssertTrue(engine.state(for: 1).zhVisible)
    }

    func testRecommenderPrioritizesMarkedOverColdStart() {
        let ep = EpisodeManifest(
            id: "demo-e01",
            num: 1,
            title: "Test Ep",
            video: "E01.mp4",
            fileSize: 1000,
            durationSec: 30,
            lastPositionSec: 0,
            sentenceCount: sampleSentences.count,
            sentences: sampleSentences,
            hasPrep: false,
            prepFile: nil
        )
        let pool = PoolManifest(version: 1, id: "demo", title: "Demo", titleZh: "示例", episodes: [ep])
        var state = AppLearningState()
        state.sentenceMemory["demo-e01#3"] = SentenceMemoryRecord(
            poolId: "demo",
            episodeId: "demo-e01",
            episodeNum: 1,
            episodeTitle: "Test Ep",
            sentenceIdx: 3,
            startSec: 12.36,
            endSec: 14.70,
            textEn: "Please open the door.",
            textZh: "请开门",
            replayCount: 4,
            isMarked: true,
            lastReviewedAt: Date().addingTimeInterval(-86400 * 2),
            stabilityDays: 1.0,
            trainingAttempts: 0,
            trainingCorrect: 0
        )

        let feed = RecommenderEngine.buildDailyFeed(pool: pool, state: state, maxClips: 4)
        XCTAssertFalse(feed.isEmpty)
        XCTAssertEqual(feed.first?.focusSentenceIdx, 3)
        XCTAssertEqual(feed.first?.reasonLabel, "重要标记")

        let training = RecommenderEngine.buildTrainingSession(pool: pool, state: state, count: 3)
        XCTAssertFalse(training.isEmpty)
        XCTAssertEqual(training.first?.sentence.idx, 3)
    }
}
