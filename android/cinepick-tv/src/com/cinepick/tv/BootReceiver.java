package com.cinepick.tv;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/**
 * Wi-Fi при загрузке приставки: убирает WPA3-дубликат и запускает
 * root-скрипт, который перезапускает Wi-Fi, если автоподключение не сработало.
 */
public class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            WifiCleaner.clean(context);
            WifiBootFix.start(context);
        }
    }
}
