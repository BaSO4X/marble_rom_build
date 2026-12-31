#!/usr/bin/env python3

from hashlib import sha256
from pathlib import Path
import sys


def patch(lib: Path, original: str, expected: str, edits: dict[int, str]) -> None:
    if not lib.is_file() or lib.is_symlink():
        print(f"Skipping missing or linked {lib.name}")
        return

    data = bytearray(lib.read_bytes())
    if sha256(data).hexdigest() != original:
        print(f"Skipping unrecognized {lib.name}")
        return

    for offset, code in edits.items():
        replacement = bytes.fromhex(code)
        data[offset:offset + len(replacement)] = replacement
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected patched hash for {lib.name}")
    lib.write_bytes(data)
    print(f"Patched {lib.name}")


def main(system_ext: Path, vendor: Path) -> None:
    # With no MiHwcExtension, cache only the initial -1 -> 0 transition.
    # Keep the warning for other requests.
    patch(
        system_ext / "lib64/libmisurfaceflinger.so",
        "62acac4a795f6363a9fad9725cd3734a3517e3569a30f6bd26084b8830dfc01a",
        "481956f11a5e2d95155ce481e69b7204f328279b1e7d9f2f79fed3af5c882116",
        {
            0x636D0: (
                "d4000035 68ba44b9 1f050031 61000054 74ba04b9 f4ffff17 "
                "81e8e310 e2aae030 a0008052 5dcf0094 efffff17 1f2003d5"
            ),
        },
    )

    # Only this default dimming backend lacks operation 0.
    props = (vendor / "build.prop").read_text(encoding="utf-8").splitlines()
    libs = vendor / "lib64"
    dimmer = libs / "libdigital-dimming.so"
    if ("vendor.display.disable_stc_dimming=1" not in props
            or not dimmer.is_file()
            or sha256(dimmer.read_bytes()).hexdigest()
            != "63d3e2c8ccdd5823cd11b1dd487cbbe2c9909470b9116dc6f72644b0209994c5"):
        print("Skipping STC dimming patches")
        return

    # Take the existing no-dimmer branch in ProcessModeRenderIntent.
    patch(
        libs / "libsnapdragoncolor-manager.so",
        "48d29917d27ffa3f00b13a4867c8f81afc48f946ae0541cb47c526578e3dc865",
        "a70703786bfb6af1ba91efa5fd0fb75c7728883ecc14141208b31814284206ff",
        {0x11B6C: "43000014"},
    )
    # Skip scaling by exactly 1.0 without changing dirty flags.
    patch(
        libs / "libsnapdragoncolor-qdcm.so",
        "529150b9a1a63c7a456659447c7a270fc74169900000eb2e3ec9f018d9104002",
        "aa74a1f3ba090df1e10a2e19e1799fc3489ce517dd206bda83009a56d20a8365",
        {
            0xF45C: "03106e1e 0020631e 810a416d 800f0054 2141fb70 02e2fa50",
            0xF480: "a3c4fa70 8438fb50 1f2003d5",
        },
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
