"""Cameras XMEye/iCSee contra uma camera falsa (127.0.0.1)."""

import io
import logging
import os
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import av  # noqa: E402
from fake_dvrip import Fake, sofia, sofia_frames, sofia_sound  # noqa: E402
from media import sample  # noqa: E402
from test_base import Base, app  # noqa: E402

from seeyoo import backend as backend_module, discovery  # noqa: E402
from seeyoo.camera import Camera  # noqa: E402
from seeyoo.core import dvrip  # noqa: E402
from seeyoo.core.dvrip import DvripError, DvripSession  # noqa: E402
from seeyoo.core.dvrip_live import DvripLiveClient, FrameParser  # noqa: E402
from seeyoo.core.hevc import HevcDepacketizer  # noqa: E402
from seeyoo.core.rtsp import (AUTH_FAILED, FATAL, LIVE, NEED_PASSWORD,  # noqa: E402
                              PROFILE_DVRIP, RECONNECTING)
from seeyoo.store import CameraConfig, Store  # noqa: E402

PW = "S3nh@-de-teste-123"
H264 = sofia_frames(sample("h264", 75), "h264")
HEVC = sofia_frames(sample("hevc", 75), "hevc")

DvripLiveClient.STALL_SECS = 1.5
DvripLiveClient.MAX_BACKOFF = 1
DvripLiveClient.CLAIM_TIMEOUT = 1.0
AGAIN = 1.4  # tempo em que uma nova tentativa ja teria acontecido
real_start = Camera.start


def wait_until(cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not cond():
        time.sleep(0.02)
    return cond()


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Case(unittest.TestCase):
    def setUp(self):
        self.log, self.texts = io.StringIO(), []
        handler = logging.StreamHandler(self.log)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)

    def fake(self, **kw):
        kw.setdefault("password", PW)
        kw.setdefault("live_frames", H264)
        f = Fake(**kw)
        self.addCleanup(f.close)
        return f

    def client(self, fake, password=PW, port=None, **kw):
        states, frames, sounds = [], [], []

        def on_state(kind, msg):
            states.append(kind)
            self.texts.append(msg)

        c = DvripLiveClient("127.0.0.1", port or fake.port, password=password, on_state=on_state,
                            on_access_unit=lambda nals, pts: frames.append((nals, pts)),
                            on_audio=lambda *a: sounds.append(a), **kw)
        c.states, c.frames, c.sounds = states, frames, sounds
        c.start()
        self.addCleanup(self.finish, c)
        return c

    @staticmethod
    def finish(c):
        c.stop()
        c.join(5)

    def no_secret(self, password=PW):
        said = "\n".join(self.texts) + self.log.getvalue()
        self.assertNotIn(password, said)
        self.assertNotIn(sofia(password), said)


class ParserTests(unittest.TestCase):
    def test_quadros_cortados_em_qualquer_ponto(self):
        sound = sofia_sound(b"\xd5" * 160)
        data = b"lixo" + H264[1] + H264[0] + sound + H264[1] + sofia_sound(b"\x7f" * 80, 0x0A, 4)
        for step in (1, 7, 1000, len(data)):
            parser, out = FrameParser(), []
            for i in range(0, len(data), step):
                out += parser.feed(data[i:i + step])
            # o primeiro quadro comum veio antes de um quadro-chave: fica de fora
            self.assertEqual([p[0] for p in out], ["video", "audio", "video", "audio"], step)
            self.assertEqual(out[1][1:3], (8, 8000))
            self.assertEqual(out[3][1:], (0, 16000, b"\x7f" * 80))
            self.assertEqual((out[0][2], out[2][2], parser.codec, parser.fps), (True, False, "h264", 25))

    def test_som_desconhecido_e_tamanho_absurdo(self):
        parser = FrameParser()
        self.assertEqual(parser.feed(sofia_sound(b"1234", 0x77)), [])
        self.assertEqual(parser.feed(b"\x00\x00\x01\xfd\xff\xff\xff\xff" + H264[0])[0][0], "video")


