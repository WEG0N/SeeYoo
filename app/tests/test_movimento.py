"""Deteccao de movimento, avisos e um SeeYoo por vez."""

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import test_base  # noqa: E402  (prepara o caminho do SeeYoo e o QGuiApplication)
from PySide6.QtTest import QTest  # noqa: E402

from seeyoo.backend import Backend  # noqa: E402
from seeyoo.history import day_bounds  # noqa: E402
from seeyoo.media import motion  # noqa: E402
from seeyoo.store import CameraConfig, Store  # noqa: E402
from seeyoo.tray import SingleInstance  # noqa: E402

W, H = 640, 360


class DetectorTests(unittest.TestCase):
    def setUp(self):
        self.random = np.random.default_rng(1)
        y, x = np.mgrid[:H, :W]
        self.room = (90 + 50 * np.sin(x / 40) * np.cos(y / 30)).astype(np.float32)
        self.now = 0.0
        self.changes = []

    def detector(self, **options):
        return motion.MotionDetector(
            lambda began, now, cells: self.changes.append((began, now, cells)), **options)

    def run_for(self, det, seconds, noise=3, draw=None, light=0):
        for i in range(int(seconds / motion.SAMPLE_SECS)):
            image = self.room + light + self.random.normal(0, noise, (H, W))
            if draw is not None:
                draw(image, i)
            det.feed(np.clip(image, 0, 255).astype(np.uint8), self.now)
            self.now += motion.SAMPLE_SECS

    @staticmethod
    def person(image, i, x0=100, step=12):
        x = x0 + i * step % 400
        image[120:280, x:x + 50] = 210

    def test_pessoa_comeca_e_termina_um_evento(self):
        det = self.detector()
        self.run_for(det, 10)
        self.assertEqual(self.changes, [])
        begin = self.now
        self.run_for(det, 5, draw=self.person)
        self.assertEqual([c[0] for c in self.changes], [True])
        self.assertLess(self.changes[0][1] - begin, 1.1)
        end = self.now
        self.run_for(det, 30)
        self.assertEqual([c[0] for c in self.changes], [True, False])
        self.assertGreaterEqual(self.changes[1][1] - end, motion.QUIET_SECS - 0.5)
        cells = motion.parse_ignored(self.changes[1][2])  # onde mexeu
        self.assertTrue(cells[4, 4])
        self.assertFalse(cells[0].any() or cells[8].any())

    def test_ruido_da_noite_nao_conta(self):
        for level in motion.LEVELS:
            det = self.detector(level=level)
            self.run_for(det, 60, noise=14)
        self.assertEqual(self.changes, [])

    def test_luz_e_troca_de_cena_nao_contam(self):
        det = self.detector()
        self.run_for(det, 8)
        self.run_for(det, 10, light=45)  # acenderam a luz por igual
        self.room = np.roll(self.room, 77, axis=1)[::-1].copy()  # dia/noite: outra imagem
        self.run_for(det, 15)
        self.assertEqual(self.changes, [])

    def test_relogio_da_camera_nao_conta(self):
        def digits(image, i):
            image[8:24, 10:200] = 0
            image[10:22, 180:188] = 255 if i // 4 % 2 else 0
        det = self.detector(level="alta")
        self.run_for(det, 30, draw=digits)
        self.assertEqual(self.changes, [])

    def test_area_ignorada(self):
        cells = "".join("1" if c < 8 else "0" for _ in range(motion.ROWS)
                        for c in range(motion.COLS))  # metade esquerda
        det = self.detector(ignored=cells)
        self.run_for(det, 8)
        self.run_for(det, 6, draw=lambda im, i: self.person(im, i % 10, 40))
        self.assertEqual(self.changes, [])
        self.run_for(det, 4, draw=lambda im, i: self.person(im, i % 10, 380))
        self.assertEqual([c[0] for c in self.changes], [True])

    def test_mover_a_camera_nao_conta(self):
        det = self.detector()
        self.run_for(det, 8)
        for _ in range(8):
            det.pause(self.now)
            self.room = np.roll(self.room, 9, axis=1)
            self.run_for(det, 0.5)
        self.run_for(det, 12)
        self.assertEqual(self.changes, [])
        self.run_for(det, 4, draw=self.person)  # e volta a funcionar depois
        self.assertEqual([c[0] for c in self.changes], [True])

    def test_conexao_caiu_fecha_o_evento(self):
        det = self.detector()
        self.run_for(det, 8)
        self.run_for(det, 3, draw=self.person)
        det.finish(self.now)
        det.finish(self.now)
        self.assertEqual([c[0] for c in self.changes], [True, False])


