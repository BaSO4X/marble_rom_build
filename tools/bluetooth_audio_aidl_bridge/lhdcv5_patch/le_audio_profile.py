"""Recognize the LE interval control/data flow, not a ROM version's bytes.

Only the two understood validator forms are accepted. Logging blocks may move
or change; the paths that supply the hook's register ABI must still be proved.
The caller binds the resulting profile to exact bytes and the current Build ID.
"""

import struct


LAYOUT_FIELDS = ("channels", "sample_rate", "bits_per_sample", "data_interval_us",
                 "client_register", "format_register", "interval_register")
_LOADS = {1: 0x39400000, 2: 0x79400000, 4: 0xB9400000}
_NOP = 0xD503201F


class _Reject(Exception):
    pass


def _signed(value, bits):
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


def _target(address, word):
    if word & 0x7C000000 == 0x14000000:  # B / BL
        return address + 4 * _signed(word & 0x3FFFFFF, 26)
    if (word & 0xFF000010 == 0x54000000 or
            word & 0x7E000000 == 0x34000000):  # B.cond / CBZ / CBNZ
        return address + 4 * _signed((word >> 5) & 0x7FFFF, 19)
    if word & 0x7E000000 == 0x36000000:  # TBZ / TBNZ
        return address + 4 * _signed((word >> 5) & 0x3FFF, 14)
    return None


class _Code:
    def __init__(self, data, address):
        self.data = data
        self.start = address
        self.end = address + len(data)

    def word(self, address):
        if address % 4 or not self.start <= address <= self.end - 4:
            raise _Reject("instruction is outside the function")
        return struct.unpack_from("<I", self.data, address - self.start)[0]


class _Cursor:
    def __init__(self, code, address, owned):
        self.code, self.address, self.owned = code, address, owned

    def next(self):
        # NOP padding is not an ABI change. Account for it in entry-edge checks.
        while self.code.word(self.address) == _NOP:
            self.owned.add(self.address)
            self.address += 4
        return self.address

    def take(self):
        address = self.next()
        word = self.code.word(address)
        self.owned.add(address)
        self.address += 4
        return address, word

    def expect(self, expected):
        address, word = self.take()
        if word != expected:
            raise _Reject("unexpected instruction at 0x%x" % address)
        return address

    def load(self, size, base=None, offset=None, target=None):
        address, word = self.take()
        if word & 0xFFC00000 != _LOADS[size]:
            raise _Reject("unexpected load width at 0x%x" % address)
        rt, rn = word & 31, (word >> 5) & 31
        immediate = ((word >> 10) & 0xFFF) * size
        if rt == 31 or rn == 31 or any(
                expected is not None and actual != expected
                for expected, actual in ((base, rn), (offset, immediate), (target, rt))):
            raise _Reject("load data flow differs at 0x%x" % address)
        return rt, rn, immediate

    def compare(self, register, immediate):
        return self.expect(0x7100001F | register << 5 | immediate << 10)

    def branch(self, condition=None, target=None):
        address, word = self.take()
        mask, opcode = ((0xFC000000, 0x14000000) if condition is None
                        else (0xFF00001F, 0x54000000 | condition))
        if word & mask != opcode:
            raise _Reject("unexpected branch at 0x%x" % address)
        actual = _target(address, word)
        self.code.word(actual)
        if target is not None and actual != target:
            raise _Reject("branch target differs at 0x%x" % address)
        return actual

    def zero_branch(self, register, target, nonzero=False):
        address, word = self.take()
        opcode = 0x35000000 if nonzero else 0x34000000
        if word & 0xFF00001F != opcode | register or _target(address, word) != target:
            raise _Reject("nonzero validation differs at 0x%x" % address)
        self.code.word(target)


def _format(code, start, owned):
    c = _Cursor(code, start, owned)
    fmt, client, coding = c.load(1)
    if fmt == client:
        raise _Reject("format load destroys client pointer")
    # Stack reloads may be scheduled between the format load and compare.
    while c.code.word(c.next()) & 0xFFC003E0 == 0xF94003E0:
        _, reload = c.take()
        if reload & 31 in (fmt, client, 31):
            raise _Reject("stack reload destroys the format/client")
    c.compare(fmt, 0xFF)
    vendor = c.branch(0)
    hook = c.compare(fmt, 6)
    failure = c.branch(1)
    return c, {"start": start, "hook_va": hook, "six_va": c.next(),
               "failure_va": failure, "vendor_va": vendor, "format_offset": coding,
               "client_register": client, "format_register": fmt,
               "original": code.word(hook)}


def _vendor_prefix(code, part, owned, failure):
    c = _Cursor(code, part["vendor_va"], owned)
    client, coding = part["client_register"], part["format_offset"]
    reg, _, _ = c.load(2, client, coding + 2)
    if reg == client:
        raise _Reject("company-ID load destroys client pointer")
    c.compare(reg, 0xA)
    c.branch(1, failure)
    reg, _, _ = c.load(2, client, coding + 4)
    if reg == client:
        raise _Reject("codec-ID load destroys client pointer")
    c.compare(reg, 0x1AD)
    accepted = c.branch(0)
    c.compare(reg, 1)
    c.branch(1, failure)
    if c.next() != accepted:
        raise _Reject("vendor-ID alternatives do not converge")
    return c


