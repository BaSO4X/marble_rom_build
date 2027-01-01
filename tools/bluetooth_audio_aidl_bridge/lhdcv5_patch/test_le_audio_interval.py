#!/usr/bin/env python3
"""Version-independent validator recognition, refusal and real-ELF regressions.

The minimal instruction fixture contains no strings or function symbols.
STOCK_LIBBLUETOOTH_JNI optionally adds full-image/CLI integration checks.
"""

import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from derive_profile import Elf, derive_le_audio


BASE = 0x100000
FIXTURE = bytes.fromhex(Path(__file__).with_name('le_audio_interval_fixture.hex').read_text())
SYMBOL = '_ZN12_GLOBAL__N_117LeAudioClientImpl14GroupSetActiveEi'


class FixtureElf:
    def __init__(self, data=FIXTURE, base=BASE):
        self.data = data
        self.text = dict(addr=base, size=len(data), flags=6)
        self.symbols = {SYMBOL: (base, len(data))}

    def function_symbols(self):
        return self.symbols

    def section_bytes(self, text):
        return self.data


def changed(offset, word, data=FIXTURE):
    result = bytearray(data)
    struct.pack_into('<I', result, offset, word)
    return bytes(result)


def word_at(data, offset):
    return struct.unpack_from('<I', data, offset)[0]


def insert_nop(data, position):
    """Reassemble relative branches after inserting an instruction."""
    result = bytearray(data[:position] + struct.pack('<I', 0xD503201F) + data[position:])
    for offset in range(0, len(data), 4):
        word = word_at(data, offset)
        if word & 0x7C000000 == 0x14000000:
            shift, bits = 0, 26
        elif word & 0xFF000010 == 0x54000000 or word & 0x7E000000 == 0x34000000:
            shift, bits = 5, 19
        else:
            continue
        immediate = (word >> shift) & ((1 << bits) - 1)
        if immediate & (1 << (bits - 1)):
            immediate -= 1 << bits
        target = offset + immediate * 4
        if 0 <= target < len(data) and target >= position:
            target += 4
        destination = offset + (4 if offset >= position else 0)
        relative = (target - destination) // 4
        mask = ((1 << bits) - 1) << shift
        word = (word & ~mask) | ((relative & ((1 << bits) - 1)) << shift)
        struct.pack_into('<I', result, destination, word)
    return bytes(result)


def rename_registers(data, mapping):
    result = bytearray(data)
    for offset in range(0, len(data), 4):
        word = word_at(data, offset)
        shifts = ()
        if word & 0xFFC00000 in (0x39400000, 0x79400000, 0xB9400000, 0xF9400000,
                                 0x39000000, 0x79000000, 0xB9000000, 0xF9000000):
            shifts = (0, 5)
        elif word & 0x7F000000 in (0x34000000, 0x35000000):
            shifts = (0,)
        elif word & 0xFF00001F == 0x7100001F:
            shifts = (5,)
        elif word & 0x7F800000 in (0x12800000, 0x52800000, 0x72800000):
            shifts = (0,)
        elif word & 0xFFFFFC1F in (0x7A401804, 0x72003C1F, 0xD63F0000):
            shifts = (5,)
        elif word & 0xFFFFFC00 == 0x12001C00:
            shifts = (0, 5)
        elif word & 0x1FE00000 == 0x1A800000 or word & 0x1F000000 == 0x0A000000:
            shifts = (0, 5, 16)
        elif word & 0x1F000000 == 0x1B000000:
            shifts = (0, 5, 10, 16)
        elif word & 0x7F800000 in (0x13000000, 0x53000000):
            shifts = (0, 5)
        for shift in shifts:
            register = (word >> shift) & 31
            word = (word & ~(31 << shift)) | (mapping.get(register, register) << shift)
        struct.pack_into('<I', result, offset, word)
    return bytes(result)


