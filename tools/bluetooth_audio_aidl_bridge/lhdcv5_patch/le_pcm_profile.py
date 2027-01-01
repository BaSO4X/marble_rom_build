"""Session PCM: verify codec calls and the ASRC callback object."""

from donor_abi import References, Unverified, in_section, verify_functions


# Audited register/object ABI for the optional session-driven PCM patch.
PCM_FUNCTIONS = (
    ("_ZN9bluetooth8le_audio12_GLOBAL__N_110SourceImpl4StopEv", 0x24c,
     "c0c2f99cdd4d284dc36f06f131c966ec6f13d4243d8f5b39da1f8e99b2f8dceb"),
    ("_ZN9bluetooth8le_audio14CodecInterface6EncodeEPKhitPNSt3__16vectorIsNS4_9allocatorIsEEEEt", 0x2f0,
     "8bc1baba8ec145825a333b10848a24857a1662424c05a005b0a5f1a80daa0f80"),
    ("_ZN9bluetooth5audio4asrc18SourceAudioHalAsrcC1EPNS_6common17MessageLoopThreadEiiiiii", 0x644,
     "a08a5c1d6062e2c24ad6f424b0f741134cb774dfec3a24e5b9ec6fabd51c3a50"),
    ("_ZN9bluetooth5audio4asrc18SourceAudioHalAsrc3RunERKNSt3__16vectorIhNS3_9allocatorIhEEEE", 0x618,
     "709142249e28ea0ef7fe2710f69a725f35ca9bfc0beb302caa9dcb6d3d9b6079"),
    ("_ZN12_GLOBAL__N_117LeAudioClientImpl17StartSendingAudioEi", 0x800,
     "770c98c4e0109fe6d389f577776a8d490e193e6a50854c96f9e2876f4e0331ba"),
    ("_ZN9bluetooth8le_audio12_GLOBAL__N_110SourceImpl5StartERKNS0_25LeAudioCodecConfigurationEPNS0_27LeAudioSourceAudioHalClient9CallbacksENSt3__16vectorINS0_7DsaModeENS9_9allocatorISB_EEEE", 0x290,
     "7e9e682bc11abd4577ef6264e500e0878dbf9d6577d4dd13dd359a7a4c524ea3"),
    ("_ZN9bluetooth8le_audio12_GLOBAL__N_110SourceImpl15StartAudioTicksEv", 0x154,
     "4b9b74f874f77454b06f22e1785733affa58dda04f5f0f6aba62118abedd7b09"),
    ("_ZN9bluetooth8le_audio12_GLOBAL__N_110SourceImpl13SendAudioDataEv", 0x208,
     "0b399a191d9fd7fc8610b5f9da380bd2827066372a263477521a1a7d26ab5e03"),
    ("_ZN9bluetooth8le_audio14CodecInterface11InitEncoderERKNS0_25LeAudioCodecConfigurationES4_", 0x1d0,
     "7df06d6afcea9d3be87cdd012291cd42f4cb55309b919377b033ce37b2156736"),
    ("_ZN9bluetooth8le_audio14CodecInterface22GetNumOfBytesPerSampleEv", 0xe8,
     "78e891da1e3bbd92f73d0418228376ac991604cc9352b548ac7275e5943c752d"),
)


STOP, ASRC, SEND = (PCM_FUNCTIONS[i][0] for i in (0, 2, 4))
SPECIAL_REFERENCES = {
    STOP: {0xb0: (0x98, 0xf9400000, 'load'), 0x240: (0x98, 0xf9000000, 'store')},
    ASRC: {0x11c: (0x110, 0xf9400000, 'load'), 0x1bc: (0x1b8, 0x91000000, 'callback')},
    SEND: {0x490: (0x480, 0xf9400000, 'load'), 0x7f4: (0x480, 0xf9000000, 'store')},
}
# These MOV Wn,#line immediates supply source_location for client.cc logs.
# Register identity is kept. Non-log integer constants are compared exactly.
CLIENT_LOG_LINES = (0x38, 0xa0, 0x100, 0x18c, 0x1d8, 0x2c4, 0x330,
                    0x38c, 0x4c8, 0x51c, 0x568, 0x5f8, 0x680, 0x6d4, 0x768)


class PcmReferences(References):
    def reference(self, kind, address):
        if kind != 'callback':
            return self.data(address)
        # The ASRC constructor publishes its callback with STLR. At load time
        # the slot points at the adjacent default object, not a fixed VA.
        if (address % 8 or not in_section(self.elf.section('.data'), address, 16)
                or self.relative_pointer(address) != address + 8):
            raise Unverified('changed ASRC callback slot')
        table = self.relative_pointer(address + 8)
        if (not in_section(self.elf.section('.data.rel.ro'), table - 16, 40)
                or self.elf.virtual_range(table - 16, 16) != bytes(16)):
            raise Unverified('changed ASRC callback vtable')
        return (kind, [self.function(self.relative_pointer(table + offset))
                       for offset in (0, 8, 16)])


def audit_le_pcm(elf, symbols):
    guards = verify_functions(PcmReferences(elf, symbols), symbols, PCM_FUNCTIONS,
                              SPECIAL_REFERENCES, {SEND: CLIENT_LOG_LINES})
    start = symbols[SEND][0]
    sites = [start + 0x674, start + 0x75c]
    if any(elf.virtual_range(site, 4) != bytes.fromhex("00013fd6")
           for site in sites):
        return None
    return {"sites": sites, "guards": guards}
