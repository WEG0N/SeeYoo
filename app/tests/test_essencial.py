"""Gravar com movimento, trechos, protecao, privacidade, queda da camera e backup."""

import json
import sqlite3
import sys
import time
import unittest
import winreg
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import av  # noqa: E402
import numpy as np  # noqa: E402
import test_base  # noqa: E402  (prepara o caminho do SeeYoo e o QGuiApplication)
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from seeyoo import backend as backend_module, startup  # noqa: E402
from seeyoo.backend import Backend  # noqa: E402
from seeyoo.camera import Camera  # noqa: E402
from seeyoo.history import History, day_bounds  # noqa: E402
from seeyoo.media import clip, recorder  # noqa: E402
from seeyoo.store import CameraConfig, Store  # noqa: E402

FPS = 15


class Films(test_base.RecorderTests):
    """So os ajudantes de RecorderTests, sem repetir os testes dele."""

    @classmethod
    def film(cls, seconds, gop=30):
        return test_base.RecorderTests.film(seconds, FPS, gop)


for name in [n for n in dir(Films) if n.startswith("test_")]:
    setattr(Films, name, None)


class MotionRecordingTests(Films):
    def run_with(self, seconds, moves):
        """moves: {segundo: ativo}. Relogio simulado, com o filme de 2 s por grupo."""
        rec, film = self.recorder(), self.film(seconds)
        rec.set_mode("motion")
        for i, (data, key) in enumerate(film):
            now = 1000 + i / FPS
            if i % FPS == 0 and i // FPS in moves:
                rec._queue.put(("motion", moves[i // FPS], now))
            rec._queue.put(("video", data, i * 66_667, "h264", key, now, self.wall + now))
            rec._queue.put(("audio", np.zeros(1067, np.int16), 16000, now))
        rec.close()
        zero = self.wall + 1000
        return [(e[1], e[2] - zero, e[3] - zero) for e in rec.events if e[0] == "segment_close"]

    def test_guarda_antes_e_depois_do_movimento(self):
        (path, start, end), = self.run_with(40, {15: True, 20: False})
        self.assertTrue(8 <= start <= 10, start)     # 5 s antes, no quadro-chave
        self.assertTrue(23.9 <= end <= 26.2, end)      # 4 s depois, no quadro-chave
        self.assertEqual(self.measure(path)[0], round((end - start) * FPS))

    def test_sem_movimento_nao_grava(self):
        self.assertEqual(self.run_with(20, {}), [])

    def test_movimentos_seguidos_nao_repetem_imagem(self):
        parts = self.run_with(40, {10: True, 12: False, 18: True, 20: False})
        self.assertEqual(len(parts), 2)
        self.assertGreaterEqual(parts[1][1], parts[0][2] - 0.1)
        self.assertLess(parts[1][1], 17)


class ClipTests(Films):
    def setUp(self):
        super().setUp()
        rec, film = self.recorder(), self.film(24)
        rec.set_mode("always")
        with mock.patch.object(recorder, "SEGMENT_SECS", 8):
            self.play(rec, film)
            rec.close()
        self.parts = [e[1:4] for e in rec.events if e[0] == "segment_close"]
        self.zero = self.parts[0][1]
        self.out = recorder.new_file("video", "Sala trecho", "mp4")

    def test_atravessa_tres_partes_com_som(self):
        self.assertEqual(len(self.parts), 3)
        seconds = clip.export(self.parts, self.zero + 5, self.zero + 19, self.out)
        self.assertAlmostEqual(seconds, 15, delta=0.3)  # comeca no quadro-chave dos 4 s
        video, sound = self.measure(self.out)
        self.assertAlmostEqual(video, 15 * FPS, delta=2)
        self.assertAlmostEqual(sound, 15, delta=0.5)
        with av.open(str(self.out)) as f:
            times = [float(p.pts * p.time_base) for p in f.demux(video=0) if p.size]
        self.assertLess(max(b - a for a, b in zip(times, times[1:])), 0.15)  # sem travada
        self.assertGreater(min(b - a for a, b in zip(times, times[1:])), 0)

    def test_dentro_de_uma_parte(self):
        seconds = clip.export(self.parts, self.zero + 10.5, self.zero + 12, self.out)
        self.assertAlmostEqual(seconds, 2, delta=0.3)
        self.assertGreater(self.measure(self.out)[0], 25)

    def test_nada_no_intervalo_ou_cancelado_nao_deixa_arquivo(self):
        self.assertEqual(clip.export(self.parts, self.zero + 90, self.zero + 95, self.out), 0)
        self.assertEqual(clip.export(self.parts, self.zero, self.zero + 9, self.out,
                                     lambda: True), 0)
        self.assertFalse(self.out.exists())

    def test_formato_diferente_avisa(self):
        real, seen = clip._signature, []

        def changed(stream):
            seen.append(1)
            return real(stream) + (len(seen),)
        with mock.patch.object(clip, "_signature", changed), \
                self.assertRaises(clip.FormatChanged):
            clip.export(self.parts, self.zero + 1, self.zero + 19, self.out)
        self.assertFalse(self.out.exists())


class ProtectionTests(test_base.HistoryTests):
    def test_protegida_nao_e_apagada_nem_conta(self):
        kept = self.part("a.mp4", "2026-12-20", 1)
        old = self.part("b.mp4", "2026-12-21", 1)
        new = self.part("c.mp4", "2026-12-22", 1)
        start = day_bounds("2026-12-20")[0] + 3600
        self.assertEqual(self.history.protect("sala", start + 5, start + 9, True), 1)
        self.history.save("sala", str(kept), start, start + 600, 100, False)  # nao perde a marca
        self.assertEqual((self.history.total(), self.history.total(protected=True)), (200, 100))
        with mock.patch.object(History, "_disk_low", return_value=False):
            self.history.prune(100)
        self.assertEqual([p.exists() for p in (kept, old, new)], [True, False, True])

    def test_historico_da_versao_anterior(self):
        self.history.close()
        file = self.dir / "antigo.db"
        db = sqlite3.connect(file)
        db.executescript(
            "CREATE TABLE segments (path TEXT PRIMARY KEY, camera TEXT NOT NULL, start REAL NOT "
            "NULL, end REAL NOT NULL, size INTEGER NOT NULL, open INTEGER NOT NULL);"
            "CREATE TABLE events (id INTEGER PRIMARY KEY, camera TEXT NOT NULL, start REAL NOT "
            "NULL, end REAL NOT NULL);"
            "INSERT INTO segments VALUES ('x.mp4','sala',1000,1600,5,0);")
        db.close()
        self.history = History(file)
        self.assertEqual(self.history.problem, "")
        self.assertEqual(self.history.total(), 5)
        event = self.history.begin_event("sala", time.time())
        self.history.end_event(event, time.time(), "01")
        self.assertEqual(self.history.protect("sala", 0, 2000, True), 1)


for name in [n for n in dir(test_base.HistoryTests) if n.startswith("test_")]:
    setattr(ProtectionTests, name, None)


class BackendTests(test_base.Base):
    def setUp(self):
        super().setUp()
        self.store = Store(self.dir)
        self.store.add(CameraConfig(host="10.0.0.2", name="Sala", record="always"))
        self.backend = Backend(self.store)
        self.backend.begin()
        self.backend._timer.stop()  # os testes batem o relogio a mao
        self.cam = self.backend.current
        self.troubles = []
        self.backend.trouble.connect(lambda *a: self.troubles.append(a[1]))

    def test_configuracao_antiga_continua_gravando(self):
        old = CameraConfig.from_dict(dict(host="10.0.0.2", continuous=True))
        self.assertEqual(old.record, "always")
        self.assertEqual(CameraConfig.from_dict(dict(host="a", record="xx")).record, "off")

    def test_gravar_com_movimento_liga_a_deteccao_sem_avisos(self):
        self.backend.setRecordMode(self.cam, "motion")
        c = Store(self.dir).cameras[0]
        self.assertEqual((c.record, c.motion, c.motion_alert), ("motion", True, False))
        self.assertTrue(self.cam._motion_setup[0])
        self.backend.setAlerts(self.cam, dict(motion=False))
        self.assertEqual((self.cam.recordMode, Store(self.dir).cameras[0].record), ("off", "off"))

    def test_camera_fora_do_ar_avisa_uma_vez_e_avisa_a_volta(self):
        self.cam._set_status("offline", "")
        for _ in range(backend_module.OFFLINE_SECS - 1):
            self.backend._tick()
        self.assertEqual(self.troubles, [])
        for _ in range(100):
            self.backend._tick()
        self.assertEqual(self.troubles, ["Sem imagem: Sala"])
        self.cam._set_status("live", "")
        self.backend._tick()
        self.backend._tick()
        self.assertEqual(self.troubles, ["Sem imagem: Sala", "A imagem voltou: Sala"])

    def test_queda_curta_ou_aviso_desligado_nao_avisa(self):
        self.cam._set_status("offline", "")
        for _ in range(20):
            self.backend._tick()
        self.cam._set_status("live", "")
        self.backend._tick()
        self.backend.offlineAlert = False
        self.cam._set_status("error", "")
        for _ in range(90):
            self.backend._tick()
        self.assertEqual(self.troubles, [])

    def test_privacidade_para_tudo_e_volta_sozinha(self):
        Camera.start.reset_mock()
        with mock.patch.object(Camera, "stop") as stop:
            self.backend.setPrivacy(15)
            stop.assert_called()
        self.assertTrue(self.backend.privacy)
        self.assertEqual(self.cam.status, "private")
        for _ in range(90):
            self.backend._tick()
        self.assertEqual(self.troubles, [])
        again = Backend(Store(self.dir))  # reabrir o app nao acaba com a privacidade
        again.begin()
        again._timer.stop()
        self.assertEqual(again.current.status, "private")
        Camera.start.assert_not_called()
        with mock.patch.object(backend_module.time, "time", return_value=time.time() + 901):
            self.backend._tick()
        self.assertFalse(self.backend.privacy)
        Camera.start.assert_called_once()

    def test_privado_nao_conecta_nem_se_mandarem(self):
        mock.patch.stopall()
        with mock.patch("seeyoo.camera.rtsp.RtspClient") as client:
            self.backend.setPrivacy(-1)
            self.cam.start()
            client.assert_not_called()

    def test_backup_vai_e_volta_sem_senha(self):
        self.vault.set(self.cam.config.id, "segredo")
        self.backend.setAlerts(self.cam, dict(motion=True, level="alta", chime="sino",
                                              cells=[True] + [False] * 143))
        file = Path(self.dir).parent / "copia.json"
        url = QUrl.fromLocalFile(str(file))
        self.assertEqual(self.backend.saveBackup(url), "")
        self.assertNotIn("segredo", file.read_text(encoding="utf-8"))
        before, cam_id = self.cam.config, self.cam.config.id
        self.backend.addCamera(dict(address="10.0.0.9", name="Outra"))
        self.backend.theme = "dark"
        self.assertEqual(self.backend.restoreBackup(url), "")
        self.assertEqual([c.config for c in self.backend.cameras], [before])
        self.assertEqual(self.backend.current.config.id, cam_id)
        self.assertEqual(self.vault.get(cam_id), "segredo")
        saved = json.loads((self.dir / "config.antes.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["cameras"]), 2)

    def test_arquivo_errado_nao_muda_nada(self):
        file = Path(self.dir).parent / "outro.json"
        for text in ("{}", "lixo", '{"app":"SeeYoo","cameras":[{"host":""}],"prefs":{}}',
                     '{"app":"SeeYoo","cameras":[{"host":"a b"}],"prefs":{}}'):
            file.write_text(text, encoding="utf-8")
            self.assertTrue(self.backend.restoreBackup(QUrl.fromLocalFile(str(file))), text)
        self.assertIs(self.backend.current, self.cam)
        self.assertEqual(len(Store(self.dir).cameras), 1)

    def test_salvar_trecho_sem_gravacao_explica(self):
        with mock.patch.object(recorder, "new_file", return_value=Path(self.dir) / "x.mp4"):
            self.backend.saveClip(self.cam, "2026-12-23", 10, 20)
            self.assertTrue(self.backend.exporting)
            QTest.qWait(300)
        self.assertFalse(self.backend.exporting)
        self.assertIn("não há gravação", self.backend.notice)


class StartupTests(unittest.TestCase):
    BASE = r"Software\SeeYooTeste"

    def setUp(self):
        for name, key in (("RUN", r"\Run"), ("APPROVED", r"\Approved")):
            patch = mock.patch.object(startup, name, self.BASE + key)
            patch.start()
            self.addCleanup(patch.stop)
            self.addCleanup(self.forget, self.BASE + key)

    @staticmethod
    def forget(key):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            pass

    def test_liga_desliga_e_respeita_o_gerenciador(self):
        self.assertFalse(startup.enabled())
        startup.set_enabled(True)
        self.assertTrue(startup.enabled())
        self.assertTrue(startup._read(startup.RUN).endswith('main.py" --escondido'))
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, startup.APPROVED) as k:
            winreg.SetValueEx(k, "SeeYoo", 0, winreg.REG_BINARY, b"\x03" + bytes(11))
        self.assertFalse(startup.enabled())
        startup.set_enabled(True)
        self.assertTrue(startup.enabled())
        with mock.patch.object(startup, "command", return_value="outro lugar"):
            startup.refresh()
            self.assertEqual(startup._read(startup.RUN), "outro lugar")
        startup.set_enabled(False)
        startup.set_enabled(False)
        startup.refresh()
        self.assertFalse(startup.enabled())


if __name__ == "__main__":
    unittest.main()
