#!/usr/bin/env bash
# Build against the hardware vendor pair without changing the donor.
set -euo pipefail
if (( $# != 5 )); then
  echo 'Usage: build.sh NDK VNDK32_INCLUDE STOCK_AUDIO_PRIMARY_TARO_SO LIBAR_PAL_SO NEW_OUTPUT_DIR' >&2
  exit 2
fi
bin=$(realpath "$1")/toolchains/llvm/prebuilt/linux-x86_64/bin
inc=$(realpath "$2")
stock=$(realpath "$3")
# This is the hardware vendor ABI, independent of the Android system donor.
echo "a66b237224c0a24ea8e266318a6d82c89c16be1dcebd6c2109dd073836ee2e96  $stock" | sha256sum -c -
pal=$(realpath "$4")
echo "66f0fd2fe34ff5c9b7c49f220f9ddfb22db48dc25d08be9c5ddd20cc2dcc207d  $pal" | sha256sum -c -
mkdir "$5"
out=$(realpath "$5")
cd "$(dirname "$0")"
# Give the vendor-only flag a real enum value without changing the platform SDK.
cp -r "$inc/system/media/audio/include/system" "$out/"
python3 - "$out/system/audio-hal-enums.h" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
s = p.read_text()
site = '    AUDIO_OUTPUT_FLAG_LIST_DEF(AUDIO_DEFINE_ENUM_SYMBOL_V)'
if s.count(site) != 1:
    raise SystemExit('unexpected VNDK output flag declaration')
p.write_text(s.replace(site, site + '\n    MARBLE_VOICE_MUSIC = 0x80000000u,'))
PY
flags=(-std=c++17 -Wall -Wextra -Werror -Wno-missing-field-initializers -pthread
  -isystem "$out" -isystem "$inc/hardware/libhardware/include"
  -isystem "$inc/system/core/libcutils/include" -isystem "$inc/system/core/libsystem/include")
"$bin/clang++" --target=x86_64-linux-gnu --gcc-toolchain=/usr "${flags[@]}" -O1 \
  -fsanitize=address,undefined -fno-sanitize-recover=all -c test_adapter.cpp -o "$out/test.o"
c++ -pthread -fsanitize=address,undefined "$out/test.o" -o "$out/test"
"$out/test"
mkdir "$out/hw"
build() {
  local dest=$1
  shift
  "$bin/aarch64-linux-android31-clang++" "${flags[@]}" -fPIC -shared -static-libstdc++ \
    -O2 -fno-exceptions -fno-rtti -fvisibility=hidden -flto=thin -fsanitize=cfi \
    -fsanitize-cfi-cross-dso -mbranch-protection=standard -Wl,-z,relro,-z,now,-z,defs \
    -Wl,--exclude-libs,ALL -Wl,-soname,"${dest##*/}" "$@" -o "$out/$dest"
  "$bin/llvm-nm" -D "$out/$dest" | grep ' T __cfi_check$'
}
build libmc-pal.so adapter.cpp "$pal" -llog
# Keep the original layout, including CFI, packed relocations and code. Redirect
# three undefined imports to the result observer; it depends on the real PAL.
python3 - "$stock" "$out/hw/audio.primary.taro.stock.so" <<'PY'
from pathlib import Path
import sys
src, dest = map(Path, sys.argv[1:])
image = src.read_bytes()
for name in (b'libar-pal.so', b'pal_stream_read', b'pal_stream_write', b'pal_stream_set_device'):
    old = b'\0' + name + b'\0'
    new = old.replace(b'libar-', b'libmc-').replace(b'pal_stream_', b'sim_stream_')
    if image.count(old) != 1 or len(old) != len(new):
        raise SystemExit('ambiguous vendor import')
    image = image.replace(old, new)
dest.write_bytes(image)
PY
"$bin/llvm-readelf" -d "$out/libmc-pal.so" | grep -F '[libar-pal.so]'
"$bin/llvm-readelf" -d "$out/hw/audio.primary.taro.stock.so" | grep -F '[libmc-pal.so]'
for symbol in sim_stream_set_device sim_stream_read sim_stream_write; do
  "$bin/llvm-nm" -D "$out/hw/audio.primary.taro.stock.so" | grep " U $symbol$"
  "$bin/llvm-nm" -D "$out/libmc-pal.so" | grep " T $symbol$"
done
for kind in primary.taro bluetooth.default; do
  bt=0
  if [[ $kind == bluetooth.default ]]; then bt=1; fi
  build "hw/audio.$kind.so" module.cpp -DIS_BT=$bt \
    -DSTOCK_MODULE="\"/vendor/lib64/hw/audio.$kind.stock.so\"" -L"$out" -lmc-pal -ldl
  "$bin/llvm-nm" -D "$out/hw/audio.$kind.so" | grep ' D HMI$'
done
