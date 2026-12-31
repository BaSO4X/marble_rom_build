#!/usr/bin/env python3
"""Run compiled AArch64 credit code and the donor fragmenter in Unicorn.

Set STOCK_LIBBLUETOOTH_JNI and ISO_CREDIT_RESERVE_OBJECT. Unicorn is an optional
offline test dependency, not a ROM/build dependency. Missing fixtures skip.
"""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from derive_profile import Elf, as_header, as_shell, derive, derive_iso_credits
from iso_credit_profile import ISO_CREDIT_FUNCTIONS
from donor_abi import page_address

try:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn import arm64_const as reg
except ImportError:
    Uc = None


class _StockFixture:
    @classmethod
    def setUpClass(cls):
        cls.path = os.environ.get("STOCK_LIBBLUETOOTH_JNI")
        if not cls.path or not os.path.isfile(cls.path):
            raise unittest.SkipTest("stock library is unavailable")
        with open(cls.path, "rb") as source:
            cls.blob = source.read()
        cls.elf = Elf(cls.blob, cls.path)
        cls.symbols = cls.elf.function_symbols()
        cls.profile = derive_iso_credits(cls.elf, cls.symbols)
        if cls.profile is None:
            raise AssertionError("supplied ISO donor did not pass ABI verification: " + cls.path)


