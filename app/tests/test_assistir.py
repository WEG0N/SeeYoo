"""Etapa 9: janelinha, vigia, varias cameras juntas, resumo do dia, busca por area."""

import datetime as dt
import re
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_base  # noqa: E402  (prepara o caminho do SeeYoo e o QGuiApplication)
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtMultimedia import QVideoFrame, QVideoSink  # noqa: E402

from seeyoo import backend as backend_module  # noqa: E402
from seeyoo.backend import Backend  # noqa: E402
from seeyoo.camera import Camera  # noqa: E402
from seeyoo.history import day_bounds  # noqa: E402
from seeyoo.media import motion  # noqa: E402
from seeyoo.store import CameraConfig, Store  # noqa: E402

UI = Path(backend_module.__file__).parent / "ui"


def cells(*wanted):
    """Quadradinhos (coluna, linha) -> '0110...'."""
    return "".join("1" if (c, r) in wanted else "0"
                   for r in range(motion.ROWS) for c in range(motion.COLS))


class Watching(test_base.Base):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(backend_module.awake, "keep")
        self.awake = patch.start()
        self.addCleanup(patch.stop)
        self.store = Store(self.dir)
        self.store.add(CameraConfig(id="a", name="Sala", host="10.0.0.2"))
        self.store.add(CameraConfig(id="b", name="Garagem", host="10.0.0.3"))
        self.backend = Backend(self.store)
        self.backend.begin()
        self.room, self.garage = self.backend.cameras
        self.history = self.backend._history

    def event(self, camera, day, clock, kind="motion", note="", where="", photo=False):
        h, m = map(int, clock.split(":"))
        when = day_bounds(day)[0] + h * 3600 + m * 60
        event = self.history.begin_event(camera, when, kind, note)
        self.history.end_event(event, when + 5, where)
        if photo:
            image = QImage(16, 9, QImage.Format.Format_RGB32)
            image.fill(0)
            image.save(str(self.history.photo(event)), "JPG")
        return event

    def audible(self):
        return [c.name for c in self.backend.cameras if c._audible]


class QmlTests(unittest.TestCase):
    def test_tudo_que_as_telas_chamam_existe(self):
        """O QML so enxerga @Slot, Signal e Property: sem isso o clique falha calado."""
        meta = {"backend": Backend.staticMetaObject, "camera": Camera.staticMetaObject}
        known = {who: {bytes(m.method(i).name()).decode() for i in range(m.methodCount())}
                 | {m.property(i).name() for i in range(m.propertyCount())}
                 for who, m in meta.items()}
        missing = []
        for file in UI.glob("*.qml"):
            text = file.read_text(encoding="utf-8")
            for who, name in re.findall(r"\b(backend|camera)\.([A-Za-z_]\w*)", text):
                if name not in known[who] and not (who, file.name) == ("camera", "HistoryView.qml"):
                    missing.append(f"{file.name}: {who}.{name}")
        # EventsPanel usa modelData.camera (um texto), que nao e uma Camera
        self.assertEqual([m for m in missing if "EventsPanel.qml: camera" not in m], [])


class SinkTests(Watching):
    def test_duas_telas_mostram_a_mesma_camera(self):
        one, two = QVideoSink(), QVideoSink()
        self.room.setSink(one)
        self.room.setSink(two)
        self.room.setSink(two)
        self.assertEqual(len(self.room._sinks), 2)
        image = QImage(32, 18, QImage.Format.Format_RGB32)
        self.room._paint(QVideoFrame(image))
        self.assertTrue(one.videoFrame().isValid() and two.videoFrame().isValid())
        self.room.setPrivate(True, "")
        self.assertFalse(one.videoFrame().isValid() or two.videoFrame().isValid())

    def test_clarear_fica_guardado(self):
        self.room.brighten = 2
        self.room.brighten = 9
        self.assertEqual(self.room.brighten, 3)
        self.assertEqual(Store(self.dir).cameras[0].brighten, 3)
        self.assertEqual(CameraConfig.from_dict(dict(host="x", brighten=7)).brighten, 0)


