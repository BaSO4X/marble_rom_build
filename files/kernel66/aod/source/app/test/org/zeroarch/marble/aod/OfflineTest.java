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
        check(decode("4294967295 28 20 245 245\n").equals(new PanelBackend.State(4294967295L, 28, 20, 245, 245)));
        check(decode("0 -1 0 0 0\n").applied() == -1);
        check(decode("23 0 20 245 0\n").ceiling() == 0);
        for (String input : List.of("4294967296 1 20 245 245", "2 2", "-1 20 20 245 245",
                "0 246 20 245 245", "0 20 20 245 246", "0 -1 20 245 245", "")) {
            try {
                decode(input);
                throw new AssertionError(input);
            } catch (IOException expected) {
                // Invalid records must never be converted into a write.
            }
        }
        var path = Files.createTempFile("aod-backend-", ".txt");
        try {
            Files.writeString(path, "23 20 20 245 245\n");
            var backend = new PanelBackend(path.toString());
            backend.write(backend.read(), 28);
            check(Files.readString(path).equals("23 28\n"));
        } finally {
            Files.delete(path);
        }
        System.out.println("PASS panel state decoding, malformed inputs and generation-tagged write format");

        check(!LightBands.valid(Float.NaN) && !LightBands.valid(Float.POSITIVE_INFINITY)
                && !LightBands.valid(-1f));
        check(LightBands.target(100, 20, 245) == 20);
        check(LightBands.target(150, 20, 245) == 95);
        check(LightBands.target(200, 20, 245) == 170);
        check(LightBands.target(250, 20, 245) == 245);
        var up = ramp(20, 245);
        var down = ramp(245, 20);
        check(up.size() == 29 && down.size() == 29);
        check(up.get(0) == 28 && up.get(up.size() - 1) == 245);
        check(down.get(0) == 237 && down.get(down.size() - 1) == 20);
        check(LightBands.step(up.get(5), 20) == up.get(4));
        System.out.println("PASS linear lux mapping and monotonic ramp, up=" + up + " down=" + down);
        var window = new RampWindow();
        int applied = 245;
        for (long ms = 10; ms < 1660; ms += 65) {
            check(window.allow(ms, -1));
            applied = LightBands.step(applied, 20);
        }
        for (long ms = 1660; applied < 245; ms += 65) {
            check(window.allow(ms, 1));
            applied = LightBands.step(applied, 245);
        }
        check(!window.allow(6010, -1));
        window.reset();
        check(window.allow(6011, 1));
        System.out.println("PASS 65 ms ramp reversal completes with a bounded wake window");
        var pattern = Pattern.compile("tcs3701 Ambient Light Sensor Wakeup \\[([0-9.]+)\\]");
        var changes = new ArrayList<Integer>();
        var samples = new ArrayList<Float>();
        int target = 245;
        for (String line : Files.readAllLines(Path.of(args[0]))) {
            var match = pattern.matcher(line);
            if (!match.find()) continue;
            float lux = Float.parseFloat(match.group(1));
            if (!LightBands.valid(lux)) continue;
            int next = LightBands.target(lux, 20, 245);
            if (next == target || (next != 20 && next != 245)) continue;
            changes.add(next);
            samples.add(lux);
            target = next;
            if (changes.size() == 3) break;
        }
        check(changes.equals(List.of(20, 245, 20)));
        System.out.println("PASS wake-up TYPE_LIGHT capture replay: lux=" + samples + " targets=" + changes);
    }

    private static ArrayList<Integer> ramp(int start, int end) {
        var points = new ArrayList<Integer>();
        for (int applied = start; applied != end;) {
            int next = LightBands.step(applied, end);
            check(Math.abs(next - applied) <= LightBands.MAX_STEP);
            check(Integer.signum(next - applied) == Integer.signum(end - start));
            applied = next;
            points.add(applied);
        }
        return points;
    }
}
