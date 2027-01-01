#!/bin/bash
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bridge_dir=$(cd -- "$script_dir/.." && pwd)
usage='Usage: build_profile.sh ANDROID_NDK CARGO SEVEN_ZIP DEVICE_ROOT SYSTEM_ROOT OUTPUT_ROOT'
android_ndk=${1:?$usage}
cargo=${2:?$usage}
seven_zip=${3:?$usage}
device_root=${4:?$usage}
system_root=${5:?$usage}
output_root=${6:?$usage}
vendor_root="$device_root/vendor"
profile_root="$output_root/profile"
source_root="$output_root/sources"
work_root="$output_root/work"
binary_root="$work_root/output"
toolchain="$android_ndk/toolchains/llvm/prebuilt/linux-x86_64/bin"

source "$script_dir/hci_profile.sh"
source "$script_dir/marble_audio.sh"
validate_hci_donor "$vendor_root"
# install.sh can reapply an existing profile. Building a new one requires the
# original primary and policy, because the staged HAL has redirected imports.
if [[ -e "$vendor_root/lib64/hw/audio.primary.taro.stock.so" ]]; then
  echo 'Cannot rebuild the audio profile from an installed image. Extract the original vendor first.' >&2
  exit 1
fi

# The LHDC companion and the timestamp patch are both keyed to the Bluetooth
# library this ROM ships, so unpack it before either of them is produced.
apex_root="$work_root/bluetooth-apex"
mkdir -p -- "$apex_root"
"$seven_zip" x -y -bd -o"$apex_root" \
  "$system_root/apex/com.android.bt.apex" apex_payload.img >/dev/null
"$seven_zip" x -y -bd -o"$apex_root/root" \
  "$apex_root/apex_payload.img" lib64/libbluetooth_jni.so \
  etc/bluetooth/le_audio/audio_set_scenarios.json >/dev/null
stock_bluetooth_jni="$apex_root/root/lib64/libbluetooth_jni.so"

# Verify all LE playback hooks against the actual Bluetooth APEX donor.
python3 "$bridge_dir/lhdcv5_patch/derive_profile.py" \
  --require-le-audio --require-le-pcm --require-iso-credits --require-le-gatt-hold --require-le-mic \
  --output="$work_root/bluetooth-jni-profile.json" "$stock_bluetooth_jni"

stage_hci_profile "$bridge_dir/proprietary/marble/hci" "$profile_root/vendor"

fetch_archive() {
  local url=$1
  local destination=$2
  mkdir -p -- "$destination"
  curl --fail --location --silent --show-error --retry 3 "$url" | \
    tar -xz -C "$destination"
}

mkdir -p -- "$profile_root" "$source_root" "$binary_root"

# Pin the small Android 12L source slices used by the VNDK 32 vendor profile.
# Gitiles archives contain only the requested directory, without Git history.
fetch_archive \
  'https://android.googlesource.com/platform/prebuilts/vndk/v32/+archive/e1ba8043f8368220b412c18ee8392850ab009aae.tar.gz' \
  "$source_root/vndk32"
fetch_archive \
  'https://android.googlesource.com/platform/external/libcxx/+archive/55cdd8a9892c9faec91319944984daeb1579e84a/include.tar.gz' \
  "$source_root/libcxx/include"
fetch_archive \
  'https://android.googlesource.com/platform/hardware/interfaces/+archive/7fea2cf0a29212202cc31d9d8ec4c892f09d3c2d/bluetooth/audio/utils/session.tar.gz' \
  "$source_root/hardware-interfaces/bluetooth/audio/utils/session"
fetch_archive \
  'https://android.googlesource.com/platform/hardware/interfaces/+archive/7fea2cf0a29212202cc31d9d8ec4c892f09d3c2d/bluetooth/audio/2.1/default.tar.gz' \
  "$source_root/hardware-interfaces/bluetooth/audio/2.1/default"
fetch_archive \
  'https://android.googlesource.com/platform/hardware/libhardware/+archive/c142f2613ef9982d59dca254d7a625bdf595f70c/include.tar.gz' \
  "$source_root/libhardware/include"
fetch_archive \
  'https://android.googlesource.com/platform/system/media/+archive/612d1707ddd53b341512a8de9b3255c314e7c0b2/audio/include.tar.gz' \
  "$source_root/system-media/audio/include"
fetch_archive \
  'https://android.googlesource.com/platform/system/media/+archive/612d1707ddd53b341512a8de9b3255c314e7c0b2/audio_utils/include.tar.gz' \
  "$source_root/system-media/audio_utils/include"
fetch_archive \
  'https://android.googlesource.com/platform/system/bt/+archive/f8f00629d484c70309df83210afeaee321654587/audio_bluetooth_hw.tar.gz' \
  "$source_root/system-bt/audio_bluetooth_hw"
