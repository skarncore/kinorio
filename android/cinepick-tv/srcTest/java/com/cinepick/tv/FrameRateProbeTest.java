package com.cinepick.tv;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;

public class FrameRateProbeTest {

    private static final int ID_EBML = 0x1A45DFA3;
    private static final int ID_SEGMENT = 0x18538067;
    private static final int ID_TRACKS = 0x1654AE6B;
    private static final int ID_TRACK_ENTRY = 0xAE;
    private static final int ID_TRACK_TYPE = 0x83;
    private static final int ID_DEFAULT_DURATION = 0x23E383;
    private static final int ID_VIDEO = 0xE0;
    private static final int ID_VIDEO_FRAME_RATE = 0x2383E3;

    private static final float DELTA = 0.001f;

    // --- Matroska ---------------------------------------------------------

    @Test
    public void mkvDefaultDurationGivesFrameRate() {
        // 41 708 333 нс на кадр = 23.976 fps
        byte[] file = mkv(trackEntry(1, 41_708_333L, null));
        assertEquals(23.976f, FrameRateProbe.parseMkvFrameRate(file, file.length), DELTA);
    }

    @Test
    public void mkvVideoFrameRateIsFallback() {
        byte[] file = mkv(trackEntry(1, 0L, 25f));
        assertEquals(25f, FrameRateProbe.parseMkvFrameRate(file, file.length), DELTA);
    }

    @Test
    public void mkvSkipsAudioTrack() {
        byte[] file = mkv(
                trackEntry(2, 20_833_333L, null),
                trackEntry(1, 41_708_333L, null));
        assertEquals(23.976f, FrameRateProbe.parseMkvFrameRate(file, file.length), DELTA);
    }

    @Test
    public void mkvUnknownSegmentSizeIsParsed() {
        byte[] file = mkvWithUnknownSegmentSize(trackEntry(1, 40_000_000L, null));
        assertEquals(25f, FrameRateProbe.parseMkvFrameRate(file, file.length), DELTA);
    }

    @Test
    public void mkvWithoutVideoTrackHasNoValue() {
        byte[] file = mkv(trackEntry(2, 41_708_333L, null));
        assertEquals(FrameRateProbe.NO_VALUE,
                FrameRateProbe.parseMkvFrameRate(file, file.length), DELTA);
    }

    @Test
    public void notMatroskaHasNoValue() {
        byte[] text = "ftypisom".getBytes(StandardCharsets.US_ASCII);
        assertEquals(FrameRateProbe.NO_VALUE,
                FrameRateProbe.parseMkvFrameRate(text, text.length), DELTA);
        assertEquals(FrameRateProbe.NO_VALUE,
                FrameRateProbe.parseMkvFrameRate(new byte[0], 0), DELTA);
    }

    @Test
    public void truncatedMatroskaIsSafe() {
        byte[] file = mkv(trackEntry(1, 41_708_333L, null));
        // обрезаем на середине Tracks: парсер не должен выйти за границы
        assertEquals(FrameRateProbe.NO_VALUE,
                FrameRateProbe.parseMkvFrameRate(file, 12), DELTA);
    }

    // --- HLS --------------------------------------------------------------

    @Test
    public void hlsMasterPlaylistFrameRate() {
        String playlist = "#EXTM3U\n"
                + "#EXT-X-STREAM-INF:BANDWIDTH=8000000,FRAME-RATE=\"23.976\"\n"
                + "index.m3u8\n";
        assertEquals(23.976f, FrameRateProbe.parseHlsFrameRate(playlist), DELTA);
    }

    @Test
    public void hlsUnquotedFrameRate() {
        String playlist = "#EXTM3U\n"
                + "#EXT-X-STREAM-INF:BANDWIDTH=5000000,RESOLUTION=1920x1080,FRAME-RATE=50\n"
                + "v1/index.m3u8\n";
        assertEquals(50f, FrameRateProbe.parseHlsFrameRate(playlist), DELTA);
    }

    @Test
    public void hlsMediaPlaylistHasNoFrameRate() {
        String playlist = "#EXTM3U\n#EXT-X-TARGETDURATION:6\n"
                + "#EXTINF:6.0,\nseg0.ts\n";
        assertEquals(FrameRateProbe.NO_VALUE,
                FrameRateProbe.parseHlsFrameRate(playlist), DELTA);
    }

