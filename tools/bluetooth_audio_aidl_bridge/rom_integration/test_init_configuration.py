#!/usr/bin/env python3

from __future__ import annotations

import unittest
from pathlib import Path


BRIDGE_DIR = Path(__file__).resolve().parent.parent
ROM_INTEGRATION_DIR = Path(__file__).resolve().parent


class InitConfigurationTest(unittest.TestCase):
    def test_apex_patch_uses_platform_ready_property(self) -> None:
        config = (
            ROM_INTEGRATION_DIR / "bluetooth_audio_aidl_apex_patch.rc"
        ).read_text()

        self.assertIn("on property:apex.all.ready=true", config)
        self.assertNotIn("apexd.status", config)
        self.assertIn(
            "mount none /system/lib64/libbluetooth_jni.marble.so "
            "/apex/com.android.bt/lib64/libbluetooth_jni.so bind",
            config,
        )

    def test_playback_profile_has_all_persistent_layers(self) -> None:
        config = (ROM_INTEGRATION_DIR / "bluetooth_audio_aidl_apex_patch.rc").read_text()
        build = (ROM_INTEGRATION_DIR / "build_profile.sh").read_text()
        install = (ROM_INTEGRATION_DIR / "install.sh").read_text()
        target = "/apex/com.android.bt/etc/bluetooth/le_audio/audio_set_scenarios.json"
        self.assertEqual(config.count("    umount " + target), 2)
        self.assertIn("mount none /system/etc/bluetooth/le_audio/"
                      "audio_set_scenarios.marble.json " + target + " bind", config)
        self.assertIn("ro.bluetooth.leaudio_offload.supported false", install)
        self.assertLess(config.index("setprop bluetooth.marble.iso_max_inflight 4"),
                        config.index("mount none /system/lib64/"))
        gate = next(line for line in build.replace("\\\n", " ").splitlines()
                    if 'lhdcv5_patch/derive_profile.py"' in line)
        for option in ('--require-le-audio', '--require-le-pcm', '--require-iso-credits',
                       '--require-le-gatt-hold', '--require-le-mic'):
            self.assertIn(option, gate.split())
        self.assertLess(build.index('lhdcv5_patch/derive_profile.py"'),
                        build.index('lhdcv5_patch/build.sh"'))
        self.assertIn('"$device_root/firmware-update/bluetooth.img"', build)
        self.assertIn('"$profile_root/firmware-update/bluetooth.img"', install)
        self.assertIn("audio_set_scenarios.marble.json 0 0 0644", install)
        self.assertNotIn("/data/local/tmp", config)
        self.assertNotIn("bt_firmware", config)  # Count8 is in the packaged partition.

    def test_unverified_experiments_are_not_enabled_in_rom(self) -> None:
        companion = (BRIDGE_DIR / "lhdcv5_patch/lhdcv5_native_patch.cpp").read_text()
        build = (BRIDGE_DIR / "lhdcv5_patch/build.sh").read_text()
        bridge = (BRIDGE_DIR / "bluetooth_audio_bridge.cpp").read_text()
        self.assertNotIn("InstallNativeVolumeGate(", companion)
        self.assertNotIn('"$script_dir/le_volume_', build)
        self.assertNotIn("setCaptureIntent", bridge)

    def test_real_capture_profile_builds_matching_session_and_hal(self) -> None:
        build = (ROM_INTEGRATION_DIR / "build_profile.sh").read_text()
        self.assertIn('session_192_patch/build.sh" capture', build)
        self.assertIn('audio_hal_stale_port_patch/build.sh" capture', build)
        self.assertIn('cp -a "$session_output.work/session"', build)
        self.assertIn('"$hal_interfaces_root"', build)
        self.assertIn('capture_metadata/audit.py" "$android_ndk"', build)

    def test_hci_profile_is_staged_and_declared_after_both_libraries(self) -> None:
        build = (ROM_INTEGRATION_DIR / "build_profile.sh").read_text()
        install = (ROM_INTEGRATION_DIR / "install.sh").read_text()
        self.assertLess(build.index('validate_hci_donor "$vendor_root"'),
                        build.index('stage_hci_profile '))
        first_change = install.index('install -D -m 0755')
        self.assertLess(install.index('sha256sum -c ../marble-audio.sha256'), first_change)
        self.assertLess(install.index('validate_hci_profile "$profile_root/vendor"'), first_change)
        self.assertLess(install.index('validate_hci_donor "$vendor_root"'), first_change)
        order = [install.index(f'install_hci_file "$profile_root/vendor/$hci_{part}_path"')
                 for part in ("backend", "front", "manifest")]
        self.assertEqual(order, sorted(order))
        self.assertLess(install.index('append_metadata "vendor/$hci_manifest_path 0 0 0644"'),
                        order[-1])

    def test_spatial_and_sim_profile(self) -> None:
        build = (ROM_INTEGRATION_DIR / 'build_profile.sh').read_text()
        install = (ROM_INTEGRATION_DIR / 'install.sh').read_text()
        stage = (ROM_INTEGRATION_DIR / 'marble_audio.sh').read_text()
        self.assertLess(build.index('audio.primary.taro.stock.so'), build.index('fetch_archive()'))
        self.assertIn('LE_MIC_PAIR=1 bash', build)
        self.assertIn('stage_marble_audio ', build)
        self.assertIn('"$capture_hal" "$dest/lib64/hw/audio.bluetooth.default.stock.so"', stage)
        for name in ('primary.taro', 'bluetooth.default'):
            self.assertIn(f'hw/audio.{name}.stock.so', stage)
            self.assertIn(f'hw/audio.{name}.so', stage)
        for line in (BRIDGE_DIR / 'proprietary/marble/spatial/SHA256SUMS').read_text().splitlines():
            self.assertIn('soundfx/' + line.split()[1], stage)
        for key in ('spatializer_enabled', 'stereo_spatialization_binaural_enabled'):
            self.assertIn(f'ro.audio.{key} true', install)
        self.assertNotIn('spatial_audio_feature_enable', install)

    def test_bridge_starts_with_hal_class(self) -> None:
        service_config = (
            BRIDGE_DIR / "android.hardware.bluetooth.audio-service.marble.rc"
        ).read_text()

        self.assertIn("    class hal", service_config)
        self.assertNotIn("    disabled", service_config)
        self.assertNotIn("    oneshot", service_config)

    def test_init_can_bind_mount_patched_apex_library(self) -> None:
        policy_fragment = (
            ROM_INTEGRATION_DIR / "vendor.bluetooth-audio-aidl-bridge.cil"
        ).read_text()

        self.assertIn(
            "(allow init system_lib_file (file (mounton)))",
            policy_fragment,
        )

    def test_rom_enables_a2dp_offload_and_disables_mihc(self) -> None:
        service_config = (
            BRIDGE_DIR / "android.hardware.bluetooth.audio-service.marble.rc"
        ).read_text()
        install_script = (ROM_INTEGRATION_DIR / "install.sh").read_text()

        self.assertNotIn("persist.bluetooth.a2dp_offload.disabled", service_config)
        self.assertIn(
            "ro.bluetooth.a2dp_offload.supported true", install_script
        )
        self.assertNotIn(
            "persist.bluetooth.a2dp_offload.disabled true", install_script
        )
        self.assertIn("persist.bluetooth.disable.mihc true", install_script)
        self.assertIn(
            "persist.bluetooth.a2dp_offload.cap aptx-aptxhd-ldac", install_script
        )

    def test_rom_runs_le_audio_on_the_host_through_hidl_2_1(self) -> None:
        install_script = (ROM_INTEGRATION_DIR / "install.sh").read_text()
        build_script = (ROM_INTEGRATION_DIR / "build_profile.sh").read_text()
        provider = "android.hardware.bluetooth.audio@2.1-impl.so"

        self.assertIn("ro.bluetooth.leaudio_offload.supported false", install_script)
        self.assertIn(
            'patch_vendor_manifest.py" \\\n  "$vendor_root/etc/vintf/manifest_ukee.xml"',
            install_script,
        )
        self.assertIn(f'"$vendor_root/lib64/hw/{provider}"', install_script)
        self.assertIn(
            "hw/android\\.hardware\\.bluetooth\\.audio@2\\.1-impl\\.so "
            "u:object_r:vendor_file:s0",
            install_script,
        )
        self.assertIn(f"vendor/lib64/hw/{provider} 0 0 0644", install_script)
        self.assertIn("7fea2cf0a29212202cc31d9d8ec4c892f09d3c2d/bluetooth/audio/2.1/default", build_script)
        self.assertIn('provider_2_1/build.sh"', build_script)
        self.assertIn('provider_2_1/audit.sh"', build_script)
        self.assertIn(f'"$profile_root/vendor/lib64/hw/{provider}"', build_script)


if __name__ == "__main__":
    unittest.main()