class LeAudioStructureTest(unittest.TestCase):
    def profile(self, data=FIXTURE, base=BASE):
        elf = FixtureElf(data, base)
        return derive_le_audio(elf, elf.text)

    def test_derives_layout_targets_original_instructions_and_exact_guard(self):
        p = self.profile()
        self.assertIsNotNone(p)
        self.assertEqual(p['encoder_hook_va'], BASE + 0x10)
        self.assertEqual(p['decoder_hook_va'], BASE + 0xB4)
        self.assertEqual(p['success_va'], BASE + 0x130)
        self.assertEqual(p['block_va'], BASE)
        self.assertEqual(bytes.fromhex(p['expected_block']), FIXTURE)
        self.assertEqual(p['encoder_original'], word_at(FIXTURE, 0x10))
        self.assertEqual(p['encoder_layout'], dict(channels=0x1E6, sample_rate=0x1E8,
                         bits_per_sample=0x1EC, data_interval_us=0x1F0,
                         client_register=19, format_register=8, interval_register=20))

    def test_unseen_logging_contents_need_no_hash_allowlist(self):
        data = FIXTURE
        for offset, word in ((0x44, 0x52822228), (0x4C, 0x91111021), (0x68, 0x94000001)):
            data = changed(offset, word, data)
        p = self.profile(data)
        self.assertIsNotNone(p)
        self.assertEqual(bytes.fromhex(p['expected_block']), data)
        self.assertNotEqual(p['expected_block'], self.profile()['expected_block'])

    def test_relocated_function(self):
        p = self.profile(base=0x500000)
        self.assertEqual(p['encoder_hook_va'], 0x500010)
        self.assertEqual(p['success_va'], 0x500130)

    def test_moved_logging_block_changes_distances_not_semantics(self):
        data = insert_nop(FIXTURE, 0x44)
        p = self.profile(data)
        self.assertIsNotNone(p)
        self.assertEqual(p['decoder_hook_va'], BASE + 0xB8)
        self.assertEqual(p['success_va'], BASE + 0x134)
        self.assertEqual(bytes.fromhex(p['expected_block']), data)

    def test_padding_before_hook_does_not_assume_encoder_minus_16(self):
        p = self.profile(insert_nop(FIXTURE, 0x10))
        self.assertIsNotNone(p)
        self.assertEqual(p['encoder_hook_va'], BASE + 0x14)
        self.assertEqual(p['encoder_original'], 0x7100191F)

    def test_changed_object_layout_is_derived(self):
        data = bytearray(FIXTURE)
        sizes = {0x39400000: 1, 0x79400000: 2, 0xB9400000: 4}
        for offset in range(0, len(data), 4):
            word = word_at(data, offset)
            size = sizes.get(word & 0xFFC00000)
            if size and (word >> 5) & 31 == 19:
                word += (0x40 // size) << 10
                struct.pack_into('<I', data, offset, word)
        p = self.profile(bytes(data))
        self.assertIsNotNone(p)
        self.assertEqual(p['encoder_layout']['channels'], 0x226)
        self.assertEqual(p['decoder_layout']['data_interval_us'], 0x248)

    def test_changed_register_allocation_is_derived(self):
        data = rename_registers(FIXTURE, {19: 22, 8: 12, 20: 23})
        p = self.profile(data)
        self.assertIsNotNone(p)
        for direction in ('encoder', 'decoder'):
            self.assertEqual(p[direction + '_layout']['client_register'], 22)
            self.assertEqual(p[direction + '_layout']['format_register'], 12)
            self.assertEqual(p[direction + '_layout']['interval_register'], 23)
            self.assertEqual(p[direction + '_original'], 0x7100199F)

    def test_semantic_changes_refuse_hook(self):
        # Width, condition, failure edge, vendor ID, CCMP flags, interval selection,
        # zero fallback, pre-hook setup and protected-path field disagreement.
        changes = {0x18: word_at(FIXTURE, 0x18) ^ 0x40000000,
                   0x14: word_at(FIXTURE, 0x14) ^ 1,
                   0x1C: 0x340008A8,
                   0x78: word_at(FIXTURE, 0x78) ^ 0x400,
                   0xD8: word_at(FIXTURE, 0xD8) ^ 1,
                   0xE8: word_at(FIXTURE, 0xE8) ^ 0x1000,
                   0x12C: 0x52800034,
                   0x04: 0xF94017F3,
                   0x98: word_at(FIXTURE, 0x98) ^ 0x400}
        for offset, word in changes.items():
            with self.subTest(offset=hex(offset)):
                self.assertIsNone(self.profile(changed(offset, word)))

    def test_scratch_value_consumed_at_join_refuses_hook(self):
        self.assertIsNone(self.profile(changed(0x130, 0x2A0A03E8)))  # MOV W8, W10

    def test_flags_consumed_before_kill_refuses_hook(self):
        self.assertIsNone(self.profile(changed(0x130, 0x54000020)))

    def test_external_edge_into_hook_refuses_hook(self):
        branch = 0x14000000 | (((0x10 - 0x44) // 4) & 0x3FFFFFF)
        self.assertIsNone(self.profile(changed(0x44, branch)))

    def test_unverified_fallthrough_refuses_hook(self):
        self.assertIsNone(self.profile(changed(0x6C, 0xD503201F)))

    def test_indirect_jump_refuses_hook(self):
        self.assertIsNone(self.profile(changed(0x44, 0xD61F0140)))

    def test_ambiguous_or_truncated_function_refuses_hook(self):
        self.assertIsNone(self.profile(FIXTURE + FIXTURE))
        self.assertIsNone(self.profile(FIXTURE[:-4]))
        elf = FixtureElf()
        elf.symbols[SYMBOL] = (BASE, 0x100)
        self.assertIsNone(derive_le_audio(elf, elf.text))

    def test_non_executable_unaligned_or_missing_symbol_refuses_hook(self):
        elf = FixtureElf()
        elf.text['flags'] = 2
        self.assertIsNone(derive_le_audio(elf, elf.text))
        self.assertIsNone(self.profile(base=BASE + 1))
        elf = FixtureElf()
        elf.symbols = {}
        self.assertIsNone(derive_le_audio(elf, elf.text))


class LeAudioIntervalProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.environ.get('STOCK_LIBBLUETOOTH_JNI')
        if not path or not os.path.isfile(path):
            raise unittest.SkipTest('STOCK_LIBBLUETOOTH_JNI is not available')
        cls.path = path
        cls.original = Path(path).read_bytes()
        cls.elf = Elf(cls.original, path)
        cls.text = cls.elf.section('.text')
        cls.profile = derive_le_audio(cls.elf, cls.text)
        if cls.profile is None:
            raise AssertionError('provided JNI does not have a verified LE interval structure')

    def test_real_guard_covers_the_entire_identified_function(self):
        address = self.profile['block_va']
        size = len(bytes.fromhex(self.profile['expected_block']))
        self.assertEqual(self.elf.virtual_range(address, size).hex(), self.profile['expected_block'])
        self.assertIn((address, size), self.elf.function_symbols().values())

    def test_required_profile_accepts_real_binary(self):
        result = subprocess.run([sys.executable, str(Path(__file__).with_name('derive_profile.py')),
                                 '--require-le-audio', self.path], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(json.loads(result.stdout)['le_audio'])

    def test_required_profile_refuses_changed_semantics_without_output(self):
        offset = self.profile['encoder_hook_va'] + 4 - self.text['addr'] + self.text['offset']
        data = bytearray(self.original)
        data[offset] ^= 1
        with tempfile.TemporaryDirectory() as temporary:
            source, output = Path(temporary) / 'changed.so', Path(temporary) / 'profile.json'
            source.write_bytes(data)
            command = [sys.executable, str(Path(__file__).with_name('derive_profile.py')), str(source)]
            optional = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(optional.returncode, 0, optional.stderr)
            self.assertIsNone(json.loads(optional.stdout)['le_audio'])
            required = subprocess.run(command + ['--require-le-audio', '--output', str(output)],
                                      capture_output=True, text=True)
            self.assertNotEqual(required.returncode, 0)
            self.assertIn('no structurally verified LE Audio interval layout', required.stderr)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