    // --- DASH -------------------------------------------------------------

    @Test
    public void dashFrameRateAsFraction() {
        String mpd = "<MPD><Period><AdaptationSet contentType=\"video\" frameRate=\"30000/1001\">"
                + "<Representation id=\"v1\"/></AdaptationSet></Period></MPD>";
        assertEquals(29.97f, FrameRateProbe.parseDashFrameRate(mpd), DELTA);
    }

    @Test
    public void dashSkipsAudioBeforeVideo() {
        String mpd = "<MPD><Period>"
                + "<AdaptationSet contentType=\"audio\" mimeType=\"audio/mp4\">"
                + "<Representation id=\"a1\" frameRate=\"48000\"/>"
                + "</AdaptationSet>"
                + "<AdaptationSet mimeType=\"video/mp4\">"
                + "<Representation id=\"v1\" frameRate=\"25\"/>"
                + "</AdaptationSet></Period></MPD>";
        assertEquals(25f, FrameRateProbe.parseDashFrameRate(mpd), DELTA);
    }

    @Test
    public void dashRepresentationInheritsVideoType() {
        String mpd = "<MPD><Period>"
                + "<AdaptationSet contentType=\"video\">"
                + "<Representation id=\"v2\" frameRate=\"60\"/>"
                + "</AdaptationSet></Period></MPD>";
        assertEquals(60f, FrameRateProbe.parseDashFrameRate(mpd), DELTA);
    }

    @Test
    public void dashWithoutFrameRateHasNoValue() {
        String mpd = "<MPD><Period><AdaptationSet contentType=\"video\">"
                + "<Representation id=\"v1\"/></AdaptationSet></Period></MPD>";
        assertEquals(FrameRateProbe.NO_VALUE,
                FrameRateProbe.parseDashFrameRate(mpd), DELTA);
    }

    // --- Общее ------------------------------------------------------------

    @Test
    public void frameRateValues() {
        assertEquals(23.976f, FrameRateProbe.parseFrameRateValue("23.976"), DELTA);
        assertEquals(29.97f, FrameRateProbe.parseFrameRateValue("30000/1001"), DELTA);
        assertEquals(25f, FrameRateProbe.parseFrameRateValue(" 25 "), DELTA);
        assertEquals(FrameRateProbe.NO_VALUE, FrameRateProbe.parseFrameRateValue(null), DELTA);
        assertEquals(FrameRateProbe.NO_VALUE, FrameRateProbe.parseFrameRateValue(""), DELTA);
        assertEquals(FrameRateProbe.NO_VALUE, FrameRateProbe.parseFrameRateValue("0"), DELTA);
        assertEquals(FrameRateProbe.NO_VALUE, FrameRateProbe.parseFrameRateValue("25/0"), DELTA);
        assertEquals(FrameRateProbe.NO_VALUE, FrameRateProbe.parseFrameRateValue("abc"), DELTA);
    }

    @Test
    public void sourceKindByMimeAndExtension() {
        assertEquals(FrameRateProbe.KIND_MKV,
                FrameRateProbe.kindFor("/api/play/1/stream", "video/x-matroska"));
        assertEquals(FrameRateProbe.KIND_MKV,
                FrameRateProbe.kindFor("http://host/film.MKV?token=1", null));
        assertEquals(FrameRateProbe.KIND_HLS,
                FrameRateProbe.kindFor("/api/iptv/hls", "application/x-mpegURL"));
        assertEquals(FrameRateProbe.KIND_HLS,
                FrameRateProbe.kindFor("http://host/live.m3u8?x=1", ""));
        assertEquals(FrameRateProbe.KIND_DASH,
                FrameRateProbe.kindFor("/api/iptv/dash", "application/dash+xml"));
        assertEquals(FrameRateProbe.KIND_DASH,
                FrameRateProbe.kindFor("http://host/a.mpd", null));
        assertEquals(FrameRateProbe.KIND_MP4,
                FrameRateProbe.kindFor("/api/play/1/stream", "video/mp4"));
        assertEquals(FrameRateProbe.KIND_MP4,
                FrameRateProbe.kindFor("http://host/movie.mov", null));
        assertEquals(FrameRateProbe.KIND_UNKNOWN,
                FrameRateProbe.kindFor("/api/play/1/stream", "application/octet-stream"));
    }

