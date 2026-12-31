"""Verify AArch64 donor functions; emit exact, unnormalized runtime guards."""

import hashlib
import json
import struct
from functools import cached_property


class Unverified(ValueError):
    pass


def in_section(section, address, size=1):
    return (section is not None and size > 0 and section['addr'] <= address and
            address + size <= section['addr'] + section['size'])


def signed(value, width):
    sign = 1 << (width - 1)
    return (value ^ sign) - sign


def page_address(pc, word):
    immediate = ((word >> 5 & 0x7ffff) << 2) | (word >> 29 & 3)
    return (pc & ~4095) + (signed(immediate, 21) << 12)


def branch_target(pc, word):
    return pc + 4 * signed(word & 0x3ffffff, 26)


def relative_relocations(elf):
    section = elf.section('.relr.dyn')
    if not section or section['entsize'] != 8:
        raise Unverified('missing relative relocations')
    locations = set()
    next_address = None
    for entry, in struct.iter_unpack('<Q', elf.section_bytes(section)):
        if entry & 1:
            if next_address is None:
                raise Unverified('invalid relative relocation bitmap')
            locations.update(next_address + index * 8 for index in range(63)
                             if entry >> (index + 1) & 1)
            next_address += 63 * 8
        else:
            if entry % 8:
                raise Unverified('unaligned relative relocation')
            locations.add(entry)
            next_address = entry + 8
    return locations


class References:
    def __init__(self, elf, symbols):
        self.elf = elf
        self.names = {}
        for name, (address, _) in sorted(symbols.items()):
            self.names.setdefault(address, name)
        self.bss_origin = None
        self.imports = {}
        reloc = elf.section('.rela.plt')
        if not reloc or reloc['entsize'] != 24:
            raise Unverified('missing PLT relocations')
        symtab = elf.sections[reloc['link']]
        strtab = elf.sections[symtab['link']]
        for slot, info, _ in struct.iter_unpack('<QQq', elf.section_bytes(reloc)):
            if info & 0xffffffff == 1026:  # R_AARCH64_JUMP_SLOT
                index = info >> 32
                if (index + 1) * 24 > symtab['size']:
                    raise Unverified('invalid import index')
                name, = struct.unpack_from('<I', elf.data, symtab['offset'] + index * 24)
                self.imports[slot] = elf._string(strtab, name)

    def function(self, address):
        if address in self.names:
            return ('function', self.names[address])
        override = self.elf.section('__lcxx_override')
        if in_section(override, address):
            return ('libc++ override', address - override['addr'])
        if in_section(self.elf.section('.plt'), address, 16):
            page, load, add, branch = struct.unpack('<4I', self.elf.virtual_range(address, 16))
            if (page & 0x9f00001f == 0x90000010 and load & 0xffc003ff == 0xf9400211 and
                    add & 0xffc003ff == 0x91000210 and branch == 0xd61f0220):
                offset = (load >> 10 & 4095) * 8
                slot = page_address(address, page) + offset
                if offset == (add >> 10 & 4095) and slot in self.imports:
                    return ('import', self.imports[slot])
        raise Unverified('unresolved function at %#x' % address)

    def data(self, address):
        rodata = self.elf.section('.rodata')
        if in_section(rodata, address):
            start = rodata['offset'] + address - rodata['addr']
            end = self.elf.data.find(b'\0', start, min(start + 4096, rodata['offset'] + rodata['size']))
            if end < 0:
                raise Unverified('unterminated literal')
            return ('literal', self.elf.data[start:end].hex())
        if in_section(self.elf.section('.bss'), address, 8) and address % 8 == 0:
            # Shared singleton, its guard and the session-global used across
            # Stop, Start, StartSendingAudio and SendAudioData must retain
            # their exact relative positions and repeated references.
            if self.bss_origin is None:
                self.bss_origin = address
            return ('static', address - self.bss_origin)
        if in_section(self.elf.section('.got'), address, 8):
            pointer, = struct.unpack('<Q', self.elf.virtual_range(address, 8))
            if not in_section(self.elf.section('.data.rel.ro'), pointer, 40):
                raise Unverified('unrecognized GOT object')
            offset, rtti, *methods = struct.unpack('<5Q', self.elf.virtual_range(pointer, 40))
            if offset or rtti:
                raise Unverified('unrecognized ClockRecovery vtable')
            return ('vtable', [self.function(target) for target in methods])
        return self.function(address)

    @cached_property
    def relocations(self):
        return relative_relocations(self.elf)

    def relative_pointer(self, address):
        if address not in self.relocations:
            raise Unverified('unrelocated pointer')
        pointer, = struct.unpack('<Q', self.elf.virtual_range(address, 8))
        return pointer

    def reference(self, kind, address):
        return self.data(address)


# ADD, LDR X, STR X, LDR Q, LDRB. Each annotated consumer must still use
# the expected opcode and the register written by its ADRP producer.
REFERENCE_SCALE = {0x91000000: 1, 0xf9400000: 8, 0xf9000000: 8,
                   0x3dc00000: 16, 0x39400000: 1}


def signature(refs, base, block, special, log_lines):
    words = [word for word, in struct.iter_unpack('<I', block)]
    normalized = words.copy()
    for index, word in enumerate(words):
        offset = index * 4
        pc = base + offset
        if offset in log_lines:
            if word & 0xffe00000 != 0x52800000 or not (word >> 5 & 65535):
                raise Unverified('changed log source operand')
            normalized[index] = ('line', word & 31)
            continue
        if word >> 26 in (5, 37):  # B/BL
            target = branch_target(pc, word)
            if not base <= target < base + len(block):
                normalized[index] = (word >> 26, refs.function(target))
            continue
        if word & 0x9f000000 == 0x10000000:  # ADR
            target = pc + signed(((word >> 5 & 0x7ffff) << 2) | (word >> 29 & 3), 21)
            if not base <= target < base + len(block):
                normalized[index] = ('adr', word & 31, refs.function(target))
            continue
        opcode = word & 0xffc00000
        if offset in special:
            producer, expected_opcode, kind = special[offset]
            if opcode != expected_opcode:
                raise Unverified('changed static reference opcode')
        elif offset and opcode == 0x91000000:
            producer, kind = offset - 4, 'literal or function'
        else:
            continue
        page = words[producer // 4]
        if page & 0x9f000000 != 0x90000000 or page & 31 != word >> 5 & 31:
            if offset in special:
                raise Unverified('changed static reference register')
            continue
        address = page_address(base + producer, page)
        address += (word >> 10 & 4095) * REFERENCE_SCALE[opcode]
        normalized[producer // 4] = ('page', page & 31)
        normalized[index] = (word & 0xffc003ff, producer, refs.reference(kind, address))
    return hashlib.sha256(json.dumps(normalized, separators=(',', ':')).encode()).hexdigest()


def verify_functions(refs, symbols, functions, references, log_lines=None):
    text = refs.elf.section('.text')
    guards = []
    for name, expected_size, digest in functions:
        address, size = symbols.get(name, (0, 0))
        if (size != expected_size or address % 4 or not in_section(text, address, size)
                or not text['flags'] & 4):
            raise Unverified('missing or changed function ' + name)
        block = refs.elf.virtual_range(address, size)
        lines = (log_lines or {}).get(name, ())
        if len(block) != size or signature(refs, address, block, references.get(name, {}), lines) != digest:
            raise Unverified('changed instructions in ' + name)
        guards.append({'va': address, 'expected': block.hex()})
    return guards
