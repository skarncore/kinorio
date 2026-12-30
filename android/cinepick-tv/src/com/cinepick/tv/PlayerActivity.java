package com.cinepick.tv;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.util.Log;
import android.view.Display;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.ArrayAdapter;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;

import java.lang.reflect.Method;

import androidx.media3.common.AudioAttributes;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MediaItem;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.PlaybackException;
import androidx.media3.common.Player;
import androidx.media3.common.TrackSelectionOverride;
import androidx.media3.common.TrackSelectionParameters;
import androidx.media3.common.Tracks;
import androidx.media3.common.VideoSize;
import androidx.media3.common.text.Cue;
import androidx.media3.common.text.CueGroup;
import androidx.media3.datasource.DataSource;
import androidx.media3.datasource.DefaultHttpDataSource;
import androidx.media3.datasource.cache.CacheDataSource;
import androidx.media3.datasource.cache.LeastRecentlyUsedCacheEvictor;
import androidx.media3.datasource.cache.SimpleCache;
import androidx.media3.database.StandaloneDatabaseProvider;
import androidx.media3.exoplayer.DecoderReuseEvaluation;
import androidx.media3.exoplayer.DefaultLoadControl;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.exoplayer.analytics.AnalyticsListener;
import androidx.media3.exoplayer.audio.AudioCapabilities;
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory;
import androidx.media3.exoplayer.trackselection.DefaultTrackSelector;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Нативный плеер CinePick на Media3 (D-071).
 *
 * Фазы 0–3: воспроизведение HLS/DASH/прогрессивного потока в SurfaceView,
 * AFR (Surface.setFrameRate, API 30+, иначе Display.Mode), tunneling,
 * аудио-фокус и passthrough, выбор аудио/субтитров по MENU или UP/DOWN.
 * Управление из WebView и прогресс — следующие фазы.
 *
 * Intent: action не важен; extras — url (обязателен), mime (необязателен,
 * нужен для проксированных потоков без расширения), start_ms, title.
 */
public class PlayerActivity extends Activity {

    private static final String TAG = "CinePickPlayer";

    public static final String EXTRA_URL = "url";
    public static final String EXTRA_MIME = "mime";
    public static final String EXTRA_START_MS = "start_ms";
    public static final String EXTRA_TITLE = "title";
    public static final String EXTRA_ITEM_ID = "item_id";
    public static final String EXTRA_FALLBACK_URL = "fallback_url";
    public static final String EXTRA_SEASON = "season";
    public static final String EXTRA_EPISODE = "episode";
    /** true — всегда просить у сервера стерео AAC (HLS-транскод). */
    public static final String EXTRA_PCM = "pcm";
    /** Ключ качества HLS-транскода: 1080p8, 1080p5, 720p3. */
    public static final String EXTRA_QUALITY = "quality";
    /** PlaySessionId HLS-транскода Jellyfin — для остановки старой сессии. */
    public static final String EXTRA_PLAY_SESSION = "play_session";

    private static final long PROGRESS_INTERVAL_MS = 10_000L;
    // сколько пикселей кадра прячем сверху: столько декодер добавляет подложки
    private static final int VIDEO_TOP_CROP_PX = 4;
    // панель прячется через 3 секунды без действий (пульт или мышь)
    private static final long HIDE_DELAY_MS = 3000L;
    // нижняя пятая часть экрана показывает панель при наведении курсора
    private static final float HOVER_BOTTOM_FRACTION = 0.2f;