class SessionTests(Case):
    def session(self, f, password=PW):
        return DvripSession("127.0.0.1", password, port=f.port,
                            on_state=lambda kind, msg: self.texts.append(msg))

    def refusal(self, session):
        with self.assertRaises(DvripError) as got:
            session.login()
        self.texts += [str(got.exception), repr(got.exception)]
        return got.exception.kind

    def test_senha_errada_vai_uma_vez_so(self):
        f = self.fake(password="outra")
        first = self.session(f)
        for s in (first, first, self.session(f)):  # nem outra instancia repete
            self.assertEqual(self.refusal(s), dvrip.AUTH_FAILED)
        time.sleep(0.1)
        self.assertEqual((f.logins, f.connections), (1, 1))
        self.no_secret()

    def test_login_sem_resposta_nao_repete(self):
        for mode in ("drop", "garbage", "huge", "nosid", 101):
            f = self.fake(login_mode=mode)
            s = self.session(f, PW + str(mode))
            self.assertEqual(self.refusal(s), dvrip.AUTH_UNKNOWN, mode)
            self.refusal(s)
            self.assertEqual(f.logins, 1, mode)

    def test_cada_recusa_tem_seu_motivo(self):
        for ret, kind in ((205, dvrip.ACCOUNT_LOCKED), (113, dvrip.USER_NOT_FOUND),
                          (106, dvrip.AUTH_FAILED), (207, dvrip.ALREADY_LOGGED_IN),
                          (107, dvrip.PERMISSION_DENIED)):
            self.assertEqual(self.refusal(self.session(self.fake(login_mode=ret), f"p{ret}")), kind)

    def test_sem_senha_nem_conecta(self):
        f = self.fake()
        self.assertEqual(self.refusal(self.session(f, "")), dvrip.NEED_PASSWORD)
        self.assertEqual(f.connections, 0)


class LiveTests(Case):
    def test_video_dos_dois_formatos(self):
        for frames, codec in ((H264, "h264"), (HEVC, "hevc")):
            f = self.fake(live_frames=frames)
            c = self.client(f)
            self.assertTrue(wait_until(lambda: len(c.frames) >= 40), codec)
            self.finish(c)
            self.assertEqual((c.states[-1], c.codec, c.alive), (LIVE, codec, False))
            self.assertTrue(c.is_keyframe(c.frames[0][0]))
            times = [pts for _, pts in c.frames]
            self.assertEqual(times, sorted(set(times)))
            reader, pictures = av.CodecContext.create(codec, "r"), 0
            for nals, _ in c.frames:
                for packet in reader.parse(HevcDepacketizer.annexb(nals)):
                    pictures += len(reader.decode(packet))
            self.assertGreater(pictures, 30, codec)
            self.assertEqual((f.logins, f.connections, f.logouts), (1, 1, 1))
            self.assertIn(("Stop", "Main"), f.monitor)
        self.no_secret()

    def test_som_junto(self):
        mixed = [part for frame in H264 for part in (frame, sofia_sound(b"\xd5" * 160))]
        c = self.client(self.fake(live_frames=mixed))
        self.assertTrue(wait_until(lambda: len(c.sounds) > 10))
        self.assertEqual(c.sounds[0], (8, 0, b"\xd5" * 160, 8000))

    def test_senha_recusada_para(self):
        f = self.fake(password="outra")
        c = self.client(f, PW + "r")
        self.assertTrue(wait_until(lambda: not c.alive))
        time.sleep(AGAIN)
        self.assertEqual((c.states[-1], f.logins, f.claims), (AUTH_FAILED, 1, []))

    def test_login_incerto_para(self):
        f = self.fake(login_mode="drop")
        c = self.client(f, PW + "i")
        self.assertTrue(wait_until(lambda: not c.alive))
        time.sleep(AGAIN)
        self.assertEqual((c.states[-1], f.logins), (FATAL, 1))

    def test_camera_desligada_tenta_de_novo(self):
        f = self.fake()
        c = self.client(f, port=closed_port())
        self.assertTrue(wait_until(lambda: c.states.count(RECONNECTING) >= 2))
        self.assertEqual(f.logins, 0)

    def test_volta_depois_de_cair(self):
        f = self.fake(live_drop_after=8)
        c = self.client(f)
        self.assertTrue(wait_until(lambda: f.logins >= 3 and c.states[-1] == LIVE))
        times = [pts for _, pts in c.frames]
        self.assertEqual(times, sorted(set(times)))
        self.assertNotIn(FATAL, c.states)

    def test_senha_trocada_com_o_app_aberto_para(self):
        f = self.fake(live_drop_after=8, login_script=["ok", 203])
        c = self.client(f, PW)
        self.assertTrue(wait_until(lambda: not c.alive))
        time.sleep(AGAIN)
        self.assertEqual((c.states[-1], f.logins), (AUTH_FAILED, 2))
        dvrip._REJECTED.clear()  # a mesma senha vale nos outros testes

    def test_video_parado_reconecta(self):
        f = self.fake(live_stall_after=10)
        c = self.client(f)
        self.assertTrue(wait_until(lambda: f.logins >= 2))
        self.assertIn(RECONNECTING, c.states)

    def test_segunda_conexao_quando_a_primeira_nao_serve(self):
        for claim, start, logins in (("refuse", True, 1), ("ok", "refuse", 1), ("silent", True, 2),
                                     ("mute", True, 2)):
            f = self.fake(main_claim=claim, main_start_reply=start)
            c = self.client(f)
            self.assertTrue(wait_until(lambda: len(c.frames) > 20), (claim, start))
            self.assertEqual(f.logins, logins, (claim, start))
            self.assertEqual(f.claims[-1][3], "data")
            self.finish(c)

    def test_start_sem_resposta_serve(self):
        f = self.fake(main_start_reply=False)
        c = self.client(f)
        self.assertTrue(wait_until(lambda: len(c.frames) > 20))
        self.assertEqual((f.logins, f.connections), (1, 1))

    def test_video_recusado_nao_fica_tentando(self):
        f = self.fake(live_refuse={"Main"})
        c = self.client(f)
        self.assertTrue(wait_until(lambda: not c.alive))
        time.sleep(AGAIN)
        self.assertEqual((c.states[-1], f.logins), (FATAL, 1))

    def test_mantem_a_conexao_viva_sem_perder_video(self):
        f = self.fake(alive=5)
        c = self.client(f)
        self.assertTrue(wait_until(lambda: f.keepalives >= 1))
        before = len(c.frames)
        self.assertTrue(wait_until(lambda: len(c.frames) > before + 20))
        self.assertNotIn(RECONNECTING, c.states)

    def test_senha_vazia_so_se_a_pessoa_disser(self):
        f = self.fake(password="")
        c = self.client(f, "")
        self.assertTrue(wait_until(lambda: not c.alive))
        self.assertEqual((c.states[-1], f.connections), (NEED_PASSWORD, 0))
        c = self.client(f, "", allow_empty=True)
        self.assertTrue(wait_until(lambda: len(c.frames) > 5))

    def test_canal_do_gravador(self):
        f = self.fake(channels=4)
        c = self.client(f, channel=2)
        self.assertTrue(wait_until(lambda: len(c.frames) > 5))
        self.assertEqual(f.claims[0][4], 2)
        c = self.client(f, channel=4)
        self.assertTrue(wait_until(lambda: not c.alive))
        self.assertEqual(c.states[-1], FATAL)
        self.assertIn("4 canais", self.texts[-1])

    def test_para_rapido(self):
        c = self.client(self.fake())
        self.assertTrue(wait_until(lambda: len(c.frames) > 5))
        t = time.monotonic()
        c.stop()
        self.assertLess(time.monotonic() - t, 0.1)
        c.join(5)
        self.assertLess(time.monotonic() - t, 1)
        self.assertFalse(c.alive)


