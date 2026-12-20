"""Keep Qualcomm's fallback for a new device. Never format someone else's swap."""
from pathlib import Path
import sys


def patch(text):
    header = 'function configure_zram_parameters() {\n'
    guard = ('    # The early swap owner may have set up zram0 already.\n'
             '    local marble_size\n'
             '    read -r marble_size < /sys/block/zram0/disksize || return 0\n'
             '    [ "$marble_size" = 0 ] || return 0\n')
    if text.count(header) != 1:
        raise ValueError('unexpected ZRAM function')
    before, function = text.split(header)
    body, after = function.split('\n}', 1)
    configure = 'echo "$zRamSizeMB""$diskSizeUnit" > /sys/block/zram0/disksize'
    fmt = 'mkswap /dev/block/zram0'
    if body.startswith(guard):
        if all(body.count(x + ' || return 1\n') == 1 for x in (configure, fmt)):
            return text
        raise ValueError('incomplete ZRAM protection')
    for cmd in [configure, fmt, 'swapon /dev/block/zram0 -p 32758']:
        if body.count(cmd + '\n') != 1:
            raise ValueError('review ZRAM setup: ' + cmd)
    if not body.index(configure) < body.index(fmt) < body.index('swapon /dev/block/zram0'):
        raise ValueError('unexpected activation order')
    # The kernel serializes disksize_store. A losing writer must not reach mkswap.
    for cmd in [configure, fmt]:
        body = body.replace(cmd + '\n', cmd + ' || return 1\n')
    return before + header + guard + body + '\n}' + after


def main(images, variant):
    if variant == '510':
        return
    if variant != 'marble-165':
        raise ValueError(variant)
    root = Path(images).resolve(strict=True)
    edits = {}
    for name in ['init.kernel.post_boot.sh', 'init.qcom.post_boot.sh']:
        path = root / 'vendor/bin' / name
        if path.resolve(strict=True) != path or path.stat().st_nlink != 1:
            raise ValueError(name)
        text = path.read_bytes().decode()
        result = patch(text)
        if result != text:
            edits[path] = result.encode()
    for path, data in edits.items():
        path.write_bytes(data)


if __name__ == '__main__':
    main(*sys.argv[1:])
