package org.zeroarch.marble.aod;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.database.ContentObserver;
import android.os.Handler;
import android.os.UserManager;
import android.provider.Settings;
import android.util.Log;

import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;

/** Mirrors the owner user's persisted setting to the driver's volatile enable bit. */
final class DoubleTapSettings {
    private static final String TAG = "MarbleDoubleTap";
    private static final String SETTING = "double_tap_to_wake";
    private static final String NODE =
            "/sys/devices/virtual/touch/touch_dev/gesture_double_tap_enabled";
    private static final int BOOT_ATTEMPTS = 15;

    private final Context context;
    private final Handler worker;
    private final Runnable sync = this::syncSetting;
    private boolean ownerActive = true;
    private int attempts;

    DoubleTapSettings(Context context, Handler worker) {
        this.context = context;
        this.worker = worker;
    }

    void start() {
        if (!context.getSystemService(UserManager.class).isSystemUser()) return;
        context.getContentResolver().registerContentObserver(Settings.Secure.getUriFor(SETTING),
                false, new ContentObserver(worker) {
                    @Override public void onChange(boolean selfChange) { schedule(); }
                });
        var filter = new IntentFilter();
        filter.addAction(Intent.ACTION_USER_FOREGROUND);
        filter.addAction(Intent.ACTION_USER_BACKGROUND);
        filter.addAction(Intent.ACTION_USER_UNLOCKED);
        context.registerReceiver(new BroadcastReceiver() {
            @Override public void onReceive(Context context, Intent intent) {
                String action = intent.getAction();
                if (Intent.ACTION_USER_BACKGROUND.equals(action)) ownerActive = false;
                if (Intent.ACTION_USER_FOREGROUND.equals(action)) ownerActive = true;
                schedule();
            }
        }, filter, null, worker, Context.RECEIVER_NOT_EXPORTED);
        schedule();
    }

    private void schedule() {
        attempts = BOOT_ATTEMPTS;
        worker.removeCallbacks(sync);
        worker.post(sync);
    }

    private void syncSetting() {
        try {
            int desired = ownerActive && Settings.Secure.getInt(
                    context.getContentResolver(), SETTING, 0) == 1 ? '1' : '0';
            int current;
            try (var in = new FileInputStream(NODE)) {
                current = in.read();
            }
            if (current == desired) return;
            try (var out = new FileOutputStream(NODE)) {
                out.write(new byte[]{(byte) desired, '\n'});
            }
            Log.i(TAG, "double_tap_to_wake applied: " + (char) desired);
        } catch (IOException ex) {
            if (--attempts > 0) worker.postDelayed(sync, 2000);
            else Log.w(TAG, "Touch gesture endpoint unavailable after bounded retry", ex);
        } catch (SecurityException ex) {
            Log.e(TAG, "Cannot read the secure double-tap setting", ex);
        }
    }
}
