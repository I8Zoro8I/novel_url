package cn.shijuan.reader;

import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.view.WindowManager;
import android.webkit.*;
import java.io.*;
import java.net.*;
import java.util.concurrent.*;
import org.json.JSONObject;
import static java.nio.charset.StandardCharsets.UTF_8;

public final class MainActivity extends Activity {
    private static final String ORIGIN = "https://reader.invalid/";
    private final ExecutorService pool = Executors.newFixedThreadPool(3);
    private WebView web;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        web = new WebView(this);
        setContentView(web);
        web.setOnApplyWindowInsetsListener((v, insets) -> {
            v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                String url = req.getUrl().toString();
                if (url.startsWith(ORIGIN)) {
                    String name = url.substring(ORIGIN.length());
                    if (name.matches("index\\.html|style\\.css|(data|app|reader)\\.js")) {
                        String mime = name.endsWith("js") ? "application/javascript" :
                                name.endsWith("css") ? "text/css" : "text/html";
                        try {
                            return new WebResourceResponse(mime, "UTF-8", getAssets().open(name));
                        } catch (IOException ignored) {}
                    }
                }
                return new WebResourceResponse("text/plain", "UTF-8", null);
            }
        });
        web.addJavascriptInterface(new Bridge(), "Native");
        web.loadUrl(ORIGIN + "index.html");
    }

    public final class Bridge {
        @JavascriptInterface public void request(int id, String url, String token, String method, String body) {
            pool.execute(() -> exchange(id, url, token, method, body));
        }
        @JavascriptInterface public void brightness(float level) {
            runOnUiThread(() -> {
                WindowManager.LayoutParams attrs = getWindow().getAttributes();
                attrs.screenBrightness = level;
                getWindow().setAttributes(attrs);
            });
        }
        @JavascriptInterface public void fullscreen(boolean on) {
            runOnUiThread(() -> getWindow().getDecorView().setSystemUiVisibility(on ?
                    View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_FULLSCREEN |
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY : View.SYSTEM_UI_FLAG_VISIBLE));
        }
        @JavascriptInterface public void minimize() {
            runOnUiThread(() -> moveTaskToBack(true));
        }
    }

    private void exchange(int id, String address, String token, String method, String body) {
        HttpURLConnection connection = null;
        try {
            URL url = new URL(address);
            if (!url.getProtocol().equals("http") || url.getUserInfo()!=null ||
                    !url.getHost().matches("[0-9.]+") ||
                    !InetAddress.getByName(url.getHost()).isSiteLocalAddress() ||
                    !url.getPath().matches("/api/(info|books(/[a-f0-9]{24})?|sync|bodies)") ||
                    !(method.equals("GET") || method.equals("POST"))) {
                reply(id,400,"{\"detail\":\"请填写 http:// 加电脑局域网 IPv4 地址和端口\"}");
                return;
            }
            connection=(HttpURLConnection) url.openConnection(Proxy.NO_PROXY);
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(30000);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestMethod(method);
            connection.setRequestProperty("Authorization","Bearer " + token);
            connection.setRequestProperty("Content-Type","application/json");
            if (method.equals("POST")) {
                connection.setDoOutput(true);
                try (OutputStream out=connection.getOutputStream()) { out.write(body.getBytes(UTF_8)); }
            }
            int status=connection.getResponseCode();
            try (InputStream in=status>=400 ? connection.getErrorStream() : connection.getInputStream();
                 ByteArrayOutputStream out=new ByteArrayOutputStream()) {
                byte[] buffer=new byte[16384];
                int n;
                while (in!=null && (n=in.read(buffer))!=-1) {
                    if (out.size()+n>24*1024*1024) throw new IOException("response too large");
                    out.write(buffer,0,n);
                }
                reply(id,status,out.toString("UTF-8"));
            }
        } catch (Exception e) {
            reply(id,0,"");
        } finally {
            if (connection!=null) connection.disconnect();
        }
    }

    private void reply(int id, int status, String text) {
        String call="window.receive("+id+","+status+","+JSONObject.quote(text)+")";
        runOnUiThread(() -> { if (!isDestroyed()) web.evaluateJavascript(call,null); });
    }

    @Override public void onBackPressed() {
        web.evaluateJavascript("window.backPressed && backPressed()",null);
    }
    @Override protected void onPause() { web.onPause(); super.onPause(); }
    @Override protected void onResume() { super.onResume(); web.onResume(); }
    @Override protected void onDestroy() { pool.shutdownNow(); web.destroy(); super.onDestroy(); }
}