fetch_archive \
  'https://android.googlesource.com/platform/packages/modules/Bluetooth/+archive/c77db469de80f86660bc053bec4dee0c5d4b947c/system/audio/codecs/lhdcv5.tar.gz' \
  "$source_root/lhdcv5"

# Android's Cargo manifest omits the android_logger dependency supplied by
# Soong. Add the equivalent dependency and use the reviewed lockfile.
sed -i '/^\[dependencies\]$/a android_logger = "0.13.3"' \
  "$source_root/lhdcv5/Cargo.toml"
cp -f "$bridge_dir/lhdcv5_patch/Cargo.lock" \
  "$source_root/lhdcv5/Cargo.lock"
cargo_dir=$(dirname -- "$cargo")
export PATH="$cargo_dir:$PATH"
# Android's manifest pins [profile.release] opt-level = 0 because Soong ignores
# Cargo profiles and supplies its own flags. Building with Cargo inherits it and
# puts an unoptimised encoder in a 20 ms real-time path: 3.9 ms per tick against
# 0.47 ms at opt-level 3. LTO measured as no further gain.
#
# Declare the static library in the manifest instead of passing --crate-type
# after `cargo rustc --`: newer Cargo releases stopped forwarding that extra
# argument to rustc, which silently produced only an rlib and left the archive
# path below missing. The manifest is the supported way to request it.
lhdcv5_toml="$source_root/lhdcv5/Cargo.toml"
python3 - "$lhdcv5_toml" <<'PY'
import sys

path = sys.argv[1]
lines = open(path, encoding='utf-8').read().splitlines()
wanted = 'crate-type = ["staticlib"]'

# Locate the [lib] section header and the extent of its body.
start = None
for index, line in enumerate(lines):
    if line.strip() == '[lib]':
        start = index
        break

if start is None:
    lines = ['[lib]', wanted, ''] + lines
else:
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith('['):
            end = index
            break
    replaced = False
    for index in range(start + 1, end):
        if lines[index].lstrip().startswith('crate-type'):
            lines[index] = wanted
            replaced = True
            break
    if not replaced:
        # Append after the last non-blank line of the body so the new key stays
        # inside [lib] and does not drift past a trailing blank line.
        insert_at = end
        while insert_at > start + 1 and not lines[insert_at - 1].strip():
            insert_at -= 1
        lines.insert(insert_at, wanted)

with open(path, 'w', encoding='utf-8', newline='\n') as handle:
    handle.write('\n'.join(lines) + '\n')

# Read the file back and confirm the declaration is in the [lib] body.
lines = open(path, encoding='utf-8').read().splitlines()
start = lines.index('[lib]')
body = []
for line in lines[start + 1:]:
    if line.lstrip().startswith('['):
        break
    body.append(line)
if wanted not in [line.strip() for line in body]:
    sys.exit('failed to declare the staticlib crate type in %s' % path)
PY
CARGO_PROFILE_RELEASE_OPT_LEVEL=3 \
CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$toolchain/aarch64-linux-android31-clang" \
CARGO_TARGET_AARCH64_LINUX_ANDROID_AR="$toolchain/llvm-ar" \
RUSTFLAGS='-C panic=abort' \
  "$cargo" build \
    --manifest-path "$lhdcv5_toml" \
    --locked --target aarch64-linux-android --release --lib
lhdcv5_archive="$source_root/lhdcv5/target/aarch64-linux-android/release/liblhdcv5.a"
if [ ! -f "$lhdcv5_archive" ]; then
  # Cargo has kept this archive in deps/ across releases; accept whichever
  # location the running version produces.
  lhdcv5_archive="$source_root/lhdcv5/target/aarch64-linux-android/release/deps/liblhdcv5.a"
fi
if [ ! -f "$lhdcv5_archive" ]; then
  echo "cargo produced no liblhdcv5.a under $source_root/lhdcv5/target" >&2
  exit 1
fi

bridge_output="$binary_root/android.hardware.bluetooth.audio-service.marble"
bash "$bridge_dir/build.sh" \
  "$android_ndk" "$source_root/vndk32" "$source_root/libcxx" \
  "$bridge_output"
install -D -m 0755 "$bridge_output" \
  "$profile_root/vendor/bin/hw/android.hardware.bluetooth.audio-service.marble"

python3 "$script_dir/patch_le_playback.py" scenario \
  "$apex_root/root/etc/bluetooth/le_audio/audio_set_scenarios.json" \
  "$profile_root/system/etc/bluetooth/le_audio/audio_set_scenarios.marble.json"
# bt_firmware is a separate read-only FAT partition, not part of vendor.img.
# Patch the packaged image, preserving every byte except the two ISO counts.
python3 "$script_dir/patch_le_playback.py" firmware "$seven_zip" \
  "$device_root/../firmware/images/bluetooth.img" \
  "$profile_root/firmware-update/bluetooth.img"