def _layout(part, fields, interval_register):
    if interval_register in (31, part["client_register"]):
        raise _Reject("interval result destroys client pointer")
    occupied = set()
    for name, width in (("channels", 1), ("sample_rate", 4),
                        ("bits_per_sample", 1), ("data_interval_us", 4)):
        region = set(range(fields[name], fields[name] + width))
        if occupied & region:
            raise _Reject("configuration fields overlap")
        occupied |= region
    return dict(fields, client_register=part["client_register"],
                format_register=part["format_register"],
                interval_register=interval_register)


def _encoder(code, start, owned):
    c, part = _format(code, start, owned)
    client, failure = part["client_register"], part["failure_va"]
    fields, scratch = {}, {part["format_register"]}
    for name, size in (("channels", 1), ("sample_rate", 4),
                       ("bits_per_sample", 1), ("data_interval_us", 4)):
        reg, _, fields[name] = c.load(size, client)
        if reg == client:
            raise _Reject("validation load destroys client pointer")
        c.zero_branch(reg, failure)
        scratch.add(reg)
    interval = reg
    extra, _, _ = c.load(2, client)
    scratch.add(extra)
    if extra in (client, interval):
        raise _Reject("extra check destroys live interval")
    address, word = c.take()
    if word & 0xFF00001F != 0x35000000 | extra:
        raise _Reject("missing final encoder validation")
    success = _target(address, word)
    code.word(success)
    c.branch(target=failure)
    v = _vendor_prefix(code, part, owned, failure)
    for name, width in (("channels", 1), ("sample_rate", 4)):
        reg, _, _ = v.load(width, client, fields[name])
        if reg == client:
            raise _Reject("vendor load destroys client pointer")
        v.zero_branch(reg, failure)
    v.load(4, client, fields["data_interval_us"], interval)
    v.branch(target=success)
    part.update(layout=_layout(part, fields, interval), success_va=success,
                scratch=scratch - {interval})
    return part


def _decoder(code, start, owned, success):
    c, part = _format(code, start, owned)
    client, failure = part["client_register"], part["failure_va"]
    extra, _, _ = c.load(2, client)
    bits, _, bits_offset = c.load(1, client)
    interval, _, interval_offset = c.load(4, client)
    channels, _, channel_offset = c.load(1, client)
    if len({extra, bits, interval, channels, client}) != 5:
        raise _Reject("decoder live values alias")
    c.expect(0x72003C1F | extra << 5)  # TST Wextra, #0xffff
    rate, _, rate_offset = c.load(4, client)
    if rate in (bits, interval, channels, client):
        raise _Reject("sample-rate load destroys live value")
    c.expect(0x12001C00 | bits << 5 | bits)  # AND Wbits, Wbits, #0xff
    for reg in (interval, bits, rate, channels):
        c.expect(0x7A401804 | reg << 5)  # CCMP Wreg, #0, #4, NE
    address, word = c.take()
    result = word & 31
    if word != 0x1A8003E0 | interval << 16 | result:  # CSEL Wresult, WZR, Winterval, EQ
        raise _Reject("decoder success does not return the validated interval")
    c.branch(target=success)
    z = _Cursor(code, failure, owned)
    z.expect(0x2A1F03E0 | result)  # MOV Wresult, WZR
    if z.next() != success:
        raise _Reject("zero and accepted paths do not converge")
    v = _vendor_prefix(code, part, owned, failure)
    reg, _, _ = v.load(1, client, channel_offset)
    if reg in (client, result):
        raise _Reject("vendor channel/result values alias")
    v.expect(0x2A1F03E0 | result)
    v.zero_branch(reg, success)
    reg, _, _ = v.load(4, client, rate_offset)
    if reg in (client, result):
        raise _Reject("vendor rate/result values alias")
    v.zero_branch(reg, success)
    v.load(4, client, interval_offset, result)
    v.branch(target=success)
    fields = dict(channels=channel_offset, sample_rate=rate_offset,
                  bits_per_sample=bits_offset, data_interval_us=interval_offset)
    part.update(layout=_layout(part, fields, result), success_va=success,
                scratch={part["format_register"], extra, bits, interval, channels, rate} - {result})
    return part


