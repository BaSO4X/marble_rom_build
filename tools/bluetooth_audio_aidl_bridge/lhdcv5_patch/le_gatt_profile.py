"""Verify the LE Audio GATT hold ABI independently of the donor's addresses."""

import struct

from donor_abi import References, Unverified, branch_target, in_section, verify_functions


CALLBACK = '_ZN12_GLOBAL__N_123le_audio_gattc_callbackE14tBTA_GATTC_EVTP10tBTA_GATTC'
MARK = '_Z22bta_gattc_mark_bg_connhRK10RawAddressb'
REMOVE = '_ZN18connection_manager25background_connect_removeEhRK10RawAddress'
CANCEL = '_Z20BTA_GATTC_CancelOpenhRK10RawAddressb'
CLEAN_QUEUE = '_ZN12BtaGattQueue5CleanEt'

# Each fingerprint covers the complete function in the audited ABI. Calls,
# constants and source locations below get a representation independent of
# the linked image. Object accesses, arguments and branch flow stay exact.
GATT_HOLD_FUNCTIONS = (
    (CALLBACK, 0x3060, '63e7af98ab6ec3994db7750a10fb161d656a9cd69d78318b5286a6e555f6763b'),
    (MARK, 0x5b4, 'd35d207599e63869bbf258c06c042442a7fc0d1046537fcd44c1cc4b4c646d37'),
    (REMOVE, 0x684, '0a12548ed4fa2e5743804478da2a404f2366c22d15151b35d97e32b338044c58'),
    ('_Z28gatt_auto_connect_dev_removehRK10RawAddress', 0x5c, '486f8800f1ee05c401cfccde1a7d4c6e0cf411757ad7dcb544984749cff08f32'),
    (CANCEL, 0xd4, '32ca84b031a5f24287f040e3c20cb56cfe12dbeb42641b210314df05d1058e2e'),
    ('_Z33bta_gattc_process_api_open_cancelhRK10RawAddressb', 0x200, '5d726b6c4ef8df654094d81f6c5824f262fa01ba608057f0b9b8bf23618c51ae'),
    ('_Z15GATT_Disconnectt', 0x1a4, '416b0c6f542e88f8675693285478c69ea69265336196c33c1f66cd8a629c2900'),
)

# MOV Wn, #line writes into a log source_location in this compiler layout.
# Keep the destination register and its subsequent uses in the signature.
CALLBACK_LOG_LINES = frozenset((
    0x68, 0x16c, 0x1f0, 0x2f8, 0x3d0, 0x454, 0x4b4, 0x558, 0x59c,
    0x64c, 0x72c, 0x7f4, 0x8c4, 0x984, 0x9fc, 0xa60, 0xaa4, 0xafc,
    0xb40, 0xba8, 0xc60, 0xe80, 0xee8, 0xf50, 0xfb8, 0x1048, 0x10fc,
    0x11f8, 0x1398, 0x1414, 0x1518, 0x1728, 0x19a4, 0x1a3c, 0x1a94,
    0x1b8c, 0x1c48, 0x1ca4, 0x1cfc, 0x1df8, 0x2158, 0x21f8, 0x22d8,
    0x2314, 0x23e8, 0x24a0, 0x2574, 0x2698, 0x273c, 0x2824, 0x28e4,
    0x29b8, 0x2a60, 0x2b58, 0x2c90, 0x2cdc, 0x2d10, 0x2f04, 0x2f44,
))

# These loads share an earlier ADRP. The x22 page in the callback prologue
# reaches the switch arms that load the client, including the later case
# at 0x2d98. Other x22 definitions on separate arms are log string addresses.
SPECIAL_REFERENCES = {
    CALLBACK: {
        **{offset: (0x3c, 0xf9400000, 'static') for offset in (
            0x40, 0x124, 0x35c, 0x384, 0x3bc, 0x490, 0x548, 0x7ac, 0x7d0,
            0x874, 0x89c, 0x2d98,
        )},
        0x1238: (0x1234, 0xf9400000, 'static'),
        0x2d68: (0x2d5c, 0xf9400000, 'static'),
        0x2f74: (0x2d5c, 0xf9400000, 'static'),
        0x100: (0xfc, 0x91000000, 'switch table'),
        0x794: (0x790, 0x91000000, 'security interface'),
        0x2374: (0x2368, 0xf9400000, 'role function'),
        0x26e8: (0x26dc, 0xf9400000, 'security function'),
        0x2720: (0x271c, 0x91000000, 'security interface'),
        0x12c4: (0x12bc, 0x3dc00000, 'vector'),
        0x1de4: (0x1de0, 0x3dc00000, 'vector'),
        0x2338: (0x2328, 0x3dc00000, 'vector'),
        0x25d0: (0x25c8, 0x3dc00000, 'vector'),
        0x2ebc: (0x2eb0, 0x3dc00000, 'vector'),
    },
    MARK: {
        0x60: (0x54, 0xf9400000, 'GOT'),
        0x64: (0x58, 0xf9400000, 'GOT'),
        0x124: (0x11c, 0xf9400000, 'GOT'),
    },
}


