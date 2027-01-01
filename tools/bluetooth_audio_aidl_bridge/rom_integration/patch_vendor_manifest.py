#!/usr/bin/env python3
"""Declare the standard Bluetooth Audio HIDL provider as 2.1.

The audio HAL service registers android.hardware.bluetooth.audio@2.1 before
falling back to 2.0, but hwservicemanager only accepts it when the device
manifest declares 2.1. A 2.1 declaration also covers 2.0 clients.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


HAL_BLOCK = re.compile(
    r'<hal format="hidl">\s*<name>android\.hardware\.bluetooth\.audio</name>.*?</hal>',
    re.DOTALL,
)
STOCK_VERSION = "<version>2.0</version>"
STOCK_FQNAME = "<fqname>@2.0::IBluetoothAudioProvidersFactory/default</fqname>"
PATCHED_VERSION = "<version>2.1</version>"
PATCHED_FQNAME = "<fqname>@2.1::IBluetoothAudioProvidersFactory/default</fqname>"


def fail(message: str) -> None:
    raise ValueError(message)


def patch_manifest(text: str) -> tuple[str, bool]:
    blocks = list(HAL_BLOCK.finditer(text))
    if len(blocks) != 1:
        fail(f"expected one HIDL android.hardware.bluetooth.audio entry, found {len(blocks)}")
    block = blocks[0].group(0)
    if PATCHED_VERSION in block and PATCHED_FQNAME in block and STOCK_VERSION not in block:
        return text, False
    if block.count(STOCK_VERSION) != 1 or block.count(STOCK_FQNAME) != 1:
        fail("unexpected android.hardware.bluetooth.audio declaration:\n" + block)
    patched = block.replace(STOCK_VERSION, PATCHED_VERSION).replace(
        STOCK_FQNAME, PATCHED_FQNAME
    )
    start, end = blocks[0].span()
    return text[:start] + patched + text[end:], True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="vendor manifest to patch in place")
    args = parser.parse_args()

    text = args.manifest.read_text(encoding="utf-8")
    patched, changed = patch_manifest(text)
    if changed:
        args.manifest.write_text(patched, encoding="utf-8")
    print(f"bluetooth_audio_hidl_version={'2.1 (patched)' if changed else '2.1 (present)'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, UnicodeError, ValueError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error