class AlertTests(test_base.Base):
    def setUp(self):
        super().setUp()
        store = Store(self.dir)
        store.add(CameraConfig(host="10.0.0.2", name="Sala", motion=True))
        self.backend = Backend(store)
        self.backend.begin()
        self.cam = self.backend.current
        self.alerts = []
        self.backend.alert.connect(lambda *a: self.alerts.append(a))

    def motion(self, active, when):
        self.cam._on_detected(self.cam._gen, "motion", active, when)

    def test_evento_guardado_e_avisos_espacados(self):
        day = "2026-12-23"
        noon = day_bounds(day)[0] + 43200
        for start in (0, 20, 70):
            self.motion(True, noon + start)
            self.motion(False, noon + start + 8)
        self.assertEqual([a[:2] + a[3:] for a in self.alerts],
                         [(self.cam.config.id, "Movimento: Sala", noon),
                          (self.cam.config.id, "Movimento: Sala", noon + 70)])
        self.assertEqual([(e["start"], e["end"]) for e in
                          self.backend.recordedEvents(self.cam, day)],
                         [(43200, 43208), (43220, 43228), (43270, 43278)])

    def test_sem_aviso_ainda_guarda(self):
        self.backend.setAlerts(self.cam, dict(alert=False, level="alta",
                                              cells=[True] + [False] * 143))
        now = time.time()
        self.motion(True, now)
        self.assertEqual(self.alerts, [])
        config = Store(self.dir).cameras[0]
        self.assertEqual((config.motion_alert, config.motion_level), (False, "alta"))
        self.assertTrue(self.backend.alertData(self.cam)["cells"][0])
        self.backend.setAlerts(self.cam, dict(motion=False))  # desligar encerra
        self.assertFalse(self.cam._active)
        self.motion(True, now + 1)
        self.assertFalse(self.cam._active)

    def test_clicar_no_aviso(self):
        now, cam_id = time.time(), self.cam.config.id
        self.backend.showGrid()
        self.backend.openEvent(cam_id, now)  # sem gravacao: abre ao vivo
        self.assertIs(self.backend.current, self.cam)
        self.assertFalse(self.backend._history_open)
        self.backend._history.save(cam_id, "x.mp4", now - 60, now - 2, 1, True)
        self.backend.openEvent(cam_id, now)
        self.assertTrue(self.backend._history_open)
        target = self.backend.takeTarget()
        self.assertAlmostEqual(day_bounds(target["day"])[0] + target["second"], now, places=2)
        self.assertEqual(self.backend.takeTarget(), {})

    def test_janela_fechada_fica_muda(self):
        self.assertTrue(self.cam._audible)
        self.assertTrue(self.backend.keepsRunning)
        self.backend.setWindowShown(False)
        self.assertFalse(self.cam._audible)
        self.backend.setWindowShown(True)
        self.assertTrue(self.cam._audible)


class SingleInstanceTests(unittest.TestCase):
    def test_o_segundo_chama_o_primeiro(self):
        folder = f"teste-{time.time()}"
        first, second = SingleInstance(folder), SingleInstance(folder)
        asked = mock.Mock()
        first.asked.connect(asked)
        self.assertFalse(first.already_running())
        self.assertTrue(second.already_running())
        QTest.qWait(200)
        asked.assert_called_once()
        self.assertFalse(SingleInstance(folder + "-outra").already_running())


if __name__ == "__main__":
    unittest.main()
