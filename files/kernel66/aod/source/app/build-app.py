import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile


def run(*args):
    subprocess.run([str(a) for a in args], check=True)


root = Path(__file__).resolve().parent
release = root.parent
sdk = Path(sys.argv[1]).resolve()
tools = sdk / 'build-tools' / '36.0.0'
suffix = '.exe' if os.name == 'nt' else ''
platform = sdk / 'platforms' / 'android-35' / 'android.jar'
manifest = root / 'AndroidManifest.xml'
sources = sorted((root / 'src').rglob('*.java'))
tests = sorted((root / 'test').rglob('*.java'))
capture = root / 'test/lux-replay.txt'
with tempfile.TemporaryDirectory(prefix='marble-aod-app-') as tmp:
    temporary = Path(tmp)
    host = temporary / 'host'
    classes = temporary / 'classes'
    host.mkdir()
    classes.mkdir()
    run('javac', '--release', '17', '-Xlint:all', '-Werror', '-d', host,
        *(path for path in sources if path.name in ('LightBands.java', 'PanelBackend.java', 'RampWindow.java')), *tests)
    run('java', '-cp', host, 'org.zeroarch.marble.aod.OfflineTest', capture)
    run('javac', '--release', '17', '-Xlint:all,-classfile', '-Werror', '-cp', platform,
        '-d', classes, *sources)
    dex = temporary / 'classes.zip'
    run('java', '-cp', tools / 'lib/d8.jar', 'com.android.tools.r8.D8', '--min-api', '33',
        '--lib', platform, '--output', dex, *sorted(classes.rglob('*.class')))
    unaligned = temporary / 'res.apk'
    aapt2 = tools / f'aapt2{suffix}'
    run(aapt2, 'link', '-I', platform, '--manifest', manifest, '-o', unaligned)
    with ZipFile(dex) as compiled, ZipFile(unaligned, 'a') as apk:
        apk.writestr('classes.dex', compiled.read('classes.dex'))
    aligned = temporary / 'aligned.apk'
    zipalign = tools / f'zipalign{suffix}'
    run(zipalign, '4', unaligned, aligned)
    run(zipalign, '-c', '4', aligned)
    with ZipFile(aligned) as apk:
        if apk.testzip() is not None or not apk.read('classes.dex').startswith(b'dex\n'):
            sys.exit('Invalid aligned APK')
    run(aapt2, 'dump', 'badging', aligned)
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else release / 'MarbleAodAls-v5-unsigned.apk'
    output.write_bytes(aligned.read_bytes())
