package org.zeroarch.marble.aod;

/** Maps ambient lux to a bounded, evenly stepped panel drive value. */
final class LightBands {
    private static final float DARK_LUX = 100f;
    private static final float BRIGHT_LUX = 250f;
    // Leave at least one 30 Hz frame between sequential panel requests.
    static final int STEP_MS = 34;
    static final int MAX_STEP = 8;

    static boolean valid(float lux) {
        return Float.isFinite(lux) && lux >= 0f;
    }

    static int target(float lux, int low, int high) {
        if (lux <= DARK_LUX) return low;
        if (lux >= BRIGHT_LUX) return high;
        return low + Math.round((lux - DARK_LUX) / (BRIGHT_LUX - DARK_LUX) * (high - low));
    }

    static int step(int applied, int target) {
        return applied + Math.max(-MAX_STEP, Math.min(MAX_STEP, target - applied));
    }
}
