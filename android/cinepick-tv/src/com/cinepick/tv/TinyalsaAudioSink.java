package com.cinepick.tv;

import android.content.Context;
import android.media.AudioDeviceInfo;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.util.Log;

import androidx.media3.common.AudioAttributes;
import androidx.media3.common.AuxEffectInfo;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.PlaybackParameters;
import androidx.media3.common.util.Clock;
import androidx.media3.common.util.Util;
import androidx.media3.exoplayer.audio.AudioCapabilities;
import androidx.media3.exoplayer.audio.AudioOffloadSupport;
import androidx.media3.exoplayer.audio.AudioOutputProvider;
import androidx.media3.exoplayer.audio.AudioSink;
import androidx.media3.exoplayer.analytics.PlayerId;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.LinkedBlockingQueue;

/**
 * AC-3 через tinyalsa: пишем IEC61937-бурсты в FIFO, tinyplay (root)
 * выводит их в SPDIF-устройство. Карта/устройство выбираются по
 * /proc/asound/pcm, поэтому номер не зависит от того, какая карта
 * оказалась card 1 (на X96 Android 9 это USB-запись). Запись идёт в
 * отдельном потоке, поэтому playback-поток Media3 не блокируется и
 * видео не тормозит.
 */
final class TinyalsaAudioSink implements AudioSink {

    private static final String TAG = "CinePickTinySink";
    /** Частоты AC-3 по fscod: 0 — 48 кГц, 1 — 44,1 кГц, 2 — 32 кГц. */
    private static final int[] AC3_SAMPLE_RATES = {48000, 44100, 32000};
    /**
     * Размер кадра AC-3 в байтах по [fscod][frmsizecod]: для 44,1 и 32 кГц
     * размер отличается от 48 кГц, иначе синхрослово ищется не с той длины
     * и кадры 44,1 кГц (например, WEBRip с AC-3 2.0) пропускаются целиком.
     */
    private static final int[][] AC3_FRAME_BYTES = {
            // fscod 0 — 48 кГц
            {128, 128, 160, 160, 192, 192, 224, 224, 256, 256, 320, 320,
                    384, 384, 448, 448, 512, 512, 640, 640, 768, 768,
                    896, 896, 1024, 1024, 1280, 1280, 1536, 1536, 1792, 1792,
                    2048, 2048, 2304, 2304, 2560, 2560},
            // fscod 1 — 44,1 кГц: нечётный frmsizecod на слово длиннее
            {138, 140, 174, 176, 208, 210, 242, 244, 278, 280, 348, 350,
                    416, 418, 486, 488, 556, 558, 696, 698, 834, 836,
                    974, 976, 1114, 1116, 1392, 1394, 1670, 1672, 1950, 1952,
                    2228, 2230, 2506, 2508, 2786, 2788},
            // fscod 2 — 32 кГц
            {192, 192, 240, 240, 288, 288, 336, 336, 384, 384, 480, 480,
                    576, 576, 672, 672, 768, 768, 960, 960, 1152, 1152,
                    1344, 1344, 1536, 1536, 1920, 1920, 2304, 2304, 2688, 2688,
                    3072, 3072, 3456, 3456, 3840, 3840}
    };
    private static final int PCM_FRAME_BYTES = 6144;
    // тип данных в burst-info по IEC 61937: 0x01 — AC-3, 0x15 — E-AC3 (DD+)
    private static final int IEC_DATA_TYPE_AC3 = 0x01;
    private static final int IEC_DATA_TYPE_EAC3 = 0x15;
    // 2 канала × 16 бит: 1536 сэмплов = 6144 байта
    private static final int PCM_BYTES_PER_SAMPLE = 4;
    // AC-3 всегда 1536 сэмплов на кадр; длительность зависит от частоты.
    private static final int AC3_FRAME_SAMPLES = 1536;
    // Если tinyplay не открыл FIFO (нет SPDIF, ошибка su), не ждём вечно.
    private static final long FIFO_OPEN_TIMEOUT_MS = 2500L;
    // Сколько звука держать впереди реального воспроизведения (FIFO +
    // ALSA + локальный буфер tinyplay). На паузе этот хвост доигрывается
    // целыми бурстами до границы AC-3-кадра, поэтому он должен быть мал.
    private static final long MAX_STAGED_FRAMES = 1536L * 4; // 128 мс
    // Предел очереди декодированных бурстов (~10 с звука). При заполнении
    // handleBuffer возвращает false (backpressure), а не выбрасывает старые.
    private static final int MAX_QUEUED_BURSTS = 320;

    private final Context context;
    private final AudioSink delegate;
    /** Что приставка реально умеет отдавать в битстриме через AudioTrack. */
    private final AudioCapabilities capabilities;
    /** Буфер вместе с его медиа-временем: без PTS часы расходятся со звуком. */
    private static final class Burst {
        final byte[] data;
        final long ptsUs;
        /** Сколько PCM-байт занять в потоке (1536 сэмплов × 4 байта = 6144). */
        final int padBytes;

        Burst(byte[] data, long ptsUs, int padBytes) {
            this.data = data;
            this.ptsUs = ptsUs;
            this.padBytes = padBytes;
        }
    }

