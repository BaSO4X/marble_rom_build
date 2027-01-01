#!/usr/bin/env python3
"""Offline successful-OPEN hold cancellation tests; never accesses a device."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from derive_profile import Elf, as_header, as_shell, derive, derive_le_gatt_hold
from le_gatt_profile import (CALLBACK, CANCEL, CLEAN_QUEUE, GATT_HOLD_FUNCTIONS,
                             MARK, REMOVE, branch_target)


class HoldPolicyTest(unittest.TestCase):
    def test_compiled_cpp_policy_and_release(self):
        compiler = shutil.which("c++")
        if not compiler:
            self.skipTest("host C++ compiler unavailable")
        source = r'''
#include "le_gatt_hold.h"
#include <cassert>
#include <set>
using namespace le_gatt;
std::set<uint8_t> holds, background;
int marked, removed;
const Address peer{{1,2,3,4,5,6}};
bool Mark(uint8_t id, const Address& address, bool add) {
  assert(&address == &peer && !add);
  ++marked;
  return background.erase(id) != 0;
}
bool RemoveBg(uint8_t id, const Address& address) {
  assert(&address == &peer && id == 53);
  ++removed;
  return true;
}
int main() {
  holds = {53,127}; background = {53,127};
  CancelConnectedBackground(53, peer, false, Mark, RemoveBg);
  assert(marked == 1 && removed == 1);
  assert(background == std::set<uint8_t>({127}));
  assert(holds == std::set<uint8_t>({53,127}));
  holds.erase(127); // temporary vendor client exits: audio still owns link
  assert(!holds.empty() && holds.count(53));
  CancelConnectedBackground(53, peer, false, Mark, RemoveBg);
  assert(marked == 2 && removed == 1); // repeat: no additional lower removal
  holds.erase(53); // unchanged real disconnect releases the live hold
  assert(holds.empty());
  CancelConnectedBackground(53, peer, true, Mark, RemoveBg);
  CancelConnectedBackground(0, peer, false, Mark, RemoveBg);
  CancelConnectedBackground(53, peer, false, nullptr, RemoveBg);
  CancelConnectedBackground(53, peer, false, Mark, nullptr);
  assert(marked == 2 && removed == 1);
}
'''
        with tempfile.TemporaryDirectory() as temp:
            cpp = Path(temp) / "hold.cc"
            output = Path(temp) / "hold"
            cpp.write_text(source, encoding="utf-8")
            subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I" + str(Path(__file__).resolve().parent), str(cpp),
                            "-o", str(output)], check=True)
            subprocess.run([str(output)], check=True)


class HoldProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.environ.get("STOCK_LIBBLUETOOTH_JNI")
        if not cls.path or not os.path.isfile(cls.path):
            raise unittest.SkipTest("stock fixture unavailable")
        cls.blob = Path(cls.path).read_bytes()
        cls.elf = Elf(cls.blob, cls.path)
        cls.symbols = cls.elf.function_symbols()

    def test_exact_success_site_and_abi(self):
        profile = derive_le_gatt_hold(self.elf, self.symbols)
        self.assertIsNotNone(profile)
        site = profile['site']
        self.assertEqual(profile['mark'], self.symbols[MARK][0])
        self.assertEqual(profile['remove'], self.symbols[REMOVE][0])
        self.assertEqual(profile['original'] >> 26, 37)  # BL
        self.assertEqual(branch_target(site, profile['original']), self.symbols[CANCEL][0])
        clean, = struct.unpack('<I', self.elf.virtual_range(site - 16, 4))
        self.assertEqual(clean >> 26, 37)
        self.assertEqual(branch_target(site - 16, clean), self.symbols[CLEAN_QUEUE][0])
        # The caller supplies client in w0, peer ref in x1 and false in w2.
        self.assertEqual(struct.unpack('<3I', self.elf.virtual_range(site - 12, 12)),
                         (0x39402660, 0xd10283a1, 0x2a1f03e2))
        for guard in profile['guards']:
            size = len(guard['expected']) // 2
            self.assertEqual(guard['expected'], self.elf.virtual_range(guard['va'], size).hex())
        self.assertEqual(len(profile['guards']), len(GATT_HOLD_FUNCTIONS))
        generated = derive(self.path)
        self.assertIn('kLeGattHoldSupported = true', as_header(generated))
        self.assertIn(f'le_gatt_hold_site={site:#x}', as_shell(generated))

    def test_runtime_guard_permissions_match_donor_load_segments(self):
        # Section names are unavailable to the runtime guard; check PT_LOAD flags.
        phoff, = struct.unpack_from('<Q', self.blob, 32)
        stride, count = struct.unpack_from('<HH', self.blob, 54)
        segments = [struct.unpack_from('<IIQQQQQQ', self.blob, phoff + i * stride)
                    for i in range(count)]

        def permissions(guard):
            start = guard['va']
            end = start + len(guard['expected']) // 2
            return [p[1] for p in segments if p[0] == 1 and p[3] <= start and end <= p[3] + p[6]]

        generated = derive(self.path)
        hold = generated['le_gatt_hold']
        for guard in hold['guards']:
            self.assertEqual(permissions(guard), [5])  # PF_R | PF_X
        table = hold['switch_table']
        self.assertEqual(permissions(table), [4])  # PF_R
        self.assertEqual(table['expected'], self.elf.virtual_range(table['va'], 52).hex())
        header = as_header(generated)
        self.assertIn(f"kLeGattSwitchVa = {table['va']:#x};", header)
        values = header.split('kLeGattSwitchBytes[] = {', 1)[1].split('};', 1)[0]
        self.assertEqual(bytes(int(token, 16) for token in values.split(',') if token.strip()),
                         bytes.fromhex(table['expected']))

    def test_log_line_changes_generate_the_current_exact_guard(self):
        text = self.elf.section('.text')
        start = self.symbols[CALLBACK][0]
        file_offset = text['offset'] + start - text['addr']
        blob = bytearray(self.blob)
        blob[file_offset + 0x68] ^= 0x20  # Change the immediate of MOV Wn, #line.
        profile = derive_le_gatt_hold(Elf(bytes(blob), 'log source line'), self.symbols)
        old_profile = derive_le_gatt_hold(self.elf, self.symbols)
        self.assertEqual(profile['site'], old_profile['site'])
        self.assertNotEqual(profile['guards'][0]['expected'], old_profile['guards'][0]['expected'])
        end = file_offset + self.symbols[CALLBACK][1]
        self.assertEqual(profile['guards'][0]['expected'], blob[file_offset:end].hex())

    def test_required_profile_rejects_changed_switch_table_without_output(self):
        table = derive_le_gatt_hold(self.elf, self.symbols)['switch_table']
        section = self.elf.section('.rodata')
        offset = section['offset'] + table['va'] - section['addr']
        blob = bytearray(self.blob)
        blob[offset + 4] ^= 1
        self.assertIsNone(derive_le_gatt_hold(Elf(bytes(blob), 'modified switch'), self.symbols))
        with tempfile.TemporaryDirectory() as temp:
            library, output = Path(temp) / 'modified.so', Path(temp) / 'profile.json'
            library.write_bytes(blob)
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('derive_profile.py')),
                                     '--require-le-gatt-hold', '--output', str(output), str(library)],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('unverified GATT hold ABI', result.stderr)
            self.assertFalse(output.exists())

    def test_every_donor_mutation_refuses_install(self):
        text = self.elf.section(".text")
        for name, _, _ in GATT_HOLD_FUNCTIONS:
            with self.subTest(name=name):
                blob = bytearray(self.blob)
                address = self.symbols[name][0]
                blob[text["offset"] + address - text["addr"] + 24] ^= 1
                self.assertIsNone(derive_le_gatt_hold(Elf(bytes(blob), "mutated"), self.symbols))

    def test_disconnect_lines_can_move_but_role_function_cannot_change(self):
        from donor_abi import page_address
        text = self.elf.section('.text')
        blob = bytearray(self.blob)
        disconnect = self.symbols['_Z15GATT_Disconnectt'][0]
        for delta in (0x38, 0x110):
            blob[text['offset'] + disconnect - text['addr'] + delta] ^= 0x20
        self.assertIsNotNone(derive_le_gatt_hold(Elf(bytes(blob), 'lines'), self.symbols))
        pc = self.symbols[CALLBACK][0] + 0x2368
        page, _, _, load = struct.unpack('<4I', self.elf.virtual_range(pc, 16))
        slot = page_address(pc, page) + ((load >> 10) & 4095) * 8
        data = self.elf.section('.data')
        struct.pack_into('<Q', blob, data['offset'] + slot - data['addr'], disconnect)
        self.assertIsNone(derive_le_gatt_hold(Elf(bytes(blob), 'wrong role'), self.symbols))

    def test_missing_symbol_refuses_install(self):
        symbols = dict(self.symbols)
        del symbols[GATT_HOLD_FUNCTIONS[1][0]]
        self.assertIsNone(derive_le_gatt_hold(self.elf, symbols))


class HoldVeneerTest(unittest.TestCase):
    def test_bl_veneer_preserves_arguments_return_and_callee_registers(self):
        try:
            from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
            from unicorn import arm64_const as reg
        except ImportError:
            self.skipTest("Unicorn unavailable")
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        for page in (0x10000, 0x20000, 0x30000):
            uc.mem_map(page, 0x1000)
        uc.mem_write(0x10000, struct.pack("<I", 0x94004000)) # bl 0x20000
        uc.mem_write(0x20000, struct.pack("<IIQ", 0x58000050, 0xd61f0200, 0x30000))
        uc.mem_write(0x30000, struct.pack("<I", 0xd65f03c0)) # helper ret
        uc.reg_write(reg.UC_ARM64_REG_X0, 53)
        uc.reg_write(reg.UC_ARM64_REG_X1, 0x1234)
        uc.reg_write(reg.UC_ARM64_REG_X2, 0)
        uc.reg_write(reg.UC_ARM64_REG_SP, 0x30f00)
        for number in range(19, 30):
            uc.reg_write(getattr(reg, "UC_ARM64_REG_X%d" % number), 1000 + number)
        observed = []
        def enter(machine, address, _size, _data):
            if address == 0x30000:
                observed.append(tuple(machine.reg_read(r) for r in (
                    reg.UC_ARM64_REG_X0, reg.UC_ARM64_REG_X1, reg.UC_ARM64_REG_X2,
                    reg.UC_ARM64_REG_X30, reg.UC_ARM64_REG_SP)))
        uc.hook_add(UC_HOOK_CODE, enter)
        uc.emu_start(0x10000, 0x10004, count=10)
        self.assertEqual(observed, [(53, 0x1234, 0, 0x10004, 0x30f00)])
        self.assertEqual(uc.reg_read(reg.UC_ARM64_REG_PC), 0x10004)
        for number in range(19, 30):
            self.assertEqual(uc.reg_read(getattr(reg, "UC_ARM64_REG_X%d" % number)), 1000 + number)


if __name__ == "__main__":
    unittest.main()
