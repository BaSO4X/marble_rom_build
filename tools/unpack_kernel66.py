#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 Marble-6.6 Group-E 发行包里的差分配方还原成静态文件树。

输入（Group-E 包根目录）：
    components.zip        469 个 payload + recipe.json + dtb
    module-layout.json    路径 -> 元数据
    hardware/dtbo         新 DTBO
    kernels/rootless      裸 arm64 Image
    recovery/skyward-v4   75MB + skyward-avb-footer 64B -> 104857600

输出（<repo>/files/kernel66/）：
    boot/kernel
    dtb                    vendor_boot 内嵌 DTB
    dtbo.img
    recovery.img
    vendor/...
    vendor_dlkm/...
    vendor_boot/...
    manifest.json          元数据账本
    delete-manifest.txt    需删除的路径（制表符分隔）

用法：
    python3 tools/unpack_kernel66.py <GROUP_E_DIR> <REPO_DIR>
"""
import hashlib
import json
import os
import shutil
import sys
import zipfile

RECOVERY_PART_SIZE = 104857600          # recovery_a 分区大小
BIG_FILE_LIMIT = 100 * 1024 * 1024      # GitHub 单文件上限


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def write_file(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    src = os.path.abspath(sys.argv[1])
    repo = os.path.abspath(sys.argv[2])
    out = os.path.join(repo, 'files', 'kernel66')

    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out)

    # ---------- 读输入 ----------
    comp_path = os.path.join(src, 'components.zip')
    with zipfile.ZipFile(comp_path) as cz:
        recipe = json.loads(cz.read('recipe.json'))
        layout = json.load(open(os.path.join(src, 'module-layout.json'), encoding='utf-8'))
        payload_size = {i.filename: i.file_size for i in cz.infolist()}

        if recipe['format'] != 1:
            raise SystemExit('recipe format 不是 1')

        manifest = {
            'recipe_format': 1,
            'kernel': '6.6.144-4k-marble-r1',
            'variant': 'rootless',
            'vendor_boot_dtb_sha256': recipe['vendor_boot']['dtb_sha256'],
            'partitions': {},
            'delete': {},
        }

        written = {}        # (part, rel) -> 字节数
        stats = {}

        def emit(part, rel, blob_name, meta):
            data = cz.read(blob_name)
            actual = sha256_bytes(data)
            want = blob_name.split('/')[-1]
            if actual != want:
                raise SystemExit('payload 哈希不符: %s' % blob_name)
            dest = os.path.join(out, part, rel)
            write_file(dest, data)
            written[(part, rel)] = len(data)
            manifest['partitions'].setdefault(part, {})[rel] = meta
            stats[part] = stats.get(part, 0) + len(data)

        # ---------- vendor ----------
        # recipe 里带 created_metadata 的是新增件（需显式标签），
        # 不带的是替换件（继承底包既有元数据）。
        for rel, act in sorted(recipe['filesystem']['vendor'].items()):
            if 'payload' not in act:
                continue
            cm = act.get('created_metadata')
            if cm:
                meta = {
                    'mode': oct(cm['mode']),
                    'uid': cm['uid'],
                    'gid': cm['gid'],
                    'selinux': bytes.fromhex(cm['xattrs']['security.selinux'])
                                      .rstrip(b'\0').decode(),
                    'inherit': False,
                }
            else:
                meta = {'inherit': True}
            emit('vendor', rel, act['payload'], meta)

        # ---------- vendor_dlkm ----------
        for rel, act in sorted(recipe['filesystem']['vendor_dlkm'].items()):
            if act.get('keep'):
                continue
            if 'payload' not in act:
                manifest['delete'].setdefault('vendor_dlkm', []).append(rel)
                continue
            lm = layout['vendor_dlkm'][rel]
            meta = {
                'mode': oct(lm['mode']),
                'uid': lm['uid'],
                'gid': lm['gid'],
                'selinux': bytes.fromhex(lm['xattrs']['security.selinux'])
                                  .rstrip(b'\0').decode(),
                'inherit': False,
            }
            emit('vendor_dlkm', rel, act['payload'], meta)

        # ---------- vendor_boot ramdisk ----------
        # 与 vendor_dlkm 同哈希的模块会写第二份物理副本。
        for rel, act in sorted(recipe['vendor_boot']['paths'].items()):
            if 'payload' not in act:
                manifest['delete'].setdefault('vendor_boot', []).append(rel)
                continue
            fields = layout['vendor_boot'][rel]   # cpio newc 13 个字段
            meta = {
                'cpio_fields': fields,
                'mode': oct(fields[1]),
                'uid': fields[2],
                'gid': fields[3],
                'inherit': False,
            }
            emit('vendor_boot', rel, act['payload'], meta)

        # ---------- vendor_boot 内嵌 DTB ----------
        dtb_names = [n for n in cz.namelist() if n.startswith('dtb/')]
        if len(dtb_names) != 1:
            raise SystemExit('components.zip 里 dtb 条目数异常: %s' % dtb_names)
        dtb_data = cz.read(dtb_names[0])
        write_file(os.path.join(out, 'dtb'), dtb_data)
        manifest['dtb'] = {
            'sha256': sha256_bytes(dtb_data),
            'bytes': len(dtb_data),
            'source_dtb_sha256': recipe['vendor_boot']['dtb_sha256'],
        }

    # ---------- boot 内核 ----------
    kernel = open(os.path.join(src, 'kernels', 'rootless'), 'rb').read()
    if kernel[56:60] != b'ARMd':
        raise SystemExit('kernels/rootless 不是 arm64 Image')
    write_file(os.path.join(out, 'boot', 'kernel'), kernel)
    manifest['boot_kernel'] = {'sha256': sha256_bytes(kernel), 'bytes': len(kernel)}
    stats['boot'] = len(kernel)

    # ---------- dtbo ----------
    dtbo = open(os.path.join(src, 'hardware', 'dtbo'), 'rb').read()
    write_file(os.path.join(out, 'dtbo.img'), dtbo)
    manifest['dtbo'] = {'sha256': sha256_bytes(dtbo), 'bytes': len(dtbo)}
    stats['dtbo'] = len(dtbo)

    # ---------- recovery ----------
    sv = open(os.path.join(src, 'recovery', 'skyward-v4'), 'rb').read()
    footer = open(os.path.join(src, 'recovery', 'skyward-avb-footer'), 'rb').read()
    if len(footer) != 64:
        raise SystemExit('skyward-avb-footer 不是 64 字节')
    if len(sv) > RECOVERY_PART_SIZE - 64:
        raise SystemExit('skyward-v4 超过 recovery 分区容量')
    rec = bytearray(sv)
    rec.extend(b'\0' * (RECOVERY_PART_SIZE - len(sv)))
    rec[RECOVERY_PART_SIZE - 64:] = footer
    rec = bytes(rec)
    expected = '18bba2f7ac2e0a7e68824fc246cdfd806acac8a8205424ddefe7fc344f8dda86'
    actual = sha256_bytes(rec)
    if actual != expected:
        raise SystemExit('recovery.img 哈希不符: %s != %s' % (actual, expected))
    write_file(os.path.join(out, 'recovery.img'), rec)
    manifest['recovery'] = {'sha256': actual, 'bytes': len(rec)}
    stats['recovery'] = len(rec)

    # ---------- 删除清单 ----------
    with open(os.path.join(out, 'delete-manifest.txt'), 'w', encoding='utf-8', newline='\n') as f:
        for part in ('vendor', 'vendor_dlkm', 'vendor_boot'):
            for rel in manifest['delete'].get(part, []):
                f.write('%s\t%s\n' % (part, rel))

    # ---------- 元数据账本 ----------
    with open(os.path.join(out, 'manifest.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(manifest, f, indent=1, sort_keys=True, ensure_ascii=False)
        f.write('\n')

    # ---------- 报告 ----------
    print('输出目录: %s' % out)
    print()
    for part in ('boot', 'dtbo', 'recovery', 'vendor', 'vendor_dlkm', 'vendor_boot'):
        n = len(manifest['partitions'].get(part, {}))
        b = stats.get(part, 0)
        if part in ('vendor', 'vendor_dlkm', 'vendor_boot'):
            print('  %-12s %4d 个  %9.2f MiB' % (part, n, b / 1048576))
        else:
            print('  %-12s      %9.2f MiB' % (part, b / 1048576))
    print()
    for part in ('vendor', 'vendor_dlkm', 'vendor_boot'):
        d = len(manifest['delete'].get(part, []))
        if d:
            print('  删除 %-12s %4d 条' % (part, d))
    print()

    total = sum(stats.values())
    print('  合计 %.2f MiB' % (total / 1048576))
    print()
    big = [(p, rel, s) for (p, rel), s in written.items() if s > BIG_FILE_LIMIT]
    print('超过 100 MiB（需走 Release）:')
    if big:
        for p, rel, s in sorted(big, key=lambda x: -x[2]):
            print('  %.2f MiB  %s/%s' % (s / 1048576, p, rel))
    else:
        print('  无')
    return 0


if __name__ == '__main__':
    sys.exit(main())
