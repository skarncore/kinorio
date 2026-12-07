package com.cinepick.tv;

import android.media.MediaMetadataRetriever;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Частота кадров до prepare() (D-071): AFR успевает переключить режим
 * дисплея до первого кадра, а не после старта декодера.
 *
 * Источники частоты:
 * <ul>
 *   <li>MKV/WebM — первые 256 КиБ файла (Range-запрос) и разбор EBML:
 *       Tracks → TrackEntry → DefaultDuration или Video/FrameRate;</li>
 *   <li>MP4/MOV — {@link MediaMetadataRetriever} и
 *       {@code METADATA_KEY_CAPTURE_FRAMERATE} (API 24+);</li>
 *   <li>HLS — {@code FRAME-RATE} в master-плейлисте;</li>
 *   <li>DASH — {@code frameRate} у видео-Representation/AdaptationSet.</li>
 * </ul>
 *
 * {@link #probe} блокирующий: вызывать только в фоновом потоке. Сеть
 * ограничена дедлайном, любая ошибка означает {@link #NO_VALUE} — тогда
 * AFR остаётся на прежнем пути через onVideoInputFormatChanged.
 *
 * Разбор контейнеров вынесен в чистые static-функции и проверяется
 * JVM-тестами без сети и приставки.
 */
final class FrameRateProbe {

    /** Частота неизвестна: переключать режим не по чему. */
    static final float NO_VALUE = -1f;

    /** Сколько ждём probe, прежде чем готовить поток без AFR. */
    static final long DEFAULT_DEADLINE_MS = 1500L;

    static final int KIND_UNKNOWN = 0;
    static final int KIND_MKV = 1;
    static final int KIND_MP4 = 2;
    static final int KIND_HLS = 3;
    static final int KIND_DASH = 4;

    // 256 КиБ хватает на заголовки Matroska: Tracks идёт до первого Cluster.
    private static final int HEAD_BYTES = 256 * 1024;
    // Манифесты HLS/DASH: с запасом, но без риска вытянуть гигабайт.
    private static final int TEXT_BYTES = 512 * 1024;
    private static final int CONNECT_TIMEOUT_MS = 1500;

    // EBML/Matroska.
    private static final long ID_EBML = 0x1A45DFA3L;
    private static final long ID_SEGMENT = 0x18538067L;
    private static final long ID_TRACKS = 0x1654AE6BL;
    private static final long ID_TRACK_ENTRY = 0xAEL;
    private static final long ID_TRACK_TYPE = 0x83L;
    private static final long ID_DEFAULT_DURATION = 0x23E383L;
    private static final long ID_VIDEO = 0xE0L;
    private static final long ID_VIDEO_FRAME_RATE = 0x2383E3L;
    private static final int TRACK_TYPE_VIDEO = 1;

    private static final String TAG = "CinePickPlayer";

    private static final Pattern HLS_FRAME_RATE = Pattern.compile(
            "FRAME-RATE\\s*=\\s*\"?([0-9]+(?:\\.[0-9]+)?)", Pattern.CASE_INSENSITIVE);
    private static final Pattern DASH_TAG = Pattern.compile(
            "<(AdaptationSet|Representation)\\b([^>]*)>", Pattern.CASE_INSENSITIVE);
    private static final Pattern DASH_ATTR = Pattern.compile(
            "([a-zA-Z:]+)\\s*=\\s*\"([^\"]*)\"");

    private FrameRateProbe() {
    }

    /** Тип источника по MIME и расширению URL (прокси-адреса бывают без него). */
    static int kindFor(String url, String mime) {
        String m = mime == null ? "" : mime.toLowerCase(Locale.ROOT);
        String path = url == null ? "" : url.toLowerCase(Locale.ROOT);
        int query = path.indexOf('?');
        if (query >= 0) {
            path = path.substring(0, query);
        }
        int fragment = path.indexOf('#');
        if (fragment >= 0) {
            path = path.substring(0, fragment);
        }
        if (m.contains("mpegurl") || m.contains("vnd.apple") || path.endsWith(".m3u8")) {
            return KIND_HLS;
        }
        if (m.contains("dash+xml") || path.endsWith(".mpd")) {
            return KIND_DASH;
        }
        if (m.contains("matroska") || m.contains("webm")
                || path.endsWith(".mkv") || path.endsWith(".webm")) {
            return KIND_MKV;
        }
        if (m.equals("video/mp4") || m.contains("quicktime")
                || path.endsWith(".mp4") || path.endsWith(".m4v") || path.endsWith(".mov")) {
            return KIND_MP4;
        }
        return KIND_UNKNOWN;
    }

    static String kindName(int kind) {
        switch (kind) {
            case KIND_MKV:
                return "mkv";
            case KIND_MP4:
                return "mp4";
            case KIND_HLS:
                return "hls";
            case KIND_DASH:
                return "dash";
            default:
                return "unknown";
        }
    }

    /**
     * Узнать частоту кадров до старта воспроизведения.
     *
     * @param headers заголовки запроса (Basic auth нашего сервера)
     * @return fps или {@link #NO_VALUE}; исключения наружу не выходят
     */
    static float probe(String url, String mime, Map<String, String> headers, long deadlineMs) {
        if (url == null || url.isEmpty()) {
            return NO_VALUE;
        }
        int kind = kindFor(url, mime);
        long deadline = System.currentTimeMillis() + Math.max(200L, deadlineMs);
        try {
            switch (kind) {
                case KIND_MKV:
                    return probeMatroska(url, headers, deadline);
                case KIND_HLS:
                    return parseHlsFrameRate(fetchText(url, headers, deadline));
                case KIND_DASH:
                    return parseDashFrameRate(fetchText(url, headers, deadline));
                case KIND_MP4:
                    return probeMp4(url, headers);
                default:
                    return NO_VALUE;
            }
        } catch (Throwable e) {
            // probe — подсказка, а не условие старта: любая ошибка = NO_VALUE
            android.util.Log.w(TAG, "AFR probe " + kindName(kind) + " не удался: " + e);
            return NO_VALUE;
        }
    }

    private static float probeMatroska(String url, Map<String, String> headers, long deadline)
            throws IOException {
        byte[] head = fetchBytes(url, headers, deadline, HEAD_BYTES, true);
        return parseMkvFrameRate(head, head.length);
    }

    private static float probeMp4(String url, Map<String, String> headers) {
        // METADATA_KEY_CAPTURE_FRAMERATE появился в API 24
        if (android.os.Build.VERSION.SDK_INT < 24) {
            return NO_VALUE;
        }
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        try {
            if (headers == null || headers.isEmpty()) {
                retriever.setDataSource(url);
            } else {
                retriever.setDataSource(url, new HashMap<>(headers));
            }
            String value = retriever.extractMetadata(
                    MediaMetadataRetriever.METADATA_KEY_CAPTURE_FRAMERATE);
            return parseFrameRateValue(value);
        } catch (Throwable e) {
            android.util.Log.w(TAG, "AFR probe mp4 не удался: " + e);
            return NO_VALUE;
        } finally {
            try {
                retriever.release();
            } catch (Throwable ignored) {
                // release() на кривом файле тоже может бросить
            }
        }
    }

    private static String fetchText(String url, Map<String, String> headers, long deadline)
            throws IOException {
        byte[] body = fetchBytes(url, headers, deadline, TEXT_BYTES, false);
        return new String(body, StandardCharsets.UTF_8);
    }

    /**
     * Прочитать начало ресурса. MKV просим Range-запросом; если сервер
     * игнорирует Range и отдаёт 200 — читаем не больше limit и закрываем.
     */
    private static byte[] fetchBytes(String url, Map<String, String> headers, long deadline,
                                     int limit, boolean range) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        try {
            int timeout = (int) Math.max(200L, Math.min(CONNECT_TIMEOUT_MS,
                    deadline - System.currentTimeMillis()));
            connection.setConnectTimeout(timeout);
            connection.setReadTimeout(timeout);
            connection.setInstanceFollowRedirects(true);
            if (headers != null) {
                for (Map.Entry<String, String> header : headers.entrySet()) {
                    connection.setRequestProperty(header.getKey(), header.getValue());
                }
            }
            if (range) {
                connection.setRequestProperty("Range", "bytes=0-" + (limit - 1));
            }
            int code = connection.getResponseCode();
            if (code < 200 || code >= 300) {
                throw new IOException("HTTP " + code);
            }
            try (InputStream input = connection.getInputStream()) {
                return readUpTo(input, limit, deadline);
            }
        } finally {
            connection.disconnect();
        }
    }

    private static byte[] readUpTo(InputStream input, int limit, long deadline) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream(Math.min(limit, 64 * 1024));
        byte[] buffer = new byte[16 * 1024];
        while (out.size() < limit) {
            if (System.currentTimeMillis() > deadline) {
                break;
            }
            int want = Math.min(buffer.length, limit - out.size());
            int read = input.read(buffer, 0, want);
            if (read < 0) {
                break;
            }
            out.write(buffer, 0, read);
        }
        return out.toByteArray();
    }

    // --- Чистые парсеры: проверяются JVM-тестами -------------------------

    /** "23.976", "30000/1001", "25" → fps; всё остальное — {@link #NO_VALUE}. */
    static float parseFrameRateValue(String value) {
        if (value == null) {
            return NO_VALUE;
        }
        String text = value.trim();
        if (text.isEmpty()) {
            return NO_VALUE;
        }
        float fps;
        try {
            int slash = text.indexOf('/');
            if (slash > 0) {
                float numerator = Float.parseFloat(text.substring(0, slash).trim());
                float denominator = Float.parseFloat(text.substring(slash + 1).trim());
                if (denominator == 0f) {
                    return NO_VALUE;
                }
                fps = numerator / denominator;
            } else {
                fps = Float.parseFloat(text);
            }
        } catch (NumberFormatException e) {
            return NO_VALUE;
        }
        // 1–240 fps: отсекаем нули, мусор и «частоту» в других единицах
        if (fps < 1f || fps > 240f) {
            return NO_VALUE;
        }
        return fps;
    }

    /** FRAME-RATE из master-плейлиста HLS; в медиаплейлисте его не бывает. */
    static float parseHlsFrameRate(String playlist) {
        if (playlist == null || playlist.isEmpty()) {
            return NO_VALUE;
        }
        for (String line : playlist.split("\n")) {
            String trimmed = line.trim();
            if (!trimmed.toUpperCase(Locale.ROOT).startsWith("#EXT-X-STREAM-INF")) {
                continue;
            }
            Matcher matcher = HLS_FRAME_RATE.matcher(trimmed);
            if (matcher.find()) {
                float fps = parseFrameRateValue(matcher.group(1));
                if (fps > 0f) {
                    return fps;
                }
            }
        }
        return NO_VALUE;
    }

    /** frameRate видео-дорожки в MPD (AdaptationSet или Representation). */
    static float parseDashFrameRate(String mpd) {
        if (mpd == null || mpd.isEmpty()) {
            return NO_VALUE;
        }
        String inheritedType = null;
        Matcher tag = DASH_TAG.matcher(mpd);
        while (tag.find()) {
            boolean adaptationSet = "AdaptationSet".equalsIgnoreCase(tag.group(1));
            Map<String, String> attrs = attributes(tag.group(2));
            String type = mediaType(attrs);
            if (adaptationSet) {
                inheritedType = type;
            } else if (type == null) {
                type = inheritedType;
            }
            if (type != null && !"video".equals(type)) {
                continue;
            }
            float fps = parseFrameRateValue(attrs.get("frameRate"));
            if (fps > 0f) {
                return fps;
            }
        }
        return NO_VALUE;
    }

    private static Map<String, String> attributes(String text) {
        Map<String, String> attrs = new HashMap<>();
        Matcher matcher = DASH_ATTR.matcher(text);
        while (matcher.find()) {
            attrs.put(matcher.group(1), matcher.group(2));
        }
        return attrs;
    }

    /** "video" / "audio" / null — по contentType или mimeType тега MPD. */
    private static String mediaType(Map<String, String> attrs) {
        String contentType = attrs.get("contentType");
        if (contentType != null && !contentType.isEmpty()) {
            return contentType.toLowerCase(Locale.ROOT);
        }
        String mime = attrs.get("mimeType");
        if (mime != null && !mime.isEmpty()) {
            int slash = mime.indexOf('/');
            return slash > 0 ? mime.substring(0, slash).toLowerCase(Locale.ROOT) : null;
        }
        return null;
    }

    /**
     * fps из заголовка Matroska: Segment → Tracks → TrackEntry (TrackType=1)
     * → DefaultDuration (наносекунды на кадр) или Video/FrameRate.
     */
    static float parseMkvFrameRate(byte[] data, int length) {
        if (data == null || length <= 0) {
            return NO_VALUE;
        }
        MkvReader reader = new MkvReader(data, Math.min(length, data.length));
        long id = reader.readId();
        if (id != ID_EBML) {
            return NO_VALUE;
        }
        long size = reader.readSize();
        if (size < 0 || !reader.skip(size)) {
            return NO_VALUE;
        }
        return scanSegment(reader, reader.end);
    }

    private static float scanSegment(MkvReader reader, int end) {
        while (reader.position < end) {
            long id = reader.readId();
            if (id < 0) {
                return NO_VALUE;
            }
            long size = reader.readSize();
            if (size < 0) {
                // неизвестный размер бывает у Segment (читаем до конца буфера)
                if (id == ID_SEGMENT) {
                    return scanSegment(reader, end);
                }
                // Cluster до Tracks: дальше заголовков уже не будет
                return NO_VALUE;
            }
            int stop = (int) Math.min((long) end, reader.position + size);
            if (id == ID_SEGMENT) {
                float fps = scanSegment(reader, stop);
                if (fps > 0f) {
                    return fps;
                }
            } else if (id == ID_TRACKS) {
                float fps = scanTracks(reader, stop);
                if (fps > 0f) {
                    return fps;
                }
            }
            reader.position = stop;
        }
        return NO_VALUE;
    }

    private static float scanTracks(MkvReader reader, int end) {
        while (reader.position < end) {
            long id = reader.readId();
            if (id < 0) {
                return NO_VALUE;
            }
            long size = reader.readSize();
            if (size < 0) {
                return NO_VALUE;
            }
            int stop = (int) Math.min((long) end, reader.position + size);
            if (id == ID_TRACK_ENTRY) {
                float fps = scanTrackEntry(reader, stop);
                if (fps > 0f) {
                    return fps;
                }
            }
            reader.position = stop;
        }
        return NO_VALUE;
    }

    private static float scanTrackEntry(MkvReader reader, int end) {
        int trackType = 0;
        long defaultDuration = 0L;
        float videoFrameRate = NO_VALUE;
        while (reader.position < end) {
            long id = reader.readId();
            if (id < 0) {
                break;
            }
            long size = reader.readSize();
            if (size < 0) {
                break;
            }
            int stop = (int) Math.min((long) end, reader.position + size);
            if (id == ID_TRACK_TYPE) {
                trackType = (int) reader.readUInt(size);
            } else if (id == ID_DEFAULT_DURATION) {
                defaultDuration = reader.readUInt(size);
            } else if (id == ID_VIDEO) {
                videoFrameRate = scanVideo(reader, stop);
            }
            reader.position = stop;
        }
        if (trackType != TRACK_TYPE_VIDEO) {
            return NO_VALUE;
        }
        if (defaultDuration > 0L) {
            return (float) (1_000_000_000d / defaultDuration);
        }
        return videoFrameRate;
    }

    private static float scanVideo(MkvReader reader, int end) {
        while (reader.position < end) {
            long id = reader.readId();
            if (id < 0) {
                return NO_VALUE;
            }
            long size = reader.readSize();
            if (size < 0) {
                return NO_VALUE;
            }
            int stop = (int) Math.min((long) end, reader.position + size);
            if (id == ID_VIDEO_FRAME_RATE && size == 4) {
                return reader.readFloat();
            }
            reader.position = stop;
        }
        return NO_VALUE;
    }

    /** Минимальный читатель EBML: ID, размер и значения с проверкой границ. */
    private static final class MkvReader {
        private final byte[] data;
        private final int end;
        private int position;

        MkvReader(byte[] data, int end) {
            this.data = data;
            this.end = end;
        }

        /** ID вместе с битами длины; -1 — данных не хватило. */
        long readId() {
            if (position >= end) {
                return -1L;
            }
            int first = data[position] & 0xFF;
            int length = lengthOf(first);
            // у ID маркер длины входит в значение; 1–4 байта по спецификации
            if (length < 1 || length > 4 || position + length > end) {
                return -1L;
            }
            long value = 0L;
            for (int i = 0; i < length; i++) {
                value = (value << 8) | (data[position + i] & 0xFF);
            }
            position += length;
            return value;
        }

        /** Размер элемента; -1 — неизвестный (все биты значения единицы). */
        long readSize() {
            if (position >= end) {
                return -1L;
            }
            int first = data[position] & 0xFF;
            int length = lengthOf(first);
            if (length < 1 || length > 8 || position + length > end) {
                return -1L;
            }
            long value = first & (0xFF >>> length);
            for (int i = 1; i < length; i++) {
                value = (value << 8) | (data[position + i] & 0xFF);
            }
            position += length;
            return value == (1L << (7 * length)) - 1 ? -1L : value;
        }

        /** Длина vint по первому байту: 0x80 → 1, 0x40 → 2, … 0x01 → 8. */
        private static int lengthOf(int first) {
            return first == 0 ? 0 : Integer.numberOfLeadingZeros(first) - 23;
        }

        long readUInt(long size) {
            if (size < 0 || size > 8 || position + size > end) {
                position = (int) Math.min((long) end, position + Math.max(0L, size));
                return 0L;
            }
            long value = 0L;
            for (int i = 0; i < size; i++) {
                value = (value << 8) | (data[position + i] & 0xFF);
            }
            position += (int) size;
            return value;
        }

        float readFloat() {
            if (position + 4 > end) {
                position = end;
                return NO_VALUE;
            }
            int bits = ((data[position] & 0xFF) << 24)
                    | ((data[position + 1] & 0xFF) << 16)
                    | ((data[position + 2] & 0xFF) << 8)
                    | (data[position + 3] & 0xFF);
            position += 4;
            float value = Float.intBitsToFloat(bits);
            return value > 0f && !Float.isNaN(value) && !Float.isInfinite(value) ? value : NO_VALUE;
        }

        boolean skip(long size) {
            if (size < 0 || position + size > end) {
                return false;
            }
            position += (int) size;
            return true;
        }
    }
}
