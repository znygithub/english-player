import Foundation
import Network

/// Zero-dependency native Swift LAN HTTP + Bonjour (`_englishplayer._tcp`) Sync Server.
/// Runs inside `English Player.app` on port 18765 (~0% idle CPU) so iOS can automatically discover
/// the Mac on home Wi-Fi every night at 23:30 (or on demand) and perform idempotent CRDT two-way sync.
final class MacLANSyncServer {
    static let defaultPort: UInt16 = 18765
    static let bonjourType = "_englishplayer._tcp"

    private let port: UInt16
    private let mergeHandler: @MainActor (AppLearningState) -> AppLearningState
    private let queue = DispatchQueue(label: "com.english-player.lan-sync-server", qos: .utility)
    private var listener: NWListener? = nil

    init(
        port: UInt16 = MacLANSyncServer.defaultPort,
        mergeHandler: @escaping @MainActor (AppLearningState) -> AppLearningState
    ) {
        self.port = port
        self.mergeHandler = mergeHandler
    }

    func start() {
        stop()
        do {
            let params = NWParameters.tcp
            params.allowLocalEndpointReuse = true
            guard let nwPort = NWEndpoint.Port(rawValue: port) else { return }
            let listener = try NWListener(using: params, on: nwPort)
            listener.service = NWListener.Service(name: "EnglishPlayerMac", type: Self.bonjourType)
            listener.newConnectionHandler = { [weak self] conn in
                self?.handleConnection(conn)
            }
            listener.stateUpdateHandler = { state in
                if case .failed = state {
                    // Port might be momentarily occupied during restart; ignore gracefully.
                }
            }
            listener.start(queue: queue)
            self.listener = listener
        } catch {
            // Non-fatal: app keeps working offline even if port bind fails
        }
    }

    func stop() {
        listener?.cancel()
        listener = nil
    }

    private func handleConnection(_ conn: NWConnection) {
        conn.start(queue: queue)
        receiveHTTPRequest(conn: conn, buffer: Data())
    }

    private func receiveHTTPRequest(conn: NWConnection, buffer: Data) {
        conn.receive(minimumIncompleteLength: 1, maximumLength: 262_144) { [weak self] data, _, isComplete, error in
            guard let self else {
                conn.cancel()
                return
            }
            var acc = buffer
            if let data, !data.isEmpty {
                acc.append(data)
            }

            let sep = Data("\r\n\r\n".utf8)
            if let headerRange = acc.range(of: sep) {
                let headerData = acc[acc.startIndex..<headerRange.lowerBound]
                let bodyStart = headerRange.upperBound
                let headerStr = String(data: headerData, encoding: .utf8) ?? ""
                let contentLength = Self.parseContentLength(headerStr)
                let currentBodyCount = acc.count - bodyStart

                if currentBodyCount >= contentLength {
                    let bodyData = acc.subdata(in: bodyStart..<(bodyStart + contentLength))
                    self.dispatchHTTPRequest(conn: conn, headerStr: headerStr, body: bodyData)
                    return
                }
            }

            if isComplete || error != nil || acc.count > 16 * 1024 * 1024 {
                conn.cancel()
                return
            }
            self.receiveHTTPRequest(conn: conn, buffer: acc)
        }
    }

    private static func parseContentLength(_ headerStr: String) -> Int {
        for line in headerStr.components(separatedBy: "\r\n") {
            let lower = line.lowercased()
            if lower.hasPrefix("content-length:") {
                let raw = line.dropFirst("content-length:".count).trimmingCharacters(in: .whitespaces)
                return Int(raw) ?? 0
            }
        }
        return 0
    }

    private func dispatchHTTPRequest(conn: NWConnection, headerStr: String, body: Data) {
        let firstLine = headerStr.components(separatedBy: "\r\n").first ?? ""
        let parts = firstLine.split(separator: " ")
        let method = parts.count > 0 ? String(parts[0]).uppercased() : "GET"
        let path = parts.count > 1 ? String(parts[1]) : "/"

        if method == "GET" && (path == "/api/sync/health" || path == "/") {
            let payload = Data("{\"ok\":true,\"service\":\"english-player-mac\",\"port\":\(port)}".utf8)
            sendHTTPResponse(conn: conn, status: "200 OK", body: payload)
            return
        }

        if method == "POST" && path == "/api/sync/state" {
            let decoder = JSONDecoder()
            decoder.dateDecodingStrategy = .iso8601
            guard let remoteState = try? decoder.decode(AppLearningState.self, from: body) else {
                let err = Data("{\"ok\":false,\"error\":\"invalid_state_json\"}".utf8)
                sendHTTPResponse(conn: conn, status: "400 Bad Request", body: err)
                return
            }

            Task { @MainActor [weak self] in
                guard let self else {
                    conn.cancel()
                    return
                }
                let merged = self.mergeHandler(remoteState)
                let encoder = JSONEncoder()
                encoder.dateEncodingStrategy = .iso8601
                let responseBody = (try? encoder.encode(merged)) ?? Data("{}".utf8)
                self.queue.async {
                    self.sendHTTPResponse(conn: conn, status: "200 OK", body: responseBody)
                }
            }
            return
        }

        let notFound = Data("{\"ok\":false,\"error\":\"not_found\"}".utf8)
        sendHTTPResponse(conn: conn, status: "404 Not Found", body: notFound)
    }

    private func sendHTTPResponse(conn: NWConnection, status: String, body: Data) {
        let header =
            "HTTP/1.1 \(status)\r\n" +
            "Content-Type: application/json; charset=utf-8\r\n" +
            "Content-Length: \(body.count)\r\n" +
            "Connection: close\r\n\r\n"
        var out = Data(header.utf8)
        out.append(body)
        conn.send(content: out, completion: .contentProcessed { _ in
            conn.cancel()
        })
    }
}