def _verify_join(code, start, scratch):
    """Prove bypassed scratch values/flags are dead before any use.

    Decode only understood straight-line forms. A normal AAPCS64 call kills
    caller-saved state, but its arguments and indirect target must be valid.
    Unknown consumers, branches and live callee-saved state are refused.
    """
    live, flags_dead, visited = set(scratch), False, set()
    address = start
    for _ in range(96):
        if address in visited:
            raise _Reject("continuation liveness proof loops")
        visited.add(address)
        word = code.word(address)
        rd, rn, rm = word & 31, (word >> 5) & 31, (word >> 16) & 31
        reads, writes, sets_flags = set(), set(), False
        if word == _NOP:
            pass
        elif word & 0x9F000000 in (0x10000000, 0x90000000):  # ADR / ADRP
            writes.add(rd)
        elif word & 0x7F800000 in (0x12800000, 0x52800000, 0x72800000):
            if word & 0x7F800000 == 0x72800000:  # MOVK reads previous value
                reads.add(rd)
            writes.add(rd)
        elif word & 0x1F000000 == 0x11000000:  # ADD(S) / SUB(S) immediate
            reads.add(rn)
            writes.add(rd)
            sets_flags = bool(word & 0x20000000)
        elif word & 0xFFC00000 in (0x39400000, 0x79400000, 0xB9400000, 0xF9400000):
            reads.add(rn)
            writes.add(rd)
        elif word & 0x1F000000 == 0x1B000000:  # MADD, UMADDL / UMULL, etc.
            reads.update((rn, rm, (word >> 10) & 31))
            writes.add(rd)
        elif word & 0x7F800000 in (0x13000000, 0x53000000):  # SBFM / UBFM
            reads.add(rn)
            writes.add(rd)
        elif word & 0x1F000000 == 0x0A000000:  # logical shifted register
            reads.update((rn, rm))
            writes.add(rd)
            sets_flags = (word >> 29) & 3 == 3
        elif (word & 0xFC000000 == 0x94000000 or
              word & 0xFFFFFC1F == 0xD63F0000):  # BL / BLR, AAPCS64
            # x8 can carry an indirect-result location as well as x0..x7 args.
            reads.update(range(9))
            if word & 0xFFFFFC1F == 0xD63F0000:
                reads.add(rn)
            if live & reads or any(register > 18 for register in live):
                raise _Reject("continuation call consumes unproved scratch state")
            return
        elif word & 0xFC000000 == 0x14000000:
            address = _target(address, word)
            continue
        else:
            raise _Reject("unknown continuation state use at 0x%x" % address)
        if live & (reads - {31}):
            raise _Reject("continuation reads bypassed scratch register")
        live -= writes - {31}
        flags_dead |= sets_flags
        if not live and flags_dead:
            return
        address += 4
    raise _Reject("continuation liveness proof exceeds bound")


def _match(code, start):
    owned = set()
    encoder = _encoder(code, start, owned)
    decoder = _decoder(code, encoder["failure_va"], owned, encoder["success_va"])
    if encoder["layout"]["interval_register"] != decoder["layout"]["interval_register"]:
        raise _Reject("shared continuation uses different interval registers")
    # No other basic block may enter partway through the hook's ABI setup.
    entries = {start, decoder["start"], decoder["failure_va"]}
    for address in range(code.start, code.end, 4):
        word = code.word(address)
        if (word & 0xFE000000 == 0xD6000000 and
                word & 0xFFFFFC1F not in (0xD65F0000, 0xD63F0000) and
                word not in (0xD65F0BFF, 0xD65F0FFF)):
            raise _Reject("unproved indirect branch in validator function")
        target = _target(address, word)
        if address in owned and address not in entries and address - 4 not in owned:
            previous = code.word(address - 4)
            if (previous & 0xFC000000 != 0x14000000 and
                    previous & 0xFFFFFC1F != 0xD65F0000):
                raise _Reject("unverified fallthrough into validation")
        if address not in owned and target in owned and target not in entries:
            raise _Reject("unverified incoming edge into validation")
    _verify_join(code, encoder["success_va"], encoder["scratch"] | decoder["scratch"])
    # Incoming-edge and liveness proofs read the whole function. Bind all of it,
    # including ignored logging bytes, to the runtime guard. No known-ROM hash.
    profile = {"block_va": code.start, "success_va": encoder["success_va"],
               "expected_block": code.data.hex()}
    for name, part in (("encoder", encoder), ("decoder", decoder)):
        for field in ("hook_va", "six_va", "failure_va", "original", "layout"):
            profile[name + "_" + field] = part[field]
    return profile


def derive_le_audio(elf, text, symbols=None):
    """Return a unique, structurally proved profile or refuse an unknown ABI."""
    if not text.get("flags", 0) & 4:
        return None
    blob = elf.section_bytes(text)
    if len(blob) != text["size"]:
        return None
    symbols = elf.function_symbols() if symbols is None else symbols
    functions = {(address, size) for name, (address, size) in symbols.items()
                 if "LeAudioClientImpl14GroupSetActiveE" in name}
    matches = []
    for address, size in sorted(functions):
        if (size < 4 or size > 65536 or address % 4 or size % 4 or
                not text["addr"] <= address or address + size > text["addr"] + text["size"]):
            continue
        offset = address - text["addr"]
        code = _Code(blob[offset:offset + size], address)
        for start in range(address, address + size, 4):
            if code.word(start) & 0xFFC00000 != _LOADS[1]:
                continue
            try:
                matches.append(_match(code, start))
            except _Reject:
                continue
    return matches[0] if len(matches) == 1 else None
