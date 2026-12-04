#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 Marble-6.6 Group-E 发行包里的差分配方还原成本仓库的静态文件。

产出：
    files/kernel66/vendor/           18 项
    files/kernel66/vendor_dlkm/     447 项
    files/kernel66/manifest.json     元数据账本
    files/kernel66/delete-manifest.txt  需删除的 vendor_dlkm 路径
    firmware/images/dtbo.img         新 DTBO
    firmware/images/recovery.img     Skyward（补页对齐 + AVB footer）

boot 与 vendor_boot 由发行产物直接提供，本脚本不处理。

用法：
    python3 tools/unpack_kernel66.py <GROUP_E_DIR> <REPO_DIR>
"""
import hashlib
import json
import os
import shutil
import sys
import zipfile

RECOVERY_SIZE = 104857600
RECOVERY_SHA256 = '18bba2f7ac2e0a7e68824fc246cdfd806acac8a8205424ddefe7fc344f8dda86'

# 超过 GitHub 单文件上限，不入库，由 make.sh 在构建时下载
RELEASE_ONLY_LIMIT = 100 * 1024 * 1024


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    src, repo = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    out = os.path.join(repo, 'files', 'kernel66')

    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out)

    with zipfile.ZipFile(os.path.join(src, 'components.zip')) as cz:
        recipe = json.loads(cz.read('recipe.json'))
        layout = json.load(open(os.path.join(src, 'module-layout.json'), encoding='utf-8'))

        manifest = {'kernel': '6.6.144-4k-marble-r1', 'partitions': {}, 'delete': []}
        bytes_written = {}
        skipped = []

        def emit(part, rel, blob, meta):
            data = cz.read(blob)
            if sha256(data) != blob.rsplit('/', 1)[-1]:
                raise SystemExit('payload 哈希不符: %s' % blob)
            if len(data) > RELEASE_ONLY_LIMIT:
                skipped.append((part, rel, len(data)))
                return
            put(os.path.join(out, part, rel), data)
            manifest['partitions'].setdefault(part, {})[rel] = meta
            bytes_written[part] = bytes_written.get(part, 0) + len(data)

        # vendor：带 created_metadata 的是新增件，不带的是替换件（继承底包元数据）
        for rel, act in sorted(recipe['filesystem']['vendor'].items()):
            if 'payload' not in act:
                continue
            cm = act.get('created_metadata')
            if cm:
                meta = {
                    'mode': oct(cm['mode'] & 0o7777),
                    'uid': cm['uid'],
                    'gid': cm['gid'],
                    'selinux': bytes.fromhex(cm['xattrs']['security.selinux'])
                                      .rstrip(b'\0').decode(),
                    'inherit': False,
                }
            else:
                meta = {'inherit': True}
            emit('vendor', rel, act['payload'], meta)

        # vendor_dlkm：新增与替换都需要显式元数据；无 payload 的是要删除的旧模块
        for rel, act in sorted(recipe['filesystem']['vendor_dlkm'].items()):
            if act.get('keep'):
                continue
            if 'payload' not in act:
                manifest['delete'].append(rel)
                continue
            lm = layout['vendor_dlkm'][rel]
            meta = {
                'mode': oct(lm['mode'] & 0o7777),
                'uid': lm['uid'],
                'gid': lm['gid'],
                'selinux': bytes.fromhex(lm['xattrs']['security.selinux'])
                                  .rstrip(b'\0').decode(),
                'inherit': False,
            }
            emit('vendor_dlkm', rel, act['payload'], meta)

    # dtbo 与 recovery 直接落到 firmware/images，make.sh 不需要任何处理
    images = os.path.join(repo, 'firmware', 'images')
    os.makedirs(images, exist_ok=True)

    dtbo = open(os.path.join(src, 'hardware', 'dtbo'), 'rb').read()
    put(os.path.join(images, 'dtbo.img'), dtbo)
    manifest['dtbo'] = {'sha256': sha256(dtbo), 'bytes': len(dtbo)}

    skyward = open(os.path.join(src, 'recovery', 'skyward-v4'), 'rb').read()
    footer = open(os.path.join(src, 'recovery', 'skyward-avb-footer'), 'rb').read()
    if len(footer) != 64:
        raise SystemExit('skyward-avb-footer 不是 64 字节')
    rec = bytearray(skyward)
    rec.extend(b'\0' * (RECOVERY_SIZE - len(skyward)))
    rec[RECOVERY_SIZE - 64:] = footer
    if sha256(bytes(rec)) != RECOVERY_SHA256:
        raise SystemExit('recovery.img 哈希不符')
    put(os.path.join(images, 'recovery.img'), bytes(rec))
    manifest['recovery'] = {'sha256': RECOVERY_SHA256, 'bytes': RECOVERY_SIZE}

    # 删除清单：制表符分隔，make.sh 直接 read 循环 rm
    with open(os.path.join(out, 'delete-manifest.txt'), 'w',
              encoding='utf-8', newline='\n') as f:
        for rel in manifest['delete']:
            f.write('vendor_dlkm\t%s\n' % rel)

    with open(os.path.join(out, 'manifest.json'), 'w',
              encoding='utf-8', newline='\n') as f:
        json.dump(manifest, f, indent=1, sort_keys=True, ensure_ascii=False)
        f.write('\n')

    print('files/kernel66:')
    for part in ('vendor', 'vendor_dlkm'):
        print('  %-12s %4d 项  %8.2f MiB'
              % (part, len(manifest['partitions'].get(part, {})),
                 bytes_written.get(part, 0) / 1048576))
    print('  待删除 vendor_dlkm  %4d 条' % len(manifest['delete']))
    if skipped:
        print('超过 100MiB，改由 make.sh 下载：')
        for part, rel, size in skipped:
            print('  %-8s %8.2f MiB  %s' % (part, size / 1048576, rel))
    print('firmware/images:')
    print('  dtbo.img      %8.2f MiB' % (len(dtbo) / 1048576))
    print('  recovery.img  %8.2f MiB' % (RECOVERY_SIZE / 1048576))
    return 0


if __name__ == '__main__':
    sys.exit(main())
