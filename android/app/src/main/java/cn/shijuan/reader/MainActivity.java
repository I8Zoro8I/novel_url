package cn.shijuan.reader;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Insets;
import android.os.Build;
import android.os.Bundle;
import android.view.DisplayCutout;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.*;
import android.widget.FrameLayout;
import java.io.*;
import java.net.*;
import java.util.concurrent.*;
import org.json.JSONObject;
import static java.nio.charset.StandardCharsets.UTF_8;

public final class MainActivity extends Activity {
    private static final String ORIGIN = "https://reader.invalid/";
    private final ExecutorService pool = Executors.newFixedThreadPool(3);
    private FrameLayout content;
    private WebView web;
    private boolean dark, immersive;
    private String appearance;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        appearance = getPreferences(MODE_PRIVATE).getString("appearance", "system");
        dark = resolveDark();
        Window window = getWindow();
        WindowManager.LayoutParams attrs = window.getAttributes();
        attrs.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        window.setAttributes(attrs);
        if (Build.VERSION.SDK_INT >= 30) window.setDecorFitsSystemWindows(false);
        window.setStatusBarColor(Color.TRANSPARENT);
        window.setNavigationBarColor(Color.TRANSPARENT);
        window.setStatusBarContrastEnforced(false);
        window.setNavigationBarContrastEnforced(false);
        window.setNavigationBarDividerColor(Color.TRANSPARENT);
        setNativeTheme();

        content = new FrameLayout(this);
        web = new WebView(this);
        // 缩小 WebView 本身的布局范围，固定定位的阅读器也不会进入系统安全区。
        content.setOnApplyWindowInsetsListener((v, insets) -> {
            Insets safe;
            if (Build.VERSION.SDK_INT >= 30) {
                safe = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            } else {
                safe = Insets.of(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                        insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
                DisplayCutout cutout = insets.getDisplayCutout();
                if (cutout != null) safe = Insets.max(safe, Insets.of(cutout.getSafeInsetLeft(),
                        cutout.getSafeInsetTop(), cutout.getSafeInsetRight(), cutout.getSafeInsetBottom()));
            }
            v.setPadding(safe.left, safe.top, safe.right, safe.bottom);
            return Build.VERSION.SDK_INT >= 30 ? WindowInsets.CONSUMED
                    : insets.consumeSystemWindowInsets().consumeStableInsets().consumeDisplayCutout();
        });
        content.addView(web, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(content);
        paintAppearance();
        content.requestApplyInsets();
        WebSettings settings = web.getSettings();
        if (Build.VERSION.SDK_INT >= 33) settings.setAlgorithmicDarkeningAllowed(false);
        else settings.setForceDark(WebSettings.FORCE_DARK_OFF);
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onJsConfirm(WebView view, String url, String message, JsResult result) {
                new AlertDialog.Builder(MainActivity.this, dark ? android.R.style.Theme_Material_Dialog_Alert
                        : android.R.style.Theme_Material_Light_Dialog_Alert).setMessage(message)
                        .setPositiveButton(android.R.string.ok, (dialog, which) -> result.confirm())
                        .setNegativeButton(android.R.string.cancel, (dialog, which) -> result.cancel())
                        .setOnCancelListener(dialog -> result.cancel()).show();
                return true;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                String url = req.getUrl().toString();
                if (url.startsWith(ORIGIN)) {
                    String name = url.substring(ORIGIN.length());
                    if (name.matches("index\\.html|style\\.css|(theme|data|app|reader)\\.js")) {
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

    private boolean systemDark() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
    }

    private boolean resolveDark() {
        return "dark".equals(appearance) || ("system".equals(appearance) && systemDark());
    }

    private void setNativeTheme() {
        setTheme(dark ? android.R.style.Theme_Material_NoActionBar
                : android.R.style.Theme_Material_Light_NoActionBar);
    }

    private void paintAppearance() {
        int background = dark ? 0xff111a16 : 0xfffaf9f5;
        content.setBackgroundColor(background);
        web.setBackgroundColor(background);
        updateSystemBars();
    }

    private void updateSystemBars() {
        Window window = getWindow();
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController controller = window.getInsetsController();
            if (controller == null) return;
            int icons = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            controller.setSystemBarsAppearance(dark ? 0 : icons, icons);
            controller.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            if (immersive) controller.hide(WindowInsets.Type.systemBars());
            else controller.show(WindowInsets.Type.systemBars());
        } else {
            int flags = View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION;
            if (!dark) flags |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            if (immersive) flags |= View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY;
            window.getDecorView().setSystemUiVisibility(flags);
        }
    }

    @Override public void onConfigurationChanged(Configuration config) {
        super.onConfigurationChanged(config);
        dark = resolveDark();
        setNativeTheme();
        paintAppearance();
        content.requestApplyInsets();
        web.evaluateJavascript("window.systemAppearanceChanged && window.systemAppearanceChanged()", null);
    }

    public final class Bridge {
        @JavascriptInterface public boolean systemDark() { return MainActivity.this.systemDark(); }
        @JavascriptInterface public void applyAppearance(String mode) {
            if (!"system".equals(mode) && !"light".equals(mode) && !"dark".equals(mode)) return;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                if (!mode.equals(appearance)) {
                    appearance = mode;
                    getPreferences(MODE_PRIVATE).edit().putString("appearance", mode).apply();
                }
                boolean nextDark = resolveDark();
                if (dark == nextDark) return;
                dark = nextDark;
                setNativeTheme();
                paintAppearance();
            });
        }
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
            runOnUiThread(() -> {
                immersive = on;
                updateSystemBars();
                content.requestApplyInsets();
            });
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
