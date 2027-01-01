# Bluetooth Audio AIDL compatibility bridge

This service exposes the stable Android Bluetooth Audio AIDL V3 factory and
forwards sessions to legacy Bluetooth Audio backends. A2DP software encoding
and software Hearing Aid sessions use the standard Android Bluetooth Audio
HIDL 2.0 provider. When present, the Qualcomm Bluetooth Audio HIDL 2.1 provider
supplies A2DP hardware offload; its absence no longer disables software audio.
Software sessions translate PCM configuration and duplicate the standard HIDL
FMQ descriptor into the AIDL FMQ descriptor consumed by the Android Bluetooth
stack.

The offload backend maps SBC, AAC, aptX, aptX HD and LDAC. Which of them are
actually offloaded is decided by the audio policy: marble only lists aptX,
aptX HD and LDAC on the primary A2DP port. Everything else, including native
LHDC (kept in software for Android 17's lossless, 32-bit and JAS features),
uses the codec-agnostic standard PCM path and needs no Qualcomm codec mapping.
Unsupported session types return no capabilities and a non-startable
placeholder provider so newer strict clients do not abort merely because an
older V3 service cannot open the session.

Providers are cached because the old HIDL factories do not reliably allow a
second open. A newer AIDL client generation therefore reclaims a stale active
HIDL session before starting, which keeps Bluetooth process restarts from
failing with `EX_ILLEGAL_STATE`.

Software PCM configuration updates are accepted and tracked in-place. The FMQ
remains valid while Android rebuilds its A2DP output for a new sample rate, so
the AIDL and HIDL sides do not temporarily disagree about the active format.

Build inside Linux with NDK r27d and the arm64 AOSP VNDK 32 prebuilts:

```sh
./build.sh \
  /opt/android-ndk-r27d \
  /opt/aosp/vndk32 \
  /opt/aosp/libcxx \
  out/android.hardware.bluetooth.audio-service.marble
```

The binary has device-side diagnostics that do not register the AIDL
service:

```sh
android.hardware.bluetooth.audio-service.marble --check
android.hardware.bluetooth.audio-service.marble --check-software-session
android.hardware.bluetooth.audio-service.marble --check-standard-software-session
android.hardware.bluetooth.audio-service.marble --check-standard-software-session-192
```

The first prints the real QTI offload and PCM capabilities. The other checks
open a stereo, 16-bit software session, verify that the converted AIDL FMQ is
valid, and close the selected QTI or standard session immediately. The final
mode explicitly checks the rebuilt standard session library's 192 kHz
capability and session validation.

Build the LHDC companion from an explicit AOSP core archive rather than an
ignored local cache:

```sh
./lhdcv5_patch/build.sh ANDROID_NDK LHDCV5_CORE_ARCHIVE OUTPUT_DIR \
  STOCK_LIBBLUETOOTH_JNI
```

The stock `libbluetooth_jni.so` is the one this ROM ships, taken from
`system/apex/com.android.bt.apex`; the build-specific addresses the companion
needs are derived from it.


For the current profile, the core comes from Android 17's
`system/audio/codecs/lhdcv5` source. A ROM build may pass its own reproducible
static-library output; the companion script does not download source or select
a platform revision implicitly.

## ROM integration boundary

The formal ROM build compiles the AIDL service and the open device
compatibility components during each ROM build:

- The core service is reusable when the target exposes the standard HIDL 2.0
  software provider. Qualcomm HIDL 2.1 is an optional offload adapter.
- The stale-port HAL, PCM 192 kHz session library, audio policy rates, and LHDC
  JNI/encoder patches are the marble VNDK 32 profile.
- The Xiaomi JNI is extracted from the current port ROM's Bluetooth APEX and
  patched during the build. The patch itself rejects a different Bluetooth
  build or instruction site instead of installing an incompatible result.
- Settings Qigsaw assets remain a build-time overlay input and are not a
  runtime dependency of the Bluetooth service.

`make.sh` invokes `rom_integration/build_and_install.sh` after the target images
have been unpacked. The build downloads commit-pinned AOSP source slices,
compiles the bridge, Android 17 LHDCv5 companion, PCM 192 kHz session library,
and stale-output Audio HAL with real capture metadata forwarding, then installs
them directly into the image trees. The same profile stages the reviewed marble
HCI front and backend under `proprietary/marble/hci/`. The installer checks the
stock or already-installed HCI libraries, places the backend in `/vendor/lib64`
and the front in `/vendor/lib64/hw`, then publishes the AIDL VINTF declaration.
There is no checked-in Bluetooth Audio payload ZIP.

The two LHDC v3/v4 encoder libraries are proprietary Xiaomi device inputs;
their source is not part of AOSP. They are kept separately under
`proprietary/marble/` and receive only the reviewed linker edits during the ROM
build. The original Xiaomi-signed Bluetooth APEX stays intact. The bridge
starts with init's HAL class so its provider exists before Bluetooth. Once
APEXes are ready, a system init rule with the narrow `system_lib_file` mount
permission bind-mounts the newly patched JNI over its unversioned library path
before Bluetooth starts; no KernelSU service or polling loop is used. The same
init rule releases that mount on `userspace-reboot-requested`, since a bind
mount pins the Bluetooth APEX loop device and would obstruct an APEX teardown.
This is hardening only — it does not fix the "soft reboot hangs on the second
boot screen" symptom, which was reproduced with the mount already removed and
traced to netd aborting in `libnetd_updatable_init`.

The marble ROM profile sets `ro.bluetooth.a2dp_offload.supported=true` at
image build time so the formats listed on the primary A2DP port go to the ADSP,
and `persist.bluetooth.disable.mihc=true` because marble's ADSP has no MIHC
encoder while the stack still advertises one.

LE Audio runs LC3 on the host. The QTI provider has no LE Audio offload
session, so the profile sets `ro.bluetooth.leaudio_offload.supported=false`
and replaces the stock standard provider with Android 12L's
`android.hardware.bluetooth.audio@2.1-impl.so` (`provider_2_1/`), built from
the same pinned hardware/interfaces revision as the session library. The vendor
audio HAL service registers 2.1 before falling back to 2.0, and
`rom_integration/patch_vendor_manifest.py` declares 2.1 in `manifest_ukee.xml`
so hwservicemanager accepts it. A2DP and Hearing Aid keep using the 2.0 methods
of the same provider; the bridge maps the AIDL LE Audio software sessions to
`startSession_2_1`, and the audio policy gains the BLE output and input ports.
The session library's V2.1 table adds the 8 and 32 kHz LC3 rates.

Xiaomi's stack validates the LE Audio session interval by coding format, but
never fills that field for the host path, so the stock build always starts the
session with an interval of 0 and never reads the FMQ. The LHDC companion
installs a guarded hook that applies AOSP's four-field check when the coding
format is unset; the LC3 and vendor paths stay stock. The hook is only
installed when the audited `GroupSetActive()` block matches byte for byte.

The playback profile also persists the device-tested LE settings. At
`apex.all.ready`, init sets the per-stream ISO cap to 4 and binds the Media
scenario with `Two-OneChan-SnkAse-Lc3_48_4_1` first; both APEX mounts are released
before a userspace reboot and recreated on readiness. Count8 is generated in
`firmware-update/bluetooth.img`, the separate FAT firmware partition, not in
`vendor.img`. The patcher checks the complete HSP2.1 NVM digest and changes only
the two tag154 count bytes (3 to 8), preserving pool sizes and other firmware.
It rejects unknown NVM revisions. There are no `/data` payloads or manual
post-boot properties in this ROM path. The experimental volume gate and
fabricated recording metadata are not enabled in the playback profile.
The `capture` build modes also replace the legacy audio module's empty
`in_update_sink_metadata` callback. Real recording source, gain and destination
are copied into a negotiated per-session HIDL callback and forwarded to the
stack's AIDL `updateSinkMetadata`; no source is inferred from `startStream`.
Empty track lists clear metadata. Session replacement retires the old callback
rather than sending an old input's update to the new host. This adds no global
service or VINTF declaration. The HAL builds against the headers produced by
the same session build, and `capture_metadata/audit.py` checks preserved public
symbols, dependencies, CFI and callback linkage. Host conversion/lifecycle tests
use the actual generated AIDL headers. On-device checks cover two-way SIM
calls with LE Audio, concurrent recording and music resumption.

LE software reconfiguration requires the bridge and `capture` HAL from the same
revision. Only `streamSuspended(RECONFIGURATION)` uses the private HIDL status
`0x80` defined in `capture_metadata/le_audio_control.h`; the standard HIDL enum
and interface remain unchanged. The pinned provider and session forward this
byte unchanged. The HAL enters `RECONFIGURING`, blocks new reads/writes, and
returns to standby on the completion notification. The next read/write requests
streaming and requires a real start response. Standard suspend failures and
closed ports remain disabled. Mixing either component with an older build does
not provide this behavior.

The ordinary BLE mixer and spatializer share one LE encoding session. When a
second output has already started, standby and close retire only the local
port. The last playing output requests suspension. When both outputs are
active, only one sends silence to the shared queue. The other consumes an
all-zero 48 kHz stereo PCM16 buffer at its normal rate locally. Nonzero buffers
still pass through unchanged. This does not mix two audible tracks together.
Microphone capture uses a separate session and does not participate in this count.

For LE software streams, the final standby submits one suspend request and returns
`-EINPROGRESS` while waiting for its callback. This keeps the 4.5 s callback
wait off the phone-state transition path. If that deadline expires, the next
read or write requests a stop on the same session before attempting a fresh
start. Reconfiguration and closed sessions are not restarted by this timeout.
The session library and HAL must be built together (`GetControlPort`).

Run the complete profile build and image installation on a freshly extracted
vendor tree. `install.sh` can reapply the same profile. Rebuilding the profile
requires the original vendor HAL and policy files.

```sh
bash ./rom_integration/build_and_install.sh \
  ANDROID_NDK CARGO SEVEN_ZIP DEVICE_ROOT SYSTEM_ROOT \
  IMAGE_CONFIG_ROOT marble
```

The stable AIDL bridge can survive framework upgrades while the device profile
remains tied to its vendor ABI. A target with a different vendor generation or
Bluetooth JNI must supply a matching device profile rather than silently
applying the marble patch.

The LE interval profile is derived from the control and data flow of
`LeAudioClientImpl::GroupSetActive`, rather than a ROM-version hash list.
The recognizer extracts configuration field offsets, context registers, hook
instructions and continuation targets. Logging changes, address relocation
and supported layout/register changes do not require a new version entry.
Unknown validation forms, ambiguous candidates and unproved continuation
state are refused. The ROM build requires this profile, so it fails instead
of silently packaging playback without the interval fix. Runtime installation
still checks the generated Build ID and exact bytes of the whole function.
This supports the understood AArch64 validator forms; it does not promise
compatibility with arbitrary future compiler transformations or vendor ABIs.

## Release scope and known limits

The playback profile includes the software LE provider/session path, guarded JNI
compatibility patches, ISO cap 4, the count8 firmware patch and the preferred
48 kHz Media scenario. Keep the bridge, provider, session library and audio HAL
from the same revision. The required generated capture bindings and source
patchers are checked in with their interface definitions.

The optional recording PCM and volume experiments are not part of this build.
The automatic phase search remains disabled unless explicitly configured.
### Marble SIM calls

The ROM profile prioritizes 16 kHz duplex LC3 among the donor's conversational
LC3 choices. It preserves vendor codecs ahead of LC3 and other fallback choices.
The single-mic experiment, gain adjustment and echo cancellation are excluded.
Normal wear can sound quieter than close speech on open-ear headsets.

`proprietary/marble/sim_call/build.sh NDK VNDK32_INCLUDE PRIMARY_SO PAL_SO NEW_DIR`
checks the marble vendor pair, exercises the callbacks with a host fixture and
builds two HAL entry points, `libmc-pal.so`, and a copy of the primary with
three PAL imports redirected for real result checks. The Bluetooth entry point
also requires the paired capture HAL as `hw/audio.bluetooth.default.stock.so`.
This assumes both modules run in one audio service. The checks are tied to the
hardware vendor pair, not to a Venice system release.

The ROM build sets `LE_MIC_PAIR=1` and requires a verified `OnCisEvent`
implementation. Set the same variable for a standalone companion build and
`lhdcv5_patch/audit.sh`.
When two different microphones have pending audio, it accepts timestamps up
to 1 ms apart on the wrapping ISO clock. Single-mic streams and missing-frame
handling keep their original paths. This affects all dual-mic LE capture in
the Bluetooth process. Run `python3 -m unittest test_le_mic` from
`lhdcv5_patch` with `STOCK_LIBBLUETOOTH_JNI` pointing at the donor library.

The adapter tracks the telephony TX patch from output creation until release,
rerouting or close. AudioFlinger can reuse it across calls. Each call still
requires in-call mode, a live RX patch and a bound BLE microphone.
For the BLE microphone, the adapter watches only a voice communication input
opened during the call. The first telephony TX destination binds the stream.
A subsequent voice track can repeat that destination, omit it, or report the
BLE microphone itself. Only a previously bound stream can start the proxy.
Empty updates stop the proxy but preserve the binding. A conflicting route,
close or call end clears it.
Route transitions are logged under `MarbleSimCall` without audio samples.
A dedicated RX bridge must name the BLE headset. Its 48 kHz mono
`VOICE_DOWNLINK` input reads the period reported by the vendor HAL.
The 96 kHz headset reader drives the physical input. When it is active, the
recorder waits for shared samples without holding the input lock, with a
40 ms timeout so it can continue if playback stalls. Both readers pace early
returns against their sample clocks. Call-end counters report skipped frames.
The headset gets only this input. While the native recorder reads, its mix
also includes the post-mute uplink after successful writes. The microphone
queue holds up to 100 ms, drops the oldest samples on overflow and supplies
silence on underflow. Standby or close discards queued microphone data.
After a headset call, a 48 kHz stereo PCM16 BLE output fades in over 300 ms
from the first audible samples within three seconds of returning to normal
mode. This leaves the system volume and the recording unchanged.
For a shared mono recorder, AudioFlinger can omit playback metadata for
`AUDIO_STREAM_PATCH`. The adapter requires an anonymous telephony RX patch
on that recorder and a subsequent successful BLE headset write. Standby
or patch replacement requires a fresh write. Each BLE output has its own
playback state. An asynchronous standby retires that writer immediately while
the other can continue. The original input continues serving both clients.
This case needs an on-device check for local sidetone because the HAL cannot separate
two consumers of a single mono stream. Both paths require a confirmed BLE mic
destination, the vendor proxy route and a separate uplink music stream. A failed PAL
switch or hidden I/O must not be counted as successful just because the HAL
returned success. The host test cannot establish device channel order, audio
quality, simultaneous recording, loader compatibility or CIS throughput.

### Static spatial audio

`rom_integration/marble_audio.sh` stages both HAL wrappers and the Dolby
spatializer. It registers the effect in the ukee effects configuration and
adds a separate 48 kHz PCM16 stereo output only to the BLE headset route in
the ukee_qssi policy. The original mixer remains available. The installer
checks the staged XML and libraries before copying them into the image.

`ro.audio.spatializer_enabled` and `ro.audio.stereo_spatialization_binaural_enabled`
expose the feature to Android at startup. The system and per-device switches
still control playback. The effect keeps its own gain. Dynamic head tracking
requires a compatible sensor and latency modes and remains unverified.

The policy, init, manifest, firmware/scenario and capture metadata regressions
can be run from the source tree. The capture tests use ASan/UBSan, the generated
AIDL headers and pinned source copies; see `capture_metadata/test_capture_metadata.py`
for `ANDROID_NDK` and `CAPTURE_SOURCE_ROOT`. Passing them does not replace an
image build or device playback, capture and call validation.

## Device profile build notes

Patch the extracted marble `sku_ukee_qssi` audio policy with:

```sh
./patch_audio_policy.py EXTRACTED_AUDIO_POLICY_XML PATCHED_AUDIO_POLICY_XML
```

The patcher converts marble's `bluetooth_qti` A2DP module to the standard
`bluetooth` software HAL and keeps the three primary A2DP output ports and
routes, restricting their encoded formats to aptX, aptX HD and LDAC. It then adds
88.2 kHz and 192 kHz PCM routing, and the LE Audio output/input mix ports, BLE
Headset/Speaker Out, BLE Headset In and their routes to the standard module. The known stock and already-converted policy
shapes are validated strictly; A2DP input, SCO, hearing aid, and unrelated
audio routes remain unchanged.

The historical `liblhdc.so` carries a redundant `libstdc++.so` dependency
even though it imports no C++ runtime symbols. Android 17's isolated Bluetooth
APEX namespace does not expose that compatibility library. Prepare and audit
the scoped legacy pair before packaging:

```sh
./lhdcv5_patch/patch_legacy_core.sh ORIGINAL_LIBLHDC PATCHED_LIBLHDC
./lhdcv5_patch/patch_legacy_encoder.sh ORIGINAL_LIBLHDCBT_ENC \
  PATCHED_LIBLHDCBT_ENC
./lhdcv5_patch/audit_legacy_encoder.sh ORIGINAL_LIBLHDC PATCHED_LIBLHDC \
  ORIGINAL_LIBLHDCBT_ENC PATCHED_LIBLHDCBT_ENC
```

The core patch removes only that unused `DT_NEEDED` entry. The audit requires
the original and patched undefined-symbol sets, `.text`, Build ID, SONAME, and
all other dependencies to remain identical.

Every ROM release rebuilds `libbluetooth_jni.so`, so each address the LHDC
patches depend on moves. `lhdcv5_patch/derive_profile.py` locates them in
whichever build the ROM ships instead of pinning one library by hash:

```sh
python3 lhdcv5_patch/derive_profile.py STOCK_LIBBLUETOOTH_JNI \
  [--format=json|shell|header]
```

It reads the GNU build ID, resolves `A2dpCodecConfig::copyOutOtaCodecConfig()`
and `A2DP_GetPacketTimestamp()` through the minidebuginfo symbol table the
platform keeps in `.gnu_debugdata`, reads the LHDCv5 and LHDCv3 encoder
interface tables out of the `A2DP_VendorGetEncoderInterfaceLhdcV{5,3}()`
ADRP/ADD pair, and walks the timestamp codec switch for the LHDCv5 key
comparison, the unsupported-codec block, the generic timestamp path, and the
shared `return false` path. Each anchor is checked structurally, so an
incompatible rebuild fails the build with the specific anchor that moved rather
than silently mispatching. `lhdcv5_patch/build.sh` renders the profile into
`bluetooth_jni_profile.h`, which is what supplies the companion's build ID gate
and offsets.

The platform `A2DP_GetPacketTimestamp` switch in the marble Bluetooth library
recognizes LHDCv5 but omits the historical LHDC v2/v3 IDs. LHDCv4 shares the v3
codec ID. `lhdcv5_patch/patch_bluetooth_jni.sh` assembles a 28-byte,
address-gated compatibility check that masks only the codec-ID byte's v2/v3 bit
(bit 24 of the reconstructed key) and sends those two IDs to the stock generic
timestamp path. Other unsupported codecs still return
false. `lhdcv5_patch/audit.sh` verifies the exact original bytes, instruction
targets, and that all other `.text` bytes remain identical.

The stock `android.hardware.bluetooth.audio@2.0-impl.so` provider is not
modified. `session_192_patch/build.sh` rebuilds the Android 12L
`libbluetooth_audio_session.so` ABI with CFI and Android packed relocations;
the `pcm192` mode changes only the V2.0/V2.1 software PCM capability and
validation tables. `session_192_patch/audit.sh` checks the stock provider's
imports, the original public session ABI, dependency order, relocation tags,
CFI, and the exact source delta for the `pcm192` mode. The ROM's `capture` mode
adds the negotiated capture callback on top of those PCM tables and uses the
separate capture audit; the PCM-only audit is not applicable to its intentional
new exported method.

`audio_hal_stale_port_patch/build.sh` rebuilds Android 12L's standard
`audio.bluetooth.default.so` against the marble VNDK 32 ABI. On an A2DP codec
or sample-rate change, an existing output now stays `DISABLED` across the
rapid session-end/session-start callbacks. Stock `out_write()` consumes and
drops that output's residual PCM, so it cannot enter the replacement FMQ; the
fresh AudioPolicy output still starts normally. Other Bluetooth session types
retain the stock state transition. The paired audit compares the original,
zero-change baseline, and patch for dependency order, dynamic ABI, CFI,
relocations, BTI/PAC, source scope, and the final AArch64 state instructions.

The reviewed JNI uses the full
`/system/lib64/liblhdcv5_native_patch.so` companion path permitted by the
Bluetooth APEX linker namespace. The ROM integration verifies the derived
Bluetooth build ID and patch site before installing it, then bind-mounts only
the unversioned APEX JNI path before Bluetooth starts.

The ROM build keeps the complete device Settings overlay and lets mi_ext add
only missing APKs. This preserves unrelated Settings resources while retaining
the Qigsaw data used by the Redmi Buds page.

The checked-in generated bindings are frozen Android Bluetooth Audio AIDL V3
(hash `fead4df60244a5440283617064f184690414a685`) and Qualcomm Bluetooth Audio
HIDL 2.0/2.1 definitions matching the marble device interface hashes. Generated
code is linked into the executable, so the bridge does not depend on a matching
interface shared library being present at runtime.

Do not deploy the service without its VINTF declaration, init service, SELinux
labels, and a rollback path. The VINTF fragment must have the
`vendor_configs_file` label before `hwservicemanager` parses it.
The marble vendor policy also needs the narrowly scoped
`hal_audio_default` self-Binder `call` and `transfer` permissions installed by
`rom_integration`;
without it, the bridge cannot obtain the same-domain HIDL provider proxy and
the lazy AIDL service exits on every lookup.
Registering the AIDL factory changes the transport selected by the Android
Bluetooth stack for the whole boot.
