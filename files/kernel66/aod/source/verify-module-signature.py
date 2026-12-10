#!/usr/bin/env python3
"""Verify the final signed modules against the original build certificate."""

from pathlib import Path
import hashlib
import struct
import subprocess
import sys
import tempfile


MODULE_SIG_MAGIC = b"~Module signature appended~\n"
MODULE_SIG_HEADER = struct.Struct(">BBBBB3xI")


def cmd(*arguments, **kwargs):
    return subprocess.run(arguments, check=True, **kwargs)


def verify(module, certificate, working):
    signed = module.read_bytes()
    assert signed.endswith(MODULE_SIG_MAGIC), f"{module.name}: Missing signature"
    trailer = len(signed) - len(MODULE_SIG_MAGIC) - MODULE_SIG_HEADER.size
    algorithm, digest, signature_type, signer_bytes, key_bytes, signature_bytes = (
        MODULE_SIG_HEADER.unpack_from(signed, trailer)
    )
    assert signature_type == 2 and not (algorithm or digest or signer_bytes or key_bytes)
    start = trailer - signature_bytes
    assert 0 < start < trailer
    content = working / "content.ko"
    signature = working / "signature.der"
    content.write_bytes(signed[:start])
    signature.write_bytes(signed[start:trailer])
    cmd(
        "openssl", "cms", "-verify", "-binary", "-inform", "DER",
        "-in", str(signature), "-content", str(content),
        "-certfile", str(certificate), "-CAfile", str(certificate),
        "-purpose", "any", "-out", "/dev/null",
    )
    records = cmd(
        "modprobe", "--dump-modversions", str(module),
        capture_output=True, text=True,
    ).stdout.splitlines()
    print(f"{module.name}: cryptographic signature valid, {len(records)} imported CRCs")
    print(f"SHA-256 {hashlib.sha256(signed).hexdigest()}")


def main():
    cert = Path(sys.argv[1])
    with tempfile.TemporaryDirectory(prefix="marble-touch-verify-") as temporary:
        working = Path(temporary)
        pem = working / "public.pem"
        cmd("openssl", "x509", "-inform", "DER", "-in", str(cert), "-out", str(pem))
        for path in sys.argv[2:]:
            verify(Path(path), pem, working)


if __name__ == "__main__":
    main()
