import unittest
import xml.etree.ElementTree as ET

import prepare

FX = b'''<audio_effects_conf xmlns="http://schemas.android.com/audio/audio_effects_conf/v2_0">
  <libraries><library name="dap" path="libhwdap.so"/></libraries>
  <effects><effect name="dap" library="dap" uuid="123"/></effects>
</audio_effects_conf>'''
POLICY = b'''<audioPolicyConfiguration xmlns:xi="http://www.w3.org/2001/XInclude">
  <modules><module name="bluetooth"><mixPorts>
    <mixPort name="headphones" role="source">
      <profile format="AUDIO_FORMAT_PCM_16_BIT" samplingRates="16000 48000"
               channelMasks="AUDIO_CHANNEL_OUT_MONO AUDIO_CHANNEL_OUT_STEREO"/>
    </mixPort><mixPort name="recorder" role="sink"/>
  </mixPorts><devicePorts>
    <devicePort type="AUDIO_DEVICE_OUT_BLE_HEADSET" role="sink" tagName="Earphones"/>
  </devicePorts><routes>
    <route type="mix" sink="Earphones" sources="headphones"/>
    <route type="mix" sink="Speaker" sources="headphones"/>
    <route type="mix" sink="recorder" sources="Mic"/>
  </routes></module></modules><xi:include href="volumes.xml"/>
</audioPolicyConfiguration>'''


class SpatialTest(unittest.TestCase):
    def test_effects(self):
        data = prepare.effects(FX)
        root = ET.fromstring(data)
        self.assertEqual([e.get('uuid') for e in root.findall('.//{*}effect')], ['123', prepare.UUID])
        self.assertEqual([e.get('path') for e in root.findall('.//{*}library')],
                         ['libhwdap.so', prepare.ENGINE])
        self.assertEqual(root[0][1].tag, root[0][0].tag)
        self.assertRaises(ValueError, prepare.effects, data)
        self.assertRaises(ValueError, prepare.effects, FX.replace(b'123', prepare.UUID.encode()))

    def test_only_headset(self):
        data = prepare.policy(POLICY)
        root = ET.fromstring(data)
        self.assertEqual([r.get('sources') for r in root.iter('route')],
                         ['headphones,le spatializer', 'headphones', 'Mic'])
        self.assertEqual(root.find('.//{*}include').get('href'), 'volumes.xml')
        port, = [m for m in root.iter('mixPort') if m.get('flags') == prepare.FLAG]
        self.assertEqual(port[0].get('samplingRates'), '48000')
        self.assertRaises(ValueError, prepare.policy, data)

    def test_reject_unknown_topology(self):
        for changed in (POLICY.replace(b'48000', b'148000'), POLICY.replace(b'16_BIT', b'32_BIT'),
                        POLICY.replace(b'HEADSET', b'SPEAKER'), POLICY.replace(b'bluetooth', b'primary'),
                        POLICY.replace(b'sources="headphones"', b'sources="missing"'),
                        POLICY.replace(b'sink="Speaker"', b'sink="Earphones"')):
            with self.subTest(data=changed):
                self.assertRaises(ValueError, prepare.policy, changed)


if __name__ == '__main__':
    unittest.main()
