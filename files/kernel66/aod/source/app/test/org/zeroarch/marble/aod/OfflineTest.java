package org.zeroarch.marble.aod;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

final class OfflineTest {
    private static PanelBackend.State decode(String data) throws IOException {
        return PanelBackend.decode(new ByteArrayInputStream(data.getBytes(StandardCharsets.US_ASCII)));
    }

    private static void check(boolean condition) {
        if (!condition) throw new AssertionError();
    }

    public static void main(String[] args) throws IOException {
        check(decode("4294967295 1\n").equals(new PanelBackend.State(4294967295L, 1)));
        check(decode("0 -1\n").band() == -1);
        for (String input : List.of("4294967296 1", "2 2", "-1 0", "0 1 extra", "")) {
            try {
                decode(input);
                throw new AssertionError(input);
            } catch (IOException expected) {
                // Invalid records must never be converted into a write.
            }
        }
        var path = Files.createTempFile("aod-backend-", ".txt");
        try {
            Files.writeString(path, "23 1\n");
            var backend = new PanelBackend(path.toString());
            backend.write(backend.read(), 0);
            check(Files.readString(path).equals("23 0\n"));
        } finally {
            Files.delete(path);
        }
        System.out.println("PASS panel state decoding, malformed inputs and generation-tagged write format");

        check(!LightBands.valid(Float.NaN) && !LightBands.valid(Float.POSITIVE_INFINITY)
                && !LightBands.valid(-1f));
        check(LightBands.select(150, 0) == 0 && LightBands.select(150, 1) == 1);
        var pattern = Pattern.compile("tcs3701 Ambient Light Sensor Wakeup \\[([0-9.]+)\\]");
        var changes = new ArrayList<Integer>();
        var samples = new ArrayList<Float>();
        int band = 1;
        for (String line : Files.readAllLines(Path.of(args[0]))) {
            var match = pattern.matcher(line);
            if (!match.find()) continue;
            float lux = Float.parseFloat(match.group(1));
            if (!LightBands.valid(lux)) continue;
            int next = LightBands.select(lux, band);
            if (next == band) continue;
            changes.add(next);
            samples.add(lux);
            band = next;
            if (changes.size() == 3) break;
        }
        check(changes.equals(List.of(0, 1, 0)));
        System.out.println("PASS wake-up TYPE_LIGHT capture replay: lux=" + samples + " bands=" + changes);
    }
}
