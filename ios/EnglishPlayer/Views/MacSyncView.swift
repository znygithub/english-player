import SwiftUI

struct MacSyncView: View {
    @EnvironmentObject var store: LibraryStore

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    localLibraryCard
                    macConnectCard
                    if !store.remotePools.isEmpty {
                        remotePoolsSection
                    }
                    howToCard
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 30)
            }
            .background(EPTheme.canvas.ignoresSafeArea())
            .navigationTitle("连接电脑")
            .navigationBarTitleDisplayMode(.large)
        }
    }

    private var localLibraryCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Label("本机离线资源库", systemImage: "internaldrive.fill")
                    .font(.headline)
                    .foregroundStyle(EPTheme.textPrimary)
                Spacer()
                Button("重新扫描") {
                    store.scanLocalLibrary()
                }
                .font(.caption.weight(.semibold))
                .foregroundStyle(EPTheme.primary)
            }

            if store.pools.isEmpty {
                Text("暂无离线剧集。下方连接 Mac 即可一键同步，或用 USB 拷贝到 App 的 Library 目录。")
                    .font(.caption)
                    .foregroundStyle(EPTheme.textSecondary)
            } else {
                ForEach(store.pools) { pool in
                    let bytes = store.localStorageBytes(for: pool.id)
                    let readyCount = pool.episodes.filter { store.hasLocalVideo(for: $0, in: pool.id) }.count
                    HStack {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(pool.titleZh)
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(EPTheme.textPrimary)
                            Text("\(readyCount)/\(pool.episodes.count) 集已离线 · \(pool.episodes.reduce(0) { $0 + $1.sentenceCount }) 句 · 占用 \(TimeFmt.bytesHuman(bytes))")
                                .font(.caption)
                                .foregroundStyle(EPTheme.textSecondary)
                        }
                        Spacer()
                        Image(systemName: "checkmark.circle.fill")
                            .foregroundStyle(EPTheme.green)
                    }
                    .padding(12)
                    .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 12))
                }
            }
        }
        .padding(16)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(EPTheme.border, lineWidth: 1))
    }

    private var macConnectCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Label("局域网自动双向同步", systemImage: "arrow.triangle.2.circlepath.circle.fill")
                    .font(.headline)
                    .foregroundStyle(EPTheme.textPrimary)
                Spacer()
                Text("每晚 23:30")
                    .font(.caption.weight(.semibold))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(EPTheme.green.opacity(0.18), in: Capsule())
                    .foregroundStyle(EPTheme.green)
            }

            Text("同一 Wi-Fi 下自动通过 Bonjour 发现 Mac（端口 18765），双向合并每日时长、未看字幕/总句数、每集看字幕%、观看进度与重要标记，不会重复累加。")
                .font(.caption)
                .foregroundStyle(EPTheme.textSecondary)

            if let lastSync = store.state.lastSyncedAt {
                Text("上次同步：\(lastSync.formatted(date: .abbreviated, time: .shortened))")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(EPTheme.green)
            }

            TextField("http://192.168.1.3:18765", text: $store.state.macServerURL)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .keyboardType(.URL)
                .padding(12)
                .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 10))
                .foregroundStyle(EPTheme.textPrimary)
                .onSubmit {
                    store.saveState()
                    Task { _ = await store.syncBidirectionalWithMac(silent: false) }
                }

            HStack(spacing: 10) {
                Button {
                    store.saveState()
                    Task { _ = await store.syncBidirectionalWithMac(silent: false) }
                } label: {
                    HStack(spacing: 6) {
                        if store.isSyncing { ProgressView().tint(.white) }
                        Text("立即与 Mac 双向同步")
                            .font(.subheadline.weight(.semibold))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 12)
                    .background(EPTheme.primary, in: RoundedRectangle(cornerRadius: 11))
                    .foregroundStyle(.white)
                }
                .buttonStyle(.plain)
                .disabled(store.isSyncing)

                Button {
                    store.saveState()
                    Task { await store.fetchRemotePools() }
                } label: {
                    Text("拉取剧集")
                        .font(.subheadline.weight(.semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 12)
                        .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 11))
                        .foregroundStyle(EPTheme.textPrimary)
                }
                .buttonStyle(.plain)
                .disabled(store.isSyncing)
            }

            if !store.syncStatusMessage.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    Text(store.syncStatusMessage)
                        .font(.caption)
                        .foregroundStyle(EPTheme.textSecondary)
                    if store.isSyncing && store.downloadProgress > 0 {
                        ProgressView(value: store.downloadProgress)
                            .tint(EPTheme.green)
                    }
                }
            }
        }
        .padding(16)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(EPTheme.border, lineWidth: 1))
    }

    private var remotePoolsSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Mac 上的可用资源池")
                .font(.headline)
                .foregroundStyle(EPTheme.textPrimary)

            ForEach(store.remotePools) { rp in
                HStack {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(rp.titleZh)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(EPTheme.textPrimary)
                        Text("\(rp.availableEpisodes)/\(rp.episodeCount) 集 · \(rp.totalSentences) 句 · \(TimeFmt.bytesHuman(rp.totalBytes))")
                            .font(.caption)
                            .foregroundStyle(EPTheme.textSecondary)
                    }
                    Spacer()
                    Button("下载到手机") {
                        Task { await store.downloadPoolFromMac(poolId: rp.id) }
                    }
                    .font(.caption.bold())
                    .padding(.horizontal, 12)
                    .padding(.vertical, 7)
                    .background(EPTheme.green, in: Capsule())
                    .foregroundStyle(.white)
                    .disabled(store.isSyncing)
                }
                .padding(12)
                .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(EPTheme.border, lineWidth: 1))
            }
        }
    }

    private var howToCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Mac 端开启局域网传片方法")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(EPTheme.textPrimary)
            Text("默认安全策略下 Mac 仅监听本机 127.0.0.1；需要用 Wi-Fi 传新剧集时，在 Mac 终端运行：")
                .font(.caption)
                .foregroundStyle(EPTheme.textSecondary)
            Text("cd ~/english-player && python3 tools/dashboard.py --host 0.0.0.0 --no-open")
                .font(.caption.monospaced())
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 9))
                .foregroundStyle(EPTheme.green)
                .textSelection(.enabled)
        }
        .padding(16)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(EPTheme.border, lineWidth: 1))
    }
}