    private final LinkedBlockingQueue<Burst> queue = new LinkedBlockingQueue<>();
    private Process process;
    private OutputStream output;
    private File fifo;
    private File script;
    private Thread writer;
    private volatile boolean writerRunning;
    private volatile boolean writerPaused;
    private volatile boolean writerWriting;
    private final Object pauseLock = new Object();
    private volatile boolean engineActive;
    private boolean bitstream;
    private int dataType = IEC_DATA_TYPE_AC3;
    /** Тип/частота системного пути: нужны, если AudioTrack упадёт в буфере. */
    private int systemDataType;
    private int systemSampleRate = 48000;
    private AudioAttributes audioAttributes = AudioAttributes.DEFAULT;
    private boolean playing;
    private int sampleRate = 48000;
    // Учёт медиа-времени passthrough по PTS первого буфера и кадрам hw_ptr
    // ALSA; позиция не может обогнать последний записанный в FIFO бурст.
    private final AudioClock audioClock = new AudioClock();
    // Опрос hw_ptr из /proc/asound: даёт точную позицию звука без стенных часов.
    private static final long PCM_POLL_MS = 10L;
    private volatile boolean monitorRunning;
    private Thread monitorThread;
    // Копия буфера для штатного sink с LITTLE_ENDIAN. Хранится между
    // вызовами: при недописанном буфере DefaultAudioSink требует тот же
    // самый объект, а duplicate() каждый раз создаёт новый.
    private ByteBuffer delegateBuffer;

    TinyalsaAudioSink(Context context, AudioSink delegate) {
        this.context = context;
        this.delegate = delegate;
        this.capabilities = AudioCapabilities.getCapabilities(context);
    }

    @Override
    public void setListener(Listener listener) {
        delegate.setListener(listener);
    }

    @Override
    public void setPlayerId(PlayerId playerId) {
        delegate.setPlayerId(playerId);
    }

    @Override
    public void setClock(Clock clock) {
        delegate.setClock(clock);
    }

    @Override
    public boolean supportsFormat(Format format) {
        return bitstreamType(format) != 0 || delegate.supportsFormat(format);
    }

    @Override
    public int getFormatSupport(Format format) {
        return bitstreamType(format) != 0
                ? SINK_FORMAT_SUPPORTED_DIRECTLY : delegate.getFormatSupport(format);
    }

    @Override
    public AudioOffloadSupport getFormatOffloadSupport(Format format) {
        return delegate.getFormatOffloadSupport(format);
    }

    @Override
    public long getCurrentPositionUs(boolean sourceEnded) {
        if (!bitstream) {
            return delegate.getCurrentPositionUs(sourceEnded);
        }
        return audioClock.positionUs();
    }

    @Override
    public void configure(Format format, int specifiedBufferSize, int[] outputChannels)
            throws ConfigurationException {
        stopMonitor();
        audioClock.reset();
        int type = bitstreamType(format);
        if (type == 0) {
            bitstream = false;
            systemDataType = 0;
            stopEngine();
            delegate.configure(format, specifiedBufferSize, outputChannels);
            return;
        }
        // AC-3/E-AC3 сначала отдаём штатному AudioTrack, но только если
        // приставка сама заявляет поддержку битстрима и трек реально
        // создаётся. AudioCapabilities на X96_X6 (Android 11) говорит AC3=true,
        // но AudioTrack.Builder падает с «Cannot create AudioTrack» (-38):
        // DefaultAudioSink хранит эту ошибку 200 мс и возвращает false, а
        // ExoPlayer в буферизации больше не зовёт handleBuffer — плеер
        // остаётся чёрным и до catch дело не доходит. Поэтому проверяем
        // создание AudioTrack сразу в configure, до старта рендера.
        systemDataType = type;
        systemSampleRate = format.sampleRate > 0 ? format.sampleRate : 48000;
        if (systemSupports(format)
                && systemPassthroughAvailable(format, specifiedBufferSize)) {
            try {
                stopEngine();
                delegate.configure(format, specifiedBufferSize, outputChannels);
                bitstream = false;
                Log.i(TAG, "bitstream через системный AudioTrack: " + format.sampleMimeType);
                return;
            } catch (Exception exc) {
                Log.w(TAG, "системный AudioTrack не принял " + format.sampleMimeType
                        + " — переключаюсь на tinyalsa", exc);
                try {
                    delegate.reset();
                } catch (Exception ignored) {
                }
            }
        } else {
            Log.i(TAG, "система не поддерживает " + format.sampleMimeType
                    + " — tinyalsa");
        }
        bitstream = true;
        dataType = type;
        sampleRate = format.sampleRate > 0 ? format.sampleRate : 48000;
        audioClock.setSampleRate(sampleRate);
        startEngine();
        Log.i(TAG, "tinyalsa configured rate=" + sampleRate
                + " type=0x" + Integer.toHexString(dataType));
    }

    /** Playback-устройство SPDIF из /proc/asound/pcm. */
    static final class SpdifDevice {
        final int card;
        final int device;
        final String name;

        SpdifDevice(int card, int device, String name) {
            this.card = card;
            this.device = device;
            this.name = name;
        }
    }

    /**
     * Разбирает строки /proc/asound/pcm и возвращает playback-устройства
     * с SPDIF в имени, лучшие первыми. Маршрут spdifb2hdmi уходит в HDMI,
     * поэтому обычный SPDIF (оптика) должен быть раньше него.
     */
    static List<SpdifDevice> parseSpdifDevices(String pcmList) {
        List<SpdifDevice> found = new ArrayList<>();
        if (pcmList == null) {
            return found;
        }
        for (String line : pcmList.split("\\r?\\n")) {
            String[] parts = line.split(":");
            if (parts.length < 3) {
                continue;
            }
            String head = parts[0].trim();
            int dash = head.indexOf('-');
            if (dash <= 0 || dash != head.lastIndexOf('-')) {
                continue;
            }
            int card;
            int device;
            try {
                card = Integer.parseInt(head.substring(0, dash).trim());
                device = Integer.parseInt(head.substring(dash + 1).trim());
            } catch (NumberFormatException exc) {
                continue;
            }
            String name = parts[1].trim();
            if (!name.toUpperCase(Locale.ROOT).contains("SPDIF")) {
                continue;
            }
            boolean playback = false;
            for (int i = 2; i < parts.length; i++) {
                if ("playback 1".equals(parts[i].trim())) {
                    playback = true;
                    break;
                }
            }
            if (!playback) {
                continue;
            }
            found.add(new SpdifDevice(card, device, name));
        }
        Collections.sort(found, new Comparator<SpdifDevice>() {
            @Override
            public int compare(SpdifDevice a, SpdifDevice b) {
                int byRank = spdifRank(a) - spdifRank(b);
                if (byRank != 0) {
                    return byRank;
                }
                if (a.card != b.card) {
                    return a.card - b.card;
                }
                return a.device - b.device;
            }
        });
        return found;
    }