    private ExoPlayer player;
    private SurfaceView surface;
    // Surface нужен для AFR: SurfaceView такого метода не имеет
    private Surface videoSurface;
    private FrameLayout root;
    private ListView trackMenu;
    private TextView subtitleView;
    // PGS/DVD-субтитры приходят картинкой: TextView их не покажет
    private android.widget.ImageView subtitleImage;
    // Управление: полоса, время, состояние, плашка «Продолжаем с …».
    private LinearLayout controlsPanel;
    /** Имя фильма/сериала над шкалой: для серий бэкенд уже даёт «… · S01E02». */
    private TextView titleView;
    private TextView timeView;
    private TextView stateView;
    private SeekBar seekBar;
    private IconButton playPauseButton;
    private IconButton prevButton;
    private IconButton nextButton;
    private IconButton subtitlesButton;
    private IconButton audioButton;
    private IconButton episodesButton;
    private IconButton qualityButton;
    /** Текущий сезон и серия: строка под названием и выбор серий. */
    private TextView seasonView;
    private int currentSeason;
    private int currentEpisode;
    private TextView resumeHint;
    // ползунок: пока пользователь ведёт, не перебиваем его позицией плеера
    private boolean seeking;
    // соседние серии: id и подписи, пусто — если это фильм
    private String prevItemId = "";
    private String nextItemId = "";
    private String currentTitle = "";
    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private final Runnable uiTick = new Runnable() {
        @Override
        public void run() {
            updateControls();
            uiHandler.postDelayed(this, 500L);
        }
    };
    private final Runnable hideControls = new Runnable() {
        @Override
        public void run() {
            if (isTrackMenuVisible() || isButtonFocused()) {
                return;
            }
            setControlsVisible(false);
        }
    };
    private final List<String> menuLabels = new ArrayList<>();
    private final List<Runnable> menuActions = new ArrayList<>();
    /** true — дорожка есть в файле, но приставка её не поддерживает. */
    private final List<Boolean> menuDimmed = new ArrayList<>();
    // Сетевые ошибки источника (например, 502 при перезапуске api):
    // переподключаемся с текущей позиции, а не показываем ошибку сразу.
    private String streamUrl = "";
    private String streamMime = "";
    private boolean forcePcm;
    private volatile String quality = "";
    /** Текущая HLS-сессия Jellyfin; пусто для прямого потока. */
    private volatile String playSessionId = "";
    private int streamRetries;
    /** Пока true, в панели держится «Переподключение…», а не «Буферизация…». */
    private boolean reconnecting;
    private static final int MAX_STREAM_RETRIES = 2;
    private static final long STREAM_RETRY_DELAY_MS = 2500L;
    // Частота кадров текущего видео: нужна, чтобы вернуть режим после паузы.
    private float lastFrameRate;
    private float appliedFrameRate;
    // AFR (D-071): стратегия и предварительный probe до prepare().
    private static final String KEY_AFR_STRATEGY = "afr_strategy";
    // Файлы (MKV/MP4) открываются с диска медленно — ждём дольше.
    private static final long PROBE_TIMEOUT_FILE_MS = FrameRateProbe.DEFAULT_DEADLINE_MS;
    // HLS/DASH — это манифест в несколько килобайт: полсекунды хватает,
    // а переключение IPTV-канала не должно ждать полторы.
    private static final long PROBE_TIMEOUT_MANIFEST_MS = 500L;
    // запас после дедлайна probe: поток готовим, не дожидаясь зависшего probe
    private static final long PROBE_GRACE_MS = 150L;
    private int probeGeneration;
    private boolean playbackPrepared;
    private boolean preparing;
    private boolean wasPlaying;
    // Дорожки, которые уже пробовали: DTS-ES 6.1 на части боксов не заводится
    private final java.util.Set<String> audioTried = new java.util.HashSet<>();
    private int audioFallbacks;
    // Jellyfin item: прогресс и запасной путь «Открыть в Jellyfin»
    private String itemId = "";
    private String fallbackUrl = "";
    private boolean fallbackShown;
    // Видео не отрендерилось: звук идёт, экран чёрный. Media3 не всегда
    // зовёт onPlayerError для неподдержанного профиля (X96: H.264 High 10),
    // поэтому нужен собственный сторож первого кадра.
    private boolean videoFrameRendered;
    private String videoCodecString = "";
    private boolean videoProblemShown;
    private static final long VIDEO_FRAME_TIMEOUT_MS = 6000L;
    // Большой буфер под рваную сеть (X96Max Wi-Fi): копим до 120 с или
    // 64 МБ сэмплов, стартуем после 10 с, чтобы переживать провалы.
    private static final int STREAM_BUFFER_TARGET_MS = 120_000;
    private static final int STREAM_BUFFER_START_MS = 10_000;
    // Потолок RAM под очередь сэмплов: на боксе 120 с высокого битрейта
    // не должны съесть память (64 МБ ≈ 70 с при 7,4 Мбит/с).
    private static final int STREAM_BUFFER_MAX_BYTES = 64 * 1024 * 1024;
    // Дисковый кэш прочитанного: докачка/возврат после рестарта плеера.
    private static final long STREAM_CACHE_MAX_BYTES = 512L * 1024 * 1024;
    private static SimpleCache streamCache;
    private final Runnable videoFrameCheck = new Runnable() {
        @Override
        public void run() {
            checkVideoFrames();
        }
    };
    // декодер иногда не поднимается с первого раза после выхода из приложения
    private boolean decoderRetried;
    private final Handler progressHandler = new Handler(Looper.getMainLooper());
    private final Runnable progressTick = new Runnable() {
        @Override
        public void run() {
            if (player != null && player.isPlaying()) {
                postProgress(false);
            }
            progressHandler.postDelayed(this, PROGRESS_INTERVAL_MS);
        }
    };

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        root = new FrameLayout(this);
        root.setBackgroundColor(0xFF000000);
        surface = new SurfaceView(this);
        surface.getHolder().addCallback(new SurfaceHolder.Callback() {
            @Override
            public void surfaceCreated(SurfaceHolder holder) {
                videoSurface = holder.getSurface();
                // формат мог прийти раньше, чем Surface стал готов
                if (lastFrameRate > 0f) {
                    appliedFrameRate = 0f;
                    applyFrameRate(lastFrameRate);
                }
            }

            @Override
            public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {
            }

            @Override
            public void surfaceDestroyed(SurfaceHolder holder) {
                videoSurface = null;
            }
        });
        // Декодер 8-битного HEVC 1080p отдаёт кадр на 4 строки выше: сверху
        // видна серая подложка. Сдвигаем слой вверх — полоса уходит за край,
        // снизу остаётся чёрная полоска в те же 4 px, её не видно.
        FrameLayout.LayoutParams surfaceParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
                Gravity.TOP | Gravity.START);
        surfaceParams.topMargin = -VIDEO_TOP_CROP_PX;
        root.addView(surface, surfaceParams);

        // Субтитры: Media3 отдаёт их куями, рисуем сами — media3-ui не тянем.
        subtitleView = new TextView(this);
        subtitleView.setTextColor(0xFFFFFFFF);
        subtitleView.setTextSize(22);
        subtitleView.setShadowLayer(4f, 0f, 2f, 0xFF000000);
        subtitleView.setGravity(Gravity.CENTER_HORIZONTAL);
        subtitleView.setVisibility(View.GONE);
        subtitleView.setPadding(dp(32), 0, dp(32), dp(48));
        root.addView(subtitleView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM));

        subtitleImage = new android.widget.ImageView(this);
        subtitleImage.setAdjustViewBounds(true);
        subtitleImage.setScaleType(android.widget.ImageView.ScaleType.FIT_CENTER);
        subtitleImage.setVisibility(View.GONE);
        FrameLayout.LayoutParams imageParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        imageParams.bottomMargin = dp(48);
        root.addView(subtitleImage, imageParams);

        // Панель управления: время, состояние и полоса прогресса.
        controlsPanel = new LinearLayout(this);
        controlsPanel.setOrientation(LinearLayout.VERTICAL);
        controlsPanel.setBackgroundColor(0xB3000000);
        controlsPanel.setPadding(dp(32), dp(10), dp(32), dp(16));
        controlsPanel.setVisibility(View.GONE);

        LinearLayout controlsRow = new LinearLayout(this);
        controlsRow.setOrientation(LinearLayout.HORIZONTAL);
        timeView = new TextView(this);
        timeView.setTextColor(0xFFFFFFFF);
        timeView.setTextSize(16);
        stateView = new TextView(this);
        stateView.setTextColor(0xFFB0B0B0);
        stateView.setTextSize(14);
        controlsRow.addView(timeView, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        controlsRow.addView(stateView);

        seekBar = new SeekBar(this);
        seekBar.setMax(1000);
        seekBar.setFocusable(false);
        seekBar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar bar, int progress, boolean fromUser) {
                if (!fromUser || player == null) {
                    return;
                }
                long duration = player.getDuration();
                if (duration > 0 && duration != C.TIME_UNSET) {
                    timeView.setText(formatTime(duration * progress / 1000L)
                            + " / " + formatTime(duration));
                }
            }

            @Override
            public void onStartTrackingTouch(SeekBar bar) {
                seeking = true;
                uiHandler.removeCallbacks(hideControls);
            }

            @Override
            public void onStopTrackingTouch(SeekBar bar) {
                seeking = false;
                seekToFraction(bar.getProgress() / 1000f);
            }
        });
        // имя фильма/сериала — над шкалой прогресса
        titleView = new TextView(this);
        titleView.setTextColor(0xFFFFFFFF);
        titleView.setTextSize(18);
        titleView.setSingleLine(true);
        titleView.setEllipsize(android.text.TextUtils.TruncateAt.END);
        titleView.setPadding(0, 0, 0, dp(6));
        controlsPanel.addView(titleView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        // номер сезона и серии воспроизводимого эпизода
        seasonView = new TextView(this);
        seasonView.setTextColor(0xFFE0B23C);
        seasonView.setTextSize(14);
        seasonView.setSingleLine(true);
        seasonView.setPadding(0, 0, 0, dp(6));
        seasonView.setVisibility(View.GONE);
        controlsPanel.addView(seasonView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        controlsPanel.addView(controlsRow);
        controlsPanel.addView(seekBar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(28)));
        // кнопки — под полосой прогресса, мельче и по центру
        controlsPanel.addView(buildButtonRow());
        root.addView(controlsPanel, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM));

        resumeHint = new TextView(this);
        resumeHint.setTextColor(0xFFFFFFFF);
        resumeHint.setTextSize(20);
        resumeHint.setBackgroundColor(0xB3000000);
        resumeHint.setPadding(dp(24), dp(10), dp(24), dp(10));
        resumeHint.setVisibility(View.GONE);
        FrameLayout.LayoutParams hintParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        hintParams.topMargin = dp(32);
        root.addView(resumeHint, hintParams);

        // Меню дорожек: обычный ListView, D-pad работает штатно.
        trackMenu = new ListView(this);
        trackMenu.setBackgroundColor(0xE6000000);
        trackMenu.setVisibility(View.GONE);
        trackMenu.setDivider(null);
        // Своя подсветка фокуса: штатная светлая делает белый текст нечитаемым.
        trackMenu.setSelector(new android.graphics.drawable.ColorDrawable(0xFF3F3F3F));
        trackMenu.setOnItemClickListener(new android.widget.AdapterView.OnItemClickListener() {
            @Override
            public void onItemClick(android.widget.AdapterView<?> parent, View view,
                                    int position, long id) {
                if (position < 0 || position >= menuActions.size()) {
                    return;
                }
                Runnable action = menuActions.get(position);
                hideTrackMenu();
                action.run();
            }
        });
        root.addView(trackMenu, new FrameLayout.LayoutParams(
                dp(560), dp(420), Gravity.CENTER));

        // мышь/авиапульт: курсор у нижнего края показывает панель
        View.OnHoverListener hoverListener = new View.OnHoverListener() {
            @Override
            public boolean onHover(View view, MotionEvent event) {
                int action = event.getAction();
                if (action != MotionEvent.ACTION_HOVER_ENTER
                        && action != MotionEvent.ACTION_HOVER_MOVE) {
                    return false;
                }
                if (event.getY() < root.getHeight() * (1f - HOVER_BOTTOM_FRACTION)) {
                    return false;
                }
                if (controlsPanel.getVisibility() != View.VISIBLE) {
                    showControls();
                } else {
                    scheduleHideControls();
                }
                return true;
            }
        };
        root.setOnHoverListener(hoverListener);
        surface.setOnHoverListener(hoverListener);

        setContentView(root);
        // фокус по умолчанию — на самом экране, а не на первой кнопке:
        // иначе при старте сразу горит рамка фокуса на «плей»
        root.setFocusableInTouchMode(true);
        root.requestFocus();
        hideSystemUi();

        String url = getIntent().getStringExtra(EXTRA_URL);
        if (url == null || url.isEmpty()) {
            Toast.makeText(this, "Не передан адрес потока", Toast.LENGTH_LONG).show();
            finish();
            return;
        }
        Log.i(TAG, "onCreate url=" + url);
        itemId = getIntent().getStringExtra(EXTRA_ITEM_ID);
        if (itemId == null) {
            itemId = "";
        }
        fallbackUrl = getIntent().getStringExtra(EXTRA_FALLBACK_URL);
        if (fallbackUrl == null) {
            fallbackUrl = "";
        }
        forcePcm = getIntent().getBooleanExtra(EXTRA_PCM, false);
        quality = getIntent().getStringExtra(EXTRA_QUALITY);
        if (quality == null) {
            quality = "";
        }
        playSessionId = getIntent().getStringExtra(EXTRA_PLAY_SESSION);
        if (playSessionId == null) {
            playSessionId = "";
        }

        TrackSelectionParameters audioParams = new TrackSelectionParameters.Builder(this)
                .setPreferredAudioMimeTypes(MimeTypes.AUDIO_AC3, MimeTypes.AUDIO_E_AC3)
                .build();
        DefaultTrackSelector trackSelector = new DefaultTrackSelector(this, audioParams);
        trackSelector.setParameters(
                trackSelector.buildUponParameters().setTunnelingEnabled(false));

        DefaultLoadControl loadControl = new DefaultLoadControl.Builder()
                .setBufferDurationsMs(STREAM_BUFFER_TARGET_MS, STREAM_BUFFER_TARGET_MS,
                        STREAM_BUFFER_START_MS, STREAM_BUFFER_START_MS)
                .setTargetBufferBytes(STREAM_BUFFER_MAX_BYTES)
                .setPrioritizeTimeOverSizeThresholds(false)
                .build();
        player = new ExoPlayer.Builder(this)
                .setRenderersFactory(new IecRenderersFactory(this))
                .setTrackSelector(trackSelector)
                .setLoadControl(loadControl)
                .setMediaSourceFactory(new DefaultMediaSourceFactory(httpDataSource()))
                .build();
        player.setVideoSurfaceView(surface);
        // Аудио: фокус запрашивается и отпускается самим плеером, вывод
        // стерео/пасс-through решает AudioSink по возможностям устройства.
        player.setAudioAttributes(new AudioAttributes.Builder()
                .setUsage(C.USAGE_MEDIA)
                .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
                .build(), true);
        player.setHandleAudioBecomingNoisy(true);
        logAudioCapabilities();
        player.addListener(new Player.Listener() {
            @Override
            public void onVideoSizeChanged(VideoSize videoSize) {
                fitSurface(videoSize);
            }

            @Override
            public void onPlayerError(PlaybackException error) {
                if (retryWithAnotherAudio(error)) {
                    return;
                }
                if (!decoderRetried && retryDecoder(error)) {
                    return;
                }
                if (retryStream(error)) {
                    return;
                }
                reconnecting = false;
                Toast.makeText(PlayerActivity.this,
                        "Ошибка воспроизведения: " + error.getErrorCodeName(),
                        Toast.LENGTH_LONG).show();
                showProblem("Поток или формат не поддержан этим плеером ("
                        + error.getErrorCodeName() + ").");
            }

            @Override
            public void onCues(CueGroup cueGroup) {
                showCues(cueGroup);
            }

            @Override
            public void onPlaybackStateChanged(int state) {
                updateControls();
                if (state == Player.STATE_BUFFERING) {
                    showControls();
                } else if (state == Player.STATE_READY) {
                    streamRetries = 0;
                    reconnecting = false;
                    scheduleHideControls();
                    progressHandler.removeCallbacks(videoFrameCheck);
                    progressHandler.postDelayed(videoFrameCheck, VIDEO_FRAME_TIMEOUT_MS);
                } else if (state == Player.STATE_ENDED) {
                    showControls();
                    stopProgress();
                    postProgress(true);
                }
            }

            @Override
            public void onIsPlayingChanged(boolean isPlaying) {
                if (!isPlaying) {
                    // пауза/буферизация: сохраняем позицию и показываем панель
                    postProgress(false);
                    showControls();
                } else {
                    scheduleHideControls();
                }
            }

            @Override
            public void onTracksChanged(Tracks tracks) {
                if (itemId.isEmpty() || fallbackShown) {
                    return;
                }
                // даём селектору время выбрать дорожку, потом проверяем звук
                progressHandler.postDelayed(new Runnable() {
                    @Override
                    public void run() {
                        checkAudioTrack();
                    }
                }, 2500L);
            }
        });
        player.addAnalyticsListener(new AnalyticsListener() {
            @Override
            public void onVideoInputFormatChanged(EventTime eventTime, Format format,
                                                  DecoderReuseEvaluation reuse) {
                // AFR: режим дисплея под частоту кадров потока, а не под 60 Гц.
                // Если probe уже знал частоту, -1 из контейнера её не затирает.
                Log.d(TAG, "video format frameRate=" + format.frameRate
                        + " codecs=" + format.codecs);
                if (format.codecs != null && !format.codecs.isEmpty()) {
                    videoCodecString = format.codecs;
                }
                if (format.frameRate > 0f) {
                    lastFrameRate = format.frameRate;
                }
                applyFrameRate(lastFrameRate > 0f ? lastFrameRate : format.frameRate);
            }

            @Override
            public void onRenderedFirstFrame(EventTime eventTime, Object output,
                                              long renderTimeMs) {
                videoFrameRendered = true;
                progressHandler.removeCallbacks(videoFrameCheck);
            }
        });

        streamUrl = url;
        streamMime = getIntent().getStringExtra(EXTRA_MIME);
        if (streamMime == null) {
            streamMime = "";
        }
        resetVideoWatchdog();
        MediaItem.Builder item = new MediaItem.Builder().setUri(Uri.parse(url));
        String mime = streamMime;
        if (!mime.isEmpty()) {
            item.setMimeType(mime);
        }
        player.setMediaItem(item.build());

        long startMs = getIntent().getLongExtra(EXTRA_START_MS, 0L);
        if (startMs > 0) {
            player.seekTo(startMs);
        }
        player.setPlayWhenReady(true);
        currentTitle = getIntent().getStringExtra(EXTRA_TITLE);
        if (currentTitle == null) {
            currentTitle = "";
        }
        currentSeason = getIntent().getIntExtra(EXTRA_SEASON, 0);
        currentEpisode = getIntent().getIntExtra(EXTRA_EPISODE, 0);
        updateTitleView();
        loadAdjacent();
        showControls();
        if (startMs > 0) {
            showResumeHint(startMs);
        }
        beginPlayback(url, mime, 0L);
    }

    /**
     * AFR-probe до prepare(): режим дисплея переключается до первого кадра.
     *
     * Если fps узнать не удалось, стратегия выключена или probe не уложился
     * в таймаут, поток готовится сразу: сработает путь через
     * onVideoInputFormatChanged, как раньше.
     */
    private void beginPlayback(String url, String mime, long seekAfterMs) {
        final int generation = ++probeGeneration;
        playbackPrepared = false;
        final int kind = FrameRateProbe.kindFor(url, mime);
        boolean probe = kind != FrameRateProbe.KIND_UNKNOWN
                && afrStrategy() != FrameRatePolicy.STRATEGY_OFF;
        if (!probe) {
            preparePlayback(generation, seekAfterMs, FrameRateProbe.NO_VALUE);
            return;
        }
        preparing = true;
        stateView.setText("Подготовка…");
        final long timeoutMs = kind == FrameRateProbe.KIND_MKV
                || kind == FrameRateProbe.KIND_MP4
                ? PROBE_TIMEOUT_FILE_MS
                : PROBE_TIMEOUT_MANIFEST_MS;
        final Map<String, String> headers = authHeaders();
        Thread worker = new Thread(new Runnable() {
            @Override
            public void run() {
                final float fps = FrameRateProbe.probe(url, mime, headers, timeoutMs);
                Log.d(TAG, "AFR probe " + FrameRateProbe.kindName(kind) + " fps=" + fps);
                uiHandler.post(new Runnable() {
                    @Override
                    public void run() {
                        preparePlayback(generation, seekAfterMs, fps);
                    }
                });
            }
        }, "afr-probe");
        worker.setDaemon(true);
        worker.start();
        // страховка: probe может зависнуть в MediaMetadataRetriever или сети
        uiHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                preparePlayback(generation, seekAfterMs, FrameRateProbe.NO_VALUE);
            }
        }, timeoutMs + PROBE_GRACE_MS);
    }

    /** Готовит поток один раз на генерацию: probe и таймаут не дублируются. */
    private void preparePlayback(int generation, long seekAfterMs, float probedFps) {
        if (generation != probeGeneration || playbackPrepared) {
            return;
        }
        preparing = false;
        if (player == null) {
            playbackPrepared = true;
            return;
        }
        if (probedFps > 0f) {
            lastFrameRate = probedFps;
            // ДО prepare(): первый кадр уже в нужном режиме дисплея.
            // playbackPrepared ещё false — по логу видно, что AFR был раньше.
            applyFrameRate(probedFps);
        }
        playbackPrepared = true;
        player.prepare();
        if (seekAfterMs > 0L) {
            player.seekTo(seekAfterMs);
            showResumeHint(seekAfterMs);
        }
        startProgress();
        showControls();
    }

    /** Заголовки нашего сервера: прокси Jellyfin и IPTV закрыты Basic auth. */
    private Map<String, String> authHeaders() {
        Map<String, String> headers = new HashMap<>();
        String user = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                .getString(MainActivity.KEY_USER, "");
        String pass = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                .getString(MainActivity.KEY_PASS, "");
        if (!user.isEmpty() || !pass.isEmpty()) {
            headers.put("Authorization", "Basic " + android.util.Base64.encodeToString(
                    (user + ":" + pass).getBytes(java.nio.charset.StandardCharsets.UTF_8),
                    android.util.Base64.NO_WRAP));
        }
        return headers;
    }

    /** Источник данных с Basic auth нашего сервера: прокси IPTV им закрыт. */
    private DataSource.Factory httpDataSource() {
        DefaultHttpDataSource.Factory upstream = new DefaultHttpDataSource.Factory()
                // с большим буфером дольше терпим паузу в сети, прежде чем
                // ExoPlayer начнёт переподключение
                .setConnectTimeoutMs(15_000)
                .setReadTimeoutMs(60_000)
                .setAllowCrossProtocolRedirects(true);
        Map<String, String> headers = authHeaders();
        if (!headers.isEmpty()) {
            upstream.setDefaultRequestProperties(headers);
        }
        return new CacheDataSource.Factory()
                .setCache(getStreamCache(getApplicationContext()))
                .setUpstreamDataSourceFactory(upstream)
                .setFlags(CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR);
    }

    /** Один SimpleCache на процесс: папка кэша должна быть залочена один раз. */
    private static synchronized SimpleCache getStreamCache(android.content.Context app) {
        if (streamCache == null) {
            streamCache = new SimpleCache(
                    new java.io.File(app.getFilesDir(), "stream_cache"),
                    new LeastRecentlyUsedCacheEvictor(STREAM_CACHE_MAX_BYTES),
                    new StandaloneDatabaseProvider(app));
        }
        return streamCache;
    }

    /** Стратегия AFR из настроек плеера: бесшовно / всегда / выкл. */
    private int afrStrategy() {
        return FrameRatePolicy.normalizeStrategy(
                getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                        .getInt(KEY_AFR_STRATEGY, FrameRatePolicy.STRATEGY_SEAMLESS));
    }

    private String afrStrategyLabel(int strategy) {
        switch (strategy) {
            case FrameRatePolicy.STRATEGY_ALWAYS:
                return "всегда (короткий чёрный экран)";
            case FrameRatePolicy.STRATEGY_OFF:
                return "выкл";
            default:
                return "только бесшовно";
        }
    }

    /** Переключает стратегию по кругу и сразу применяет её к текущему видео. */
    private void cycleAfrStrategy() {
        int next = (afrStrategy() + 1) % 3;
        getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                .edit().putInt(KEY_AFR_STRATEGY, next).apply();
        Log.i(TAG, "AFR strategy=" + next);
        if (next == FrameRatePolicy.STRATEGY_OFF) {
            resetFrameRate();
        } else if (lastFrameRate > 0f) {
            appliedFrameRate = 0f;
            applyFrameRate(lastFrameRate);
        }
        Toast.makeText(this, "AFR: " + afrStrategyLabel(next), Toast.LENGTH_SHORT).show();
    }

    /** Подстроить режим дисплея под частоту кадров контента. */
    private void applyFrameRate(float fps) {
        if (fps <= 0f) {
            return;
        }
        final int strategy = afrStrategy();
        if (strategy == FrameRatePolicy.STRATEGY_OFF) {
            return;
        }
        if (!FrameRatePolicy.shouldSwitch(fps, appliedFrameRate)) {
            return;
        }
        appliedFrameRate = fps;
        final float target = fps;
        if (Looper.myLooper() == Looper.getMainLooper()) {
            applyFrameRateNow(target, strategy);
        } else {
            surface.post(new Runnable() {
                @Override
                public void run() {
                    applyFrameRateNow(target, strategy);
                }
            });
        }
    }

    /**
     * Сам запрос к Surface/Display. Вызывается на UI-потоке: Display.Mode
     * задаётся атрибутами окна, а probe приходит уже в UI-поток.
     */
    private void applyFrameRateNow(float fps, int strategy) {
        int change = strategy == FrameRatePolicy.STRATEGY_ALWAYS
                ? Surface.CHANGE_FRAME_RATE_ALWAYS
                : Surface.CHANGE_FRAME_RATE_ONLY_IF_SEAMLESS;
        if (Build.VERSION.SDK_INT >= 30) {
            Surface target = videoSurface;
            if (target == null || !target.isValid()) {
                Log.d(TAG, "AFR " + fps + " отложен: Surface не готов");
                return;
            }
            // только бесшовное переключение: без чёрного экрана
            if (!setSurfaceFrameRate(target, fps,
                    Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE, change)) {
                // часть вендорских Android 11 не содержит этого метода
                setPreferredMode(bestModeFor(fps));
            }
        } else {
            setPreferredMode(bestModeFor(fps));
        }
        if (!playbackPrepared) {
            Log.d(TAG, "AFR applied before first frame");
        }
        Log.d(TAG, "AFR " + fps);
    }

    /** Вернуть режим дисплея к системному (при уходе с плеера). */
    private void resetFrameRate() {
        if (appliedFrameRate <= 0f) {
            return;
        }
        appliedFrameRate = 0f;
        if (Build.VERSION.SDK_INT >= 30) {
            Surface target = videoSurface;
            if (target != null && target.isValid()
                    && !setSurfaceFrameRate(target, 0f,
                            Surface.FRAME_RATE_COMPATIBILITY_DEFAULT,
                            Surface.CHANGE_FRAME_RATE_ONLY_IF_SEAMLESS)) {
                setPreferredMode(0);
            }
        } else {
            setPreferredMode(0);
        }
        Log.d(TAG, "AFR reset");
    }

    /**
     * Surface.setFrameRate появился в API 30, но вендорские прошивки его
     * вырезают (X96 X6, Android 11): прямой вызов падает с
     * NoSuchMethodError и роняет плеер. Поэтому — рефлексия; false значит,
     * что метода нет и нужен откат на Display.Mode.
     */
    private static boolean setSurfaceFrameRate(Surface surface, float fps,
                                               int compatibility, int change) {
        try {
            Method method = Surface.class.getMethod("setFrameRate",
                    float.class, int.class, int.class);
            method.invoke(surface, fps, compatibility, change);
            return true;
        } catch (NoSuchMethodException e) {
            Log.w(TAG, "Surface.setFrameRate нет в прошивке, AFR через режим дисплея");
            return false;
        } catch (ReflectiveOperationException e) {
            Log.w(TAG, "Surface.setFrameRate не сработал: " + e);
            return false;
        }
    }

    /** API 23–29: режим дисплея задаётся атрибутом окна. */
    private void setPreferredMode(int modeId) {
        WindowManager.LayoutParams attrs = getWindow().getAttributes();
        if (attrs.preferredDisplayModeId == modeId) {
            return;
        }
        attrs.preferredDisplayModeId = modeId;
        getWindow().setAttributes(attrs);
    }

    /** Ближайший по частоте режим дисплея; 0 — системный выбор. */
    private int bestModeFor(float fps) {
        Display display = getWindowManager().getDefaultDisplay();
        Display.Mode[] modes = display.getSupportedModes();
        int[] ids = new int[modes.length];
        float[] rates = new float[modes.length];
        for (int i = 0; i < modes.length; i++) {
            ids[i] = modes[i].getModeId();
            rates[i] = modes[i].getRefreshRate();
        }
        return FrameRatePolicy.nearestMode(fps, ids, rates);
    }

    /**
     * URL плана воспроизведения. Если бокс не умеет отдавать AC-3/E-AC-3
     * битстримом, просим сервер транскодировать звук в стерео AAC (PCM),
     * который обычный AudioTrack воспроизводит через HDMI/оптику.
     */
    static String planUrl(String origin, String itemId, android.content.Context context,
                          boolean forcePcm) {
        return planUrl(origin, itemId, context, forcePcm, null);
    }

    static String planUrl(String origin, String itemId, android.content.Context context,
                          boolean forcePcm, String quality) {
        AudioCapabilities caps = AudioCapabilities.getCapabilities(context);
        boolean pcm = forcePcm || (!caps.supportsEncoding(C.ENCODING_AC3)
                && !caps.supportsEncoding(C.ENCODING_E_AC3));
        return origin + "/api/play/" + itemId + PlayScheme.planQuery(pcm, quality);
    }

    static String planUrl(String origin, String itemId, android.content.Context context) {
        return planUrl(origin, itemId, context, false, null);
    }

    /** Что железо умеет отдавать в битстриме: видно в logcat при старте. */
    private void logAudioCapabilities() {
        AudioCapabilities caps = AudioCapabilities.getCapabilities(this);
        Log.i(TAG, "audio passthrough: AC3=" + caps.supportsEncoding(C.ENCODING_AC3)
                + " EAC3=" + caps.supportsEncoding(C.ENCODING_E_AC3)
                + " EAC3_JOC=" + caps.supportsEncoding(C.ENCODING_E_AC3_JOC)
                + " DTS=" + caps.supportsEncoding(C.ENCODING_DTS)
                + " DTS_HD=" + caps.supportsEncoding(C.ENCODING_DTS_HD)
                + " TRUEHD=" + caps.supportsEncoding(C.ENCODING_DOLBY_TRUEHD)
                + " AC4=" + caps.supportsEncoding(C.ENCODING_AC4));
    }

    private void showCues(CueGroup cueGroup) {
        if (subtitleView == null) {
            return;
        }
        StringBuilder text = new StringBuilder();
        android.graphics.Bitmap bitmap = null;
        for (Cue cue : cueGroup.cues) {
            if (cue.bitmap != null && bitmap == null) {
                bitmap = cue.bitmap;
            }
            if (cue.text == null) {
                continue;
            }
            if (text.length() > 0) {
                text.append('\n');
            }
            text.append(cue.text);
        }
        // PGS/DVD-дорожки — растровые: показываем картинку, текст прячем
        if (bitmap != null) {
            subtitleView.setVisibility(View.GONE);
            subtitleImage.setImageBitmap(bitmap);
            subtitleImage.setVisibility(View.VISIBLE);
            return;
        }
        subtitleImage.setVisibility(View.GONE);
        subtitleView.setText(text);
        subtitleView.setVisibility(text.length() == 0 ? View.GONE : View.VISIBLE);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private boolean isTrackMenuVisible() {
        return trackMenu != null && trackMenu.getVisibility() == View.VISIBLE;
    }

    /** Список дорожек: onlyType = C.TRACK_TYPE_AUDIO / TEXT, 0 — все. */
    private void showTrackMenu(int onlyType) {
        if (player == null || trackMenu == null) {
            return;
        }
        setControlsVisible(false);
        menuLabels.clear();
        menuActions.clear();
        menuDimmed.clear();
        boolean hasText = false;
        for (Tracks.Group group : player.getCurrentTracks().getGroups()) {
            int type = group.getType();
            if (type != C.TRACK_TYPE_AUDIO && type != C.TRACK_TYPE_TEXT) {
                continue;
            }
            if (onlyType != 0 && type != onlyType) {
                continue;
            }
            // Субтитры без поддержки не показываем: включить их всё равно
            // нельзя. Аудиодорожку показываем даже неподдержанную — она
            // реально есть в файле, и пользователь должен это видеть.
            if (type == C.TRACK_TYPE_TEXT && !group.isSupported()) {
                continue;
            }
            if (type == C.TRACK_TYPE_TEXT) {
                hasText = true;
            }
            for (int i = 0; i < group.length; i++) {
                boolean supported = group.isSupported() && group.isTrackSupported(i);
                if (type == C.TRACK_TYPE_TEXT && !supported) {
                    continue;
                }
                final Format format = group.getTrackFormat(i);
                String label = (type == C.TRACK_TYPE_AUDIO ? "Аудио: " : "Субтитры: ")
                        + trackLabel(format, i);
                if (!supported) {
                    label += " — не поддерживается устройством (запустите через Jellyfin)";
                }
                if (group.isTrackSelected(i)) {
                    label = "• " + label;
                }
                final Tracks.Group selectedGroup = group;
                final int index = i;
                menuLabels.add(label);
                menuDimmed.add(!supported);
                menuActions.add(new Runnable() {
                    @Override
                    public void run() {
                        if (supported) {
                            selectTrack(selectedGroup, index);
                        } else {
                            showUnsupportedAudio(format);
                        }
                    }
                });
            }
        }
        if (hasText && (onlyType == 0 || onlyType == C.TRACK_TYPE_TEXT)) {
            menuLabels.add("Субтитры: выключить");
            menuDimmed.add(false);
            menuActions.add(new Runnable() {
                @Override
                public void run() {
                    disableSubtitles();
                }
            });
        }
        if (onlyType == 0) {
            menuLabels.add("AFR: " + afrStrategyLabel(afrStrategy()));
            menuDimmed.add(false);
            menuActions.add(new Runnable() {
                @Override
                public void run() {
                    cycleAfrStrategy();
                }
            });
        }
        addCloseMenuItem();
        showMenuList();
    }

    /** Выбор качества текущего фильма или серии без выхода из плеера. */
    private void showQualityMenu() {
        if (trackMenu == null) {
            return;
        }
        if (itemId.isEmpty()) {
            toastLater("Выбор качества доступен для потока Jellyfin");
            return;
        }
        setControlsVisible(false);
        menuLabels.clear();
        menuActions.clear();
        menuDimmed.clear();
        addQualityMenuItem("", "Оригинал");
        addQualityMenuItem("1080p8", "1080p · 8 Мбит/с");
        addQualityMenuItem("1080p5", "1080p · 5 Мбит/с");
        addQualityMenuItem("720p3", "720p · 3 Мбит/с");
        addCloseMenuItem();
        showMenuList();
    }

    private void addQualityMenuItem(final String value, String label) {
        if (value.equals(quality)) {
            label = "• " + label;
        }
        menuLabels.add(label);
        menuDimmed.add(false);
        menuActions.add(new Runnable() {
            @Override
            public void run() {
                switchQuality(value);
            }
        });
    }

    private void addCloseMenuItem() {
        menuLabels.add("Закрыть");
        menuDimmed.add(false);
        menuActions.add(new Runnable() {
            @Override
            public void run() {
                hideTrackMenu();
            }
        });
    }

    private void showMenuList() {
        if (trackMenu == null) {
            return;
        }
        trackMenu.setAdapter(new ArrayAdapter<String>(this,
                android.R.layout.simple_list_item_1, menuLabels) {
            @Override
            public View getView(int position, View convertView, ViewGroup parent) {
                TextView view = (TextView) super.getView(position, convertView, parent);
                boolean dimmed = position < menuDimmed.size() && menuDimmed.get(position);
                view.setTextColor(dimmed ? 0xFF9E9E9E : 0xFFFFFFFF);
                view.setTextSize(18);
                view.setSingleLine(false);
                view.setMaxLines(3);
                view.setPadding(dp(24), dp(12), dp(24), dp(12));
                return view;
            }
        });
        trackMenu.setVisibility(View.VISIBLE);
        trackMenu.requestFocus();
    }

    /** Перезапуск текущего потока с выбранным качеством с той же позиции. */
    private void switchQuality(final String nextQuality) {
        if (player == null || itemId.isEmpty() || nextQuality.equals(quality)) {
            return;
        }
        final String previous = quality;
        final String targetId = itemId;
        final long position = Math.max(0L, player.getCurrentPosition());
        quality = nextQuality;
        Log.i(TAG, "quality switch -> " + quality + " at " + position);
        Toast.makeText(this, "Качество: " + PlayScheme.qualityLabel(nextQuality),
                Toast.LENGTH_SHORT).show();
        new Thread(new Runnable() {
            @Override
            public void run() {
                if (!playItem(targetId, position)) {
                    quality = previous;
                }
            }
        }, "cinepick-quality").start();
    }

    private void hideTrackMenu() {
        if (trackMenu != null) {
            trackMenu.setVisibility(View.GONE);
        }
        showControls();
    }

    private void selectTrack(Tracks.Group group, int index) {
        if (player == null) {
            return;
        }
        TrackSelectionParameters.Builder builder = player.getTrackSelectionParameters()
                .buildUpon()
                .setOverrideForType(new TrackSelectionOverride(group.getMediaTrackGroup(), index));
        if (group.getType() == C.TRACK_TYPE_TEXT) {
            builder.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false);
        }
        player.setTrackSelectionParameters(builder.build());
        Log.i(TAG, "track selected: type=" + group.getType() + " index=" + index);
        Toast.makeText(this, "Дорожка выбрана", Toast.LENGTH_SHORT).show();
    }

    /**
     * Дорожка есть в файле, но приставка её не поддерживает (например, DTS
     * на X96). Не переключаем плеер — предлагаем Jellyfin, который умеет
     * перекодировать звук.
     */
    private void showUnsupportedAudio(final Format format) {
        hideTrackMenu();
        String name = trackLabel(format, 0);
        String message = "Дорожка " + name + " есть в файле, но эта приставка "
                + "её не поддерживает.";
        if (fallbackUrl == null || fallbackUrl.isEmpty()) {
            Toast.makeText(this, message + " Jellyfin-ссылки для этого фильма нет.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("Звук не поддерживается")
                .setMessage(message + "\n\nJellyfin может перекодировать звук. "
                        + "Открыть фильм в Jellyfin?")
                .setPositiveButton("Открыть в Jellyfin", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        openFallback();
                    }
                })
                .setNegativeButton("Отмена", null)
                .show();
    }

    private void disableSubtitles() {
        if (player == null) {
            return;
        }
        player.setTrackSelectionParameters(player.getTrackSelectionParameters().buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                .build());
    }

    /** «RU · 5.1 · AC-3» или «Дорожка 2», если метаданных нет. */
    private String trackLabel(Format format, int index) {
        List<String> parts = new ArrayList<>();
        if (format.label != null && format.label.length() > 0) {
            parts.add(format.label.toString());
        }
        String language = format.language;
        if (language != null && !language.isEmpty() && !"und".equals(language)) {
            parts.add(language.toUpperCase(Locale.ROOT));
        }
        if (format.channelCount > 0 && format.channelCount <= 8) {
            parts.add(format.channelCount + "ch");
        }
        if (format.sampleMimeType != null) {
            int slash = format.sampleMimeType.indexOf('/');
            if (slash >= 0 && slash + 1 < format.sampleMimeType.length()) {
                parts.add(format.sampleMimeType.substring(slash + 1).toUpperCase(Locale.ROOT));
            }
        }
        if (parts.isEmpty()) {
            parts.add("Дорожка " + (index + 1));
        }
        return TextUtils.join(" · ", parts);
    }

    private void togglePlayback() {
        if (player == null) {
            return;
        }
        Log.i(TAG, "toggle isPlaying=" + player.isPlaying()
                + " playWhenReady=" + player.getPlayWhenReady()
                + " state=" + player.getPlaybackState());
        if (player.isPlaying()) {
            player.pause();
            Toast.makeText(this, "Пауза", Toast.LENGTH_SHORT).show();
        } else {
            player.play();
        }
        showControls();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (isTrackMenuVisible()) {
            if (keyCode == KeyEvent.KEYCODE_MENU || keyCode == KeyEvent.KEYCODE_BACK) {
                hideTrackMenu();
                return true;
            }
            return super.onKeyDown(keyCode, event);
        }
        if (keyCode == KeyEvent.KEYCODE_MENU) {
            showTrackMenu(0);
            return true;
        }
        // Панель прячется через 3 секунды и на пульте её видно только по
        // стрелке вверх: пользователь жал OK, звук ставился на паузу, а
        // кнопок не было. Первое нажатие любой клавиши (кроме Back) просто
        // показывает панель, второе — выполняет действие.
        if (controlsPanel != null && controlsPanel.getVisibility() != View.VISIBLE
                && keyCode != KeyEvent.KEYCODE_BACK) {
            showControls();
            return true;
        }
        // Фокус в ряду значков: стрелки и OK обрабатывает сам Android.
        if (isButtonFocused()) {
            if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
                clearButtonFocus();
                return true;
            }
            return super.onKeyDown(keyCode, event);
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_UP) {
            // вверх — показать панель и встать на первую кнопку
            showControls();
            focusFirstButton();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
            // у пульта без MENU дорожки открываются стрелкой вниз
            showTrackMenu(0);
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT
                || keyCode == KeyEvent.KEYCODE_MEDIA_REWIND) {
            seekBy(-10_000L);
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_RIGHT
                || keyCode == KeyEvent.KEYCODE_MEDIA_FAST_FORWARD) {
            seekBy(10_000L);
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE) {
            togglePlayback();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_MEDIA_PLAY) {
            if (player != null) {
                player.play();
                showControls();
            }
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_MEDIA_PAUSE) {
            if (player != null) {
                player.pause();
                showControls();
            }
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER) {
            togglePlayback();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            finish();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    /**
     * Вписать поверхность в экран с сохранением пропорций кадра.
     *
     * MediaCodec сам масштабирует кадр на размер поверхности
     * (VIDEO_SCALING_MODE_SCALE_TO_FIT), поэтому пропорции задаёт именно
     * поверхность. Без этого 4:3 и 2.39:1 растягивались на весь экран.
     */
    private void fitSurface(final VideoSize videoSize) {
        if (surface == null || root == null || videoSize.height <= 0) {
            return;
        }
        int videoWidth = videoSize.width;
        int videoHeight = videoSize.height;
        if (videoSize.unappliedRotationDegrees % 180 != 0) {
            int swap = videoWidth;
            videoWidth = videoHeight;
            videoHeight = swap;
        }
        final float ratio = videoWidth * Math.max(videoSize.pixelWidthHeightRatio, 0.01f)
                / videoHeight;
        if (!(ratio > 0.2f) || ratio > 5f) {
            return;
        }
        root.post(new Runnable() {
            @Override
            public void run() {
                int screenWidth = root.getWidth();
                int screenHeight = root.getHeight();
                if (screenWidth <= 0 || screenHeight <= 0) {
                    return;
                }
                int width = screenWidth;
                int height = Math.round(screenWidth / ratio);
                if (height > screenHeight) {
                    height = screenHeight;
                    width = Math.round(screenHeight * ratio);
                }
                FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(
                        width, height, Gravity.CENTER);
                // декодер отдаёт кадр на 4 строки ниже: поднимаем поверхность
                params.topMargin = -VIDEO_TOP_CROP_PX;
                surface.setLayoutParams(params);
                Log.i(TAG, "video " + videoSize.width + "x" + videoSize.height
                        + " ratio " + ratio + " -> " + width + "x" + height);
            }
        });
    }

    /** Заголовок в панели: для серий там уже «Сериал · S01E02 Название». */
    private void updateTitleView() {
        if (titleView == null) {
            return;
        }
        String text = currentTitle == null ? "" : currentTitle.trim();
        titleView.setText(text);
        titleView.setVisibility(text.isEmpty() ? View.GONE : View.VISIBLE);
        updateSeasonView();
    }

    /** Строка «Сезон 2 · Серия 5» под названием; у фильмов её нет. */
    private void updateSeasonView() {
        if (seasonView == null) {
            return;
        }
        if (currentSeason > 0 && currentEpisode > 0) {
            seasonView.setText("Сезон " + currentSeason + " · Серия " + currentEpisode);
            seasonView.setVisibility(View.VISIBLE);
        } else {
            seasonView.setText("");
            seasonView.setVisibility(View.GONE);
        }
        if (episodesButton != null) {
            episodesButton.setEnabled(currentSeason > 0 && !itemId.isEmpty());
        }
        if (qualityButton != null) {
            qualityButton.setEnabled(!itemId.isEmpty());
        }
    }

    private void startProgress() {
        if (itemId.isEmpty()) {
            return;
        }
        progressHandler.removeCallbacks(progressTick);
        progressHandler.postDelayed(progressTick, PROGRESS_INTERVAL_MS);
    }

    private void stopProgress() {
        progressHandler.removeCallbacks(progressTick);
    }

    private void postProgress(final boolean played) {
        if (itemId.isEmpty() || player == null) {
            return;
        }
        final long position = Math.max(0L, player.getCurrentPosition());
        new Thread(new Runnable() {
            @Override
            public void run() {
                sendProgress(position, played);
            }
        }, "cinepick-progress").start();
    }

    /** Остановить HLS-транскод Jellyfin (в фоне), если он ещё не остановлен. */
    private void sendStop(final String targetItem, final String session) {
        if (targetItem.isEmpty() || session.isEmpty()) {
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                sendStopRequest(targetItem, session);
            }
        }, "cinepick-stop").start();
    }

    private void sendStopRequest(String targetItem, String session) {
        String server = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                .getString(MainActivity.KEY_URL, "");
        String origin = MainActivity.originOf(server);
        if (origin == null) {
            return;
        }
        java.net.HttpURLConnection connection = null;
        try {
            java.net.URL url = new java.net.URL(origin + "/api/play/stop");
            connection = (java.net.HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(5000);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json");
            String user = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                    .getString(MainActivity.KEY_USER, "");
            String pass = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                    .getString(MainActivity.KEY_PASS, "");
            if (!user.isEmpty() || !pass.isEmpty()) {
                connection.setRequestProperty("Authorization", "Basic "
                        + android.util.Base64.encodeToString(
                                (user + ":" + pass).getBytes(
                                        java.nio.charset.StandardCharsets.UTF_8),
                                android.util.Base64.NO_WRAP));
            }
            org.json.JSONObject body = new org.json.JSONObject();
            body.put("item_id", targetItem);
            body.put("play_session_id", session);
            java.io.OutputStream out = connection.getOutputStream();
            out.write(body.toString().getBytes(
                    java.nio.charset.StandardCharsets.UTF_8));
            out.close();
            int code = connection.getResponseCode();
            if (code >= 400) {
                Log.d(TAG, "stop HTTP " + code);
            }
        } catch (Exception exc) {
            Log.d(TAG, "stop failed: " + exc);
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    /** Пишем позицию в CinePick: он сохраняет её в Jellyfin UserData. */
    private void sendProgress(long positionMs, boolean played) {
        String server = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                .getString(MainActivity.KEY_URL, "");
        String origin = MainActivity.originOf(server);
        if (origin == null) {
            return;
        }
        java.net.HttpURLConnection connection = null;
        try {
            java.net.URL url = new java.net.URL(origin + "/api/play/progress");
            connection = (java.net.HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(5000);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json");
            String user = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                    .getString(MainActivity.KEY_USER, "");
            String pass = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                    .getString(MainActivity.KEY_PASS, "");
            if (!user.isEmpty() || !pass.isEmpty()) {
                connection.setRequestProperty("Authorization", "Basic "
                        + android.util.Base64.encodeToString(
                                (user + ":" + pass).getBytes(
                                        java.nio.charset.StandardCharsets.UTF_8),
                                android.util.Base64.NO_WRAP));
            }
            org.json.JSONObject body = new org.json.JSONObject();
            body.put("item_id", itemId);
            body.put("position_ms", positionMs);
            body.put("played", played);
            java.io.OutputStream out = connection.getOutputStream();
            out.write(body.toString().getBytes(
                    java.nio.charset.StandardCharsets.UTF_8));
            out.close();
            int code = connection.getResponseCode();
            if (code >= 400) {
                Log.d(TAG, "progress HTTP " + code);
            }
        } catch (Exception exc) {
            Log.d(TAG, "progress failed: " + exc);
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    /** Если в файле есть звук, но ни одна дорожка не выбрана — предложить Jellyfin. */
    private void checkAudioTrack() {
        if (fallbackShown || itemId.isEmpty() || player == null) {
            return;
        }
        if (player.getPlayerError() != null) {
            return;
        }
        boolean hasAudio = false;
        boolean selected = false;
        for (Tracks.Group group : player.getCurrentTracks().getGroups()) {
            if (group.getType() != C.TRACK_TYPE_AUDIO) {
                continue;
            }
            // дорожки могут быть все неподдержанными (E-AC3 на оптике):
            // тогда selected останется false, и это надо показать, а не молчать
            hasAudio = true;
            if (!group.isSupported()) {
                continue;
            }
            for (int i = 0; i < group.length; i++) {
                if (group.isTrackSelected(i)) {
                    selected = true;
                }
            }
        }
        if (hasAudio && !selected) {
            showProblem("Звук этого файла не поддержан: нет декодера и нет "
                    + "passthrough. В Jellyfin звук перекодируется.");
        }
    }

    /**
     * DTS-ES 6.1 (7 каналов) на X96 не создаёт AudioTrack — плеер падал
     * с ошибкой и уходил в Jellyfin. Пробуем следующую дорожку: сначала
     * AC-3/E-AC3 5.1, потом стерео, DTS — в последнюю очередь.
     */
    /**
     * Декодер не поднялся с первого раза (частый случай после выхода из
     * приложения): даём системе освободить кодек и пробуем ещё раз.
     */
    private boolean retryDecoder(PlaybackException error) {
        int code = error.errorCode;
        if (code != PlaybackException.ERROR_CODE_DECODER_INIT_FAILED
                && code != PlaybackException.ERROR_CODE_DECODER_QUERY_FAILED) {
            return false;
        }
        decoderRetried = true;
        Log.w(TAG, "decoder init failed, retrying once: " + error.getErrorCodeName());
        progressHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (player == null) {
                    return;
                }
                player.prepare();
                player.setPlayWhenReady(true);
                showControls();
            }
        }, 1200L);
        return true;
    }

    private boolean retryWithAnotherAudio(PlaybackException error) {
        if (player == null || audioFallbacks >= 6) {
            return false;
        }
        int code = error.errorCode;
        if (code != PlaybackException.ERROR_CODE_AUDIO_TRACK_INIT_FAILED
                && code != PlaybackException.ERROR_CODE_AUDIO_TRACK_WRITE_FAILED) {
            return false;
        }
        Tracks tracks = player.getCurrentTracks();
        // 7 каналов не завелись — пробуем 5.1, 5.1 не завёлся — стерео.
        int failedChannels = selectedAudioChannels(tracks);
        int maxChannels = failedChannels > 6 ? 6 : 2;
        int bestScore = Integer.MAX_VALUE;
        Tracks.Group bestGroup = null;
        int bestIndex = -1;
        Format bestFormat = null;
        for (Tracks.Group group : tracks.getGroups()) {
            if (group.getType() != C.TRACK_TYPE_AUDIO || !group.isSupported()) {
                continue;
            }
            for (int i = 0; i < group.length; i++) {
                if (!group.isTrackSupported(i)) {
                    continue;
                }
                Format format = group.getTrackFormat(i);
                if (format.channelCount > maxChannels) {
                    continue;
                }
                String key = group.getMediaTrackGroup().id + ":" + i;
                if (audioTried.contains(key)) {
                    continue;
                }
                int score = audioScore(format);
                if (score < bestScore) {
                    bestScore = score;
                    bestGroup = group;
                    bestIndex = i;
                    bestFormat = format;
                }
            }
        }
        if (bestGroup == null || bestFormat == null) {
            return false;
        }
        long position = player.getCurrentPosition();
        audioTried.add(bestGroup.getMediaTrackGroup().id + ":" + bestIndex);
        audioFallbacks++;
        selectTrack(bestGroup, bestIndex);
        Log.i(TAG, "audio fallback #" + audioFallbacks + ": "
                + bestFormat.sampleMimeType + " ch=" + bestFormat.channelCount
                + " lang=" + bestFormat.language
                + " code=" + error.getErrorCodeName());
        Toast.makeText(this, "Звук не поддержан, включаю другую дорожку",
                Toast.LENGTH_SHORT).show();
        player.prepare();
        player.seekTo(position);
        player.play();
        return true;
    }

    /** Сколько каналов у дорожки, на которой плеер упал. */
    private static int selectedAudioChannels(Tracks tracks) {
        for (Tracks.Group group : tracks.getGroups()) {
            if (group.getType() != C.TRACK_TYPE_AUDIO) {
                continue;
            }
            for (int i = 0; i < group.length; i++) {
                if (group.isTrackSelected(i)) {
                    return group.getTrackFormat(i).channelCount;
                }
            }
        }
        return 8;
    }

    /** Чем меньше — тем безопаснее дорожка для HDMI-вывода. */
    private static int audioScore(Format format) {
        String mime = format.sampleMimeType == null ? "" : format.sampleMimeType;
        int channels = format.channelCount;
        int tier;
        if (mime.startsWith("audio/ac3") || mime.startsWith("audio/eac3")) {
            tier = channels > 2 ? 0 : 2;
        } else if (mime.contains("dts")) {
            tier = channels > 6 ? 4 : 3;
        } else if (mime.startsWith("audio/")) {
            tier = channels > 2 ? 1 : 2;
        } else {
            tier = 5;
        }
        boolean russian = "ru".equalsIgnoreCase(format.language);
        return tier * 2 + (russian ? 0 : 1);
    }

    /** Ошибка источника, после которой имеет смысл переподключиться. */
    private static boolean retryableStreamError(PlaybackException error) {
        switch (error.errorCode) {
            case PlaybackException.ERROR_CODE_IO_BAD_HTTP_STATUS:
            case PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED:
            case PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT:
            case PlaybackException.ERROR_CODE_IO_UNSPECIFIED:
            case PlaybackException.ERROR_CODE_TIMEOUT:
                return true;
            default:
                return false;
        }
    }

    /**
     * Перезапросить поток с текущей позиции.
     *
     * Нужно для перезапуска api во время просмотра: контейнер отвечает 502
     * на несколько секунд, и раньше это навсегда останавливало фильм.
     */
    private void resetVideoWatchdog() {
        progressHandler.removeCallbacks(videoFrameCheck);
        videoFrameRendered = false;
        videoProblemShown = false;
        videoCodecString = "";
    }

    /**
     * Звук идёт, а первый кадр так и не отрисовался. Частый случай на X96:
     * H.264 High 10 (10-bit) не декодируется железом, при этом Media3 не
     * присылает onPlayerError — плеер просто остаётся чёрным.
     */
    private void checkVideoFrames() {
        if (player == null || videoFrameRendered || videoProblemShown
                || fallbackShown || !hasVideoGroup()) {
            return;
        }
        if (player.getPlaybackState() != Player.STATE_READY || !player.isPlaying()) {
            progressHandler.postDelayed(videoFrameCheck, 3000L);
            return;
        }
        videoProblemShown = true;
        // чёрный экран с играющим звуком сбивает с толку: ставим паузу
        player.pause();
        String detail = videoProblemDetail();
        showProblem("Звук идёт, но картинки нет: " + detail
                + " Jellyfin перекодирует видео.");
    }

    private boolean hasVideoGroup() {
        if (player == null) {
            return false;
        }
        for (Tracks.Group group : player.getCurrentTracks().getGroups()) {
            if (group.getType() == C.TRACK_TYPE_VIDEO) {
                return true;
            }
        }
        return false;
    }

    private String videoProblemDetail() {
        String codec = videoCodecString == null
                ? "" : videoCodecString.toLowerCase(java.util.Locale.ROOT);
        // avc1.6e — High 10 (10-bit), avc1.7a — High 4:2:2, avc1.f4 — 4:4:4.
        if (codec.startsWith("avc1.6e") || codec.startsWith("avc1.7a")
                || codec.startsWith("avc1.f4")) {
            return "файл в H.264 10-bit (High 10), эта приставка такой профиль "
                    + "не декодирует.";
        }
        if (codec.startsWith("vc-1") || codec.startsWith("wvc1")) {
            return "файл в VC-1, эта приставка его не декодирует.";
        }
        String shown = videoCodecString == null || videoCodecString.isEmpty()
                ? "неизвестен" : videoCodecString;
        return "декодер видео не запустился (формат " + shown + ").";
    }

    private boolean retryStream(PlaybackException error) {
        if (player == null || streamUrl.isEmpty() || !retryableStreamError(error)) {
            return false;
        }
        if (streamRetries >= MAX_STREAM_RETRIES) {
            reconnecting = false;
            return false;
        }
        streamRetries++;
        reconnecting = true;
        final long position = Math.max(0L, player.getCurrentPosition());
        Log.i(TAG, "stream retry #" + streamRetries + " after "
                + error.getErrorCodeName() + " at " + position);
        stateView.setText("Переподключение…");
        showControls();
        uiHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (player == null) {
                    return;
                }
                MediaItem.Builder item = new MediaItem.Builder().setUri(Uri.parse(streamUrl));
                if (!streamMime.isEmpty()) {
                    item.setMimeType(streamMime);
                }
                player.setMediaItem(item.build());
                player.prepare();
                if (position > 0L) {
                    player.seekTo(position);
                }
                player.setPlayWhenReady(true);
                progressHandler.removeCallbacks(videoFrameCheck);
                progressHandler.postDelayed(videoFrameCheck, VIDEO_FRAME_TIMEOUT_MS);
            }
        }, STREAM_RETRY_DELAY_MS);
        return true;
    }

    private boolean showProblem(String message) {
        if (fallbackShown) {
            return false;
        }
        fallbackShown = true;
        if (fallbackUrl.isEmpty()) {
            Toast.makeText(this, message, Toast.LENGTH_LONG).show();
            return true;
        }
        new AlertDialog.Builder(this)
                .setTitle("Проблема с воспроизведением")
                .setMessage(message)
                .setPositiveButton("Открыть в Jellyfin",
                        new DialogInterface.OnClickListener() {
                            @Override
                            public void onClick(DialogInterface dialog, int which) {
                                openFallback();
                            }
                        })
                .setNegativeButton("Закрыть", null)
                .show();
        return true;
    }

    /** Возврат в WebView на карточку Jellyfin: он умеет перекодировать. */
    private void openFallback() {
        android.content.Intent intent =
                new android.content.Intent(this, MainActivity.class);
        intent.putExtra(MainActivity.EXTRA_OPEN_URL, fallbackUrl);
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_CLEAR_TOP
                | android.content.Intent.FLAG_ACTIVITY_SINGLE_TOP);
        startActivity(intent);
        finish();
    }

    private void setControlsVisible(boolean visible) {
        if (controlsPanel == null) {
            return;
        }
        controlsPanel.setVisibility(visible ? View.VISIBLE : View.GONE);
        if (!visible && isButtonFocused()) {
            clearButtonFocus();
        }
        if (subtitleView != null) {
            subtitleView.setPadding(dp(32), 0, dp(32), visible ? dp(150) : dp(48));
        }
        if (subtitleImage != null) {
            FrameLayout.LayoutParams params =
                    (FrameLayout.LayoutParams) subtitleImage.getLayoutParams();
            params.bottomMargin = visible ? dp(150) : dp(48);
            subtitleImage.setLayoutParams(params);
        }
        uiHandler.removeCallbacks(hideControls);
        if (visible) {
            uiHandler.postDelayed(hideControls, HIDE_DELAY_MS);
        }
    }

    private void showControls() {
        setControlsVisible(true);
        updateControls();
    }

    private void updateControls() {
        if (player == null || timeView == null) {
            return;
        }
        long position = Math.max(0L, player.getCurrentPosition());
        long duration = player.getDuration();
        boolean live = duration <= 0 || duration == C.TIME_UNSET;
        if (live) {
            seekBar.setVisibility(View.GONE);
            timeView.setText(formatTime(position) + " · прямой эфир");
        } else {
            seekBar.setVisibility(View.VISIBLE);
            if (!seeking) {
                seekBar.setProgress((int) Math.min(1000L, position * 1000L / duration));
            }
            timeView.setText(formatTime(position) + " / " + formatTime(duration));
        }
        if (playPauseButton != null) {
            playPauseButton.setKind(player.isPlaying() ? IconButton.PAUSE : IconButton.PLAY);
        }
        if (prevButton != null) {
            prevButton.setEnabled(!prevItemId.isEmpty());
        }
        if (nextButton != null) {
            nextButton.setEnabled(!nextItemId.isEmpty());
        }
        int state = player.getPlaybackState();
        if (reconnecting) {
            stateView.setText("Переподключение…");
        } else if (preparing) {
            stateView.setText("Подготовка…");
        } else if (state == Player.STATE_BUFFERING) {
            stateView.setText("Буферизация…");
        } else if (state == Player.STATE_ENDED) {
            stateView.setText("Конец");
        } else if (!player.isPlaying()) {
            stateView.setText("Пауза");
        } else {
            stateView.setText("");
        }
    }

    /** Ряд значков: назад по сериям, пауза, вперёд, субтитры, звук. */
    private LinearLayout buildButtonRow() {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER);

        prevButton = new IconButton(this, IconButton.PREV, dp(40));
        playPauseButton = new IconButton(this, IconButton.PLAY, dp(40));
        nextButton = new IconButton(this, IconButton.NEXT, dp(40));
        subtitlesButton = new IconButton(this, IconButton.SUBTITLES, dp(40));
        audioButton = new IconButton(this, IconButton.AUDIO, dp(40));
        episodesButton = new IconButton(this, IconButton.EPISODES, dp(40));
        qualityButton = new IconButton(this, IconButton.QUALITY, dp(40));

        prevButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                stepEpisode(-1);
            }
        });
        nextButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                stepEpisode(1);
            }
        });
        playPauseButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                togglePlayback();
            }
        });
        subtitlesButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showTrackMenu(C.TRACK_TYPE_TEXT);
            }
        });
        audioButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showTrackMenu(C.TRACK_TYPE_AUDIO);
            }
        });
        episodesButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showSeasonsDialog();
            }
        });
        qualityButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showQualityMenu();
            }
        });

        int gap = dp(8);
        IconButton[] buttons = {
            prevButton, playPauseButton, nextButton, subtitlesButton, audioButton,
            episodesButton, qualityButton
        };
        for (IconButton button : buttons) {
            LinearLayout.LayoutParams params =
                    new LinearLayout.LayoutParams(dp(40), dp(40));
            params.setMargins(gap, 0, gap, 0);
            row.addView(button, params);
        }
        prevButton.setEnabled(false);
        nextButton.setEnabled(false);
        episodesButton.setEnabled(false);
        qualityButton.setEnabled(false);
        return row;
    }


    /** Выбор сезона и серии: сначала сезоны, потом серии выбранного сезона. */
    private void showSeasonsDialog() {
        if (itemId.isEmpty()) {
            return;
        }
        final String origin = serverOrigin();
        if (origin == null) {
            return;
        }
        final String address = origin + "/api/play/" + itemId + "/seasons";
        new Thread(new Runnable() {
            @Override
            public void run() {
                final org.json.JSONObject data = getJson(address);
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        openSeasons(data);
                    }
                });
            }
        }, "cinepick-seasons").start();
    }

    private void openSeasons(final org.json.JSONObject data) {
        if (isFinishing()) {
            return;
        }
        final org.json.JSONArray seasons = data == null ? null : data.optJSONArray("seasons");
        if (seasons == null || seasons.length() == 0) {
            Toast.makeText(this, "Серии не найдены", Toast.LENGTH_SHORT).show();
            return;
        }
        String[] labels = new String[seasons.length()];
        for (int index = 0; index < seasons.length(); index++) {
            org.json.JSONObject season = seasons.optJSONObject(index);
            int number = season == null ? 0 : season.optInt("season", 0);
            org.json.JSONArray episodes = season == null ? null : season.optJSONArray("episodes");
            int count = episodes == null ? 0 : episodes.length();
            labels[index] = "Сезон " + number + " · " + count + " серий";
        }
        new AlertDialog.Builder(this)
                .setTitle("Выбор серии")
                .setItems(labels, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        openSeasonEpisodes(seasons.optJSONObject(which));
                    }
                })
                .setNegativeButton("Отмена", null)
                .show();
    }

    private void openSeasonEpisodes(final org.json.JSONObject season) {
        if (season == null) {
            return;
        }
        final org.json.JSONArray episodes = season.optJSONArray("episodes");
        if (episodes == null || episodes.length() == 0) {
            Toast.makeText(this, "В этом сезоне нет серий", Toast.LENGTH_SHORT).show();
            return;
        }
        String[] labels = new String[episodes.length()];
        for (int index = 0; index < episodes.length(); index++) {
            org.json.JSONObject episode = episodes.optJSONObject(index);
            int number = episode == null ? 0 : episode.optInt("number", 0);
            String name = episode == null ? "" : episode.optString("name", "");
            boolean watched = episode != null && episode.optBoolean("watched", false);
            labels[index] = number + ". " + name + (watched ? " ✓" : "");
        }
        new AlertDialog.Builder(this)
                .setTitle("Сезон " + season.optInt("season", 0))
                .setItems(labels, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        org.json.JSONObject episode = episodes.optJSONObject(which);
                        final String target =
                                episode == null ? "" : episode.optString("item_id", "");
                        if (target.isEmpty() || target.equals(itemId)) {
                            return;
                        }
                        new Thread(new Runnable() {
                            @Override
                            public void run() {
                                playItem(target);
                            }
                        }, "cinepick-episode-pick").start();
                    }
                })
                .setNegativeButton("Отмена", null)
                .show();
    }

    private boolean isButtonFocused() {
        IconButton[] buttons = {
            prevButton, playPauseButton, nextButton, subtitlesButton, audioButton,
            episodesButton, qualityButton
        };
        for (IconButton button : buttons) {
            if (button != null && button.isFocused()) {
                return true;
            }
        }
        return false;
    }

    private void focusFirstButton() {
        if (playPauseButton != null) {
            playPauseButton.requestFocus();
        }
    }

    private void clearButtonFocus() {
        if (root != null) {
            root.requestFocus();
        }
    }

    private void seekToFraction(float fraction) {
        if (player == null) {
            return;
        }
        if (!player.isCurrentMediaItemSeekable()) {
            stateView.setText("Перемотка недоступна");
            return;
        }
        long duration = player.getDuration();
        if (duration <= 0 || duration == C.TIME_UNSET) {
            return;
        }
        long target = (long) (duration * Math.max(0f, Math.min(1f, fraction)));
        player.seekTo(Math.min(target, duration - 1000L));
        Log.d(TAG, "seek to " + target + " (" + fraction + ")");
        updateControls();
        scheduleHideControls();
    }

    /** Соседняя серия: -1 назад, +1 вперёд. Для фильма кнопки выключены. */
    private void stepEpisode(final int direction) {
        final String target = direction < 0 ? prevItemId : nextItemId;
        if (target.isEmpty() || player == null) {
            return;
        }
        Log.i(TAG, "step episode " + direction + " -> " + target);
        postProgress(player.getCurrentPosition() >= player.getDuration() - 5000L);
        new Thread(new Runnable() {
            @Override
            public void run() {
                playItem(target);
            }
        }, "cinepick-episode").start();
    }

    /** Загрузить соседние серии текущего эпизода. */
    private void loadAdjacent() {
        if (itemId.isEmpty()) {
            applyAdjacent(null, null);
            return;
        }
        final String origin = serverOrigin();
        if (origin == null) {
            applyAdjacent(null, null);
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                org.json.JSONObject data = getJson(origin + "/api/play/" + itemId + "/adjacent");
                org.json.JSONObject prev = data == null ? null : data.optJSONObject("prev");
                org.json.JSONObject next = data == null ? null : data.optJSONObject("next");
                applyAdjacent(prev, next);
            }
        }, "cinepick-adjacent").start();
    }

    private void applyAdjacent(final org.json.JSONObject prev, final org.json.JSONObject next) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                prevItemId = prev == null ? "" : prev.optString("item_id", "");
                nextItemId = next == null ? "" : next.optString("item_id", "");
                if (prevButton != null) {
                    prevButton.setEnabled(!prevItemId.isEmpty());
                }
                if (nextButton != null) {
                    nextButton.setEnabled(!nextItemId.isEmpty());
                }
            }
        });
    }

    /** План другой серии: адрес, mime, позиция — и запускаем её на этом же экране. */
    private void playItem(final String targetId) {
        playItem(targetId, -1L);
    }

    /**
     * План серии или переключение качества. startOverrideMs >= 0 — продолжить
     * с этой позиции (смена качества), иначе берём позицию из Jellyfin.
     */
    private boolean playItem(final String targetId, final long startOverrideMs) {
        final String origin = serverOrigin();
        if (origin == null) {
            return false;
        }
        org.json.JSONObject plan = getJson(
                planUrl(origin, targetId, this, forcePcm, quality));
        if (plan == null) {
            toastLater(startOverrideMs >= 0
                    ? "Не удалось переключить качество"
                    : "Не удалось открыть серию");
            return false;
        }
        final String playableId = plan.optString("item_id", targetId);
        final String url = origin + plan.optString("url", "");
        final String mime = plan.optString("mime", "");
        final long position = startOverrideMs >= 0
                ? startOverrideMs
                : plan.optLong("position_ms", 0L);
        final String fallback = plan.optString("fallback_url", "");
        final String title = plan.optString("title", "");
        final int season = plan.optInt("season", 0);
        final int episode = plan.optInt("episode", 0);
        final String nextSession = plan.optString("play_session_id", "");
        // Новый план получен — старый HLS-транскод больше не нужен: гасим его,
        // чтобы ffmpeg не писал сегменты до таймаута бездействия.
        final String previousItem = itemId;
        final String previousSession = playSessionId;
        if (!previousSession.isEmpty()) {
            playSessionId = "";
            sendStop(previousItem, previousSession);
        }
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (player == null) {
                    return;
                }
                itemId = playableId;
                playSessionId = nextSession;
                fallbackUrl = fallback;
                currentTitle = title;
                currentSeason = season;
                currentEpisode = episode;
                updateTitleView();
                fallbackShown = false;
                // Новая серия — новый источник: иначе retryStream после 502
                // перезапросит URL предыдущей серии.
                streamUrl = url;
                streamMime = mime;
                streamRetries = 0;
                reconnecting = false;
                decoderRetried = false;
                audioTried.clear();
                audioFallbacks = 0;
                resetVideoWatchdog();
                MediaItem.Builder builder = new MediaItem.Builder().setUri(Uri.parse(url));
                if (!mime.isEmpty()) {
                    builder.setMimeType(mime);
                }
                player.setMediaItem(builder.build());
                player.setPlayWhenReady(true);
                beginPlayback(url, mime, position > 0 ? position : 0L);
                showControls();
                loadAdjacent();
            }
        });
        return true;
    }

    private void toastLater(final String text) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                Toast.makeText(PlayerActivity.this, text, Toast.LENGTH_SHORT).show();
            }
        });
    }

    private String serverOrigin() {
        String server = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                .getString(MainActivity.KEY_URL, "");
        return MainActivity.originOf(server);
    }

    /** GET JSON с Basic auth: тем же логином, что и поток. */
    private org.json.JSONObject getJson(String address) {
        java.net.HttpURLConnection connection = null;
        try {
            java.net.URL url = new java.net.URL(address);
            connection = (java.net.HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(8000);
            String user = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                    .getString(MainActivity.KEY_USER, "");
            String pass = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
                    .getString(MainActivity.KEY_PASS, "");
            if (!user.isEmpty() || !pass.isEmpty()) {
                connection.setRequestProperty("Authorization", "Basic "
                        + android.util.Base64.encodeToString(
                                (user + ":" + pass).getBytes(
                                        java.nio.charset.StandardCharsets.UTF_8),
                                android.util.Base64.NO_WRAP));
            }
            if (connection.getResponseCode() >= 400) {
                Log.d(TAG, "GET " + address + " -> " + connection.getResponseCode());
                return null;
            }
            java.io.InputStream in = connection.getInputStream();
            java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int read;
            while ((read = in.read(buf)) > 0) {
                out.write(buf, 0, read);
            }
            in.close();
            return new org.json.JSONObject(out.toString("UTF-8"));
        } catch (Exception exc) {
            Log.d(TAG, "GET " + address + " failed: " + exc);
            return null;
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    private void seekBy(long deltaMs) {
        if (player == null) {
            return;
        }
        showControls();
        if (!player.isCurrentMediaItemSeekable()) {
            stateView.setText("Перемотка недоступна");
            return;
        }
        long duration = player.getDuration();
        long target = Math.max(0L, player.getCurrentPosition() + deltaMs);
        if (duration > 0 && duration != C.TIME_UNSET) {
            target = Math.min(duration - 1000L, target);
        }
        player.seekTo(target);
        Log.d(TAG, "seek by " + deltaMs + " -> " + target);
        updateControls();
        scheduleHideControls();
    }

    private void scheduleHideControls() {
        uiHandler.removeCallbacks(hideControls);
        uiHandler.postDelayed(hideControls, HIDE_DELAY_MS);
    }

    /** «12:34» или «1:02:03». */
    private String formatTime(long ms) {
        if (ms <= 0) {
            return "0:00";
        }
        long total = ms / 1000L;
        long hours = total / 3600L;
        long minutes = (total % 3600L) / 60L;
        long seconds = total % 60L;
        if (hours > 0) {
            return String.format(Locale.ROOT, "%d:%02d:%02d", hours, minutes, seconds);
        }
        return String.format(Locale.ROOT, "%d:%02d", minutes, seconds);
    }

    private void showResumeHint(long positionMs) {
        if (resumeHint == null) {
            return;
        }
        resumeHint.setText("Продолжаем с " + formatTime(positionMs));
        resumeHint.setVisibility(View.VISIBLE);
        uiHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (resumeHint != null) {
                    resumeHint.setVisibility(View.GONE);
                }
            }
        }, 5000L);
    }

    private void hideSystemUi() {
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
        );
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (player != null && wasPlaying) {
            wasPlaying = false;
            player.play();
        }
        if (lastFrameRate > 0f) {
            applyFrameRate(lastFrameRate);
        }
        startProgress();
        uiHandler.removeCallbacks(uiTick);
        uiHandler.post(uiTick);
        showControls();
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (player != null) {
            wasPlaying = player.isPlaying();
            player.pause();
        }
    }

    @Override
    protected void onStop() {
        stopProgress();
        postProgress(false);
        final String stopItem = itemId;
        final String stopSession = playSessionId;
        playSessionId = "";
        sendStop(stopItem, stopSession);
        resetFrameRate();
        uiHandler.removeCallbacks(uiTick);
        uiHandler.removeCallbacks(hideControls);
        // Уходя из плеера, освобождаем звук. На паузе tinyplay стоит на SIGSTOP
        // и продолжает держать оптическую карту — без этого Jellyfin, hdrezka
        // и остальные приложения остаются без звука до перезагрузки.
        if (player != null) {
            player.release();
            player = null;
        }
        // Даже если sink уже отпустил карту, добиваем осиротевший tinyplay и
        // ждём выхода процесса: следующее приложение не должно получить PCM
        // в момент, когда карта ещё занята.
        TinyalsaAudioSink.killStrayTinyplay();
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        stopProgress();
        // probe, запущенный для этого экрана, больше не должен готовить поток
        probeGeneration++;
        uiHandler.removeCallbacksAndMessages(null);
        progressHandler.removeCallbacksAndMessages(null);
        if (player != null) {
            player.release();
            player = null;
        }
        super.onDestroy();
    }
}
