#!/usr/bin/env python3

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from patch_audio_policy import (
    DEVICE_TAGS,
    DEVICE_TYPES,
    LE_AUDIO_DEVICE_PORTS,
    LE_AUDIO_MIX_PORTS,
    LE_AUDIO_ROUTES,
    OFFLOAD_FORMATS,
    transform_policy,
)


LEGACY_POLICY = """\
<?xml version="1.0" encoding="UTF-8"?>
<audioPolicyConfiguration>
    <modules>
        <module name="primary" halVersion="2.0">
            <devicePorts>
                <devicePort tagName="Speaker" type="AUDIO_DEVICE_OUT_SPEAKER" role="sink"/>
                <devicePort tagName="BT A2DP Out" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP" role="sink"
                            encodedFormats="AUDIO_FORMAT_SBC AUDIO_FORMAT_AAC AUDIO_FORMAT_APTX AUDIO_FORMAT_APTX_HD AUDIO_FORMAT_LDAC AUDIO_FORMAT_CELT AUDIO_FORMAT_APTX_ADAPTIVE AUDIO_FORMAT_APTX_TWSP AUDIO_FORMAT_LC3 AUDIO_FORMAT_LHDC"/>
                <devicePort tagName="BT A2DP Headphones" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_HEADPHONES" role="sink"
                            encodedFormats="AUDIO_FORMAT_SBC AUDIO_FORMAT_AAC AUDIO_FORMAT_APTX AUDIO_FORMAT_APTX_HD AUDIO_FORMAT_LDAC AUDIO_FORMAT_CELT AUDIO_FORMAT_APTX_ADAPTIVE AUDIO_FORMAT_APTX_TWSP AUDIO_FORMAT_LC3 AUDIO_FORMAT_LHDC">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="44100,48000,96000"/>
                </devicePort>
                <devicePort tagName="BT A2DP Speaker" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_SPEAKER" role="sink"
                            encodedFormats="AUDIO_FORMAT_SBC AUDIO_FORMAT_AAC AUDIO_FORMAT_APTX AUDIO_FORMAT_APTX_HD AUDIO_FORMAT_LDAC AUDIO_FORMAT_CELT AUDIO_FORMAT_APTX_ADAPTIVE AUDIO_FORMAT_APTX_TWSP AUDIO_FORMAT_LC3 AUDIO_FORMAT_LHDC">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="44100,48000,96000"/>
                </devicePort>
                <devicePort tagName="A2DP In" type="AUDIO_DEVICE_IN_BLUETOOTH_A2DP" role="source"/>
            </devicePorts>
            <routes>
                <route type="mix" sink="Speaker" sources="primary output"/>
                <route type="mix" sink="BT A2DP Out" sources="primary output,deep_buffer"></route>
                <route type="mix" sink="BT A2DP Headphones" sources="primary output,deep_buffer"/>
                <route type="mix" sink="BT A2DP Speaker" sources="primary output,deep_buffer"/>
            </routes>
        </module>
        <module name="bluetooth_qti" halVersion="2.0">
            <mixPorts>
                <mixPort name="a2dp output" role="source"/>
                <mixPort name="a2dp input" role="sink"/>
            </mixPorts>
            <devicePorts>
                <devicePort tagName="BT A2DP Out" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP" role="sink"
                            encodedFormats="AUDIO_FORMAT_FORCE_AOSP">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="44100,48000,96000"/>
                </devicePort>
                <devicePort tagName="BT A2DP Headphones" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_HEADPHONES" role="sink"
                            encodedFormats="AUDIO_FORMAT_FORCE_AOSP">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="44100,48000,96000"/>
                </devicePort>
                <devicePort tagName="BT A2DP Speaker" type="AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_SPEAKER" role="sink"
                            encodedFormats="AUDIO_FORMAT_FORCE_AOSP">
                    <profile name="" format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="44100,48000,96000"/>
                </devicePort>
            </devicePorts>
            <routes>
                <route type="mix" sink="BT A2DP Out" sources="a2dp output"/>
                <route type="mix" sink="BT A2DP Headphones" sources="a2dp output"/>
                <route type="mix" sink="BT A2DP Speaker" sources="a2dp output"/>
            </routes>
        </module>
    </modules>
</audioPolicyConfiguration>
"""


