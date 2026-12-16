package com.cinepick.tv;

import android.content.Context;
import android.media.AudioDeviceInfo;
import android.os.SystemClock;
import android.system.Os;
import android.util.Log;

import androidx.media3.common.AudioAttributes;
import androidx.media3.common.AuxEffectInfo;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.PlaybackParameters;
import androidx.media3.common.util.Clock;
import androidx.media3.exoplayer.audio.AudioCapabilities;
import androidx.media3.exoplayer.audio.AudioOffloadSupport;
import androidx.media3.exoplayer.audio.AudioOutputProvider;
import androidx.media3.exoplayer.audio.AudioSink;
import androidx.media3.exoplayer.analytics.PlayerId;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.concurrent.LinkedBlockingQueue;

/**
 * AC-3 через tinyalsa: пишем IEC61937-бурсты в FIFO, tinyplay (root)
 * выводит их в SPDIF card 1. Запись идёт в отдельном потоке, поэтому
 * playback-поток Media3 не блокируется и видео не тормозит.
 */
final class TinyalsaAudioSink implements AudioSink {

    private static final String TAG = "CinePickTinySink";
    private static final int[] AC3_WORDS_48K = {
            64, 64, 80, 80, 96, 96, 112, 112, 128, 128, 160, 160, 192, 192,
            224, 224, 256, 256, 320, 320, 384, 384, 448, 448, 512, 512,
            640, 640, 768, 768, 896, 896, 1024, 1024, 1152, 1152,
            1280, 1280
    };
    private static final int PCM_FRAME_BYTES = 6144;
    // тип данных в burst-info по IEC 61937: 0x01 — AC-3, 0x15 — E-AC3 (DD+)
    private static final int IEC_DATA_TYPE_AC3 = 0x01;
    private static final int IEC_DATA_TYPE_EAC3 = 0x15;
    // 2 канала × 16 бит: 1536 сэмплов = 6144 байта
    private static final int PCM_BYTES_PER_SAMPLE = 4;
    // AC-3 всегда 48 кГц: 1536 сэмплов = 32 мс
    private static final long AC3_FRAME_US = 32_000L;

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
    private FileOutputStream output;
    private File fifo;
    private Thread writer;
    private volatile boolean writerRunning;
    private boolean bitstream;
    private int dataType = IEC_DATA_TYPE_AC3;
    /** Тип/частота системного пути: нужны, если AudioTrack упадёт в буфере. */
    private int systemDataType;
    private int systemSampleRate = 48000;
    private boolean playing;
    private int sampleRate = 48000;
    private long clockStartMediaUs;
    private long clockStartUs;
    private boolean clockRunning;
    // PTS последнего буфера, отданного в FIFO: часы не должны убегать вперёд
    private long lastWrittenPtsUs;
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
        if (!clockRunning) {
            return clockStartMediaUs;
        }
        long now = SystemClock.elapsedRealtimeNanos() / 1000L;
        long estimate = clockStartMediaUs + (now - clockStartUs);
        // звук дальше записанного играть не может: иначе видео уезжает вперёд
        if (lastWrittenPtsUs > clockStartMediaUs && estimate > lastWrittenPtsUs) {
            return lastWrittenPtsUs;
        }
        return estimate;
    }

    @Override
    public void configure(Format format, int specifiedBufferSize, int[] outputChannels)
            throws ConfigurationException {
        int type = bitstreamType(format);
        if (type == 0) {
            bitstream = false;
            systemDataType = 0;
            stopEngine();
            delegate.configure(format, specifiedBufferSize, outputChannels);
            return;
        }
        // AC-3/E-AC3 сначала отдаём штатному AudioTrack, но только если
        // приставка сама заявляет поддержку битстрима. На X96
        // AudioCapabilities говорит «AC-3 нет» — раньше мы всё равно
        // пробовали системный путь, получали ошибку записи и теряли звук.
        // Теперь в этом случае сразу включаем tinyalsa.
        systemDataType = type;
        systemSampleRate = format.sampleRate > 0 ? format.sampleRate : 48000;
        if (systemSupports(format)) {
            try {
                stopEngine();
                delegate.configure(format, specifiedBufferSize, outputChannels);
                bitstream = false;
                clockRunning = false;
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
        startEngine();
        clockRunning = false;
        Log.i(TAG, "tinyalsa configured rate=" + sampleRate
                + " type=0x" + Integer.toHexString(dataType));
    }

    private void startEngine() throws ConfigurationException {
        // stopEngine уже убивает прежний tinyplay и ждёт, пока он отпустит PCM:
        // иначе новый процесс получает «Device or resource busy».
        stopEngine();
        try {
            fifo = new File(context.getFilesDir(), "spdif.fifo");
            if (fifo.exists() && !fifo.delete()) {
                throw new IllegalStateException("не удалось удалить fifo");
            }
            Os.mkfifo(fifo.getAbsolutePath(), 0666);
            // сторож: если процесс приложения умрёт (система убила, force-stop),
            // tinyplay не должен остаться держать оптику
            int appPid = android.os.Process.myPid();
            String watchdog = "tinyplay \"$1\" -D 1 -d 0 & tp=$!; "
                    + "while [ -d /proc/" + appPid + " ] && kill -0 $tp 2>/dev/null; "
                    + "do sleep 2; done; kill -9 $tp 2>/dev/null";
            ProcessBuilder builder = new ProcessBuilder("su", "0", "sh", "-c", watchdog,
                    "sh", fifo.getAbsolutePath());
            builder.redirectErrorStream(true);
            process = builder.start();
            new Thread(new Runnable() {
                @Override
                public void run() {
                    InputStream in = process == null ? null : process.getInputStream();
                    if (in == null) {
                        return;
                    }
                    byte[] buf = new byte[512];
                    try {
                        while (in.read(buf) >= 0) {
                        }
                    } catch (Exception ignored) {
                    }
                }
            }, "tinyplay-out").start();
            output = new FileOutputStream(fifo);
            writeWavHeader(output);
            startWriter();
            Log.i(TAG, "tinyplay started");
        } catch (Exception exc) {
            stopEngine();
            throw new ConfigurationException("tinyplay не запустился: " + exc, null);
        }
    }

    private static void writeWavHeader(FileOutputStream out) throws java.io.IOException {
        ByteBuffer h = ByteBuffer.allocate(44).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        h.put(new byte[]{'R', 'I', 'F', 'F'});
        h.putInt(0xFFFFFFFF);
        h.put(new byte[]{'W', 'A', 'V', 'E', 'f', 'm', 't', ' '});
        h.putInt(16);
        h.putShort((short) 1);
        h.putShort((short) 2);
        h.putInt(48000);
        h.putInt(48000 * 4);
        h.putShort((short) 4);
        h.putShort((short) 16);
        h.put(new byte[]{'d', 'a', 't', 'a'});
        h.putInt(0xFFFFFFFF);
        out.write(h.array());
        out.flush();
    }

    private void startWriter() {
        if (writerRunning) {
            return;
        }
        writerRunning = true;
        writer = new Thread(new Runnable() {
            @Override
            public void run() {
                while (writerRunning) {
                    Burst burst;
                    try {
                        burst = queue.take();
                    } catch (InterruptedException exc) {
                        return;
                    }
                    FileOutputStream out = output;
                    if (out == null) {
                        continue;
                    }
                    try {
                        out.write(burst.data);
                        lastWrittenPtsUs = burst.ptsUs;
                        // добиваем кадр до длительности звука: иначе часы
                        // уезжают и видео расходится со звуком
                        int pad = burst.padBytes - burst.data.length;
                        if (pad > 0) {
                            out.write(new byte[pad]);
                        }
                        out.flush();
                    } catch (Exception exc) {
                        // пауза/рестарт закрывает FIFO — это штатно
                        return;
                    }
                }
            }
        }, "tiny-fifo-writer");
        writer.start();
    }

    private void stopWriter() {
        stopWriter(true);
    }

    /**
     * @param clearQueue сбросить уже принятые буферы (при остановке движка)
     *                   или оставить их до продолжения (пауза)
     */
    private void stopWriter(boolean clearQueue) {
        writerRunning = false;
        if (writer != null) {
            writer.interrupt();
            writer = null;
        }
        if (clearQueue) {
            queue.clear();
        }
    }

    /** Ждём до 1,5 с, пока прежний tinyplay исчезнет из списка процессов. */
    private static void waitForTinyplayExit() {
        for (int i = 0; i < 10; i++) {
            try {
                Process check = new ProcessBuilder("su", "0", "sh", "-c",
                        "pidof tinyplay").start();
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
    }

    @Override
    public void play() {
        playing = true;
        if (bitstream) {
            Burst head = queue.peek();
            if (head != null) {
                // продолжаем с того звука, который сейчас пойдёт в FIFO,
                // а не с «примерно там», где был pause()
                clockStartMediaUs = head.ptsUs;
            } else if (lastWrittenPtsUs > 0L) {
                clockStartMediaUs = lastWrittenPtsUs;
            }
            if (output == null) {
                new Thread(new Runnable() {
                    @Override
                    public void run() {
                        restartEngine();
                    }
                }, "tiny-restart").start();
            } else {
                // снимаем SIGSTOP и продолжаем писать в тот же FIFO
                signal("CONT");
                startWriter();
            }
        } else {
            delegate.play();
        }
        clockStartUs = SystemClock.elapsedRealtimeNanos() / 1000L;
        clockRunning = bitstream;
    }

    private void signal(String name) {
        try {
            Process p = new ProcessBuilder("su", "0", "sh", "-c",
                    "kill -" + name + " $(pidof tinyplay)").start();
            int rc = p.waitFor();
            Log.i(TAG, "signal " + name + " rc=" + rc);
        } catch (Exception exc) {
            Log.e(TAG, "signal " + name + " failed", exc);
        }
    }

    @Override
    public void handleDiscontinuity() {
        clockRunning = false;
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
        if (!clockRunning) {
            clockStartMediaUs = presentationTimeUs;
            clockStartUs = SystemClock.elapsedRealtimeNanos() / 1000L;
            clockRunning = true;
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
        clockRunning = false;
        try {
            startEngine();
        } catch (ConfigurationException exc) {
            throw new InitializationException(
                    "tinyalsa fallback failed", 0, null, false, cause);
        }
    }

    private void handleAc3(byte[] data, long presentationTimeUs) {
        long ptsUs = presentationTimeUs;
        int offset = 0;
        while (offset + 8 <= data.length) {
            if ((data[offset] & 0xFF) != 0x0B || (data[offset + 1] & 0xFF) != 0x77) {
                offset++;
                continue;
            }
            int fscod = (data[offset + 4] >> 6) & 3;
            int frmsizecod = data[offset + 4] & 0x3F;
            if (fscod != 0 || frmsizecod > 37) {
                offset++;
                continue;
            }
            int size = AC3_WORDS_48K[frmsizecod] * 2;
            if (offset + size > data.length) {
                break;
            }
            byte[] burst = packBurst(Arrays.copyOfRange(data, offset, offset + size),
                    IEC_DATA_TYPE_AC3);
            queue.offer(new Burst(burst, ptsUs, PCM_FRAME_BYTES));
            ptsUs += AC3_FRAME_US;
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
                queue.offer(new Burst(burst, ptsUs, samples * PCM_BYTES_PER_SAMPLE));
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
        return !queue.isEmpty();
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
        playing = false;
        if (bitstream) {
            if (clockRunning) {
                clockStartMediaUs = getCurrentPositionUs(false);
            }
            clockRunning = false;
            // Очередь не чистим: tinyplay замирает по SIGSTOP ровно там, где
            // звучал, и после SIGCONT продолжает с того же места. Раньше
            // очередь сбрасывалась, а часы шли дальше — отсюда прыжок на
            // глубину буфера (10–20 с).
            stopWriter(false);
            signal("STOP");
        } else {
            delegate.pause();
        }
    }

    @Override
    public void flush() {
        clockRunning = false;
        delegateBuffer = null;
        if (bitstream) {
            restartEngine();
        } else {
            delegate.flush();
        }
    }

    @Override
    public void reset() {
        stopEngine();
        delegateBuffer = null;
        delegate.reset();
    }

    @Override
    public void release() {
        stopEngine();
        delegate.release();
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
