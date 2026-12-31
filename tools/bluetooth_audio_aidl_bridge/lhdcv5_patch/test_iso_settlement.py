#!/usr/bin/env python3
"""Execute compiled NDK C++ settlement and ABI adapters in Unicorn."""
import importlib
import os
import struct
import unittest
from derive_profile import Elf
from test_iso_credits import _StockFixture

try:
    unicorn = importlib.import_module('unicorn')
    Uc = unicorn.Uc
    reg = importlib.import_module('unicorn.arm64_const')
except ImportError:
    Uc = None
    reg = None


class SettlementMachineTest(_StockFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if Uc is None:
            raise unittest.SkipTest('Unicorn unavailable')
        cls.objects = []
        for key in ('ISO_SETTLEMENT_STUB_OBJECT', 'ISO_SETTLEMENT_HELPER_OBJECT'):
            path = os.environ.get(key)
            if not path:
                raise unittest.SkipTest(key + ' unavailable')
            with open(path, 'rb') as file:
                elf = Elf(file.read(), path)
            text = elf.section('.text')
            assert text is not None, 'fixture has no text section'
            text_index = elf.sections.index(text)
            labels = {}
            calls = []
            for section in elf.sections:
                if section['type'] == 4 and section['name'] == '.rela.text':
                    data = elf.section_bytes(section)
                    symbols = elf.sections[section['link']]
                    names = elf.sections[symbols['link']]
                    for at in range(0, section['size'], 24):
                        where, info, _ = struct.unpack_from('<QQq', data, at)
                        name, = struct.unpack_from('<I', elf.section_bytes(symbols),
                                                   (info >> 32) * symbols['entsize'])
                        symbol = elf._string(names, name)
                        # Reporting a completion is out of scope here; anything
                        # else would run as garbage and must fail loudly. The
                        # report is the last statement, so the compiler may
                        # reach it with a tail branch rather than a call.
                        kind = info & 0xffffffff
                        if kind not in (282, 283) or 'NoteCompletion' not in symbol:
                            raise AssertionError('unexpected fixup ' + symbol)
                        calls.append((where, kind))
                if section['type'] != 2:
                    continue
                strings = elf.sections[section['link']]
                for offset in range(0, section['size'], section['entsize']):
                    name, _, _, shndx, value, _ = struct.unpack_from('<IBBHQQ', elf.section_bytes(section), offset)
                    if name and shndx == text_index:
                        labels[elf._string(strings, name)] = value
            cls.objects.append((elf.section_bytes(text), labels, calls))

    def machine(self, used, available):
        assert Uc is not None and reg is not None
        uc = Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
        for base in (0x10000, 0x20000, 0x30000, 0x40000, 0x50000, 0x60000):
            uc.mem_map(base, 0x1000)
        uc.mem_map(0x70000, 0x1000)
        uc.mem_write(0x70000, b'\xc0\x03\x5f\xd6')  # ret
        for base, (code, _, calls) in zip((0x10000, 0x60000), self.objects):
            uc.mem_write(base, code)
            for where, kind in calls:
                site = base + where
                # Keep the branch kind: a tail branch must return to this
                # function's caller, a call must come back here.
                opcode = 0x94000000 if kind == 283 else 0x14000000
                uc.mem_write(site, struct.pack(
                    '<I', opcode | (((0x70000 - site) // 4) & 0x3ffffff)))
        uc.mem_write(0x30010, struct.pack('<H', used))
        uc.mem_write(0x20028, struct.pack('<H', available))
        for i in range(31):
            uc.reg_write(getattr(reg, 'UC_ARM64_REG_X%d' % i), 0x12340000+i)
        uc.reg_write(reg.UC_ARM64_REG_SP, 0x40f00)
        uc.reg_write(reg.UC_ARM64_REG_X12, 0x50000)
        uc.mem_write(0x50018, struct.pack('<Q', 0x30000))
        uc.reg_write(reg.UC_ARM64_REG_X20, 0x20000)
        uc.reg_write(reg.UC_ARM64_REG_X19, 0x20000)
        uc.reg_write(reg.UC_ARM64_REG_X24, 0x30010)
        return uc

    def run_adapter(self, uc, kind, reported=0):
        assert reg is not None
        stub_labels, helper_labels = self.objects[0][1], self.objects[1][1]
        prefix = 'iso_' + kind
        literal = 0x10000 + stub_labels[prefix + '_helper']
        target = 0x60000 + helper_labels[prefix + '_credits']
        uc.mem_write(literal, struct.pack('<Q', target))
        # Each donor callback performs a fresh lookup; caller-saved x12 is
        # not carried from the previous callback or helper invocation.
        uc.reg_write(reg.UC_ARM64_REG_X12, 0x50000)
        uc.reg_write(reg.UC_ARM64_REG_W2, reported)
        end = 0x10000 + stub_labels[prefix + '_return']
        uc.emu_start(0x10000 + stub_labels[prefix + '_stub'], end, count=2000)
        self.assertEqual(uc.reg_read(reg.UC_ARM64_REG_PC), end)

    @staticmethod
    def values(uc):
        return tuple(struct.unpack('<H', uc.mem_read(p, 2))[0] for p in (0x30010, 0x20028))

    def test_normal_partial_and_excess_completion(self):
        for used, reported, expected in ((3, 1, (2, 4)), (2, 2, (0, 5)),
                                         (2, 5, (0, 5)), (0, 3, (0, 3)),
                                         (3, 0, (3, 3))):
            uc = self.machine(used, 3)
            self.run_adapter(uc, 'complete', reported)
            self.assertEqual(self.values(uc), expected)

    def test_disconnect_then_late_completions(self):
        uc = self.machine(3, 3)
        self.run_adapter(uc, 'disconnect')
        for _ in range(3):
            self.run_adapter(uc, 'complete', 1)
        self.run_adapter(uc, 'disconnect')
        self.assertEqual(self.values(uc), (0, 6))

    def test_completion_then_disconnect(self):
        uc = self.machine(3, 3)
        self.run_adapter(uc, 'complete', 1)
        self.run_adapter(uc, 'disconnect')
        self.run_adapter(uc, 'complete', 2)
        self.assertEqual(self.values(uc), (0, 6))

    def test_adapter_preserves_callee_registers_stack_and_lr(self):
        assert reg is not None
        for kind in ('complete', 'disconnect'):
            uc = self.machine(3, 3)
            registers = [getattr(reg, 'UC_ARM64_REG_X%d' % i) for i in range(19, 31)]
            registers += [reg.UC_ARM64_REG_SP, reg.UC_ARM64_REG_X18]
            before = [uc.reg_read(r) for r in registers]
            self.run_adapter(uc, kind, 1)
            self.assertEqual([uc.reg_read(r) for r in registers], before)

    def test_completion_retries_after_disconnect_claim(self):
        assert reg is not None
        uc = self.machine(3, 3)
        injected = []
        def interrupt(machine, pc, size, _):
            word = struct.unpack('<I', machine.mem_read(pc, 4))[0]
            if word == 0x485ffc0b and not injected:  # completion CAS load
                machine.mem_write(0x30010, struct.pack('<H', 0))
                machine.mem_write(0x20028, struct.pack('<H', 6))
                injected.append(True)
        uc.hook_add(unicorn.UC_HOOK_CODE, interrupt)
        self.run_adapter(uc, 'complete', 2)
        self.assertTrue(injected)
        self.assertEqual(self.values(uc), (0, 6))

    def test_completion_retries_with_reduced_used(self):
        uc = self.machine(3, 3)
        injected = []
        def interrupt(machine, pc, size, _):
            word = struct.unpack('<I', machine.mem_read(pc, 4))[0]
            if word == 0x485ffc0b and not injected:
                machine.mem_write(0x30010, struct.pack('<H', 1))
                machine.mem_write(0x20028, struct.pack('<H', 5))
                injected.append(True)
        uc.hook_add(unicorn.UC_HOOK_CODE, interrupt)
        self.run_adapter(uc, 'complete', 3)
        self.assertTrue(injected)
        self.assertEqual(self.values(uc), (0, 6))

    def test_global_add_preserves_competing_stream(self):
        uc = self.machine(2, 2)
        injected = []
        def interrupt(machine, pc, size, _):
            word = struct.unpack('<I', machine.mem_read(pc, 4))[0]
            if word == 0x485ffc29 and not injected:
                machine.mem_write(0x20028, struct.pack('<H', 4))
                injected.append(True)
        uc.hook_add(unicorn.UC_HOOK_CODE, interrupt)
        self.run_adapter(uc, 'complete', 2)
        self.assertTrue(injected)
        self.assertEqual(self.values(uc), (0, 6))

    def test_two_stream_disconnect_trace_late_completion_order(self):
        # Observed: handle8 disconnect, three late NOCPs; handle6 keeps
        # transmitting, then disconnect, two late NOCPs. Start with 3+2
        # outstanding packets against a six-packet global budget.
        uc = self.machine(3, 1)
        uc.mem_write(0x30110, struct.pack('<H', 2))
        self.run_adapter(uc, 'disconnect')
        for _ in range(3):
            self.run_adapter(uc, 'complete', 1)
        uc.mem_write(0x50018, struct.pack('<Q', 0x30100))
        self.run_adapter(uc, 'complete', 1)
        # Other stream reserves one fresh packet before its disconnect.
        uc.mem_write(0x30110, struct.pack('<H', 2))
        uc.mem_write(0x20028, struct.pack('<H', 4))
        assert reg is not None
        uc.reg_write(reg.UC_ARM64_REG_X24, 0x30110)
        self.run_adapter(uc, 'disconnect')
        for _ in range(2):
            self.run_adapter(uc, 'complete', 1)
        self.assertEqual(self.values(uc), (0, 6))
        self.assertEqual(struct.unpack('<H', uc.mem_read(0x30110, 2))[0], 0)

    def test_same_handle_reuse_is_not_event_generation_detection(self):
        # HCI does not identify the connection generation. Once new packets
        # are outstanding an old report cannot be distinguished by this helper.
        uc = self.machine(3, 3)
        self.run_adapter(uc, 'disconnect')
        uc.mem_write(0x30010, struct.pack('<H', 1))
        uc.mem_write(0x20028, struct.pack('<H', 5))
        self.run_adapter(uc, 'complete', 1)
        self.assertEqual(self.values(uc), (0, 6))

    def test_donor_sites_and_continuations(self):
        assert self.profile is not None
        self.assertEqual(self.elf.virtual_range(self.profile['complete_hook_va'], 4), bytes.fromhex('880d40f9'))
        self.assertEqual(self.elf.virtual_range(self.profile['complete_return_va'], 4), bytes.fromhex('f44f41a9'))
        self.assertEqual(self.elf.virtual_range(self.profile['disconnect_hook_va'], 4), bytes.fromhex('00ffdf48'))
        self.assertEqual(self.elf.virtual_range(self.profile['disconnect_return_va'], 4), bytes.fromhex('e8fedf48'))


if __name__ == '__main__':
    unittest.main()
