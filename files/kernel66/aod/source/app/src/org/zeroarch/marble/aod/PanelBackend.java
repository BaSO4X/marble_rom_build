package org.zeroarch.marble.aod;

import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

/** Generation-tagged interface to the built-in panel's AOD-only driver node. */
final class PanelBackend {
    private final String path;

    record State(long generation, int applied, int low, int high, int ceiling) {}

    PanelBackend(String path) {
        this.path = path;
    }

    State read() throws IOException {
        try (var input = new FileInputStream(path)) {
            return decode(input);
        }
    }

    static State decode(InputStream input) throws IOException {
        byte[] data = input.readNBytes(64);
        String[] fields = new String(data, StandardCharsets.US_ASCII).strip().split(" ");
        if (fields.length != 5 || data.length == 64) throw new IOException("Bad AOD state record");
        try {
            long generation = Long.parseLong(fields[0]);
            int applied = Integer.parseInt(fields[1]);
            int low = Integer.parseInt(fields[2]);
            int high = Integer.parseInt(fields[3]);
            int ceiling = Integer.parseInt(fields[4]);
            if (generation < 0 || generation > 0xffff_ffffL || applied < -1 ||
                    (applied == -1 && (low != 0 || high != 0 || ceiling != 0)) ||
                    (applied >= 0 && (low <= 0 || high <= low || high >= 65535 ||
                            applied > high || ceiling < 0 || ceiling > high))) {
                throw new IOException("AOD state fields out of range");
            }
            return new State(generation, applied, low, high, ceiling);
        } catch (NumberFormatException ex) {
            throw new IOException("Bad AOD state fields", ex);
        }
    }

    void write(State state, int dbv) throws IOException {
        byte[] request = (state.generation() + " " + dbv + "\n").getBytes(StandardCharsets.US_ASCII);
        try (var output = new FileOutputStream(path)) {
            output.write(request);
        }
    }
}