    @Test
    public void kindNamesAreStable() {
        assertEquals("mkv", FrameRateProbe.kindName(FrameRateProbe.KIND_MKV));
        assertEquals("mp4", FrameRateProbe.kindName(FrameRateProbe.KIND_MP4));
        assertEquals("hls", FrameRateProbe.kindName(FrameRateProbe.KIND_HLS));
        assertEquals("dash", FrameRateProbe.kindName(FrameRateProbe.KIND_DASH));
        assertEquals("unknown", FrameRateProbe.kindName(FrameRateProbe.KIND_UNKNOWN));
    }

    // --- Сборка тестового Matroska ---------------------------------------

    private static byte[] mkv(byte[]... trackEntries) {
        ByteArrayOutputStream tracks = new ByteArrayOutputStream();
        for (byte[] entry : trackEntries) {
            tracks.write(entry, 0, entry.length);
        }
        ByteArrayOutputStream segment = new ByteArrayOutputStream();
        byte[] tracksElement = element(ID_TRACKS, 4, tracks.toByteArray());
        segment.write(tracksElement, 0, tracksElement.length);
        return concat(
                element(ID_EBML, 4, new byte[] {0x42, (byte) 0x86, (byte) 0x81, 0x01}),
                element(ID_SEGMENT, 4, segment.toByteArray()));
    }

    private static byte[] mkvWithUnknownSegmentSize(byte[] trackEntry) {
        ByteArrayOutputStream segment = new ByteArrayOutputStream();
        byte[] tracksElement = element(ID_TRACKS, 4, trackEntry);
        segment.write(tracksElement, 0, tracksElement.length);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] ebml = element(ID_EBML, 4, new byte[] {0x42, (byte) 0x86, (byte) 0x81, 0x01});
        out.write(ebml, 0, ebml.length);
        writeId(out, ID_SEGMENT, 4);
        out.write(0xFF); // размер неизвестен: все биты значения единицы
        byte[] body = segment.toByteArray();
        out.write(body, 0, body.length);
        return out.toByteArray();
    }

    private static byte[] trackEntry(int type, long defaultDurationNs, Float frameRate) {
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        write(body, element(ID_TRACK_TYPE, 1, uint(type, 1)));
        if (defaultDurationNs > 0L) {
            write(body, element(ID_DEFAULT_DURATION, 3, uint(defaultDurationNs, 8)));
        }
        if (frameRate != null) {
            byte[] video = element(ID_VIDEO, 1,
                    element(ID_VIDEO_FRAME_RATE, 3, float32(frameRate)));
            write(body, video);
        }
        return element(ID_TRACK_ENTRY, 1, body.toByteArray());
    }

    private static byte[] element(int id, int idLength, byte[] value) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        writeId(out, id, idLength);
        writeSize(out, value.length);
        out.write(value, 0, value.length);
        return out.toByteArray();
    }

    private static void writeId(ByteArrayOutputStream out, int id, int length) {
        for (int i = length - 1; i >= 0; i--) {
            out.write((id >> (8 * i)) & 0xFF);
        }
    }

    private static void writeSize(ByteArrayOutputStream out, int size) {
        int length = 1;
        while (size >= (1 << (7 * length)) - 1) {
            length++;
        }
        long value = (long) size | (1L << (7 * length));
        for (int i = length - 1; i >= 0; i--) {
            out.write((int) (value >> (8 * i)) & 0xFF);
        }
    }

    private static byte[] uint(long value, int length) {
        byte[] out = new byte[length];
        for (int i = length - 1; i >= 0; i--) {
            out[i] = (byte) (value & 0xFF);
            value >>= 8;
        }
        return out;
    }

    private static byte[] float32(float value) {
        int bits = Float.floatToIntBits(value);
        return new byte[] {
                (byte) (bits >>> 24), (byte) (bits >>> 16), (byte) (bits >>> 8), (byte) bits
        };
    }

    private static void write(ByteArrayOutputStream out, byte[] bytes) {
        out.write(bytes, 0, bytes.length);
    }

    private static byte[] concat(byte[] first, byte[] second) {
        byte[] out = new byte[first.length + second.length];
        System.arraycopy(first, 0, out, 0, first.length);
        System.arraycopy(second, 0, out, first.length, second.length);
        return out;
    }
}
