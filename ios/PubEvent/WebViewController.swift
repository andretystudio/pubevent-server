import UIKit
import WebKit

/// Main iOS WKWebView controller connecting directly to the PubEvent server
/// so the iOS app stays completely in sync with the browser and Android app.
class WebViewController: UIViewController, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {

    private let prefsKeyRemoteUrl = "pubevent_remote_url"
    private let defaultServerUrl = "https://rascal-bullseye-sports.ngrok-free.dev"
    private let fallbackServerUrls = [
        "https://rascal-bullseye-sports.ngrok-free.dev",
        "http://192.168.18.7:8899",
        "http://Publisher-Photosport:8899",
        "http://192.168.137.1:8899"
    ]

    private var webView: WKWebView!
    private var refreshControl: UIRefreshControl!
    private var isShowingErrorPage = false
    private var autoDiscoveryTried = false

    override var preferredStatusBarStyle: UIStatusBarStyle {
        return .lightContent
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 11/255, green: 17/255, blue: 32/255, alpha: 1)

        let topSafeFill = UIView()
        topSafeFill.backgroundColor = UIColor(red: 4/255, green: 120/255, blue: 87/255, alpha: 1)
        topSafeFill.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(topSafeFill)

        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        config.defaultWebpagePreferences.allowsContentJavaScript = true

        let bridgeJs = """
        window.PubEventNative = {
          copyText: function(text) {
            window.webkit.messageHandlers.PubEventNative.postMessage({ action: 'copyText', text: String(text || '') });
          },
          printPage: function() {
            window.webkit.messageHandlers.PubEventNative.postMessage({ action: 'printPage' });
          },
          savePng: function(filename, dataUrl) {
            window.webkit.messageHandlers.PubEventNative.postMessage({ action: 'savePng', filename: String(filename || 'pubevent.png'), dataUrl: String(dataUrl || '') });
          },
          reloadServer: function() {
            window.webkit.messageHandlers.PubEventNative.postMessage({ action: 'reloadServer' });
          },
          connectToUrl: function(url) {
            window.webkit.messageHandlers.PubEventNative.postMessage({ action: 'connectToUrl', url: String(url || '') });
          },
          openConnectionDialog: function() {
            window.webkit.messageHandlers.PubEventNative.postMessage({ action: 'openConnectionDialog' });
          }
        };
        """
        let userScript = WKUserScript(source: bridgeJs, injectionTime: .atDocumentStart, forMainFrameOnly: false)
        config.userContentController.addUserScript(userScript)
        config.userContentController.add(self, name: "PubEventNative")

        webView = WKWebView(frame: .zero, configuration: config)
        webView.translatesAutoresizingMaskIntoConstraints = false
        webView.customUserAgent = "PubEventiOS/1.0 (iPhone Mobile)"
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true
        webView.isOpaque = false
        webView.backgroundColor = UIColor(red: 11/255, green: 17/255, blue: 32/255, alpha: 1)
        webView.scrollView.backgroundColor = UIColor(red: 11/255, green: 17/255, blue: 32/255, alpha: 1)

