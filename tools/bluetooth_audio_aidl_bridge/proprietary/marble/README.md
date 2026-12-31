# Marble Bluetooth build inputs

`liblhdc.so` and `liblhdcBT_enc.so` are the proprietary LHDC v3/v4 encoder
implementation from Xiaomi's marble Bluetooth APEX. No corresponding source is
published in AOSP. The ROM build keeps these two files as explicit device
inputs and applies the narrowly scoped linker fixes at build time.

Source revision: marble Android 15 Bluetooth APEX from repository history
`2efb54c:marble_files/bluetooth.zip`.

- `liblhdc.so`: `3cdc73f296a56864e245dfca8385d2d4f9a21793d05336c754779802b984573a`
- `liblhdcBT_enc.so`: `bc19fc94d1ca129376989dc105f93c273cad376e7399177424ea59e341fc0cc4`

The HCI files under `hci/` are the paired front and QTI backend from the
project's reviewed `rx-pair-v3` build, with its AIDL VINTF declaration. The
ROM profile checks each file's SHA-256 and accepts the original QTI HCI donor
or the same installed pair.

`spatial/SHA256SUMS` identifies the four device libraries used for static
BLE spatial audio. The build copies them to `vendor/lib64/soundfx` and adds
`libmarble_dap_compat.so` as a dependency of the staged Dolby engine. The
compatibility library is local to the effect. The device must also supply
`vendor/lib64/libdapparamstorage.so`.

`sim_call/` builds the two audio HAL entry points and their shared adapter
from source. The primary HAL and PAL come from the target vendor partition.
Their hashes identify the supported hardware ABI independently of the system
image used for the port.
