"""Reconhecimento: quem e, linha virtual, pessoa parada, areas do pet e avisos."""

import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import av  # noqa: E402
import numpy as np  # noqa: E402
import test_base  # noqa: E402  (prepara o caminho do SeeYoo e o QGuiApplication)
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from seeyoo import backend as backend_module  # noqa: E402
from seeyoo.backend import Backend  # noqa: E402
from seeyoo.media import motion, objects, scene  # noqa: E402
from seeyoo.media.scene import Rules, SceneWatcher, crossed, turn, turn_box  # noqa: E402
from seeyoo.store import CameraConfig, Store, clean_line, clean_pets  # noqa: E402


class OutputTests(unittest.TestCase):
    def output(self, *found):
        """found: (classe, certeza, cx, cy, w, h)."""
        logits, boxes = np.full((300, 80), -9.0, np.float32), np.zeros((300, 4), np.float32)
        for i, (which, score, *box) in enumerate(found):
            for c, s in zip(np.atleast_1d(which), np.atleast_1d(score)):
                logits[i, c] = np.log(s / (1 - s))
            boxes[i] = box
        return objects.read_output(logits, boxes)

    def test_grupos_e_caixa_repetida(self):
        found = self.output((0, .9, .5, .5, .2, .4), (0, .7, .5, .5, .19, .4), (2, .8, .2, .8, .2, .2),
                            (57, .99, .5, .5, .9, .9), (0, .4, .1, .1, .1, .1))
        self.assertEqual([f[0] for f in found], ["person", "vehicle"])  # sofa e incerto ficam fora
        np.testing.assert_allclose(found[0][2], (.4, .3, .6, .7), atol=1e-6)

    def test_gato_ou_cachorro_somam(self):
        found = self.output(((15, 16), (.4, .45), .5, .5, .1, .1), (15, .3, .1, .1, .1, .1))
        self.assertEqual([f[0] for f in found], ["animal"])

    def test_modelo_de_verdade_nao_inventa_no_vazio(self):
        recognizer = objects.Recognizer()
        self.assertEqual(recognizer.problem, "")
        self.assertEqual(recognizer.detect(np.full((640, 640, 3), 128, np.uint8)), [])

    def test_sem_o_modelo_o_app_segue(self):
        recognizer = objects.Recognizer(Path("nao-existe.onnx"))
        self.assertTrue(recognizer.problem)
        self.assertFalse(recognizer.ask("x", lambda: None, lambda r: None))

    def test_modelo_estragado_vira_aviso_e_nao_queda(self):
        file = Path(self.enterContext(__import__("tempfile").TemporaryDirectory())) / "ruim.onnx"
        file.write_bytes(b"isto nao e um modelo")
        recognizer = objects.Recognizer(file)
        with self.assertLogs(level="ERROR"):
            recognizer.ask("x", lambda: None, lambda r: None)
            recognizer._thread.join(20)
        self.assertTrue(recognizer.problem)
        recognizer.close()


