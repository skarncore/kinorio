package com.cinepick.tv;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import android.os.Message;
import android.util.Log;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.webkit.HttpAuthHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.ValueCallback;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Тонкая обёртка вокруг веб-интерфейса CinePick для Android TV.
 *
 * Адрес сервера спрашивается при первом запуске и хранится в настройках.
 * Сменить адрес можно клавишей MENU на пульте.
 */
public class MainActivity extends Activity {

    // package-private: PlayerActivity читает оттуда же логин для Basic auth
    static final String PREFS = "cinepick";
    static final String KEY_URL = "server_url";
    // последняя страница интерфейса: после смерти процесса возвращаемся на
    // неё, а не на главную
    static final String KEY_LAST_URL = "last_ui_url";
    static final String KEY_USER = "auth_user";
    static final String KEY_PASS = "auth_password";

    /** URL, который нужно открыть в WebView (запасной путь «Открыть в Jellyfin»). */
    public static final String EXTRA_OPEN_URL = "open_url";
    // внутреннее имя CinePick в домашней сети; при первом запуске можно
    // заменить на любой адрес — он сохраняется в настройках приложения
    private static final String DEFAULT_URL = "http://192.0.2.10:8000";

    private WebView webView;
    private WebChromeClient chromeClient;
    private long lastBackAt = 0;
    private boolean okHeld = false;
    private boolean okScrolled = false;
    private FrameLayout root;
    private View fullscreenView;
    private WebChromeClient.CustomViewCallback fullscreenCallback;
    // origin страницы, открытой в WebView: JS-мост работает только на нашем
    // сервере и не достаётся Jellyfin или чужой странице по ссылке
    private volatile String pageOrigin;
    // Страницы, которым разрешено жить в этом WebView: карточка Jellyfin
    // из диалога плеера (D-085). Ссылки на чужие хосты по-прежнему уходят
    // в системный браузер, мост на этих страницах не работает.
    private final java.util.Set<String> internalOrigins =
            java.util.concurrent.ConcurrentHashMap.newKeySet();
    // Экран-заглушка, если сервер недоступен: белый экран WebView лечится
    // только перезапуском приложения, поэтому показываем понятное сообщение
    // и кнопку «Обновить».
    private View errorView;
    private TextView errorText;
    private Button errorRetry;
    private boolean mainFrameFailed;
    // Возврат из нативного плеера и переход по внешней ссылке не должны
    // сбрасывать страницу на главную: пользователь ждёт то же место.
    private boolean returningFromPlayer;
    private boolean leavingForExternal;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        // Удалённая отладка WebView (chrome://inspect через adb forward):
        // нужна, чтобы смотреть реальные размеры и CSS на приставке.
        WebView.setWebContentsDebuggingEnabled(true);
        root = new FrameLayout(this);
        webView = new WebView(this);
        root.addView(webView, new FrameLayout.LayoutParams(-1, -1));
        errorView = buildErrorView();
        errorView.setVisibility(View.GONE);
        root.addView(errorView, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        WifiCleaner.clean(this);
        // После обновления APK старый root-скрипт Wi-Fi мог остаться от
        // прошлой версии; запускаем новый не только при загрузке, но и при
        // старте приложения. Скрипт сам выходит, если сеть есть или Wi-Fi
        // выключен пользователем.
        WifiBootFix.start(this);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                pageOrigin = originOf(url);
                rememberUiUrl(url);
                mainFrameFailed = false;
                hideError();
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!mainFrameFailed) {
                    hideError();
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                // Ошибки подресурсов (картинки, скрипты) не должны закрывать
                // весь интерфейс: заглушка только для главного документа.
                if (request == null || !request.isForMainFrame()) {
                    return;
                }
                mainFrameFailed = true;
                String detail = error == null ? "" : String.valueOf(error.getDescription());
                String failed = request.getUrl() == null ? "" : request.getUrl().toString();
                showError(failed, detail);
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request,
                                            WebResourceResponse response) {
                if (request == null || !request.isForMainFrame() || response == null) {
                    return;
                }
                int status = response.getStatusCode();
                if (status < 500) {
                    return;
                }
                mainFrameFailed = true;
                String failed = request.getUrl() == null ? "" : request.getUrl().toString();
                showError(failed, "Сервер ответил HTTP " + status + ".");
            }

            @Override
            public boolean onRenderProcessGone(WebView view, android.webkit.RenderProcessGoneDetail detail) {
                // Рендерер упал (бывает на тяжёлых страницах): WebView уже
                // непригоден. Перезапускаем Activity на последней странице —
                // иначе WebView грузит стартовый URL и история теряется.
                Log.w("CinePickWeb", "renderer gone, crash=" + detail.didCrash());
                android.content.Intent intent =
                        new android.content.Intent(MainActivity.this, MainActivity.class);
                String last = prefs().getString(KEY_LAST_URL, "");
                if (last != null && !last.isEmpty()) {
                    intent.putExtra(EXTRA_OPEN_URL, last);
                }
                intent.addFlags(android.content.Intent.FLAG_ACTIVITY_CLEAR_TOP
                        | android.content.Intent.FLAG_ACTIVITY_SINGLE_TOP);
                startActivity(intent);
                finish();
                return true;
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request.getUrl() != null ? request.getUrl().toString() : null;
                if (handleScheme(url)) {
                    return true;
                }
                if (isExternalHttp(url)) {
                    openExternal(url);
                    return true;
                }
                return super.shouldOverrideUrlLoading(view, request);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (handleScheme(url)) {
                    return true;
                }
                if (isExternalHttp(url)) {
                    openExternal(url);
                    return true;
                }
                return super.shouldOverrideUrlLoading(view, url);
            }