LE_MIC_PAIR=1 bash "$bridge_dir/lhdcv5_patch/build.sh" \
  "$android_ndk" "$lhdcv5_archive" "$binary_root" "$stock_bluetooth_jni"
install -D -m 0644 "$binary_root/liblhdcv5_native_patch.so" \
  "$profile_root/system/lib64/liblhdcv5_native_patch.so"

session_output="$binary_root/libbluetooth_audio_session.so"
bash "$bridge_dir/session_192_patch/build.sh" capture \
  "$android_ndk" \
  "$source_root/vndk32" \
  "$source_root/libcxx" \
  "$source_root/hardware-interfaces" \
  "$bridge_dir/generated/aosp" \
  "$source_root/libhardware" \
  "$source_root/system-media" \
  "$vendor_root/lib64" \
  "$session_output"
install -D -m 0644 "$session_output" \
  "$profile_root/vendor/lib64/libbluetooth_audio_session.so"

hal_link_root="$work_root/vendor-lib64"
mkdir -p -- "$hal_link_root"
for library in \
  android.hardware.audio.common@5.0.so \
  android.hardware.bluetooth.audio@2.0.so \
  android.hardware.bluetooth.audio@2.1.so \
  android.hidl.safe_union@1.0.so; do
  ln -s "$vendor_root/lib64/$library" "$hal_link_root/$library"
done
ln -s "$session_output" "$hal_link_root/libbluetooth_audio_session.so"
# The HAL must compile against the same per-session capture contract as the
# session library. Keep the pinned source tree untouched for other builders.
hal_interfaces_root="$work_root/capture-interfaces"
mkdir -p -- "$hal_interfaces_root/bluetooth/audio/utils"
cp -a "$session_output.work/session" \
  "$hal_interfaces_root/bluetooth/audio/utils/"
hal_output="$binary_root/audio.bluetooth.default.so"
bash "$bridge_dir/audio_hal_stale_port_patch/build.sh" capture \
  "$android_ndk" \
  "$source_root/vndk32" \
  "$source_root/libcxx" \
  "$source_root/system-bt" \
  "$hal_interfaces_root" \
  "$bridge_dir/generated/aosp" \
  "$source_root/libhardware" \
  "$source_root/system-media" \
  "$hal_link_root" \
  "$hal_output"
python3 "$bridge_dir/capture_metadata/audit.py" "$android_ndk" \
  "$vendor_root/lib64/libbluetooth_audio_session.so" \
  "$vendor_root/lib64/hw/audio.bluetooth.default.so" \
  "$session_output" "$hal_output" "$bridge_output"

stage_marble_audio "$android_ndk" "$source_root/vndk32/arm64/include" \
  "$vendor_root" "$hal_output" "$work_root" "$profile_root/vendor"

# The audio HAL service registers this in place of the stock 2.0 provider;
# it also serves the LE Audio software sessions.
provider_output="$binary_root/android.hardware.bluetooth.audio@2.1-impl.so"
bash "$bridge_dir/provider_2_1/build.sh" \
  "$android_ndk" \
  "$source_root/vndk32" \
  "$source_root/libcxx" \
  "$source_root/hardware-interfaces" \
  "$source_root/libhardware" \
  "$source_root/system-media" \
  "$hal_link_root" \
  "$provider_output"
bash "$bridge_dir/provider_2_1/audit.sh" \
  "$android_ndk" "$source_root/vndk32" "$hal_link_root" "$provider_output"
install -D -m 0644 "$provider_output" \
  "$profile_root/vendor/lib64/hw/android.hardware.bluetooth.audio@2.1-impl.so"

export AARCH64_CLANG="$toolchain/aarch64-linux-android31-clang"
export LD_LLD="$toolchain/ld.lld"
export LLVM_OBJCOPY="$toolchain/llvm-objcopy"
export LLVM_READELF="$toolchain/llvm-readelf"
bash "$bridge_dir/lhdcv5_patch/patch_bluetooth_jni.sh" \
  "$stock_bluetooth_jni" \
  "$profile_root/system/lib64/libbluetooth_jni.marble.so"
bash "$bridge_dir/lhdcv5_patch/patch_legacy_core.sh" \
  "$bridge_dir/proprietary/marble/liblhdc.so" \
  "$profile_root/system/lib64/liblhdc.so"
bash "$bridge_dir/lhdcv5_patch/patch_legacy_encoder.sh" \
  "$bridge_dir/proprietary/marble/liblhdcBT_enc.so" \
  "$profile_root/system/lib64/liblhdcBT_enc.so"

printf 'Built Bluetooth Audio ROM profile: %s\n' "$profile_root"
