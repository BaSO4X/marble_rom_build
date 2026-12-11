package org.zeroarch.marble.aod;

/** Bounds each ramp and gives an in-flight reversal time to reach its new target. */
final class RampWindow {
    static final int BUDGET_MS = 3_000;
    static final int MAX_WAKE_MS = 2 * BUDGET_MS;
    private long deadline;
    private long limit;
    private int direction;

    boolean allow(long now, int nextDirection) {
        if (limit == 0) {
            limit = now + MAX_WAKE_MS;
            deadline = now + BUDGET_MS;
        } else if (nextDirection != 0 && direction != 0 && nextDirection != direction) {
            deadline = Math.min(now + BUDGET_MS, limit);
        }
        if (nextDirection != 0) direction = nextDirection;
        return now < deadline;
    }

    boolean active() {
        return limit != 0;
    }

    void reset() {
        deadline = 0;
        limit = 0;
        direction = 0;
    }
}
