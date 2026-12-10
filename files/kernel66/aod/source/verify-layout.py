import re
import subprocess
import sys


def layout(base, module, name):
    text = subprocess.check_output(['pahole', '--btf_base', base, '-F', 'btf', '-C', name, module],
                                   text=True)
    members = dict((key, (int(offset), int(size))) for key, offset, size in
                   re.findall(r'\b(\w+)(?:\[\d+\])?;\s*/\*\s*(\d+)\s+(\d+)\s*\*/', text))
    size = int(re.search(r'/\* size: (\d+),', text)[1])
    assert members, name
    return size, members


base, previous, candidate = sys.argv[1:]
for name in ('dsi_panel_mi', 'dsi_panel', 'sde_connector'):
    old_size, old = layout(base, previous, name)
    new_size, new = layout(base, candidate, name)
    assert old_size == new_size, (name, old_size, new_size)
    assert all(new.get(member) == loc for member, loc in old.items()), name
    print(f'PASS {name}: {old_size} bytes, {len(old)} existing member offsets preserved')
    if name == 'dsi_panel_mi':
        print('New fields in prior padding:', {k: new[k] for k in new.keys() - old.keys()})
