"""Quem pode ver: a trava do app (senha ou Windows Hello) e a pagina no navegador.

A trava esconde as telas do SeeYoo. Ela nao cifra as gravacoes, e quem usa a
mesma conta do Windows consegue apagar as configuracoes; a tela diz isso.
"""

import ctypes
import hashlib
import hmac
import logging
import secrets
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import Property, QBuffer, QIODevice, QObject, Qt, QUrl, Signal, Slot

from . import hello, web
from .remote import Refused

SHORTEST = 4
AFTER = (0, 1, 5, 15, 30)  # minutos sem mexer no PC; 0 = nunca
PICTURE_SECS = 3


def _scramble(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 15, r=8, p=1,
                          maxmem=2 ** 26).hex()


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_secs():
    """Ha quantos segundos ninguem mexe no teclado nem no mouse deste PC."""
    info = _LastInput(ctypes.sizeof(_LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000


def _wait_text(seconds):
    seconds = int(seconds) + 1
    return f"Muitas tentativas. Espere {seconds} s" if seconds < 90 else \
        f"Muitas tentativas. Espere {round(seconds / 60)} min"


class Access(QObject):
    changed = Signal()
    lockedChanged = Signal()
    refused = Signal(str)  # o Windows Hello nao reconheceu
    entered = Signal(str)  # endereco do aparelho que entrou pelo navegador

    _opened = Signal()
    _hello_there = Signal(bool)
    _hello_said = Signal(bool)
    _sessions_changed = Signal()
    _picture_wanted = Signal(str, object)
    _asked = Signal(str, str, object, object)

    def __init__(self, store, find, parent=None):
        """find(id) -> Camera ou None."""
        super().__init__(parent)
        self._store, self._find = store, find
        self.remote = None  # remote.Remote: o que a pagina pode pedir
        self._locked = self.hasLock
        self._by_hello = False  # entrou sem a senha: pode trocar sem saber a antiga
        self._due = False       # o tempo passou com a tela de vigia aberta
        self._there = self._asking = False
        self._server = None
        self._cameras, self._hubs = [], {}  # o que o navegador ve; trocados inteiros
        self._problem = ""
        queued = Qt.ConnectionType.QueuedConnection
        # so depois do clique terminar: a tela que chamou deixa de existir
        self._opened.connect(lambda: self._set_locked(False), queued)
        self._hello_there.connect(self._on_hello_there, queued)
        self._hello_said.connect(self._on_hello_said, queued)
        self._sessions_changed.connect(self._keep_sessions, queued)
        self._picture_wanted.connect(self._on_picture_wanted, queued)
        self._asked.connect(self._on_asked, queued)

    def begin(self):
        hello.in_background(hello.available, self._hello_there.emit)
        if self.webOn:
            self._open_web()

    def close(self):
        self._keep_sessions()  # alguem pode ter entrado agora mesmo
        self._close_web()

    # ---------------------------------------------------------------- trava

    def _lock_data(self):
        data = self._store.prefs.get("lock")
        good = isinstance(data, dict) and all(isinstance(data.get(k), str) and data[k]
                                              for k in ("salt", "hash"))
        return data if good else {}

    def _keep_lock(self, **values):
        self._store.set_pref("lock", {**self._lock_data(), **values})
        self.changed.emit()

    def _matches(self, password):
        data = self._lock_data()
        try:
            salt = bytes.fromhex(data["salt"])
        except (KeyError, ValueError):
            return False
        return hmac.compare_digest(_scramble(password, salt), data["hash"])

    def _try(self, password):
        """'' se a senha confere. Os erros ficam guardados: reabrir nao zera a espera."""
        saved, now = self._store.prefs.get("lock_wrong") or {}, time.time()
        patience = web.Patience(most=600)
        try:
            patience.wrong, patience.until = int(saved.get("count", 0)), float(saved.get("until", 0))
        except (AttributeError, TypeError, ValueError):
            pass
        if patience.left(now):
            return _wait_text(patience.left(now))
        if self._matches(password):
            self._store.set_pref("lock_wrong", None)
            return ""
        patience.failed(now)
        self._store.set_pref("lock_wrong", dict(count=patience.wrong, until=patience.until))
        return _wait_text(patience.left(now)) if patience.left(now) else "Senha incorreta"

    def _set_locked(self, locked):
        if locked != self._locked:
            self._locked, self._due = locked, False
            self.lockedChanged.emit()

    @Slot()
    def lock(self):
        if self.hasLock:
            self._set_locked(True)

    @Slot(str, result=str)
    def unlock(self, password):
        """Devolve o erro, ou ''."""
        error = self._try(password)
        if not error:
            self._by_hello = False
            self._opened.emit()
            self.changed.emit()
        return error

    @Slot(QObject)
    def askHello(self, window):
        if not (self._there and self.helloOn and self._locked) or self._asking or window is None:
            return
        self._asking = True
        self.changed.emit()
        handle = int(window.winId())
        hello.in_background(lambda: hello.verify(handle, "Abrir o SeeYoo"), self._hello_said.emit)

    def _on_hello_there(self, there):
        self._there = there
        self.changed.emit()

    def _on_hello_said(self, known):
        self._asking = False
        if known and self._locked:
            self._by_hello = True
            self._store.set_pref("lock_wrong", None)
            self._set_locked(False)
        elif not known:
            self.refused.emit("O Windows Hello não confirmou. Tente de novo ou use a senha.")
        self.changed.emit()

    @Slot(str, str, str, result=str)
    def setLock(self, current, new, again):
        """Liga a trava ou troca a senha. Devolve o erro, ou ''."""
        if self.needsCurrent:
            error = self._try(current)
            if error:
                return error if error != "Senha incorreta" else "A senha atual não confere"
        if len(new) < SHORTEST:
            return f"Use pelo menos {SHORTEST} letras ou números"
        if new != again:
            return "As duas senhas estão diferentes"
        salt = secrets.token_bytes(16)
        self._keep_lock(salt=salt.hex(), hash=_scramble(new, salt))
        self._by_hello = False
        self.changed.emit()
        return ""

    @Slot(str, result=str)
    def removeLock(self, current):
        if self.needsCurrent:
            error = self._try(current)
            if error:
                return error if error != "Senha incorreta" else "A senha atual não confere"
        self._store.set_pref("lock", None)
        self._by_hello = False
        self._set_locked(False)
        self.changed.emit()
        return ""

    @Slot(int)
    def setLockAfter(self, minutes):
        if minutes in AFTER and self.hasLock:
            self._keep_lock(after=minutes)

    @Slot(bool)
    def setHello(self, on):
        if self.hasLock:
            self._keep_lock(hello=bool(on))

    def tick(self, guarding):
        """A cada segundo: ninguem mexe no PC ha tempo demais?"""
        after = self.lockAfter
        if self._locked or not after or idle_secs() < after * 60:
            return
        if guarding:  # a tela de vigia existe para ficar aberta sozinha
            self._due = True
        else:
            self.lock()

    def guard_left(self):
        if self._due:
            self.lock()

    hasLock = Property(bool, lambda self: bool(self._lock_data()), notify=changed)
    locked = Property(bool, lambda self: self._locked, notify=lockedChanged)
    needsCurrent = Property(bool, lambda self: self.hasLock and not self._by_hello, notify=changed)
    helloThere = Property(bool, lambda self: self._there, notify=changed)
    helloOn = Property(bool, lambda self: self._lock_data().get("hello") is not False,
                       notify=changed)
    askingHello = Property(bool, lambda self: self._asking, notify=changed)

    @Property(int, notify=changed)
    def lockAfter(self):
        after = self._lock_data().get("after", 0)
        return after if after in AFTER else 0

    # ------------------------------------------------------------ navegador

    def _web_data(self):
        data = self._store.prefs.get("web")
        good = isinstance(data, dict) and isinstance(data.get("rounds"), int) and all(
            isinstance(data.get(k), str) for k in ("salt", "stored"))
        return data if good else {}

    def _keep_web(self, **values):
        self._store.set_pref("web", {**self._web_data(), **values})
        self.changed.emit()

    @Slot(str, str, result=str)
    def setWebPassword(self, new, again):
        """Cria ou troca a senha da pagina e liga a pagina. Quem estava dentro sai."""
        if len(new) < web.SHORTEST:
            return f"Use pelo menos {web.SHORTEST} letras ou números"
        if len(set(new)) < 4 or new.lower() in ("12345678", "123456789", "1234567890", "senha123"):
            return "Essa senha é fácil de adivinhar"
        if new != again:
            return "As duas senhas estão diferentes"
        if self.hasLock and self._matches(new):
            return "Use uma senha diferente da trava do SeeYoo"
        self._close_web()
        self._keep_web(**web.make_secret(new), sessions=[])
        return self.setWeb(True)

    @Slot(bool, result=str)
    def setWeb(self, on):
        if on and not self._web_data():
            return "Crie a senha primeiro"
        if not on:
            self._close_web()
            self._keep_web(on=False)
            return ""
        self._open_web()
        self._keep_web(on=not self._problem)
        return self._problem

    @Slot()
    def disconnectAll(self):
        if self._server is not None:
            self._server.door.forget()

    def _open_web(self):
        if self._server is not None:
            return
        data = self._web_data()
        door = web.Door({k: data[k] for k in ("salt", "stored", "rounds")}, data.get("sessions"),
                        self._sessions_changed.emit, self.entered.emit)
        try:
            self._server = web.Server(web.PORT, door, lambda: self._cameras,
                                      lambda key: self._hubs.get(key), self._picture, self._ask)
        except OSError as e:
            logging.warning("pagina no navegador: %s", e)
            self._problem = f"A porta {web.PORT} deste PC já está em uso por outro programa"
        else:
            self._problem = ""
            self._server.open()
            for hub in self._hubs.values():
                hub.on = True
        self.changed.emit()

    def _close_web(self):
        server, self._server = self._server, None
        for hub in self._hubs.values():
            hub.on = False
        if server is not None:
            server.finish()

    def publish(self, cameras):
        """Thread da tela, a cada segundo e quando as cameras mudam."""
        hubs = {}
        for cam in cameras:
            hubs[cam.config.id] = cam.live
            if cam.live.on != (self._server is not None):
                cam.live.on = self._server is not None
        self._hubs = hubs
        self._cameras = [self._describe(c) for c in cameras]

    def _describe(self, c):
        return dict(id=c.config.id, name=c.name, status=c.status, rotation=c.rotation,
                    sound=c.hasAudio, happening=c.happening,
                    **(self.remote.state(c) if self.remote and self.webControl else {}))

    def _keep_sessions(self):
        if self._server is not None:
            self._keep_web(sessions=self._server.door.sessions())

    def _picture(self, camera_id):
        """Thread do navegador: a foto e tirada na thread da tela."""
        done, found = threading.Event(), []
        self._picture_wanted.emit(camera_id, (done, found))
        return found[0] if done.wait(PICTURE_SECS) and found else None

    def _on_picture_wanted(self, camera_id, answer):
        done, found = answer
        cam = self._find(camera_id)
        if cam is not None:
            image = cam.picture(640)
            if not image.isNull():
                buffer = QBuffer()
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                if image.save(buffer, "JPG", 75):
                    found.append(bytes(buffer.data()))
        done.set()

    def _ask(self, view, key, data):
        """Thread do navegador: (codigo, resposta) feitos na thread da tela."""
        done, found = threading.Event(), []
        self._asked.emit(view, key, data, (done, found))
        return found[0] if done.wait(PICTURE_SECS) and found else (503, "O SeeYoo está ocupado")

    def _on_asked(self, view, key, data, answer):
        done, found = answer
        try:
            if self.remote is None or not self.webControl:
                found.append((403, "O controle pela página está desligado no computador"))
            elif view != "comando":
                result = self.remote.answer(view, key, data)
                found.append((404, "Não existe") if result is None else (200, result))
            elif (cam := self._find(key)) is None:
                found.append((404, "Câmera não encontrada"))
            else:
                self.remote.command(cam, data)
                self.publish(self._store_cameras())
                found.append((200, dict(camera=self._describe(cam))))
        except Refused as e:
            found.append((409, str(e)))
        except Exception:  # noqa: BLE001  (um pedido estranho nao derruba a tela)
            logging.exception("pedido da pagina: %s", view)
            found.append((500, "O SeeYoo não conseguiu fazer isso"))
        done.set()

    def _store_cameras(self):
        return [cam for c in self._store.cameras if (cam := self._find(c.id)) is not None]

    @Slot(bool)
    def setWebControl(self, on):
        self._keep_web(control=bool(on))

    @Property(str, notify=changed)
    def webAddress(self):
        cameras = self._store.cameras
        address = web.own_address(cameras[0].host if cameras else "192.168.1.1")
        return f"http://{address}:{web.PORT}" if self._server is not None and address else ""

    webOn = Property(bool, lambda self: self._web_data().get("on") is True, notify=changed)
    webReady = Property(bool, lambda self: bool(self._web_data()), notify=changed)
    webControl = Property(bool, lambda self: self._web_data().get("control") is not False,
                          notify=changed)
    webProblem = Property(str, lambda self: self._problem, notify=changed)
    webUrl = Property(QUrl, lambda self: QUrl(f"http://127.0.0.1:{web.PORT}"), constant=True)
    devices = Property(int, lambda self: len(self._server.door.sessions()) if self._server else 0,
                       notify=changed)
