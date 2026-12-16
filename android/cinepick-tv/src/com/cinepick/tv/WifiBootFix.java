package com.cinepick.tv;

import android.content.Context;
import android.util.Log;

/**
 * Wi-Fi после загрузки: X96 иногда остаётся с сохранённой сетью, но не
 * подключается. Вручную лечится выключением/включением Wi-Fi — то же самое
 * делает root-скрипт.
 *
 * Скрипт запускается отдельным процессом через su, поэтому его не убивает
 * выгрузка приложения из памяти (джоба JobScheduler на этой приставке
 * умирала сразу после старта, и wifi.log даже не создавался).
 */
final class WifiBootFix {

    private static final String TAG = "CinePickWifi";
    private static final String LOG = "/data/local/tmp/cinepick-wifi.log";

    private WifiBootFix() {
    }

    static void start(final Context context) {
        final String script = ""
                + "log=" + LOG + "; "
                + "echo \"$(date '+%m-%d %H:%M:%S') старт\" >> $log; "
                + "sleep 30; "
                // Если пользователь выключил Wi-Fi, приложение не имеет права
                // включать его обратно: раньше скрипт видел «не подключено» и
                // включал Wi-Fi сам, из-за чего приставка снова цеплялась к
                // сохранённой сети. Проверяем состояние до любых действий.
                + "wifi_on=$(settings get global wifi_on 2>/dev/null); "
                + "status=$(cmd wifi status 2>/dev/null); "
                + "echo \"$status\" >> $log; "
                + "if [ \"$wifi_on\" = \"0\" ] || echo \"$status\" | grep -q 'Wifi is disabled'; then "
                + "  echo \"$(date '+%m-%d %H:%M:%S') Wi-Fi выключен пользователем — не трогаю\" >> $log; "
                + "  exit 0; "
                + "fi; "
                + "if echo \"$status\" | grep -q 'Wifi is connected'; then "
                + "  echo \"$(date '+%m-%d %H:%M:%S') сеть есть\" >> $log; exit 0; "
                + "fi; "
                // Если состояние не удалось подтвердить, лучше не трогать
                // Wi-Fi: ошибка в сторону «оставить как есть» безопаснее,
                // чем включение сети, которую пользователь выключил.
                + "if ! echo \"$status\" | grep -q 'Wifi is enabled'; then "
                + "  echo \"$(date '+%m-%d %H:%M:%S') состояние Wi-Fi не подтверждено — не трогаю\" >> $log; "
                + "  exit 0; "
                + "fi; "
                // Один перезапуск вместо трёх: повторные выключения/включения
                // сами по себе дёргают автоподключение и мешают работе сети.
                + "echo \"$(date '+%m-%d %H:%M:%S') нет сети, перезапуск Wi-Fi\" >> $log; "
                + "cmd wifi set-wifi-enabled disabled >> $log 2>&1; "
                + "sleep 4; "
                // Пользователь мог выключить Wi-Fi за эти 4 секунды.
                + "wifi_on=$(settings get global wifi_on 2>/dev/null); "
                + "if [ \"$wifi_on\" = \"0\" ]; then "
                + "  echo \"$(date '+%m-%d %H:%M:%S') Wi-Fi выключен пользователем — не включаю\" >> $log; "
                + "  exit 0; "
                + "fi; "
                + "cmd wifi set-wifi-enabled enabled >> $log 2>&1; "
                + "sleep 40; "
                + "if cmd wifi status 2>/dev/null | grep -q 'Wifi is connected'; then "
                + "  echo \"$(date '+%m-%d %H:%M:%S') сеть есть после перезапуска\" >> $log; "
                + "else "
                + "  echo \"$(date '+%m-%d %H:%M:%S') после перезапуска сети нет\" >> $log; "
                + "fi";
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    // setsid + вывод в /dev/null: процесс не должен умирать
                    // вместе с приложением и не должен держать наш pipe
                    new ProcessBuilder("su", "0", "setsid", "sh", "-c", script)
                            .redirectInput(new java.io.File("/dev/null"))
                            .redirectOutput(new java.io.File("/dev/null"))
                            .redirectErrorStream(true)
                            .start();
                    Log.i(TAG, "wifi boot fix запущен, лог " + LOG);
                } catch (Exception exc) {
                    Log.w(TAG, "wifi boot fix не запустился: " + exc);
                }
            }
        }, "wifi-boot-fix").start();
    }
}