        refreshControl = UIRefreshControl()
        refreshControl.tintColor = UIColor(red: 16/255, green: 185/255, blue: 129/255, alpha: 1)
        refreshControl.addTarget(self, action: #selector(handlePullRefresh), for: .valueChanged)
        webView.scrollView.refreshControl = refreshControl

        view.addSubview(webView)

        NSLayoutConstraint.activate([
            topSafeFill.topAnchor.constraint(equalTo: view.topAnchor),
            topSafeFill.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            topSafeFill.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            topSafeFill.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),

            webView.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            webView.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor),
            webView.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor)
        ])

        loadConfiguredTarget()
    }

    private func getServerUrl() -> String {
        let saved = UserDefaults.standard.string(forKey: prefsKeyRemoteUrl)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return saved.isEmpty ? defaultServerUrl : saved
    }

    private func loadRequestWithHeaders(_ url: URL) {
        var req = URLRequest(url: url, cachePolicy: .reloadRevalidatingCacheData, timeoutInterval: 15)
        req.setValue("true", forHTTPHeaderField: "ngrok-skip-browser-warning")
        webView.load(req)
    }

    private func loadConfiguredTarget() {
        isShowingErrorPage = false
        guard let url = URL(string: getServerUrl()) else {
            showServerErrorPage(failedUrl: getServerUrl())
            return
        }
        loadRequestWithHeaders(url)
    }

    @objc private func handlePullRefresh() {
        if isShowingErrorPage || webView.url == nil {
            loadConfiguredTarget()
        } else {
            webView.reload()
        }
    }

    private func handleLoadFailure(failedUrl: String) {
        if !autoDiscoveryTried {
            autoDiscoveryTried = true
            tryAutoDiscoverServer(failedUrl: failedUrl)
        } else {
            showServerErrorPage(failedUrl: failedUrl)
        }
    }

    private func tryAutoDiscoverServer(failedUrl: String) {
        let current = getServerUrl().lowercased()
        let candidates = fallbackServerUrls.filter { $0.lowercased() != current }
        let group = DispatchGroup()
        let lock = NSLock()
        var foundUrl: String? = nil

        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 1.5
        cfg.timeoutIntervalForResource = 1.5
        let session = URLSession(configuration: cfg)

        for candidate in candidates {
            guard let url = URL(string: candidate + "/api/network-info") else { continue }
            group.enter()
            var req = URLRequest(url: url)
            req.setValue("true", forHTTPHeaderField: "ngrok-skip-browser-warning")
            session.dataTask(with: req) { data, resp, _ in
                defer { group.leave() }
                if let http = resp as? HTTPURLResponse, http.statusCode == 200,
                   let data = data,
                   let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                    let pub = (json["public_url"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                    let resolved = (pub.hasPrefix("https://") || pub.hasPrefix("http://")) ? pub : candidate
                    lock.lock()
                    if foundUrl == nil { foundUrl = resolved }
                    lock.unlock()
                }
            }.resume()
        }

        group.notify(queue: .main) { [weak self] in
            guard let self = self else { return }
            if let found = foundUrl, let reqUrl = URL(string: found) {
                UserDefaults.standard.set(found, forKey: self.prefsKeyRemoteUrl)
                self.isShowingErrorPage = false
                self.loadRequestWithHeaders(reqUrl)
            } else {
                self.showServerErrorPage(failedUrl: failedUrl)
            }
        }
    }

    private func showServerErrorPage(failedUrl: String) {
        isShowingErrorPage = true
        refreshControl.endRefreshing()
        let safeUrl = failedUrl
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
        let html = """
        <!doctype html>
        <html lang="id">
        <head>
          <meta name="viewport" content="width=device-width,initial-scale=1">
          <style>
            body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#0b1120;color:#f1f5f9;text-align:center;}
            .box{max-width:380px;background:#131c31;border:1px solid #253352;border-radius:16px;padding:22px;}
            h2{margin:0 0 8px;color:#34d399;}
            p{font-size:14px;color:#94a3b8;line-height:1.5;}
            code{color:#e2e8f0;background:#1e293b;padding:2px 6px;border-radius:6px;word-break:break-all;}
            button{width:100%;padding:12px;border:none;border-radius:10px;font-weight:700;font-size:14px;cursor:pointer;margin-top:10px;}
            .p{background:#059669;color:#fff;}
            .s{background:#1e293b;color:#f1f5f9;border:1px solid #334155;font-size:13px;padding:10px;}
          </style>
        </head>
        <body>
          <div class="box">
            <h2>Server Belum Terhubung</h2>
            <p>Tidak dapat terhubung ke <code>\(safeUrl)</code>.<br>Pastikan iPhone &amp; PC di jaringan Wi-Fi/LAN/Hotspot yang sama dan server PubEvent aktif di PC.</p>
            <button class="p" onclick="window.PubEventNative.reloadServer()">Coba Hubungkan Lagi</button>
            <button class="s" onclick="window.PubEventNative.connectToUrl('http://Publisher-Photosport.local:8899')">Gunakan mDNS (Publisher-Photosport.local)</button>
            <button class="s" onclick="window.PubEventNative.connectToUrl('http://192.168.137.1:8899')">Gunakan Hotspot PC (192.168.137.1)</button>
            <button class="s" onclick="window.PubEventNative.openConnectionDialog()">Ubah Alamat Server Manual</button>
          </div>
        </body>
        </html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    // MARK: - WKNavigationDelegate

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        refreshControl.endRefreshing()
        if let scheme = webView.url?.scheme, scheme == "http" || scheme == "https" {
            autoDiscoveryTried = false
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let nsErr = error as NSError
        if nsErr.code == NSURLErrorCancelled { return }
        handleLoadFailure(failedUrl: getServerUrl())
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        refreshControl.endRefreshing()
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        if let url = navigationAction.request.url {
            let abs = url.absoluteString
            if abs.hasPrefix("https://wa.me/") || abs.hasPrefix("http://wa.me/")
                || abs.hasPrefix("whatsapp:") || abs.hasPrefix("tel:") || abs.hasPrefix("mailto:") {
                UIApplication.shared.open(url)
                decisionHandler(.cancel)
                return
            }
        }
        decisionHandler(.allow)
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationResponse: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
    ) {
        if let http = navigationResponse.response as? HTTPURLResponse,
           let disp = http.allHeaderFields["Content-Disposition"] as? String,
           disp.lowercased().contains("attachment"),
           let url = http.url {
            decisionHandler(.cancel)
            downloadAndShare(url: url, suggestedFilename: navigationResponse.response.suggestedFilename ?? "pubevent_export.csv")
            return
        }
        decisionHandler(.allow)
    }

    // MARK: - WKScriptMessageHandler

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any],
              let action = body["action"] as? String else { return }

        switch action {
        case "copyText":
            let text = body["text"] as? String ?? ""
            UIPasteboard.general.string = text
        case "printPage":
            let pc = UIPrintInteractionController.shared
            let info = UIPrintInfo(dictionary: nil)
            info.outputType = .general
            info.jobName = "PubEvent Dokumen"
            pc.printInfo = info
            pc.printFormatter = webView.viewPrintFormatter()
            pc.present(animated: true, completionHandler: nil)
        case "savePng":
            let filename = body["filename"] as? String ?? "pubevent.png"
            let dataUrl = body["dataUrl"] as? String ?? ""
            saveAndSharePng(filename: filename, dataUrl: dataUrl)
        case "reloadServer":
            autoDiscoveryTried = false
            loadConfiguredTarget()
        case "connectToUrl":
            let targetUrl = (body["url"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !targetUrl.isEmpty {
                UserDefaults.standard.set(targetUrl, forKey: prefsKeyRemoteUrl)
            }
            autoDiscoveryTried = false
            loadConfiguredTarget()
        case "openConnectionDialog":
            showConnectionDialog()
        default:
            break
        }
    }

    // MARK: - WKUIDelegate (JS alert / confirm / prompt)

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = UIAlertController(title: "PubEvent", message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler() })
        present(alert, animated: true)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = UIAlertController(title: "Konfirmasi", message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "Batal", style: .cancel) { _ in completionHandler(false) })
        alert.addAction(UIAlertAction(title: "Ya", style: .default) { _ in completionHandler(true) })
        present(alert, animated: true)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptTextInputPanelWithPrompt prompt: String,
        defaultText: String?,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (String?) -> Void
    ) {
        let alert = UIAlertController(title: "PubEvent", message: prompt, preferredStyle: .alert)
        alert.addTextField { tf in tf.text = defaultText }
        alert.addAction(UIAlertAction(title: "Batal", style: .cancel) { _ in completionHandler(nil) })
        alert.addAction(UIAlertAction(title: "OK", style: .default) { _ in
            completionHandler(alert.textFields?.first?.text)
        })
        present(alert, animated: true)
    }

    // MARK: - Native Helpers

    private func showConnectionDialog() {
        let alert = UIAlertController(
            title: "Alamat Server PubEvent",
            message: "Aplikasi iOS terhubung ke server PubEvent agar data sinkron dengan browser & Android.",
            preferredStyle: .alert
        )
        alert.addTextField { tf in
            tf.placeholder = self.defaultServerUrl
            tf.text = self.getServerUrl()
            tf.keyboardType = .URL
            tf.autocapitalizationType = .none
            tf.autocorrectionType = .no
        }
        alert.addAction(UIAlertAction(title: "Batal", style: .cancel))
        alert.addAction(UIAlertAction(title: "Hubungkan", style: .default) { _ in
            var newUrl = alert.textFields?.first?.text?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if newUrl.isEmpty { newUrl = self.defaultServerUrl }
            if !newUrl.hasPrefix("http://") && !newUrl.hasPrefix("https://") {
                newUrl = "http://" + newUrl
            }
            UserDefaults.standard.set(newUrl, forKey: self.prefsKeyRemoteUrl)
            self.loadConfiguredTarget()
        })
        present(alert, animated: true)
    }

    private func saveAndSharePng(filename: String, dataUrl: String) {
        let base64Str: String
        if let comma = dataUrl.firstIndex(of: ",") {
            base64Str = String(dataUrl[dataUrl.index(after: comma)...])
        } else {
            base64Str = dataUrl
        }
        guard let data = Data(base64Encoded: base64Str, options: .ignoreUnknownCharacters) else { return }
        let safeName = filename.isEmpty ? "pubevent.png" : filename
        let tmpUrl = FileManager.default.temporaryDirectory.appendingPathComponent(safeName)
        do {
            try data.write(to: tmpUrl, options: .atomic)
            presentShareSheet(items: [tmpUrl])
        } catch {
            // Ignore write failures silently
        }
    }

    private func downloadAndShare(url: URL, suggestedFilename: String) {
        URLSession.shared.dataTask(with: url) { [weak self] data, _, _ in
            guard let self = self, let data = data else { return }
            let tmpUrl = FileManager.default.temporaryDirectory.appendingPathComponent(suggestedFilename)
            try? data.write(to: tmpUrl, options: .atomic)
            DispatchQueue.main.async {
                self.presentShareSheet(items: [tmpUrl])
            }
        }.resume()
    }

    private func presentShareSheet(items: [Any]) {
        let vc = UIActivityViewController(activityItems: items, applicationActivities: nil)
        if let pop = vc.popoverPresentationController {
            pop.sourceView = view
            pop.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.midY, width: 0, height: 0)
            pop.permittedArrowDirections = []
        }
        present(vc, animated: true)
    }
}


