package com.pubevent.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.print.PrintAttributes;
import android.print.PrintDocumentAdapter;
import android.print.PrintManager;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Main Android WebView activity connecting directly to the PubEvent server
 * so the Android app behaves identically to the browser.
 */
public class MainActivity extends Activity {

    static {
        try {
            System.loadLibrary("pubevent_native");
        } catch (UnsatisfiedLinkError ignored) {
        }
    }

    private static native String getNativeArch();

    private static final String PREFS_NAME = "pubevent_prefs";
    private static final String KEY_REMOTE_URL = "remote_url";
    private static final String KEY_URL_VERSION = "remote_url_version";
    private static final int CURRENT_URL_VERSION = 6;
    private static final String DEFAULT_SERVER_URL = "https://pubevent-server-production.up.railway.app";
    private static final String[] FALLBACK_SERVER_URLS = {
        "https://pubevent-server-production.up.railway.app"
    };

    private WebView webView;
    private volatile boolean autoDiscoveryTried = false;
    private ValueCallback<Uri[]> fileChooserCallback;
    private static final int FILE_CHOOSER_REQUEST = 1001;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        LinearLayout rootLayout = new LinearLayout(this);
        rootLayout.setOrientation(LinearLayout.VERTICAL);
        rootLayout.setLayoutParams(new ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT
        ));
        rootLayout.setBackgroundColor(Color.parseColor("#0b1120"));

        final View topBarSpacer = new View(this);
        topBarSpacer.setBackgroundColor(Color.parseColor("#047857"));
        topBarSpacer.setLayoutParams(new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            0
        ));

        webView = new WebView(this);
        webView.setLayoutParams(new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            0,
            1.0f
        ));
        webView.setBackgroundColor(Color.parseColor("#0b1120"));
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        webView.setScrollBarStyle(View.SCROLLBARS_INSIDE_OVERLAY);

        final View bottomBarSpacer = new View(this);
        bottomBarSpacer.setBackgroundColor(Color.parseColor("#0b1120"));
        bottomBarSpacer.setLayoutParams(new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            0
        ));

        rootLayout.addView(topBarSpacer);
        rootLayout.addView(webView);
        rootLayout.addView(bottomBarSpacer);
        setContentView(rootLayout);

        // Keep status/nav bar icons light on dark emerald/slate bars and push WebView below clock bar on Android 15 edge-to-edge
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            WindowInsetsController controller = getWindow().getInsetsController();
            if (controller != null) {
                controller.setSystemBarsAppearance(
                    0,
                    WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
                );
            }
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            int flags = getWindow().getDecorView().getSystemUiVisibility();
            flags &= ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            getWindow().getDecorView().setSystemUiVisibility(flags);
        }

        rootLayout.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
            @Override
            public WindowInsets onApplyWindowInsets(View v, WindowInsets insets) {
                int top;
                int bottom;
                int left;
                int right;
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    Insets sysBars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                    Insets ime = insets.getInsets(WindowInsets.Type.ime());
                    top = sysBars.top;
                    bottom = Math.max(sysBars.bottom, ime.bottom);
                    left = sysBars.left;
                    right = sysBars.right;
                } else {
                    top = insets.getSystemWindowInsetTop();
                    bottom = insets.getSystemWindowInsetBottom();
                    left = insets.getSystemWindowInsetLeft();
                    right = insets.getSystemWindowInsetRight();
                }

                ViewGroup.LayoutParams topLp = topBarSpacer.getLayoutParams();
                if (topLp.height != top) {
                    topLp.height = top;
                    topBarSpacer.setLayoutParams(topLp);
                }
                ViewGroup.LayoutParams botLp = bottomBarSpacer.getLayoutParams();
                if (botLp.height != bottom) {
                    botLp.height = bottom;
                    bottomBarSpacer.setLayoutParams(botLp);
                }
                v.setPadding(left, 0, right, 0);

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    return WindowInsets.CONSUMED;
                }
                return insets.consumeSystemWindowInsets();
            }
        });
        rootLayout.requestApplyInsets();

        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setDatabaseEnabled(true);
        ws.setAllowFileAccess(true);
        ws.setUseWideViewPort(true);
        ws.setLoadWithOverviewMode(true);
        ws.setTextZoom(100);
        ws.setSupportZoom(false);
        ws.setBuiltInZoomControls(false);
        ws.setDisplayZoomControls(false);
        ws.setLayoutAlgorithm(WebSettings.LayoutAlgorithm.NORMAL);
        ws.setCacheMode(WebSettings.LOAD_DEFAULT);
        ws.setUserAgentString("PubEventAndroid/1.0 (Android Mobile)");
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            ws.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        }

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> filePathCallback, FileChooserParams fileChooserParams) {
                if (fileChooserCallback != null) {
                    fileChooserCallback.onReceiveValue(null);
                }
                fileChooserCallback = filePathCallback;
                try {
                    Intent intent = fileChooserParams != null
                        ? fileChooserParams.createIntent()
                        : new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*");
                    if (intent.getType() == null || intent.getType().isEmpty()) {
                        intent.setType("image/*");
                    }
                    startActivityForResult(Intent.createChooser(intent, "Pilih Logo Tim"), FILE_CHOOSER_REQUEST);
                    return true;
                } catch (Exception e) {
                    fileChooserCallback = null;
                    return false;
                }
            }
        });
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP && request != null && request.getUrl() != null) {
                    return handleExternalScheme(request.getUrl().toString());
                }
                return false;
            }

            @SuppressWarnings("deprecation")
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return handleExternalScheme(url);
            }

            private boolean handleExternalScheme(String url) {
                if (url == null) return false;
                if (url.startsWith("https://wa.me/") || url.startsWith("http://wa.me/")
                    || url.startsWith("whatsapp:") || url.startsWith("tel:") || url.startsWith("mailto:")) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                        return true;
                    } catch (Exception ignored) {
                    }
                }
                return false;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (url != null && (url.startsWith("http://") || url.startsWith("https://"))) {
                    autoDiscoveryTried = false;
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && request != null && request.isForMainFrame()) {
                    handleLoadError(request.getUrl().toString());
                }
            }

            @SuppressWarnings("deprecation")
            @Override
            public void onReceivedError(WebView view, int errorCode, String description, String failingUrl) {
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
                    handleLoadError(failingUrl);
                }
            }
        });
        webView.addJavascriptInterface(new NativeBridge(), "PubEventNative");

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(final String url, String userAgent, String contentDisposition, final String mimetype, long contentLength) {
                downloadAndSaveUrl(url, contentDisposition, mimetype);
            }
        });

        loadConfiguredTarget();
    }

    private String getServerUrl() {
        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        if (prefs.getInt(KEY_URL_VERSION, 1) < CURRENT_URL_VERSION) {
            prefs.edit()
                .putInt(KEY_URL_VERSION, CURRENT_URL_VERSION)
                .putString(KEY_REMOTE_URL, DEFAULT_SERVER_URL)
                .apply();
            return DEFAULT_SERVER_URL;
        }
        String url = prefs.getString(KEY_REMOTE_URL, DEFAULT_SERVER_URL);
        if (url == null || url.trim().isEmpty()) {
            return DEFAULT_SERVER_URL;
        }
        return url.trim();
    }

    private void loadWebUrl(String url) {
        Map<String, String> headers = new HashMap<>();
        headers.put("ngrok-skip-browser-warning", "true");
        webView.loadUrl(url, headers);
    }

    private void loadConfiguredTarget() {
        loadWebUrl(getServerUrl());
    }

    private void handleLoadError(final String failedUrl) {
        if (!autoDiscoveryTried) {
            autoDiscoveryTried = true;
            tryAutoDiscoverServer(failedUrl);
        } else {
            showServerErrorPage(failedUrl);
        }
    }

    private void tryAutoDiscoverServer(final String failedUrl) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                final String current = getServerUrl();
                final List<String> candidates = new ArrayList<>();
                for (String c : FALLBACK_SERVER_URLS) {
                    if (!c.equalsIgnoreCase(current) && !candidates.contains(c)) {
                        candidates.add(c);
                    }
                }
                final AtomicReference<String> matched = new AtomicReference<>(null);
                final CountDownLatch latch = new CountDownLatch(candidates.size());
                for (final String candidate : candidates) {
                    new Thread(new Runnable() {
                        @Override
                        public void run() {
                            try {
                                URL url = new URL(candidate + "/api/network-info");
                                HttpURLConnection conn = (HttpURLConnection) url.openConnection();
                                conn.setConnectTimeout(1200);
                                conn.setReadTimeout(1200);
                                conn.setRequestProperty("ngrok-skip-browser-warning", "true");
                                if (conn.getResponseCode() == 200) {
                                    ByteArrayOutputStream baos = new ByteArrayOutputStream();
                                    try (InputStream is = conn.getInputStream()) {
                                        byte[] buf = new byte[512];
                                        int n;
                                        while ((n = is.read(buf)) != -1) baos.write(buf, 0, n);
                                    }
                                    String body = baos.toString("UTF-8");
                                    JSONObject obj = new JSONObject(body);
                                    String pub = obj.optString("public_url", "").trim();
                                    String resolved = (pub.startsWith("https://") || pub.startsWith("http://")) ? pub : candidate;
                                    matched.compareAndSet(null, resolved);
                                }
                                conn.disconnect();
                            } catch (Exception ignored) {
                            } finally {
                                latch.countDown();
                            }
                        }
                    }).start();
                }
                try {
                    latch.await(1500, TimeUnit.MILLISECONDS);
                } catch (InterruptedException ignored) {
                }
                final String found = matched.get();
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        if (found != null) {
                            getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                                .edit().putString(KEY_REMOTE_URL, found).apply();
                            loadWebUrl(found);
                        } else {
                            showServerErrorPage(failedUrl);
                        }
                    }
                });
            }
        }).start();
    }

    private void showServerErrorPage(String failedUrl) {
        String safeUrl = failedUrl == null ? getServerUrl() : failedUrl.replace("<", "&lt;").replace(">", "&gt;");
        String html =
            "<!doctype html><html lang='id'><head><meta name='viewport' content='width=device-width,initial-scale=1'>" +
            "<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;font-family:sans-serif;background:#0b1120;color:#f1f5f9;text-align:center;}" +
            ".box{max-width:380px;background:#131c31;border:1px solid #253352;border-radius:16px;padding:22px;}" +
            "h2{margin:0 0 8px;color:#34d399;}p{font-size:14px;color:#94a3b8;line-height:1.5;}" +
            "code{color:#e2e8f0;background:#1e293b;padding:2px 6px;border-radius:6px;word-break:break-all;}" +
            "button{width:100%;padding:12px;border:none;border-radius:10px;font-weight:700;font-size:14px;cursor:pointer;margin-top:10px;}" +
            ".p{background:#059669;color:#fff;}.s{background:#1e293b;color:#f1f5f9;border:1px solid #334155;font-size:13px;padding:10px;}</style></head><body>" +
            "<div class='box'><h2>Server Belum Terhubung</h2>" +
            "<p>Tidak dapat terhubung ke <code>" + safeUrl + "</code>.<br>Pastikan koneksi internet aktif dan server PubEvent sedang online.</p>" +
            "<button class='p' onclick='window.PubEventNative.reloadServer()'>Coba Hubungkan Lagi</button>" +
            "<button class='s' onclick='window.PubEventNative.openConnectionDialog()'>Ubah Alamat Server Manual</button>" +
            "</div></body></html>";
        webView.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
    }

    private void showExitConfirmDialog() {
        new AlertDialog.Builder(this)
            .setTitle("Keluar dari PubEvent?")
            .setMessage("Apakah Anda yakin ingin keluar dari aplikasi?")
            .setPositiveButton("Keluar", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface dialog, int which) {
                    finish();
                }
            })
            .setNegativeButton("Batal", null)
            .show();
    }

    @Override
    public void onBackPressed() {
        if (webView == null) {
            super.onBackPressed();
            return;
        }
        webView.evaluateJavascript(
            "(function(){if(typeof window.handleNativeBackPress==='function'){return window.handleNativeBackPress();}var d=document.getElementById('appDrawer');if(d&&d.classList.contains('open')){var dc=document.getElementById('btnDrawerClose');if(dc)dc.click();else d.classList.remove('open');return '1';}var m=document.querySelector('#modalRoot .modal-backdrop');if(m){var b=m.querySelector('[data-close-modal]');if(b)b.click();else m.remove();return '1';}var h=document.getElementById('btnBackHome')||document.getElementById('btnToursBackHome')||document.getElementById('btnEventsBackHome');if(h&&!h.classList.contains('hidden')){h.click();return '1';}return '2';})()",
            new ValueCallback<String>() {
                @Override
                public void onReceiveValue(String value) {
                    if (value != null && value.contains("1")) {
                        return;
                    }
                    if (value != null && value.contains("0")) {
                        MainActivity.super.onBackPressed();
                        return;
                    }
                    if (webView.canGoBack()) {
                        webView.goBack();
                    } else {
                        showExitConfirmDialog();
                    }
                }
            }
        );
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
    }

    private void downloadAndSaveUrl(final String urlStr, final String contentDisposition, final String mimeType) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    URL url = new URL(urlStr);
                    HttpURLConnection conn = (HttpURLConnection) url.openConnection();
                    conn.setConnectTimeout(10000);
                    conn.setReadTimeout(15000);
                    conn.setRequestProperty("ngrok-skip-browser-warning", "true");
                    String disp = conn.getHeaderField("Content-Disposition");
                    if (disp == null) disp = contentDisposition;
                    String filename = "pubevent_export.csv";
                    if (disp != null && disp.contains("filename=")) {
                        filename = disp.substring(disp.indexOf("filename=") + 9).replace("\"", "").trim();
                    }
                    ByteArrayOutputStream buf = new ByteArrayOutputStream();
                    try (InputStream is = conn.getInputStream()) {
                        byte[] tmp = new byte[4096];
                        int n;
                        while ((n = is.read(tmp)) != -1) buf.write(tmp, 0, n);
                    }
                    final String savedName = saveBytesToDownloads(filename, mimeType != null ? mimeType : "text/csv", buf.toByteArray());
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            Toast.makeText(MainActivity.this, "Tersimpan di Downloads/PubEvent/" + savedName, Toast.LENGTH_LONG).show();
                        }
                    });
                } catch (final Exception e) {
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            Toast.makeText(MainActivity.this, "Gagal mengunduh: " + e.getMessage(), Toast.LENGTH_LONG).show();
                        }
                    });
                }
            }
        }).start();
    }

    private String saveBytesToDownloads(String filename, String mimeType, byte[] data) throws Exception {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ContentValues cv = new ContentValues();
            cv.put(MediaStore.Downloads.DISPLAY_NAME, filename);
            cv.put(MediaStore.Downloads.MIME_TYPE, mimeType);
            cv.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/PubEvent");
            ContentResolver resolver = getContentResolver();
            Uri uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
            if (uri == null) throw new IllegalStateException("Gagal membuat file di Downloads");
            try (OutputStream os = resolver.openOutputStream(uri)) {
                if (os == null) throw new IllegalStateException("OutputStream null");
                os.write(data);
            }
            return filename;
        } else {
            File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "PubEvent");
            if (!dir.exists()) dir.mkdirs();
            File outFile = new File(dir, filename);
            try (FileOutputStream fos = new FileOutputStream(outFile)) {
                fos.write(data);
            }
            return outFile.getName();
        }
    }

    private void showConnectionDialog() {
        final SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        String currUrl = getServerUrl();

        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (18 * getResources().getDisplayMetrics().density);
        layout.setPadding(pad, pad / 2, pad, 0);

        TextView tvInfo = new TextView(this);
        tvInfo.setText("Aplikasi Android selalu terhubung ke server PubEvent agar data sinkron dengan browser.");
        tvInfo.setTextColor(Color.DKGRAY);
        tvInfo.setPadding(0, 0, 0, pad / 2);
        layout.addView(tvInfo);

        final EditText etUrl = new EditText(this);
        etUrl.setHint(DEFAULT_SERVER_URL);
        etUrl.setText(currUrl);
        layout.addView(etUrl);

        new AlertDialog.Builder(this)
            .setTitle("Alamat Server PubEvent")
            .setView(layout)
            .setPositiveButton("Hubungkan", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface dialog, int which) {
                    String newUrl = etUrl.getText().toString().trim();
                    if (newUrl.isEmpty()) newUrl = DEFAULT_SERVER_URL;
                    if (!newUrl.startsWith("http://") && !newUrl.startsWith("https://")) {
                        newUrl = "http://" + newUrl;
                    }
                    prefs.edit().putString(KEY_REMOTE_URL, newUrl).apply();
                    loadConfiguredTarget();
                }
            })
            .setNegativeButton("Batal", null)
            .show();
    }

    public class NativeBridge {
        @JavascriptInterface
        public void reloadServer() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    autoDiscoveryTried = false;
                    loadConfiguredTarget();
                }
            });
        }
        @JavascriptInterface
        public void connectToUrl(final String targetUrl) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    String cleanUrl = targetUrl == null ? DEFAULT_SERVER_URL : targetUrl.trim();
                    if (!cleanUrl.isEmpty()) {
                        getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                            .edit().putString(KEY_REMOTE_URL, cleanUrl).apply();
                    }
                    autoDiscoveryTried = false;
                    loadConfiguredTarget();
                }
            });
        }
        @JavascriptInterface
        public void copyText(final String text) {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                    if (cm != null) {
                        cm.setPrimaryClip(ClipData.newPlainText("PubEvent", text));
                    }
                }
            });
        }

        @JavascriptInterface
        public void printPage() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    PrintManager pm = (PrintManager) getSystemService(Context.PRINT_SERVICE);
                    if (pm != null) {
                        PrintDocumentAdapter adapter = webView.createPrintDocumentAdapter("PubEvent");
                        pm.print("PubEvent Dokumen", adapter, new PrintAttributes.Builder().build());
                    }
                }
            });
        }

        @JavascriptInterface
        public void savePng(final String filename, final String dataUrl) {
            new Thread(new Runnable() {
                @Override
                public void run() {
                    try {
                        String base64 = dataUrl;
                        int comma = dataUrl.indexOf(',');
                        if (comma >= 0) base64 = dataUrl.substring(comma + 1);
                        byte[] bytes = Base64.decode(base64, Base64.DEFAULT);
                        final String saved = saveBytesToDownloads(filename, "image/png", bytes);
                        runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                Toast.makeText(MainActivity.this, "Gambar tersimpan di Downloads/PubEvent/" + saved, Toast.LENGTH_LONG).show();
                            }
                        });
                    } catch (final Exception e) {
                        runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                Toast.makeText(MainActivity.this, "Gagal menyimpan gambar: " + e.getMessage(), Toast.LENGTH_LONG).show();
                            }
                        });
                    }
                }
            }).start();
        }

        @JavascriptInterface
        public void openConnectionDialog() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    showConnectionDialog();
                }
            });
        }

        @JavascriptInterface
        public void exitApp() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    finish();
                }
            });
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == FILE_CHOOSER_REQUEST) {
            if (fileChooserCallback != null) {
                Uri[] results = null;
                if (resultCode == Activity.RESULT_OK && data != null) {
                    Uri single = data.getData();
                    if (single != null) {
                        results = new Uri[] { single };
                    } else if (data.getClipData() != null && data.getClipData().getItemCount() > 0) {
                        results = new Uri[] { data.getClipData().getItemAt(0).getUri() };
                    }
                }
                fileChooserCallback.onReceiveValue(results);
                fileChooserCallback = null;
            }
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }
}


