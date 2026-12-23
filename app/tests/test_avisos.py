"""Som alto, camera tapada ou virada, horario, som do aviso e lista de eventos."""

import sys
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import test_base  # noqa: E402  (prepara o caminho do SeeYoo e o QGuiApplication)
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from seeyoo import backend as backend_module, chime  # noqa: E402
from seeyoo.backend import Backend, in_schedule, read_time  # noqa: E402
from seeyoo.history import History  # noqa: E402
from seeyoo.media import loudness, recorder, tamper  # noqa: E402
from seeyoo.store import CameraConfig, Store  # noqa: E402

RATE = 16000


class LoudnessTests(unittest.TestCase):
    def setUp(self):
        self.random = np.random.default_rng(3)
        self.now = 0.0
        self.changes = []

    def detector(self, level="media"):
        return loudness.LoudnessDetector(lambda *a: self.changes.append(a), level)

    def play(self, det, seconds, db):
        """Chiado nesse nivel, em pacotes de 40 ms como os da camera."""
        for _ in range(round(seconds / 0.04)):
            x = self.random.normal(0, 32768 * 10 ** (db / 20), 640)
            det.feed(np.clip(x, -32768, 32767).astype(np.int16), RATE, self.now)
            self.now += 0.04

    def test_latido_na_sala_quieta(self):
        det = self.detector()
        self.play(det, 20, -42)
        self.assertEqual(self.changes, [])
        begin = self.now
        for _ in range(3):
            self.play(det, 0.3, -14)
            self.play(det, 0.5, -42)
        self.play(det, 10, -42)
        self.assertEqual([c[0] for c in self.changes], [True, False])  # um evento so
        self.assertLess(self.changes[0][1] - begin, 0.35)
        self.assertGreater(self.changes[1][1] - self.changes[0][1], loudness.QUIET_SECS)

    def test_estalo_e_conversa_baixa_nao_contam(self):
        det = self.detector()
        self.play(det, 10, -42)
        self.play(det, 0.08, -10)
        self.play(det, 5, -30)
        self.assertEqual(self.changes, [])

    def test_barulho_que_continua_vira_o_normal(self):
        det = self.detector()
        self.play(det, 30, -45)
        self.play(det, 60, -15)  # aspirador
        self.assertEqual([c[0] for c in self.changes], [True, False])
        self.assertLess(self.changes[1][1], 30 + 25)

    def test_sensibilidade(self):
        for level, count in (("baixa", 0), ("media", 0), ("alta", 1)):
            self.changes.clear()
            det = self.detector(level)
            self.play(det, 10, -45)
            self.play(det, 0.5, -29)
            self.assertEqual(len(self.changes), count, level)

    def test_conexao_caiu(self):
        det = self.detector()
        self.play(det, 10, -45)
        self.play(det, 0.5, -10)
        det.finish(self.now)
        det.finish(self.now)
        self.assertEqual([c[0] for c in self.changes], [True, False])


