package com.cinepick.tv;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class AudioClockTest {

    private static final long P0 = 1002634016000L;

    @Test
    public void positionStaysAtAnchorUntilFramesPlayed() {
        AudioClock clock = new AudioClock();
        clock.anchorIfNeeded(P0);
        clock.onHwFrames(0L);
        assertEquals(P0, clock.positionUs());
        clock.anchorIfNeeded(P0 + 32_000L);
        assertEquals(P0, clock.positionUs());
    }

    @Test
    public void positionFollowsHardwareFramesAt48Khz() {
        AudioClock clock = new AudioClock();
        clock.anchorIfNeeded(P0);
        clock.onHwFrames(1536L);
        assertEquals(P0 + 32_000L, clock.positionUs());
        clock.onHwFrames(1536L + 48L);
        assertEquals(P0 + 33_000L, clock.positionUs());
    }

    @Test
    public void positionFollowsHardwareFramesAt44100Hz() {
        AudioClock clock = new AudioClock();
        clock.setSampleRate(44100);
        clock.anchorIfNeeded(P0);
        clock.onHwFrames(44_100L);
        assertEquals(P0 + 1_000_000L, clock.positionUs());
        clock.onHwFrames(44_541L);
        assertEquals(P0 + 1_010_000L, clock.positionUs());
    }

    @Test
    public void xrunResetKeepsPositionContinuous() {
        AudioClock clock = new AudioClock();
        clock.anchorIfNeeded(P0);
        clock.onHwFrames(96_000L); // 2 с до паузы
        assertEquals(P0 + 2_000_000L, clock.positionUs());

        // XRUN: hw_ptr замирает на 96 000, после resume ALSA обнуляет счётчик
        clock.onHwFrames(96_000L);
        clock.onHwFrames(480L); // 10 мс следующего сегмента
        assertEquals(P0 + 2_010_000L, clock.positionUs());
        clock.onHwFrames(960L);
        assertEquals(P0 + 2_020_000L, clock.positionUs());
    }

    @Test
    public void severalPausesDoNotAccumulateDrift() {
        AudioClock clock = new AudioClock();
        clock.anchorIfNeeded(P0);
        long expectedFrames = 0L;
        long raw = 0L;
        clock.onHwFrames(raw);
        for (int cycle = 0; cycle < 5; cycle++) {
            raw += 48_000L; // 1 с в текущем сегменте
            expectedFrames += 48_000L;
            clock.onHwFrames(raw);
            assertEquals(P0 + expectedFrames * 1_000_000L / 48_000L,
                    clock.positionUs());
            // XRUN: hw_ptr замирает на raw, после resume ALSA обнуляет его
            clock.onHwFrames(raw);
            raw = 7L;
            expectedFrames += 7L;
            clock.onHwFrames(raw);
            assertEquals(P0 + expectedFrames * 1_000_000L / 48_000L,
                    clock.positionUs());
        }
    }

    @Test
    public void xrunPointerOvershootIsClampedToWrittenEnd() {
        AudioClock clock = new AudioClock();
        clock.anchorIfNeeded(P0);
        // записано ровно 2 с (3 000 бурстов по 32 мс)
        clock.onWritten(P0, 2_000_000L);
        // hw_ptr на XRUN округлился вверх на 128 кадров
        clock.onHwFrames(96_128L);
        assertEquals(P0 + 2_000_000L, clock.positionUs());
        clock.onHwFrames(480L);
        clock.onWritten(P0 + 2_000_000L, 32_000L);
        assertEquals(P0 + 2_010_000L, clock.positionUs());
    }

    @Test
    public void engineRestartPreservesPlayedFrames() {
        AudioClock clock = new AudioClock();
        clock.anchorIfNeeded(P0);
        clock.onHwFrames(48_000L);
        clock.onEngineRestart();
        clock.onHwFrames(1_536L);
        assertEquals(P0 + 1_032_000L, clock.positionUs());
    }

    @Test
    public void pendingAudioUsesWrittenEndAndPlayedFrames() {
        AudioClock clock = new AudioClock();
        assertFalse(clock.hasPendingAudio());
        clock.anchorIfNeeded(P0);
        clock.onWritten(P0, 32_000L);
        assertTrue(clock.hasPendingAudio());
        clock.onHwFrames(1_536L);
        clock.onWritten(P0, 32_000L);
        assertFalse(clock.hasPendingAudio());
        clock.onWritten(P0 + 32_000L, 32_000L);
        assertTrue(clock.hasPendingAudio());
    }

    @Test
    public void resetAndFlushDropAnchorAndFrames() {
        AudioClock clock = new AudioClock();
        clock.anchorIfNeeded(P0);
        clock.onHwFrames(48_000L);
        clock.onWritten(P0, 64_000L);
        clock.flush();
        assertEquals(0L, clock.positionUs());
        assertFalse(clock.hasPendingAudio());

        clock.anchorIfNeeded(600_000_000L);
        clock.onHwFrames(48L);
        assertEquals(600_001_000L, clock.positionUs());

        clock.reset();
        assertEquals(0L, clock.positionUs());
        assertFalse(clock.isAnchored());
    }
}
