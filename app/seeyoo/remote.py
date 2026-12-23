"""O que a pagina do navegador pode pedir ao SeeYoo, alem de ver.

Tudo aqui roda na thread da tela (access.py traz os pedidos). So existe o que esta
nas listas `COMMANDS` e `VIEWS`: cadastro, senhas e ajustes ficam de fora.
"""

import datetime as dt
import math
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

from .camera import LIVE
from .media import recorder

HOLD_MS = 1800  # a pagina repete "ainda segurando"; se ela sumir, a camera para
MOST_EVENTS = 60
BEFORE_EVENT = 3  # segundos antes do acontecimento, ao tocar a gravacao
PRIVACY = (0, 15, 60, -1)
MOVES = ("LEFT", "RIGHT", "UP", "DOWN", "ZOOM_IN", "ZOOM_OUT")


class Refused(Exception):
    """O pedido nao pode ser atendido; o texto vai para a pagina."""


def _number(value, least, most):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Refused("Pedido inválido")
    return max(least, min(most, value))


def _one_of(value, options):
    if isinstance(value, bool) != isinstance(options[0], bool) or value not in options:
        raise Refused("Pedido inválido")
    return value


class Remote(QObject):
    def __init__(self, backend, history):
        super().__init__(backend)
        self._backend, self._history = backend, history
        self._holding = None  # camera que alguem move pela pagina
        self._timer = QTimer(self, interval=HOLD_MS, singleShot=True)
        self._timer.timeout.connect(self._let_go)
        self._notes = {}  # camera -> (numero, ultimo recado dela)

    # --------------------------------------------------------------- estado

    def heard(self, camera_id, text):
        """Recado da camera, para a pagina mostrar tambem."""
        self._notes[camera_id] = (self._notes.get(camera_id, (0, ""))[0] + 1, text)

    def state(self, cam):
        """O que a pagina precisa para desenhar os controles."""
        return dict(control=True, canMove=cam.canMove, canAim=cam.canAim, ownZoom=cam.ownZoom,
                    pilot=cam.pilotState, goal=cam.pilotGoal, position=cam.position,
                    positions=[dict(id=p["id"], name=p["name"]) for p in cam.positions],
                    recording=cam.recording, recordMode=cam.recordMode,
                    brighten=cam.brighten, enhance=cam.enhance,
                    privacy=self._backend.privacy, note=list(self._notes.get(cam.config.id, (0, ""))))

    def answer(self, view, key, data):
        """Resposta de uma das VIEWS; None = nao existe."""
        return VIEWS[view](self, key, data)

    # ------------------------------------------------------------- comandos

    def command(self, cam, data):
        """Faz o pedido, ou levanta Refused."""
        what = data.get("what")
        if not isinstance(what, str) or what not in COMMANDS:
            raise Refused("Pedido inválido")
        COMMANDS[what](self, cam, data)

    def _let_go(self):
        cam, self._holding = self._holding, None
        if cam is not None:
            cam.stopMove()

    def _move(self, cam, data):
        way = _one_of(data.get("way"), MOVES)
        if not cam.canMove:
            raise Refused("Esta câmera não se move")
        if data.get("again") is True:
            if self._holding is cam:
                self._timer.start()
            return
        if cam.status != LIVE:
            raise Refused("Espere a imagem aparecer")
        if self._holding is not None and self._holding is not cam:
            self._let_go()
        self._holding = cam
        self._timer.start()
        cam.move(way)

    def _release(self, cam, data):
        if self._holding is cam:
            self._timer.stop()
            self._holding = None
            cam.releaseMove()

    def _aim(self, cam, data):
        if not cam.canAim:
            raise Refused("Esta câmera não se move assim")
        if cam.status != LIVE:
            raise Refused("Espere a imagem aparecer")
        self._let_go()
        cam.aim(_number(data.get("x"), -1, 1), _number(data.get("y"), -1, 1))

    def _halt(self, cam, data):
        self._let_go()
        cam.stopMove()
        cam.stopPilot()

    @staticmethod
    def _position(cam, data):
        key = data.get("position")
        if key not in [p["id"] for p in cam.positions]:
            raise Refused("Essa posição não existe mais")
        return key

    def _go(self, cam, data):
        key = self._position(cam, data)
        if cam.status != LIVE:
            raise Refused("Espere a imagem aparecer")
        self._let_go()
        cam.goTo(key)

    def _keep_position(self, cam, data):
        key = self._position(cam, data) if data.get("position") else ""
        name = data.get("name")
        error = self._backend.savePosition(cam, key, name if isinstance(name, str) else "") \
            if cam.canAim else "Esta câmera não guarda posições"
        if error:
            raise Refused(error)

    def _name_position(self, cam, data):
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            raise Refused("Digite um nome")
        self._backend.renamePosition(cam, self._position(cam, data), name)

    def _drop_position(self, cam, data):
        self._backend.removePosition(cam, self._position(cam, data))

    def _record(self, cam, data):
        if _one_of(data.get("on"), (True, False)) != cam.recording:
            if not cam.recording and cam.status != LIVE:
                raise Refused("Espere a imagem aparecer para gravar")
            cam.toggleRecording()

    def _record_mode(self, cam, data):
        self._backend.setRecordMode(cam, _one_of(data.get("mode"), recorder.MODES))

    def _brighten(self, cam, data):
        cam.brighten = _one_of(data.get("level"), (0, 1, 2, 3))

    def _enhance(self, cam, data):
        cam.enhance = _one_of(data.get("on"), (True, False))

    def _turn(self, cam, data):
        cam.rotation = _one_of(data.get("rotation"), (0, 90, 180, 270))

    def _privacy(self, cam, data):
        self._backend.setPrivacy(_one_of(data.get("minutes"), PRIVACY))

    # ---------------------------------------------------------- o que se ve

    def _photo(self, key, data):
        cam = self._backend.findCamera(key)
        image = cam.picture(0) if cam is not None else None
        return None if image is None or image.isNull() else image

    def _events(self, key, data):
        if self._backend.findCamera(key) is None:
            return None
        rows = []
        for e in self._backend.events(MOST_EVENTS, "", key):
            part = self._history.part_at(key, e["when"]) if e["recorded"] else None
            rows.append(dict(id=e["id"], title=e["title"], day=e["day"], time=e["time"],
                             length=e["length"], photo=not e["photo"].isEmpty(),
                             part=part and part[0],
                             at=part and round(max(0, e["when"] - part[1] - BEFORE_EVENT), 1)))
        return dict(events=rows)

    def _recordings(self, key, data):
        if self._backend.findCamera(key) is None:
            return None
        days = self._history.days(key)
        day = data.get("dia") if data.get("dia") in days else days[-1] if days else ""
        if day:
            self._history.forget_missing(key, day)
        return dict(days=days[-31:], day=day, parts=[
            dict(id=row, start=f"{dt.datetime.fromtimestamp(start):%H:%M}",
                 end=f"{dt.datetime.fromtimestamp(end):%H:%M}", seconds=round(end - start))
            for row, start, end in (self._history.parts(key, day) if day else ())])

    def _event_photo(self, key, data):
        file = self._history.photo(int(key))
        return file if file.exists() else None

    def _recording(self, key, data):
        path = self._history.part_file(int(key))
        return path and Path(path)


COMMANDS = {
    "mover": Remote._move, "soltar": Remote._release, "apontar": Remote._aim, "parar": Remote._halt,
    "ir": Remote._go, "guardar": Remote._keep_position, "nomear": Remote._name_position,
    "apagar": Remote._drop_position, "gravar": Remote._record, "gravacao": Remote._record_mode,
    "clarear": Remote._brighten, "realce": Remote._enhance, "girar": Remote._turn,
    "privacidade": Remote._privacy,
}
VIEWS = {"foto": Remote._photo, "eventos": Remote._events, "gravacoes": Remote._recordings,
         "evento": Remote._event_photo, "gravacao": Remote._recording}
