"""Identify the donor ABI used by the ISO reservation and settlement stubs."""

import struct

from donor_abi import References, Unverified, in_section, verify_functions


# One signature per function in the audited ABI. Register operands, local
# branch displacements, stack/object offsets and packet constants stay exact.
# Only references with a verified destination are independent of ELF layout.
ISO_CREDIT_FUNCTIONS = (
    ("_ZN9bluetooth3hci10IsoManager11SendIsoDataEtPKht", 0x394, "73d38672e7a1ccda3da717b7b56f02a960f2f7eeec3b31907ec9a01970bac2fa"),
    ("_ZN9bluetooth3hci10IsoManager22HandleNumComplDataPktsEtt", 0xf4, "c79145317cf3c79702706bd111035996eb98549601826c44b048a33ab046fc71"),
    ("_ZN9bluetooth3hci10IsoManager16HandleDisconnectEth", 0x86c, "ac7aebf9b0bef1d889556547208c8682ec09e0924f04a9e1df8837a4f4642e26"),
    ("_ZL21fragment_and_dispatchP6BT_HDRt.llvm", 0x240, "88c3c840ee403558055d41f9e8c307f78cd789c31b0b6dfee952e3ca0d006ca2"),
    ("_ZL4initPK29packet_fragmenter_callbacks_t.llvm", 0x10, "624e0140c5aaad852a28cfe1d74cf7031d46c48ed3e6b278045193c702bed381"),
    ("__aarch64_ldadd2_acq_rel", 0x30, "60bd972212e5e31005d28726dba9d4493a54adeaad9a6dc35fd390144b710deb"),
)


# These entries are reached through the audited function tables. Keep their
# LTO identity distinct from unsuffixed local functions with the same name,
# while allowing the linker-generated numeric label to change.
LTO_FUNCTIONS = frozenset((
    ISO_CREDIT_FUNCTIONS[3][0],
    ISO_CREDIT_FUNCTIONS[4][0],
    '_ZL12buffer_allocm.llvm',
    '_ZL7cleanupv.llvm',
    '_ZL23reassemble_and_dispatchP6BT_HDR.llvm',
    '_ZL17transmit_fragmentP6BT_HDRb.llvm',
    '_ZL20dispatch_reassembledP6BT_HDR.llvm',
))


# For ordinary adjacent ADRP/ADD pairs the target is a literal or a
# named function. These references have other consumers or target objects
# which have no symbol in Android's minidebuginfo.
SPECIAL_REFERENCES = {
    ISO_CREDIT_FUNCTIONS[0][0]: {
        0x34c: (0x348, 0x91000000, 'allocator table'),
        0x354: (0x344, 0xf9000000, 'allocator slot'),
        0x35c: (0x358, 0x91000000, 'fragmenter table'),
        0x364: (0x360, 0x91000000, 'dispatch table'),
        0x368: (0x350, 0xf9000000, 'fragmenter slot'),
        0x380: (0x37c, 0xf9400000, 'HCI transmit entry'),
    },
    ISO_CREDIT_FUNCTIONS[2][0]: {
        0x280: (0x234, 0x3dc00000, 'format constant'),
        0x2a4: (0x240, 0x3dc00000, 'format constant'),
    },
    ISO_CREDIT_FUNCTIONS[3][0]: {
        0x110: (0xe8, 0xf9400000, 'callbacks slot'),
        0x188: (0xe8, 0xf9400000, 'callbacks slot'),
        0x1f0: (0xe8, 0xf9400000, 'callbacks slot'),
    },
    ISO_CREDIT_FUNCTIONS[4][0]: {0x8: (0x4, 0xf9000000, 'callbacks slot')},
    ISO_CREDIT_FUNCTIONS[5][0]: {0x8: (0x4, 0x39400000, 'LSE flag')},
}


class IsoReferences(References):
    def __init__(self, elf, symbols):
        self.symbols = {}
        for name, location in symbols.items():
            stem, separator, suffix = name.rpartition('.llvm.')
            if separator and suffix.isascii() and suffix.isdecimal():
                canonical = stem + '.llvm'
                if canonical in LTO_FUNCTIONS:
                    name = canonical
            if self.symbols.setdefault(name, location) != location:
                raise Unverified('ambiguous ISO function ' + name)
        super().__init__(elf, self.symbols)
        self.slots = {}

    def reference(self, kind, address):
        elf = self.elf
        if kind == 'literal or function':
            if in_section(elf.section('.rodata'), address):
                return self.data(address)
            return self.function(address)
        if kind == 'format constant':
            if not in_section(elf.section('.rodata'), address, 16):
                raise Unverified('ISO format constant moved out of rodata')
            return (kind, elf.virtual_range(address, 16).hex())
        if kind.endswith('slot') or kind == 'LSE flag':
            width = 1 if kind == 'LSE flag' else 8
            if address % width or not in_section(elf.section('.bss'), address, width):
                raise Unverified('unexpected ISO static slot')
            if self.slots.setdefault(kind, address) != address:
                raise Unverified('inconsistent ISO references to ' + kind)
            return kind
        section, count = {
            'allocator table': ('.data.rel.ro', 2),
            'fragmenter table': ('.data.rel.ro', 4),
            'dispatch table': ('.data.rel.ro', 2),
            'HCI transmit entry': ('.data', 1),
        }[kind]
        if address % 8 or not in_section(elf.section(section), address, count * 8):
            raise Unverified('unexpected ISO function table')
        # The ELF still contains link-time pointer values. Symbolize every
        # entry we consume, including the fragmenter reached by the HCI path.
        targets = struct.unpack('<%dQ' % count, elf.virtual_range(address, count * 8))
        return (kind, [self.function(target) for target in targets])

    def verify_slots(self):
        # The allocator and callbacks are adjacent in packet_fragmenter.cc.
        # The HCI interface slot and the atomic feature byte are independent.
        if (self.slots['callbacks slot'] != self.slots['allocator slot'] + 8 or
                self.slots['fragmenter slot'] in (self.slots['allocator slot'],
                                                   self.slots['callbacks slot']) or
                any(address <= self.slots['LSE flag'] < address + 8
                    for kind, address in self.slots.items() if kind.endswith('slot'))):
            raise Unverified('changed ISO static slot layout')


def audit_iso_credits(elf, symbols):
    refs = IsoReferences(elf, symbols)
    guards = verify_functions(refs, refs.symbols, ISO_CREDIT_FUNCTIONS, SPECIAL_REFERENCES)
    refs.verify_slots()
    send, complete, disconnect = (guard['va'] for guard in guards[:3])
    original = [struct.unpack_from('<I', bytes.fromhex(guard['expected']), offset)[0]
                for guard, offset in zip(guards, (0x1fc, 0xc0, 0x688))]
    return {
        'hook_va': send + 0x1fc, 'success_va': send + 0x2dc, 'failure_va': send + 0x210,
        'complete_hook_va': complete + 0xc0, 'complete_return_va': complete + 0xe0,
        'disconnect_hook_va': disconnect + 0x688, 'disconnect_return_va': disconnect + 0x694,
        'hook_original': original[0], 'complete_original': original[1],
        'disconnect_original': original[2],
        'fragment_callbacks_va': refs.slots['callbacks slot'],
        'atomic_flag_va': refs.slots['LSE flag'],
        'guards': guards,
    }
