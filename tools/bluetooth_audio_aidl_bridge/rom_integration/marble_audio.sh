# Paths are relative to the extracted marble vendor partition.
audio_policy=etc/audio/sku_ukee_qssi/audio_policy_configuration.xml
audio_effects=etc/audio/sku_ukee/audio_effects.xml
audio_libraries=(
  libmc-pal.so
  hw/audio.primary.taro.stock.so
  hw/audio.bluetooth.default.stock.so
  soundfx/libdlbpreg.so
  soundfx/libmarble_dap_compat.so
  soundfx/libspatializerparamstorage.so
  soundfx/libswspatializer.so
  hw/audio.primary.taro.so
  hw/audio.bluetooth.default.so
)

# Build the call wrappers around the audited capture HAL. Keep both originals
# beside the wrappers, where module.cpp opens them by their absolute paths.
stage_marble_audio() {
  local ndk=$1 include=$2 vendor=$3 capture_hal=$4 work=$5 dest=$6
  local marble="$bridge_dir/proprietary/marble" fx="$dest/lib64/soundfx"
  local calls="$work/sim_call" config="$work/spatial" library
  (cd "$marble/spatial" && sha256sum -c SHA256SUMS)
  test -s "$vendor/lib64/libdapparamstorage.so"
  python3 "$bridge_dir/patch_audio_policy.py" "$vendor/$audio_policy" "$work/ble-policy.xml"
  python3 "$marble/spatial/prepare.py" "$vendor/$audio_effects" "$work/ble-policy.xml" "$config"
  install -Dm644 "$config/audio_policy_configuration.xml" "$dest/$audio_policy"
  install -Dm644 "$config/audio_effects.xml" "$dest/$audio_effects"

  bash "$marble/sim_call/build.sh" "$ndk" "$include" \
    "$vendor/lib64/hw/audio.primary.taro.so" "$vendor/lib64/libar-pal.so" "$calls"
  install -Dm644 "$capture_hal" "$dest/lib64/hw/audio.bluetooth.default.stock.so"
  install -m644 "$calls/libmc-pal.so" "$dest/lib64/"
  install -m644 "$calls"/hw/*.so "$dest/lib64/hw/"

  mkdir -p "$fx"
  for library in libdlbpreg.so libmarble_dap_compat.so libspatializerparamstorage.so libswspatializer.so; do
    install -m644 "$marble/spatial/$library" "$fx/$library"
  done
  # Resolve the compatibility symbol only for this effect, never process-wide.
  patchelf --set-rpath '$ORIGIN' --add-needed libmarble_dap_compat.so "$fx/libswspatializer.so"
  [[ $(patchelf --print-rpath "$fx/libswspatializer.so") == '$ORIGIN' ]]
  patchelf --print-needed "$fx/libswspatializer.so" | grep -Fx libmarble_dap_compat.so
  (cd "$dest" && sha256sum "$audio_policy" "$audio_effects" "${audio_libraries[@]/#/lib64/}" > ../marble-audio.sha256)
}
