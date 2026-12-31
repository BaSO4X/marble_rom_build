#!/usr/bin/env python3
"""Generate the BLE spatializer configuration after patch_audio_policy.py."""

from __future__ import annotations

import argparse
from pathlib import Path
import xml.etree.ElementTree as ET

UUID = 'ccd4cf09-a79d-46c2-9aae-06a1698d6c8f'
ENGINE = 'libswspatializer.so'
PORT = 'le spatializer'
FLAG = 'AUDIO_OUTPUT_FLAG_SPATIALIZER'


def one(nodes, label):
    items = list(nodes)
    if len(items) != 1:
        raise ValueError(f'expected one {label}, found {len(items)}')
    return items[0]


def parse(data, name):
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    root = ET.fromstring(data, parser)
    if root.tag.split('}')[-1] != name:
        raise ValueError(f'expected {name}')
    return root


def xml(root):
    ET.register_namespace('xi', 'http://www.w3.org/2001/XInclude')
    if root.tag.startswith('{'):
        ET.register_namespace('', root.tag[1:].split('}')[0])
    ET.indent(root, space='    ')
    return ET.tostring(root, encoding='utf-8', xml_declaration=True) + b'\n'


def effects(data):
    root = parse(data, 'audio_effects_conf')
    libraries = one(root.findall('{*}libraries'), 'libraries section')
    entries = one(root.findall('{*}effects'), 'effects section')
    for entry in [*libraries, *entries]:
        if (entry.get('name') == 'spatializer' or entry.get('path') == ENGINE
                or entry.get('uuid', '').lower() == UUID):
            raise ValueError('spatializer already declared, verify existing configuration')
    ns = root.tag.removesuffix('audio_effects_conf')
    ET.SubElement(libraries, ns + 'library', name='spatializer', path=ENGINE)
    ET.SubElement(entries, ns + 'effect', name='spatializer', library='spatializer', uuid=UUID)
    return xml(root)


def policy(data):
    root = parse(data, 'audioPolicyConfiguration')
    if any(FLAG in p.get('flags', '') or p.get('name') == PORT for p in root.iter('mixPort')):
        raise ValueError('existing spatial output needs separate review')
    bt = one(root.findall("./modules/module[@name='bluetooth']"), 'Bluetooth module')
    ports = one(bt.findall('mixPorts'), 'Bluetooth mixPorts')
    headset = one(bt.findall("./devicePorts/devicePort[@type='AUDIO_DEVICE_OUT_BLE_HEADSET']"
                             "[@role='sink']"), 'BLE headset output')
    route = one((r for r in bt.findall('./routes/route') if r.get('sink') == headset.get('tagName')
                 and r.get('type') == 'mix'), 'BLE headset route')
    sources = [s.strip() for s in route.get('sources', '').split(',')]
    # Keep the HAL side in the same format as the tested BLE software output.
    # AudioFlinger mixes spatial content internally before the stereo sink.
    fmt = 'AUDIO_FORMAT_PCM_16_BIT'
    stereo = 'AUDIO_CHANNEL_OUT_STEREO'
    for name in sources:
        source = one((p for p in ports.findall('mixPort') if p.get('name') == name
                      and p.get('role') == 'source'), 'BLE source ' + name)
        if any(p.get('format') == fmt and '48000' in p.get('samplingRates', '').split()
               and stereo in p.get('channelMasks', '').split() for p in source.findall('profile')):
            break
    else:
        raise ValueError('missing BLE 48 kHz stereo PCM16 path')
    port = ET.SubElement(ports, 'mixPort', name=PORT, role='source', flags=FLAG)
    ET.SubElement(port, 'profile', name='sa', format=fmt, samplingRates='48000', channelMasks=stereo)
    route.set('sources', route.attrib['sources'] + ',' + PORT)
    return xml(root)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('effects_xml', type=Path)
    cli.add_argument('policy_xml', type=Path)
    cli.add_argument('output_dir', type=Path)
    args = cli.parse_args()
    fx = effects(args.effects_xml.read_bytes())
    routes = policy(args.policy_xml.read_bytes())
    args.output_dir.mkdir()
    (args.output_dir / 'audio_effects.xml').write_bytes(fx)
    (args.output_dir / 'audio_policy_configuration.xml').write_bytes(routes)


if __name__ == '__main__':
    main()
