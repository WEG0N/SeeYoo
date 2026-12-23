"""Dados proprios, importacao do YooFree e preferencias. Usa so pastas temporarias."""

import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import av  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from seeyoo import backend as backend_module, discovery  # noqa: E402
from seeyoo import store as store_module  # noqa: E402
from seeyoo.backend import Backend, parse_address, read_form  # noqa: E402
from seeyoo.camera import Camera  # noqa: E402
from seeyoo.history import History, day_bounds  # noqa: E402
from seeyoo.media import recorder  # noqa: E402
from seeyoo.store import CameraConfig, Store  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication([])


class FakeVault:
    def __init__(self):
        self.data = {("YooFree", "velho"): "segredo", ("YooFree", "recusada"): "errada"}

    def get(self, cam_id, service="SeeYoo"):
        return self.data.get((service, cam_id))

    def set(self, cam_id, password):
        self.data["SeeYoo", cam_id] = password
        return True

    def delete(self, cam_id):
        return self.data.pop(("SeeYoo", cam_id), None) is not None


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name) / "SeeYoo"
        self.old = Path(folder.name) / "YooFree"
        self.old.mkdir()
        self.vault = FakeVault()
        real = backend_module.Backend.__init__

        def tracked(b, *a, **k):
            real(b, *a, **k)
            self.addCleanup(b.shutdown)
        for patch in (mock.patch.object(backend_module.Backend, "__init__", tracked),
                      mock.patch.dict(os.environ, YOOFREE_CONFIG_DIR=str(self.old)),
                      mock.patch.object(store_module, "vault", self.vault),
                      mock.patch.object(backend_module, "vault", self.vault),
                      mock.patch.object(Camera, "start")):
            patch.start()
            self.addCleanup(patch.stop)

    def yoofree(self, *cameras):
        file = self.old / "cameras.json"
        file.write_text(json.dumps({"version": 1, "cameras": cameras}), encoding="utf-8")
        return file


class StoreTests(Base):
    def test_importa_sem_mexer_no_yoofree(self):
        file = self.yoofree(
            dict(id="velho", name="Sala", host="10.0.0.2", port=554, profile="yoosee"),
            dict(id="x", name="iCSee", host="10.0.0.3", port=34567, profile="dvrip", channel=1),
            dict(id="recusada", name="Rua", host="10.0.0.4", profile="rtsp",
                 path="/a?password={senha}", auth_failed=True))
        before, vault_before = file.read_bytes(), dict(self.vault.data)
        s = Store(self.dir)
        self.assertEqual(s.import_from_yoofree(), 3)
        sala, icsee, rua = s.cameras
        self.assertEqual((icsee.profile, icsee.port, icsee.channel), ("dvrip", 34567, 1))
        self.assertNotEqual(sala.id, "velho")
        self.assertEqual(self.vault.get(sala.id), "segredo")
        self.assertIsNone(self.vault.get(rua.id))
        self.assertEqual(file.read_bytes(), before)
        for key, value in vault_before.items():
            self.assertEqual(self.vault.data[key], value)
        self.assertNotIn("segredo", s.path.read_text(encoding="utf-8"))

    def test_importa_uma_vez_so(self):
        self.yoofree(dict(id="velho", name="Sala", host="10.0.0.2", profile="yoosee"))
        s = Store(self.dir)
        s.import_from_yoofree()
        s.cameras.clear()
        s.save()
        self.assertEqual(Store(self.dir).import_from_yoofree(), 0)

    def test_sem_yoofree(self):
        self.assertEqual(Store(self.dir).import_from_yoofree(), 0)

    def test_guarda_e_recupera(self):
        s = Store(self.dir)
        s.add(CameraConfig(name="Sala", host="10.0.0.2", rotation=90))
        s.set_pref("muted", False)
        again = Store(self.dir)
        self.assertEqual(again.cameras, s.cameras)
        self.assertEqual(again.prefs, {"muted": False})

    def test_arquivo_danificado_vira_copia(self):
        self.dir.mkdir()
        (self.dir / "config.json").write_text("{quebrado", encoding="utf-8")
        s = Store(self.dir)
        self.assertTrue(s.problem)
        self.assertEqual((self.dir / "config.corrompido.json").read_text(encoding="utf-8"),
                         "{quebrado")

    def test_arquivo_ilegivel_nao_e_sobrescrito(self):
        self.dir.mkdir()
        (self.dir / "config.json").write_text("importante", encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError):
            s = Store(self.dir)
        s.set_pref("muted", False)
        self.assertEqual((self.dir / "config.json").read_text(encoding="utf-8"), "importante")