class MotorTests(Case):
    def moves(self, f):
        return [(m["Command"], m["Parameter"]["Preset"]) for m in f.ptz]

    def test_segurar_soltar_e_trocar(self):
        for claim in ("ok", "refuse"):  # nas duas formas de conexao
            f = self.fake(main_claim=claim, channels=2)
            c = self.client(f, channel=1)
            self.assertTrue(wait_until(lambda: len(c.frames) > 3))
            for command in ("LEFT", "LEFT", "LEFT", "UP", "STOP", "STOP", "ZOOM_IN", "ZOOM_STOP"):
                c.send_ptz(command)
            self.assertTrue(wait_until(lambda: len(f.ptz) >= 6), claim)
            time.sleep(0.1)
            self.assertEqual(self.moves(f), [
                ("DirectionLeft", 65535), ("DirectionLeft", -1), ("DirectionUp", 65535),
                ("DirectionUp", -1), ("ZoomTile", 65535), ("ZoomTile", -1)], claim)
            self.assertEqual(f.ptz[0]["Parameter"]["Channel"], 1)
            before = len(c.frames)
            self.assertTrue(wait_until(lambda: len(c.frames) > before + 10), "o vídeo parou")
            self.finish(c)

    def test_nunca_deixa_girando(self):
        f = self.fake()
        c = self.client(f)
        self.assertTrue(wait_until(lambda: len(c.frames) > 3))
        c.send_ptz("RIGHT")
        self.assertTrue(wait_until(lambda: f.ptz))
        self.finish(c)  # fechou o app com o botao apertado
        self.assertTrue(wait_until(lambda: len(f.ptz) == 2, 1))
        self.assertEqual(self.moves(f)[-1], ("DirectionRight", -1))

    def test_sem_motor_avisa_uma_vez(self):
        told = []
        f = self.fake(ptz_ret=118)
        c = self.client(f, on_no_motor=lambda: told.append(1))
        self.assertTrue(wait_until(lambda: len(c.frames) > 3))
        c.send_ptz("RIGHT")
        self.assertTrue(wait_until(lambda: told))
        for command in ("STOP", "LEFT", "STOP"):
            c.send_ptz(command)
        time.sleep(0.2)
        self.assertEqual((told, len(f.ptz)), ([1], 1))


