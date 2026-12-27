import SwiftUI
import AVFoundation

struct TrainingView: View {
    @EnvironmentObject var store: LibraryStore

    @State private var phase: Phase = .welcome
    @State private var session: [TrainingItem] = []
    @State private var currentIdx: Int = 0
    @State private var hearts: Int = 3
    @State private var correctCount: Int = 0
    @State private var answeredCorrectly: Bool? = nil
    @State private var selectedOption: String? = nil

    // Order question state
    @State private var orderBank: [(id: Int, word: String)] = []
    @State private var orderPicked: [(id: Int, word: String)] = []

    // Inline clip player + 60s progressive unlock
    @State private var clipPlayer = AVPlayer()
    @State private var clipTimeObserver: Any? = nil
    @State private var useContext: Bool = false
    @State private var speed: Float = 1.0
    @State private var listenTimes: [Date] = []
    @State private var enUnlocked: Bool = false
    @State private var enShown: Bool = false
    @State private var zhUnlocked: Bool = false
    @State private var zhShown: Bool = false
    @State private var lastReplayAt: Date = .distantPast
    @State private var clipChoices: [String] = []
    @State private var clozeTarget: String = ""

    enum Phase { case welcome, question, complete }

    private var pool: PoolManifest? { store.currentPool }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 18) {
                    if let pool {
                        switch phase {
                        case .welcome:
                            welcomeCard(pool: pool)
                        case .question:
                            if session.indices.contains(currentIdx) {
                                questionContent(pool: pool, item: session[currentIdx])
                            }
                        case .complete:
                            completeCard(pool: pool)
                        }
                    } else {
                        Text("暂无可训练剧集，请先同步视频。")
                            .foregroundStyle(EPTheme.textSecondary)
                            .padding(.top, 60)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 30)
            }
            .background(EPTheme.canvas.ignoresSafeArea())
            .navigationTitle("训练")
            .navigationBarTitleDisplayMode(.large)
            .onDisappear {
                stopClipPlayer()
            }
        }
    }

    // MARK: - Welcome

    private func welcomeCard(pool: PoolManifest) -> some View {
        let playablePools = store.pools.filter { p in p.episodes.contains { store.hasLocalVideo(for: $0, in: p.id) } }
        let preview = RecommenderEngine.buildGlobalTrainingSession(pools: playablePools.isEmpty ? store.pools : playablePools, state: store.state, count: 5)
        let stats = store.state.trainingStats

        return VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 12) {
                statPill(icon: "flame.fill", text: "\(stats.streak) 天连续", color: EPTheme.gold)
                statPill(icon: "bolt.fill", text: "\(stats.xp) XP", color: EPTheme.green)
                Spacer()
            }

            VStack(alignment: .leading, spacing: 8) {
                Text("5 题语境精听小关卡")
                    .font(.title2.bold())
                    .foregroundStyle(EPTheme.textPrimary)
                Text("全部来自真实原片台词，严格按复习优先级排序（标记 > 重听 > 探索）。先无字幕听原片再作答，支持 0.75x 慢速与 60 秒盲听渐进出字幕。")
                    .font(.subheadline)
                    .foregroundStyle(EPTheme.textSecondary)
            }

            HStack(spacing: 10) {
                featureChip("🎧 听辨")
                featureChip("✍️ 关键词补全")
                featureChip("🧩 语序重组")
            }

            Button {
                startSession(pool: pool)
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "play.fill")
                    Text("开始 5 题训练（约 2 分钟）")
                        .font(.headline)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 15)
                .background(EPTheme.green, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                .foregroundStyle(.white)
            }
            .buttonStyle(.plain)
            .disabled(preview.isEmpty)
        }
        .padding(20)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(EPTheme.border, lineWidth: 1))
    }

    private func statPill(icon: String, text: String, color: Color) -> some View {
        HStack(spacing: 5) {
            Image(systemName: icon)
            Text(text).font(.caption.bold())
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(color.opacity(0.16), in: Capsule())
        .foregroundStyle(color)
    }

    private func featureChip(_ text: String) -> some View {
        Text(text)
            .font(.caption.weight(.medium))
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(EPTheme.cardElevated, in: Capsule())
            .foregroundStyle(EPTheme.textPrimary)
    }

    // MARK: - Question Content

    private func questionContent(pool: PoolManifest, item: TrainingItem) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            // Top progress + hearts
            HStack(spacing: 12) {
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Color.white.opacity(0.10))
                        Capsule()
                            .fill(EPTheme.green)
                            .frame(width: geo.size.width * Double(currentIdx + 1) / Double(max(1, session.count)))
                    }
                }
                .frame(height: 8)

                HStack(spacing: 3) {
                    ForEach(0..<3, id: \.self) { i in
                        Image(systemName: i < hearts ? "heart.fill" : "heart")
                            .font(.caption)
                            .foregroundStyle(i < hearts ? EPTheme.red : EPTheme.textSecondary.opacity(0.4))
                    }
                }
            }

            HStack {
                Text("第 \(currentIdx + 1) / \(session.count) 题 · \(item.questionType.rawValue)")
                    .font(.caption.bold())
                    .foregroundStyle(EPTheme.green)
                Spacer()
                Text(item.sourceLabel)
                    .font(.caption)
                    .foregroundStyle(EPTheme.textSecondary)
            }

            // Inline Video Clip Player (subtitle-free, adapts to natural aspect ratio!)
            let clipAspect = min(max(store.aspectRatio(for: item.episode), 1.33), 2.45)
            ZStack(alignment: .topLeading) {
                AVPlayerSurfaceView(player: clipPlayer)
                    .aspectRatio(clipAspect, contentMode: .fit)
                    .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                    .onTapGesture {
                        replayClip(item: item, slow: false)
                    }

                if enUnlocked {
                    HStack(spacing: 8) {
                        Button {
                            enShown.toggle()
                            if !enShown { zhShown = false }
                        } label: {
                            Text("英")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(enShown ? .white.opacity(0.8) : .white.opacity(0.4))
                        }
                        if zhUnlocked {
                            Button {
                                zhShown.toggle()
                                if zhShown { enShown = true }
                            } label: {
                                Text("中")
                                    .font(.caption2.weight(.semibold))
                                    .foregroundStyle(zhShown ? EPTheme.subtitleZh : .white.opacity(0.4))
                            }
                        }
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .padding(6)
                }
            }

            // Clip controls: Replay | 0.75x Slow | Context | Speed
            HStack(spacing: 8) {
                Button {
                    replayClip(item: item, slow: false)
                } label: {
                    Label("重播", systemImage: "arrow.counterclockwise")
                        .font(.caption.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(EPTheme.primary, in: RoundedRectangle(cornerRadius: 10))
                        .foregroundStyle(.white)
                }
                .buttonStyle(.plain)

                Button {
                    replayClip(item: item, slow: true)
                } label: {
                    Label("0.75x 慢听", systemImage: "tortoise.fill")
                        .font(.caption.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 10))
                        .foregroundStyle(EPTheme.textPrimary)
                }
                .buttonStyle(.plain)

                Button {
                    useContext.toggle()
                    playClip(item: item, fromReplay: false)
                } label: {
                    Text(useContext ? "听核心句" : "多听上下文")
                        .font(.caption.weight(.semibold))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 10)
                        .background(useContext ? EPTheme.gold.opacity(0.22) : EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 10))
                        .foregroundStyle(useContext ? EPTheme.gold : EPTheme.textPrimary)
                }
                .buttonStyle(.plain)
            }

            // Progressive unlock status & revealed hint
            VStack(alignment: .leading, spacing: 6) {
                if !enUnlocked {
                    Text("60 秒内盲听 \(min(listenTimes.count, 3))/3 遍 · 第 4 遍自动显示英文")
                        .font(.caption2)
                        .foregroundStyle(EPTheme.textSecondary)
                } else {
                    if enShown {
                        Text(item.sentence.textEn)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(EPTheme.subtitleEn)
                    }
                    if zhShown {
                        Text(item.sentence.textZh)
                            .font(.caption)
                            .foregroundStyle(EPTheme.subtitleZh)
                    } else if !zhUnlocked {
                        Text("带着英文字幕再重播 1 遍将自动显示中文")
                            .font(.caption2)
                            .foregroundStyle(EPTheme.textSecondary)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(11)
            .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 12))

            // Question interaction area
            switch item.questionType {
            case .listen:
                listenQuestionArea(item: item)
            case .cloze:
                clozeQuestionArea(item: item)
            case .order:
                orderQuestionArea(item: item)
            }

            // Immediate Feedback + Next
            if let isCorrect = answeredCorrectly {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Image(systemName: isCorrect ? "checkmark.circle.fill" : "xmark.circle.fill")
                        Text(isCorrect ? "答对了 +10 XP" : "差一点，记住这句")
                            .font(.headline)
                    }
                    .foregroundStyle(isCorrect ? EPTheme.green : EPTheme.red)

                    Text(item.sentence.textEn)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(EPTheme.textPrimary)
                    Text(item.sentence.textZh)
                        .font(.caption)
                        .foregroundStyle(EPTheme.subtitleZh)

                    Button {
                        nextQuestion()
                    } label: {
                        Text(currentIdx + 1 < session.count ? "下一题" : "查看本局总结")
                            .font(.headline)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 12)
                            .background(isCorrect ? EPTheme.green : EPTheme.primary, in: RoundedRectangle(cornerRadius: 12))
                            .foregroundStyle(.white)
                    }
                    .buttonStyle(.plain)
                    .padding(.top, 4)
                }
                .padding(14)
                .background((isCorrect ? EPTheme.green : EPTheme.red).opacity(0.14), in: RoundedRectangle(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke((isCorrect ? EPTheme.green : EPTheme.red).opacity(0.45), lineWidth: 1))
            }
        }
    }

    private func listenQuestionArea(item: TrainingItem) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("哪一句是你刚刚听到的？")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(EPTheme.textPrimary)

            ForEach(clipChoices, id: \.self) { choice in
                let isSelected = selectedOption == choice
                let isRight = choice == item.sentence.textEn
                let bg: Color = {
                    if answeredCorrectly != nil {
                        if isRight { return EPTheme.green.opacity(0.24) }
                        if isSelected { return EPTheme.red.opacity(0.24) }
                    }
                    return EPTheme.card
                }()
                Button {
                    guard answeredCorrectly == nil else { return }
                    selectedOption = choice
                    grade(item: item, isCorrect: isRight)
                } label: {
                    Text(choice)
                        .font(.subheadline)
                        .foregroundStyle(EPTheme.textPrimary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(14)
                        .background(bg, in: RoundedRectangle(cornerRadius: 12))
                        .overlay(RoundedRectangle(cornerRadius: 12).stroke(EPTheme.border, lineWidth: 1))
                }
                .buttonStyle(.plain)
            }
        }
    }

    private func clozeQuestionArea(item: TrainingItem) -> some View {
        let masked = item.sentence.textEn.replacingOccurrences(
            of: clozeTarget,
            with: " ______ ",
            options: [.caseInsensitive]
        )
        return VStack(alignment: .leading, spacing: 12) {
            Text("补全你听到的关键词")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(EPTheme.textPrimary)

            Text(masked)
                .font(.body.weight(.medium))
                .foregroundStyle(EPTheme.subtitleEn)
                .padding(14)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 12))

            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 10) {
                ForEach(clipChoices, id: \.self) { word in
                    let isRight = RecommenderEngine.normalizedComparable(word) == RecommenderEngine.normalizedComparable(clozeTarget)
                    let isSelected = selectedOption == word
                    let bg: Color = {
                        if answeredCorrectly != nil {
                            if isRight { return EPTheme.green.opacity(0.24) }
                            if isSelected { return EPTheme.red.opacity(0.24) }
                        }
                        return EPTheme.card
                    }()
                    Button {
                        guard answeredCorrectly == nil else { return }
                        selectedOption = word
                        grade(item: item, isCorrect: isRight)
                    } label: {
                        Text(word)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(EPTheme.textPrimary)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 13)
                            .background(bg, in: RoundedRectangle(cornerRadius: 12))
                            .overlay(RoundedRectangle(cornerRadius: 12).stroke(EPTheme.border, lineWidth: 1))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    private func orderQuestionArea(item: TrainingItem) -> some View {
        let expectedTokens = item.sentence.textEn.split(separator: " ").map(String.init)
        return VStack(alignment: .leading, spacing: 12) {
            Text("按听到的顺序拼出原句")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(EPTheme.textPrimary)

            // Selected tokens box
            FlowLayout(spacing: 8) {
                ForEach(orderPicked, id: \.id) { tok in
                    Button {
                        guard answeredCorrectly == nil else { return }
                        orderPicked.removeAll { $0.id == tok.id }
                    } label: {
                        Text(tok.word)
                            .font(.subheadline.weight(.semibold))
                            .padding(.horizontal, 11)
                            .padding(.vertical, 7)
                            .background(EPTheme.primary.opacity(0.25), in: RoundedRectangle(cornerRadius: 9))
                            .foregroundStyle(EPTheme.textPrimary)
                    }
                    .buttonStyle(.plain)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 54, alignment: .leading)
            .padding(10)
            .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 12))

            // Word bank
            FlowLayout(spacing: 8) {
                ForEach(orderBank, id: \.id) { tok in
                    let used = orderPicked.contains { $0.id == tok.id }
                    Button {
                        guard answeredCorrectly == nil && !used else { return }
                        orderPicked.append(tok)
                    } label: {
                        Text(tok.word)
                            .font(.subheadline)
                            .padding(.horizontal, 11)
                            .padding(.vertical, 7)
                            .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 9))
                            .overlay(RoundedRectangle(cornerRadius: 9).stroke(EPTheme.border, lineWidth: 1))
                            .foregroundStyle(used ? EPTheme.textSecondary.opacity(0.3) : EPTheme.textPrimary)
                    }
                    .buttonStyle(.plain)
                    .disabled(used)
                }
            }

            if answeredCorrectly == nil {
                Button {
                    let submitted = orderPicked.map { RecommenderEngine.normalizedComparable($0.word) }
                    let expected = expectedTokens.map { RecommenderEngine.normalizedComparable($0) }
                    grade(item: item, isCorrect: submitted == expected)
                } label: {
                    Text("检查答案")
                        .font(.headline)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(orderPicked.count == expectedTokens.count ? EPTheme.green : EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 12))
                        .foregroundStyle(orderPicked.count == expectedTokens.count ? .white : EPTheme.textSecondary)
                }
                .buttonStyle(.plain)
                .disabled(orderPicked.count != expectedTokens.count)
            }
        }
    }

    // MARK: - Complete

    private func completeCard(pool: PoolManifest) -> some View {
        VStack(spacing: 18) {
            Image(systemName: "trophy.fill")
                .font(.system(size: 52))
                .foregroundStyle(EPTheme.gold)
            Text("把听过的内容变扎实")
                .font(.title2.bold())
                .foregroundStyle(EPTheme.textPrimary)
            Text("本局答对 \(correctCount) / \(session.count) 题 · 累计 \(store.state.trainingStats.xp) XP · 连续 \(store.state.trainingStats.streak) 天")
                .font(.subheadline)
                .foregroundStyle(EPTheme.textSecondary)
                .multilineTextAlignment(.center)

            Button {
                startSession(pool: pool)
            } label: {
                Text("再来一局")
                    .font(.headline)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 14)
                    .background(EPTheme.green, in: RoundedRectangle(cornerRadius: 14))
                    .foregroundStyle(.white)
            }
            .buttonStyle(.plain)
        }
        .padding(24)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 20))
    }

    // MARK: - Session Logic

    private func startSession(pool: PoolManifest) {
        let playablePools = store.pools.filter { p in p.episodes.contains { store.hasLocalVideo(for: $0, in: p.id) } }
        session = RecommenderEngine.buildGlobalTrainingSession(
            pools: playablePools.isEmpty ? store.pools : playablePools,
            state: store.state,
            count: 5
        )
        guard !session.isEmpty else { return }
        currentIdx = 0
        hearts = 3
        correctCount = 0
        phase = .question
        setupCurrentQuestion(pool: pool)
    }

    private func setupCurrentQuestion(pool: PoolManifest) {
        guard session.indices.contains(currentIdx) else { return }
        let item = session[currentIdx]
        answeredCorrectly = nil
        selectedOption = nil
        useContext = false
        speed = 1.0
        listenTimes = []
        enUnlocked = false
        enShown = false
        zhUnlocked = false
        zhShown = false

        // Build choices from item's own show (or all shows)
        let itemPool = store.pools.first(where: { $0.id == item.poolId }) ?? pool
        let allPoolSents = itemPool.episodes.flatMap(\.sentences).filter { !$0.autoShow && $0.textEn != item.sentence.textEn && $0.textEn.split(separator: " ").count >= 4 }
        switch item.questionType {
        case .listen:
            let distractors = allPoolSents.shuffled().prefix(2).map(\.textEn)
            clipChoices = ([item.sentence.textEn] + distractors).shuffled()
        case .cloze:
            clozeTarget = RecommenderEngine.clozeWord(in: item.sentence.textEn)
            var seen = Set([RecommenderEngine.normalizedComparable(clozeTarget)])
            var dist: [String] = []
            for s in allPoolSents.shuffled() {
                let w = RecommenderEngine.clozeWord(in: s.textEn)
                let norm = RecommenderEngine.normalizedComparable(w)
                if !norm.isEmpty && seen.insert(norm).inserted {
                    dist.append(w)
                }
                if dist.count >= 3 { break }
            }
            clipChoices = ([clozeTarget] + dist).shuffled()
        case .order:
            let tokens = item.sentence.textEn.split(separator: " ").map(String.init)
            orderPicked = []
            orderBank = tokens.enumerated().map { (id: $0.offset, word: $0.element) }.shuffled()
        }

        playClip(item: item, fromReplay: false)
    }

    private func replayClip(item: TrainingItem, slow: Bool) {
        speed = slow ? 0.75 : 1.0
        recordListen(fromReplay: true)
        playClip(item: item, fromReplay: true)
    }

    private func playClip(item: TrainingItem, fromReplay: Bool) {
        let url = store.videoURL(for: item.episode, in: item.poolId)
        guard FileManager.default.fileExists(atPath: url.path) else { return }

        stopClipPlayer()
        let startSec = useContext ? item.contextStartSec : max(0, item.sentence.start - 0.15)
        let endSec = useContext ? item.contextEndSec : item.sentence.end + 0.25

        let avItem = AVPlayerItem(url: url)
        clipPlayer.replaceCurrentItem(with: avItem)
        let cmStart = CMTime(seconds: startSec, preferredTimescale: 600)
        clipPlayer.seek(to: cmStart, toleranceBefore: .zero, toleranceAfter: .zero) { _ in
            Task { @MainActor in
                clipPlayer.playImmediately(atRate: speed)
            }
        }

        clipTimeObserver = clipPlayer.addPeriodicTimeObserver(
            forInterval: CMTime(seconds: 0.05, preferredTimescale: 600),
            queue: .main
        ) { time in
            if time.seconds >= endSec {
                clipPlayer.pause()
                if !fromReplay && listenTimes.isEmpty {
                    recordListen(fromReplay: false)
                }
            }
        }
    }

    private func recordListen(fromReplay: Bool) {
        let now = Date()
        if fromReplay && now.timeIntervalSince(lastReplayAt) < 0.15 { return }
        lastReplayAt = now
        listenTimes = listenTimes.filter { now.timeIntervalSince($0) <= 60.0 }
        listenTimes.append(now)

        if !enUnlocked && listenTimes.count >= 4 {
            enUnlocked = true
            enShown = true
        } else if enUnlocked && enShown && !zhUnlocked {
            zhUnlocked = true
            zhShown = true
        }
    }

    private func stopClipPlayer() {
        if let obs = clipTimeObserver {
            clipPlayer.removeTimeObserver(obs)
            clipTimeObserver = nil
        }
        clipPlayer.pause()
    }

    private func grade(item: TrainingItem, isCorrect: Bool) {
        answeredCorrectly = isCorrect
        if isCorrect {
            correctCount += 1
        } else {
            hearts = max(0, hearts - 1)
        }
        store.recordTrainingGrade(item: item, isCorrect: isCorrect)
    }

    private func nextQuestion() {
        stopClipPlayer()
        if currentIdx + 1 < session.count {
            currentIdx += 1
            if let pool {
                setupCurrentQuestion(pool: pool)
            }
        } else {
            store.recordTrainingSessionComplete()
            phase = .complete
        }
    }
}

/// Simple wrapping FlowLayout for word-order tokens
struct FlowLayout: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let maxW = proposal.width ?? 320
        var x: CGFloat = 0
        var y: CGFloat = 0
        var rowH: CGFloat = 0
        for sub in subviews {
            let sz = sub.sizeThatFits(.unspecified)
            if x + sz.width > maxW && x > 0 {
                x = 0
                y += rowH + spacing
                rowH = 0
            }
            x += sz.width + spacing
            rowH = max(rowH, sz.height)
        }
        return CGSize(width: maxW, height: y + rowH)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX
        var y = bounds.minY
        var rowH: CGFloat = 0
        for sub in subviews {
            let sz = sub.sizeThatFits(.unspecified)
            if x + sz.width > bounds.maxX && x > bounds.minX {
                x = bounds.minX
                y += rowH + spacing
                rowH = 0
            }
            sub.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(sz))
            x += sz.width + spacing
            rowH = max(rowH, sz.height)
        }
    }
}
