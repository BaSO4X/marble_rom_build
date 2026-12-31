#!/bin/bash
set -euo pipefail

usage='Usage: audit.sh ANDROID_NDK VNDK32_ROOT DEVICE_LIBRARY_DIR PROVIDER'
android_ndk=${1:?$usage}
vndk_root=${2:?$usage}
device_library_dir=${3:?$usage}
provider=${4:?$usage}
toolchain="$android_ndk/toolchains/llvm/prebuilt/linux-x86_64/bin"
readelf="$toolchain/llvm-readelf"
nm="$toolchain/llvm-nm"
vndk_libs="$vndk_root/arm64/arch-arm64-armv8-a/shared"
ndk_sysroot="$toolchain/../sysroot/usr/lib/aarch64-linux-android/32"

for tool in "$readelf" "$nm"; do
  if [[ ! -x "$tool" ]]; then
    printf 'Required Android tool is missing: %s\n' "$tool" >&2
    exit 1
  fi
done
if [[ ! -f "$provider" ]]; then
  printf 'Provider is missing: %s\n' "$provider" >&2
  exit 1
fi

temp_dir=$(mktemp -d)
trap 'rm -rf -- "$temp_dir"' EXIT

# Every symbol the provider imports must be exported by one of the libraries it
# will load on the device; a miss here would only surface as a dlopen failure.
: > "$temp_dir/available"
while IFS= read -r library; do
  candidates=(
    "$device_library_dir/$library"
    "$vndk_libs/vndk-sp/$library"
    "$vndk_libs/vndk-core/$library"
    "$vndk_libs/llndk-stub/$library"
    "$ndk_sysroot/$library"
  )
  found=
  for candidate in "${candidates[@]}"; do
    if [[ -f "$candidate" ]]; then
      found=$candidate
      break
    fi
  done
  if [[ -z "$found" ]]; then
    printf 'Provider dependency cannot be resolved: %s\n' "$library" >&2
    exit 1
  fi
  "$nm" -D --defined-only --format=posix "$found" | cut -d' ' -f1 |
    sed 's/@.*$//' >> "$temp_dir/available"
done < <("$readelf" -d "$provider" |
  sed -n 's/.*Shared library: \[\([^]]*\)\].*/\1/p')
sort -u -o "$temp_dir/available" "$temp_dir/available"

"$nm" -D --undefined-only --format=posix "$provider" | cut -d' ' -f1 |
  sed 's/@.*$//' | sort -u > "$temp_dir/required"
comm -23 "$temp_dir/required" "$temp_dir/available" > "$temp_dir/missing"
if [[ -s "$temp_dir/missing" ]]; then
  printf '%s\n' 'Provider imports symbols no dependency exports:' >&2
  cat "$temp_dir/missing" >&2
  exit 1
fi

sha256sum "$provider"
printf '%s\n' 'Bluetooth Audio 2.1 provider audit passed'