    private static int spdifRank(SpdifDevice device) {
        String upper = device.name.toUpperCase(Locale.ROOT);
        int score = 0;
        if (upper.contains("HDMI")) {
            score += 10;
        }
        if (upper.contains("SPDIF-B")) {
            score += 1;
        }
        return score;
    }

    private static SpdifDevice selectSpdifDevice() {
        List<SpdifDevice> candidates = parseSpdifDevices(
                readText(new File("/proc/asound/pcm")));
        for (SpdifDevice candidate : candidates) {
            File node = new File("/dev/snd/pcmC" + candidate.card
                    + "D" + candidate.device + "p");
            if (node.exists()) {
                return candidate;
            }
        }
        return candidates.isEmpty() ? null : candidates.get(0);
    }

    private static String readText(File file) {
        try (FileInputStream in = new FileInputStream(file)) {
            byte[] buf = new byte[4096];
            StringBuilder text = new StringBuilder();
            int read;
            while ((read = in.read(buf)) > 0) {
                text.append(new String(buf, 0, read, StandardCharsets.UTF_8));
            }
            return text.toString();
        } catch (Exception exc) {
            return null;
        }
    }

    /**
     * Скрипт-сторож для tinyplay. Передаём его файлом, а не через
     * `su 0 sh -c "..."`: su на прошивке X96 склеивает argv через пробел
     * и отдаёт строку в sh -c, из-за чего кавычки и `$1` ломаются и
     * tinyplay вообще не запускается.
     */
    private static void writeEngineScript(File target) throws java.io.IOException {
        String text = "#!/system/bin/sh\n"
                + "tinyplay \"$1\" -D \"$2\" -d \"$3\" -p 1536 -n 2 &\n"
                + "tp=$!\n"
                + "while [ -d \"/proc/$4\" ] && kill -0 $tp 2>/dev/null; do sleep 2; done\n"
                + "kill -9 $tp 2>/dev/null\n";
        try (FileOutputStream out = new FileOutputStream(target)) {
            out.write(text.getBytes(StandardCharsets.UTF_8));
            out.flush();
        }
    }

    /**
     * Неблокирующий писатель в FIFO: O_NONBLOCK остаётся, а EAGAIN
     * обрабатывается в потоке-писателе (не в playback-потоке).
     */
    private static final class FifoOutputStream extends OutputStream {
        private final FileDescriptor fd;
        private volatile boolean closed;

        FifoOutputStream(FileDescriptor fd) {
            this.fd = fd;
        }

        @Override
        public void write(int b) throws java.io.IOException {
            write(new byte[]{(byte) b}, 0, 1);
        }

        @Override
        public void write(byte[] data, int offset, int length) throws java.io.IOException {
            int position = offset;
            int end = offset + length;
            while (position < end) {
                if (closed) {
                    throw new java.io.IOException("FIFO closed");
                }
                try {
                    int written = Os.write(fd, data, position, end - position);
                    if (written <= 0) {
                        throw new java.io.IOException("FIFO write returned " + written);
                    }
                    position += written;
                } catch (ErrnoException exc) {
                    if (exc.errno == OsConstants.EAGAIN) {
                        try {
                            Thread.sleep(5L);
                        } catch (InterruptedException interrupted) {
                            Thread.currentThread().interrupt();
                            throw new java.io.IOException("FIFO write interrupted", interrupted);
                        }
                        continue;
                    }
                    if (exc.errno == OsConstants.EINTR) {
                        continue;
                    }
                    throw new java.io.IOException("FIFO write failed: errno " + exc.errno, exc);
                }
            }
        }

        @Override
        public void close() {
            if (closed) {
                return;
            }
            closed = true;
            try {
                Os.close(fd);
            } catch (Exception ignored) {
            }
        }
    }

    /**
     * Открыть FIFO на запись, не блокируя playback-поток. Без читателя
     * O_WRONLY|O_NONBLOCK сразу возвращает ENXIO; ждём tinyplay до таймаута.
     */
    private static OutputStream openFifoWriter(File fifo, long timeoutMs)
            throws Exception {
        long deadline = SystemClock.elapsedRealtime() + timeoutMs;
        String path = fifo.getAbsolutePath();
        FileDescriptor fd = null;
        while (true) {
            try {
                fd = Os.open(path, OsConstants.O_WRONLY | OsConstants.O_NONBLOCK, 0666);
                break;
            } catch (ErrnoException exc) {
                if (exc.errno != OsConstants.ENXIO
                        && exc.errno != OsConstants.ENOENT) {
                    throw exc;
                }
                if (SystemClock.elapsedRealtime() >= deadline) {
                    throw new IllegalStateException(
                            "tinyplay не открыл FIFO за " + timeoutMs + " мс");
                }
                Thread.sleep(20L);
            }
        }
        return new FifoOutputStream(fd);
    }

