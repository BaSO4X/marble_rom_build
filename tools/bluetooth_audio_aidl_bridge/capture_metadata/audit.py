#!/usr/bin/env python3
"""Check the capture profile's ELF/ABI and linkage without loading device code."""
from pathlib import Path
import re
import subprocess
import sys


def audit(ndk: Path, original_session: Path, original_hal: Path,
          session: Path, hal: Path, bridge: Path) -> None:
    toolchain = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"

    def tool(name: str, *args: str) -> str:
        return subprocess.check_output([str(toolchain / name), *args], text=True)

    def symbols(path: Path, defined: bool) -> set[str]:
        text = tool("llvm-nm", "-D", "--defined-only" if defined else "--undefined-only",
                    "--format=posix", str(path))
        return {line.split()[0].split("@")[0] for line in text.splitlines() if line.strip()}

    def require(ok: bool, message: str) -> None:
        if not ok:
            raise ValueError(message)

    for path, soname in ((session, "libbluetooth_audio_session.so"),
                         (hal, "audio.bluetooth.default.so"), (bridge, None)):
        info = tool("llvm-readelf", "-h", "-d", "--notes", "--dyn-syms", "--wide", str(path))
        require(bool(re.search(r"Class:\s+ELF64", info)), f"not ELF64: {path}")
        require(bool(re.search(r"Machine:\s+AArch64", info)), f"not AArch64: {path}")
        require(bool(re.search(r"Type:\s+DYN", info)), f"not DYN/PIE: {path}")
        require(bool(re.search(r"FLAGS.*BIND_NOW", info)), f"missing BIND_NOW: {path}")
        require(not re.search(r"RPATH|RUNPATH|\(ANDROID_RELR\)", info), f"bad dynamic tags: {path}")
        if soname:
            require(bool(re.search(r"\(ANDROID_RELA\)", info)), f"missing packed relocations: {path}")
            require(f"[{soname}]" in info, f"bad SONAME: {path}")
            require("(RELR)" in info, f"missing RELR: {path}")
            require(bool(re.search(r"GLOBAL.*DEFAULT.*__cfi_check$", info, re.M)), f"missing CFI: {path}")
            require(bool(re.search(r"GLOBAL.*DEFAULT.*UND __cfi_slowpath@", info, re.M)), f"missing cross-DSO CFI: {path}")
        else:
            require("FLAGS_1" in info and "PIE" in info, f"bridge is not PIE: {path}")
        if path == hal:
            require("aarch64 feature: BTI, PAC" in info, "HAL lost BTI/PAC")

    # Preserve every old Android Bluetooth session/port function and the HAL
    # entry point. Additional capture-only methods are intentional ABI additions.
    for old, new in ((original_session, session), (original_hal, hal)):
        required = {symbol for symbol in symbols(old, True)
                    if symbol.startswith(("_ZN7android9bluetooth5audio", "_ZNK7android9bluetooth5audio",
                                          "_ZTVN7android9bluetooth5audio")) or symbol in ("HMI", "__cfi_check")}
        missing = required - symbols(new, True)
        require(not missing, f"lost public symbols in {new}: {sorted(missing)}")
        old_needed = re.findall(r"Shared library: \[([^]]+)\]", tool("llvm-readelf", "-d", str(old)))
        new_needed = re.findall(r"Shared library: \[([^]]+)\]", tool("llvm-readelf", "-d", str(new)))
        require(old_needed == new_needed, f"NEEDED order changed in {new}: {old_needed} -> {new_needed}")

    capture_symbol = "_ZN7android9bluetooth5audio21BluetoothAudioSession14GetCapturePortEt"
    require(capture_symbol in symbols(session, True), "session does not export GetCapturePort(cookie)")
    require(capture_symbol in symbols(hal, False), "HAL not linked to GetCapturePort(cookie)")
    custom = "vendor6marble9bluetooth5audio4V1_0"
    for path in (session, hal, bridge):
        require(not any(custom in name for name in symbols(path, False)), f"unresolved capture interface in {path}")

    # The generated callback must be identical across both DSOs and inherit the
    # original HIDL port, so there is no new global service/VINTF dependency.
    demangled = tool("llvm-nm", "-D", "--defined-only", "--demangle", str(session))
    require("ICaptureAudioPort::interfaceChain" in demangled, "missing capability negotiation in session")
    require("BpHwCaptureAudioPort::updateCaptureMetadata" in demangled, "missing remote capture method in session")
    # The executable is stripped and does not export its callback methods.
    require(b"vendor.marble.bluetooth.audio@1.0::ICaptureAudioPort" in bridge.read_bytes(),
            "bridge does not contain the negotiated capture descriptor")
    print("Capture ELF, existing public ABI, dependencies and callback linkage audit passed")


if __name__ == "__main__":
    if len(sys.argv) != 7:
        raise SystemExit("Usage: audit.py NDK ORIGINAL_SESSION ORIGINAL_HAL SESSION HAL BRIDGE")
    audit(*(Path(value) for value in sys.argv[1:]))
