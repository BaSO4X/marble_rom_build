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
exports = crcs('--show-exports', candidate)
if not exports or exports != crcs('--show-exports', previous):
    sys.exit('Export CRCs differ from the baseline')
old_imports = crcs('--dump-modversions', previous)
imports = crcs('--dump-modversions', candidate)
if not old_imports or any(imports.get(symbol) != crc for symbol, crc in old_imports.items()):
    sys.exit('Baseline import CRCs are missing or changed')
known = {}
for source in symvers:
    for line in Path(source).read_text().splitlines():
        crc, name, *_ = line.split()
        if name in known and known[name] != crc:
            sys.exit(f'Conflicting symbol CRCs: {name}')
        known[name] = crc
for symbol, crc in imports.items():
    if known.get(symbol) != crc:
        sys.exit(f'Unknown or mismatched target symbol CRC: {symbol}')
old_kcfi = kcfi(previous)
new_kcfi = kcfi(candidate)
if not old_kcfi or any(new_kcfi.get(name) != value for name, value in old_kcfi.items()):
    sys.exit('Baseline KCFI identifiers are missing or changed')
print(f'PASS exports {len(exports)}, imports {len(imports)}, '
      f'original KCFI identifiers {len(old_kcfi)}')
print('New imports:', ', '.join(sorted(imports.keys() - old_imports.keys())) or 'none')
