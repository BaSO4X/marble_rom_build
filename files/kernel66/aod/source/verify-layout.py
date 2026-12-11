import re
import subprocess
import sys


def layout(base, module, name):
    text = subprocess.check_output(['pahole', '--btf_base', base, '-F', 'btf', '-C', name, module],
                                   text=True)
    members = dict((key, (int(offset), int(size))) for key, offset, size in
                   re.findall(r'\b(\w+)(?:\[\d+\])?;\s*/\*\s*(\d+)\s+(\d+)\s*\*/', text))
    size = int(re.search(r'/\* size: (\d+),', text)[1])
    if not members:
        sys.exit(f'No BTF member offsets for {name} in {module}')
    return size, members


base, previous, candidate = sys.argv[1:]
for name in ('dsi_panel_mi', 'dsi_panel', 'sde_connector'):
    old_size, old = layout(base, previous, name)
    new_size, new = layout(base, candidate, name)
    if old_size != new_size:
        sys.exit(f'BTF size changed for {name}: {old_size} -> {new_size}')
    for member, loc in old.items():
        if new.get(member) != loc:
            sys.exit(f'BTF layout changed for {name}.{member}: {loc} -> {new.get(member)}')
    print(f'PASS {name}: {old_size} bytes, {len(old)} existing member offsets preserved')
    if name == 'dsi_panel_mi':
        print('New fields in prior padding:', {k: new[k] for k in new.keys() - old.keys()})
