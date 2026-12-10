import subprocess
import sys
from pathlib import Path


def output(*args):
    return subprocess.check_output(args, text=True).splitlines()


def crcs(flag, module):
    return {name: crc for crc, name, *rest in
            (line.split() for line in output('modprobe', flag, module))}


def kcfi(module):
    return {fields[2]: int(fields[0], 16) for line in output('llvm-nm', module)
            if len(fields := line.split()) == 3 and fields[2].startswith('__kcfi_typeid_')}


previous, candidate, *symvers = sys.argv[1:]
assert crcs('--show-exports', candidate) == crcs('--show-exports', previous)
old_imports = crcs('--dump-modversions', previous)
imports = crcs('--dump-modversions', candidate)
assert all(imports.get(symbol) == crc for symbol, crc in old_imports.items())
known = {}
for source in symvers:
    for line in Path(source).read_text().splitlines():
        crc, name, *_ = line.split()
        known[name] = crc
assert all(known.get(symbol) == crc for symbol, crc in imports.items())
old_kcfi = kcfi(previous)
new_kcfi = kcfi(candidate)
assert old_kcfi and all(new_kcfi.get(name) == value for name, value in old_kcfi.items())
print(f'PASS exports {len(crcs("--show-exports", candidate))}, imports {len(imports)}, '
      f'original KCFI identifiers {len(old_kcfi)}')
print('New imports:', ', '.join(sorted(imports.keys() - old_imports.keys())) or 'none')
