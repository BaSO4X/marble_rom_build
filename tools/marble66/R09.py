"""Check the paired 6.6 kernel, modules and Millet clients. Never apply to Android 5.10."""
from pathlib import Path
import sys

def main(images,variant):
    if variant == '510':
        return
    if variant != 'marble-165':
        raise ValueError(variant)
    root=Path(images).resolve(strict=True)
    target=root/'mi_ext/etc/build.prop'
    stock=root/'product/etc/build.prop'
    for path in (target,stock):
        if path.resolve(strict=True)!=path or path.stat().st_nlink!=1 or not path.is_file():
            raise ValueError('unsafe path')
    old=b'ro.millet.netlink=30'
    new=b'ro.millet.netlink=31'
    def declarations(data):
        return [s.strip() for s in data.splitlines() if s.strip().split(b'=',1)[0].rstrip()==b'ro.millet.netlink']
    data=target.read_bytes()
    if declarations(stock.read_bytes())!=[new] or declarations(data) not in ([old],[new]):
        raise ValueError('unexpected Millet endpoints')
    if declarations(data)==[new]:
        return
    if data.count(b'\n'+old+b'\n')!=1:
        raise ValueError('noncanonical property')
    target.write_bytes(data.replace(b'\n'+old+b'\n',b'\n'+new+b'\n'))

def paired(images):
    from hashlib import file_digest
    import json
    root=Path(images).resolve(strict=True)
    fw=root.parent/'firmware/images'
    meta=json.loads((root.parent/'files/kernel66/millet-pair.json').read_bytes())
    if meta['proto']!=31 or len(meta['modules'])!=441:
        raise ValueError('unpaired Millet payload')
    def sha(p):
        if p.resolve(strict=True)!=p or not p.is_file():
            raise ValueError('invalid input path')
        with p.open('rb') as f:
            return file_digest(f,'sha256').hexdigest()
    for name in ['boot','vendor_boot','dtbo']:
        if sha(fw/(name+'.img'))!=meta[name]:
            raise ValueError('unexpected '+name)
    actual={p.name:sha(p) for p in (root/'vendor_dlkm/lib/modules').glob('*.ko')}
    if actual!=meta['modules']:
        raise ValueError('mixed module set')
    for key in ['system_ext/bin/millet_monitor', *('system_ext/'+abi+'/'+lib for abi in ('lib','lib64') for lib in ('libmillet_comm.so','libmiui_service.so'))]:
        if sha(root/key)!=meta[key]:
            raise ValueError('review '+key)

if __name__=='__main__':
    if sys.argv[2]=='marble-165':
        paired(sys.argv[1])
    main(*sys.argv[1:])