    private void drainEngineOutput(Process started) {
        if (started == null) {
            return;
        }
        BufferedReader reader = null;
        try {
            reader = new BufferedReader(new InputStreamReader(
                    started.getInputStream(), StandardCharsets.UTF_8));
            String line;
            int logged = 0;
            while ((line = reader.readLine()) != null) {
                if (line.trim().isEmpty()) {
                    continue;
                }
                if (logged < 20) {
                    Log.i(TAG, "tinyplay: " + line);
                    logged += 1;
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (reader != null) {
                try {
                    reader.close();
                } catch (Exception ignored) {
                }
            }
            if (process == started) {
                engineActive = false;
            }
            Log.w(TAG, "tinyplay завершился");
        }
    }

    private void startEngine() throws ConfigurationException {
        // stopEngine уже убивает прежний tinyplay и ждёт, пока он отпустит PCM:
        // иначе новый процесс получает «Device or resource busy».
        stopEngine();
        try {
            SpdifDevice spdif = selectSpdifDevice();
            if (spdif == null) {
                throw new IllegalStateException("в /proc/asound/pcm нет SPDIF playback");
            }
            fifo = new File(context.getFilesDir(), "spdif.fifo");
            if (fifo.exists() && !fifo.delete()) {
                throw new IllegalStateException("не удалось удалить fifo");
            }
            Os.mkfifo(fifo.getAbsolutePath(), 0666);
            script = new File(context.getFilesDir(), "tinyalsa_engine.sh");
            writeEngineScript(script);
            // Только простые аргументы без пробелов/кавычек: su этого ROM
            // склеивает их в одну строку и выполняет через sh -c.
            int appPid = android.os.Process.myPid();
            ProcessBuilder builder = new ProcessBuilder("su", "0", "sh",
                    script.getAbsolutePath(), fifo.getAbsolutePath(),
                    String.valueOf(spdif.card), String.valueOf(spdif.device),
                    String.valueOf(appPid));
            builder.redirectErrorStream(true);
            String statusPath = pcmStatusPath(spdif.card, spdif.device);
            long staleOwner = readPcmOwner(statusPath);
            audioClock.onEngineRestart();
            final Process started = builder.start();
            process = started;
            engineActive = true;
            startMonitor(statusPath, staleOwner);
            new Thread(new Runnable() {
                @Override
                public void run() {
                    drainEngineOutput(started);
                }
            }, "tinyplay-out").start();
            output = openFifoWriter(fifo, FIFO_OPEN_TIMEOUT_MS);
            writeWavHeader(output, sampleRate);
            startWriter();
            Log.i(TAG, "tinyplay started card=" + spdif.card
                    + " dev=" + spdif.device + " (" + spdif.name + ")");
        } catch (Exception exc) {
            stopEngine();
            throw new ConfigurationException("tinyplay не запустился: " + exc, null);
        }
    }

    private static String pcmStatusPath(int card, int device) {
        return "/proc/asound/card" + card + "/pcm" + device + "p/sub0/status";
    }

    /** owner_pid из status: -1, если PCM ещё никем не открыт. */
    private static long readPcmOwner(String statusPath) {
        PcmStatus status = readPcmStatus(statusPath);
        return status == null ? -1L : status.ownerPid;
    }

    static final class PcmStatus {
        long ownerPid = -1L;
        long hwPtr = -1L;
    }

    /** Разбор /proc/asound/.../status: owner_pid и hw_ptr (кадры 48 кГц). */
    static PcmStatus parsePcmStatus(String text) {
        if (text == null) {
            return null;
        }
        PcmStatus status = new PcmStatus();
        boolean hasHw = false;
        for (String line : text.split("\n")) {
            int colon = line.indexOf(':');
            if (colon <= 0) {
                continue;
            }
            String key = line.substring(0, colon).trim();
            String value = line.substring(colon + 1).trim();
            try {
                if ("owner_pid".equals(key)) {
                    status.ownerPid = Long.parseLong(value);
                } else if ("hw_ptr".equals(key)) {
                    status.hwPtr = Long.parseLong(value);
                    hasHw = true;
                }
            } catch (NumberFormatException ignored) {
            }
        }
        return hasHw ? status : null;
    }

    private static PcmStatus readPcmStatus(String path) {
        String text = readText(new File(path));
        return text == null ? null : parsePcmStatus(text);
    }

    private void startMonitor(final String statusPath, final long staleOwner) {
        stopMonitor();
        monitorRunning = true;
        monitorThread = new Thread(new Runnable() {
            @Override
            public void run() {
                boolean accepted = false;
                long owner = -1L;
                while (monitorRunning) {
                    try {
                        PcmStatus status = readPcmStatus(statusPath);
                        if (status != null) {
                            if (!accepted) {
                                if (status.ownerPid > 0L && status.ownerPid != staleOwner) {
                                    accepted = true;
                                    owner = status.ownerPid;
                                    audioClock.onHwFrames(status.hwPtr);
                                }
                            } else if (status.ownerPid == owner) {
                                audioClock.onHwFrames(status.hwPtr);
                            }
                        }
                        Thread.sleep(PCM_POLL_MS);
                    } catch (InterruptedException exc) {
                        return;
                    } catch (Exception ignored) {
                        try {
                            Thread.sleep(PCM_POLL_MS);
                        } catch (InterruptedException exc) {
                            return;
                        }
                    }
                }
            }
        }, "tinyalsa-pcm-monitor");
        monitorThread.setDaemon(true);
        monitorThread.start();
    }

    private void stopMonitor() {
        monitorRunning = false;
        Thread old = monitorThread;
        monitorThread = null;
        if (old != null) {
            old.interrupt();
            try {
                old.join(150L);
            } catch (InterruptedException exc) {
                Thread.currentThread().interrupt();
            }
        }
    }

    private static void writeWavHeader(OutputStream out, int rate)
            throws java.io.IOException {
        ByteBuffer h = ByteBuffer.allocate(44).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        h.put(new byte[]{'R', 'I', 'F', 'F'});
        h.putInt(0xFFFFFFFF);
        h.put(new byte[]{'W', 'A', 'V', 'E', 'f', 'm', 't', ' '});
        h.putInt(16);
        h.putShort((short) 1);
        h.putShort((short) 2);
        h.putInt(rate);
        h.putInt(rate * PCM_BYTES_PER_SAMPLE);
        h.putShort((short) PCM_BYTES_PER_SAMPLE);
        h.putShort((short) 16);
        h.put(new byte[]{'d', 'a', 't', 'a'});
        h.putInt(0xFFFFFFFF);
        out.write(h.array());
        out.flush();
    }

    /** Длительность бурста по числу байт PCM stereo 16 бит на данной частоте. */
    static long burstDurationUs(int padBytes, int rate) {
        return (long) padBytes * 1_000_000L / ((long) rate * PCM_BYTES_PER_SAMPLE);
    }

    private void startWriter() {
        synchronized (pauseLock) {
            writerPaused = !playing;
            pauseLock.notifyAll();
            if (writerRunning && writer != null && writer.isAlive()) {
                return;
            }
            writerRunning = true;
        }
        writer = new Thread(new Runnable() {
            @Override
            public void run() {
                Thread self = Thread.currentThread();
                long writtenFrames = 0L;
                while (true) {
                    Burst burst;
                    synchronized (pauseLock) {
                        while (writerRunning && writer == self) {
                            boolean idle = writerPaused || queue.isEmpty();
                            boolean congested = !idle
                                    && writtenFrames - audioClock.playedFrames()
                                            >= MAX_STAGED_FRAMES;
                            if (!idle && !congested) {
                                break;
                            }
                            try {
                                // при congestion просыпаемся по таймеру:
                                // hw_ptr двигает отдельный поток-монитор
                                pauseLock.wait(idle ? 0L : 10L);
                            } catch (InterruptedException exc) {
                                return;
                            }
                        }
                        if (!writerRunning || writer != self) {
                            return;
                        }
                        burst = queue.poll();
                        if (burst == null) {
                            continue;
                        }
                        writerWriting = true;
                    }
                    // Бурст пишется целиком: прерывание посреди него
                    // сдвигает IEC61937-поток и даёт треск на приёмнике.
                    OutputStream out = output;
                    boolean failed = false;
                    if (out != null) {
                        try {
                            out.write(burst.data);
                            // добиваем кадр до длительности звука: иначе часы
                            // уезжают и видео расходится со звуком
                            int pad = burst.padBytes - burst.data.length;
                            if (pad > 0) {
                                out.write(new byte[pad]);
                            }
                            out.flush();
                            audioClock.onWritten(burst.ptsUs,
                                    burstDurationUs(burst.padBytes, sampleRate));
                            writtenFrames += burst.padBytes / PCM_BYTES_PER_SAMPLE;
                        } catch (Exception exc) {
                            failed = true;
                        }
                    }
                    synchronized (pauseLock) {
                        writerWriting = false;
                        pauseLock.notifyAll();
                    }
                    if (failed) {
                        Log.w(TAG, "writer failed");
                        return;
                    }
                }
            }
        }, "tiny-fifo-writer");
        writer.start();
    }

    private void stopWriter() {
        Thread old;
        synchronized (pauseLock) {
            writerRunning = false;
            writerPaused = false;
            old = writer;
            writer = null;
            pauseLock.notifyAll();
        }
        if (old != null) {
            old.interrupt();
            try {
                old.join(200L);
            } catch (InterruptedException exc) {
                Thread.currentThread().interrupt();
            }
        }
        queue.clear();
    }

    /**
     * Останавливает запись на границе бурста, не разрывая его:
     * pause() затем замораживает tinyplay, а на play() запись
     * продолжается с того же места без щелчков и сдвига потока.
     */
    private void pauseWriter() {
        synchronized (pauseLock) {
            writerPaused = true;
            long deadline = SystemClock.elapsedRealtime() + 1500L;
            while (writerRunning && writerWriting) {
                long left = deadline - SystemClock.elapsedRealtime();
                if (left <= 0L) {
                    break;
                }
                try {
                    pauseLock.wait(left);
                } catch (InterruptedException exc) {
                    Thread.currentThread().interrupt();
                    break;
                }
            }
        }
    }

    /** Ждём до 1,5 с, пока прежний tinyplay исчезнет из списка процессов. */
    private static void waitForTinyplayExit() {
        for (int i = 0; i < 10; i++) {
            try {
                Process check = new ProcessBuilder("su", "0",
                        "pidof", "tinyplay").start();
                java.io.InputStream in = check.getInputStream();
                byte[] buf = new byte[64];
                int read = in.read(buf);
                check.waitFor();
                if (read <= 0) {
                    return;
                }
                Thread.sleep(150L);
            } catch (Exception exc) {
                return;
            }
        }
        Log.w(TAG, "tinyplay всё ещё жив после ожидания");
    }

    /**
     * Добить осиротевший tinyplay и дождаться освобождения PCM.
     *
     * pkill возвращает управление раньше, чем процесс отпустит
     * /dev/snd/pcmC1D0p. Если не дождаться, следующее приложение (Jellyfin,
     * hdrezka) открывает карту в момент, когда она ещё занята, и остаётся
     * без звука до перезагрузки.
     */
    static void killStrayTinyplay() {
        try {
            Process killer = new ProcessBuilder(
                    "su", "0", "pkill", "-9", "-f", "tinyplay").start();
            killer.waitFor();
        } catch (Exception ignored) {
        }
        waitForTinyplayExit();
    }

    private void stopEngine() {
        engineActive = false;
        stopMonitor();
        stopWriter();
        try {
            // именно -9: после паузы tinyplay стоит на SIGSTOP, а SIGTERM такой
            // процесс не завершает и он продолжает держать оптическую карту
            Process killer = new ProcessBuilder("su", "0", "pkill", "-9", "-f", "tinyplay").start();
            killer.waitFor();
        } catch (Exception ignored) {
        }
        // Ждём фактического выхода: pkill завершился, а tinyplay может ещё
        // держать PCM. Без этого звук у сторонних приложений пропадает.
        waitForTinyplayExit();
        if (output != null) {
            try {
                output.close();
            } catch (Exception ignored) {
            }
            output = null;
        }
        if (process != null) {
            process.destroy();
            process = null;
        }
        if (fifo != null) {
            fifo.delete();
        }
        if (script != null) {
            script.delete();
            script = null;
        }
    }

    @Override
    public void play() {
        Log.i(TAG, "play pos=" + audioClock.positionUs()
                + " writtenEnd=" + audioClock.writtenEndUs()
                + " q=" + queue.size());
        playing = true;
        if (bitstream) {
            if (output == null) {
                new Thread(new Runnable() {
                    @Override
                    public void run() {
                        restartEngine();
                    }
                }, "tiny-restart").start();
            } else {
                // tinyplay спал на чтении FIFO или ждал данные: просто
                // продолжаем писать, без SIGSTOP/SIGCONT и без XRUN на паузе.
                startWriter();
            }
        } else {
            delegate.play();
        }
    }

    @Override
    public void handleDiscontinuity() {
        stopMonitor();
        audioClock.flush();
        if (bitstream) {
            restartEngine();
        } else {
            delegate.handleDiscontinuity();
        }
    }

    @Override
    public boolean handleBuffer(ByteBuffer buffer, long presentationTimeUs, int encodedAccessUnitCount)
            throws InitializationException, WriteException {
        if (!bitstream) {
            // AudioTrack может успешно создать трек, а упасть на первом
            // буфере (X96: AC-3 «создался», запись не идёт). Тогда
            // переключаемся на tinyalsa и повторяем тот же буфер.
            // duplicate() создаёт буфер с BIG_ENDIAN: DefaultAudioSink
            // проверяет порядок байт и падает на первом же буфере
            // (IllegalArgumentException, «Unexpected runtime error»).
            // Копию держим между вызовами: если sink не дописал буфер, он
            // требует тот же объект (checkArgument(inputBuffer == buffer)),
            // а новый duplicate() на следующем вызове ломает это правило.
            if (delegateBuffer == null) {
                delegateBuffer = buffer.duplicate().order(buffer.order());
            }
            try {
                boolean written = delegate.handleBuffer(
                        delegateBuffer, presentationTimeUs, encodedAccessUnitCount);
                if (written) {
                    delegateBuffer = null;
                }
                return written;
            } catch (InitializationException | WriteException exc) {
                delegateBuffer = null;
                if (systemDataType == 0) {
                    throw exc;
                }
                Log.w(TAG, "системный AudioTrack упал в буфере — tinyalsa", exc);
                switchToTinyalsa(exc);
                return handleBuffer(buffer, presentationTimeUs, encodedAccessUnitCount);
            }
        }
        audioClock.anchorIfNeeded(presentationTimeUs);
        if (!engineActive) {
            // tinyplay уже вышел: видео идёт по часам, звук не копим.
            return true;
        }
        // Backpressure вместо выброса старых бурстов: если ExoPlayer декодировал
        // звук вперёд больше, чем держит очередь, возвращаем false и он
        // повторит тот же буфер позже. Иначе из потока выпадали куски по
        // несколько секунд, и звук уезжал далеко вперёд видео.
        if (queue.size() >= MAX_QUEUED_BURSTS) {
            return false;
        }
        int length = buffer.remaining();
        byte[] data = new byte[length];
        buffer.get(data);
        if (dataType == IEC_DATA_TYPE_EAC3) {
            handleEac3(data, presentationTimeUs);
        } else {
            handleAc3(data, presentationTimeUs);
        }
        return true;
    }

    /** Переключить уже настроенный системный путь на tinyalsa. */
    private void switchToTinyalsa(Exception cause) throws InitializationException {
        try {
            delegate.reset();
        } catch (Exception ignored) {
        }
        bitstream = true;
        dataType = systemDataType;
        sampleRate = systemSampleRate;
        audioClock.setSampleRate(sampleRate);
        stopMonitor();
        audioClock.reset();
        try {
            startEngine();
        } catch (ConfigurationException exc) {
            throw new InitializationException(
                    "tinyalsa fallback failed", 0, null, false, cause);
        }
    }

    /** Очередь ограничена backpressure в handleBuffer; здесь ничего не теряем. */
    private void enqueue(Burst burst) {
        queue.offer(burst);
        synchronized (pauseLock) {
            pauseLock.notifyAll();
        }
    }

    static int ac3SampleRate(int fscod) {
        return fscod >= 0 && fscod < AC3_SAMPLE_RATES.length
                ? AC3_SAMPLE_RATES[fscod] : 0;
    }

    static int ac3FrameBytes(int fscod, int frmsizecod) {
        if (fscod < 0 || fscod >= AC3_FRAME_BYTES.length
                || frmsizecod < 0 || frmsizecod > 37) {
            return 0;
        }
        return AC3_FRAME_BYTES[fscod][frmsizecod];
    }

    private void handleAc3(byte[] data, long presentationTimeUs) {
        long frames = 0L;
        int offset = 0;
        while (offset + 8 <= data.length) {
            if ((data[offset] & 0xFF) != 0x0B || (data[offset + 1] & 0xFF) != 0x77) {
                offset++;
                continue;
            }
            int fscod = (data[offset + 4] >> 6) & 3;
            int frmsizecod = data[offset + 4] & 0x3F;
            int rate = ac3SampleRate(fscod);
            int size = ac3FrameBytes(fscod, frmsizecod);
            if (rate == 0 || size == 0) {
                offset++;
                continue;
            }
            if (offset + size > data.length) {
                break;
            }
            byte[] burst = packBurst(Arrays.copyOfRange(data, offset, offset + size),
                    IEC_DATA_TYPE_AC3);
            long ptsUs = presentationTimeUs
                    + frames * AC3_FRAME_SAMPLES * 1_000_000L / rate;
            enqueue(new Burst(burst, ptsUs, PCM_FRAME_BYTES));
            frames += 1L;
            offset += size;
        }
    }

    /**
     * E-AC3 (Dolby Digital Plus): кадр переменной длины, длительность зависит от
     * numblkscod, а не всегда 32 мс. Зависимые подпотоки (7.1) пропускаем —
     * независимый кадр содержит 5.1, и ресивер играет его.
     */
    private int eac3Logged;
    private int eac3Dependent;

    private void handleEac3(byte[] data, long presentationTimeUs) {
        long ptsUs = presentationTimeUs;
        int offset = 0;
        while (offset + 8 <= data.length) {
            if ((data[offset] & 0xFF) != 0x0B || (data[offset + 1] & 0xFF) != 0x77) {
                offset++;
                continue;
            }
            int strmtyp = (data[offset + 2] >> 6) & 0x3;
            int frmsiz = ((data[offset + 2] & 0x07) << 8) | (data[offset + 3] & 0xFF);
            int size = (frmsiz + 1) * 2;
            if (offset + size > data.length) {
                break;
            }
            if (strmtyp == 0) {
                int rate = eac3Rate(data, offset);
                int samples = eac3Blocks(data, offset) * 256;
                byte[] burst = packBurst(Arrays.copyOfRange(data, offset, offset + size),
                        IEC_DATA_TYPE_EAC3);
                enqueue(new Burst(burst, ptsUs, samples * PCM_BYTES_PER_SAMPLE));
                ptsUs += rate > 0 ? (samples * 1_000_000L) / rate : 32_000L;
                if (eac3Logged < 8) {
                    eac3Logged += 1;
                    Log.i(TAG, "eac3 frame " + size + " Б, rate=" + rate
                            + ", samples=" + samples + ", pad=" + (samples * PCM_BYTES_PER_SAMPLE)
                            + ", зависимых=" + eac3Dependent);
                }
            } else {
                eac3Dependent += 1;
            }
            offset += size;
        }
    }

    /** Частота дискретизации из BSI: fscod, при 3 — fscod2 (половинные). */
    private static int eac3Rate(byte[] d, int o) {
        int fscod = (d[o + 4] >> 6) & 0x3;
        switch (fscod) {
            case 0: return 48000;
            case 1: return 44100;
            case 2: return 32000;
            default:
                switch ((d[o + 4] >> 4) & 0x3) {
                    case 0: return 24000;
                    case 1: return 22050;
                    case 2: return 16000;
                    default: return 0;
                }
        }
    }

    /** Число блоков по 256 сэмплов: numblkscod 0..2 → 1..3, 3 → 6. */
    private static int eac3Blocks(byte[] d, int o) {
        if (((d[o + 4] >> 6) & 0x3) == 3) {
            return 6; // при fscod == 3 поле читается как fscod2, блоков всегда 6
        }
        int cod = (d[o + 4] >> 4) & 0x3;
        return cod == 3 ? 6 : cod + 1;
    }

    private static byte[] packBurst(byte[] frame, int type) {
        int padded = (frame.length + 1) & ~1;
        byte[] out = new byte[8 + padded];
        out[0] = (byte) 0x72;
        out[1] = (byte) 0xF8;
        out[2] = (byte) 0x1F;
        out[3] = (byte) 0x4E;
        out[4] = (byte) (type & 0xFF);
        out[5] = 0x00;
        int bits = padded * 8;
        out[6] = (byte) (bits & 0xFF);
        out[7] = (byte) ((bits >> 8) & 0xFF);
        for (int i = 0; i < frame.length; i += 2) {
            out[8 + i] = frame[i + 1];
            out[8 + i + 1] = frame[i];
        }
        return out;
    }

    private void restartEngine() {
        try {
            startEngine();
        } catch (ConfigurationException exc) {
            Log.e(TAG, "restart failed", exc);
        }
    }

    @Override
    public void playToEndOfStream() throws WriteException {
        if (!bitstream) {
            delegate.playToEndOfStream();
        }
    }

    @Override
    public boolean isEnded() {
        return !bitstream && delegate.isEnded();
    }

    @Override
    public boolean hasPendingData() {
        if (!bitstream) {
            return delegate.hasPendingData();
        }
        return !queue.isEmpty() || audioClock.hasPendingAudio();
    }

    @Override
    public void setPlaybackParameters(PlaybackParameters playbackParameters) {
        delegate.setPlaybackParameters(playbackParameters);
    }

    @Override
    public PlaybackParameters getPlaybackParameters() {
        return delegate.getPlaybackParameters();
    }

    @Override
    public void setSkipSilenceEnabled(boolean enabled) {
        delegate.setSkipSilenceEnabled(enabled);
    }

    @Override
    public boolean getSkipSilenceEnabled() {
        return delegate.getSkipSilenceEnabled();
    }

    @Override
    public void setAudioAttributes(AudioAttributes audioAttributes) {
        if (audioAttributes != null) {
            this.audioAttributes = audioAttributes;
        }
        delegate.setAudioAttributes(audioAttributes);
    }

    @Override
    public AudioAttributes getAudioAttributes() {
        return delegate.getAudioAttributes();
    }

    @Override
    public void setAudioSessionId(int audioSessionId) {
        delegate.setAudioSessionId(audioSessionId);
    }

    @Override
    public void setAuxEffectInfo(AuxEffectInfo auxEffectInfo) {
        delegate.setAuxEffectInfo(auxEffectInfo);
    }

    @Override
    public void setPreferredDevice(AudioDeviceInfo audioDeviceInfo) {
        delegate.setPreferredDevice(audioDeviceInfo);
    }

    @Override
    public void setVirtualDeviceId(int virtualDeviceId) {
        delegate.setVirtualDeviceId(virtualDeviceId);
    }

    @Override
    public void setOutputStreamOffsetUs(long outputStreamOffsetUs) {
        delegate.setOutputStreamOffsetUs(outputStreamOffsetUs);
    }

    @Override
    public long getAudioTrackBufferSizeUs() {
        return bitstream ? 100_000L : delegate.getAudioTrackBufferSizeUs();
    }

    @Override
    public void enableTunnelingV21() {
        delegate.enableTunnelingV21();
    }

    @Override
    public void disableTunneling() {
        delegate.disableTunneling();
    }

    @Override
    public void setOffloadMode(int offloadMode) {
        delegate.setOffloadMode(offloadMode);
    }

    @Override
    public void setOffloadDelayPadding(int delayInFrames, int paddingInFrames) {
        delegate.setOffloadDelayPadding(delayInFrames, paddingInFrames);
    }

    @Override
    public void setAudioOutputProvider(AudioOutputProvider audioOutputProvider) {
        delegate.setAudioOutputProvider(audioOutputProvider);
    }

    @Override
    public void setVolume(float volume) {
        delegate.setVolume(volume);
    }

    @Override
    public void pause() {
        boolean wasPlaying = playing;
        Log.i(TAG, "pause pos=" + audioClock.positionUs()
                + " writtenEnd=" + audioClock.writtenEndUs()
                + " q=" + queue.size());
        playing = false;
        if (bitstream) {
            // Не SIGSTOP: writer просто перестаёт пополнять FIFO, tinyplay
            // доигрывает остаток целых бурстов до границы кадра и засыпает
            // на чтении. На resume запись продолжается с той же границы.
            if (wasPlaying) {
                pauseWriter();
            }
        } else {
            delegate.pause();
        }
    }

    @Override
    public void flush() {
        stopMonitor();
        audioClock.flush();
        delegateBuffer = null;
        if (bitstream) {
            restartEngine();
        } else {
            delegate.flush();
        }
    }

    @Override
    public void reset() {
        stopMonitor();
        audioClock.reset();
        stopEngine();
        delegateBuffer = null;
        delegate.reset();
    }

    @Override
    public void release() {
        stopEngine();
        delegate.release();
    }

    /**
     * Пробует создать системный AudioTrack с теми же параметрами, что и
     * DefaultAudioSink: на части прошивок AudioCapabilities обещает AC-3,
     * но AudioFlinger отклоняет такой трек (ошибка -38). Пробный трек сразу
     * освобождается; false означает, что сразу идём в tinyalsa.
     */
    private boolean systemPassthroughAvailable(Format format, int specifiedBufferSize) {
        String mime = format.sampleMimeType;
        int encoding;
        if (MimeTypes.AUDIO_AC3.equals(mime)) {
            encoding = AudioFormat.ENCODING_AC3;
        } else if (MimeTypes.AUDIO_E_AC3.equals(mime)
                || MimeTypes.AUDIO_E_AC3_JOC.equals(mime)) {
            encoding = AudioFormat.ENCODING_E_AC3;
        } else {
            return true;
        }
        int sampleRate = format.sampleRate > 0 ? format.sampleRate : 48000;
        int channels = format.channelCount > 0 ? format.channelCount : 2;
        int channelMask = Util.getAudioTrackChannelConfig(channels);
        if (channelMask == 0) {
            channelMask = android.media.AudioFormat.CHANNEL_OUT_STEREO;
        }
        int bufferSize = specifiedBufferSize > 0 ? specifiedBufferSize : 40000;
        AudioTrack track = null;
        try {
            AudioFormat audioFormat = new AudioFormat.Builder()
                    .setEncoding(encoding)
                    .setSampleRate(sampleRate)
                    .setChannelMask(channelMask)
                    .build();
            android.media.AudioAttributes attrs = audioAttributes != null
                    ? audioAttributes.getPlatformAudioAttributes()
                    : new android.media.AudioAttributes.Builder()
                            .setUsage(android.media.AudioAttributes.USAGE_MEDIA)
                            .setContentType(android.media.AudioAttributes.CONTENT_TYPE_MOVIE)
                            .build();
            track = new AudioTrack.Builder()
                    .setAudioAttributes(attrs)
                    .setAudioFormat(audioFormat)
                    .setBufferSizeInBytes(bufferSize)
                    .setTransferMode(AudioTrack.MODE_STREAM)
                    .build();
            if (track.getState() != AudioTrack.STATE_INITIALIZED) {
                Log.w(TAG, "системный AudioTrack не инициализирован для " + mime
                        + " — tinyalsa");
                return false;
            }
            return true;
        } catch (Exception exc) {
            Log.w(TAG, "системный AudioTrack не создался для " + mime
                    + " (" + channels + " ch, " + sampleRate + " Гц) — tinyalsa", exc);
            return false;
        } finally {
            if (track != null) {
                try {
                    track.release();
                } catch (Exception ignored) {
                }
            }
        }
    }

    /** Поддерживает ли приставка этот битстрим через системный AudioTrack. */
    private boolean systemSupports(Format format) {
        String mime = format.sampleMimeType;
        if (MimeTypes.AUDIO_AC3.equals(mime)) {
            return capabilities.supportsEncoding(C.ENCODING_AC3);
        }
        if (MimeTypes.AUDIO_E_AC3.equals(mime)) {
            return capabilities.supportsEncoding(C.ENCODING_E_AC3);
        }
        if (MimeTypes.AUDIO_E_AC3_JOC.equals(mime)) {
            return capabilities.supportsEncoding(C.ENCODING_E_AC3_JOC)
                    || capabilities.supportsEncoding(C.ENCODING_E_AC3);
        }
        return false;
    }

    /** 0 — не битстрим, иначе тип данных IEC 61937. */
    private static int bitstreamType(Format format) {
        String mime = format.sampleMimeType;
        if (mime == null) {
            return 0;
        }
        if (MimeTypes.AUDIO_AC3.equals(mime)) {
            return IEC_DATA_TYPE_AC3;
        }
        // E-AC3/JOC в tinyalsa не отдаём: он пишет в оптику (S/PDIF), а там
        // живут только AC-3/DTS/PCM. DD+ по оптике не проходит — получается
        // тишина без ошибки, а ресивер может остаться без лока. HDMI-пасс-
        // through делает системный AudioTrack (delegate), ему E-AC3 и оставляем.
        return 0;
    }
}
