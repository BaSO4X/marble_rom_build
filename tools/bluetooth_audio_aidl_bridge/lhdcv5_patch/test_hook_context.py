#!/usr/bin/env python3
"""Execute the shared context stub and its C++ handlers in Unicorn.

Set CONTEXT_STUB_OBJECT, LE_AUDIO_INTERVAL_OBJECT and ISO_CREDIT_RESERVE_OBJECT
to NDK-compiled objects. Unicorn is required; without it the cases skip.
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

# hook::Context, mirrored from hook_context.h.
CTX_X = 0x000
CTX_NZCV = 0x0f8
CTX_VECTOR = 0x100
CTX_SIZE = 0x300
FRAME_SIZE = 0x310

STUB = 0x10000
LE_AUDIO = 0x20000
ISO_CREDIT = 0x30000
DONOR = 0x40000
STACK_TOP = 0x50f00
SLOTS = (0x60000, 0x60100, 0x60200)
CONTEXT = 0x70000
FAKE_HANDLER = 0x80000
OBSERVER = 0x90000
R_AARCH64_JUMP26 = 282
R_AARCH64_CALL26 = 283


def _load(key):
    path = os.environ.get(key)
    if not path:
        raise unittest.SkipTest(key + ' is not available')
    with open(path, 'rb') as handle:
        elf = Elf(handle.read(), path)
    text = elf.section('.text')
    assert text is not None, 'fixture has no text section'
    index = elf.sections.index(text)
    labels = {}
    relocated = []
    for section in elf.sections:
        if section['type'] == 4 and section['name'] == '.rela.text':
            data = elf.section_bytes(section)
            symbols = elf.sections[section['link']]
            names = elf.sections[symbols['link']]
            for offset in range(0, section['size'], 24):
                where, info, _ = struct.unpack_from('<QQq', data, offset)
                kind, symbol = info & 0xffffffff, info >> 32
                name, = struct.unpack_from('<I', elf.section_bytes(symbols),
                                           symbol * symbols['entsize'])
                relocated.append((where, kind, elf._string(names, name)))
        if section['type'] != 2:
            continue
        strings = elf.sections[section['link']]
        for offset in range(0, section['size'], section['entsize']):
            name, _, _, shndx, value, size = struct.unpack_from(
                '<IBBHQQ', elf.section_bytes(section), offset)
            if name and shndx == index:
                labels[elf._string(strings, name)] = (value, size)
    return elf.section_bytes(text), labels, relocated


def _symbol(labels, needle):
    matches = [name for name in labels if needle in name]
    assert len(matches) == 1, 'ambiguous symbol %s: %s' % (needle, matches)
    return labels[matches[0]]


class _Machine:
    """A bare AArch64 machine holding the stub, the handlers and donor memory."""

    def __init__(self, test):
        if Uc is None:
            raise unittest.SkipTest('Unicorn unavailable')
        self.uc = Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
        for base in (STUB, LE_AUDIO, ISO_CREDIT, DONOR, 0x50000, 0x60000,
                     CONTEXT, FAKE_HANDLER, OBSERVER):
            self.uc.mem_map(base, 0x1000)
        self.uc.mem_write(STUB, test.stub_text)
        self.uc.mem_write(LE_AUDIO, test.le_audio_text)
        self.uc.mem_write(ISO_CREDIT, test.iso_credit_text)
        # Each continuation slot halts the machine at a distinct address.
        for slot in SLOTS:
            self.uc.mem_write(slot, b'\x1f\x20\x03\xd5')  # nop
        self.uc.mem_write(OBSERVER, b'\xc0\x03\x5f\xd6')  # ret

    def write_context(self, values=None, vectors=None, nzcv=0):
        self.uc.mem_write(CONTEXT, b'\x00' * CTX_SIZE)
        for index, value in (values or {}).items():
            self.uc.mem_write(CONTEXT + CTX_X + 8 * index, struct.pack('<Q', value))
        for index, value in (vectors or {}).items():
            self.uc.mem_write(CONTEXT + CTX_VECTOR + 16 * index, value)
        self.uc.mem_write(CONTEXT + CTX_NZCV, struct.pack('<Q', nzcv))

    def context_x(self, index):
        raw = self.uc.mem_read(CONTEXT + CTX_X + 8 * index, 8)
        return struct.unpack('<Q', bytes(raw))[0]

    def call(self, entry, context=CONTEXT):
        """Runs one handler directly, the way the stub calls it."""
        self.uc.reg_write(reg.UC_ARM64_REG_X0, context)
        self.uc.reg_write(reg.UC_ARM64_REG_SP, STACK_TOP)
        self.uc.reg_write(reg.UC_ARM64_REG_LR, SLOTS[0])
        self.uc.emu_start(entry, SLOTS[0], count=4000)
        return self.uc.reg_read(reg.UC_ARM64_REG_X0)


class _Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stub_text, cls.stub_labels, _ = _load('CONTEXT_STUB_OBJECT')
        cls.le_audio_text, cls.le_audio_labels, _ = _load('LE_AUDIO_INTERVAL_OBJECT')
        cls.iso_text, cls.iso_labels, cls.iso_relocations = _load('ISO_CREDIT_RESERVE_OBJECT')
        cls.iso_credit_text = cls.iso_text

    def label(self, labels, name):
        self.assertIn(name, labels, 'fixture is missing ' + name)
        return labels[name][0]


class ContextStubTest(_Fixture):
    """The stub must hand the donor back exactly what it had."""

    PATTERN = {i: 0x1111111100000000 + i for i in range(31)}

    def run_stub(self, selector, handler_tail=b''):
        machine = _Machine(self)
        # A stand-in handler: it may touch the context first, because x0 still
        # holds the pointer, then loads the selector into x0 and returns.
        code = handler_tail + struct.pack("<I", 0xd2800000 | (selector << 5))
        code += struct.pack("<I", 0xd65f03c0)  # ret| (selector << 5)) + handler_tail
        code += struct.pack('<I', 0xd65f03c0)  # ret
        machine.uc.mem_write(FAKE_HANDLER, code)
        machine.uc.mem_write(STUB + self.label(self.stub_labels, 'context_helper'),
                             struct.pack('<Q', FAKE_HANDLER))
        for index, target in enumerate(SLOTS):
            site = STUB + self.label(self.stub_labels, 'context_slot%d' % index)
            displacement = (target - site) // 4
            machine.uc.mem_write(site, struct.pack('<I', 0x14000000 | (displacement & 0x3ffffff)))
        for index, value in self.PATTERN.items():
            machine.uc.reg_write(getattr(reg, 'UC_ARM64_REG_X%d' % index), value)
        for index in range(32):
            machine.uc.reg_write(getattr(reg, 'UC_ARM64_REG_Q%d' % index),
                                 0x2222222200000000 + index)
        machine.uc.reg_write(reg.UC_ARM64_REG_SP, STACK_TOP)
        machine.uc.emu_start(STUB + self.label(self.stub_labels, 'context_stub'),
                             SLOTS[selector], count=8000)
        return machine

    def test_selector_chooses_the_continuation(self):
        for selector in range(3):
            machine = self.run_stub(selector)
            self.assertEqual(machine.uc.reg_read(reg.UC_ARM64_REG_PC), SLOTS[selector])

    def test_every_register_flag_and_vector_is_restored(self):
        machine = self.run_stub(0)
        for index, value in self.PATTERN.items():
            self.assertEqual(machine.uc.reg_read(getattr(reg, 'UC_ARM64_REG_X%d' % index)),
                             value, 'x%d was not restored' % index)
        for index in range(32):
            self.assertEqual(machine.uc.reg_read(getattr(reg, 'UC_ARM64_REG_Q%d' % index)),
                             0x2222222200000000 + index, 'q%d was not restored' % index)
        self.assertEqual(machine.uc.reg_read(reg.UC_ARM64_REG_SP), STACK_TOP)

    def test_condition_flags_survive_every_continuation(self):
        # The dispatch itself must not write the flags it just restored, so
        # each selector is checked, not only the one that branches first.
        for selector in range(3):
            for nzcv in (0x00000000, 0xf0000000, 0x20000000):
                machine = _Machine(self)
                machine.uc.mem_write(FAKE_HANDLER,
                                     struct.pack('<I', 0xeb1f03ff) +   # cmp xzr, xzr
                                     struct.pack('<I', 0xd2800000 | (selector << 5)) +
                                     struct.pack('<I', 0xd65f03c0))
                machine.uc.mem_write(STUB + self.label(self.stub_labels, 'context_helper'),
                                     struct.pack('<Q', FAKE_HANDLER))
                for index, target in enumerate(SLOTS):
                    site = STUB + self.label(self.stub_labels, 'context_slot%d' % index)
                    machine.uc.mem_write(site, struct.pack(
                        '<I', 0x14000000 | (((target - site) // 4) & 0x3ffffff)))
                machine.uc.reg_write(reg.UC_ARM64_REG_SP, STACK_TOP)
                machine.uc.reg_write(reg.UC_ARM64_REG_NZCV, nzcv)
                machine.uc.emu_start(STUB + self.label(self.stub_labels, 'context_stub'),
                                     SLOTS[selector], count=8000)
                self.assertEqual(machine.uc.reg_read(reg.UC_ARM64_REG_NZCV) & 0xf0000000,
                                 nzcv & 0xf0000000,
                                 'selector %d clobbered the flags' % selector)

    def test_handler_writes_reach_the_donor(self):
        # str w1, [x0, #0xa0] writes context->x[20]; x1 holds the value.
        tail = struct.pack('<I', 0xd2801341)        # mov x1, #0x9a
        tail += struct.pack('<I', 0xf9005001)       # str x1, [x0, #0xa0]
        machine = self.run_stub(0, handler_tail=tail)
        self.assertEqual(machine.uc.reg_read(reg.UC_ARM64_REG_X20), 0x9a)
        # Neighbouring registers are untouched by that write.
        self.assertEqual(machine.uc.reg_read(reg.UC_ARM64_REG_X19), self.PATTERN[19])
        self.assertEqual(machine.uc.reg_read(reg.UC_ARM64_REG_X21), self.PATTERN[21])


class LeAudioIntervalTest(_Fixture):
    ENCODER = (0x1e6, 0x1e8, 0x1ec, 0x1f0)
    DECODER = (0x1fe, 0x200, 0x204, 0x208)

    def configure(self, machine, layout, channels=2, rate=48000, depth=16, interval=10000):
        machine.uc.mem_write(DONOR, b'\x00' * 0x400)
        machine.uc.mem_write(DONOR + layout[0], struct.pack('<B', channels))
        machine.uc.mem_write(DONOR + layout[1], struct.pack('<I', rate))
        machine.uc.mem_write(DONOR + layout[2], struct.pack('<B', depth))
        machine.uc.mem_write(DONOR + layout[3], struct.pack('<I', interval))

    def validate(self, which, layout, coding_format=0, **fields):
        machine = _Machine(self)
        self.configure(machine, layout, **fields)
        machine.write_context({19: DONOR, 8: coding_format})
        entry = LE_AUDIO + self.label(self.le_audio_labels, which)
        return machine, machine.call(entry)

    def test_vendor_format_falls_through_to_the_donor(self):
        for which, layout in (('le_audio_encoder_interval', self.ENCODER),
                              ('le_audio_decoder_interval', self.DECODER)):
            _, selector = self.validate(which, layout, coding_format=6)
            self.assertEqual(selector, 1)

    def test_unknown_format_is_rejected(self):
        for coding_format in (1, 5, 7, 0xff):
            _, selector = self.validate('le_audio_encoder_interval', self.ENCODER,
                                        coding_format=coding_format)
            self.assertEqual(selector, 2)

    def test_complete_lc3_configuration_yields_its_interval(self):
        for which, layout in (('le_audio_encoder_interval', self.ENCODER),
                              ('le_audio_decoder_interval', self.DECODER)):
            machine, selector = self.validate(which, layout, interval=7500)
            self.assertEqual(selector, 0)
            self.assertEqual(machine.context_x(20), 7500)

    def test_any_unnegotiated_field_is_rejected(self):
        for field in ('channels', 'rate', 'depth', 'interval'):
            machine, selector = self.validate('le_audio_encoder_interval', self.ENCODER,
                                              **{field: 0})
            self.assertEqual(selector, 2, field + ' must be rejected')
            self.assertEqual(machine.context_x(20), 0)

    def test_each_direction_reads_its_own_configuration(self):
        # Filling only the encoder block must not satisfy the decoder.
        machine = _Machine(self)
        self.configure(machine, self.ENCODER)
        machine.write_context({19: DONOR, 8: 0})
        entry = LE_AUDIO + self.label(self.le_audio_labels, 'le_audio_decoder_interval')
        self.assertEqual(machine.call(entry), 2)


class IsoCreditReserveTest(_Fixture):
    IMPL = DONOR
    STREAM = DONOR + 0x100
    AVAILABLE = DONOR + 0x28  # the donor computes x28 = impl + 0x28
    MTU_OFFSET = 0x2a
    USED_OFFSET = 0x10

    def setUp(self):
        self.entry_offset, size = _symbol(self.iso_labels, 'Reserve')
        # The reservation reports what it saw to the phase observer. Point
        # those calls at a stub so the test can watch the reported value, and
        # fail on any other kind of fixup, which would run as garbage here.
        self.observer_calls = []
        for where, kind, name in self.iso_relocations:
            if not (self.entry_offset <= where < self.entry_offset + size):
                continue
            self.assertIn(kind, (R_AARCH64_JUMP26, R_AARCH64_CALL26),
                          'unexpected fixup %s inside the reservation' % name)
            self.assertIn('NoteSend', name)
            self.observer_calls.append((where, kind))
        self.assertTrue(self.observer_calls, 'the reservation must report its phase')

    def machine(self, sdu, mtu=155, available=8, used=0):
        machine = _Machine(self)
        machine.uc.mem_write(DONOR, b'\x00' * 0x400)
        machine.uc.mem_write(self.IMPL + self.MTU_OFFSET, struct.pack('<H', mtu))
        machine.uc.mem_write(self.AVAILABLE, struct.pack('<H', available))
        machine.uc.mem_write(self.STREAM + self.USED_OFFSET, struct.pack('<H', used))
        machine.write_context({19: sdu, 24: self.IMPL, 26: self.STREAM, 28: self.AVAILABLE})
        return machine

    def reserve(self, machine, cap=0):
        self.observed = []
        for where, kind in self.observer_calls:
            site = ISO_CREDIT + where
            opcode = 0x94000000 if kind == R_AARCH64_CALL26 else 0x14000000
            machine.uc.mem_write(site, struct.pack(
                '<I', opcode | (((OBSERVER - site) // 4) & 0x3ffffff)))
        machine.uc.hook_add(
            unicorn.UC_HOOK_CODE,
            lambda uc, pc, size, _: pc == OBSERVER and self.observed.append(
                (uc.reg_read(reg.UC_ARM64_REG_X0), uc.reg_read(reg.UC_ARM64_REG_X1))))
        machine.uc.reg_write(reg.UC_ARM64_REG_X1, cap)
        machine.uc.reg_write(reg.UC_ARM64_REG_X0, CONTEXT)
        machine.uc.reg_write(reg.UC_ARM64_REG_SP, STACK_TOP)
        machine.uc.reg_write(reg.UC_ARM64_REG_LR, SLOTS[0])
        machine.uc.emu_start(ISO_CREDIT + self.entry_offset, SLOTS[0], count=4000)
        return machine.uc.reg_read(reg.UC_ARM64_REG_X0)

    def counters(self, machine):
        available = struct.unpack('<H', bytes(machine.uc.mem_read(self.AVAILABLE, 2)))[0]
        used = struct.unpack('<H', bytes(machine.uc.mem_read(self.STREAM + self.USED_OFFSET, 2)))[0]
        return available, used

    def test_one_packet_sdu_takes_one_credit(self):
        machine = self.machine(sdu=120)
        self.assertEqual(self.reserve(machine), 0)
        self.assertEqual(self.counters(machine), (7, 1))

    def test_the_phase_observer_sees_the_stream_and_its_backlog(self):
        machine = self.machine(sdu=120, used=2)
        self.assertEqual(self.reserve(machine), 0)
        self.assertEqual(self.observed, [(self.STREAM + self.USED_OFFSET, 3)])

    def test_a_dropped_sdu_is_not_reported_as_a_send(self):
        machine = self.machine(sdu=120, available=0)
        self.assertEqual(self.reserve(machine), 1)
        self.assertEqual(self.observed, [])

    def test_sdu_header_can_push_an_sdu_into_a_second_packet(self):
        # 155 bytes plus the 4-byte header no longer fits one 155-byte buffer.
        machine = self.machine(sdu=155)
        self.assertEqual(self.reserve(machine), 0)
        self.assertEqual(self.counters(machine), (6, 2))

    def test_sdu_larger_than_one_buffer_is_dropped(self):
        machine = self.machine(sdu=156)
        self.assertEqual(self.reserve(machine), 1)
        self.assertEqual(self.counters(machine), (8, 0))

    def test_unknown_controller_buffer_is_dropped(self):
        machine = self.machine(sdu=120, mtu=0)
        self.assertEqual(self.reserve(machine), 1)
        self.assertEqual(self.counters(machine), (8, 0))

    def test_insufficient_credits_leave_the_pool_alone(self):
        machine = self.machine(sdu=155, available=1)
        self.assertEqual(self.reserve(machine), 1)
        self.assertEqual(self.counters(machine), (1, 0))

    def test_credits_are_shared_until_exhausted(self):
        machine = self.machine(sdu=120, available=3)
        for expected in ((2, 1), (1, 2), (0, 3)):
            self.assertEqual(self.reserve(machine), 0)
            self.assertEqual(self.counters(machine), expected)
        self.assertEqual(self.reserve(machine), 1)
        self.assertEqual(self.counters(machine), (0, 3))

    def test_cap_drops_without_touching_credits(self):
        machine = self.machine(sdu=120, used=4)
        self.assertEqual(self.reserve(machine, cap=4), 1)
        self.assertEqual(self.counters(machine), (8, 4))

    def test_cap_admits_up_to_its_limit(self):
        machine = self.machine(sdu=120, used=3)
        self.assertEqual(self.reserve(machine, cap=4), 0)
        self.assertEqual(self.counters(machine), (7, 4))

    def test_cap_counts_every_packet_of_a_fragmented_sdu(self):
        machine = self.machine(sdu=155, used=3)
        self.assertEqual(self.reserve(machine, cap=4), 1)
        self.assertEqual(self.counters(machine), (8, 3))

    def test_small_controller_buffer_widens_the_packet_count(self):
        # An SDU still inside one buffer whose header pushes it over: the
        # count must widen before the division, not after.
        machine = self.machine(sdu=46, mtu=48, available=8)
        self.assertEqual(self.reserve(machine), 0)  # ceil((46 + 4) / 48) == 2
        self.assertEqual(self.counters(machine), (6, 2))

    def test_reservation_preserves_callee_saved_registers(self):
        machine = self.machine(sdu=120)
        registers = [getattr(reg, 'UC_ARM64_REG_X%d' % i) for i in range(19, 29)]
        for index, register in enumerate(registers):
            machine.uc.reg_write(register, 0x5555000000000000 + index)
        before = [machine.uc.reg_read(r) for r in registers]
        self.reserve(machine)
        self.assertEqual([machine.uc.reg_read(r) for r in registers], before)


if __name__ == '__main__':
    unittest.main()
