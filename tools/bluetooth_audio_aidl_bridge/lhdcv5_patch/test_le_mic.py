"""Exercise the dual microphone timestamp branch without a phone."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from derive_profile import CIS_EVENT, Elf, as_header, as_shell, derive, derive_le_mic


class MicTest(unittest.TestCase):
    def test_frame_clock(self):
        compiler = shutil.which('c++')
        if not compiler:
            self.skipTest('no C++ compiler')
        source = r'''
#include "le_mic.h"
#include <cassert>
#include <initializer_list>
using le_mic::SameFrame;
static_assert(SameFrame(1, 1));
static_assert(SameFrame(1, 1001) && SameFrame(1001, 1));
static_assert(!SameFrame(1002, 1) && !SameFrame(1, 1002));
static_assert(SameFrame(200, UINT32_MAX - 539));
static_assert(!SameFrame(200, UINT32_MAX - 800));
int main() {
  hook::Context ctx{};
  for (uint32_t period : {7500u, 10000u}) {
    for (uint32_t i = 0; i < 6000; ++i) {
      uint32_t time = 0xffff0000u + i * period;
      ctx.x[22] = time;
      ctx.x[9] = time - 740u;
      assert(le_mic::SelectFrame(&ctx) == hook::kContinue0);
      ctx.x[9] += period;
      assert(le_mic::SelectFrame(&ctx) == hook::kContinue1);
    }
  }
}
'''
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'pair'
            subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-I', str(Path(__file__).parent),
                            '-x', 'c++', '-', '-o', output], input=source, text=True, check=True)
            subprocess.run([output], check=True)

    def test_verified_site_and_rejection(self):
        path = os.environ.get('STOCK_LIBBLUETOOTH_JNI')
        if not path:
            self.skipTest('stock fixture unavailable')
        elf = Elf(Path(path).read_bytes(), path)
        symbols = elf.function_symbols()
        profile = derive(path)
        mic = profile['le_mic']
        self.assertIsNotNone(mic)
        site = mic['site']
        compare, branch = struct.unpack('<II', elf.virtual_range(site - 4, 8))
        self.assertEqual(compare, 0x6b0902df)  # cmp w22, w9
        self.assertEqual(branch, mic['original'])
        self.assertEqual(branch & 0xff00001f, 0x54000001)  # b.ne
        self.assertEqual(site + ((branch >> 5) & 0x7ffff) * 4, mic['mismatch'])
        self.assertIn('le_mic_site=' + hex(site), as_shell(profile))
        self.assertIn('kLeMicSite = ' + hex(site), as_header(profile))
        text = elf.section('.text')
        for offset in (0x560, 0x710, 0x71c, 0x720, 0x76c, 0x850, 0x884):
            data = bytearray(elf.data)
            data[text['offset'] + symbols[CIS_EVENT][0] + offset - text['addr']] ^= 1
            self.assertIsNone(derive_le_mic(Elf(bytes(data), path), symbols), hex(offset))
        del symbols[CIS_EVENT]
        self.assertIsNone(derive_le_mic(elf, symbols))
        profile['le_mic'] = None
        self.assertNotIn('le_mic_site=', as_shell(profile))
        self.assertIn('kLeMicSite = 0x0', as_header(profile))
