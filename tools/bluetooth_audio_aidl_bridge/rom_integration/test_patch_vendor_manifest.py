#!/usr/bin/env python3

from __future__ import annotations

import unittest

from patch_vendor_manifest import patch_manifest


STOCK_MANIFEST = """\
<manifest version="2.0" type="device" target-level="6">
    <hal format="hidl">
        <name>android.hardware.audio</name>
        <transport>hwbinder</transport>
        <version>7.0</version>
        <interface>
            <name>IDevicesFactory</name>
            <instance>default</instance>
        </interface>
        <fqname>@7.0::IDevicesFactory/default</fqname>
    </hal>
    <hal format="hidl">
        <name>android.hardware.bluetooth.audio</name>
        <transport>hwbinder</transport>
        <version>2.0</version>
        <interface>
            <name>IBluetoothAudioProvidersFactory</name>
            <instance>default</instance>
        </interface>
        <fqname>@2.0::IBluetoothAudioProvidersFactory/default</fqname>
    </hal>
    <hal format="hidl">
        <name>vendor.qti.hardware.bluetooth_audio</name>
        <transport>hwbinder</transport>
        <version>2.0</version>
        <fqname>@2.0::IBluetoothAudioProvidersFactory/default</fqname>
    </hal>
</manifest>
"""


class PatchVendorManifestTest(unittest.TestCase):
    def test_declares_standard_provider_as_2_1(self) -> None:
        patched, changed = patch_manifest(STOCK_MANIFEST)

        self.assertTrue(changed)
        self.assertIn("<version>2.1</version>", patched)
        self.assertIn(
            "<fqname>@2.1::IBluetoothAudioProvidersFactory/default</fqname>", patched
        )
        # The QTI provider and unrelated HALs keep their versions.
        self.assertEqual(patched.count("<version>2.0</version>"), 1)
        self.assertIn("<version>7.0</version>", patched)
        self.assertEqual(
            patched.replace("2.1", "2.0", 2).replace(
                "@2.1::IBluetoothAudioProvidersFactory",
                "@2.0::IBluetoothAudioProvidersFactory",
            ),
            STOCK_MANIFEST,
        )

    def test_patched_manifest_is_unchanged(self) -> None:
        patched, _ = patch_manifest(STOCK_MANIFEST)
        self.assertEqual(patch_manifest(patched), (patched, False))

    def test_rejects_missing_declaration(self) -> None:
        invalid = STOCK_MANIFEST.replace(
            "<name>android.hardware.bluetooth.audio</name>",
            "<name>android.hardware.unrelated</name>",
        )
        with self.assertRaisesRegex(ValueError, "found 0"):
            patch_manifest(invalid)

    def test_rejects_unexpected_version(self) -> None:
        invalid = STOCK_MANIFEST.replace(
            "<version>2.0</version>\n        <interface>\n            "
            "<name>IBluetoothAudioProvidersFactory",
            "<version>2.2</version>\n        <interface>\n            "
            "<name>IBluetoothAudioProvidersFactory",
        )
        with self.assertRaisesRegex(ValueError, "unexpected"):
            patch_manifest(invalid)


if __name__ == "__main__":
    unittest.main()