class GattReferences(References):
    def __init__(self, elf, symbols):
        super().__init__(elf, symbols)
        self.switch_table = None

    def reference(self, kind, address):
        if kind == 'static':
            if not in_section(self.elf.section('.bss'), address, 8) or address % 8:
                raise Unverified('invalid GATT static pointer')
            return self.data(address)
        if kind == 'GOT':
            if not in_section(self.elf.section('.got'), address, 8) or address % 8:
                raise Unverified('invalid GATT GOT slot')
            pointer = self.relative_pointer(address)
            if not any(in_section(self.elf.section(section), pointer)
                       for section in ('.rodata', '.bss')):
                raise Unverified('unexpected GATT GOT target')
            return ('GOT', self.data(pointer))
        if kind in ('security interface', 'security function', 'role function'):
            if not in_section(self.elf.section('.data'), address, 8):
                raise Unverified('invalid security interface slot')
            pointer = self.relative_pointer(address)
            if kind != 'security interface':
                return (kind, self.function(pointer))
            # The callback calls the virtual entries at +0x90 and +0x98.
            if not in_section(self.elf.section('.data.rel.ro'), pointer, 0xa0):
                raise Unverified('invalid security interface table')
            return (kind, [self.function(self.relative_pointer(pointer + offset))
                           for offset in (0x90, 0x98)])
        if kind in ('switch table', 'vector'):
            # The callback subtracts 2, checks the result <= 25, and loads a
            # halfword from the switch table before branching to its case.
            size = 52 if kind == 'switch table' else 16
            if not in_section(self.elf.section('.rodata'), address, size):
                raise Unverified('invalid GATT read-only constant')
            block = self.elf.virtual_range(address, size).hex()
            if kind == 'switch table':
                self.switch_table = {'va': address, 'expected': block}
            return (kind, block)
        return self.data(address)


def audit_le_gatt_hold(elf, symbols):
    refs = GattReferences(elf, symbols)
    # The connection manager and the LE client have independent BSS layouts.
    guards = verify_functions(refs, symbols, GATT_HOLD_FUNCTIONS[:2], SPECIAL_REFERENCES,
                              {CALLBACK: CALLBACK_LOG_LINES})
    refs.bss_origin = None
    guards += verify_functions(refs, symbols, GATT_HOLD_FUNCTIONS[2:], SPECIAL_REFERENCES,
                               {'_Z15GATT_Disconnectt': (0x38, 0x110)})

    # The successful OPEN path cleans the peer's queue before cancelling the
    # background registration. Other callback calls to CancelOpen keep their
    # original behavior. The argument setup includes explicit direct=false.
    base = guards[0]['va']
    words = [word for word, in struct.iter_unpack('<I', bytes.fromhex(guards[0]['expected']))]
    clean = symbols[CLEAN_QUEUE][0]
    cancel = symbols[CANCEL][0]
    sites = []
    for index in range(4, len(words)):
        before = words[index - 4]
        word = words[index]
        if (before >> 26 == 37 and branch_target(base + (index - 4) * 4, before) == clean
                and words[index - 3:index] == [0x39402660, 0xd10283a1, 0x2a1f03e2]
                and word >> 26 == 37 and branch_target(base + index * 4, word) == cancel):
            sites.append((base + index * 4, word))
    if len(sites) != 1 or refs.switch_table is None:
        raise Unverified('missing or ambiguous GATT successful OPEN call')
    site, original = sites[0]
    return {'site': site, 'original': original, 'mark': symbols[MARK][0],
            'remove': symbols[REMOVE][0], 'guards': guards, 'switch_table': refs.switch_table}