class BackendTests(Base):
    def backend(self, *cameras):
        s = Store(self.dir)
        for cam in cameras:
            s.add(cam)
        b = Backend(s)
        b.begin()
        return b

    def test_enderecos(self):
        self.assertEqual(parse_address(" 192.168.1.20 "), ("192.168.1.20", 554))
        self.assertEqual(parse_address("camera.local:8554"), ("camera.local", 8554))
        for bad in ("", "192.168.1", "192.168.1.300", "1.2.3.4:", "1.2.3.4:99999", "a b"):
            self.assertIsNone(parse_address(bad), bad)

    def test_endereco_rtsp_colado(self):
        fields, password = read_form(
            dict(address="rtsp://joao:s%40nha@10.0.0.9:8554/live/ch0?password=x1"))
        self.assertEqual((fields["host"], fields["port"], fields["user"], fields["profile"]),
                         ("10.0.0.9", 8554, "joao", "rtsp"))
        self.assertEqual(password, "s@nha")
        with self.assertRaises(ValueError):
            read_form(dict(address="rtsp://10.0.0.9:porta/x"))

    def test_lembra_som_e_rotacao(self):
        b = self.backend(CameraConfig(host="10.0.0.2"))
        b.current.muted = False
        b.current.rotation = 270
        again = Backend(Store(self.dir))
        again.begin()
        self.assertFalse(again.current.muted)
        self.assertEqual(again.current.rotation, 270)

    def test_senha_recusada_nao_tenta_sozinha(self):
        b = self.backend(CameraConfig(host="10.0.0.2"))
        b.current.passwordRefused.emit()
        Camera.start.reset_mock()
        again = Backend(Store(self.dir))
        again.begin()
        Camera.start.assert_not_called()
        self.assertEqual(again.current.status, "error")
        self.assertTrue(again.current.needsPassword)
        # senha nova: tenta de novo, e o aviso some
        self.assertEqual(again.updateCamera(again.current.config.id,
                                            dict(address="10.0.0.2", password="nova")), "")
        Camera.start.assert_called_once()
        cam = Store(self.dir).cameras[0]
        self.assertFalse(cam.auth_failed)
        self.assertEqual(self.vault.get(cam.id), "nova")
        self.assertNotIn("nova", (self.dir / "config.json").read_text(encoding="utf-8"))

    def test_adiciona_edita_e_remove(self):
        b = self.backend()
        self.assertIsNone(b.current)
        self.assertTrue(b.addCamera(dict(address="192.168.1")))
        self.assertEqual(b.addCamera(dict(address="10.0.0.5", name="Rua", password="p")), "")
        self.assertTrue(b.addCamera(dict(address="10.0.0.5")))  # repetida
        cam = b.current
        Camera.start.reset_mock()
        data = dict(address="10.0.0.5", name="Portão", invertX=True)
        self.assertEqual(b.updateCamera(cam.config.id, data), "")
        Camera.start.assert_not_called()  # so nome e direcao: nao derruba o video
        self.assertIs(b.current, cam)
        self.assertEqual((cam.name, cam.invert), ("Portão", (True, False)))
        self.assertNotIn("password", b.cameraData(cam))
        b.removeCamera(cam.config.id)
        self.assertEqual((b.cameras, b.current, Store(self.dir).cameras), ([], None, []))
        self.assertIsNone(self.vault.get(cam.config.id))

    def test_so_a_camera_aberta_tem_som(self):
        b = self.backend(CameraConfig(host="10.0.0.2"), CameraConfig(host="10.0.0.3"))
        one, two = b.cameras
        self.assertIsNone(b.current)
        self.assertFalse(one._audible or two._audible)
        b.openCamera(two)
        self.assertEqual((one._audible, two._audible), (False, True))

    def test_janela_fora_da_tela_e_ignorada(self):
        b = self.backend()
        b.saveWindow(10, 10, 700, 500, False)
        self.assertEqual(b.windowState()["width"], 700)
        b.saveWindow(90000, 90000, 700, 500, True)
        self.assertEqual(b.windowState(), {"maximized": True})