            @Override
            public void onReceivedHttpAuthRequest(WebView view, HttpAuthHandler handler,
                                                  String host, String realm) {
                // Креды CinePick отдаём только своему серверу: чужой хост
                // (например, Jellyfin) не должен получать этот пароль.
                String allowedHost = hostOf(prefs().getString(KEY_URL, ""));
                if (allowedHost == null || host == null
                        || !allowedHost.equalsIgnoreCase(host)) {
                    handler.cancel();
                    return;
                }
                String user = prefs().getString(KEY_USER, "");
                String pass = prefs().getString(KEY_PASS, "");
                if (!user.isEmpty() || !pass.isEmpty()) {
                    handler.proceed(user, pass);
                    return;
                }
                askForLogin(handler, host);
            }
        });
        chromeClient = new WebChromeClient() {
            @Override
            public boolean onCreateWindow(WebView view, boolean isDialog,
                                          boolean isUserGesture, Message resultMsg) {
                // target="_blank" в WebView иначе молча ничего не делает.
                // Внешние ссылки (Instagram, IMDb, Wikidata) открываем в
                // системном браузере/приложении, а не внутри WebView.
                WebView.HitTestResult result = view.getHitTestResult();
                String url = result == null ? null : result.getExtra();
                if (isExternalHttp(url)) {
                    openExternal(url);
                }
                return false;
            }

            @Override
            public void onShowCustomView(View view, CustomViewCallback callback) {
                if (fullscreenView != null) {
                    callback.onCustomViewHidden();
                    return;
                }
                fullscreenView = view;
                fullscreenCallback = callback;
                root.addView(view, new FrameLayout.LayoutParams(-1, -1));
                webView.setVisibility(View.GONE);
                hideSystemUi();
            }

            @Override
            public void onHideCustomView() {
                if (fullscreenView == null) {
                    return;
                }
                root.removeView(fullscreenView);
                fullscreenView = null;
                webView.setVisibility(View.VISIBLE);
                if (fullscreenCallback != null) {
                    fullscreenCallback.onCustomViewHidden();
                    fullscreenCallback = null;
                }
                hideSystemUi();
            }
        };
        webView.setWebChromeClient(chromeClient);

        // Мост для нативного плеера (D-071): из веб-интерфейса вызывается
        // window.CinePickNative.play(url, mime, title, startMs).
        webView.addJavascriptInterface(new NativeBridge(), "CinePickNative");

        String url = prefs().getString(KEY_URL, "");
        String openUrl = getIntent().getStringExtra(EXTRA_OPEN_URL);
        boolean restored = state != null && webView.restoreState(state) != null;
        if (openUrl != null && !openUrl.isEmpty()) {
            // вернулись из нативного плеера по кнопке «Открыть в Jellyfin»
            // или перезапустились после падения рендерера: страницу не
            // сбрасываем на главную
            returningFromPlayer = true;
            webView.loadUrl(openUrl);
            checkForUpdates();
        } else if (url.isEmpty()) {
            askForPairing();
        } else if (restored) {
            // Activity пересоздана (поворот, память) — WebView сам вернул
            // страницу и историю
            checkForUpdates();
        } else {
            // Запуск приложения всегда с главной. Последняя страница
            // остаётся только для возврата из плеера и падения рендерера
            // (EXTRA_OPEN_URL), иначе после выхода из приложения можно
            // застрять на чужой странице вроде Jellyfin.
            webView.loadUrl(cacheBusted(url));
            checkForUpdates();
        }
        hideSystemUi();
    }

    @Override
    protected void onResume() {
        super.onResume();
        // Возврат из плеера и из внешнего приложения страницу не трогаем:
        // пользователь ждёт то же место, откуда ушёл.
        if (returningFromPlayer) {
            returningFromPlayer = false;
            notifyPlayerReturned();
            return;
        }
        if (leavingForExternal) {
            leavingForExternal = false;
            return;
        }
        // После выхода из приложения всегда открываем главную. Иначе можно
        // вернуться на карточку Jellyfin, откуда нет пути назад.
        String current = webView == null ? null : webView.getUrl();
        if (current == null || current.isEmpty()) {
            return;
        }
        String own = originOf(prefs().getString(KEY_URL, ""));
        String origin = originOf(current);
        if (own != null && own.equalsIgnoreCase(origin) && isHomeUrl(current)) {
            return;
        }
        loadHome();
    }

    /**
     * Сообщить странице о возврате из нативного плеера.
     *
     * PlayerActivity сохраняет позицию в Jellyfin в onPause/onStop, уже
     * после возврата в эту Activity: даём запросу прогресса дойти до
     * сервера, затем просим страницу перечитать серии без перезагрузки.
     */
    private void notifyPlayerReturned() {
        if (webView == null) {
            return;
        }
        webView.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (webView != null) {
                    webView.evaluateJavascript(
                            "window.dispatchEvent(new Event('cinepick:player-closed'));",
                            null);
                }
            }
        }, 1500L);
    }

    /** Главная страница интерфейса: без пути, только корень сервера. */
    private static boolean isHomeUrl(String url) {
        try {
            java.net.URL parsed = new java.net.URL(url);
            String path = parsed.getPath();
            return path == null || path.isEmpty() || "/".equals(path);
        } catch (Exception exc) {
            return false;
        }
    }

    private void loadHome() {
        String url = prefs().getString(KEY_URL, "");
        if (webView != null && url != null && !url.isEmpty()) {
            webView.loadUrl(cacheBusted(url));
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        if (webView != null) {
            webView.saveState(state);
        }
    }

    /** Запоминаем страницу интерфейса, чтобы вернуться на неё после падения. */
    private void rememberUiUrl(String url) {
        if (url == null || url.isEmpty() || url.startsWith("cinepick://")) {
            return;
        }
        String own = originOf(prefs().getString(KEY_URL, ""));
        String origin = originOf(url);
        if (own == null || origin == null || !own.equalsIgnoreCase(origin)) {
            return;
        }
        try {
            java.net.URL parsed = new java.net.URL(url);
            String path = parsed.getPath();
            if (path == null || path.isEmpty() || "/".equals(path)) {
                return;
            }
        } catch (Exception exc) {
            return;
        }
        prefs().edit().putString(KEY_LAST_URL, url).apply();
    }

    private SharedPreferences prefs() {
        return getSharedPreferences(PREFS, MODE_PRIVATE);
    }

    /** Хост сохранённого адреса сервера — единственный, кому отдаём креды. */
    private static String hostOf(String url) {
        if (url == null || url.isEmpty()) {
            return null;
        }
        try {
            return new java.net.URL(url).getHost();
        } catch (Exception exc) {
            return null;
        }
    }

    private void hideSystemUi() {
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
        );
    }

    /** JS-мост: только запуск нативного плеера и только на нашем origin. */
    private final class NativeBridge {
        @android.webkit.JavascriptInterface
        public boolean play(String url, String mime, String title, int startMs) {
            return launchPlayer(url, mime, title, startMs, "", "");
        }

        /** Версия с Jellyfin item: прогресс и «Открыть в Jellyfin». */
        @android.webkit.JavascriptInterface
        public boolean playItem(String url, String mime, String title, int startMs,
                                String itemId, String fallbackUrl) {
            return launchPlayer(url, mime, title, startMs, itemId, fallbackUrl);
        }

        /**
         * Jellyfin-фильм по item id: план запрашивает Java, а не JS.
         * Так вызов моста остаётся синхронным и не зависит от await/fetch.
         */
        @android.webkit.JavascriptInterface
        public boolean playJellyfin(final String itemId, final String title,
                                    final String fallbackUrl) {
            if (itemId == null || itemId.isEmpty() || !ownPage()) {
                return false;
            }
            startJellyfinPlay(itemId, fallbackUrl);
            return true;
        }

        /**
         * Открыть страницу внутри WebView, а не в системном браузере:
         * карточка Jellyfin из диалога плеера (D-085). Хост запоминается,
         * поэтому переходы внутри Jellyfin остаются в приложении.
         */
        @android.webkit.JavascriptInterface
        public boolean openInside(final String url) {
            if (url == null || !ownPage()) {
                return false;
            }
            String lower = url.toLowerCase();
            if (!lower.startsWith("http://") && !lower.startsWith("https://")) {
                return false;
            }
            final String origin = originOf(url);
            if (origin == null) {
                return false;
            }
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    internalOrigins.add(origin);
                    if (webView != null) {
                        webView.loadUrl(url);
                    }
                }
            });
            return true;
        }

        /** Внешняя ссылка (IMDb/Instagram/Wikidata) — в системный браузер. */
        @android.webkit.JavascriptInterface
        public boolean openExternal(final String url) {
            if (!isExternalHttp(url)) {
                return false;
            }
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    MainActivity.this.openExternal(url);
                }
            });
            return true;
        }
    }

    /**
     * Схема cinepick://play/<id> — надёжный запуск из SPA: WebView иногда
     * теряет JS-мост после await, а навигацию по схеме перехватываем сами.
     */
    private boolean handleScheme(String url) {
        if (url == null || !url.startsWith("cinepick://play/")) {
            return false;
        }
        PlayScheme play = PlayScheme.parse(url);
        if (play != null) {
            startJellyfinPlay(play.itemId, null, play.pcm, play.quality);
        }
        return true;
    }

    /** План запрашивает Java и запускает нативный плеер. */
    private void startJellyfinPlay(final String itemId, final String fallbackUrl) {
        startJellyfinPlay(itemId, fallbackUrl, false, null);
    }

    private void startJellyfinPlay(final String itemId, final String fallbackUrl,
                                   final boolean pcm) {
        startJellyfinPlay(itemId, fallbackUrl, pcm, null);
    }

    private void startJellyfinPlay(final String itemId, final String fallbackUrl,
                                   final boolean pcm, final String quality) {
        Log.i("CinePickBridge", "playJellyfin item=" + itemId);
        new Thread(new Runnable() {
            @Override
            public void run() {
                String origin = originOf(prefs().getString(KEY_URL, ""));
                if (origin == null) {
                    return;
                }
                String body = null;
                try {
                    body = fetchText(PlayerActivity.planUrl(
                            origin, itemId, MainActivity.this, pcm, quality));
                } catch (Exception exc) {
                    Log.w("CinePickBridge", "plan failed: " + exc);
                }
                if (body == null) {
                    openFallbackPage(fallbackUrl);
                    return;
                }
                try {
                    org.json.JSONObject plan = new org.json.JSONObject(body);
                    final String url = origin + plan.getString("url");
                    final String mime = plan.optString("mime", "");
                    final String planTitle = plan.optString("title", "");
                    final long startMs = plan.optLong("position_ms", 0L);
                    final String planItem = plan.optString("item_id", itemId);
                    final String planFallback = plan.optString("fallback_url",
                            fallbackUrl == null ? "" : fallbackUrl);
                    final int season = plan.optInt("season", 0);
                    final int episode = plan.optInt("episode", 0);
                    final String playSession = plan.optString(
                            "play_session_id", "");
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            launchPlayer(url, mime, planTitle, (int) startMs,
                                    planItem, planFallback, season, episode, pcm,
                                    quality, playSession);
                        }
                    });
                } catch (Exception exc) {
                    Log.w("CinePickBridge", "bad plan: " + exc);
                    openFallbackPage(fallbackUrl);
                }
            }
        }, "cinepick-plan").start();
    }

    /** Запасной путь: открыть карточку Jellyfin в нашем WebView. */
    private void openFallbackPage(String fallbackUrl) {
        if (fallbackUrl == null || fallbackUrl.isEmpty()) {
            return;
        }
        final android.content.Intent intent =
                new android.content.Intent(this, MainActivity.class);
        intent.putExtra(EXTRA_OPEN_URL, fallbackUrl);
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_CLEAR_TOP
                | android.content.Intent.FLAG_ACTIVITY_SINGLE_TOP);
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                startActivity(intent);
            }
        });
    }

    private boolean launchPlayer(String url, String mime, String title, int startMs,
                                 String itemId, String fallbackUrl) {
        return launchPlayer(url, mime, title, startMs, itemId, fallbackUrl,
                0, 0, false, null, null);
    }

    private boolean launchPlayer(String url, String mime, String title, int startMs,
                                 String itemId, String fallbackUrl,
                                 int season, int episode, boolean pcm) {
        return launchPlayer(url, mime, title, startMs, itemId, fallbackUrl,
                season, episode, pcm, null, null);
    }

    private boolean launchPlayer(String url, String mime, String title, int startMs,
                                 String itemId, String fallbackUrl,
                                 int season, int episode, boolean pcm,
                                 String quality) {
        return launchPlayer(url, mime, title, startMs, itemId, fallbackUrl,
                season, episode, pcm, quality, null);
    }

    private boolean launchPlayer(String url, String mime, String title, int startMs,
                                 String itemId, String fallbackUrl,
                                 int season, int episode, boolean pcm,
                                 String quality, String playSession) {
        Log.i("CinePickBridge", "play url=" + url + " own=" + ownPage()
                + " page=" + pageOrigin
                + " server=" + originOf(prefs().getString(KEY_URL, "")));
        if (url == null || url.isEmpty() || !ownPage()) {
            return false;
        }
        final android.content.Intent intent =
                new android.content.Intent(MainActivity.this, PlayerActivity.class);
        intent.putExtra(PlayerActivity.EXTRA_URL, url);
        intent.putExtra(PlayerActivity.EXTRA_MIME, mime == null ? "" : mime);
        intent.putExtra(PlayerActivity.EXTRA_TITLE, title == null ? "" : title);
        intent.putExtra(PlayerActivity.EXTRA_START_MS, (long) Math.max(0, startMs));
        intent.putExtra(PlayerActivity.EXTRA_ITEM_ID, itemId == null ? "" : itemId);
        intent.putExtra(PlayerActivity.EXTRA_FALLBACK_URL,
                fallbackUrl == null ? "" : fallbackUrl);
        intent.putExtra(PlayerActivity.EXTRA_SEASON, season);
        intent.putExtra(PlayerActivity.EXTRA_EPISODE, episode);
        intent.putExtra(PlayerActivity.EXTRA_PCM, pcm);
        intent.putExtra(PlayerActivity.EXTRA_QUALITY,
                quality == null ? "" : quality);
        intent.putExtra(PlayerActivity.EXTRA_PLAY_SESSION,
                playSession == null ? "" : playSession);
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                returningFromPlayer = true;
                startActivity(intent);
            }
        });
        return true;
    }

    /** true, если WebView сейчас показывает наш сервер, а не Jellyfin. */
    private boolean ownPage() {
        String own = originOf(prefs().getString(KEY_URL, ""));
        return pageOrigin != null && own != null && own.equalsIgnoreCase(pageOrigin);
    }

    /** Меню по кнопке MENU: адрес, обновление страницы, сброс логина. */
    private void showMenu() {
        new AlertDialog.Builder(this)
                .setTitle("CinePick")
                .setItems(
                        new String[] {
                            "Подключить по коду", "Адрес сервера", "Обновить страницу",
                            "О приложении", "Сбросить логин"
                        },
                        new android.content.DialogInterface.OnClickListener() {
                            @Override
                            public void onClick(android.content.DialogInterface dialog, int which) {
                                if (which == 0) {
                                    askForPairing();
                                } else if (which == 1) {
                                    askForServer();
                                } else if (which == 2) {
                                    reloadFresh();
                                } else if (which == 3) {
                                    showAbout();
                                } else {
                                    prefs().edit().remove(KEY_USER).remove(KEY_PASS).apply();
                                    Toast.makeText(MainActivity.this, "Логин сброшен",
                                            Toast.LENGTH_SHORT).show();
                                }
                            }
                        })
                .setNegativeButton("Отмена", null)
                .show();
    }

    /** Версия APK, адрес сервера и версия WebView. */
    private void showAbout() {
        String version = "?";
        long code = 0;
        try {
            android.content.pm.PackageInfo info =
                    getPackageManager().getPackageInfo(getPackageName(), 0);
            version = info.versionName;
            code = android.os.Build.VERSION.SDK_INT >= 28
                    ? info.getLongVersionCode()
                    : info.versionCode;
        } catch (Exception ignored) {
        }
        String url = prefs().getString(KEY_URL, "не задан");
        String webViewVersion = "неизвестно";
        if (webView != null) {
            String ua = webView.getSettings().getUserAgentString();
            java.util.regex.Matcher m =
                    java.util.regex.Pattern.compile("Chrome/([0-9.]+)").matcher(ua);
            if (m.find()) {
                webViewVersion = m.group(1);
            }
        }
        new AlertDialog.Builder(this)
                .setTitle("О приложении")
                .setMessage("CinePick TV\nВерсия: " + version + " (" + code + ")\n"
                        + "Сервер: " + url + "\nWebView: " + webViewVersion)
                .setPositiveButton("Закрыть", null)
                .show();
    }

    /** Ссылка ведёт на чужой http(s)-хост, а не на наш сервер. */
    private boolean isExternalHttp(String url) {
        if (url == null) {
            return false;
        }
        String lower = url.toLowerCase();
        if (!lower.startsWith("http://") && !lower.startsWith("https://")) {
            return false;
        }
        String own = originOf(prefs().getString(KEY_URL, ""));
        String target = originOf(url);
        if (target != null) {
            for (String known : internalOrigins) {
                if (known.equalsIgnoreCase(target)) {
                    return false;
                }
            }
        }
        return own == null || target == null || !own.equalsIgnoreCase(target);
    }

    private void openExternal(String url) {
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            leavingForExternal = true;
            startActivity(intent);
        } catch (Exception exc) {
            leavingForExternal = false;
            Toast.makeText(this, "Не удалось открыть ссылку", Toast.LENGTH_SHORT).show();
        }
    }

    /** Параметр v=… заставляет WebView взять свежий index.html после обновления. */
    private static String cacheBusted(String url) {
        String base = url;
        String fragment = "";
        int hash = url.indexOf('#');
        if (hash >= 0) {
            fragment = url.substring(hash);
            base = url.substring(0, hash);
        }
        String sep = base.contains("?") ? "&" : "?";
        return base + sep + "v=" + (System.currentTimeMillis() / 60000L) + fragment;
    }

    /** Экран «сервер недоступен»: текст и кнопка, доступная с пульта. */
    private View buildErrorView() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(0xFF000000);
        int pad = dp(48);
        box.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("Нет связи с сервером");
        title.setTextColor(0xFFFFFFFF);
        title.setTextSize(28);
        title.setGravity(Gravity.CENTER);
        box.addView(title);

        errorText = new TextView(this);
        errorText.setTextColor(0xFFB8B8B8);
        errorText.setTextSize(17);
        errorText.setGravity(Gravity.CENTER);
        errorText.setPadding(0, dp(16), 0, dp(24));
        box.addView(errorText);

        errorRetry = new Button(this);
        errorRetry.setText("Обновить");
        errorRetry.setFocusable(true);
        errorRetry.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View view) {
                reloadFresh();
            }
        });
        LinearLayout.LayoutParams buttonParams = new LinearLayout.LayoutParams(
                dp(240), LinearLayout.LayoutParams.WRAP_CONTENT);
        buttonParams.gravity = Gravity.CENTER_HORIZONTAL;
        box.addView(errorRetry, buttonParams);
        return box;
    }

    private void showError(String failedUrl, String detail) {
        if (errorView == null) {
            return;
        }
        String server = failedUrl == null ? "" : failedUrl.trim();
        if (server.isEmpty()) {
            server = prefs().getString(KEY_URL, "");
        }
        if (server.isEmpty()) {
            server = DEFAULT_URL;
        }
        String message = "Не удалось открыть " + server
                + ".\nПроверьте, что сервер CinePick включён и доступен в сети.";
        if (detail != null && !detail.trim().isEmpty()) {
            message += "\n\n" + detail.trim();
        }
        errorText.setText(message);
        errorView.setVisibility(View.VISIBLE);
        errorView.bringToFront();
        if (errorRetry != null) {
            errorRetry.requestFocus();
        }
    }

    private void hideError() {
        if (errorView == null) {
            return;
        }
        boolean wasVisible = errorView.getVisibility() == View.VISIBLE;
        errorView.setVisibility(View.GONE);
        if (wasVisible && webView != null) {
            webView.requestFocus();
        }
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void reloadFresh() {
        if (webView == null) {
            return;
        }
        hideError();
        webView.clearCache(true);
        String current = webView.getUrl();
        if (current == null || current.isEmpty() || current.startsWith("about:")) {
            String url = prefs().getString(KEY_URL, "");
            if (url.isEmpty()) {
                askForServer();
                return;
            }
            webView.loadUrl(cacheBusted(url));
            return;
        }
        webView.reload();
    }

    private void askForPairing() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, 0);

        final EditText server = new EditText(this);
        server.setHint("Адрес сервера");
        server.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        server.setText(prefs().getString(KEY_URL, DEFAULT_URL));
        final EditText code = new EditText(this);
        code.setHint("Код сопряжения, например ABCD-EFGH");
        code.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        box.addView(server);
        box.addView(code);

        TextView hint = new TextView(this);
        hint.setText("Код: CinePick → Настройки → Android TV → Добавить телевизор.");
        hint.setTextSize(12);
        hint.setPadding(0, pad / 2, 0, 0);
        box.addView(hint);

        new AlertDialog.Builder(this)
                .setTitle("Подключение к CinePick")
                .setView(box)
                .setPositiveButton("Подключить", new android.content.DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(android.content.DialogInterface dialog, int which) {
                        pairDevice(server.getText().toString(), code.getText().toString());
                    }
                })
                .setNegativeButton("Войти по логину", new android.content.DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(android.content.DialogInterface dialog, int which) {
                        askForServer();
                    }
                })
                .setNeutralButton("Отмена", null)
                .show();
    }

    private void pairDevice(final String rawServer, final String rawCode) {
        String server = rawServer == null ? "" : rawServer.trim();
        String code = rawCode == null ? "" : rawCode.trim();
        if (server.isEmpty() || code.isEmpty()) {
            Toast.makeText(this, "Укажите адрес и код", Toast.LENGTH_SHORT).show();
            askForPairing();
            return;
        }
        if (!server.startsWith("http://") && !server.startsWith("https://")) {
            server = "http://" + server;
        }
        while (server.endsWith("/")) {
            server = server.substring(0, server.length() - 1);
        }
        final String base = server;
        final String pairingCode = code;
        Toast.makeText(this, "Подключаем…", Toast.LENGTH_SHORT).show();

        new Thread(new Runnable() {
            @Override
            public void run() {
                HttpURLConnection connection = null;
                try {
                    URL target = new URL(base + "/api/pair/claim");
                    connection = (HttpURLConnection) target.openConnection();
                    connection.setConnectTimeout(10000);
                    connection.setReadTimeout(15000);
                    connection.setRequestMethod("POST");
                    connection.setDoOutput(true);
                    connection.setRequestProperty("Content-Type", "application/json");
                    JSONObject body = new JSONObject();
                    body.put("code", pairingCode);
                    body.put("device_name", android.os.Build.MODEL == null
                            ? "Android TV" : android.os.Build.MODEL);
                    OutputStream output = connection.getOutputStream();
                    output.write(body.toString().getBytes(StandardCharsets.UTF_8));
                    output.close();

                    int status = connection.getResponseCode();
                    InputStream stream = status >= 200 && status < 300
                            ? connection.getInputStream()
                            : connection.getErrorStream();
                    String text = readText(stream);
                    if (status < 200 || status >= 300) {
                        String message = "HTTP " + status;
                        try {
                            message = new JSONObject(text).optString("detail", message);
                        } catch (Exception ignored) {
                            // оставляем HTTP-код
                        }
                        throw new IllegalStateException(message);
                    }
                    JSONObject result = new JSONObject(text);
                    final String username = result.getString("username");
                    final String password = result.getString("password");
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            prefs().edit()
                                    .putString(KEY_URL, base)
                                    .putString(KEY_USER, username)
                                    .putString(KEY_PASS, password)
                                    .remove(KEY_LAST_URL)
                                    .apply();
                            hideError();
                            webView.loadUrl(cacheBusted(base));
                            checkForUpdates();
                            Toast.makeText(MainActivity.this, "Телевизор подключён",
                                    Toast.LENGTH_SHORT).show();
                        }
                    });
                } catch (final Exception exc) {
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            new AlertDialog.Builder(MainActivity.this)
                                    .setTitle("Не удалось подключить")
                                    .setMessage(exc.getMessage())
                                    .setPositiveButton("Повторить", new android.content.DialogInterface.OnClickListener() {
                                        @Override
                                        public void onClick(android.content.DialogInterface dialog, int which) {
                                            askForPairing();
                                        }
                                    })
                                    .setNegativeButton("Войти по логину", new android.content.DialogInterface.OnClickListener() {
                                        @Override
                                        public void onClick(android.content.DialogInterface dialog, int which) {
                                            askForServer();
                                        }
                                    })
                                    .show();
                        }
                    });
                } finally {
                    if (connection != null) {
                        connection.disconnect();
                    }
                }
            }
        }, "cinepick-pair").start();
    }

    private static String readText(InputStream stream) throws Exception {
        if (stream == null) {
            return "";
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        int read;
        while ((read = stream.read(buffer)) > 0) {
            out.write(buffer, 0, read);
        }
        stream.close();
        return out.toString("UTF-8");
    }

    private void askForServer() {
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        input.setText(prefs().getString(KEY_URL, DEFAULT_URL));

        new AlertDialog.Builder(this)
                .setTitle("Адрес CinePick")
                .setMessage("Например: http://192.0.2.10:8000 или http://server.local:8088")
                .setView(input)
                .setPositiveButton("Сохранить", new android.content.DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(android.content.DialogInterface dialog, int which) {
                        String url = input.getText().toString().trim();
                        if (url.isEmpty()) {
                            return;
                        }
                        if (!url.startsWith("http://") && !url.startsWith("https://")) {
                            url = "http://" + url;
                        }
                        prefs().edit().putString(KEY_URL, url).apply();
                        webView.loadUrl(cacheBusted(url));
                        Toast.makeText(MainActivity.this, "Открываю " + url, Toast.LENGTH_SHORT).show();
                    }
                })
                .setNegativeButton("Отмена", null)
                .show();
    }

    private void askForLogin(final HttpAuthHandler handler, String host) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, 0);

        final EditText user = new EditText(this);
        user.setHint("Логин");
        user.setText(prefs().getString(KEY_USER, "cinepick"));
        final EditText pass = new EditText(this);
        pass.setHint("Пароль");
        pass.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        box.addView(user);
        box.addView(pass);

        new AlertDialog.Builder(this)
                .setTitle("Вход в CinePick")
                .setMessage(host)
                .setView(box)
                .setPositiveButton("Войти", new android.content.DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(android.content.DialogInterface dialog, int which) {
                        String u = user.getText().toString();
                        String p = pass.getText().toString();
                        prefs().edit().putString(KEY_USER, u).putString(KEY_PASS, p).apply();
                        handler.proceed(u, p);
                    }
                })
                .setNegativeButton("Отмена", new android.content.DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(android.content.DialogInterface dialog, int which) {
                        handler.cancel();
                    }
                })
                .show();
    }


    /** Проверка обновления при старте: сравниваем versionCode с серверным. */
    private void checkForUpdates() {
        final String url = prefs().getString(KEY_URL, "");
        if (url.isEmpty()) {
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    String origin = originOf(url);
                    if (origin == null) {
                        return;
                    }
                    org.json.JSONObject info =
                            new org.json.JSONObject(fetchText(origin + "/api/app/version"));
                    final long remoteCode = info.optLong("version_code", 0);
                    final String remoteName = info.optString("version_name", "");
                    if (remoteCode > installedVersionCode()) {
                        runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                askUpdate(remoteName);
                            }
                        });
                    }
                } catch (Exception ignored) {
                    // сервер без APK или без сети — молча пропускаем
                }
            }
        }, "update-check").start();
    }

    static String originOf(String url) {
        try {
            java.net.URL parsed = new java.net.URL(url);
            String origin = parsed.getProtocol() + "://" + parsed.getHost();
            if (parsed.getPort() > 0 && parsed.getPort() != parsed.getDefaultPort()) {
                origin += ":" + parsed.getPort();
            }
            return origin;
        } catch (Exception exc) {
            return null;
        }
    }

    private long installedVersionCode() {
        try {
            android.content.pm.PackageInfo info =
                    getPackageManager().getPackageInfo(getPackageName(), 0);
            return android.os.Build.VERSION.SDK_INT >= 28
                    ? info.getLongVersionCode()
                    : info.versionCode;
        } catch (Exception exc) {
            return 0;
        }
    }

    private String installedVersionName() {
        try {
            android.content.pm.PackageInfo info =
                    getPackageManager().getPackageInfo(getPackageName(), 0);
            return info.versionName;
        } catch (Exception exc) {
            return "?";
        }
    }

    private String fetchText(String target) throws Exception {
        java.net.HttpURLConnection connection =
                (java.net.HttpURLConnection) new java.net.URL(target).openConnection();
        connection.setConnectTimeout(8000);
        connection.setReadTimeout(8000);
        String user = prefs().getString(KEY_USER, "");
        String pass = prefs().getString(KEY_PASS, "");
        if (!user.isEmpty() || !pass.isEmpty()) {
            connection.setRequestProperty(
                    "Authorization",
                    "Basic " + android.util.Base64.encodeToString(
                            (user + ":" + pass).getBytes("UTF-8"),
                            android.util.Base64.NO_WRAP));
        }
        java.io.InputStream stream = connection.getInputStream();
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        int read;
        while ((read = stream.read(buffer)) > 0) {
            out.write(buffer, 0, read);
        }
        stream.close();
        connection.disconnect();
        return out.toString("UTF-8");
    }

    private void askUpdate(final String remoteName) {
        new AlertDialog.Builder(this)
                .setTitle("Доступно обновление")
                .setMessage("Установлена версия " + installedVersionName()
                        + ".\nНа сервере — " + remoteName + ". Обновить?")
                .setPositiveButton("Установить", new android.content.DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(android.content.DialogInterface dialog, int which) {
                        downloadAndInstall();
                    }
                })
                .setNegativeButton("Отмена", null)
                .show();
    }

    private void downloadAndInstall() {
        final String origin = originOf(prefs().getString(KEY_URL, ""));
        if (origin == null) {
            return;
        }
        Toast.makeText(this, "Скачиваем обновление…", Toast.LENGTH_SHORT).show();
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    java.io.File target = ApkProvider.file(MainActivity.this);
                    java.net.HttpURLConnection connection =
                            (java.net.HttpURLConnection) new java.net.URL(
                                    origin + "/api/app/android").openConnection();
                    connection.setConnectTimeout(15000);
                    connection.setReadTimeout(60000);
                    String user = prefs().getString(KEY_USER, "");
                    String pass = prefs().getString(KEY_PASS, "");
                    if (!user.isEmpty() || !pass.isEmpty()) {
                        connection.setRequestProperty(
                                "Authorization",
                                "Basic " + android.util.Base64.encodeToString(
                                        (user + ":" + pass).getBytes("UTF-8"),
                                        android.util.Base64.NO_WRAP));
                    }
                    java.io.InputStream stream = connection.getInputStream();
                    java.io.FileOutputStream out = new java.io.FileOutputStream(target);
                    byte[] buffer = new byte[16384];
                    int read;
                    while ((read = stream.read(buffer)) > 0) {
                        out.write(buffer, 0, read);
                    }
                    out.close();
                    stream.close();
                    connection.disconnect();
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            startInstall();
                        }
                    });
                } catch (Exception exc) {
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            Toast.makeText(MainActivity.this,
                                    "Не удалось скачать обновление", Toast.LENGTH_LONG).show();
                        }
                    });
                }
            }
        }, "update-download").start();
    }

    private void startInstall() {
        android.content.Intent intent = new android.content.Intent(android.content.Intent.ACTION_VIEW);
        intent.setDataAndType(ApkProvider.uri(), "application/vnd.android.package-archive");
        intent.addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION
                | android.content.Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            startActivity(intent);
        } catch (Exception exc) {
            Toast.makeText(this, "Разрешите установку приложений для CinePick",
                    Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onNewIntent(android.content.Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String open = intent.getStringExtra(EXTRA_OPEN_URL);
        if (open != null && !open.isEmpty() && webView != null) {
            webView.loadUrl(open);
        }
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MENU) {
            showMenu();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER) {
            okHeld = true;
            okScrolled = false;
            return super.onKeyDown(keyCode, event);
        }
        if (okHeld && (keyCode == KeyEvent.KEYCODE_DPAD_UP || keyCode == KeyEvent.KEYCODE_DPAD_DOWN)) {
            // зажали выбор и ведём вверх/вниз — прокручиваем страницу
            scrollBy(keyCode == KeyEvent.KEYCODE_DPAD_UP ? -160 : 160);
            okScrolled = true;
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            long now = SystemClock.elapsedRealtime();
            boolean doubleBack = now - lastBackAt < 600;
            lastBackAt = now;
            if (doubleBack) {
                // два быстрых нажатия — выходим из приложения
                finish();
                return true;
            }
            // 1. нативный fullscreen (видео/iframe) закрываем первым,
            // иначе Back уводит по истории, а видео продолжает играть
            if (fullscreenView != null && chromeClient != null) {
                chromeClient.onHideCustomView();
                return true;
            }
            // 2. страница может закрыть модалку или плеер сама
            if (webView != null) {
                webView.evaluateJavascript(
                        "(function(){try{return !!(window.__cinepickBack && window.__cinepickBack());}"
                                + "catch(e){return false;}})()",
                        new ValueCallback<String>() {
                            @Override
                            public void onReceiveValue(String value) {
                                if ("true".equals(value)) {
                                    return;
                                }
                                if (webView.canGoBack()) {
                                    webView.goBack();
                                } else if (!ownPage()) {
                                    // Застряли на странице Jellyfin, открытой
                                    // из диалога плеера: Back ведёт на главную,
                                    // а не закрывает приложение.
                                    loadHome();
                                } else {
                                    finish();
                                }
                            }
                        });
                return true;
            }
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER) {
            if (okHeld) {
                okHeld = false;
                if (!okScrolled) {
                    activateFocused();
                }
                return true;
            }
        }
        return super.onKeyUp(keyCode, event);
    }

    private void scrollBy(int delta) {
        if (webView == null) {
            return;
        }
        // снимаем фокус, чтобы отпускание «OK» после прокрутки не нажало кнопку
        webView.evaluateJavascript(
                "(function(){var el=document.activeElement;if(el&&el.blur)el.blur();"
                        + "window.scrollBy(0," + delta + ");})();",
                null);
    }

    /** Нажатие «OK» без прокрутки: кнопки и ссылки — click, остальное — Enter. */
    private void activateFocused() {
        if (webView == null) {
            return;
        }
        webView.evaluateJavascript(
                "(function(){var el=document.activeElement||document.body;"
                        + "if(!el)return;"
                        + "if(el.matches('button,a[href],summary,[role=\"button\"],input[type=checkbox],input[type=radio]')){el.click();return;}"
                        + "el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',code:'Enter',bubbles:true,cancelable:true}));"
                        + "el.dispatchEvent(new KeyboardEvent('keyup',{key:'Enter',code:'Enter',bubbles:true,cancelable:true}));"
                        + "})();",
                null);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            hideSystemUi();
        }
    }
}