class IsoProfileTest(_StockFixture, unittest.TestCase):
    def test_continuations_and_header(self):
        send = self.symbols[ISO_CREDIT_FUNCTIONS[0][0]][0]
        self.assertEqual(self.profile["hook_va"], send + 0x1fc)
        self.assertEqual(self.elf.virtual_range(self.profile["hook_va"], 4),
                         bytes.fromhex("88ffdf48"))
        self.assertEqual(self.elf.virtual_range(self.profile["success_va"], 8),
                         bytes.fromhex("792200117a120011"))
        self.assertEqual(self.elf.virtual_range(self.profile["failure_va"], 4),
                         bytes.fromhex("28008052"))
        profile = derive(self.path)
        self.assertIn("kIsoCreditsSupported = true", as_header(profile))
        self.assertIn("iso_credit_hook_va=", as_shell(profile))

    def mutated_elf(self, address, value):
        changed = bytearray(self.blob)
        section = next(sec for sec in self.elf.sections
                       if sec['addr'] <= address < sec['addr'] + sec['size'])
        start = section['offset'] + address - section['addr']
        changed[start:start + len(value)] = value
        return Elf(bytes(changed), "mutated stock")

    def test_abi_mutations_disable_hook(self):
        # Leave symbols, sizes, build ID and the other functions intact.
        for index, offset, word in (
                (0, 0x2dc, 0x11001279),  # packet length loses four header bytes
                (1, 0xc0, 0xf9400988),   # wrong stream pointer field
                (2, 0x680, 0x91006298),  # wrong used credit field
                (3, 0xe4, 0x11002298),   # different HCI header length
                (4, 0x8, 0),            # change the init callback slot below
                (5, 0x20, 0x0b100411)): # different arithmetic in the atomic helper
            name = ISO_CREDIT_FUNCTIONS[index][0]
            address = self.profile['guards'][index]['va'] + offset
            with self.subTest(symbol=name):
                if index == 4:
                    word = struct.unpack('<I', self.elf.virtual_range(address, 4))[0] ^ (1 << 10)
                elf = self.mutated_elf(address, struct.pack('<I', word))
                self.assertIsNone(derive_iso_credits(elf, self.symbols))

    def test_lto_symbol_label_does_not_bind_the_profile_to_a_build(self):
        symbols = {}
        for name, location in self.symbols.items():
            stem, separator, suffix = name.rpartition('.llvm.')
            if separator and suffix.isascii() and suffix.isdecimal():
                name = stem + separator + '1' + suffix
            symbols[name] = location
        self.assertEqual(derive_iso_credits(self.elf, symbols), self.profile)

    def test_ambiguous_lto_clone_disables_hook(self):
        symbols = dict(self.symbols)
        name = ISO_CREDIT_FUNCTIONS[3][0] + '.1'
        self.assertNotIn(name, symbols)
        symbols[name] = self.symbols[ISO_CREDIT_FUNCTIONS[0][0]]
        self.assertIsNone(derive_iso_credits(self.elf, symbols))

    def test_retargeted_fragmenter_table_disables_hook(self):
        send = self.symbols[ISO_CREDIT_FUNCTIONS[0][0]][0]
        pc = send + 0x358
        page, add = struct.unpack('<II', self.elf.virtual_range(pc, 8))
        table = page_address(pc, page) + (add >> 10 & 4095)
        init = self.elf.virtual_range(table, 8)
        elf = self.mutated_elf(table + 16, init)
        self.assertIsNone(derive_iso_credits(elf, self.symbols))

    def test_cli_gate_rejects_same_build_id_with_changed_abi(self):
        elf = self.mutated_elf(self.profile['complete_hook_va'], bytes.fromhex('880940f9'))
        self.assertEqual(elf.build_id(), self.elf.build_id())
        with tempfile.TemporaryDirectory() as directory:
            donor = Path(directory) / 'libbluetooth_jni.so'
            published = Path(directory) / 'profile.json'
            donor.write_bytes(elf.data)
            command = [sys.executable, str(Path(__file__).with_name('derive_profile.py')),
                       '--require-iso-credits', '--output', str(published), str(donor)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn('unverified ISO credit reservation or settlement ABI', result.stderr)
            self.assertFalse(published.exists())

    def test_missing_or_wrong_size_symbols_disable_hook(self):
        symbols = dict(self.symbols)
        del symbols[ISO_CREDIT_FUNCTIONS[0][0]]
        self.assertIsNone(derive_iso_credits(self.elf, symbols))
        symbols = dict(self.symbols)
        name = ISO_CREDIT_FUNCTIONS[1][0]
        symbols[name] = (symbols[name][0], 4)
        self.assertIsNone(derive_iso_credits(self.elf, symbols))


class UnsupportedDonorTest(unittest.TestCase):
    def test_unrelated_real_donor_disables_iso(self):
        path = os.environ.get('ISO_UNSUPPORTED_LIBBLUETOOTH_JNI')
        if not path:
            self.skipTest('unsupported JNI donor is unavailable')
        elf = Elf(Path(path).read_bytes(), path)
        self.assertIsNone(derive_iso_credits(elf, elf.function_symbols()))


class IsoMachineTest(_StockFixture, unittest.TestCase):
    """Cross-checks the C++ reservation against the donor's own code.

    The reservation's own semantics live in test_hook_context.py; these cases
    exist to run it beside the real fragmenter and the real completion tail.
    """

    CONTEXT = 0x70000
    CTX_X = 0x000
    OBSERVER = 0x80000

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if Uc is None:
            raise unittest.SkipTest("Unicorn is unavailable")
        path = os.environ.get("ISO_CREDIT_RESERVE_OBJECT")
        if not path or not os.path.isfile(path):
            raise unittest.SkipTest("compiled reservation is unavailable")
        with open(path, "rb") as source:
            elf = Elf(source.read(), path)
        cls.handler = elf.section_bytes(elf.section(".text"))
        index = elf.sections.index(elf.section(".text"))
        cls.entry = None
        cls.observer_calls = []
        for section in elf.sections:
            if section["type"] == 4 and section["name"] == ".rela.text":
                data = elf.section_bytes(section)
                symbols = elf.sections[section["link"]]
                names = elf.sections[symbols["link"]]
                for off in range(0, section["size"], 24):
                    where, info, _ = struct.unpack_from("<QQq", data, off)
                    if (info & 0xffffffff) != 283:
                        continue
                    name, = struct.unpack_from("<I", elf.section_bytes(symbols),
                                               (info >> 32) * symbols["entsize"])
                    assert "NoteSend" in elf._string(names, name)
                    cls.observer_calls.append(where)
            if section["type"] != 2:
                continue
            strings = elf.sections[section["link"]]
            for offset in range(0, section["size"], section["entsize"]):
                name, _, _, shndx, value, _ = struct.unpack_from(
                    "<IBBHQQ", elf.section_bytes(section), offset)
                if name and shndx == index and "Reserve" in elf._string(strings, name):
                    cls.entry = value
        assert cls.entry is not None, "reservation symbol not found"

    def machine(self, mtu=155, credits=3, used=0, cap=0):
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        for page in (0x10000, 0x20000, 0x30000, 0x40000, 0x50000, 0x60000, 0x70000,
                     self.OBSERVER):
            uc.mem_map(page, 0x1000)
        uc.mem_write(0x10000, self.handler)
        uc.mem_write(self.OBSERVER, b"\xc0\x03\x5f\xd6")  # ret
        # Reporting the phase is out of scope here; send it to a stub.
        for where in self.observer_calls:
            site = 0x10000 + where
            uc.mem_write(site, struct.pack(
                "<I", 0x94000000 | (((self.OBSERVER - site) // 4) & 0x3ffffff)))
        for number in range(31):
            uc.reg_write(getattr(reg, "UC_ARM64_REG_X%d" % number), 0x12340000 + number)
        uc.reg_write(reg.UC_ARM64_REG_SP, 0x40f00)
        uc.mem_write(0x2002a, struct.pack("<H", mtu))
        uc.mem_write(0x20028, struct.pack("<H", credits))
        uc.mem_write(0x30010, struct.pack("<H", used))
        self.cap = cap
        self.set_context(uc, 24, 0x20000)
        self.set_context(uc, 26, 0x30000)
        self.set_context(uc, 28, 0x20028)
        return uc

    def set_context(self, uc, index, value):
        uc.mem_write(self.CONTEXT + self.CTX_X + 8 * index, struct.pack("<Q", value))

    @staticmethod
    def read16(uc, address):
        return struct.unpack("<H", uc.mem_read(address, 2))[0]

    def reserve(self, uc, sdu):
        self.set_context(uc, 19, sdu)
        uc.reg_write(reg.UC_ARM64_REG_X0, self.CONTEXT)
        uc.reg_write(reg.UC_ARM64_REG_X1, self.cap)
        uc.reg_write(reg.UC_ARM64_REG_SP, 0x40f00)
        uc.reg_write(reg.UC_ARM64_REG_LR, 0x60000)
        uc.emu_start(0x10000 + self.entry, 0x60000, count=4000)
        return "success" if uc.reg_read(reg.UC_ARM64_REG_X0) == 0 else "failure"

    @staticmethod
    def on_store_exclusive(uc, which, action):
        """Fires `action` on the `which`-th STLXRH the reservation executes."""
        seen = []
        def hook(machine, pc, size, _):
            word = struct.unpack("<I", machine.mem_read(pc, 4))[0]
            if (word & 0xFFE08000) != 0x48008000:
                return
            seen.append(pc)
            if len(seen) == which:
                action(machine)
                # Report a lost exclusive and skip the store itself.
                machine.reg_write(getattr(reg, "UC_ARM64_REG_W%d" % ((word >> 16) & 31)), 1)
                machine.reg_write(reg.UC_ARM64_REG_PC, pc + 4)
        uc.hook_add(UC_HOOK_CODE, hook)
        return seen

    def fragments(self, sdu, mtu):
        """Execute the actual donor fragmenter, capturing its callback packets."""
        uc = self.machine(mtu)
        guard = self.profile['guards'][3]
        address = guard['va']
        self.map_code(uc, address, len(bytes.fromhex(guard['expected'])))
        callbacks = self.profile['fragment_callbacks_va']
        uc.mem_map(callbacks & ~0xfff, 0x1000)
        uc.mem_write(callbacks, struct.pack("<Q", 0x50000))
        uc.mem_write(0x50000, struct.pack("<Q", 0x60000))
        uc.mem_write(0x60000, bytes.fromhex("c0035fd6"))  # callback RET
        # BT_HDR followed by HCI handle/length, SDU seq/length and payload.
        packet = (struct.pack("<HHHHHHHH", 0x2d01, sdu + 8, 0, 0,
                              7, sdu + 4, 0, sdu) + b"x" * sdu)
        uc.mem_write(0x30000, packet)
        uc.reg_write(reg.UC_ARM64_REG_X0, 0x30000)
        uc.reg_write(reg.UC_ARM64_REG_X1, mtu)
        uc.reg_write(reg.UC_ARM64_REG_X18, 0x40e00)
        uc.reg_write(reg.UC_ARM64_REG_TPIDR_EL0, 0x40000)
        uc.reg_write(reg.UC_ARM64_REG_X30, 0x10000)
        packets = []
        def callback(machine, pc, instruction_size, _):
            if pc == 0x60000:
                p = machine.reg_read(reg.UC_ARM64_REG_X0)
                length, offset = struct.unpack("<HH", machine.mem_read(p + 2, 4))
                data = bytes(machine.mem_read(p + 8 + offset, length))
                packets.append((len(data) - 4, (data[1] >> 4) & 3))
        uc.hook_add(UC_HOOK_CODE, callback)
        uc.emu_start(address, 0x10000, count=5000)
        self.assertEqual(uc.reg_read(reg.UC_ARM64_REG_PC), 0x10000)
        return packets

    def map_code(self, uc, address, size):
        page = address & ~0xfff
        span = ((address + size - 1) & ~0xfff) - page + 0x1000
        uc.mem_map(page, span)
        uc.mem_write(address, self.elf.virtual_range(address, size))
        return page, span

    def complete(self, uc, count):
        # Execute the actual NOCP tail and its outlined atomic helper.
        completion = self.symbols[ISO_CREDIT_FUNCTIONS[1][0]]
        helper = self.symbols[ISO_CREDIT_FUNCTIONS[5][0]]
        mapped = [self.map_code(uc, *symbol) for symbol in (completion, helper)]
        atomic_flag = self.profile['atomic_flag_va'] & ~0xfff
        uc.mem_map(atomic_flag, 0x1000)  # choose the non-LSE atomic helper path
        uc.mem_write(0x50018, struct.pack("<Q", 0x30000))
        uc.reg_write(reg.UC_ARM64_REG_X12, 0x50000)
        uc.reg_write(reg.UC_ARM64_REG_X20, 0x20000)
        uc.reg_write(reg.UC_ARM64_REG_W2, count)
        uc.emu_start(self.profile['complete_hook_va'], self.profile['complete_return_va'], count=500)
        for mapping in mapped:
            uc.mem_unmap(*mapping)
        uc.mem_unmap(atomic_flag, 0x1000)

    def test_real_fragmenter_matches_reserved_credits(self):
        for sdu in (0, 80, 120, 150, 151, 152, 154, 155):
            with self.subTest(sdu=sdu):
                packets = self.fragments(sdu, 155)
                uc = self.machine()
                self.assertEqual(self.reserve(uc, sdu), "success")
                self.assertEqual(self.read16(uc, 0x30010), len(packets))
                self.assertEqual(self.read16(uc, 0x20028), 3 - len(packets))
                if sdu == 155:
                    self.assertEqual(packets, [(155, 0), (4, 3)])

    def test_widened_arithmetic_and_small_mtu(self):
        for mtu, sdu, need in ((1, 1, 5), (2, 2, 3), (4, 4, 2), (65535, 65535, 2)):
            uc = self.machine(mtu, need)
            self.assertEqual(self.reserve(uc, sdu), "success")
            self.assertEqual(self.read16(uc, 0x20028), 0)
            self.assertEqual(self.read16(uc, 0x30010), need)

    def test_completions_balance_and_second_frame_cannot_overrun(self):
        uc = self.machine()
        self.assertEqual(self.reserve(uc, 155), "success")
        self.assertEqual(self.reserve(uc, 155), "failure")
        self.complete(uc, 1)
        self.assertEqual((self.read16(uc, 0x20028), self.read16(uc, 0x30010)), (2, 1))
        self.assertEqual(self.reserve(uc, 155), "success")
        self.complete(uc, 3)
        self.assertEqual((self.read16(uc, 0x20028), self.read16(uc, 0x30010)), (3, 0))

    def test_shared_credit_pool_across_handles(self):
        uc = self.machine()
        self.assertEqual(self.reserve(uc, 155), "success")
        self.set_context(uc, 26, 0x30100)
        self.assertEqual(self.reserve(uc, 155), "failure")
        self.assertEqual(self.reserve(uc, 120), "success")
        self.assertEqual(self.read16(uc, 0x20028), 0)
        self.assertEqual(self.read16(uc, 0x30010), 2)
        self.assertEqual(self.read16(uc, 0x30110), 1)

    def test_reservation_retry_rechecks_credits_after_competing_sender(self):
        # Force a lost exclusive store, just as another handle reserving from
        # the shared pool would. The retry must reload, never subtract stale 3.
        for remaining, outcome in ((1, "failure"), (2, "success")):
            uc = self.machine()
            seen = self.on_store_exclusive(
                uc, 1, lambda m: m.mem_write(0x20028, struct.pack("<H", remaining)))
            self.assertEqual(self.reserve(uc, 155), outcome)
            self.assertTrue(seen)
            self.assertEqual(self.read16(uc, 0x20028),
                             remaining - (2 if outcome == "success" else 0))
            self.assertEqual(self.read16(uc, 0x30010),
                             2 if outcome == "success" else 0)

    def test_used_increment_retry_preserves_concurrent_completion(self):
        uc = self.machine(credits=2, used=1)
        def completion(machine):
            machine.mem_write(0x30010, struct.pack("<H", 0))
            machine.mem_write(0x20028, struct.pack("<H", 1))
        seen = self.on_store_exclusive(uc, 2, completion)
        self.assertEqual(self.reserve(uc, 155), "success")
        self.assertTrue(len(seen) >= 2)
        self.assertEqual(self.read16(uc, 0x20028), 1)
        self.assertEqual(self.read16(uc, 0x30010), 2)