class AppTests(Base):
    def pump(self, cond, timeout=8):
        end = time.monotonic() + timeout
        while time.monotonic() < end and not cond():
            app.processEvents()
            time.sleep(0.005)
        return cond()

    def camera(self, f, **kw):
        cam = Camera("127.0.0.1", f.port, "", "admin", PW, PROFILE_DVRIP, "Garagem",
                     use_gpu=False, **kw)
        self.addCleanup(cam.close)
        real_start(cam)
        return cam

    def test_imagem_som_e_motor_na_camera_do_app(self):
        mixed = [part for frame in H264 for part in (frame, sofia_sound(b"\xd5" * 160))]
        f = Fake(password=PW, live_frames=mixed)
        self.addCleanup(f.close)
        cam = self.camera(f)
        self.assertTrue(self.pump(lambda: cam.shown > 10 and cam.hasAudio))
        self.assertEqual((cam.status, cam.canMove, cam.canAim), ("live", True, False))
        cam.move("LEFT")
        cam.stopMove()
        self.assertTrue(self.pump(lambda: len(f.ptz) == 2))
        self.assertGreater(cam.picture(100).width(), 0)

    def test_sem_motor_some_o_controle(self):
        f = Fake(password=PW, live_frames=H264, ptz_ret=605)
        self.addCleanup(f.close)
        cam, said = self.camera(f), []
        cam.message.connect(lambda text, url: said.append(text))
        self.assertTrue(self.pump(lambda: cam.shown > 3))
        cam.move("LEFT")
        self.assertTrue(self.pump(lambda: not cam.canMove))
        self.assertIn("não tem motor", said[0])

    def test_cadastro(self):
        b = backend_module.Backend(Store(self.dir))
        form = dict(name="Rua", address="10.0.0.9", profile="dvrip", password="abc", channel="2")
        self.assertEqual(b.addCamera(form), "")
        c = b._store.cameras[0]
        self.assertEqual((c.port, c.channel, c.no_password, c.path), (34567, 1, False, ""))
        self.assertEqual(self.vault.get(c.id), "abc")
        self.assertIn("já está", b.addCamera(form))
        self.assertEqual(b.addCamera(dict(form, channel="3")), "")  # outro canal do gravador
        for bad in ("0", "x", "257"):
            self.assertIn("canal", b.addCamera(dict(form, channel=bad)))
        data = b.cameraData(b.cameras[0])
        self.assertEqual((data["address"], data["channel"], data["noPassword"]), ("10.0.0.9", "2", False))
        # passou a nao ter senha: a antiga sai do cofre
        self.assertEqual(b.updateCamera(c.id, dict(data, password="", noPassword=True)), "")
        self.assertIsNone(self.vault.get(c.id))
        self.assertEqual(b.cameras[0]._xmeye, dict(channel=1, allow_empty=True))
        self.assertEqual(Store(self.dir).cameras[0].no_password, True)

    def test_sem_senha_so_vale_para_xmeye(self):
        fields, _ = backend_module.read_form(dict(address="10.0.0.9", noPassword=True, channel="7"))
        self.assertEqual((fields["port"], fields["no_password"], fields["channel"]), (554, False, 0))
        c = CameraConfig.from_dict(dict(host="a", profile="yoosee", no_password=True, channel=3))
        self.assertEqual((c.no_password, c.channel), (False, 0))
        c = CameraConfig.from_dict(dict(host="a", profile="dvrip", no_password="sim", channel="x"))
        self.assertEqual((c.no_password, c.channel), (False, 0))

    def test_busca_reconhece_pela_porta(self):
        f = Fake()
        self.addCleanup(f.close)
        with mock.patch.object(discovery, "XMEYE_PORT", f.port):
            found = discovery.probe("127.0.0.1", (f.port,))
        self.assertEqual((found.profile, found.label), (PROFILE_DVRIP, "Câmera iCSee/XMEye"))
        time.sleep(0.05)
        self.assertEqual(f.raw_seen, [])  # so abriu a porta: nada foi enviado


if __name__ == "__main__":
    unittest.main()
