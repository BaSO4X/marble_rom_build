package org.zeroarch.marble.aod;

import android.app.Application;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.hardware.display.DisplayManager;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Log;
import android.view.Display;

import java.io.IOException;

/** Starts with the ROM, and owns only the low-power brightness band. */
public final class AodApplication extends Application implements DisplayManager.DisplayListener {
    private static final String TAG = "MarbleAodAls";
    private static final String PANEL = "/sys/class/backlight/panel0-backlight/marble_aod_level";

    private final PanelBackend panel = new PanelBackend(PANEL);
    private Handler handler;
    private DisplayManager displays;
    private SensorManager sensors;
    private Sensor light;
    private SampleListener listener;
    private long lastError = -30_000;

    @Override
    public void onCreate() {
        super.onCreate();
        var thread = new HandlerThread("MarbleAodAls");
        thread.start();
        handler = new Handler(thread.getLooper());
        handler.post(() -> new DoubleTapSettings(this, handler).start());
        displays = getSystemService(DisplayManager.class);
        sensors = getSystemService(SensorManager.class);
        if (displays == null || sensors == null) return;
        light = sensors.getDefaultSensor(Sensor.TYPE_LIGHT, true);
        if (light == null) {
            Log.w(TAG, "Wake-up TYPE_LIGHT unavailable");
            return;
        }
        displays.registerDisplayListener(this, handler);
        handler.post(this::updateSubscription);
    }

    private boolean suspended() {
        Display display = displays.getDisplay(Display.DEFAULT_DISPLAY);
        return display != null && display.getState() == Display.STATE_DOZE_SUSPEND;
    }

    private void updateSubscription() {
        if (!suspended()) {
            stopSubscription();
        } else if (listener == null) {
            var pending = new SampleListener();
            if (sensors.registerListener(pending, light, SensorManager.SENSOR_DELAY_NORMAL, 0, handler)) {
                listener = pending;
            }
        }
    }

    private void stopSubscription() {
        if (listener == null) return;
        sensors.unregisterListener(listener);
        listener = null;
    }

    @Override public void onDisplayAdded(int id) { onDisplayChanged(id); }
    @Override public void onDisplayRemoved(int id) { onDisplayChanged(id); }

    @Override
    public void onDisplayChanged(int id) {
        if (id != Display.DEFAULT_DISPLAY) return;
        updateSubscription();
        if (listener != null && LightBands.valid(listener.lux)) submit(listener);
    }

    private void submit(SampleListener source) {
        try {
            var state = panel.read();
            if (source.generation != -1 && source.generation != state.generation()) {
                stopSubscription();
                updateSubscription();
                return;
            }
            if (state.band() < 0) return;
            source.generation = state.generation();
            int band = LightBands.select(source.lux, state.band());
            if (band != state.band() && suspended()) {
                panel.write(state, band);
                Log.i(TAG, "generation=" + state.generation() + " lux=" + source.lux + " band=" + band);
            }
        } catch (IOException ex) {
            long now = SystemClock.elapsedRealtime();
            if (now - lastError >= 30_000) {
                lastError = now;
                Log.w(TAG, "AOD brightness submission unavailable", ex);
            }
        }
    }

    private final class SampleListener implements SensorEventListener {
        private final long startedAt = SystemClock.elapsedRealtimeNanos();
        private long generation = -1;
        private float lux = Float.NaN;

        @Override
        public void onSensorChanged(SensorEvent event) {
            if (listener != this || !suspended() || event.timestamp < startedAt
                    || event.values.length == 0 || !LightBands.valid(event.values[0])) return;
            lux = event.values[0];
            submit(this);
        }

        @Override public void onAccuracyChanged(Sensor sensor, int accuracy) {}
    }
}
