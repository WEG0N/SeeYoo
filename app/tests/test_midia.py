"""Som, quadros e trilha de audio do RTSP, sem camera real."""
import os
import socket
import threading
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import av  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat  # noqa: E402

from seeyoo.camera import ParameterSets  # noqa: E402
from seeyoo.core.rtsp import CodecProbe, RtspClient  # noqa: E402
from seeyoo.media.audio import RateDetector, decode_g711  # noqa: E402
from seeyoo.media.video import to_qt  # noqa: E402


class G711(unittest.TestCase):
    def test_igual_ao_ffmpeg(self):
        every = bytes(range(256))
        for pt, name in ((0, "pcm_mulaw"), (8, "pcm_alaw")):
            codec = av.CodecContext.create(name, "r")
            codec.sample_rate, codec.layout = 8000, "mono"
            ref = codec.decode(av.Packet(every))[0].to_ndarray().ravel()
            np.testing.assert_array_equal(decode_g711(pt, every), ref, name)

    def test_outro_formato_nao_vira_ruido(self):
        self.assertIsNone(decode_g711(97, b"\x00\x01"))


class Rate(unittest.TestCase):
    def detect(self, rate, burst=20):
        d, ts = RateDetector(), 2 ** 32 - 5000  # o relogio da a volta no meio
        for _ in range(burst):  # lote atrasado que a camera despeja no inicio
            d.observe(0.0, ts % 2 ** 32)
            ts += 512
        t = 0.0
        while d.rate is None and t < 10:
            t += 512 / rate
            ts += 512
            d.observe(t, ts % 2 ** 32)
        return d.rate

    def test_taxas(self):
        self.assertEqual(self.detect(8000), 8000)
        self.assertEqual(self.detect(16000), 16000)


class Frames(unittest.TestCase):
    def test_planos_e_faixa_de_cor(self):
        for fmt, full in (("yuv420p", False), ("yuvj420p", True), ("nv12", False)):
            src = av.VideoFrame(130, 98, fmt)  # largura que exige sobra na linha
            for i, p in enumerate(src.planes):
                p.update(bytes([40 + 50 * i]) * p.buffer_size)
            out = to_qt(src)
            self.assertEqual((out.width(), out.height()), (130, 98))
            is_full = (out.surfaceFormat().colorRange()
                       == QVideoFrameFormat.ColorRange.ColorRange_Full)
            self.assertEqual(is_full, full, fmt)
            out.map(QVideoFrame.MapMode.ReadOnly)
            for i in range(out.planeCount()):
                self.assertEqual(bytes(out.bits(i)[:65]), bytes([40 + 50 * i]) * 65)
            out.unmap()


class Params(unittest.TestCase):
    def test_reanexa_no_quadro_chave(self):
        p, sps, pps, idr = ParameterSets(), b"\x67a", b"\x68b", b"\x65c"
        p.apply([sps], "h264", False)
        p.apply([pps], "h264", False)
        self.assertEqual(p.apply([idr], "h264", True), [sps, pps, idr])
        self.assertEqual(p.apply([sps, pps, idr], "h264", True), [sps, pps, idr])


class FakeCamera:
    """RTSP minimo. audio='ok' aceita a trilha 2; 'fecha' derruba a conexao."""

    def __init__(self, audio, slices=0):
        self.audio, self.requests, self.slices = audio, [], slices
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.talk, args=(conn,), daemon=True).start()

    def talk(self, conn):
        with conn, conn.makefile("rb") as f:
            while True:
                lines = []
                while (line := f.readline().strip()):
                    lines.append(line.decode())
                if not lines:
                    return
                method, url = lines[0].split()[:2]
                self.requests.append((method, url.rsplit("/", 1)[-1]))
                ch = "0-1"
                if url.endswith("track2"):
                    if self.audio == "fecha":
                        return
                    ch = "2-3"
                conn.sendall(f"RTSP/1.0 200 OK\r\nCSeq: 1\r\nSession: 9\r\n"
                             f"Transport: RTP/AVP;interleaved={ch}\r\n\r\n".encode())
                if method == "PLAY":
                    for i in range(self.slices):  # entrou logo apos um IDR
                        self.rtp(conn, 0, 96, bytes([0x21, 0xE0 + i % 32, 9, 9]))
                    self.rtp(conn, 0, 96, b"\x67\x64\x00\x32")
                    self.rtp(conn, 0, 96, b"\x68\xee\x3c\xb0")
                    self.rtp(conn, 0, 96, b"\x65\xb8\x20\x00")
                    self.rtp(conn, 2, 8, b"\xd5" * 160)

    @staticmethod
    def rtp(conn, channel, pt, payload):
        pkt = bytes([0x80, 0x80 | pt, 0, 1, 0, 0, 0, 7, 0, 0, 0, 1]) + payload
        conn.sendall(bytes([0x24, channel]) + len(pkt).to_bytes(2, "big") + pkt)


class AudioTrack(unittest.TestCase):
    def test_entrar_longe_do_quadro_chave_nao_vira_hevc(self):
        codecs = []
        self.run_client("ok", lambda a, s: s, slices=60, on_codec=codecs.append)
        self.assertEqual(codecs, ["h264"])

    def test_fatias_hevc_continuam_hevc(self):
        for first in (0x02, 0x00, 0x12):
            probe = CodecProbe()
            for _ in range(3):
                probe.observe(first, 900, 0x01)
            self.assertEqual(probe.verdict, "hevc")

    def run_client(self, mode, done, slices=0, **kw):
        cam, aus, sound = FakeCamera(mode, slices), [], []
        c = RtspClient("127.0.0.1", cam.port, on_access_unit=lambda n, p: aus.append(n),
                       on_audio=lambda *a: sound.append(a), **kw)
        c.start()
        end = time.time() + 6
        while time.time() < end and not done(aus, sound):
            time.sleep(0.02)
        c.stop()
        c.join(3)
        cam.srv.close()
        return cam, aus, sound

    def test_som_chega_separado_do_video(self):
        _, aus, sound = self.run_client("ok", lambda a, s: a and s)
        self.assertTrue(aus)
        self.assertEqual(sound[0], (8, 7, b"\xd5" * 160))

    def test_camera_que_recusa_som_continua_com_video(self):
        cam, aus, sound = self.run_client("fecha", lambda a, s: a)
        self.assertTrue(aus, "o vídeo tem que voltar sem o som")
        self.assertFalse(sound)
        self.assertEqual(sum(u == "track2" for _, u in cam.requests), 1)


if __name__ == "__main__":
    unittest.main()
