package com.cinepick.tv;

import android.app.Application;
import android.util.Log;

/**
 * Старт процесса приложения: убираем осиротевший tinyplay.
 *
 * Плеер выводит AC-3/E-AC3 в оптику через root-процесс tinyplay, который
 * монопольно держит /dev/snd/pcmC1D0p. Если приложение убили, пока звук стоял
 * на паузе (tinyplay получает SIGSTOP), процесс остаётся жить и держит карту —
 * звук пропадает у всех приложений до перезагрузки. Чистим при старте.
 */
public final class CinePickApp extends Application {
    @Override
    public void onCreate() {
        super.onCreate();
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    new ProcessBuilder("su", "0", "pkill", "-9", "-f", "tinyplay")
                            .start().waitFor();
                } catch (Exception exc) {
                    Log.w("CinePickApp", "cleanup tinyplay: " + exc);
                }
            }
        }, "tinyplay-cleanup").start();
    }
}
