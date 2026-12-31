#!/bin/bash
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bridge_dir=$(cd -- "$script_dir/.." && pwd)
usage='Usage: install.sh PROFILE_ROOT DEVICE_ROOT SYSTEM_ROOT IMAGE_CONFIG_ROOT DEVICE_NAME'
profile_root=${1:?$usage}
device_root=${2:?$usage}
system_root=${3:?$usage}
image_config_root=${4:?$usage}
device_name=${5:?$usage}
vendor_root="$device_root/vendor"
vendor_config_root="$device_root/config"

source "$script_dir/hci_profile.sh"
source "$script_dir/marble_audio.sh"

if [[ "$device_name" != marble ]]; then
  printf 'Bluetooth Audio marble integration does not support: %s\n' \
    "$device_name" >&2
  exit 1
fi
vendor_sdk=$(sed -n 's/^ro\.vendor\.build\.version\.sdk=//p' \
  "$vendor_root/build.prop" | tail -n 1)
if [[ "$vendor_sdk" != 32 ]]; then
  printf 'Bluetooth Audio integration requires vendor SDK 32, found: %s\n' \
    "${vendor_sdk:-missing}" >&2
  exit 1
fi

# Reject incomplete playback profiles before changing the image tree.
for required in \
  "$profile_root/firmware-update/bluetooth.img" \
  "$profile_root/system/etc/bluetooth/le_audio/audio_set_scenarios.marble.json"; do
  [[ -f "$required" ]] || { printf 'Missing LE playback profile: %s\n' "$required" >&2; exit 1; }
done

validate_hci_profile "$profile_root/vendor"
validate_hci_donor "$vendor_root"

(cd "$profile_root/vendor" && sha256sum -c ../marble-audio.sha256)

vintf_target="$vendor_root/etc/vintf/manifest/android.hardware.bluetooth.audio-service.marble.xml"

install -D -m 0755 \
  "$profile_root/vendor/bin/hw/android.hardware.bluetooth.audio-service.marble" \
  "$vendor_root/bin/hw/android.hardware.bluetooth.audio-service.marble"
install -D -m 0644 \
  "$profile_root/vendor/lib64/libbluetooth_audio_session.so" \
  "$vendor_root/lib64/libbluetooth_audio_session.so"
for file in "$audio_policy" "$audio_effects" "${audio_libraries[@]/#/lib64/}"; do
  install -D -m 0644 "$profile_root/vendor/$file" "$vendor_root/$file"
done
install -D -m 0644 \
  "$profile_root/vendor/lib64/hw/android.hardware.bluetooth.audio@2.1-impl.so" \
  "$vendor_root/lib64/hw/android.hardware.bluetooth.audio@2.1-impl.so"
for library in \
  libbluetooth_jni.marble.so \
  liblhdc.so \
  liblhdcBT_enc.so \
  liblhdcv5_native_patch.so; do
  install -D -m 0644 "$profile_root/system/lib64/$library" \
    "$system_root/lib64/$library"
done

install -D -m 0644 \
  "$bridge_dir/android.hardware.bluetooth.audio-service.marble.rc" \
  "$vendor_root/etc/init/android.hardware.bluetooth.audio-service.marble.rc"
install -D -m 0644 \
  "$bridge_dir/android.hardware.bluetooth.audio-service.marble.xml" \
  "$vintf_target"
install -D -m 0644 "$script_dir/bluetooth_audio_aidl_apex_patch.rc" \
  "$system_root/etc/init/bluetooth_audio_aidl_apex_patch.rc"
install -D -m 0644 \
  "$profile_root/system/etc/bluetooth/le_audio/audio_set_scenarios.marble.json" \
  "$system_root/etc/bluetooth/le_audio/audio_set_scenarios.marble.json"
install -D -m 0644 "$profile_root/firmware-update/bluetooth.img" \
  "$device_root/../firmware/images/bluetooth.img"

python3 "$script_dir/patch_vendor_sepolicy.py" \
  "$vendor_root/etc/selinux/vendor_sepolicy.cil" \
  "$script_dir/vendor.bluetooth-audio-aidl-bridge.cil" \
  "$vendor_root/etc/selinux" \
  "$device_root/odm/etc/selinux"

# marble loads the ukee SKU manifest; hwservicemanager only accepts the 2.1
# provider once it is declared there.
python3 "$script_dir/patch_vendor_manifest.py" \
  "$vendor_root/etc/vintf/manifest_ukee.xml"

set_build_property() {
  local file=$1
  local key=$2
  local value=$3
  if grep -q "^${key}=" "$file"; then
    sed -i "s|^${key}=.*|${key}=${value}|" "$file"
  else
    printf '\n%s=%s\n' "$key" "$value" >>"$file"
  fi
}

append_metadata() {
  local entry=$1
  local file=$2
  grep -qxF "$entry" "$file" || printf '%s\n' "$entry" >>"$file"
}

# AudioService reads these at startup. Leave the user's setting alone.
set_build_property "$system_root/build.prop" ro.audio.spatializer_enabled true
set_build_property "$system_root/build.prop" ro.audio.stereo_spatialization_binaural_enabled true

# aptX/aptX HD/LDAC go to the ADSP; the audio policy only lists those formats
# for offload, so SBC/AAC/LHDC/Opus stay on the software encoders.
set_build_property "$vendor_root/build.prop" \
  ro.bluetooth.a2dp_offload.supported true
