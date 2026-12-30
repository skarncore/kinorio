package com.cinepick.tv;

import java.net.URLDecoder;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;

/**
 * Разбор cinepick://play/<id>?pcm=1&quality=... и сборка query для плана.
 * Качество проверяется по белому списку до попадания в URL запроса.
 */
final class PlayScheme {
    static final Set<String> QUALITIES = Collections.unmodifiableSet(
            new HashSet<String>(Arrays.asList("1080p8", "1080p5", "720p3")));

    final String itemId;
    final boolean pcm;
    final String quality;

    private PlayScheme(String itemId, boolean pcm, String quality) {
        this.itemId = itemId;
        this.pcm = pcm;
        this.quality = quality;
    }

    static PlayScheme parse(String url) {
        if (url == null || !url.startsWith("cinepick://play/")) {
            return null;
        }
        String rest = url.substring("cinepick://play/".length());
        boolean pcm = false;
        String quality = null;
        int cut = rest.indexOf('?');
        if (cut >= 0) {
            String query = rest.substring(cut + 1);
            rest = rest.substring(0, cut);
            for (String part : query.split("&")) {
                if ("pcm=1".equals(part)) {
                    pcm = true;
                } else if (part.startsWith("quality=")) {
                    String value = normalizeQuality(
                            part.substring("quality=".length()));
                    if (value != null) {
                        quality = value;
                    }
                }
            }
        }
        try {
            rest = URLDecoder.decode(rest, "UTF-8");
        } catch (Exception ignored) {
        }
        if (rest.isEmpty()) {
            return null;
        }
        return new PlayScheme(rest, pcm, quality);
    }

    static String normalizeQuality(String value) {
        if (value == null) {
            return null;
        }
        try {
            value = URLDecoder.decode(value, "UTF-8");
        } catch (Exception ignored) {
        }
        return QUALITIES.contains(value) ? value : null;
    }

    static String planQuery(boolean pcm, String quality) {
        String validQuality = normalizeQuality(quality);
        if (pcm && validQuality != null) {
            return "?pcm=1&quality=" + validQuality;
        }
        if (validQuality != null) {
            return "?quality=" + validQuality;
        }
        return pcm ? "?pcm=1" : "";
    }

    /** Подпись качества для меню плеера. */
    static String qualityLabel(String quality) {
        if ("1080p8".equals(quality)) {
            return "1080p · 8 Мбит/с";
        }
        if ("1080p5".equals(quality)) {
            return "1080p · 5 Мбит/с";
        }
        if ("720p3".equals(quality)) {
            return "720p · 3 Мбит/с";
        }
        return "Оригинал";
    }
}
