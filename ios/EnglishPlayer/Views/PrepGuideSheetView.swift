import SwiftUI
import WebKit

struct PrepHTMLWebView: UIViewRepresentable {
    let fileURL: URL

    final class Coordinator {
        var loadedURL: URL? = nil
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        let webView = WKWebView(frame: .zero, configuration: config)
        webView.isOpaque = false
        webView.backgroundColor = UIColor(red: 0.043, green: 0.055, blue: 0.078, alpha: 1.0)
        webView.scrollView.backgroundColor = UIColor(red: 0.043, green: 0.055, blue: 0.078, alpha: 1.0)
        loadIfNeeded(into: webView, coordinator: context.coordinator)
        return webView
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {
        loadIfNeeded(into: uiView, coordinator: context.coordinator)
    }

    private func loadIfNeeded(into webView: WKWebView, coordinator: Coordinator) {
        guard coordinator.loadedURL != fileURL else { return }
        coordinator.loadedURL = fileURL
        if let html = try? String(contentsOf: fileURL, encoding: .utf8) {
            webView.loadHTMLString(html, baseURL: fileURL.deletingLastPathComponent())
        } else {
            webView.loadFileURL(fileURL, allowingReadAccessTo: fileURL.deletingLastPathComponent())
        }
    }
}

struct PrepGuideRequest: Identifiable, Hashable {
    let poolId: String
    let episode: EpisodeManifest
    let fileURL: URL
    var id: String { "\(poolId):\(episode.id)" }
}

struct PrepGuideSheetView: View {
    let request: PrepGuideRequest
    let onStartListening: (() -> Void)?

    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            PrepHTMLWebView(fileURL: request.fileURL)
                .ignoresSafeArea(edges: .bottom)
                .background(EPTheme.canvas.ignoresSafeArea())
                .navigationTitle("\(request.episode.code) 听前预习")
                .navigationBarTitleDisplayMode(.inline)
                .toolbarBackground(EPTheme.canvas, for: .navigationBar)
                .toolbarBackground(.visible, for: .navigationBar)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("关闭") {
                            dismiss()
                        }
                        .foregroundStyle(EPTheme.textSecondary)
                    }
                    if let onStartListening {
                        ToolbarItem(placement: .topBarTrailing) {
                            Button {
                                dismiss()
                                DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                                    onStartListening()
                                }
                            } label: {
                                Label("开始盲听", systemImage: "play.fill")
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(EPTheme.primary)
                            }
                        }
                    }
                }
        }
        .preferredColorScheme(.dark)
    }
}