class TamperTests(unittest.TestCase):
    def setUp(self):
        self.random = np.random.default_rng(5)
        self.scene = np.full((360, 640), 90, np.float32)
        for _ in range(40):  # moveis: retangulos espalhados
            y, x = self.random.integers(0, 320), self.random.integers(0, 580)
            h, w = self.random.integers(20, 120), self.random.integers(20, 160)
            self.scene[y:y + h, x:x + w] = self.random.integers(20, 230)
        self.now = 0.0
        self.changes = []
        self.det = tamper.TamperDetector(lambda *a: self.changes.append(a))
        self.run_for(20, self.scene)

    def run_for(self, seconds, image, noise=3):
        for _ in range(seconds):
            frame = np.clip(image + self.random.normal(0, noise, image.shape), 0, 255)
            self.assertTrue(self.det.wants(self.now))
            self.det.feed(frame.astype(np.uint8), self.now)
            self.now += tamper.SAMPLE_SECS

    def kinds(self):
        return [c[0] for c in self.changes]

    def test_tapada_e_destapada(self):
        begin = self.now
        self.run_for(20, self.scene * 0 + 12)
        self.assertEqual(self.kinds(), [True])
        self.assertAlmostEqual(self.changes[0][1] - begin, tamper.WAIT_SECS, delta=1.5)
        self.run_for(6, self.scene)
        self.assertEqual(self.kinds(), [True, False])

    def test_mao_passando_nao_conta(self):
        for _ in range(4):
            self.run_for(5, self.scene * 0 + 60)
            self.run_for(4, self.scene)
        self.assertEqual(self.changes, [])

    def test_virada(self):
        self.run_for(15, np.roll(self.scene, 120, axis=1))
        self.assertEqual(self.kinds(), [True])
        self.run_for(tamper.ACCEPT_SECS + 5, np.roll(self.scene, 120, axis=1))
        self.assertEqual(self.kinds(), [True, False])  # aceitou a posicao nova
        self.run_for(20, np.roll(self.scene, 120, axis=1))
        self.assertEqual(len(self.changes), 2)

    def test_luz_e_pessoa_nao_contam(self):
        self.run_for(20, self.scene * 0.35)
        self.run_for(20, 70 + (self.scene - 90) * 0.4, noise=10)
        person = self.scene.copy()
        person[60:360, 220:380] = 30
        self.run_for(30, person)
        self.assertEqual(self.changes, [])

    def test_mover_pelo_seeyoo_nao_conta(self):
        self.det.pause(self.now)
        self.run_for(30, np.roll(self.scene, 120, axis=1))
        self.assertEqual(self.changes, [])

    def test_comecar_no_escuro_nao_avisa_quando_clareia(self):
        self.det.pause(self.now, 0)
        self.run_for(20, self.scene * 0 + 10, noise=1)
        self.run_for(30, self.scene)
        self.assertEqual(self.changes, [])


class ScheduleTests(unittest.TestCase):
    @staticmethod
    def at(text):  # 21/12/2026 e segunda-feira
        return time.mktime(time.strptime(text, "%d/%m/%Y %H:%M"))

    def test_sem_horario_vale_sempre(self):
        self.assertTrue(in_schedule(CameraConfig(), time.time()))

    def test_de_dia(self):
        c = CameraConfig(alert_from="08:00", alert_to="18:00", alert_days="1111100")
        for when, want in (("21/12/2026 07:59", False), ("21/12/2026 08:00", True),
                           ("21/12/2026 17:59", True), ("21/12/2026 18:00", False),
                           ("26/12/2026 12:00", False)):  # sabado
            self.assertEqual(in_schedule(c, self.at(when)), want, when)

    def test_passa_da_meia_noite(self):
        c = CameraConfig(alert_from="22:00", alert_to="06:00", alert_days="1000000")  # segunda
        for when, want in (("21/12/2026 23:00", True), ("22/12/2026 05:59", True),
                           ("22/12/2026 06:00", False), ("22/12/2026 23:00", False),
                           ("21/12/2026 05:00", False)):  # madrugada de domingo para segunda
            self.assertEqual(in_schedule(c, self.at(when)), want, when)

    def test_dia_inteiro(self):
        c = CameraConfig(alert_from="00:00", alert_to="00:00", alert_days="1000000")
        self.assertTrue(in_schedule(c, self.at("21/12/2026 15:00")))
        self.assertFalse(in_schedule(c, self.at("22/12/2026 15:00")))

    def test_le_o_que_a_pessoa_digita(self):
        for text, want in (("22:00", "22:00"), ("7:05", "07:05"), ("22", "22:00"),
                           ("22h", "22:00"), ("6h30", "06:30"), ("24:00", ""), ("9:75", ""),
                           ("", ""), ("noite", "")):
            self.assertEqual(read_time(text), want, text)

    def test_arquivo_estragado_volta_ao_padrao(self):
        c = CameraConfig.from_dict(dict(host="a", alert_from="25:00", alert_to="06:00",
                                        alert_days="xx", record="motion", sound=True))
        self.assertEqual((c.alert_from, c.alert_to, c.alert_days), ("", "", "1111111"))
        self.assertFalse(c.motion)  # o som ja basta para gravar quando algo acontece


