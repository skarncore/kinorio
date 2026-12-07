package com.cinepick.tv;

/**
 * Чистая логика AFR (D-071): что и когда переключать.
 *
 * Вынесена из PlayerActivity, чтобы проверяться обычными JVM-тестами без
 * приставки: Surface/Display в тестах не нужны.
 */
final class FrameRatePolicy {

    /** Допуск сравнения частот: 23.976 и 24.0 — разные режимы. */
    static final float EPSILON = 0.01f;

    /**
     * Запас для «почти совпадающих» частот: 24.000 играет на режиме 23.976,
     * 29.97 — на 30, 59.94 — на 60. Дальше 0.1 Гц режим не подставляем:
     * 24-кадровый фильм на 25 Гц — уже заметное ускорение.
     */
    static final float SNAP_TOLERANCE = 0.1f;

    /** Стратегии AFR (хранятся в SharedPreferences плеера). */
    static final int STRATEGY_SEAMLESS = 0;
    static final int STRATEGY_ALWAYS = 1;
    static final int STRATEGY_OFF = 2;

    private FrameRatePolicy() {
    }

    /** Неизвестная стратегия из старых настроек = бесшовная, как раньше. */
    static int normalizeStrategy(int value) {
        if (value == STRATEGY_SEAMLESS || value == STRATEGY_ALWAYS || value == STRATEGY_OFF) {
            return value;
        }
        return STRATEGY_SEAMLESS;
    }

    /**
     * Нужно ли применять частоту: неизвестная (<= 0, так Media3 отдаёт
     * Format.NO_VALUE) и та же самая — нет.
     */
    static boolean shouldSwitch(float requested, float applied) {
        if (!(requested > 0f)) {
            return false;
        }
        return Math.abs(requested - applied) >= EPSILON;
    }

    /**
     * id ближайшего по частоте режима. 0 — подходящего нет, дисплей
     * остаётся на системном выборе.
     *
     * Сначала ищем точное совпадение (23.976 и 24 — разные режимы), и
     * только потом допускаем соседний режим в пределах {@link #SNAP_TOLERANCE}.
     */
    static int nearestMode(float fps, int[] ids, float[] refreshRates) {
        if (!(fps > 0f)) {
            return 0;
        }
        int exact = 0;
        float exactDiff = EPSILON;
        for (int i = 0; i < ids.length && i < refreshRates.length; i++) {
            float diff = Math.abs(refreshRates[i] - fps);
            if (diff < exactDiff) {
                exactDiff = diff;
                exact = ids[i];
            }
        }
        if (exact != 0) {
            return exact;
        }
        int best = 0;
        float bestDiff = SNAP_TOLERANCE;
        for (int i = 0; i < ids.length && i < refreshRates.length; i++) {
            float diff = Math.abs(refreshRates[i] - fps);
            if (diff < bestDiff) {
                bestDiff = diff;
                best = ids[i];
            }
        }
        return best;
    }
}
