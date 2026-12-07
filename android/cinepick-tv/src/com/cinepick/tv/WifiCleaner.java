package com.cinepick.tv;

import android.content.Context;
import android.util.Log;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Убирает WPA3/SAE-дубликат сохранённой сети, если рядом есть рабочий
 * WPA2-профиль. На X96 SAE падает с wrong password, и Android плодит
 * второй профиль при ручном вводе пароля.
 */
final class WifiCleaner {

    private static final String TAG = "CinePickWifi";
    private static final String SSID = "Orlinoe_gnezdo";
    private static final Pattern ROW =
            Pattern.compile("^\\s*(\\d+)\\s+" + Pattern.quote(SSID) + "\\s+(\\S+)\\s*$");

    private WifiCleaner() {
    }

    static void clean(Context context) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    String out = runRoot("cmd wifi list-networks");
                    boolean hasWpa2 = false;
                    int wpa3Id = -1;
                    for (String line : out.split("\\R")) {
                        Matcher m = ROW.matcher(line);
                        if (!m.find()) {
                            continue;
                        }
                        int id = Integer.parseInt(m.group(1));
                        String security = m.group(2).toLowerCase();
                        if (security.contains("wpa2")) {
                            hasWpa2 = true;
                        } else if (security.contains("wpa3")) {
                            wpa3Id = id;
                        }
                    }
                    if (hasWpa2 && wpa3Id >= 0) {
                        String result = runRoot("cmd wifi forget-network " + wpa3Id);
                        Log.i(TAG, "removed WPA3 profile " + wpa3Id + ": " + result.trim());
                    }
                } catch (Exception exc) {
                    Log.w(TAG, "clean failed: " + exc);
                }
            }
        }, "wifi-clean").start();
    }

    private static String runRoot(String command) throws Exception {
        Process process = new ProcessBuilder("su", "0", "sh", "-c", command)
                .redirectErrorStream(true)
                .start();
        StringBuilder out = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(process.getInputStream()))) {
            String line;
            while ((line = reader.readLine()) != null) {
                out.append(line).append('\n');
            }
        }
        process.waitFor();
        return out.toString();
    }
}