class FloatTests(Watching):
    def test_so_uma_camera_fala(self):
        self.backend.openCamera(self.room)
        self.assertEqual(self.audible(), ["Sala"])
        self.backend.setFloating(self.garage)
        self.assertEqual(self.audible(), ["Garagem"])
        self.backend.setWindowShown(False)  # janela fechada: a janelinha continua
        self.assertEqual(self.audible(), ["Garagem"])
        self.backend.setWindowShown(True)
        self.backend.setFloating(None)
        self.assertEqual(self.audible(), ["Sala"])

    def test_fechar_a_ultima_coisa_aberta_fecha_o_app(self):
        closed = mock.Mock()
        self.backend.windowClosed.connect(closed)
        self.backend.setFloating(self.room)
        self.assertTrue(self.backend.keepsRunning)
        self.backend.setWindowShown(False)
        self.backend.setFloating(None)
        self.assertEqual(closed.call_count, 1)
        self.store.cameras[0].motion = True  # vigiando: continua perto do relogio
        self.backend.setFloating(self.room)
        self.backend.setFloating(None)
        self.assertEqual(closed.call_count, 1)

    def test_camera_removida_ou_trocada(self):
        self.backend.setFloating(self.room)
        self.backend.updateCamera("a", dict(name="Sala", address="10.0.0.9", profile="yoosee"))
        self.assertIs(self.backend.floating, self.backend.cameras[0])
        self.assertIsNot(self.backend.floating, self.room)
        self.backend.removeCamera("a")
        self.assertIsNone(self.backend.floating)

    def test_voltar_abre_a_camera(self):
        asked = mock.Mock()
        self.backend.revealAsked.connect(asked)
        self.backend.setFloating(self.garage)
        self.backend.openFloating()
        self.assertIs(self.backend.current, self.garage)
        self.assertIsNone(self.backend.floating)
        asked.assert_called_once()

    def test_posicao_fora_da_tela_nao_vale(self):
        self.backend.saveFloat(20, 30, 300, 169)
        self.assertEqual(self.backend.floatState()["x"], 20)
        self.backend.saveFloat(90000, 30, 300, 169)
        self.assertEqual(self.backend.floatState(), {})


class GuardTests(Watching):
    def test_tela_acesa_so_enquanto_vigia(self):
        self.backend.setGuard(True)
        self.awake.assert_called_with(True)
        self.backend.openCamera(self.room)  # clicou num aviso
        self.assertFalse(self.backend.guard)
        self.awake.assert_called_with(False)
        self.backend.setGuard(True)
        self.backend.setWindowShown(False)
        self.assertFalse(self.backend.guard)


class TogetherTests(Watching):
    def test_do_conjunto_para_uma_camera_na_mesma_hora(self):
        self.backend.showAllHistory(True)
        self.backend.openMoment(self.garage, "2026-12-20", 3700.5)
        self.assertFalse(self.backend.allHistoryOpen)
        self.assertTrue(self.backend.historyOpen)
        self.assertIs(self.backend.current, self.garage)
        self.assertEqual(self.backend.takeTarget(), dict(day="2026-12-20", second=3700.5))


class AreaTests(Watching):
    def test_acha_so_o_que_mexeu_na_area(self):
        day = "2026-12-20"
        door = self.event("a", day, "08:00", where=cells((0, 0), (1, 1)))
        self.event("a", day, "09:00", "person", where=cells((15, 8)))
        self.event("b", day, "10:00", where=cells((0, 0)))
        self.event("a", day, "11:00")  # antigo, sem saber onde
        find = lambda box, kind="": [e["id"] for e in self.backend.events(50, kind, "a", box)]
        self.assertEqual(find([0, 0, .1, .1]), [door])
        self.assertEqual(find([.1, .1, 0, 0]), [door])  # arrastou ao contrario
        self.assertEqual(len(find([0, 0, 1, 1])), 2)
        self.assertEqual(find([0, 0, 1, 1], "motion"), [door])
        self.assertEqual(find([.5, .5, .5, .5]), [])
        self.assertEqual(find([0, 0, 0, 0]), [door])  # so um clique no canto
        self.assertEqual(len(find([1, 1, 1, 1])), 1)
        self.assertEqual(len(self.backend.events(50, "", "a")), 3)


