#!/usr/bin/env python3
"""Execute the send-timer shift handlers in Unicorn.

Set LE_PHASE_SHIFT_OBJECT to the NDK-compiled object. The handlers keep their
state in .bss and follow a system property, so the fixture lays that section
out, applies the object's relocations, and answers the property and the one
libc call the handlers make. Without that the globals would read whatever
happened to be at address zero and the cases would pass or fail for the
wrong reason.
"""
import importlib
import os
import struct
import unittest

from derive_profile import Elf

try:
    unicorn = importlib.import_module('unicorn')
    Uc = unicorn.Uc
    reg = importlib.import_module('unicorn.arm64_const')
except Exception:  # pragma: no cover - exercised only without Unicorn
    unicorn = None
    Uc = None
    reg = None

SHT_NOBITS = 8
R_AARCH64_ADR_PREL_PG_HI21 = 275
R_AARCH64_ADD_ABS_LO12_NC = 277
R_AARCH64_JUMP26 = 282
R_AARCH64_CALL26 = 283
R_AARCH64_LDST8_ABS_LO12_NC = 278
R_AARCH64_LDST16_ABS_LO12_NC = 284
R_AARCH64_LDST32_ABS_LO12_NC = 285
R_AARCH64_LDST64_ABS_LO12_NC = 286

CTX_X = 0x000
CTX_SIZE = 0x300

CODE = 0x10000
CONTEXT = 0x20000
OBJECT = 0x30000      # the source; its timer sits at +0x18
STACK_TOP = 0x40f00
RETURN = 0x50000
EXTERNAL = 0x60000    # everything outside this object, one stub each
DATA = 0x70000        # .bss and the log strings, laid out by the fixture
RET = b'\xc0\x03\x5f\xd6'

TIMER_OFFSET = 0x18
PERIOD_OFFSET = 0x38
EXPECTED_OFFSET = 0x40
TIMER = OBJECT + TIMER_OFFSET
PERIOD_US = 10000
POLL_TICKS = 100      # the handler looks at the property this often
SET_SHIFT = '_ZN14le_phase_shift17SetRequestedShiftEj'
TAKE_SHARE = "_ZN8le_phase18TakeWorstLateShareEPjS0_"
SET_AUTOMATIC = '_ZN14le_phase_shift12SetAutomaticEb'
SHIFT_PROP = 'bluetooth.marble.le_phase_shift_us'
AUTO_PROP = 'bluetooth.marble.le_phase_auto'
SEARCH_STEP_US = 500
GOOD_ENOUGH_PER_MILLE = 150
BAD_ENOUGH_PER_MILLE = 350
ACT_TICKS = 1500


class PhaseShiftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if Uc is None:
            raise unittest.SkipTest('Unicorn unavailable')
        path = os.environ.get('LE_PHASE_SHIFT_OBJECT')
        if not path:
            raise unittest.SkipTest('LE_PHASE_SHIFT_OBJECT is not available')
        with open(path, 'rb') as handle:
            elf = Elf(handle.read(), path)
        text = elf.section('.text')
        cls.code = bytearray(elf.section_bytes(text))
        text_index = next(i for i, s in enumerate(elf.sections) if s is text)

        # Everything the handlers reach for besides their own code: the state
        # in .bss and the log format strings. One page holds all of it.
        cls.placed = {}
        cls.data = bytearray(0x1000)
        cursor = 0
        for index, section in enumerate(elf.sections):
            name = section['name']
            if name != '.bss' and not name.startswith('.rodata'):
                continue
            cls.placed[index] = cursor
            if section['type'] != SHT_NOBITS:  # .bss keeps the zeroes it got
                cls.data[cursor:cursor + section['size']] = elf.section_bytes(section)
            cursor = (cursor + section['size'] + 15) & ~15

        symbols = next(s for s in elf.sections if s['type'] == 2)
        strings = elf.sections[symbols['link']]
        entries = []
        cls.labels = {}
        raw = elf.section_bytes(symbols)
        for at in range(0, symbols['size'], symbols['entsize']):
            name, _, _, shndx, value, _ = struct.unpack_from('<IBBHQQ', raw, at)
            text_name = elf._string(strings, name) if name else ''
            entries.append((shndx, value, text_name))
            if text_name and shndx == text_index:
                cls.labels[text_name] = value

        # One stub address per imported symbol, so the fixture can answer the
        # calls that have to mean something here. Calls the object makes to
        # itself are left alone.
        cls.stubs = {}
        cls.fixups = []
        for section in elf.sections:
            if section['type'] != 4 or section['name'] != '.rela.text':
                continue
            data = elf.section_bytes(section)
            for at in range(0, section['size'], 24):
                where, info, addend = struct.unpack_from('<QQq', data, at)
                shndx, value, name = entries[info >> 32]
                kind = info & 0xffffffff
                if kind in (R_AARCH64_CALL26, R_AARCH64_JUMP26) \
                        and shndx != text_index:
                    cls.stubs.setdefault(name, EXTERNAL + 0x10 * len(cls.stubs))
                cls.fixups.append((where, kind, shndx, value, addend, name))
        cls.text_index = text_index

    def place(self, uc):
        """Point the object's references at the memory this fixture mapped."""
        code = bytearray(self.code)
        for where, kind, shndx, value, addend, name in self.fixups:
            site = CODE + where
            word, = struct.unpack_from('<I', code, where)
            if kind in (R_AARCH64_CALL26, R_AARCH64_JUMP26):
                opcode = 0x94000000 if kind == R_AARCH64_CALL26 else 0x14000000
                to = CODE + value + addend if shndx == self.text_index \
                    else self.stubs[name]
                word = opcode | (((to - site) // 4) & 0x3ffffff)
            else:
                self.assertIn(shndx, self.placed, 'unplaced section %d' % shndx)
                target = DATA + self.placed[shndx] + value + addend
                if kind == R_AARCH64_ADR_PREL_PG_HI21:
                    pages = ((target & ~0xfff) - (site & ~0xfff)) >> 12
                    word &= ~((3 << 29) | (0x7ffff << 5))
                    word |= (pages & 3) << 29
                    word |= ((pages >> 2) & 0x7ffff) << 5
                else:
                    scale = {R_AARCH64_ADD_ABS_LO12_NC: 1,
                             R_AARCH64_LDST8_ABS_LO12_NC: 1,
                             R_AARCH64_LDST16_ABS_LO12_NC: 2,
                             R_AARCH64_LDST32_ABS_LO12_NC: 4,
                             R_AARCH64_LDST64_ABS_LO12_NC: 8}.get(kind)
                    self.assertIsNotNone(scale, 'unhandled fixup kind %d' % kind)
                    word &= ~(0xfff << 10)
                    word |= ((target & 0xfff) // scale) << 10
            struct.pack_into('<I', code, where, word)
        uc.mem_write(CODE, bytes(code))

    def answer_calls(self, uc):
        """Stand in for the property and the libc calls the handlers make."""
        for name, address in self.stubs.items():
            uc.mem_write(address, RET)
            if name == '__system_property_get':
                uc.hook_add(unicorn.UC_HOOK_CODE, self.property_get,
                            begin=address, end=address)
            elif name == 'strtoul':
                uc.hook_add(unicorn.UC_HOOK_CODE, self.strtoul,
                            begin=address, end=address)
            elif name == TAKE_SHARE:
                uc.hook_add(unicorn.UC_HOOK_CODE, self.take_share,
                            begin=address, end=address)

    def cstring(self, uc, at):
        out = bytearray()
        while True:
            char = bytes(uc.mem_read(at + len(out), 1))
            if char == b'\0':
                return out.decode()
            out += char

    def property_get(self, uc, address, size, data):
        name = self.cstring(uc, uc.reg_read(reg.UC_ARM64_REG_X0))
        value = self.props.get(name, '').encode() + b'\0'
        uc.mem_write(uc.reg_read(reg.UC_ARM64_REG_X1), value)
        uc.reg_write(reg.UC_ARM64_REG_X0, len(value) - 1)
        uc.reg_write(reg.UC_ARM64_REG_PC, uc.reg_read(reg.UC_ARM64_REG_LR))

    def take_share(self, uc, address, size, data):
        """Hand the search one window's measurement, when the test queued one."""
        if self.shares:
            share = self.shares.pop(0)
            late, far = share if isinstance(share, tuple) else (share, 0)
            uc.mem_write(uc.reg_read(reg.UC_ARM64_REG_X0), struct.pack("<I", late))
            uc.mem_write(uc.reg_read(reg.UC_ARM64_REG_X1), struct.pack("<I", far))
            uc.reg_write(reg.UC_ARM64_REG_X0, 1)
        else:
            uc.reg_write(reg.UC_ARM64_REG_X0, 0)
        uc.reg_write(reg.UC_ARM64_REG_PC, uc.reg_read(reg.UC_ARM64_REG_LR))

    def strtoul(self, uc, address, size, data):
        start = uc.reg_read(reg.UC_ARM64_REG_X0)
        end = start
        digits = ''
        while True:
            char = bytes(uc.mem_read(end, 1))
            if not char[0:1].isdigit():
                break
            digits += char.decode()
            end += 1
        if uc.reg_read(reg.UC_ARM64_REG_X1):
            uc.mem_write(uc.reg_read(reg.UC_ARM64_REG_X1), struct.pack('<Q', end))
        uc.reg_write(reg.UC_ARM64_REG_X0, int(digits) if digits else 0)
        uc.reg_write(reg.UC_ARM64_REG_PC, uc.reg_read(reg.UC_ARM64_REG_LR))

    def machine(self, expected=1_000_000, props=None, shares=None):
        self.props = dict(props or {})
        self.shares = list(shares or [])
        uc = Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
        for base in (CODE, CONTEXT, OBJECT, 0x40000, RETURN, EXTERNAL, DATA):
            uc.mem_map(base, 0x1000)
        uc.mem_write(DATA, bytes(self.data))
        self.place(uc)
        self.answer_calls(uc)
        uc.mem_write(RETURN, RET)
        uc.mem_write(CONTEXT, b'\x00' * CTX_SIZE)
        uc.mem_write(TIMER + PERIOD_OFFSET, struct.pack('<Q', PERIOD_US))
        uc.mem_write(TIMER + EXPECTED_OFFSET, struct.pack('<Q', expected))
        self.clock = expected
        return uc

    def set_x(self, uc, index, value):
        uc.mem_write(CONTEXT + CTX_X + 8 * index, struct.pack('<Q', value))

    def get_x(self, uc, index):
        return struct.unpack('<Q', bytes(uc.mem_read(CONTEXT + CTX_X + 8 * index, 8)))[0]

    def run_at(self, uc, symbol, x0):
        self.assertIn(symbol, self.labels, 'fixture is missing ' + symbol)
        uc.reg_write(reg.UC_ARM64_REG_X0, x0)
        uc.reg_write(reg.UC_ARM64_REG_SP, STACK_TOP)
        uc.reg_write(reg.UC_ARM64_REG_LR, RETURN)
        uc.emu_start(CODE + self.labels[symbol], RETURN, count=4000)
        return uc.reg_read(reg.UC_ARM64_REG_X0)

    def request(self, uc, microseconds):
        self.run_at(uc, SET_SHIFT, microseconds)

    def automatic(self, uc):
        """What the installer does when the property is already on."""
        self.run_at(uc, SET_AUTOMATIC, 1)

    def start(self, uc):
        self.set_x(uc, 19, OBJECT)
        return self.run_at(uc, 'le_phase_timer_started', CONTEXT)

    def stop(self, uc):
        self.set_x(uc, 19, OBJECT)
        return self.run_at(uc, 'le_phase_timer_stopped', CONTEXT)

    def tick(self, uc, due, timer=TIMER):
        self.set_x(uc, 19, timer)
        self.set_x(uc, 8, due)
        return self.run_at(uc, 'le_phase_next_tick', CONTEXT)

    def due(self, uc, timer=TIMER):
        return struct.unpack('<Q', bytes(uc.mem_read(timer + EXPECTED_OFFSET, 8)))[0]

    def shifts(self, uc, ticks):
        """Run the grid on and report how much later each tick was put."""
        applied = []
        for _ in range(ticks):
            self.clock += PERIOD_US
            self.tick(uc, self.clock)
            applied.append(self.due(uc) - self.clock)
            self.clock = self.due(uc)
        return applied

    def test_registration_still_computes_the_timer(self):
        uc = self.machine()
        self.assertEqual(self.start(uc), 0)
        self.assertEqual(self.get_x(uc, 0), TIMER,
                         'the replaced add must still produce the timer')

    def test_cancellation_still_computes_the_timer(self):
        uc = self.machine()
        self.start(uc)
        self.assertEqual(self.stop(uc), 0)
        self.assertEqual(self.get_x(uc, 0), TIMER)

    def test_without_a_request_the_grid_is_untouched(self):
        uc = self.machine()
        self.start(uc)
        self.assertEqual(self.shifts(uc, 4), [0, 0, 0, 0])

    def test_the_grid_slides_later_in_bounded_steps(self):
        uc = self.machine()
        self.request(uc, 2500)
        self.start(uc)
        # At most a millisecond per tick, so the encoder never faces one long
        # interval, and the request lands within a few ticks.
        self.assertEqual(self.shifts(uc, 5), [1000, 1000, 500, 0, 0])

    def test_a_request_longer_than_a_period_is_clamped(self):
        uc = self.machine()
        self.request(uc, 9999)
        self.start(uc)
        self.assertTrue(all(step <= PERIOD_US - 1 for step in self.shifts(uc, 12)))

    def test_an_unregistered_timer_is_never_shifted(self):
        # Another RepeatingTimer in the process must run its own grid.
        uc = self.machine()
        self.request(uc, 2000)
        self.start(uc)
        other = TIMER + 0x200
        uc.mem_write(other + PERIOD_OFFSET, struct.pack('<Q', PERIOD_US))
        self.tick(uc, 777_000, timer=other)
        self.assertEqual(self.due(uc, timer=other), 777_000)

    def test_cancelling_stops_the_shift(self):
        uc = self.machine()
        self.request(uc, 3000)
        self.start(uc)
        self.stop(uc)
        self.assertEqual(self.shifts(uc, 3), [0, 0, 0])

    def test_each_new_stream_owes_the_shift_again(self):
        uc = self.machine()
        self.request(uc, 1500)
        self.start(uc)
        self.assertEqual(self.shifts(uc, 3), [1000, 500, 0])
        self.stop(uc)
        self.start(uc)
        self.assertEqual(self.shifts(uc, 3), [1000, 500, 0])

    def test_the_knob_is_followed_while_the_stream_runs(self):
        # Measuring what a phase is worth takes seconds and a stream lasts
        # minutes, so the shift has to be changeable without a restart.
        uc = self.machine()
        self.start(uc)
        self.props[SHIFT_PROP] = '2500'
        self.assertEqual(self.shifts(uc, POLL_TICKS - 1), [0] * (POLL_TICKS - 1),
                         'the property is read about once a second, not per tick')
        self.assertEqual(self.shifts(uc, 4), [1000, 1000, 500, 0])

    def test_asking_for_less_goes_the_rest_of_the_way_round(self):
        # The grid is circular and a tick is never pulled earlier, so dropping
        # from 3000 to 1000 slides the remaining 8000 forward.
        uc = self.machine(props={SHIFT_PROP: '3000'})
        self.request(uc, 3000)
        self.start(uc)
        self.assertEqual(self.shifts(uc, 3), [1000, 1000, 1000])
        self.shifts(uc, POLL_TICKS - 3)  # the poll finds nothing new
        self.props[SHIFT_PROP] = '1000'
        # The next poll picks it up, and the stepper spends it a tick at a time.
        self.assertEqual(sum(self.shifts(uc, POLL_TICKS + 8)), 8000)

    # The search. One queued share is consumed per poll, so each `window`
    # below is one measurement handed to the controller.
    def window(self, uc, share):
        self.shares.append(share)
        return sum(self.shifts(uc, ACT_TICKS))

    def test_the_search_walks_forward_while_the_phase_is_poor(self):
        uc = self.machine(props={AUTO_PROP: "1"})
        self.automatic(uc)
        self.start(uc)
        for share in (900, 800, 700):
            self.assertEqual(self.window(uc, share), SEARCH_STEP_US,
                             'a poor window should move the grid one step')

    def test_the_search_settles_once_the_phase_is_good(self):
        uc = self.machine(props={AUTO_PROP: "1"})
        self.automatic(uc)
        self.start(uc)
        self.assertEqual(self.window(uc, 900), SEARCH_STEP_US)
        self.assertEqual(self.window(uc, GOOD_ENOUGH_PER_MILLE), 0,
                         'at the target the grid must stop moving')
        self.assertEqual(self.window(uc, 40), 0)

    def test_a_poor_link_is_not_mistaken_for_a_poor_phase(self):
        # Retransmissions push packets past the interval after their own
        # wherever the grid sits. Carrying the earphones downstairs did this
        # on device, and the search spent five minutes walking for nothing.
        uc = self.machine(props={AUTO_PROP: "1"})
        self.automatic(uc)
        self.start(uc)
        for share in ((900, 300), (1000, 350), (800, 250)):
            self.assertEqual(self.window(uc, share), 0)
        # Once the link recovers the phase is worth chasing again.
        self.assertEqual(self.window(uc, (900, 50)), SEARCH_STEP_US)

    def test_a_middling_phase_is_left_alone(self):
        # On marble the worse of the two streams sits near the target even at
        # its best phase. Without a gap between "good" and "bad" it would trip
        # the search on half its windows and walk the grid round for ever,
        # which is exactly what the first device run did.
        uc = self.machine(props={AUTO_PROP: "1"})
        self.automatic(uc)
        self.start(uc)
        for share in (200, 300, 349, 200):
            self.assertEqual(self.window(uc, share), 0)

    def test_the_search_resumes_when_a_settled_phase_decays(self):
        uc = self.machine(props={AUTO_PROP: "1"})
        self.automatic(uc)
        self.start(uc)
        self.window(uc, 40)
        self.assertEqual(self.window(uc, 600), SEARCH_STEP_US)

    def test_a_sweep_that_finds_nothing_parks_on_its_best(self):
        uc = self.machine(props={AUTO_PROP: "1"})
        self.automatic(uc)
        self.start(uc)
        # Everything is poor, but the fourth window is the least poor, so the
        # grid should end up back where that one was measured.
        shares = [900] * 20
        shares[3] = 400
        moved = sum(self.window(uc, share) for share in shares)
        # Then it gives up and returns to the best phase, which means going
        # forward round the rest of the period. A step is capped at a
        # millisecond per tick, so that move spills into the window after.
        moved += self.window(uc, 900) + self.window(uc, 900)
        self.assertEqual(moved % 10000, 3 * SEARCH_STEP_US,
                         'the grid should end up where the best window was')
        self.assertEqual(self.window(uc, 900), 0, 'a parked search sits still')

    def test_the_search_keeps_going_while_each_step_helps(self):
        # The band says when to start looking, not where to stop: a descent
        # that is still paying off runs on past it.
        uc = self.machine(props={AUTO_PROP: '1'})
        self.automatic(uc)
        self.start(uc)
        for share in (900, 700, 500, 300, 200):
            self.assertEqual(self.window(uc, share), SEARCH_STEP_US)
        # A single window worth ten per mille is as likely to be noise as a
        # real floor, so it costs one more step to be sure.
        self.assertEqual(self.window(uc, 190), SEARCH_STEP_US)
        self.assertEqual(self.window(uc, 185), 0, 'twice is the floor')

    def test_a_step_that_makes_things_worse_is_given_back(self):
        uc = self.machine(props={AUTO_PROP: '1'})
        self.automatic(uc)
        self.start(uc)
        self.assertEqual(self.window(uc, 900), SEARCH_STEP_US)
        self.assertEqual(self.window(uc, 300), SEARCH_STEP_US)
        # That left the grid a step past the best phase, so it goes forward
        # round the period to get back to it. A step is capped at a
        # millisecond a tick, so the long way round spills into the window
        # after; the second reading is good, so the search adds nothing.
        moved = self.window(uc, 800) + self.window(uc, 100)
        self.assertEqual(moved % 10000, (-SEARCH_STEP_US) % 10000)
        self.assertEqual(self.window(uc, 100), 0)

    def test_the_knob_is_ignored_while_the_search_owns_the_grid(self):
        uc = self.machine(props={AUTO_PROP: "1", SHIFT_PROP: "7000"})
        self.automatic(uc)
        self.start(uc)
        self.assertEqual(self.window(uc, 40), 0,
                         'the property must not pull the grid about')


if __name__ == '__main__':
    unittest.main()