class ScanTests(Base):
    def serve(self, reply):
        srv = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(srv.close)

        def run():
            try:
                while True:
                    conn, _ = srv.accept()
                    with conn:
                        self.request = conn.recv(2048)
                        conn.sendall(reply)
            except OSError:
                pass
        threading.Thread(target=run, daemon=True).start()
        return srv.getsockname()[1]

    def test_reconhece_yoosee_sem_mandar_senha(self):
        port = self.serve(b'RTSP/1.0 401 Unauthorized\r\nCSeq: 1\r\n'
                          b'WWW-Authenticate: Digest realm="HIipCamera", nonce="1"\r\n\r\n')
        device = discovery.probe("127.0.0.1", (port,))
        self.assertEqual((device.label, device.profile), ("Câmera Yoosee", "yoosee"))
        self.assertNotIn(b"Authorization", self.request)

    def test_ignora_quem_nao_e_camera(self):
        self.assertIsNone(discovery.probe("127.0.0.1", (self.serve(b"HTTP/1.1 400\r\n\r\n"),)))
        self.assertEqual(discovery.describe("1.1.1.1", 554, "RTSP/1.0 200 OK\r\nServer: H264DVR 1.0\r\n").profile, "rtsp")

    def test_busca_chega_na_tela_e_cancela(self):
        def fake(found, progress, cancelled):
            found(discovery.Device("10.0.0.20", 554, "Câmera", "yoosee"))
            found(discovery.Device("10.0.0.3", 10554, "Câmera", "yoosee"))
            progress(1.0)
            return True
        s = Store(self.dir)
        s.add(CameraConfig(host="10.0.0.20"))
        b = Backend(s)
        with mock.patch.object(discovery, "scan", fake):
            b.scanNetwork()
            end = time.monotonic() + 3
            while b.scanning and time.monotonic() < end:
                app.processEvents()
        self.assertEqual([(r["address"], r["added"]) for r in b.scanResults],
                         [("10.0.0.3:10554", False), ("10.0.0.20", True)])
        with mock.patch.object(discovery, "scan", lambda f, p, c: False):
            b.scanNetwork()
            b.cancelScan()
            time.sleep(0.05)
            app.processEvents()
        self.assertEqual((b.scanning, b.scanMessage), (False, ""))


class MoveTests(unittest.TestCase):
    def test_toque_segurar_e_inverter(self):
        cam = Camera("10.0.0.2")
        cam._client = mock.Mock()
        sent = lambda: [c.args[0] for c in cam._client.send_ptz.call_args_list]  # noqa: E731
        cam.move("LEFT")
        cam.stopMove()
        cam.stopMove()  # soltar duas vezes manda um STOP so
        self.assertEqual(sent(), ["LEFT", "STOP"])
        cam.invert = (True, False)
        cam._client.reset_mock()
        cam.move("LEFT")
        cam._repeat_move()  # cedo demais: nao repete
        cam._move_sent -= 1
        cam._repeat_move()
        cam.move("UP")
        cam.stopMove()
        cam.move("ZOOM_IN")
        cam.stopMove()
        self.assertEqual(sent(), ["RIGHT", "RIGHT", "UP", "STOP", "ZOOM_IN", "ZOOM_STOP"])
        cam.move("XYZ")
        self.assertIsNone(cam._moving)

    def test_nao_acumula_comandos_com_a_camera_ocupada(self):
        cam = Camera("10.0.0.2")
        cam._client = mock.Mock()
        cam._onvif = mock.Mock(available=True, busy=1)
        cam.move("LEFT")
        cam._move_sent -= 1
        cam._repeat_move()
        self.assertEqual(cam._onvif.send.call_count, 1)
        cam._onvif.busy = 0
        cam._repeat_move()
        self.assertEqual(cam._onvif.send.call_count, 2)
        cam._move_timer.stop()

    def test_para_sozinha_se_o_soltar_se_perder(self):
        cam = Camera("10.0.0.2")
        cam._client = mock.Mock()
        cam.move("LEFT")
        cam._move_start -= 31
        cam._repeat_move()
        self.assertEqual(cam._client.send_ptz.call_args.args[0], "STOP")
        self.assertFalse(cam._move_timer.isActive())


class RecorderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.dict(os.environ, SEEYOO_MEDIA=folder.name)
        patch.start()
        self.addCleanup(patch.stop)

    def test_nome_seguro_e_sem_sobrescrever(self):
        one = recorder.new_file("foto", 'Sala: "A/B"?', "jpg")
        one.write_bytes(b"x")
        two = recorder.new_file("foto", 'Sala: "A/B"?', "jpg")
        self.assertNotEqual(one, two)
        self.assertEqual(one.parent.name, "SeeYoo")

    def recorder(self):
        rec = recorder.Recorder("Sala")
        self.addCleanup(rec.close)
        return rec

    @staticmethod
    def film(seconds, fps=15, gop=30):
        """(annexb, chave) de um video de teste, com SPS/PPS em cada quadro-chave."""
        enc = av.CodecContext.create("libx264", "w")
        enc.width, enc.height, enc.pix_fmt = 320, 240, "yuv420p"
        enc.time_base, enc.gop_size, enc.max_b_frames = Fraction(1, fps), gop, 0
        enc.options = {"preset": "ultrafast", "tune": "zerolatency",
                       "x264-params": "repeat-headers=1:scenecut=0"}
        out = []
        for i in range(seconds * fps):
            frame = av.VideoFrame.from_ndarray(np.full((360, 320), i % 200, np.uint8), "yuv420p")
            frame.pts = i
            out += [(bytes(p), p.is_keyframe) for p in enc.encode(frame)]
        return out

    def play(self, rec, film, start=1000.0, sound=True, pts0=0):
        """Entrega o filme como a camera faria, com relogios simulados."""
        t = np.arange(16000 // 15 + 1)
        for i, (data, key) in enumerate(film):
            now = start + i / 15
            rec._queue.put(("video", data, pts0 + i * 66_667, "h264", key, now, self.wall + now))
            if sound:
                tone = (np.sin(t * 0.17) * 8000).astype(np.int16)[:1067]
                rec._queue.put(("audio", tone, 16000, now))

    wall = 1_700_000_000 - 1000

    @staticmethod
    def measure(path):
        with av.open(str(path)) as f:
            video = sum(1 for _ in f.decode(video=0))
        with av.open(str(path)) as f:
            sound = sum(x.samples for x in f.decode(audio=0)) / 16000 if f.streams.audio else 0
        return video, sound

    def test_botao_grava_com_som_desde_o_ultimo_quadro_chave(self):
        rec, film = self.recorder(), self.film(6)
        self.play(rec, film[:40])  # quadros-chave em 0 e 30
        path = recorder.new_file("video", "Sala", "mp4")
        rec.start_manual(path)
        for i, (data, key) in enumerate(film[40:], 40):
            now = 1000 + i / 15
            rec._queue.put(("video", data, i * 66_667, "h264", key, now, self.wall + now))
            rec._queue.put(("audio", np.zeros(1067, np.int16), 16000, now))
        rec.stop_manual()
        rec.close()
        self.assertEqual(list(rec.events), [("manual_end", path, "")])
        video, sound = self.measure(path)
        self.assertEqual(video, 60)  # do quadro 30 ao 89
        self.assertAlmostEqual(sound, 4.0, delta=0.3)

    def test_reconexao_nao_corta_a_gravacao_do_botao(self):
        rec, film = self.recorder(), self.film(2)
        path = recorder.new_file("video", "Sala", "mp4")
        rec.start_manual(path)
        self.play(rec, film)
        rec.gap()
        self.play(rec, film, start=1050.0, pts0=900_000_000)  # relogio novo da camera
        rec.stop_manual()
        rec.close()
        self.assertEqual(self.measure(path)[0], 60)
        with av.open(str(path)) as f:
            self.assertAlmostEqual(f.duration / 1e6, 4, delta=0.4)

    def test_continua_divide_em_partes_sem_perder_quadro(self):
        rec, film = self.recorder(), self.film(8)
        rec.set_mode("always")
        with mock.patch.object(recorder, "SEGMENT_SECS", 4):
            self.play(rec, film)
            rec.close()
        closed = [e for e in rec.events if e[0] == "segment_close"]
        self.assertEqual(len(closed), 2)
        self.assertEqual(sum(self.measure(e[1])[0] for e in closed), len(film))
        self.assertAlmostEqual(closed[0][3], closed[1][2], delta=0.1)  # sem buraco
        self.assertEqual(closed[1][4], Path(closed[1][1]).stat().st_size)

    def test_queda_de_energia_preserva_o_que_ja_foi_gravado(self):
        rec, film = self.recorder(), self.film(8)
        rec.set_mode("always")
        self.play(rec, film)
        end = time.monotonic() + 5
        while rec._queue.qsize() and time.monotonic() < end:
            time.sleep(0.02)
        time.sleep(0.1)
        opened = next(e for e in rec.events if e[0] == "segment_open")
        copy = Path(opened[1]).with_name("queda.mp4")  # como estava no disco
        shutil.copy(opened[1], copy)
        self.assertGreaterEqual(self.measure(copy)[0], len(film) - 32)
        history = History(copy.parent / "h.db")
        history.save("a", str(copy), 1000.0, 1000.0, 0, True)
        history.save("a", "sumiu.mp4", 1.0, 1.0, 0, True)
        history.close()
        again = History(copy.parent / "h.db")
        self.addCleanup(again.close)
        rows = again._db.execute("SELECT path, end-start, open FROM segments").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertGreater(rows[0][1], 5)
        self.assertEqual(rows[0][2], 0)

    def test_disco_cheio_avisa(self):
        rec, film = self.recorder(), self.film(1)
        rec.set_mode("always")
        path = recorder.new_file("video", "Sala", "mp4")
        with mock.patch.object(recorder.shutil, "disk_usage", return_value=mock.Mock(free=1)):
            rec.start_manual(path)
            self.play(rec, film)
            rec.close()
        self.assertEqual([e[0] for e in rec.events], ["manual_end", "segment_failed"])
        self.assertFalse(path.exists())


class HistoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.history = History(self.dir / "history.db")
        self.addCleanup(lambda: self.history.close())

    def part(self, name, day, hour, size=100, is_open=False):
        path = self.dir / "Sala" / day / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bytes(size))
        start = day_bounds(day)[0] + hour * 3600
        self.history.save("sala", str(path), start, start + 600, size, is_open)
        return path

    def test_dias_e_partes(self):
        self.part("a.mp4", "2026-12-22", 23.9)  # passa da meia-noite
        self.part("b.mp4", "2026-12-23", 10)
        self.assertEqual(self.history.days("sala"), ["2026-12-22", "2026-12-23"])
        self.assertEqual(len(self.history.segments("sala", "2026-12-23")), 2)
        self.assertEqual(self.history.segments("outra", "2026-12-23"), [])

    def test_limite_apaga_so_as_antigas_do_historico(self):
        old = self.part("a.mp4", "2026-12-20", 1)
        new = self.part("b.mp4", "2026-12-23", 1)
        live = self.part("c.mp4", "2026-12-19", 1, is_open=True)
        mine = old.parent / "minha-copia.mp4"
        mine.write_bytes(b"x")
        with mock.patch.object(History, "_disk_low", return_value=False):
            self.assertEqual(self.history.prune(200), 1)
            self.assertEqual(self.history.prune(200), 0)
        self.assertEqual([p.exists() for p in (old, new, live, mine)], [False, True, True, True])

    def test_indice_danificado_recomeca_sem_apagar_video(self):
        path = self.part("a.mp4", "2026-12-20", 1)
        self.history.close()
        for extra in ("-wal", "-shm"):
            (self.dir / f"history.db{extra}").unlink(missing_ok=True)
        (self.dir / "history.db").write_bytes(b"lixo" * 500)
        self.history = History(self.dir / "history.db")
        self.assertTrue(self.history.problem)
        self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()