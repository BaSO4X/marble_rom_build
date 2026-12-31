#!/usr/bin/env python3
"""Move marble's QTI A2DP software policy to the standard Bluetooth HAL.

The primary module keeps its A2DP hardware ports, limited to the codecs
offloaded to the ADSP; everything else stays on the software encoders. The
standard module also gains the LE Audio software ports.
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


DEVICE_TYPES = (
    "AUDIO_DEVICE_OUT_BLUETOOTH_A2DP",
    "AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_HEADPHONES",
    "AUDIO_DEVICE_OUT_BLUETOOTH_A2DP_SPEAKER",
)
DEVICE_TAGS = (
    "BT A2DP Out",
    "BT A2DP Headphones",
    "BT A2DP Speaker",
)
REQUIRED_RATES = (44100, 48000, 88200, 96000, 192000)
# LHDC keeps the software encoder for Android 17's lossless/32-bit/JAS, and
# SBC/AAC stay on the already verified software path.
OFFLOAD_FORMATS = ("AUDIO_FORMAT_APTX", "AUDIO_FORMAT_APTX_HD", "AUDIO_FORMAT_LDAC")

# LE Audio runs on the same standard software HAL. Output follows Android 12L's
# bluetooth_audio_policy_configuration_7_0.xml; the input port follows its
# Android 13 successor, which the 12L HAL already serves.
LE_AUDIO_MIX_PORTS = (("le audio output", "source"), ("le audio input", "sink"))
LE_AUDIO_DEVICE_PORTS = (
    ("BLE Headset Out", "AUDIO_DEVICE_OUT_BLE_HEADSET", "sink"),
    ("BLE Speaker Out", "AUDIO_DEVICE_OUT_BLE_SPEAKER", "sink"),
    ("BLE Headset In", "AUDIO_DEVICE_IN_BLE_HEADSET", "source"),
)
LE_AUDIO_ROUTES = (
    ("BLE Headset Out", "le audio output"),
    ("BLE Speaker Out", "le audio output"),
    ("le audio input", "BLE Headset In"),
)
LE_AUDIO_FORMATS = (
    "AUDIO_FORMAT_PCM_16_BIT",
    "AUDIO_FORMAT_PCM_24_BIT_PACKED",
    "AUDIO_FORMAT_PCM_32_BIT",
)
LE_AUDIO_RATES = "8000 16000 24000 32000 44100 48000"

# How long AudioPolicy mutes a codec switch. Undeclared it falls back to four
# times the output latency, which here is the headset's own playback delay:
# 1.12 s of silence. The mute still has to outlast the pre-switch PCM queued in
# the mixer, or that stale audio becomes an audible blip. Measured on marble:
# 200 ms leaks, 400 ms is clean.
A2DP_MUTE_DURATION_MS = 390


def fail(message: str) -> None:
    raise ValueError(message)


def parse_xml(text: str, source: Path) -> ET.Element:
    try:
        return ET.fromstring(text)
    except ET.ParseError as error:
        fail(f"invalid audio policy XML {source}: {error}")


def validate_xml(text: str, source: Path, *, allow_legacy: bool) -> None:
    root = parse_xml(text, source)
    primary_modules = [node for node in root.iter("module") if node.get("name") == "primary"]
    standard_modules = [
        node for node in root.iter("module") if node.get("name") == "bluetooth"
    ]
    legacy_modules = [
        node for node in root.iter("module") if node.get("name") == "bluetooth_qti"
    ]
    if len(primary_modules) != 1:
        fail(f"expected one primary module, found {len(primary_modules)}")
    if allow_legacy:
        if (len(standard_modules), len(legacy_modules)) not in ((1, 0), (0, 1)):
            fail(
                "expected one bluetooth or bluetooth_qti module, found "
                f"{len(standard_modules)} and {len(legacy_modules)}"
            )
    elif len(standard_modules) != 1 or legacy_modules:
        fail(
            "expected one bluetooth module and no bluetooth_qti module, found "
            f"{len(standard_modules)} and {len(legacy_modules)}"
        )

    is_legacy = bool(legacy_modules)
    module = (legacy_modules or standard_modules)[0]
    primary = primary_modules[0]

    for device_type, device_tag in zip(DEVICE_TYPES, DEVICE_TAGS):
        primary_ports = [
            node
            for node in primary.iter("devicePort")
            if node.get("type") == device_type and node.get("role") == "sink"
        ]
        primary_routes = [
            node for node in primary.iter("route") if node.get("sink") == device_tag
        ]
        if len(primary_ports) != 1:
            fail(f"expected 1 primary {device_type} port, found {len(primary_ports)}")
        if len(primary_routes) != 1:
            fail(f"expected 1 primary {device_tag} route, found {len(primary_routes)}")
        offload_formats = primary_ports[0].get("encodedFormats", "").split()
        if allow_legacy:
            missing_formats = set(OFFLOAD_FORMATS) - set(offload_formats)
            if missing_formats:
                fail(
                    f"primary {device_type} is missing offload formats: "
                    f"{sorted(missing_formats)}"
                )
        elif offload_formats != list(OFFLOAD_FORMATS):
            fail(f"primary {device_type} must only offload {' '.join(OFFLOAD_FORMATS)}")

        ports = [
            node
            for node in module.iter("devicePort")
            if node.get("type") == device_type and node.get("role") == "sink"
        ]
        if len(ports) != 1:
            fail(f"expected one sink {device_type}, found {len(ports)}")
        if ports[0].get("tagName") != device_tag:
            fail(f"unexpected tagName for {device_type}: {ports[0].get('tagName')}")
        encoded_formats = ports[0].get("encodedFormats")
        if is_legacy and encoded_formats != "AUDIO_FORMAT_FORCE_AOSP":
            fail(f"unexpected legacy encodedFormats for {device_type}: {encoded_formats}")
        if not is_legacy and encoded_formats is not None:
            fail(f"standard {device_type} must not restrict encodedFormats")
        profiles = [
            node
            for node in ports[0].findall("profile")
            if node.get("format") == "AUDIO_FORMAT_PCM_16_BIT"
        ]
        if len(profiles) != 1 or not profiles[0].get("samplingRates"):
            fail(f"expected one PCM profile with samplingRates for {device_type}")
        try:
            rates = {
                int(value)
                for value in re.split(r"[\s,]+", profiles[0].get("samplingRates", "").strip())
                if value
            }
        except ValueError as error:
            fail(f"invalid samplingRates for {device_type}: {error}")
        required_rates = {44100, 48000} if allow_legacy else set(REQUIRED_RATES)
        missing_rates = required_rates - rates
        if missing_rates:
            fail(f"{device_type} is missing required rates: {sorted(missing_rates)}")
        module_routes = [
            node for node in module.iter("route") if node.get("sink") == device_tag
        ]
        if len(module_routes) != 1:
            fail(f"expected one {device_tag} route, found {len(module_routes)}")

    validate_le_audio(root, module, required=not allow_legacy)

    a2dp_outputs = [
        node
        for node in module.iter("mixPort")
        if node.get("name") == "a2dp output" and node.get("role") == "source"
    ]
    if len(a2dp_outputs) != 1:
        fail(f"expected one a2dp output mixPort, found {len(a2dp_outputs)}")
    mute_duration = a2dp_outputs[0].get("recommendedMuteDurationMs")
    if allow_legacy:
        if mute_duration is not None and not mute_duration.isdigit():
            fail(f"unexpected recommendedMuteDurationMs: {mute_duration}")
    elif mute_duration != str(A2DP_MUTE_DURATION_MS):
        fail(
            "a2dp output must declare recommendedMuteDurationMs="
            f"{A2DP_MUTE_DURATION_MS}, found {mute_duration}"
        )


def validate_le_audio(root: ET.Element, module: ET.Element, *, required: bool) -> None:
    """LE Audio ports are either all absent (stock input) or all present once."""
    counts = [
        len([
            node
            for node in module.iter("mixPort")
            if node.get("name") == name and node.get("role") == role
        ])
        for name, role in LE_AUDIO_MIX_PORTS
    ]
    counts += [
        len([
            node
            for node in module.iter("devicePort")
            if node.get("tagName") == tag
            and node.get("type") == device_type
            and node.get("role") == role
        ])
        for tag, device_type, role in LE_AUDIO_DEVICE_PORTS
    ]
    counts += [
        len([
            node
            for node in module.iter("route")
            if node.get("sink") == sink and node.get("sources") == sources
        ])
        for sink, sources in LE_AUDIO_ROUTES
    ]
    allowed = ({1} if required else {0, 1})
    if set(counts) - allowed or len(set(counts)) != 1:
        fail(f"unexpected LE Audio ports in the bluetooth module: {counts}")

    le_audio_types = {device_type for _, device_type, _ in LE_AUDIO_DEVICE_PORTS}
    foreign = [
        node.get("type")
        for other in root.iter("module")
        if other is not module
        for node in other.iter("devicePort")
        if node.get("type") in le_audio_types
    ]
    if foreign:
        fail(f"LE Audio devices declared outside the bluetooth module: {foreign}")


def le_audio_profiles(channel_masks: str) -> str:
    return "".join(
        f'                    <profile name="" format="{audio_format}"\n'
        f'                             samplingRates="{LE_AUDIO_RATES}"\n'
        f'                             channelMasks="{channel_masks}"/>\n'
        for audio_format in LE_AUDIO_FORMATS
    )


LE_AUDIO_MIX_PORTS_XML = (
    '                <mixPort name="le audio output" role="source">\n'
    + le_audio_profiles("AUDIO_CHANNEL_OUT_MONO AUDIO_CHANNEL_OUT_STEREO")
    + "                </mixPort>\n"
    '                <mixPort name="le audio input" role="sink">\n'
    + le_audio_profiles("AUDIO_CHANNEL_IN_MONO AUDIO_CHANNEL_IN_STEREO")
    + "                </mixPort>\n"
)
LE_AUDIO_DEVICE_PORTS_XML = "".join(
    f'                <devicePort tagName="{tag}" type="{device_type}" role="{role}"/>\n'
    for tag, device_type, role in LE_AUDIO_DEVICE_PORTS
)
LE_AUDIO_ROUTES_XML = "".join(
    f'                <route type="mix" sink="{sink}"\n'
    f'                       sources="{sources}"/>\n'
    for sink, sources in LE_AUDIO_ROUTES
)


def insert_before_closing(body: str, tag: str, addition: str) -> str:
    matches = list(re.finditer(rf"^[ \t]*</{tag}>", body, re.MULTILINE))
    if len(matches) != 1:
        fail(f"expected one </{tag}> in the bluetooth module, found {len(matches)}")
    index = matches[0].start()
    return body[:index] + addition + body[index:]


def patch_le_audio_ports(body: str) -> str:
    if 'name="le audio output"' in body:
        return body
    body = insert_before_closing(body, "mixPorts", LE_AUDIO_MIX_PORTS_XML)
    body = insert_before_closing(body, "devicePorts", LE_AUDIO_DEVICE_PORTS_XML)
    return insert_before_closing(body, "routes", LE_AUDIO_ROUTES_XML)


def module_pattern(name: str) -> re.Pattern[str]:
    return re.compile(
        rf'(<module\b(?=[^>]*\bname="{re.escape(name)}")[^>]*>)(.*?)(</module>)',
        re.DOTALL,
    )


def patch_primary_module(text: str) -> str:
    matches = list(module_pattern("primary").finditer(text))
    if len(matches) != 1:
        fail(f"expected one textual primary module, found {len(matches)}")

    match = matches[0]
    body = match.group(2)
    for device_type in DEVICE_TYPES:
        port_pattern = re.compile(
            rf'<devicePort\b(?=[^>]*\btype="{re.escape(device_type)}")'
            r'(?=[^>]*\brole="sink")[^>]*>',
            re.DOTALL,
        )
        port_matches = list(port_pattern.finditer(body))
        if len(port_matches) != 1:
            fail(f"expected one textual primary {device_type}, found {len(port_matches)}")
        port_match = port_matches[0]
        opening, count = re.subn(
            r'(\bencodedFormats=")[^"]*(")',
            rf'\g<1>{" ".join(OFFLOAD_FORMATS)}\g<2>',
            port_match.group(0),
            count=1,
        )
        if count != 1:
            fail(f"expected encodedFormats on primary {device_type}")
        body = body[: port_match.start()] + opening + body[port_match.end() :]

    replacement = match.group(1) + body + match.group(3)
    return text[: match.start()] + replacement + text[match.end() :]


def patch_a2dp_mute_duration(body: str) -> str:
    """Declare the mute AudioPolicy should hold a codec switch for."""
    port_pattern = re.compile(
        r'(<mixPort\b(?=[^>]*\bname="a2dp output")(?=[^>]*\brole="source")[^>]*?)'
        r'(\s*/?>)'
    )
    matches = list(port_pattern.finditer(body))
    if len(matches) != 1:
        fail(f"expected one textual a2dp output mixPort, found {len(matches)}")
    match = matches[0]
    opening = match.group(1)
    if "recommendedMuteDurationMs" in opening:
        opening, count = re.subn(
            r'\brecommendedMuteDurationMs="[^"]*"',
            f'recommendedMuteDurationMs="{A2DP_MUTE_DURATION_MS}"',
            opening,
            count=1,
        )
        if count != 1:
            fail("failed to update the existing recommendedMuteDurationMs")
    else:
        opening += f' recommendedMuteDurationMs="{A2DP_MUTE_DURATION_MS}"'
    return body[: match.start()] + opening + match.group(2) + body[match.end() :]


def patch_policy(text: str) -> str:
    standard_matches = list(module_pattern("bluetooth").finditer(text))
    legacy_matches = list(module_pattern("bluetooth_qti").finditer(text))
    if (len(standard_matches), len(legacy_matches)) not in ((1, 0), (0, 1)):
        fail(
            "expected one textual bluetooth or bluetooth_qti module, found "
            f"{len(standard_matches)} and {len(legacy_matches)}"
        )
    is_legacy = bool(legacy_matches)
    match = (legacy_matches or standard_matches)[0]
    opening = match.group(1)
    body = match.group(2)
    if is_legacy:
        opening, count = re.subn(
            r'(\bname=")bluetooth_qti(")', r'\1bluetooth\2', opening, count=1
        )
        if count != 1:
            fail("failed to rename bluetooth_qti module")

    for device_type, device_tag in zip(DEVICE_TYPES, DEVICE_TAGS):
        port_pattern = re.compile(
            rf'(<devicePort\b(?=[^>]*\btype="{re.escape(device_type)}")'
            rf'(?=[^>]*\btagName="{re.escape(device_tag)}")'
            r'(?=[^>]*\brole="sink")[^>]*>)'
            r'(.*?)'
            r'(</devicePort>)',
            re.DOTALL,
        )
        port_matches = list(port_pattern.finditer(body))
        if len(port_matches) != 1:
            fail(f"expected one textual {device_type}, found {len(port_matches)}")
        port_match = port_matches[0]
        port = port_match.group(0)
        if is_legacy:
            tag_end = port.find(">") + 1
            port_opening, count = re.subn(
                r'\s+encodedFormats="AUDIO_FORMAT_FORCE_AOSP"',
                "",
                port[:tag_end],
                count=1,
            )
            if count != 1:
                fail(f"expected legacy encodedFormats for {device_type}")
            port = port_opening + port[tag_end:]
        rates_pattern = re.compile(r'(\bsamplingRates=")([^"]+)(")')
        rates_matches = list(rates_pattern.finditer(port))
        if len(rates_matches) != 1:
            fail(f"expected one samplingRates attribute for {device_type}")
        rates_match = rates_matches[0]
        try:
            existing = {
                int(value)
                for value in re.split(r"[\s,]+", rates_match.group(2).strip())
                if value
            }
        except ValueError as error:
            fail(f"invalid samplingRates for {device_type}: {error}")
        missing_baseline = {44100, 48000} - existing
        if missing_baseline:
            fail(f"{device_type} is missing baseline rates: {sorted(missing_baseline)}")
        updated = sorted(existing | set(REQUIRED_RATES))
        replacement = rates_match.group(1) + ",".join(map(str, updated)) + rates_match.group(3)
        patched_port = port[: rates_match.start()] + replacement + port[rates_match.end() :]
        body = body[: port_match.start()] + patched_port + body[port_match.end() :]

    body = patch_a2dp_mute_duration(body)
    body = patch_le_audio_ports(body)

    replacement = opening + body + match.group(3)
    text = text[: match.start()] + replacement + text[match.end() :]
    return patch_primary_module(text)


def transform_policy(text: str, source: Path) -> str:
    validate_xml(text, source, allow_legacy=True)
    patched = patch_policy(text)
    validate_xml(patched, source, allow_legacy=False)
    return patched


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="extracted audio_policy_configuration.xml")
    parser.add_argument("output", type=Path, help="patched XML to package")
    args = parser.parse_args()

    raw = args.input.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        fail("UTF-8 BOM is not supported for the audio policy input")
    text = raw.decode("utf-8")
    patched = transform_policy(text, args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(patched.encode("utf-8"))
    print(f"Patched A2DP rates {','.join(map(str, REQUIRED_RATES))}: {args.output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, UnicodeError, ValueError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error
