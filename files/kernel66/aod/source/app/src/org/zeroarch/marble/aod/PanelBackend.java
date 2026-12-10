package org.zeroarch.marble.aod;

import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

/** Generation-tagged interface to the built-in panel's AOD-only driver node. */
final class PanelBackend {
    private final String path;

    record State(long generation, int band) {}

    PanelBackend(String path) {
        this.path = path;
    }

    State read() throws IOException {
        try (var input = new FileInputStream(path)) {
            return decode(input);
        }
    }

    static State decode(InputStream input) throws IOException {
        byte[] data = input.readNBytes(32);
        String[] fields = new String(data, StandardCharsets.US_ASCII).strip().split(" ");
        if (fields.length != 2 || data.length == 32) throw new IOException("Bad AOD state record");
        try {
            long generation = Long.parseLong(fields[0]);
            int band = Integer.parseInt(fields[1]);
            if (generation < 0 || generation > 0xffff_ffffL || band < -1 || band > 1) {
                throw new IOException("AOD state fields out of range");
            }
            return new State(generation, band);
        } catch (NumberFormatException ex) {
            throw new IOException("Bad AOD state fields", ex);
        }
    }

    void write(State state, int band) throws IOException {
        byte[] request = (state.generation() + " " + band + "\n").getBytes(StandardCharsets.US_ASCII);
        try (var output = new FileOutputStream(path)) {
            output.write(request);
        }
    }
}
