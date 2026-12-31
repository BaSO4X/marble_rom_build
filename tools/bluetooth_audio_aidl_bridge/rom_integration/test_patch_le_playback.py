#!/usr/bin/env python3
"""Offline playback packaging tests; optional device-saved fixtures, never ADB."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import patch_le_playback as playback


def fat16_fixture() -> bytearray:
    """Small independent FAT16 directory/chain fixture, including a LFN alias."""
    image = bytearray(512 * 12)
    image[11:13] = (512).to_bytes(2, "little")
    image[13] = 1
    image[14:16] = (1).to_bytes(2, "little")
    image[16] = 1
    image[17:19] = (16).to_bytes(2, "little")
    image[19:21] = (12).to_bytes(2, "little")
    image[22:24] = (1).to_bytes(2, "little")
    image[510:512] = b"\x55\xaa"
    for cluster, following in ((2, 0xFFFF), (3, 5), (5, 0xFFFF)):
        image[512 + 2 * cluster:514 + 2 * cluster] = following.to_bytes(2, "little")
    short_name = b"IMAGE~1    "
    checksum = 0
    for value in short_name:
        checksum = (((checksum & 1) << 7) + (checksum >> 1) + value) & 255
    long_name = ("image\0" + "\uffff" * 7).encode("utf-16-le")
    image[1024] = 0x41
    image[1024 + 11] = 0x0F
    image[1024 + 13] = checksum
    image[1025:1035] = long_name[:10]
    image[1038:1050] = long_name[10:22]
    image[1052:1056] = long_name[22:26]
    image[1056:1067] = short_name
    image[1056 + 11] = 0x10
    image[1056 + 26:1056 + 28] = (2).to_bytes(2, "little")
    image[1536:1547] = b"HPNV21G BIN"
    image[1536 + 11] = 0x20
    image[1536 + 26:1536 + 28] = (3).to_bytes(2, "little")
    image[1536 + 28:1536 + 32] = (600).to_bytes(4, "little")
    return image


class PlaybackProfileTest(unittest.TestCase):
    def test_fat16_resolves_long_name_and_fragmented_file(self):
        offsets = playback.nvm_file_offsets(bytes(fat16_fixture()))
        self.assertEqual(offsets, list(range(2048, 2560)) + list(range(3072, 3160)))

    def test_fat16_rejects_corrupt_names_chains_and_sizes(self):
        mutations = ((1037, b"\x00"),  # bad LFN checksum
                     (518, (3).to_bytes(2, "little")),  # cluster self-cycle
                     (518, (0).to_bytes(2, "little")),  # unallocated next cluster
                     (518, (100).to_bytes(2, "little")),  # extent outside image
                     (1564, (2000).to_bytes(4, "little")),  # file longer than chain
                     (510, b"\x00"), (11, b"\x00\x00"))
        for position, value in mutations:
            image = fat16_fixture()
            image[position:position + len(value)] = value
            with self.subTest(position=position, value=value), self.assertRaises(ValueError):
                playback.nvm_file_offsets(bytes(image))

    def test_only_media_and_call_priority_change_and_are_idempotent(self):
        source = {"_comments_": ["keep"], "scenarios": [
            {"name": "Conversational", "configurations": ["vendor", "other-Lc3_32", playback.CALL_CONFIGURATION]},
            {"name": "Media", "configurations": ["vendor", "fallback"]},
            {"name": "Game", "configurations": ["game"]}]}
        original = json.dumps(source).encode()
        result = playback.audio_scenarios(original)
        source["scenarios"][0]["configurations"] = ["vendor", playback.CALL_CONFIGURATION, "other-Lc3_32"]
        source["scenarios"][1]["configurations"].insert(0, playback.MEDIA_CONFIGURATION)
        self.assertEqual(json.loads(result), source)
        self.assertEqual(playback.audio_scenarios(result), result)

    def test_existing_media_choice_is_moved_not_duplicated(self):
        source = {"scenarios": [{"name": "Media", "configurations": [
            "vendor", playback.MEDIA_CONFIGURATION, "fallback"]},
            {"name": "Conversational", "configurations": [playback.CALL_CONFIGURATION]}]}
        result = json.loads(playback.audio_scenarios(json.dumps(source).encode()))
        self.assertEqual(result["scenarios"][0]["configurations"],
                         [playback.MEDIA_CONFIGURATION, "vendor", "fallback"])

    def test_invalid_scenario_is_rejected(self):
        for rows in ([], [{"name": "Media", "configurations": "invalid"}],
                     [{"name": "Media", "configurations": []}] * 2):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                playback.audio_scenarios(json.dumps({"scenarios": rows}).encode())

    def test_unknown_call_layout_is_rejected(self):
        media = {"name": "Media", "configurations": [playback.MEDIA_CONFIGURATION]}
        call = {"name": "Conversational", "configurations": [playback.CALL_CONFIGURATION]}
        for rows in ([media], [media, call, call], [media, dict(call, configurations=["call"])]):
            with self.assertRaises(ValueError):
                playback.audio_scenarios(json.dumps({"scenarios": rows}).encode())

    def test_unknown_nvm_is_rejected(self):
        for data in (b"", b"0003a7000003a700", bytes(6400)):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                playback.count8_nvm(data)

    def test_firmware_rejects_bad_chain_and_in_place_write(self):
        with tempfile.TemporaryDirectory() as temp:
            source, output = Path(temp) / "stock.img", Path(temp) / "patched.img"
            with patch.object(playback, "extract_nvm", return_value=b"nvm"), \
                 patch.object(playback, "count8_nvm", return_value=b"NVM"), \
                 patch.object(playback, "nvm_file_offsets", side_effect=ValueError("bad FAT")):
                for data in (b"n-v-m", b"nvm-nvm"):
                    source.write_bytes(data)
                    with self.assertRaises(ValueError):
                        playback.firmware_image("7zz", source, output)
                    self.assertFalse(output.exists())
                with self.assertRaises(ValueError):
                    playback.firmware_image("7zz", source, source)

    def test_reextract_failure_preserves_output(self):
        with tempfile.TemporaryDirectory() as temp:
            source, output = Path(temp) / "stock.img", Path(temp) / "patched.img"
            nvm = bytearray(0x1400)
            nvm[0x132A] = nvm[0x132E] = 3
            modified = bytearray(nvm)
            modified[0x132A] = modified[0x132E] = 8
            source.write_bytes(b"FAT" + nvm + b"other firmware")
            output.write_bytes(b"previous output")
            with patch.object(playback, "extract_nvm", side_effect=[bytes(nvm), b"bad"]), \
                 patch.object(playback, "count8_nvm", return_value=bytes(modified)), \
                 patch.object(playback, "nvm_file_offsets", return_value=list(range(3, 3 + len(nvm)))):
                with self.assertRaises(ValueError):
                    playback.firmware_image("7zz", source, output)
            self.assertEqual(output.read_bytes(), b"previous output")
            self.assertFalse(output.with_name(output.name + ".tmp").exists())

    def test_device_saved_fat_fixture(self):
        image = os.environ.get("MARBLE_STOCK_BLUETOOTH_IMAGE")
        seven_zip = os.environ.get("MARBLE_SEVEN_ZIP")
        if not image or not seven_zip:
            self.skipTest("set saved firmware image and 7zip paths for integration test")
        with tempfile.TemporaryDirectory() as temp:
            source = Path(image)
            output = Path(temp) / "bluetooth.img"
            playback.firmware_image(seven_zip, source, output)
            stock_nvm = playback.extract_nvm(seven_zip, source)
            patched_nvm = playback.extract_nvm(seven_zip, output)
            self.assertEqual(hashlib.sha256(stock_nvm).hexdigest(), playback.STOCK_NVM_SHA)
            self.assertEqual(hashlib.sha256(patched_nvm).hexdigest(), playback.COUNT8_NVM_SHA)
            differences = [i for i, (a, b) in enumerate(zip(stock_nvm, patched_nvm)) if a != b]
            self.assertEqual(differences, list(playback.POOL_OFFSETS))
            self.assertEqual(len(source.read_bytes()), len(output.read_bytes()))
            repeated = Path(temp) / "repeated.img"
            playback.firmware_image(seven_zip, output, repeated)
            self.assertEqual(repeated.read_bytes(), output.read_bytes())


if __name__ == "__main__":
    unittest.main()
