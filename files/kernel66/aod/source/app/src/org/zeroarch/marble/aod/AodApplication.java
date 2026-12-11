package org.zeroarch.marble.aod;

import android.app.Application;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.hardware.display.DisplayManager;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;
import android.view.Display;

import java.io.IOException;

/** Starts with the ROM, and adjusts brightness only while the panel is in AOD. */
public final class AodApplication extends Application implements DisplayManager.DisplayListener {
    private static final String TAG = "MarbleAodAls";
    private static final String PANEL = "/sys/class/backlight/panel0-backlight/marble_aod_level";
    private static final int PANEL_RETRIES = 12;
    private static final int PANEL_RETRY_MS = 67;

    private final PanelBackend panel = new PanelBackend(PANEL);
    private final Runnable ramp = this::step;
    private Handler handler;
    private PowerManager.WakeLock rampWakeLock;
    private long nextStep;
    private final RampWindow window = new RampWindow();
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
        var power = getSystemService(PowerManager.class);
        if (power == null) return;
        rampWakeLock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, TAG + ":brightness");
        rampWakeLock.setReferenceCounted(false);
        power.addThermalStatusListener(handler::post, status -> {
            if (listener != null) listener.attempts = PANEL_RETRIES;
            requestStep();
        });
        displays.registerDisplayListener(this, handler);
        handler.post(this::updateSubscription);
    }

    private boolean suspended() {
        Display display = displays.getDisplay(Display.DEFAULT_DISPLAY);
        return display != null && display.getState() == Display.STATE_DOZE_SUSPEND
                && Math.abs(display.getRefreshRate() - 30f) < 0.5f;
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
        handler.removeCallbacks(ramp);
        releaseWakeLock();
        nextStep = 0;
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
        requestStep();
    }

    private void requestStep() {
        if (listener == null || !LightBands.valid(listener.lux) || handler.hasCallbacks(ramp)) return;
        handler.postAtTime(ramp, Math.max(nextStep, SystemClock.uptimeMillis()));
    }

    private void releaseWakeLock() {
        if (rampWakeLock.isHeld()) rampWakeLock.release();
        window.reset();
    }

    private void step() {
        if (listener == null || !suspended()) {
            stopSubscription();
            return;
        }
        var source = listener;
        try {
            var state = panel.read();
            if (source.generation != -1 && source.generation != state.generation()) {
                stopSubscription();
                updateSubscription();
                return;
            }
            if (state.applied() < 0) {
                // DisplayManager can reach DozeSuspend before the kernel commits LP2.
                retryPanel(source);
                return;
            }
            source.generation = state.generation();
            int target = Math.min(LightBands.target(source.lux, state.low(), state.high()), state.ceiling());
            int applied = state.applied();
            if (!suspended()) {
                releaseWakeLock();
                return;
            }
            if (applied == target && source.ownsLevel) {
                releaseWakeLock();
                return;
            }
            // A lower thermal cap takes priority over the ambient ramp step limit.
            boolean aboveCap = applied > state.ceiling();
            if (!aboveCap && !allowStep(Integer.compare(target, applied))) {
                releaseWakeLock();
                return;
            }
            int next = aboveCap ? state.ceiling() : LightBands.step(applied, target);
            panel.write(state, next);
            source.ownsLevel = true;
            nextStep = SystemClock.uptimeMillis() + LightBands.STEP_MS;
            if (next == target) {
                releaseWakeLock();
                Log.i(TAG, "generation=" + state.generation() + " lux=" + source.lux + " DBV=" + next);
            } else {
                handler.postAtTime(ramp, nextStep);
            }
        } catch (IOException ex) {
            // A thermal update may race the write. Reread instead of replaying its stale value.
            retryPanel(source);
            long now = SystemClock.elapsedRealtime();
            if (now - lastError >= 30_000) {
                lastError = now;
                Log.w(TAG, "AOD brightness submission unavailable", ex);
            }
        }
    }

    private boolean allowStep(int direction) {
        if (!window.active()) rampWakeLock.acquire(RampWindow.MAX_WAKE_MS);
        return window.allow(SystemClock.elapsedRealtime(), direction);
    }

    private void retryPanel(SampleListener source) {
        if (source.attempts-- > 0 && allowStep(0)) {
            handler.postDelayed(ramp, PANEL_RETRY_MS);
        } else {
            releaseWakeLock();
        }
    }

    private final class SampleListener implements SensorEventListener {
        private final long startedAt = SystemClock.elapsedRealtimeNanos();
        private long generation = -1;
        private float lux = Float.NaN;
        private int attempts;
        private boolean ownsLevel;

        @Override
        public void onSensorChanged(SensorEvent event) {
            if (listener != this || !suspended() || event.timestamp < startedAt
                    || event.values.length == 0 || !LightBands.valid(event.values[0])) return;
            lux = event.values[0];
            attempts = PANEL_RETRIES;
            requestStep();
        }

        @Override public void onAccuracyChanged(Sensor sensor, int accuracy) {}
    }
}
