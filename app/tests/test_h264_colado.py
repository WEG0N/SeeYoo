"""SPS+PPS+IDR colados num unico FU-A tipo 7 (Yoosee HIipCamera)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from seeyoo.core.h264 import H264Depacketizer  # noqa: E402

SC = b"\x00\x00\x00\x01"
SPS = b"\x27\x64\x00\x32\xad"
PPS = b"\x28\xee\x3c\xb0"
IDR = b"\x25\xb8\x20\x00\x15\x6f"


class GluedKeyframeTest(unittest.TestCase):
    def test_fu_a_com_nals_colados(self):
        d = H264Depacketizer()
        body = (SPS + SC + PPS + SC + IDR)[1:]
        # corta no meio de um start code, o pior caso
        cut = len(SPS) + 1
        self.assertIsNone(d.on_rtp_payload(b"\x3c\x87" + body[:cut], False, 1))
        au = d.on_rtp_payload(b"\x3c\x47" + body[cut:], True, 1)
        self.assertEqual(au.nals, [SPS, PPS, IDR])
        self.assertTrue(d.is_keyframe(au.nals))

    def test_nal_unico_colado(self):
        au = H264Depacketizer().on_rtp_payload(SPS + SC + PPS + SC + IDR, True, 1)
        self.assertEqual(au.nals, [SPS, PPS, IDR])

    def test_nal_normal_fica_intacto(self):
        nal = b"\x21\xe0\x00\x00\x03\x01\x00"
        au = H264Depacketizer().on_rtp_payload(nal, True, 1)
        self.assertEqual(au.nals, [nal])


if __name__ == "__main__":
    unittest.main()