class GeometryTests(unittest.TestCase):
    def test_girar_ida_e_volta(self):
        for degrees in (0, 90, 180, 270):
            x, y = turn(*turn(.2, .7, degrees), (360 - degrees) % 360)
            self.assertAlmostEqual(x, .2)
            self.assertAlmostEqual(y, .7)
        np.testing.assert_allclose(turn_box((.1, .2, .3, .6), 90), (.4, .1, .8, .3))

    def test_cruzar(self):
        line = (.5, .2, .5, .8)
        self.assertEqual(crossed(line, (.3, .5), (.7, .5)), -crossed(line, (.7, .5), (.3, .5)))
        self.assertNotEqual(crossed(line, (.3, .5), (.7, .5)), 0)
        self.assertEqual(crossed(line, (.3, .5), (.4, .5)), 0)
        self.assertEqual(crossed(line, (.3, .9), (.7, .95)), 0)  # passou fora da ponta

    def test_recorte_em_pe(self):
        """O que esta em cima na tela girada tem de chegar em cima no modelo."""
        for degrees in (0, 90, 180, 270):
            upright = np.zeros((90, 160, 3) if degrees % 180 == 0 else (160, 90, 3), np.uint8)
            upright[:upright.shape[0] // 4] = 250
            raw = np.ascontiguousarray(np.rot90(upright, degrees // 90))
            frame = av.VideoFrame.from_ndarray(raw, format="rgb24")
            for view in ((0.0, 0.0, 1.0, 1.0), (.2, .0, .7, .5)):
                image = scene.cut(frame, view, degrees)
                self.assertEqual(image.shape, (640, 640, 3))
                self.assertGreater(image[:100].mean(), 200, (degrees, view))
                self.assertLess(image[-100:].mean(), 30, (degrees, view))


class FakeRecognizer:
    problem = ""

    def __init__(self):
        self.found, self.looks, self.wait = [], 0, None

    def ask(self, owner, prepare, answer):
        self.looks += 1
        if self.wait is not None:
            self.wait.append(answer)
        else:
            view = owner.fake_view
            side = view[2] - view[0]
            answer([(k, s, tuple((v - view[i % 2]) / side for i, v in enumerate(b)))
                    for k, s, b in self.found])
        return True

    def forget(self, owner):
        pass


class SceneTests(unittest.TestCase):
    def watcher(self, rotation=0, **rules):
        self.seen, self.now, self.fake = [], 100.0, FakeRecognizer()
        w = SceneWatcher(self.fake, lambda kind, new, when, detail: self.seen.append(
            (kind, new, detail)), Rules(**rules), rotation)
        plan = w._plan

        def spy(now, mask):  # a resposta de mentira vem no recorte pedido
            look = plan(now, mask)
            if look is not None:
                w.fake_view = look.view
            return look

        w._plan = spy
        return w

    def step(self, w, boxes, seconds=0.5, moving=True, kind="person", score=.7, area=None):
        self.fake.found = [(kind, score, b) for b in boxes]
        mask = None
        if moving:
            mask = np.zeros((72, 128), bool)
            for x0, y0, x1, y1 in area or boxes:
                mask[int(y0 * 72):int(y1 * 72) + 1, int(x0 * 128):int(x1 * 128) + 1] = True
        w.offer(None, self.now, mask)
        self.now += seconds

    @staticmethod
    def person(x, foot=.8):
        return x - .05, foot - .4, x + .05, foot

    def kinds(self, new=True):
        return [s[0] for s in self.seen if s[1] == new]

    def test_uma_pessoa_e_um_aviso(self):
        w = self.watcher()
        for i in range(12):
            self.step(w, [self.person(.2 + i * .05)])
        self.assertEqual(self.kinds(), ["person"])

    def test_o_que_nao_se_mexe_nao_conta(self):
        w = self.watcher()
        poster = (.7, .1, .8, .3)
        for i in range(12):  # quem se mexe nao e reconhecido; a foto na parede e
            self.step(w, [poster], area=[(.1, .5, .2, .9)], score=.95)
        self.assertEqual(self.seen, [])

    def test_uma_olhada_incerta_nao_basta(self):
        w = self.watcher()
        self.step(w, [self.person(.3)], score=.6)
        self.step(w, [], area=[(.3, .3, .4, .8)])
        self.assertEqual(self.seen, [])
        w = self.watcher()
        self.step(w, [self.person(.3)], score=.9)
        self.assertEqual(self.kinds(), ["person"])

    def test_linha_nos_dois_sentidos_e_num_so(self):
        line = (.5, .2, .5, .9)  # seta para a esquerda: lado direito de quem desce
        for one_way, want in ((False, 2), (True, 1)):
            w = self.watcher(line=line, one_way=one_way)
            path = [.2, .3, .4, .5, .6, .7, .8, .7, .6, .5, .4, .3]
            for x in path:
                self.step(w, [self.person(x)])
            self.assertEqual(self.kinds().count("line"), want, one_way)

    def test_parado_em_cima_da_linha_nao_repete(self):
        w = self.watcher(line=(.5, .2, .5, .9))
        for x in [.3, .4] + [.495, .505] * 10:
            self.step(w, [self.person(x)])
        self.assertNotIn("line", self.kinds())

    def test_linha_so_pessoa_ou_todos(self):
        for everyone in (False, True):
            w = self.watcher(line=(.5, .2, .5, .9), line_all=everyone)
            for x in (.3, .4, .6, .7):
                self.step(w, [self.person(x)], kind="animal")
            self.assertEqual("line" in self.kinds(), everyone)

    def test_linha_com_a_camera_girada(self):
        for degrees in (90, 180, 270):
            back = (360 - degrees) % 360
            line = (*turn(.5, .2, back), *turn(.5, .9, back))  # como ficou guardada
            w = self.watcher(rotation=degrees, line=line)
            for x in (.3, .4, .6, .7):
                self.fake.found = [("person", .9, self.person(x))]
                mask = np.zeros((72, 128), bool)
                a, b, c, d = turn_box(self.person(x), back)
                mask[int(b * 72):int(d * 72) + 1, int(a * 128):int(c * 128) + 1] = True
                w.offer(None, self.now, mask)
                self.now += .5
            self.assertEqual(self.kinds().count("line"), 1, degrees)

    def test_pessoa_parada_avisa_uma_vez_mesmo_sem_se_mexer(self):
        w = self.watcher(loiter_secs=60)
        for x in (.2, .3, .4):
            self.step(w, [self.person(x)])
        for _ in range(400):
            self.step(w, [self.person(.4)], seconds=.25, moving=False)
        self.assertEqual(self.kinds().count("loiter"), 1)
        self.assertLess(self.fake.looks, 45)  # parado: olha a cada 3 s, nao o tempo todo
        for x in (.5, .6, .7):  # saiu do lugar e parou de novo
            self.step(w, [self.person(x)])
        for _ in range(300):
            self.step(w, [self.person(.7)], seconds=.25, moving=False)
        self.assertEqual(self.kinds().count("loiter"), 2)

    def test_quem_anda_nao_esta_parado(self):
        w = self.watcher(loiter_secs=60)
        for i in range(300):
            self.step(w, [self.person(.3 + .1 * abs(i % 8 - 4))])
        self.assertNotIn("loiter", self.kinds())

    def test_sumir_e_voltar_recomeca_a_conta(self):
        w = self.watcher(loiter_secs=60)
        for _ in range(2):
            for _ in range(4):
                self.step(w, [self.person(.4)])
            for _ in range(160):
                self.step(w, [self.person(.4)], seconds=.25, moving=False)
            for _ in range(80):
                self.step(w, [], seconds=.25, moving=False)
        self.assertNotIn("loiter", self.kinds())

    def test_visitas_do_pet(self):
        w = self.watcher(zones=(("Pote", (.6, .6, .9, .9)),))
        cat = lambda x: (x - .04, .7, x + .04, .8)  # noqa: E731
        for _ in range(2):
            for x in (.3, .45, .6, .7, .7, .7, .7, .7, .7, .7):
                self.step(w, [cat(x)], kind="animal")
            self.step(w, [cat(.3)], kind="animal")
            for _ in range(300):
                self.step(w, [], seconds=.25, moving=False)
        self.assertEqual([s for s in self.seen if s[0].startswith("pet")],
                         [("pet", True, "Pote"), ("pet_end", False, "Pote")] * 2)

    def test_so_passar_pela_area_nao_e_visita(self):
        w = self.watcher(zones=(("Pote", (.45, .6, .6, .9)),))
        for x in (.2, .3, .5, .7, .8):
            self.step(w, [(x - .04, .7, x + .04, .8)], kind="animal")
        self.assertNotIn("pet", self.kinds())

    def test_resposta_atrasada_depois_de_girar_a_camera_nao_vale(self):
        w = self.watcher()
        self.fake.wait = []
        self.step(w, [self.person(.3)])
        w.reset()
        self.fake.wait[0]([("person", .99, (.4, .4, .6, .6))])
        self.assertEqual(self.seen, [])
        self.step(w, [self.person(.3)])  # e continua funcionando
        self.assertEqual(len(self.fake.wait), 2)

    def test_cortina_nao_gasta_o_processador(self):
        w = self.watcher()
        for _ in range(4 * 120):
            self.step(w, [], seconds=.25, area=[(.1, .1, .3, .5)])
        self.assertLess(self.fake.looks, 70)

    def test_recorte_mira_o_maior_movimento(self):
        mask = np.zeros((72, 128), bool)
        mask[30:40, 80:90] = True
        mask[2, 3] = mask[70, 5] = True
        np.testing.assert_allclose(scene.busiest(mask), (80 / 128, 30 / 72, 90 / 128, 40 / 72))


class ConfigTests(unittest.TestCase):
    def test_limpeza(self):
        self.assertEqual(clean_line([.1, .1, .1, .11]), [])  # um ponto, nao uma linha
        self.assertEqual(clean_line(["a", 1, 2, 3]), [])
        self.assertEqual(clean_line([-1, .5, 2, .5]), [0, .5, 1, .5])
        pets = clean_pets([dict(name="Pote", box=[.5, .5, .2, .2]), dict(name="Pote", box=[0, 0, 1, 1]),
                           dict(name="x", box=[.1, .1, .1, .1]), "lixo", dict(box=[0, 0, 1])])
        self.assertEqual([p["name"] for p in pets], ["Pote", "Pote 2"])
        self.assertEqual(pets[0]["box"], [.2, .2, .5, .5])

    def test_arquivo_antigo_e_estragado(self):
        c = CameraConfig.from_dict(dict(host="a"))
        self.assertEqual((c.smart, c.smart_alerts, c.line, c.pets, c.loiter),
                         (False, ["person", "animal", "vehicle"], [], [], 0))
        c = CameraConfig.from_dict(dict(host="a", smart=True, smart_alerts="x", line=5, pets=7, loiter=3))
        self.assertTrue(c.motion)  # reconhecer depende do movimento
        self.assertEqual((c.line, c.pets, c.loiter), ([], [], 0))


class EventTests(test_base.Base):
    def setUp(self):
        super().setUp()
        store = Store(self.dir)
        store.add(CameraConfig(host="10.0.0.2", name="Sala", motion=True, smart=True))
        self.backend = Backend(store)
        self.backend.begin()
        self.backend._timer.stop()
        self.cam = self.backend.current
        self.alerts = []
        self.backend.alert.connect(lambda *a: self.alerts.append(a[1]))
        picture = QImage(64, 36, QImage.Format.Format_RGB888)
        picture.fill(0x336699)
        for patch in (mock.patch.object(type(self.cam), "picture", lambda *a, **k: picture),
                      mock.patch.object(backend_module, "RECOGNISE_MS", 40)):
            patch.start()
            self.addCleanup(patch.stop)

    def move(self, active=True):
        self.cam._on_detected(self.cam._gen, "motion", active, time.time())

    def sight(self, kind, new=True, detail="", when=None):
        self.cam._on_sight(self.cam._gen, kind, new, when or time.time(), detail)

    def titles(self):
        return [r["title"] for r in self.backend.events(20, "", "")]

    def test_o_movimento_ganha_nome_e_avisa_uma_vez(self):
        self.move()
        self.assertEqual(self.alerts, [])  # espera saber quem e
        self.sight("animal")
        self.sight("person")
        self.sight("animal", new=False)  # nao rebaixa
        self.assertEqual(self.cam.happening, "person")
        QTest.qWait(80)
        self.move(False)
        self.assertEqual(self.titles(), ["Pessoa"])
        self.assertEqual(self.alerts, ["Animal: Sala", "Pessoa: Sala"])
        self.assertEqual(self.cam.happening, "")

    def test_outro_movimento_so_avisa_se_pedirem(self):
        self.move()
        QTest.qWait(80)
        self.assertEqual((self.alerts, self.titles()), ([], ["Movimento"]))
        self.move(False)
        self.backend.setAlerts(self.cam, dict(smartAlerts=["other"]))
        self.move()
        QTest.qWait(80)
        self.sight("person")
        self.assertEqual(self.alerts, ["Movimento: Sala"])  # pessoa nao foi pedida

    def test_reconhecimento_quebrado_volta_ao_aviso_comum(self):
        with mock.patch.object(objects.shared(), "problem", "falta o arquivo"):
            self.move()
        self.assertEqual(self.alerts, ["Movimento: Sala"])

    def test_linha_e_parada(self):
        self.move()
        self.sight("line", detail="person")
        self.sight("loiter")
        self.assertEqual(self.alerts, ["Pessoa cruzou a linha: Sala", "Pessoa parada: Sala"])
        self.assertEqual(sorted(self.titles()), ["Movimento", "Pessoa cruzou a linha", "Pessoa parada"])
        self.assertEqual(len(self.backend.events(9, "line", "")), 1)

    def test_visitas_do_pet_contam_e_nao_avisam_sem_pedir(self):
        box = [.1, .1, .4, .4]
        self.backend.setAlerts(self.cam, dict(pets=[dict(name="Pote", box=box), dict(name="Caminha", box=box)]))
        now = time.time()
        for i in range(2):
            self.sight("pet", detail="Pote", when=now + i)
            self.sight("pet_end", new=False, detail="Pote", when=now + i + 45)
        self.assertEqual(self.alerts, [])
        rows = self.backend.events(9, "pet", "")
        self.assertEqual([(r["title"], r["length"]) for r in rows], [("Pet: Pote", "45 s")] * 2)
        last = time.strftime("%H:%M", time.localtime(now + 1))
        self.assertEqual(self.backend.petSummary(""), [
            f"Pote: 2 visitas hoje · última às {last}", "Caminha: nenhuma visita hoje"])
        self.assertEqual(self.backend.petSummary("outra"), [])
        self.backend.setAlerts(self.cam, dict(petAlert=True))
        self.sight("pet", detail="Pote")
        self.assertEqual(self.alerts, ["Pet: Pote: Sala"])

    def test_visita_aberta_fecha_ao_desligar(self):
        self.backend.setAlerts(self.cam, dict(pets=[dict(name="Pote", box=[.1, .1, .4, .4])]))
        self.sight("pet", detail="Pote")
        self.backend.setAlerts(self.cam, dict(smart=False))
        self.sight("pet_end", new=False, detail="Pote", when=time.time() + 9)
        self.assertEqual(self.backend.events(1, "pet", "")[0]["length"], "9 s")
        self.sight("person")  # ja desligado: ignora
        self.assertEqual(self.alerts, [])

    def test_ligar_e_desligar(self):
        self.backend.setAlerts(self.cam, dict(motion=False))
        c = self.cam.config
        self.assertEqual((c.smart, c.motion, self.cam._rules), (False, False, None))
        self.assertEqual(self.backend.setAlerts(self.cam, dict(
            motion=False, smart=True, line=[.5, .2, .5, .9], lineOneWay=True, loiter=5)), "")
        c = Store(self.dir).cameras[0]
        self.assertEqual((c.smart, c.motion, c.line, c.loiter), (True, True, [.5, .2, .5, .9], 5))
        self.assertEqual(self.cam._rules.loiter_secs, 300)
        data = self.backend.alertData(self.cam)
        self.assertEqual((data["line"], data["loiter"], data["smartProblem"]), ([.5, .2, .5, .9], 5, ""))
        json.dumps(json.loads((self.dir / "config.json").read_text(encoding="utf-8")))


class MotionHintTests(unittest.TestCase):
    def test_reconhecido_antes_do_movimento_bastar(self):
        changes = []
        det = motion.MotionDetector(lambda *a: changes.append(a[0]))
        det.begin(10)
        det.begin(11)
        self.assertEqual(changes, [True])
        det.finish(12)
        self.assertEqual(changes, [True, False])


if __name__ == "__main__":
    unittest.main()
