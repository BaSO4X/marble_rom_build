import hashlib
import json
from pathlib import Path
import subprocess
import sys


here = Path(__file__).resolve().parent
kernel, out, qcom, clang = map(Path, sys.argv[1:])
roots = {'kernel-out': out, 'qcom/opensource': qcom, 'clang/bin': clang}
lock = json.loads((here / 'upstream-lock.json').read_text())
expected_commit = lock['sources']['kernel']['revision']
head = subprocess.check_output(['git', '-C', str(kernel), 'rev-parse', 'HEAD'], text=True).strip()
if head != expected_commit:
    sys.exit(f'Kernel source HEAD {head} differs from {expected_commit}')
if (out / 'include/config/kernel.release').read_text().strip() != lock['kernel_release']:
    sys.exit('Kernel build release does not match the target ROM')
for name, expected in json.loads((here / 'base/build-inputs.json').read_text()).items():
    prefix = next(prefix for prefix in roots if name.startswith(prefix + '/'))
    path = roots[prefix] / name[len(prefix) + 1:]
    with path.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != expected:
        sys.exit(f'Unexpected SHA-256 for {name}: {actual}')
print('PASS pinned kernel revision, release, build inputs and Clang binary')
