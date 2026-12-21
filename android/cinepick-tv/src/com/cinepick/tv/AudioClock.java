package com.cinepick.tv;

/**
 * Часы звуковой дорожки для passthrough AC-3 через tinyalsa/SPDIF.
 *
 * Медиа-время считается по реально проигранным кадрам ALSA (hw_ptr), а не по
 * стенным часам: при паузе/буферизации звук замирает ровно на границе
 * проигранных кадров, а при возобновлении продолжает с неё же. После XRUN
 * ALSA обнуляет hw_ptr; перед сбросом счётчик сегмента переносится в
 * baseFrames, поэтому позиция остаётся непрерывной и не накапливает сдвиг
 * от циклов буферизации.
 *
 * Один кадр PCM = 1/частоты потока. Каждый AC-3-бурст дополняется писателем
 * до 1536 кадров (32 мс при 48 кГц, 34,83 мс при 44,1 кГц), поэтому индекс
 * кадра соответствует PTS линейно.
 */
final class AudioClock {
    private long framesPerSecond = 48000L;

    private boolean anchored;
    private long anchorPtsUs;
    private long baseFrames;
    private long rawFrames;
    private boolean haveRaw;
    private long lastWrittenEndUs;

    /** Частота кадров ALSA: hw_ptr считается в кадрах этого формата. */
    synchronized void setSampleRate(int rate) {
        if (rate > 0) {
            framesPerSecond = rate;
        }
    }

    /** Сброс при новом формате/движке: ждём первый буфер и новый PTS. */
    synchronized void reset() {
        anchored = false;
        anchorPtsUs = 0L;
        baseFrames = 0L;
        rawFrames = 0L;
        haveRaw = false;
        lastWrittenEndUs = 0L;
    }

    /** Сброс при перемотке: новая привязка к PTS первого буфера отрезка. */
    synchronized void flush() {
        reset();
    }

    /** Первый буфер отрезка задаёт PTS, следующие его не сдвигают. */
    synchronized void anchorIfNeeded(long presentationTimeUs) {
        if (anchored) {
            return;
        }
        anchored = true;
        anchorPtsUs = presentationTimeUs;
    }

    /**
     * hw_ptr уменьшился — ALSA переподготовила PCM после XRUN. Кадры
     * прошлого сегмента уже проиграны полностью (hw_ptr в XRUN равен
     * границе воспроизведения), фиксируем их и начинаем новый сегмент.
     */
    synchronized void onHwFrames(long hwPtr) {
        long frames = Math.max(0L, hwPtr);
        if (!haveRaw) {
            haveRaw = true;
            rawFrames = frames;
            return;
        }
        if (frames < rawFrames) {
            long played = baseFrames + rawFrames;
            long written = writtenFrames();
            if (written > 0L && played > written) {
                // hw_ptr на XRUN может округлиться вверх на десятки кадров:
                // звук не может опережать последний записанный бурст.
                played = written;
            }
            baseFrames = played;
            rawFrames = frames;
            return;
        }
        rawFrames = frames;
    }

    private long writtenFrames() {
        if (!anchored || lastWrittenEndUs <= anchorPtsUs) {
            return 0L;
        }
        return (lastWrittenEndUs - anchorPtsUs) * framesPerSecond / 1_000_000L;
    }

    /** Новый процесс tinyplay открывает PCM заново: сохраняем прошлый сегмент. */
    synchronized void onEngineRestart() {
        if (haveRaw) {
            baseFrames += rawFrames;
        }
        rawFrames = 0L;
        haveRaw = false;
    }

    /** Писатель отметил бурст, ушедший в FIFO, и его длительность. */
    synchronized void onWritten(long ptsUs, long durationUs) {
        lastWrittenEndUs = ptsUs + Math.max(0L, durationUs);
    }

    synchronized long playedFrames() {
        return baseFrames + rawFrames;
    }

    synchronized long writtenEndUs() {
        return lastWrittenEndUs;
    }

    synchronized boolean isAnchored() {
        return anchored;
    }

    synchronized long positionUs() {
        if (!anchored) {
            return 0L;
        }
        long positionUs = anchorPtsUs
                + playedFrames() * 1_000_000L / framesPerSecond;
        if (lastWrittenEndUs > 0L && positionUs > lastWrittenEndUs) {
            return lastWrittenEndUs;
        }
        return positionUs;
    }

    /** Есть ли ещё звук в FIFO/ALSA: тогда синк не должен уходить в буферизацию. */
    synchronized boolean hasPendingAudio() {
        return anchored && lastWrittenEndUs > 0L && positionUs() < lastWrittenEndUs;
    }
}
