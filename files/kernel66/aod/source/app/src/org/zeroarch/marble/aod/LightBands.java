package org.zeroarch.marble.aod;

/** Initial two-band lux thresholds. Panel command levels are owned by the kernel. */
final class LightBands {
    private static final float DARK_LUX = 100f;
    private static final float BRIGHT_LUX = 250f;

    static boolean valid(float lux) {
        return Float.isFinite(lux) && lux >= 0f;
    }

    static int select(float lux, int appliedBand) {
        if (lux <= DARK_LUX) return 0;
        if (lux >= BRIGHT_LUX) return 1;
        return appliedBand;
    }
}
