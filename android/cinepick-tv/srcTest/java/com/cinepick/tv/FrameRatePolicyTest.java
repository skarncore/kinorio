package com.cinepick.tv;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class FrameRatePolicyTest {

    private static final float[] EXACT_RATES = {
            23.976f, 24.0f, 25.0f, 29.97f, 30.0f, 50.0f, 59.94f, 60.0f
    };

    @Test
    public void unknownFrameRateIsIgnored() {
        assertFalse(FrameRatePolicy.shouldSwitch(-1f, 0f));
        assertFalse(FrameRatePolicy.shouldSwitch(0f, 23.976f));
        assertFalse(FrameRatePolicy.shouldSwitch(Float.NaN, 0f));
    }

    @Test
    public void sameFrameRateIsIgnored() {
        assertFalse(FrameRatePolicy.shouldSwitch(23.976f, 23.976f));
        assertFalse(FrameRatePolicy.shouldSwitch(24.0f, 24.004f));
    }

    @Test
    public void fractionalAndIntegerRatesDiffer() {
        assertTrue(FrameRatePolicy.shouldSwitch(24.0f, 23.976f));
        assertTrue(FrameRatePolicy.shouldSwitch(23.976f, 60f));
        assertTrue(FrameRatePolicy.shouldSwitch(29.97f, 30f));
        assertTrue(FrameRatePolicy.shouldSwitch(59.94f, 60f));
    }

    @Test
    public void exactModeWins() {
        int id = FrameRatePolicy.nearestMode(24f,
                new int[] {1, 2, 3},
                new float[] {60f, 24f, 50f});
        assertEquals(2, id);
    }

    @Test
    public void exactFractionalModeIsPreferredOverNeighbour() {
        // оба режима рядом, но 23.976 — точное попадание
        assertEquals(2, FrameRatePolicy.nearestMode(23.976f,
                new int[] {1, 2, 3},
                new float[] {24f, 23.976f, 30f}));
    }

    @Test
    public void nearestFractionalModeIsUsed() {
        int id = FrameRatePolicy.nearestMode(23.976f,
                new int[] {1, 2, 3},
                new float[] {60f, 23.976f, 24f});
        assertEquals(2, id);
    }

    @Test
    public void snapToNeighbourWithinTolerance() {
        // 24.000 без своего режима играет на 23.976, 29.97 — на 30
        assertEquals(1, FrameRatePolicy.nearestMode(24f,
                new int[] {1, 2},
                new float[] {23.976f, 60f}));
        assertEquals(1, FrameRatePolicy.nearestMode(29.97f,
                new int[] {1, 2},
                new float[] {30f, 60f}));
        assertEquals(2, FrameRatePolicy.nearestMode(59.94f,
                new int[] {1, 2},
                new float[] {50f, 60f}));
    }

    @Test
    public void noSuitableModeKeepsSystemChoice() {
        assertEquals(0, FrameRatePolicy.nearestMode(24f,
                new int[] {1, 2},
                new float[] {50f, 60f}));
        // 25 Гц для 24-кадрового фильма — уже ускорение, режим не трогаем
        assertEquals(0, FrameRatePolicy.nearestMode(24f,
                new int[] {1, 2},
                new float[] {25f, 30f}));
    }

    @Test
    public void everyExactRateFindsItsOwnMode() {
        int[] ids = new int[EXACT_RATES.length];
        float[] rates = new float[EXACT_RATES.length];
        for (int i = 0; i < EXACT_RATES.length; i++) {
            ids[i] = i + 1;
            rates[i] = EXACT_RATES[i];
        }
        for (int i = 0; i < EXACT_RATES.length; i++) {
            assertEquals("режим для " + EXACT_RATES[i],
                    i + 1, FrameRatePolicy.nearestMode(EXACT_RATES[i], ids, rates));
        }
    }

    @Test
    public void emptyModeListIsSafe() {
        assertEquals(0, FrameRatePolicy.nearestMode(24f, new int[0], new float[0]));
        assertEquals(0, FrameRatePolicy.nearestMode(0f,
                new int[] {1}, new float[] {24f}));
    }

    @Test
    public void strategyFromSettingsIsClamped() {
        assertEquals(FrameRatePolicy.STRATEGY_SEAMLESS,
                FrameRatePolicy.normalizeStrategy(-1));
        assertEquals(FrameRatePolicy.STRATEGY_SEAMLESS,
                FrameRatePolicy.normalizeStrategy(7));
        assertEquals(FrameRatePolicy.STRATEGY_ALWAYS,
                FrameRatePolicy.normalizeStrategy(FrameRatePolicy.STRATEGY_ALWAYS));
        assertEquals(FrameRatePolicy.STRATEGY_OFF,
                FrameRatePolicy.normalizeStrategy(FrameRatePolicy.STRATEGY_OFF));
    }
}
