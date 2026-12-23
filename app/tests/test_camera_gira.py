"""Posicoes guardadas e seguir quem aparece, com uma camera de mentira que gira."""

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import test_base  # noqa: E402  (prepara o caminho do SeeYoo e o QGuiApplication)

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtMultimedia import QVideoFrame  # noqa: E402

from seeyoo.backend import Backend  # noqa: E402
from seeyoo.camera import LIVE  # noqa: E402
from seeyoo.media import objects, pilot, place, scene  # noqa: E402
from seeyoo.store import CameraConfig, Store, clean_positions  # noqa: E402

VW, VH = 256, 144


def room(seed=1):
    """Panorama de 4 x 2 imagens com manchas de varios tamanhos."""
    random, total = np.random.default_rng(seed), 0
    for size in (6, 12, 24, 48):
        spots = random.normal(0, 1, (2 * VH // size + 2, 4 * VW // size + 2))
        total = total + np.kron(spots, np.ones((size, size)))[:2 * VH, :4 * VW] * size
    total = place._blur(total.astype(np.float32), 3)
    return 120 + 45 * total / total.std()


class FakeCamera:
    """Passo irregular, folga ao trocar de sentido e fim de curso, como a de verdade."""

    def __init__(self, x=1.5, y=0.5, sign=1):
        self.room, self.x, self.y, self.sign = room(), x, y, sign
        self.random = np.random.default_rng(3)
        self.last, self.slack = None, 0
        self.sent, self.reports, self.holds, self.person = [], [], 0, None
        self.answers = True
        self.pilot = pilot.Pilot(self.drive, self.look, self.hold,
                                 lambda *r: self.reports.append(r), settle=0.02)
        self.running = True
        self.thread = threading.Thread(target=self.film, daemon=True)
        self.thread.start()

    def view(self):
        x, y = round(self.x * VW), round(self.y * VH)
        return np.clip(self.room[y:y + VH, x:x + VW], 0, 255).astype(np.uint8)

    def film(self):
        while self.running:
            now = time.monotonic()
            if self.pilot.wants(now):
                self.pilot.see(self.view(), now)
            time.sleep(0.002)

    def drive(self, command):
        if not self.answers:
            return False
        self.sent.append(command)
        if command != self.last:
            self.last, self.slack = command, 2
        if self.slack:
            self.slack -= 1
        else:
            step = float(self.random.uniform(0.015, 0.03)) * self.sign
            self.x += {"LEFT": -step, "RIGHT": step}.get(command, 0)
            self.y += {"UP": -step, "DOWN": step}.get(command, 0)
            self.x, self.y = min(3.0, max(0.0, self.x)), min(1.0, max(0.0, self.y))
        time.sleep(0.001)
        return True

    def look(self):
        if self.person is None:
            return []
        x, y = self.person[0] - self.x, self.person[1] - self.y
        return [("person", (x - .05, y - .1, x + .05, y + .1))] if 0 < x < 1 and 0 < y < 1 else []

    def hold(self, kind):
        self.holds += 1

    def got(self, kind):
        return [v for k, v in self.reports if k == kind]

    def close(self):
        self.pilot.close()
        self.running = False
        self.thread.join(2)


def until(condition, secs=25):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class PlaceTests(unittest.TestCase):
    def setUp(self):
        self.room = room()

    def at(self, x, y):
        x, y = round(x * VW), round(y * VH)
        return self.room[y:y + VH, x:x + VW]

    def test_mede_quanto_a_camera_andou(self):
        a = place.Picture.of(self.at(1, 0.5))
        for dx, dy in ((0.3, 0), (-0.25, 0.1), (0.02, -0.2), (0, 0)):
            x, y, score = place.offset(a, place.Picture.of(self.at(1 + dx, 0.5 + dy)))
            self.assertGreater(score, place.MATCH)
            self.assertAlmostEqual(x, dx, delta=0.01)
            self.assertAlmostEqual(y, dy, delta=0.015)

    def test_lugares_diferentes_nao_se_confundem(self):
        shots = [place.Picture.of(self.at(x, y)) for x in (0, 1, 2, 3) for y in (0, 1)]
        for i, a in enumerate(shots):
            for b in shots[i + 1:]:
                self.assertFalse(place.sure(place.offset(a, b)))

    def test_parede_lisa_nao_vale_como_lugar(self):
        noise = np.random.default_rng(1).normal(120, 4, (VH, VW))
        wall = place.Picture.of(noise)
        self.assertTrue(wall.flat)
        self.assertLess(place.offset(wall, place.Picture.of(noise[::-1]))[2], place.MATCH)
        self.assertFalse(place.Map().learn(wall, (0, 0)))

    def test_luz_e_relogio_nao_atrapalham(self):
        a = self.at(1, 0.5)
        b = a * 0.6 + 40 + np.linspace(0, 50, VW)
        b[:10, :80] = 255
        self.assertLess(abs(place.offset(place.Picture.of(a), place.Picture.of(b))[0]), 0.01)
        self.assertGreater(place.offset(place.Picture.of(a), place.Picture.of(b))[2], place.MATCH)

    def test_retrato_e_mapa_vao_e_voltam_do_disco(self):
        a = place.Picture.of(self.at(1, 0.5))
        self.assertTrue((place.Picture.unpack(a.pack()).image == a.image).all())
        for bad in ("", "abc", "@@@", None, 3):
            self.assertIsNone(place.Picture.unpack(bad))
        with tempfile.TemporaryDirectory() as folder:
            file, one, two = Path(folder) / "m.npz", place.Map(), place.Map()
            one.learn(a, (0.5, 0.25))
            one.save(file)
            two.load(file)
            self.assertAlmostEqual(two.locate(a)[0], 0.5, places=3)
            file.write_bytes(file.read_bytes()[:200])
            three = place.Map()
            three.load(file)
            self.assertEqual(len(three), 0)


class PilotTests(unittest.TestCase):
    def camera(self, **options):
        cam = FakeCamera(**options)
        self.addCleanup(cam.close)
        return cam

    def picture(self, cam):
        return place.Picture.of(cam.view())

    def glance(self, cam, condition):
        """Sem esperar o minuto entre uma conferida e outra."""
        def look():
            cam.pilot._next = 0
            return condition()
        return until(look)

    def go(self, cam, pictures, secs=25):
        before = len(cam.got("state"))
        cam.pilot.go("p", "Porta", pictures)
        self.assertTrue(until(lambda: len(cam.got("state")) > before
                              and cam.got("state")[-1][0] == pilot.IDLE, secs))

    def near(self, cam, x, y):
        self.assertAlmostEqual(cam.x, x, delta=0.03)
        self.assertAlmostEqual(cam.y, y, delta=0.045)

    def test_volta_para_a_posicao_que_aparece_na_imagem(self):
        cam = self.camera()
        target = self.picture(cam)
        cam.x, cam.y = 1.75, 0.35
        self.go(cam, [target])
        self.near(cam, 1.5, 0.5)
        self.assertEqual(cam.got("at"), ["p"])
        self.assertEqual(cam.got("failed"), [])

    def test_procura_quando_nao_sabe_onde_esta(self):
        cam = self.camera(x=2.8)
        target = self.picture(cam)
        cam.x = 0.4
        self.go(cam, [target])
        self.near(cam, 2.8, 0.5)
        self.assertIn((pilot.SEARCHING, "Porta"), cam.got("state"))
        # o mapa aprendeu o caminho: da segunda vez vai direto
        cam.reports.clear()
        there = len(cam.sent)
        cam.x = 0.5
        self.go(cam, [target])
        self.near(cam, 2.8, 0.5)
        self.assertNotIn((pilot.SEARCHING, "Porta"), cam.got("state"))
        self.assertLess(cam.sent[there:].count("LEFT"), 12)

    def test_lugar_que_nao_existe_mais_avisa_e_para(self):
        cam = self.camera()
        other = place.Picture.of(room(seed=9)[:VH, :VW])
        self.go(cam, [other], 40)
        self.assertIn("Não achei Porta", cam.got("failed")[0])
        self.assertEqual(cam.got("at"), [])

    def test_camera_que_gira_ao_contrario(self):
        cam = self.camera(sign=-1)
        target = self.picture(cam)
        cam.x = 1.7
        self.go(cam, [target])
        self.near(cam, 1.5, 0.5)

    def test_mexer_nos_botoes_interrompe(self):
        cam = self.camera()
        target = self.picture(cam)
        cam.x = 0.2
        cam.pilot.go("p", "Porta", [target])
        self.assertTrue(until(lambda: len(cam.sent) > 5))
        cam.pilot.moved(time.monotonic())
        self.assertTrue(until(lambda: cam.got("state")[-1][0] == pilot.IDLE))
        count = len(cam.sent)
        time.sleep(0.1)
        self.assertEqual(len(cam.sent), count)
        self.assertEqual((cam.got("at"), cam.got("failed")), ([], []))

    def test_camera_que_nao_responde_avisa(self):
        cam = self.camera()
        target = self.picture(cam)
        cam.x, cam.answers = 1.7, False
        self.go(cam, [target])
        self.assertIn("não respondeu", cam.got("failed")[0])

    def test_aprende_a_posicao_com_outra_luz(self):
        cam = self.camera()
        target = self.picture(cam)
        cam.pilot.arrived("p", [target])
        cam.room = 0.36 * cam.room + 0.64 * room(seed=4)  # sombras novas sobre o mesmo desenho
        dark = self.picture(cam)
        self.assertLess(place.offset(target, dark)[2], place.MATCH)  # o teste vale
        self.assertTrue(place.same_place(target, dark))
        self.assertTrue(self.glance(cam, lambda: cam.got("light")))
        cam.x = 1.7
        self.go(cam, [target, cam.got("light")[0][1]])
        self.near(cam, 1.5, 0.5)

    def test_virada_por_outro_aplicativo_deixa_a_posicao(self):
        cam = self.camera()
        cam.pilot.arrived("p", [self.picture(cam)])
        cam.x = 1.8
        self.assertTrue(self.glance(cam, lambda: cam.got("at") == ["p", ""]))
        self.assertEqual(cam.got("light"), [])


class SlipTests(unittest.TestCase):
    """O salto da camera entre dois quadros: e dele que sai o deslize na tela."""

    def test_mede_com_erro_menor_que_um_ponto(self):
        wide = np.kron(room(), np.ones((4, 4)))
        h, w = VH * 4, VW * 4

        def at(x, y):
            return place.Glance(np.clip(wide[y:y + h, x:x + w], 0, 255).astype(np.uint8))

        for dx, dy in ((40, 0), (-36, 0), (0, 24), (20, -16)):
            x, y = 200, 100
            moved = place.slip(at(x, y), at(x + dx, y + dy))
            self.assertIsNotNone(moved, (dx, dy))
            self.assertAlmostEqual(moved[0], dx / w, delta=0.0025)
            self.assertAlmostEqual(moved[1], dy / h, delta=0.004)

    def test_parada_ou_lisa_nao_inventa_salto(self):
        still = place.Glance(np.clip(room()[:VH, :VW], 0, 255).astype(np.uint8))
        self.assertIsNone(place.slip(still, still))
        flat = place.Glance(np.full((VH, VW), 120, np.uint8))
        self.assertIsNone(place.slip(flat, flat))


class AimTests(unittest.TestCase):
    def setUp(self):
        self.cam = FakeCamera()
        self.addCleanup(self.cam.close)

    def aim(self, dx, dy):
        start = self.cam.x, self.cam.y
        self.cam.reports.clear()
        self.cam.pilot.aim(dx, dy)
        self.assertTrue(until(lambda: (pilot.AIMING, "") in self.cam.got("state")
                              and self.cam.got("state")[-1][0] == pilot.IDLE))
        return self.cam.x - start[0], self.cam.y - start[1]

    def test_anda_o_que_a_pessoa_arrastou(self):
        moved = self.aim(0.3, 0)
        self.assertAlmostEqual(moved[0], 0.3, delta=0.04)
        self.assertAlmostEqual(moved[1], 0, delta=0.01)
        moved = self.aim(-0.2, 0.15)
        self.assertAlmostEqual(moved[0], -0.2, delta=0.04)
        self.assertAlmostEqual(moved[1], 0.15, delta=0.05)

    def test_fim_de_curso_desiste(self):
        self.cam.x = 3.0
        self.aim(0.5, 0)
        self.assertLess(len(self.cam.sent), 30)


class FollowTests(unittest.TestCase):
    def setUp(self):
        self.cam = FakeCamera()
        self.addCleanup(self.cam.close)
        self.cam.pilot.follow = ("person",)

    def notice(self, kind="person"):
        x, y = self.cam.person[0] - self.cam.x, self.cam.person[1] - self.cam.y
        self.cam.pilot.notice(kind, (x - .05, y - .1, x + .05, y + .1), time.monotonic())

    def centred(self):
        return (abs(self.cam.person[0] - self.cam.x - 0.5) <= 0.16
                and self.cam.got("state")[-1:] == [(pilot.IDLE, "")])

    def test_poe_a_pessoa_no_meio_e_depois_volta(self):
        cam = self.cam
        cam.pilot.arrived("p", [place.Picture.of(cam.view())])
        cam.person = (2.4, 1.0)
        self.notice()
        self.assertTrue(until(self.centred))
        self.assertGreater(cam.holds, 0)
        self.assertAlmostEqual(cam.x, 1.9, delta=0.17)
        cam.person = None
        with mock.patch.object(pilot, "LOST_SECS", 0.1):
            self.assertTrue(until(lambda: (pilot.RETURNING, "") in cam.got("state")
                                  and cam.got("state")[-1][0] == pilot.IDLE))
        self.assertAlmostEqual(cam.x, 1.5, delta=0.03)
        self.assertEqual(cam.got("at"), ["p", "", "p"])  # de volta na mesma posicao

    def test_quem_fica_quieto_segura_a_camera(self):
        cam = self.cam
        cam.person = (2.4, 1.0)
        self.notice()
        self.assertTrue(until(self.centred))
        with mock.patch.object(pilot, "LOST_SECS", 0.05):
            time.sleep(1.5)
            self.assertNotIn((pilot.RETURNING, ""), cam.got("state"))
            with mock.patch.object(pilot, "STILL_SECS", 0.1):  # era uma foto na parede
                self.assertTrue(until(lambda: (pilot.RETURNING, "") in cam.got("state")))

    def test_quem_ja_esta_no_meio_nao_gira(self):
        self.cam.person = (2.1, 1.0)
        self.notice()
        time.sleep(0.2)
        self.assertEqual(self.cam.sent, [])

    def test_so_segue_o_que_foi_escolhido_e_nao_disputa_com_a_pessoa(self):
        self.cam.person = (2.4, 1.0)
        self.notice("animal")
        self.cam.pilot.moved(time.monotonic())
        self.notice()
        time.sleep(0.2)
        self.assertEqual(self.cam.sent, [])

    def test_fim_de_curso_nao_forca_o_motor(self):
        cam = self.cam
        cam.x = 3.0
        cam.person = (3.9, 1.0)
        self.notice()
        self.assertTrue(until(lambda: cam.got("state")[-1:] == [(pilot.IDLE, "")]))
        self.assertLess(len(cam.sent), 30)


class BackendTests(test_base.Base):
    def setUp(self):
        super().setUp()
        self.store = Store(self.dir)
        self.store.add(CameraConfig(id="a", name="Sala", host="10.0.0.2"))
        self.backend = Backend(self.store)
        self.backend.begin()
        self.cam = self.backend.cameras[0]
        self.addCleanup(self.cam._pilot.close)
        self.show(room()[:VH, :VW])

    def show(self, luma, status=LIVE):
        data = np.clip(luma, 0, 255).astype(np.uint8).copy()
        image = QImage(data.data, VW, VH, VW, QImage.Format.Format_Grayscale8)
        self.cam._last_frame = QVideoFrame(image.convertToFormat(QImage.Format.Format_RGB32))
        self.cam._status = status

    def names(self):
        return [p["name"] for p in self.cam.positions]

    def test_guardar_mudar_nome_trocar_e_apagar(self):
        save = self.backend.savePosition
        self.assertEqual(save(self.cam, "", ""), "")
        self.assertEqual(save(self.cam, "", "Porta"), "")
        one, two = self.cam.positions
        self.assertEqual(self.names(), ["Posição 1", "Porta"])
        self.assertTrue(one["photo"].startswith("data:image/jpeg"))
        self.backend.renamePosition(self.cam, one["id"], "  Sofá ")
        self.backend.renamePosition(self.cam, one["id"], "   ")
        self.assertEqual(self.names(), ["Sofá", "Porta"])
        before = self.cam.config.positions[0]["pictures"]
        self.show(room()[VH:, VW:2 * VW])
        self.assertEqual(save(self.cam, one["id"], ""), "")
        self.assertNotEqual(self.cam.config.positions[0]["pictures"], before)
        self.assertEqual(self.names(), ["Sofá", "Porta"])
        self.backend.removePosition(self.cam, two["id"])
        self.assertEqual([p["name"] for p in Store(self.dir).cameras[0].positions], ["Sofá"])

    def test_so_guarda_o_que_da_para_reconhecer(self):
        save = self.backend.savePosition
        self.show(np.full((VH, VW), 120.0))
        self.assertIn("lisa demais", save(self.cam, "", ""))
        self.show(room()[:VH, :VW], "offline")
        self.assertIn("Espere", save(self.cam, "", ""))
        self.show(room()[:VH, :VW])
        for _ in range(8):
            self.assertEqual(save(self.cam, "", ""), "")
        self.assertIn("máximo", save(self.cam, "", ""))
        self.assertEqual(len(self.cam.positions), 8)

    def test_luz_nova_entra_sem_perder_a_original(self):
        self.backend.savePosition(self.cam, "", "")
        key, first = self.cam.positions[0]["id"], self.cam.config.positions[0]["pictures"][0]
        others = [place.Picture.of(room(seed=s)[:VH, :VW]).pack() for s in (2, 3, 4)]
        for other in others:
            self.cam.newLight.emit(key, other)
        self.assertEqual(self.cam.config.positions[0]["pictures"], [first, *others[1:]])

    def test_configuracao_estragada_nao_derruba(self):
        good = dict(id="x", name="A", pictures=[place.Picture.of(room()[:VH, :VW]).pack()], photo="")
        self.assertEqual(clean_positions([good, 3, {}, dict(good, pictures=["zz"]), good]), [good])
        self.assertEqual(clean_positions(None), [])
        self.assertEqual(CameraConfig.from_dict(dict(host="h", follow="person")).follow, [])

    def test_seguir_so_vale_com_o_reconhecimento_ligado(self):
        self.assertTrue(self.backend.alertData(self.cam)["canFollow"])
        self.backend.setAlerts(self.cam, dict(smart=True, follow=["animal", "person", "carro"]))
        self.assertEqual(self.cam.config.follow, ["person", "animal"])
        self.assertEqual(self.cam._pilot.follow, ("person", "animal"))
        self.backend.setAlerts(self.cam, dict(smart=False))
        self.assertEqual(self.cam._pilot.follow, ())

    def fake_motor(self, **more):
        self.cam._client = mock.Mock(state=LIVE)
        self.addCleanup(setattr, self.cam, "_client", None)
        self.cam._onvif = mock.Mock(available=True, stops=False, busy=0, **more)
        self.addCleanup(setattr, self.cam, "_onvif", None)
        return lambda: [c.args[0] for c in self.cam._onvif.send.call_args_list]

    def test_toque_depois_de_inverter_vence_a_folga(self):
        sent = self.fake_motor()
        self.cam.move("LEFT")
        self.cam.releaseMove()
        for _ in range(8):
            self.cam._repeat_move()
        self.assertEqual(sent(), ["LEFT"] * 5 + ["STOP"])  # acabou de abrir: pode haver folga
        self.cam._onvif.send.reset_mock()
        self.cam.move("LEFT")
        self.cam.releaseMove()
        self.assertEqual(sent(), ["LEFT", "STOP"])  # sem inverter, um toque e um passo
        self.cam._onvif.send.reset_mock()
        self.cam.move("RIGHT")
        self.cam.releaseMove()
        for _ in range(8):
            self.cam._repeat_move()
        self.assertEqual(sent(), ["RIGHT"] * 5 + ["STOP"])
        self.cam._onvif.send.reset_mock()
        self.cam.move("LEFT")
        self.cam.releaseMove()
        self.cam._drift = (-0.03, 0.0)  # a imagem ja andou: nao precisa de mais
        for _ in range(6):
            self.cam._repeat_move()
        self.assertEqual(sent(), ["LEFT", "STOP"])

    def test_salto_vai_para_a_tela_girado(self):
        jumps = []
        self.cam.slid.connect(lambda *j: jumps.append(j))
        self.cam._latest = (self.cam._last_frame, (0.04, 0.0))
        self.cam._show_frame()
        self.cam.rotation = 90
        self.cam._latest = (self.cam._last_frame, (0.08, 0.0))
        self.cam._show_frame()
        self.cam._latest = (self.cam._last_frame, (0.08, 0.0))
        self.cam._show_frame()
        self.assertEqual(len(jumps), 2)
        self.assertAlmostEqual(jumps[0][0], 0.04)
        self.assertAlmostEqual(jumps[1][0], 0)
        self.assertAlmostEqual(jumps[1][1], 0.04)

    def test_arrastar_a_imagem_girada(self):
        self.fake_motor()
        self.cam.rotation = 90
        with mock.patch.object(self.cam._pilot, "aim") as aim:
            self.cam.aim(0.0, 0.2)
        dx, dy = aim.call_args.args
        self.assertAlmostEqual(dx, 0.2)
        self.assertAlmostEqual(dy, 0)

    def test_apagar_a_camera_apaga_o_mapa(self):
        file = self.backend._map_file("a")
        file.parent.mkdir()
        file.write_bytes(b"x")
        self.backend.removeCamera("a")
        self.assertFalse(file.exists())

    def test_caixa_volta_para_a_imagem_da_camera(self):
        for turned in (0, 90, 180, 270):
            self.cam.rotation = turned
            box = (0.1, 0.2, 0.3, 0.6)
            back = self.cam._unturned(scene.turn_box(box, turned))
            self.assertTrue(np.allclose(back, box), (turned, back))


class KnownTests(unittest.TestCase):
    def test_reencontrar_depois_de_girar_nao_avisa_de_novo(self):
        spots, reports = [], []

        class Now:
            def ask(self, owner, prepare, answer):
                answer([("person", 0.95, (0.4, 0.4, 0.6, 0.6))])
                return True

            def forget(self, owner):
                pass

        watcher = scene.SceneWatcher(Now(), lambda *r: reports.append(r[:2]))
        watcher.on_spot = lambda *spot: spots.append(spot[0])
        mask = np.ones((72, 128), bool)
        watcher.offer(None, 100.0, mask)
        watcher.expect("person", 101.0)
        watcher.reset()
        watcher.offer(None, 105.0, mask)
        watcher.reset()
        watcher.offer(None, 170.0, mask)
        self.assertEqual(reports, [("person", True), ("person", False), ("person", True)])
        self.assertEqual(spots, ["person"] * 3)
        self.assertIn("person", objects.GROUPS)


if __name__ == "__main__":
    unittest.main()
