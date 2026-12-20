"""Only for the marble 6.6.165 OS4 build. Never set a fixed MGLRU bitmask."""
from pathlib import Path
import sys


def main(images, variant):
    if variant == '510':
        return
    if variant != 'marble-165':
        raise ValueError(variant)
    root = Path(images).resolve(strict=True)
    path = root / 'system/system/etc/init/hw/init.rc'
    if path.resolve(strict=True) != path or path.stat().st_nlink != 1:
        raise ValueError('unsafe init.rc')
    old = ('on property:persist.sys.stability.SmartCacheEnable=true\n'
           '    write /sys/kernel/mm/lru_gen/enabled 0\n')
    new = '# Marble 6.6: preserve kernel LRU generation defaults without SmartCache.\n'
    text = path.read_bytes().decode()
    if text.count(new) == 1 and old not in text:
        return
    # Do not orphan commands in an updated property action.
    if text.count(old + '# END Kernel_SmartCache\n') != 1 or text.count(old) != 1:
        raise ValueError('review SmartCache action before packaging')
    path.write_bytes(text.replace(old, new).encode())


if __name__ == '__main__':
    main(*sys.argv[1:])
