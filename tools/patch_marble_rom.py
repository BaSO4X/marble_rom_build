"""Apply the HyperT init and system_ext fixes before EROFS packing."""

import sys
from hashlib import sha256
from pathlib import Path


SMARTCACHE = b"""# MIUI ADD: Kernel_SmartCache
on property:persist.sys.stability.SmartCacheEnable=true
    write /sys/kernel/mm/lru_gen/enabled 0
# END Kernel_SmartCache

"""
DOMAINS = (
    "bluetooth", "mediaprovider", "mediaserver", "nfc", "platform_app",
    "platform_app_36", "priv_app", "priv_app_36", "radio", "system_app",
    "vendor_qcc_app",
)


def patch(images):
    init = images / "system/system/etc/init/hw/init.rc"
    rc = init.read_bytes()
    rc = rc.replace(SMARTCACHE, b"", 1)
    if b"SmartCacheEnable=true" in rc or b"write /sys/kernel/mm/lru_gen/enabled 0" in rc:
        raise ValueError("unexpected SmartCache trigger in init.rc")

    root = images / "system_ext/etc/selinux"
    policy = root / "system_ext_sepolicy.cil"
    metadata = root / "system_ext_sepolicy_and_mapping.sha256"
    cil = policy.read_bytes()
    graphics = b"(allow graphicsengine hwservicemanager_prop (file (read getattr map open)))\n"
    if graphics not in cil.splitlines(keepends=True):
        raise ValueError("missing graphicsengine rule")

    # Match the port's mapping using its original digest. make.sh has already
    # appended graphicsengine. The vendor's 32.0 compatibility file is different.
    original = metadata.read_text().strip()
    mapping = (root / "mapping/202604.cil").read_bytes()
    if not mapping or not any(sha256(data + mapping).hexdigest() == original
                              for data in (cil, cil.removesuffix(graphics))):
        raise ValueError("unexpected system_ext policy or mapping")

    lines = set(cil.splitlines())
    if not cil.endswith(b"\n"):
        raise ValueError("truncated system_ext policy")
    for domain in DOMAINS:
        rule = f"(allow {domain} vendor_turbosched_prop (file (getattr open read map)))".encode()
        if rule not in lines:
            cil += rule + b"\n"

    digest = sha256(cil + mapping).hexdigest()
    init.write_bytes(rc)
    policy.write_bytes(cil)
    metadata.write_bytes((digest + "\n").encode())


if __name__ == "__main__":
    patch(Path(sys.argv[1]))
