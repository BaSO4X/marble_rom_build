"""Scope to the verified 6.6.165 profile. 5.10 and mixed trees stay untouched."""
from pathlib import Path
import re
import sys


def edit(path, text, root):
    if path.endswith('post_boot-cape.sh'):
        for node in ('nr_prev_assist_thresh', 'powerkey_input_boost_freq',
                     'powerkey_input_boost_ms', 'splh_log_level'):
            rows = [s for s in text.splitlines() if s.endswith('/' + node)]
            if len(rows) != 1:
                raise ValueError(node)
            line = rows[0]
            if line.startswith('echo ') and ' > /' in line:
                dest = line.split(' > ')[1]
                text = text.replace(line + '\n', 'if [ -w ' + dest + ' ]; then\n    ' + line + '\nfi\n')
            elif not line.startswith('    echo ') or 'if [ -w ' + line.split(' > ')[1] + ' ]; then\n' + line not in text:
                raise ValueError(line)
    elif path.endswith('init.target.rc'):
        if any((root / 'vendor_dlkm/lib/modules' / (n + '.ko')).exists() for n in ('metis', 'migt')):
            raise ValueError('scheduler provider changed, review its permissions')
        old = r'^    (?:chmod|chown|restorecon) (?:\S+ )*(?:/dev/(?:migt|metis)|/sys/module/(?:migt|metis)/parameters(?:/\w+)?)\n'
        result, count = re.subn(old, '', text, flags=re.M)
        if count not in (0, 94):
            raise ValueError('unexpected scheduler permission block')
        return result
    elif path.endswith(('init.qcom.rc', 'init.qti.kernel.rc')):
        old = ('    # Create cgroup mount point for memory\n'
               '    mkdir /sys/fs/cgroup/memory/bg 0750 root system\n'
               '    write /sys/fs/cgroup/memory/bg/memory.swappiness 140\n'
               '    write /sys/fs/cgroup/memory/bg/memory.move_charge_at_immigrate 1\n'
               '    chown root system /sys/fs/cgroup/memory/bg/tasks\n'
               '    chmod 0660 /sys/fs/cgroup/memory/bg/tasks\n')
        text = text.replace(old, '')
        if '/sys/fs/cgroup/memory/bg' in text:
            raise ValueError('memory controller layout changed')
    elif path.endswith('perfservice.rc'):
        fstab = root / 'vendor/etc/fstab.default'
        if not fstab.exists() and not fstab.is_symlink():
            old = ('on property:ro.vendor.qti.per_boot_created=1\n'
                   '    # Run swapon command to enable zram\n'
                   '    swapon_all /vendor/etc/fstab.default\n')
            text = text.replace(old, '')
            if 'swapon_all /vendor/etc/fstab.default' in text:
                raise ValueError('review fstab declaration')
    elif 'mimd@' in path:
        if 'mkdir /dev/memcg/mimd/top-ten/douyin-lite ' not in text:
            raise ValueError('unexpected mimd group')
        text = text.replace('dev/memcg/mimd/top-ten/qouyin-lite/*', 'dev/memcg/mimd/top-ten/douyin-lite/*')
    else:
        text = text.replace('writepid /dev/cpuset/foreground/tasks /dev/stune/foreground/tasks\n',
                            'writepid /dev/cpuset/foreground/tasks\n')
        if 'writepid /dev/cpuset/foreground/tasks\n' not in text:
            raise ValueError('audio task placement changed')
    return text


paths = [
    'vendor/bin/init.kernel.post_boot-cape.sh',
    'vendor/etc/init/hw/init.target.rc',
    'vendor/etc/init/hw/init.qcom.rc',
    'vendor/etc/init/hw/init.qti.kernel.rc',
    'vendor/etc/init/android.hardware.audio.service_64.rc',
    'vendor/etc/init/vendor.qti.hardware.AGMIPC@1.0-service.rc',
    'vendor/etc/init/vendor.xiaomi.hardware.mimd@1.0-service.rc',
    'system_ext/etc/init/perfservice.rc',
]


def main(images, variant):
    if variant == '510':
        return
    if variant != 'marble-165':
        raise ValueError(variant)
    root = Path(images).resolve(strict=True)
    changes = {}
    for rel in paths:
        file = root / rel
        if file.resolve(strict=True) != file or file.stat().st_nlink != 1:
            raise ValueError(rel)
        data = file.read_bytes()
        new = edit(rel, data.decode(), root).encode()
        if data != new:
            changes[file] = new
    for file, data in changes.items():
        file.write_bytes(data)


if __name__ == '__main__':
    main(*sys.argv[1:])