# Xiaomi's stack may pick offload codecs from this list rather than the policy.
set_build_property "$vendor_root/build.prop" \
  persist.bluetooth.a2dp_offload.cap aptx-aptxhd-ldac
# marble's ADSP has no MIHC encoder, but the stack advertises MIHC anyway.
set_build_property "$system_root/build.prop" \
  persist.bluetooth.disable.mihc true
# LC3 runs on the host: the QTI provider has no LE Audio offload session.
set_build_property "$vendor_root/build.prop" \
  ro.bluetooth.leaudio_offload.supported false

append_metadata '/vendor/bin/hw/android\.hardware\.bluetooth\.audio-service\.marble u:object_r:hal_audio_default_exec:s0' \
  "$vendor_config_root/vendor_file_contexts"
append_metadata 'vendor/bin/hw/android.hardware.bluetooth.audio-service.marble 0 2000 0755' \
  "$vendor_config_root/vendor_fs_config"
append_metadata '/vendor/etc/init/android\.hardware\.bluetooth\.audio-service\.marble\.rc u:object_r:vendor_configs_file:s0' \
  "$vendor_config_root/vendor_file_contexts"
append_metadata 'vendor/etc/init/android.hardware.bluetooth.audio-service.marble.rc 0 0 0644' \
  "$vendor_config_root/vendor_fs_config"
append_metadata '/vendor/etc/vintf/manifest/android\.hardware\.bluetooth\.audio-service\.marble\.xml u:object_r:vendor_configs_file:s0' \
  "$vendor_config_root/vendor_file_contexts"
append_metadata 'vendor/etc/vintf/manifest/android.hardware.bluetooth.audio-service.marble.xml 0 0 0644' \
  "$vendor_config_root/vendor_fs_config"
append_metadata '/vendor/lib64/libbluetooth_audio_session\.so u:object_r:vendor_file:s0' \
  "$vendor_config_root/vendor_file_contexts"
append_metadata 'vendor/lib64/libbluetooth_audio_session.so 0 0 0644' \
  "$vendor_config_root/vendor_fs_config"
for library in "${audio_libraries[@]}"; do
  escaped=${library//./\\.}
  append_metadata "/vendor/lib64/$escaped u:object_r:vendor_file:s0" \
    "$vendor_config_root/vendor_file_contexts"
  append_metadata "vendor/lib64/$library 0 0 0644" "$vendor_config_root/vendor_fs_config"
done
append_metadata '/vendor/lib64/hw/android\.hardware\.bluetooth\.audio@2\.1-impl\.so u:object_r:vendor_file:s0' \
  "$vendor_config_root/vendor_file_contexts"
append_metadata 'vendor/lib64/hw/android.hardware.bluetooth.audio@2.1-impl.so 0 0 0644' \
  "$vendor_config_root/vendor_fs_config"

for library in \
  libbluetooth_jni.marble.so \
  liblhdc.so \
  liblhdcBT_enc.so \
  liblhdcv5_native_patch.so; do
  escaped=${library//./\\.}
  append_metadata "/system/system/lib64/$escaped u:object_r:system_lib_file:s0" \
    "$image_config_root/system_file_contexts"
  append_metadata "system/lib64/$library 0 0 0644" \
    "$image_config_root/system_fs_config"
done
append_metadata '/system/system/etc/bluetooth/le_audio/audio_set_scenarios\.marble\.json u:object_r:system_file:s0' \
  "$image_config_root/system_file_contexts"
for directory in etc/bluetooth etc/bluetooth/le_audio; do
  append_metadata "system/$directory 0 0 0755" "$image_config_root/system_fs_config"
done
append_metadata 'system/etc/bluetooth/le_audio/audio_set_scenarios.marble.json 0 0 0644' \
  "$image_config_root/system_fs_config"
append_metadata '/system/system/etc/init/bluetooth_audio_aidl_apex_patch\.rc u:object_r:system_file:s0' \
  "$image_config_root/system_file_contexts"
append_metadata 'system/etc/init/bluetooth_audio_aidl_apex_patch.rc 0 0 0644' \
  "$image_config_root/system_fs_config"

append_metadata '/vendor/lib64/hw/android\.hardware\.bluetooth@1\.0-impl-qti\.so u:object_r:vendor_file:s0' \
  "$vendor_config_root/vendor_file_contexts"
append_metadata '/vendor/lib64/android\.hardware\.bluetooth@1\.0-impl-qti\.so u:object_r:vendor_file:s0' \
  "$vendor_config_root/vendor_file_contexts"
append_metadata '/vendor/etc/vintf/manifest/android\.hardware\.bluetooth-marble\.xml u:object_r:vendor_configs_file:s0' \
  "$vendor_config_root/vendor_file_contexts"
append_metadata "vendor/$hci_front_path 0 0 0644" "$vendor_config_root/vendor_fs_config"
append_metadata "vendor/$hci_backend_path 0 0 0644" "$vendor_config_root/vendor_fs_config"
append_metadata "vendor/$hci_manifest_path 0 0 0644" "$vendor_config_root/vendor_fs_config"

# The stock service loads the front from hw/. Its backend must already be
# available in lib64 before publishing the AIDL instance in the manifest.
install_hci_file "$profile_root/vendor/$hci_backend_path" "$vendor_root/$hci_backend_path"
install_hci_file "$profile_root/vendor/$hci_front_path" "$vendor_root/$hci_front_path"
install_hci_file "$profile_root/vendor/$hci_manifest_path" "$vendor_root/$hci_manifest_path"

printf '%s\n' 'Bluetooth Audio AIDL ROM integration installed'
