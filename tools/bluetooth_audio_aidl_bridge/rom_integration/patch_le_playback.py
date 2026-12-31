#!/usr/bin/env python3
"""Build the proven marble media priority and count8 firmware, offline only."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

STOCK_NVM_SHA = "e2bc61dd8152e640a6f8f0ec2eb91403e02b97cc60ba455dd584e425de361552"
COUNT8_NVM_SHA = "8bc3a717c06d9dd70bd5dd4d46c0bfed7dccfd0c129fd10c220bda27dc4fdb42"
POOL_OFFSETS = (0x132A, 0x132E)
MEDIA_CONFIGURATION = "Two-OneChan-SnkAse-Lc3_48_4_1"
CALL_CONFIGURATION = "Two-OneChan-SnkAse-Lc3_16_2-Two-OneChan-SrcAse-Lc3_16_2_1"
NVM_MEMBER = "image/hpnv21g.bin"


def count8_nvm(data: bytes) -> bytes:
    digest = hashlib.sha256(data).hexdigest()
    if digest == COUNT8_NVM_SHA:
        return data
    if digest != STOCK_NVM_SHA:
        raise ValueError("unsupported marble HSP2.1 NVM baseline")
    # Both last tag154 pool entries: flag=0, count=3, size=167.
    if data[0x1329:0x1331] != bytes.fromhex("0003a7000003a700"):
        raise ValueError("unexpected tag154 ISO pool pair")
    result = bytearray(data)
    for offset in POOL_OFFSETS:
        result[offset] = 8
    result = bytes(result)
    if hashlib.sha256(result).hexdigest() != COUNT8_NVM_SHA:
        raise ValueError("count8 result differs from the device-tested NVM")
    return result


def audio_scenarios(data: bytes) -> bytes:
    document = json.loads(data)
    changed = False
    for name, preferred in (("Media", MEDIA_CONFIGURATION), ("Conversational", CALL_CONFIGURATION)):
        rows = [row for row in document["scenarios"] if row["name"] == name]
        if len(rows) != 1:
            raise ValueError(f"expected exactly one {name} scenario")
        choices = rows[0]["configurations"]
        if not isinstance(choices, list) or not all(isinstance(c, str) for c in choices):
            raise ValueError(f"invalid {name} configurations")
        # Keep vendor codecs ahead of LC3 for calls. Never invent a duplex layout.
        first = 0
        if name == "Conversational":
            if preferred not in choices:
                raise ValueError("missing 16 kHz duplex LC3 call configuration")
            first = next(i for i, c in enumerate(choices) if "-Lc3_" in c)
        ordered = [c for c in choices if c != preferred]
        ordered.insert(first, preferred)
        changed |= ordered != choices
        rows[0]["configurations"] = ordered
    if not changed:
        return data
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode()


def extract_nvm(seven_zip: str, image: Path) -> bytes:
    data = image.read_bytes()
    if len(data) < 512 or data[510:512] != b"\x55\xaa":
        raise ValueError("expected a raw FAT firmware image")
    sector_size = int.from_bytes(data[11:13], "little")
    sectors = (int.from_bytes(data[19:21], "little") or
               int.from_bytes(data[32:36], "little"))
    declared_size = sector_size * sectors
    if sector_size not in (512, 1024, 2048, 4096) or not (
            len(data) <= declared_size <= 256 * 1024 * 1024):
        raise ValueError("invalid FAT firmware volume size")
    # Xiaomi ships a trimmed image: 4 MiB partition, 64 MiB FAT BPB. Give 7zip
    # a sparse zero-padded *read view*, never expand the flashed image. The
    # extracted member still has to match the complete pinned NVM digest.
    with tempfile.TemporaryDirectory() as temp:
        view = Path(temp) / "firmware.img"
        view.write_bytes(data)
        with view.open("r+b") as stream:
            stream.truncate(declared_size)
        return subprocess.run([seven_zip, "x", "-so", str(view), NVM_MEMBER],
                              check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE).stdout


def nvm_file_offsets(data: bytes) -> list[int]:
    """Resolve the FAT16 directory and chain, not a byte-pattern match."""
    if len(data) < 512 or data[510:512] != b"\x55\xaa":
        raise ValueError("expected a FAT16 boot sector")
    sector = int.from_bytes(data[11:13], "little")
    if sector not in (512, 1024, 2048, 4096) or data[13] not in (1, 2, 4, 8, 16, 32, 64, 128):
        raise ValueError("invalid FAT16 sector/cluster size")
    cluster_bytes = data[13] * sector
    reserved = int.from_bytes(data[14:16], "little") * sector
    fat_bytes = int.from_bytes(data[22:24], "little") * sector
    root_size = int.from_bytes(data[17:19], "little") * 32
    root_start = reserved + data[16] * fat_bytes
    data_start = root_start + ((root_size + sector - 1) // sector) * sector
    if not fat_bytes or not cluster_bytes or root_start + root_size > len(data):
        raise ValueError("unsupported FAT16 layout")

    def chain(first: int) -> list[int]:
        result, seen = [], set()
        cluster = first
        while 2 <= cluster < 0xFFF0:
            fat_offset = reserved + cluster * 2
            start = data_start + (cluster - 2) * cluster_bytes
            if cluster in seen or fat_offset + 2 > reserved + fat_bytes or (
                    start < data_start or start + cluster_bytes > len(data)):
                raise ValueError("invalid or truncated FAT16 cluster chain")
            seen.add(cluster)
            result.extend(range(start, start + cluster_bytes))
            cluster = int.from_bytes(data[fat_offset:fat_offset + 2], "little")
        if cluster < 0xFFF8:
            raise ValueError("unterminated FAT16 cluster chain")
        return result

    def entry(directory: bytes, name: str, is_directory: bool) -> bytes:
        matches = []
        long_parts: dict[int, bytes] = {}
        long_count, long_checksum = 0, -1
        for index in range(0, len(directory), 32):
            row = directory[index:index + 32]
            if len(row) != 32 or row[0] == 0:
                break
            if row[0] == 0xE5:
                long_parts.clear()
                continue
            if row[11] == 0x0F:
                ordinal = row[0] & 0x1F
                if row[0] & 0x40:
                    long_parts.clear()
                    long_count, long_checksum = ordinal, row[13]
                if not ordinal or row[13] != long_checksum or ordinal in long_parts:
                    raise ValueError("invalid FAT16 long filename sequence")
                long_parts[ordinal] = row[1:11] + row[14:26] + row[28:32]
                continue
            short = row[:8].decode("ascii").rstrip()
            suffix = row[8:11].decode("ascii").rstrip()
            filename = short + ("." + suffix if suffix else "")
            if long_parts:
                checksum = 0
                for byte in row[:11]:
                    checksum = (((checksum & 1) << 7) + (checksum >> 1) + byte) & 255
                if checksum != long_checksum or set(long_parts) != set(range(1, long_count + 1)):
                    raise ValueError("invalid FAT16 long filename checksum/order")
                filename = b"".join(long_parts[i] for i in range(1, long_count + 1)).decode("utf-16-le")
                filename = filename.split("\0", 1)[0].rstrip("\uffff")
            long_parts.clear()
            if not row[11] & 0x08 and filename.casefold() == name.casefold():
                matches.append(row)
        if len(matches) != 1 or bool(matches[0][11] & 0x10) != is_directory:
            raise ValueError("unexpected FAT16 NVM directory entry")
        return matches[0]

    image = entry(data[root_start:root_start + root_size], "image", True)
    directory_offsets = chain(int.from_bytes(image[26:28], "little"))
    directory = bytes(data[offset] for offset in directory_offsets)
    nvm = entry(directory, "hpnv21g.bin", False)
    offsets = chain(int.from_bytes(nvm[26:28], "little"))
    size = int.from_bytes(nvm[28:32], "little")
    if not size or size > len(offsets):
        raise ValueError("invalid FAT16 NVM length")
    return offsets[:size]


def firmware_image(seven_zip: str, source: Path, output: Path) -> None:
    if source.resolve() == output.resolve():
        raise ValueError("firmware input and output must be different files")
    original = source.read_bytes()
    nvm = extract_nvm(seven_zip, source)
    patched = count8_nvm(nvm)
    offsets = nvm_file_offsets(original)
    if bytes(original[offset] for offset in offsets) != nvm:
        raise ValueError("FAT16 member disagrees with independent 7zip extraction")
    result = bytearray(original)
    for offset in POOL_OFFSETS:
        result[offsets[offset]] = patched[offset]
    differences = [i for i, (before, after) in enumerate(zip(original, result))
                   if before != after]
    expected = [] if nvm == patched else sorted(offsets[off] for off in POOL_OFFSETS)
    if differences != expected:
        raise ValueError("firmware image changed outside the two pool count bytes")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    try:
        temporary.write_bytes(result)
        if extract_nvm(seven_zip, temporary) != patched:
            raise ValueError("patched FAT member failed extraction verification")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print("count8 firmware:", output, "changed image offsets:", differences)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scenario = commands.add_parser("scenario")
    scenario.add_argument("source", type=Path)
    scenario.add_argument("output", type=Path)
    firmware = commands.add_parser("firmware")
    firmware.add_argument("seven_zip")
    firmware.add_argument("source", type=Path)
    firmware.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "scenario":
        result = audio_scenarios(args.source.read_bytes())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(result)
    else:
        firmware_image(args.seven_zip, args.source, args.output)


if __name__ == "__main__":
    main()