class EventTests(test_base.Base):
    def setUp(self):
        super().setUp()
        store = Store(self.dir)
        store.add(CameraConfig(host="10.0.0.2", name="Sala", motion=True, sound=True, tamper=True))
        self.backend = Backend(store)
        self.backend.begin()
        self.backend._timer.stop()
        self.cam = self.backend.current
        self.alerts = []
        self.backend.alert.connect(lambda *a: self.alerts.append(a[1]))
        self.picture = QImage(64, 36, QImage.Format.Format_RGB888)
        self.picture.fill(0x336699)
        patch = mock.patch.object(type(self.cam), "picture", lambda *a, **k: self.picture)
        patch.start()
        self.addCleanup(patch.stop)

    def see(self, kind, active, when):
        self.cam._on_detected(self.cam._gen, kind, active, when)

    def test_lista_com_foto_do_mais_novo_ao_mais_antigo(self):
        now = time.time()
        for i, kind in enumerate(("motion", "sound", "tamper")):
            self.see(kind, True, now + i)
        self.see("motion", False, now + 75)
        rows = self.backend.events(10, "", "")
        self.assertEqual([r["title"] for r in rows],
                         ["Câmera tapada ou virada", "Som alto", "Movimento"])
        self.assertEqual((rows[2]["length"], rows[2]["camera"]), ("1 min 15 s", "Sala"))
        for row in rows:
            self.assertFalse(QImage(row["photo"].toLocalFile()).isNull())
        self.assertEqual(len(self.backend.events(10, "sound", "")), 1)
        self.assertEqual(self.backend.events(10, "", "outra"), [])
        self.assertEqual(len(self.backend.events(2, "", "")), 2)
        self.assertEqual(self.alerts, ["Movimento: Sala", "Som alto: Sala",
                                       "Câmera tapada ou virada: Sala"])

    def test_segunda_foto_so_se_ainda_acontece(self):
        now = time.time()
        with mock.patch.object(backend_module, "PHOTO_DELAY_MS", 60):
            self.see("motion", True, now)
            self.see("sound", True, now)
            self.see("sound", False, now)
            self.picture = QImage(128, 72, QImage.Format.Format_RGB888)
            QTest.qWait(200)
        sizes = {r["kind"]: QImage(r["photo"].toLocalFile()).width()
                 for r in self.backend.events(10, "", "")}
        self.assertEqual(sizes, {"motion": 128, "sound": 64})

    def test_so_diz_que_tem_gravacao_quando_tem(self):
        now = time.time()
        self.see("motion", True, now)
        self.assertFalse(self.backend.events(1, "", "")[0]["recorded"])
        self.backend._history.save(self.cam.config.id, "x.mp4", now - 9, now - 1, 1, True)
        self.assertTrue(self.backend.events(1, "", "")[0]["recorded"])

    def test_evento_antigo_leva_a_foto_junto(self):
        history = self.backend._history
        old = history.begin_event("a", time.time() - 100 * 86400)
        new = history.begin_event("a", time.time())
        for event in (old, new):
            history.photo(event).write_bytes(b"x")
        other = history.photos / "minha.jpg"
        other.write_bytes(b"x")
        again = History(self.dir / "history.db")
        self.addCleanup(again.close)
        self.assertEqual([p.exists() for p in (again.photo(old), again.photo(new), other)],
                         [False, True, True])

    def test_fora_do_horario_guarda_mas_so_a_tapada_avisa(self):
        hour = time.localtime(time.time() + 7200)
        later = time.localtime(time.time() + 10800)
        error = self.backend.setAlerts(self.cam, {
            "from": time.strftime("%H:%M", hour), "to": time.strftime("%H:%M", later),
            "days": [True] * 7})
        self.assertEqual(error, "")
        for kind in ("motion", "sound", "tamper"):
            self.see(kind, True, time.time())
        self.assertEqual(self.alerts, ["Câmera tapada ou virada: Sala"])
        self.assertEqual(len(self.backend.events(10, "", "")), 3)

    def test_horario_errado_nao_muda_nada(self):
        for data in ({"from": "25:00", "to": "06:00"}, {"from": "22:00", "to": ""},
                     {"from": "22:00", "to": "06:00", "days": [False] * 7}):
            self.assertTrue(self.backend.setAlerts(self.cam, dict(data, motion=False)), data)
        self.assertTrue(Store(self.dir).cameras[0].motion)
        self.assertEqual(self.backend.setAlerts(self.cam, {"from": "22", "to": "6h30"}), "")
        c = Store(self.dir).cameras[0]
        self.assertEqual((c.alert_from, c.alert_to), ("22:00", "06:30"))
        self.assertEqual(self.backend.setAlerts(self.cam, {"from": "", "to": ""}), "")
        self.assertEqual(Store(self.dir).cameras[0].alert_from, "")

    def test_gravar_so_quando_algo_acontece(self):
        self.backend.setAlerts(self.cam, dict(motion=False))
        self.backend.setRecordMode(self.cam, "motion")
        self.assertFalse(self.cam.config.motion)  # o som ja serve
        self.backend.setAlerts(self.cam, dict(sound=False))
        self.assertEqual(self.cam.recordMode, "off")

    def test_som_do_aviso(self):
        self.assertEqual(self.backend.chimeOf(self.cam.config.id), "windows")
        self.backend.setAlerts(self.cam, dict(chime="sino"))
        self.assertEqual(self.backend.chimeOf(self.cam.config.id), "sino")
        self.cam.config.chime = "nao existe"
        self.assertEqual(self.backend.chimeOf(self.cam.config.id), "windows")
        self.assertEqual(self.backend.chimeOf("camera removida"), "windows")
        for name, _ in chime.NAMES:
            if name not in (chime.WINDOWS, chime.SILENT):
                with wave.open(str(chime.FOLDER / f"{name}.wav")) as w:
                    self.assertLess(w.getnframes() / w.getframerate(), 2)