class SummaryTests(Watching):
    def test_conta_por_tipo_e_por_hora(self):
        day = "2026-12-20"
        self.event("a", day, "08:12", "person", photo=True)
        self.event("a", day, "08:40", "person", photo=True)
        self.event("a", day, "19:40", "person")
        self.event("a", day, "19:40", "line", "person", photo=True)
        self.event("a", day, "12:00", "pet", "Pote")
        self.event("a", "2026-12-19", "12:00", "animal")
        self.history.save("a", "x.mp4", day_bounds(day)[0] - 600, day_bounds(day)[0] + 1200, 1, False)
        room, garage = self.backend.daySummary(day)
        self.assertEqual([(i["title"], i["text"]) for i in room["lines"]], [
            ("Pessoa", "3 vezes · 08:12 a 19:40"), ("Pessoa cruzou a linha", "1 vez, às 19:40"),
            ("Pet: Pote", "1 vez, às 12:00")])
        # cruzar a linha e a visita do pet ja contaram como aparicao
        self.assertEqual((room["hours"][8], room["hours"][19], sum(room["hours"])), (2, 1, 3))
        self.assertEqual([p["time"] for p in room["photos"]], ["08:12:00", "08:40:00"])
        self.assertEqual(room["footer"], "20 min de gravação")
        self.assertEqual((garage["lines"], garage["footer"]), ([], ""))
        self.assertIn("não está vigiando", garage["empty"])
        self.assertEqual(self.backend.eventDays(), ["2026-12-19", day])

    def test_poucas_fotos_e_as_mais_importantes(self):
        day = "2026-12-20"
        for i in range(20):
            self.event("a", day, f"10:{i:02d}", photo=True)
        self.event("a", day, "03:00", "person", photo=True)
        photos = self.backend.daySummary(day)[0]["photos"]
        self.assertEqual(len(photos), 12)
        self.assertEqual(photos[0]["kind"], "person")

    def at(self, clock, day=None):
        real = time.strftime
        patch = mock.patch.object(backend_module.time, "strftime",
                                  lambda f, *a: clock if f == "%H:%M" and not a else real(f, *a))
        patch.start()
        self.addCleanup(patch.stop)

    def test_avisa_uma_vez_por_dia(self):
        said = mock.Mock()
        self.backend.summaryReady.connect(said)
        self.store.cameras[0].motion = True
        self.at("20:59")
        self.assertEqual(self.backend.setSummaryTime("21"), "")
        self.assertEqual(self.backend.summaryTime, "21:00")
        self.backend._check_summary()
        said.assert_not_called()
        self.event("a", dt.date.today().isoformat(), "00:00", "person")
        self.at("22:10")  # o PC so ligou depois da hora
        self.backend._check_summary()
        self.backend._check_summary()
        said.assert_called_once_with("Resumo do dia", "Pessoa: 1")

    def test_hora_que_ja_passou_comeca_amanha(self):
        said = mock.Mock()
        self.backend.summaryReady.connect(said)
        self.store.cameras[0].motion = True
        self.at("22:00")
        self.backend.setSummaryTime("21:00")
        self.backend._check_summary()
        said.assert_not_called()
        self.assertIn("21:00", self.backend.setSummaryTime("25:00"))
        self.assertEqual(self.backend.summaryTime, "21:00")
        self.backend.setSummaryTime("")
        self.assertEqual(self.backend.summaryTime, "")

    def test_sem_vigiar_nada_nao_incomoda(self):
        said = mock.Mock()
        self.backend.summaryReady.connect(said)
        self.at("20:00")
        self.backend.setSummaryTime("21:00")
        self.at("21:30")
        self.backend._check_summary()
        said.assert_not_called()


if __name__ == "__main__":
    unittest.main()
