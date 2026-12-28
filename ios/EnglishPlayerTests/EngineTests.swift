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

    private func makeTestEpisode(id: String, num: Int, sentenceCount: Int = 60) -> EpisodeManifest {
        // Space sentences 12s apart so clips don't overlap each other during quota tests
        let sents: [SentenceSegment] = (0..<sentenceCount).map { i in
            let start = Double(i) * 12.0 + 1.0
            return SentenceSegment(
                idx: i,
                start: start,
                end: start + 2.5,
                textEn: "This is test English dialogue line number \(i) here.",
                textZh: "这是第 \(i) 句测试对白"
            )
        }
        return EpisodeManifest(
            id: id,
            num: num,
            title: "Episode \(num)",
            video: "\(id).mp4",
            fileSize: 1000,
            durationSec: Double(sentenceCount) * 12.0 + 10.0,
            lastPositionSec: 0,
            sentenceCount: sents.count,
            sentences: sents,
            hasPrep: false,
            prepFile: nil
        )
    }

    func testGlobalFeedStratifiedMixNoUnwatchedSpoilersAndDiversityCaps() {
        let epA1 = makeTestEpisode(id: "showA-e01", num: 1, sentenceCount: 60)
        let epA2 = makeTestEpisode(id: "showA-e02", num: 2, sentenceCount: 60)
        let epB1 = makeTestEpisode(id: "showB-e01", num: 1, sentenceCount: 60)
        let epB2 = makeTestEpisode(id: "showB-e02", num: 2, sentenceCount: 60)
        let epC1 = makeTestEpisode(id: "showC-e01", num: 1, sentenceCount: 60)
        let epUnwatched = makeTestEpisode(id: "showD-e01", num: 1, sentenceCount: 60)

        let pools = [
            PoolManifest(version: 1, id: "showA", title: "A", titleZh: "剧A", episodes: [epA1, epA2]),
            PoolManifest(version: 1, id: "showB", title: "B", titleZh: "剧B", episodes: [epB1, epB2]),
            PoolManifest(version: 1, id: "showC", title: "C", titleZh: "剧C", episodes: [epC1]),
            PoolManifest(version: 1, id: "showD", title: "D", titleZh: "未看剧D", episodes: [epUnwatched]),
        ]

        let now = Date()
        var state = AppLearningState()

        // 40 marked sentences all in showA (previously would monopolize 100% of the 24 clips!)
        for i in 0..<20 {
            let s1 = epA1.sentences[i]
            state.sentenceMemory["\(epA1.id)#\(s1.idx)"] = SentenceMemoryRecord(
                poolId: "showA", episodeId: epA1.id, episodeNum: 1, episodeTitle: epA1.title,
                sentenceIdx: s1.idx, startSec: s1.start, endSec: s1.end,
                textEn: s1.textEn, textZh: s1.textZh, replayCount: 0, isMarked: true,
                lastReviewedAt: now.addingTimeInterval(-86400 * 2), stabilityDays: 1.0,
                trainingAttempts: 0, trainingCorrect: 0
            )
            let s2 = epA2.sentences[i]
            state.sentenceMemory["\(epA2.id)#\(s2.idx)"] = SentenceMemoryRecord(
                poolId: "showA", episodeId: epA2.id, episodeNum: 2, episodeTitle: epA2.title,
                sentenceIdx: s2.idx, startSec: s2.start, endSec: s2.end,
                textEn: s2.textEn, textZh: s2.textZh, replayCount: 0, isMarked: true,
                lastReviewedAt: now.addingTimeInterval(-86400 * 2), stabilityDays: 1.0,
                trainingAttempts: 0, trainingCorrect: 0
            )
        }

        // 30 replayed sentences in showB
        for i in 0..<15 {
            let s1 = epB1.sentences[i]
            state.sentenceMemory["\(epB1.id)#\(s1.idx)"] = SentenceMemoryRecord(
                poolId: "showB", episodeId: epB1.id, episodeNum: 1, episodeTitle: epB1.title,
                sentenceIdx: s1.idx, startSec: s1.start, endSec: s1.end,
                textEn: s1.textEn, textZh: s1.textZh, replayCount: 4, isMarked: false,
                lastReviewedAt: now.addingTimeInterval(-86400 * 2), stabilityDays: 1.0,
                trainingAttempts: 0, trainingCorrect: 0
            )
            let s2 = epB2.sentences[i]
            state.sentenceMemory["\(epB2.id)#\(s2.idx)"] = SentenceMemoryRecord(
                poolId: "showB", episodeId: epB2.id, episodeNum: 2, episodeTitle: epB2.title,
                sentenceIdx: s2.idx, startSec: s2.start, endSec: s2.end,
                textEn: s2.textEn, textZh: s2.textZh, replayCount: 5, isMarked: false,
                lastReviewedAt: now.addingTimeInterval(-86400 * 2), stabilityDays: 1.0,
                trainingAttempts: 0, trainingCorrect: 0
            )
        }

        // Subtitle-viewed + partial watched progress on showC (watched only up to 240s = first ~20 sentences)
        state.episodeProgress[epC1.id] = EpisodeProgress(
            episodeId: epC1.id, poolId: "showC",
            lastPositionSec: 240.0, maxPositionSec: 240.0, durationSec: epC1.durationSec,
            replayCount: 2, markCount: 0, lastWatchedAt: now.addingTimeInterval(-86400),
            subtitleViewedIndices: [2, 4, 6, 8, 10, 12, 14]
        )
        // Watched progress on showA & showB too
        state.episodeProgress[epA1.id] = EpisodeProgress(
            episodeId: epA1.id, poolId: "showA",
            lastPositionSec: 500.0, maxPositionSec: 500.0, durationSec: epA1.durationSec,
            replayCount: 0, markCount: 20, lastWatchedAt: now.addingTimeInterval(-3600 * 4),
            subtitleViewedIndices: nil
        )
        state.episodeProgress[epB1.id] = EpisodeProgress(
            episodeId: epB1.id, poolId: "showB",
            lastPositionSec: 500.0, maxPositionSec: 500.0, durationSec: epB1.durationSec,
            replayCount: 15, markCount: 0, lastWatchedAt: now.addingTimeInterval(-3600 * 8),
            subtitleViewedIndices: nil
        )

        let feed = RecommenderEngine.buildGlobalDailyFeed(pools: pools, state: state, maxClips: 24, now: now)
        XCTAssertEqual(feed.count, 24)

        let markedCnt = feed.filter { $0.reasonLabel == "重要标记" }.count
        let replayCnt = feed.filter { $0.reasonLabel.hasPrefix("高频重听") }.count
        let subCnt = feed.filter { $0.reasonLabel == "看过字幕" }.count
        let watchedCnt = feed.filter { $0.reasonLabel == "已看回顾" }.count

        // Every bucket must be represented (marks must NOT monopolize!)
        XCTAssertGreaterThan(markedCnt, 0)
        XCTAssertLessThanOrEqual(markedCnt, 10)
        XCTAssertGreaterThan(replayCnt, 0)
        XCTAssertGreaterThan(subCnt, 0)
        XCTAssertGreaterThan(watchedCnt, 0)

        // Zero spoilers from unwatched showD
        XCTAssertFalse(feed.contains { $0.poolId == "showD" })

        // Zero spoilers beyond watched horizon (240 + 15s) in showC-e01
        for clip in feed where clip.episode.id == epC1.id {
            if let focus = clip.focusSentence {
                XCTAssertLessThanOrEqual(focus.end, 255.0)
            }
        }

        // Per-episode cap <= 5 and per-pool cap <= 11
        let epCounts = Dictionary(grouping: feed, by: { $0.episode.id }).mapValues(\.count)
        let poolCounts = Dictionary(grouping: feed, by: { $0.poolId }).mapValues(\.count)
        XCTAssertLessThanOrEqual(epCounts.values.max() ?? 0, 5)
        XCTAssertLessThanOrEqual(poolCounts.values.max() ?? 0, 11)

        // True "换一批": excluding batch 1 must return genuinely new clips (0 overlap here!)
        let batch2 = RecommenderEngine.buildGlobalDailyFeed(
            pools: pools,
            state: state,
            maxClips: 24,
            now: now,
            excludeClipIds: Set(feed.map(\.id)),
            excludeSentenceKeys: Set(feed.map { "\($0.episode.id)#\($0.focusSentenceIdx)" }),
            shuffleJitter: 0.35
        )
        XCTAssertEqual(batch2.count, 24)
        let overlap = Set(feed.map(\.id)).intersection(Set(batch2.map(\.id)))
        XCTAssertTrue(overlap.isEmpty, "Shuffle batch should pick fresh clips instead of recycling batch 1")
    }

    func testFeedCooldownDemotesRecentlyShownSentence() {
        let now = Date()
        let freshRec = SentenceMemoryRecord(
            poolId: "demo", episodeId: "demo-e01", episodeNum: 1, episodeTitle: "Ep1",
            sentenceIdx: 1, startSec: 10, endSec: 12, textEn: "Hello there friend.", textZh: "你好",
            replayCount: 2, isMarked: true, lastReviewedAt: now.addingTimeInterval(-86400 * 2),
            stabilityDays: 1.0, trainingAttempts: 0, trainingCorrect: 0,
            feedShownCount: nil, lastFeedShownAt: nil, feedCleanPasses: nil
        )
        var cooledRec = freshRec
        cooledRec.lastFeedShownAt = now.addingTimeInterval(-1800) // shown 30 min ago
        cooledRec.feedShownCount = 1
        cooledRec.feedCleanPasses = 1

        let freshScore = RecommenderEngine.urgencyScore(for: freshRec, now: now)
        let cooledScore = RecommenderEngine.urgencyScore(for: cooledRec, now: now)
        XCTAssertLessThan(cooledScore, freshScore * 0.2, "Recently shown clean-pass clip must cool down sharply")
    }

    func testStateSyncMergerPreservesFeedCooldownFields() {
        let now = Date()
        let older = now.addingTimeInterval(-7200)
        var local = AppLearningState()
        local.feedDayKeyByPool = ["__global__": "2026-12-27"]
        local.feedUpdatedAt = older
        local.recentFeedClipShownAt = ["ep1#1": older, "ep1#2": now]

        var remote = AppLearningState()
        remote.feedDayKeyByPool = ["__global__": "2026-12-28"]
        remote.feedUpdatedAt = now
        remote.recentFeedClipShownAt = ["ep1#1": now, "ep1#3": older]

        let merged = StateSyncMerger.merge(local: local, remote: remote, syncTime: now)
        XCTAssertEqual(merged.feedDayKeyByPool?["__global__"], "2026-12-28")
        XCTAssertEqual(merged.recentFeedClipShownAt?["ep1#1"], now)
        XCTAssertEqual(merged.recentFeedClipShownAt?["ep1#2"], now)
        XCTAssertEqual(merged.recentFeedClipShownAt?["ep1#3"], older)
    }
}