class SilentToastTests(unittest.TestCase):
    def test_a_foto_continua_viva_depois_do_envio(self):
        """Apagar na hora fazia o Windows aceitar o aviso e nao mostrar nada."""
        image = QImage(640, 360, QImage.Format.Format_RGB888)
        image.fill(0x336699)
        sent = []

        def shell(_, data):
            sent.append(data._obj.hBalloonIcon)
            return 1

        fake = mock.Mock()
        fake.shell32.Shell_NotifyIconW.side_effect = shell
        with mock.patch.object(chime, "_tray_window", return_value=1), \
                mock.patch.object(chime.ctypes, "windll", fake):
            self.assertTrue(chime.show_silent("Som alto: Sala", "13:00", image))
            QTest.qWait(50)
            fake.user32.DestroyIcon.assert_not_called()
        self.assertTrue(sent[0])
        fake.shell32.Shell_NotifyIconW.assert_called_once()


class RecorderSourceTests(unittest.TestCase):
    def test_som_e_movimento_juntos_so_param_quando_os_dois_acabam(self):
        rec = recorder.Recorder("Sala")
        rec.close()
        rec._do_mode("motion")
        rec._do_motion(True, 100, "motion")
        rec._do_motion(True, 101, "sound")
        rec._do_motion(False, 102, "motion")
        self.assertTrue(rec._wanted(200))
        rec._do_motion(False, 201, "sound")
        self.assertTrue(rec._wanted(201 + recorder.AFTER_SECS - 1))
        self.assertFalse(rec._wanted(201 + recorder.AFTER_SECS + 1))


if __name__ == "__main__":
    unittest.main()