class PatchAudioPolicyTest(unittest.TestCase):
    def test_converts_marble_qti_policy(self) -> None:
        patched = transform_policy(LEGACY_POLICY, Path("legacy.xml"))
        root = ET.fromstring(patched)
        primary = root.find('.//module[@name="primary"]')
        standard = root.find('.//module[@name="bluetooth"]')

        self.assertIsNotNone(primary)
        self.assertIsNotNone(standard)
        self.assertIsNone(root.find('.//module[@name="bluetooth_qti"]'))
        self.assertIsNotNone(primary.find('.//devicePort[@type="AUDIO_DEVICE_IN_BLUETOOTH_A2DP"]'))
        self.assertIsNotNone(primary.find('.//devicePort[@type="AUDIO_DEVICE_OUT_SPEAKER"]'))

        for device_type, device_tag in zip(DEVICE_TYPES, DEVICE_TAGS):
            offload_port = primary.find(f'.//devicePort[@type="{device_type}"]')
            self.assertIsNotNone(offload_port)
            self.assertEqual(
                offload_port.get("encodedFormats"), " ".join(OFFLOAD_FORMATS)
            )
            self.assertIsNotNone(primary.find(f'.//route[@sink="{device_tag}"]'))
            port = standard.find(f'.//devicePort[@type="{device_type}"]')
            self.assertIsNotNone(port)
            self.assertNotIn("encodedFormats", port.attrib)
            self.assertEqual(
                port.find('profile[@format="AUDIO_FORMAT_PCM_16_BIT"]').get(
                    "samplingRates"
                ),
                "44100,48000,88200,96000,192000",
            )
            self.assertIsNotNone(standard.find(f'.//route[@sink="{device_tag}"]'))

    def test_declares_the_a2dp_switch_mute_duration(self) -> None:
        patched = transform_policy(LEGACY_POLICY, Path("legacy.xml"))
        root = ET.fromstring(patched)
        output = root.find('.//module[@name="bluetooth"]/mixPorts/mixPort[@name="a2dp output"]')
        self.assertIsNotNone(output)
        self.assertEqual(output.get("recommendedMuteDurationMs"), "390")
        # Untouched ports keep their shape.
        other = root.find('.//module[@name="bluetooth"]/mixPorts/mixPort[@name="a2dp input"]')
        self.assertIsNotNone(other)
        self.assertNotIn("recommendedMuteDurationMs", other.attrib)

    def test_replaces_a_foreign_mute_duration(self) -> None:
        patched = transform_policy(LEGACY_POLICY, Path("legacy.xml"))
        foreign = patched.replace(
            'recommendedMuteDurationMs="390"', 'recommendedMuteDurationMs="900"'
        )
        self.assertEqual(transform_policy(foreign, Path("foreign.xml")), patched)

    def test_already_converted_policy_is_unchanged(self) -> None:
        patched = transform_policy(LEGACY_POLICY, Path("legacy.xml"))
        self.assertEqual(transform_policy(patched, Path("patched.xml")), patched)

    def test_adds_rates_to_already_converted_policy(self) -> None:
        patched = transform_policy(LEGACY_POLICY, Path("legacy.xml"))
        missing_high_rates = patched.replace(
            "44100,48000,88200,96000,192000", "44100,48000,96000"
        )
        self.assertEqual(
            transform_policy(missing_high_rates, Path("converted.xml")), patched
        )

    def test_rejects_missing_bluetooth_module(self) -> None:
        invalid = LEGACY_POLICY.replace('name="bluetooth_qti"', 'name="unrelated"')
        with self.assertRaisesRegex(ValueError, "expected one bluetooth or bluetooth_qti"):
            transform_policy(invalid, Path("invalid.xml"))

    def test_rejects_partially_converted_policy(self) -> None:
        invalid = LEGACY_POLICY.replace('name="bluetooth_qti"', 'name="bluetooth"')
        with self.assertRaisesRegex(ValueError, "must not restrict encodedFormats"):
            transform_policy(invalid, Path("partial.xml"))

    def test_adds_le_audio_software_ports(self) -> None:
        patched = transform_policy(LEGACY_POLICY, Path("legacy.xml"))
        standard = ET.fromstring(patched).find('.//module[@name="bluetooth"]')

        for name, role in LE_AUDIO_MIX_PORTS:
            port = standard.find(f'mixPorts/mixPort[@name="{name}"]')
            self.assertEqual(port.get("role"), role)
            self.assertEqual(len(port.findall("profile")), 3)
            for profile in port.findall("profile"):
                self.assertEqual(
                    profile.get("samplingRates"),
                    "8000 16000 24000 32000 44100 48000",
                )
        for tag, device_type, role in LE_AUDIO_DEVICE_PORTS:
            port = standard.find(f'devicePorts/devicePort[@tagName="{tag}"]')
            self.assertEqual(port.get("type"), device_type)
            self.assertEqual(port.get("role"), role)
        for sink, sources in LE_AUDIO_ROUTES:
            route = standard.find(f'routes/route[@sink="{sink}"]')
            self.assertEqual(route.get("sources"), sources)

    def test_rejects_partial_le_audio_ports(self) -> None:
        patched = transform_policy(LEGACY_POLICY, Path("legacy.xml"))
        partial = patched.replace(
            '<devicePort tagName="BLE Speaker Out" '
            'type="AUDIO_DEVICE_OUT_BLE_SPEAKER" role="sink"/>',
            "",
        )
        with self.assertRaisesRegex(ValueError, "unexpected LE Audio ports"):
            transform_policy(partial, Path("partial_le_audio.xml"))

    def test_rejects_le_audio_device_outside_bluetooth_module(self) -> None:
        invalid = LEGACY_POLICY.replace(
            '<devicePort tagName="Speaker"',
            '<devicePort tagName="BLE Headset" '
            'type="AUDIO_DEVICE_OUT_BLE_HEADSET" role="sink"/>\n'
            '                <devicePort tagName="Speaker"',
        )
        with self.assertRaisesRegex(ValueError, "outside the bluetooth module"):
            transform_policy(invalid, Path("primary_ble.xml"))

    def test_rejects_stock_policy_without_offload_format(self) -> None:
        invalid = LEGACY_POLICY.replace(" AUDIO_FORMAT_LDAC ", " ", 1)
        with self.assertRaisesRegex(ValueError, "missing offload formats"):
            transform_policy(invalid, Path("no_ldac.xml"))


if __name__ == "__main__":
    unittest.main()
