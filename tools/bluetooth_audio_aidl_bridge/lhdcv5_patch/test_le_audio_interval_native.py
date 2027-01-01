#!/usr/bin/env python3
"""Compile/run handlers with both original and structurally moved profile ABIs."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from derive_profile import as_header, derive_le_audio
from test_le_audio_interval import FIXTURE, FixtureElf, rename_registers, word_at
import struct


class LeAudioNativeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiler = shutil.which('c++') or shutil.which('g++')
        if not cls.compiler:
            raise unittest.SkipTest('host C++ compiler is unavailable')

    def run_profile(self, data):
        elf = FixtureElf(data)
        le = derive_le_audio(elf, elf.text)
        self.assertIsNotNone(le)
        profile = dict(library='synthetic ABI', sha256='test', build_id='01',
                       copy_out_ota_codec_config_va=0, lhdcv5_encoder_table_va=0,
                       lhdcv3_encoder_table_va=0, le_audio=le, iso_credits=None)
        reference = []
        for direction in ('encoder', 'decoder'):
            layout = le[direction + '_layout']
            reference.append(','.join(str(layout[field]) for field in (
                'channels', 'sample_rate', 'bits_per_sample', 'data_interval_us',
                'client_register', 'format_register', 'interval_register')))
        source = r'''
#include "le_audio_interval.h"
#include <cassert>
#include <cstring>

using Handler = uint64_t (*)(hook::Context*);
void exercise(Handler handler, const le_audio::Layout& l) {
  alignas(8) uint8_t client[0x1000]{};
  hook::Context c{};
  const uint8_t channels = 2, depth = 16;
  const uint32_t rate = 48000, interval = 7500;
  const uint64_t sentinel = 0x12345678abcdef00ULL;
  auto fill = [&]() {
    std::memcpy(client+l.channels, &channels, 1);
    std::memcpy(client+l.sample_rate, &rate, 4);
    std::memcpy(client+l.bits_per_sample, &depth, 1);
    std::memcpy(client+l.data_interval_us, &interval, 4);
    c = {};
    for (unsigned i=0;i<31;++i) c.x[i]=0x1111000000000000ULL+i;
    c.x[l.client_register] = reinterpret_cast<uintptr_t>(client);
    c.x[l.interval_register] = sentinel;
    c.nzcv = 0xf0000000;
  };
  const uint32_t formats[] = {0, 6, 1, 5, 7, 0xff, 0x80000000U, 0xffffffffU};
  const uint64_t flags[] = {0x80000000, 0x60000000, 0x80000000, 0x80000000,
                            0x20000000, 0x20000000, 0x30000000, 0xa0000000};
  for (unsigned n=0;n<sizeof(formats)/sizeof(formats[0]);++n) {
    fill();
    c.x[l.format_register] = formats[n];
    const hook::Context before = c;
    const auto result = handler(&c);
    assert(result == (formats[n] == 0 ? 0U : formats[n] == 6 ? 1U : 2U));
    assert(c.nzcv == flags[n]);
    assert(c.x[l.interval_register] == (formats[n] == 0 ? interval : sentinel));
    for (unsigned i=0;i<31;++i)
      if (i!=l.interval_register) assert(c.x[i] == before.x[i]);
    assert(std::memcmp(c.vector, before.vector, sizeof(c.vector))==0);
  }
  const uint32_t offsets[] = {l.channels,l.sample_rate,l.bits_per_sample,l.data_interval_us};
  const unsigned widths[] = {1,4,1,4};
  for (unsigned i=0;i<4;++i) {
    fill();
    c.x[l.format_register]=0;
    std::memset(client+offsets[i],0,widths[i]);
    assert(handler(&c)==2);
    assert(c.x[l.interval_register]==sentinel);
    assert(c.nzcv==0x80000000);
  }
}
int main() {
  exercise(le_audio_encoder_interval, le_audio::Layout{ENCODER_LAYOUT});
  exercise(le_audio_decoder_interval, le_audio::Layout{DECODER_LAYOUT});
}
'''.replace('ENCODER_LAYOUT', reference[0]).replace('DECODER_LAYOUT', reference[1])
        directory = Path(__file__).parent
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / 'bluetooth_jni_profile.h').write_text(as_header(profile))
            (output / 'exercise.cpp').write_text(source)
            executable = output / 'exercise'
            compiled = subprocess.run([self.compiler, '-std=c++17', '-O2', '-Wall', '-Wextra',
                                       '-Werror', '-I'+str(output), '-I'+str(directory),
                                       str(output / 'exercise.cpp'), str(directory / 'le_audio_interval.cpp'),
                                       '-o', str(executable)], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            executed = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(executed.returncode, 0, executed.stdout + executed.stderr)

    def test_optional_lhdc_only_header_still_compiles(self):
        profile = dict(library='unsupported', sha256='test', build_id='01',
                       copy_out_ota_codec_config_va=0, lhdcv5_encoder_table_va=0,
                       lhdcv3_encoder_table_va=0, le_audio=None, iso_credits=None)
        header = as_header(profile)
        self.assertIn('kLeAudioIntervalSupported = false', header)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / 'bluetooth_jni_profile.h').write_text(header)
            result = subprocess.run([self.compiler, '-std=c++17', '-Wall', '-Wextra',
                                     '-Werror', '-fsyntax-only', '-I'+str(output),
                                     str(Path(__file__).with_name('le_audio_interval.cpp'))],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_original_abi_handlers(self):
        self.run_profile(FIXTURE)

    def test_changed_layout_and_register_abi_handlers(self):
        data = bytearray(rename_registers(FIXTURE, {19:22, 8:12, 20:23}))
        sizes = {0x39400000:1, 0x79400000:2, 0xB9400000:4}
        for offset in range(0,len(data),4):
            word = word_at(data,offset)
            size = sizes.get(word & 0xFFC00000)
            if size and (word>>5)&31 == 22:
                struct.pack_into('<I',data,offset,word+((0x40//size)<<10))
        self.run_profile(bytes(data))


if __name__ == '__main__':
    unittest.main()
