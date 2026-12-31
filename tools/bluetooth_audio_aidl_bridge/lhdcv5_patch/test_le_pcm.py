#!/usr/bin/env python3
"""Offline donor ABI and compiled AArch64 PCM tests (optional Unicorn).

Set STOCK_LIBBLUETOOTH_JNI and LE_PCM_STUB_OBJECT to run all checks.
"""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from derive_profile import Elf, PCM_FUNCTIONS, derive_le_pcm, derive, as_header

try:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn import arm64_const as reg
except ImportError:
    Uc = None


def donor_site(elf, name_fragment, offset):
    matches = [(address, size) for name, (address, size) in elf.function_symbols().items()
               if name in {row[0] for row in PCM_FUNCTIONS} and name_fragment in name]
    assert len(matches) == 1 and offset < matches[0][1]
    return matches[0][0] + offset


class PcmProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.environ.get("STOCK_LIBBLUETOOTH_JNI")
        if not cls.path or not os.path.isfile(cls.path):
            raise unittest.SkipTest("stock fixture unavailable")
        with open(cls.path, "rb") as source:
            cls.blob = source.read()
        cls.elf = Elf(cls.blob, cls.path)
        cls.symbols = cls.elf.function_symbols()

    def test_profile_and_call_sites(self):
        profile = derive_le_pcm(self.elf, self.symbols)
        start = donor_site(self.elf, 'StartSendingAudioEi', 0)
        self.assertEqual(profile['sites'], [start + 0x674, start + 0x75c])
        self.assertEqual(len(profile['guards']), len(PCM_FUNCTIONS))
        for guard, (_, size, _) in zip(profile['guards'], PCM_FUNCTIONS):
            self.assertEqual(bytes.fromhex(guard['expected']), self.elf.virtual_range(guard['va'], size))
        self.assertIn("kLePcmSupported = true", as_header(derive(self.path)))

    def test_each_function_mutation_refuses_patch(self):
        text = self.elf.section(".text")
        for name, _, _ in PCM_FUNCTIONS:
            with self.subTest(name=name):
                changed = bytearray(self.blob)
                address = self.symbols[name][0]
                changed[text["offset"] + address - text["addr"] + 24] ^= 1
                self.assertIsNone(derive_le_pcm(Elf(bytes(changed), "mutated"), self.symbols))

    def test_required_pcm_refuses_changed_encoder_call(self):
        text = self.elf.section('.text')
        address = donor_site(self.elf, 'StartSendingAudioEi', 0x674)
        blob = bytearray(self.blob)
        blob[text['offset'] + address - text['addr']] ^= 0x20
        with tempfile.TemporaryDirectory() as tmp:
            library, output = Path(tmp) / 'changed.so', Path(tmp) / 'profile.h'
            library.write_bytes(blob)
            run = subprocess.run([sys.executable, str(Path(__file__).with_name('derive_profile.py')),
                                  '--require-le-audio', '--require-le-pcm', '--output',
                                  str(output), str(library)], capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('unverified session PCM encoder ABI', run.stderr)
            self.assertFalse(output.exists())

    def test_log_line_move_preserves_abi_and_updates_byte_guard(self):
        text = self.elf.section('.text')
        base = donor_site(self.elf, 'StartSendingAudioEi', 0)
        offset = text['offset'] + base - text['addr'] + 0x38
        blob = bytearray(self.blob)
        blob[offset] ^= 0x20
        changed = derive_le_pcm(Elf(bytes(blob), 'log-line'), self.symbols)
        guard = next(bytes.fromhex(g['expected']) for g in changed['guards'] if g['va'] == base)
        self.assertEqual(guard[0x38], blob[offset])

    def test_asrc_slot_must_point_to_the_default_callback(self):
        from donor_abi import page_address
        pc = donor_site(self.elf, 'SourceAudioHalAsrcC1', 0x1b8)
        page, add = struct.unpack('<II', self.elf.virtual_range(pc, 8))
        address = page_address(pc, page) + ((add >> 10) & 4095)
        data = self.elf.section('.data')
        offset = data['offset'] + address - data['addr']
        for target in (offset, offset + 8):
            blob = bytearray(self.blob)
            blob[target] ^= 8
            self.assertIsNone(derive_le_pcm(Elf(bytes(blob), 'bad callback'), self.symbols))

    def test_missing_symbol_refuses_patch(self):
        symbols = dict(self.symbols)
        del symbols[PCM_FUNCTIONS[0][0]]
        self.assertIsNone(derive_le_pcm(self.elf, symbols))


class PcmMachineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.environ.get("LE_PCM_STUB_OBJECT")
        if Uc is None or not path or not os.path.isfile(path):
            raise unittest.SkipTest("Unicorn/compiled PCM stub unavailable")
        with open(path, "rb") as source:
            elf = Elf(source.read(), path)
        cls.stub = elf.section_bytes(elf.section(".text"))
        cls.end = 36  # le_pcm_return: explicit audited adapter layout
        cls.helper_slot = 40
        helper_path = os.environ.get("LE_PCM_HELPER_OBJECT")
        if not helper_path or not os.path.isfile(helper_path):
            raise unittest.SkipTest("compiled C++ PCM helper unavailable")
        with open(helper_path, "rb") as source:
            helper = Elf(source.read(), helper_path)
        cls.helper_code = helper.section_bytes(helper.section(".text"))

    def run_stub(self, bits=16, channels=2, state=2, source=True, hal=True, codec=6):
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        for page in (0x10000, 0x20000, 0x30000, 0x40000, 0x50000, 0x60000, 0x70000):
            uc.mem_map(page, 0x1000)
        uc.mem_write(0x10000, self.stub)
        uc.mem_write(0x10000 + self.helper_slot, struct.pack("<Q", 0x70000))
        uc.mem_write(0x70000, self.helper_code)
        uc.mem_write(0x60000, bytes.fromhex("c0035fd6"))  # ret
        uc.mem_write(0x20278, struct.pack("<Q", 0x30000 if source else 0))
        uc.mem_write(0x30008, struct.pack("<I", state))
        uc.mem_write(0x300b0, struct.pack("<Q", 0x31000 if hal else 0))
        uc.mem_write(0x30096, bytes([channels]))
        uc.mem_write(0x30098, struct.pack("<I", 48000))
        uc.mem_write(0x3009c, bytes([bits]))
        local = bytearray(range(24))
        stream = bytearray(range(24, 48))
        local[12] = 24
        stream[12] = 24
        uc.mem_write(0x40000, bytes(local))
        uc.mem_write(0x40040, bytes(stream))
        uc.mem_write(0x40088, struct.pack("<Q", 0x40200))
        uc.mem_write(0x40200, bytes([codec]))
        for number in range(19, 31):
            uc.reg_write(getattr(reg, "UC_ARM64_REG_X%d" % number), 0x90000 + number)
        # Real call-site x23 points to a log string, NOT the client.
        uc.reg_write(reg.UC_ARM64_REG_X23, 0x60080)
        uc.mem_write(0x60080, b"x {}, id\x00")
        uc.mem_write(0x50f08, struct.pack("<Q", 0x20000))
        uc.reg_write(reg.UC_ARM64_REG_X0, 0x40080)
        uc.reg_write(reg.UC_ARM64_REG_X1, 0x40000)
        uc.reg_write(reg.UC_ARM64_REG_X2, 0x40040)
        uc.reg_write(reg.UC_ARM64_REG_X8, 0x60000)
        uc.reg_write(reg.UC_ARM64_REG_SP, 0x50f00)
        preserved = {n: uc.reg_read(getattr(reg, "UC_ARM64_REG_X%d" % n))
                     for n in range(19, 31)}
        calls = []
        def observe(machine, address, size, _):
            if address == 0x60000:
                first = machine.reg_read(reg.UC_ARM64_REG_X1)
                second = machine.reg_read(reg.UC_ARM64_REG_X2)
                calls.append((bytes(machine.mem_read(first, 24)),
                              bytes(machine.mem_read(second, 24))))
                machine.reg_write(reg.UC_ARM64_REG_W0, 0)
            if address == 0x10000 + self.end:
                machine.emu_stop()
        uc.hook_add(UC_HOOK_CODE, observe)
        uc.emu_start(0x10000, 0x10000 + len(self.stub), count=300)
        self.assertEqual(uc.reg_read(reg.UC_ARM64_REG_SP), 0x50f00)
        for n, value in preserved.items():
            self.assertEqual(uc.reg_read(getattr(reg, "UC_ARM64_REG_X%d" % n)), value)
        self.assertEqual(bytes(uc.mem_read(0x40000, 24)), bytes(local))
        self.assertEqual(bytes(uc.mem_read(0x40040, 24)), bytes(stream))
        return uc, calls, local, stream

    def test_16_and_24_preserve_remote_parameters(self):
        for bits in (16, 24):
            for channels in (1, 2):
                with self.subTest(bits=bits, channels=channels):
                    _, calls, local, stream = self.run_stub(bits, channels)
                    self.assertEqual(len(calls), 1)
                    local[6] = channels
                    local[8:12] = struct.pack("<I", 48000)
                    local[12] = bits
                    stream[12] = bits
                    self.assertEqual(calls[0], (bytes(local), bytes(stream)))

    def test_donor_saves_client_before_reusing_x23(self):
        path = os.environ.get("STOCK_LIBBLUETOOTH_JNI")
        if not path:
            self.skipTest("stock fixture unavailable")
        with open(path, "rb") as source:
            elf = Elf(source.read(), path)
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.mem_map(0x10000, 0x1000)
        uc.mem_map(0x50000, 0x1000)
        uc.mem_write(0x10000, elf.virtual_range(donor_site(elf, 'StartSendingAudioEi', 0x14c), 4))
        uc.reg_write(reg.UC_ARM64_REG_SP, 0x50f00)
        uc.reg_write(reg.UC_ARM64_REG_X23, 0x20000)
        uc.emu_start(0x10000, 0x10004, count=1)
        self.assertEqual(struct.unpack("<Q", uc.mem_read(0x50f08, 8))[0], 0x20000)
        self.assertEqual(elf.virtual_range(donor_site(elf, 'StartSendingAudioEi', 0x488), 4), bytes.fromhex("f40740f9"))

    def test_non_lc3_calls_stock_unchanged(self):
        _, calls, local, stream = self.run_stub(bits=32, state=0, source=False, codec=0xff)
        self.assertEqual(calls, [(bytes(local), bytes(stream))])

    def test_stock_format_and_width_agree(self):
        path = os.environ.get("STOCK_LIBBLUETOOTH_JNI")
        if not path:
            self.skipTest("stock fixture unavailable")
        with open(path, "rb") as source:
            elf = Elf(source.read(), path)
        for bits in (16, 24):
            uc, calls, _, _ = self.run_stub(bits)
            local, stream = calls[0]
            # Execute the actual donor format selector and width getter,
            # using the two config copies made by the compiled trampoline.
            uc.mem_write(0x40088, stream)
            uc.mem_write(0x400a0, local)
            uc.mem_write(0x40080, b"\x06")  # LC3 codec id
            uc.mem_write(0x10100, elf.virtual_range(donor_site(elf, '11InitEncoder', 0x138), 24))
            uc.reg_write(reg.UC_ARM64_REG_X20, 0x40080)
            uc.emu_start(0x10100, 0x10118, count=6)
            fmt = struct.unpack("<I", uc.mem_read(0x400e0, 4))[0]
            uc.mem_write(0x10200, elf.virtual_range(donor_site(elf, 'GetNumOfBytesPerSample', 0x24), 36))
            uc.mem_write(0x40100, struct.pack("<Q", 0x40080))
            uc.reg_write(reg.UC_ARM64_REG_X0, 0x400f8)
            uc.emu_start(0x10200, 0x10224, count=9)
            width = uc.reg_read(reg.UC_ARM64_REG_W0)
            self.assertEqual((fmt, width), (0, 2) if bits == 16 else (1, 4))

    def test_invalid_session_never_calls_encoder(self):
        for settings in ({"bits": 32}, {"bits": 0}, {"channels": 0},
                         {"state": 0}, {"source": False}, {"hal": False}):
            with self.subTest(settings=settings):
                uc, calls, _, _ = self.run_stub(**settings)
                self.assertEqual(calls, [])
                self.assertEqual(uc.reg_read(reg.UC_ARM64_REG_W0), 0xffffff80)


if __name__ == "__main__":
    unittest.main()
