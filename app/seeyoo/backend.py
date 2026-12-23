"""Liga a interface aos dados: cameras, busca na rede, preferencias e avisos."""

import datetime as dt
import logging
import re
import socket
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PySide6.QtCore import (Property, QBuffer, QIODevice, QObject, QRect, QStandardPaths, Qt,
                            QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImage

from . import __version__, awake, chime, discovery, startup
from .access import Access
from .camera import LIVE, PRIVATE, Camera
from .core import vault
from .core.dvrip import DEFAULT_PORT as XMEYE_PORT
from .core.rtsp import (PROFILE_DVRIP, PROFILE_RTSP, PROFILE_YOOSEE, extract_password,
                        fill_password)
from .history import History, day_bounds
from .media import clip, loudness, motion, objects, recorder, scene
from .store import (FOLLOW, LOITER, MOST_POSITIONS, OBJECTS, CameraConfig, Store, clean_line,
                    clean_pets)
from .remote import Remote
from .update import Updates

ROOT = Path(__file__).resolve().parents[2]
LIMITS = (10, 30, 60, 120, 250, 500)  # GB
DEFAULT_LIMIT = 30
ALERT_EVERY = 60  # segundos entre avisos da mesma camera
OFFLINE_SECS = 60  # sem imagem por esse tempo = avisar
PHOTO_DELAY_MS = 1500  # a segunda foto costuma pegar a pessoa inteira
RECOGNISE_MS = 4000  # sem saber quem e depois disso, vale como "outro movimento"
KINDS = {"motion": "Movimento", "sound": "Som alto", "tamper": "Câmera tapada ou virada",
         "person": "Pessoa", "animal": "Animal", "vehicle": "Veículo",
         "line": "Cruzou a linha", "loiter": "Pessoa parada", "pet": "Pet"}
RANK = ("motion", "animal", "vehicle", "person")  # o mais importante da nome ao evento
SUMMARY_ORDER = ("person", "animal", "vehicle", "line", "loiter", "pet", "tamper", "sound", "motion")
EXTRA = ("line", "loiter", "pet")  # acontecem dentro de um movimento ja contado
SUMMARY_PHOTOS = 12
THEMES = ("system", "light", "dark")
_HOST = re.compile(r"(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?")


def usual_port(profile):
    return XMEYE_PORT if profile == PROFILE_DVRIP else 554


def parse_address(text, usual=554):
    """'192.168.1.2' ou '192.168.1.2:554' -> (host, porta); None se invalido."""
    host, colon, port = text.strip().partition(":")
    if not _HOST.fullmatch(host):
        return None
    if re.fullmatch(r"[\d.]+", host):  # parece IP: tem que ser um IP inteiro
        parts = host.split(".")
        if len(parts) != 4 or any(not p or int(p) > 255 for p in parts):
            return None
    if not colon:
        return host, usual
    if not re.fullmatch(r"\d{1,5}", port) or not 0 < int(port) < 65536:
        return None
    return host, int(port)


def _amount(size):
    return f"{size / 1e9:.1f} GB".replace(".", ",") if size >= 1e9 else f"{size / 1e6:.0f} MB"


def _length(seconds):
    seconds = round(seconds)
    return "" if seconds < 1 else f"{seconds} s" if seconds < 60 else \
        f"{seconds // 60} min {seconds % 60:02d} s"


def _times(starts):
    """[inicios] -> '3 vezes · 08:12 a 19:40'."""
    first, last = (time.strftime("%H:%M", time.localtime(t)) for t in (starts[0], starts[-1]))
    if len(starts) == 1:
        return f"1 vez, às {first}"
    return f"{len(starts)} vezes · " + (f"às {first}" if first == last else f"{first} a {last}")


def _day_title(when):
    day = dt.date.fromtimestamp(when)
    ago = (dt.date.today() - day).days
    return {0: "Hoje", 1: "Ontem"}.get(ago) or f"{day:%d/%m/%Y}"


def event_title(kind, note):
    if kind == "pet" and note:
        return f"Pet: {note}"
    if kind == "line" and note:
        return f"{KINDS.get(note, note)} cruzou a linha"
    return KINDS.get(kind, kind)


def scene_rules(c):
    if not c.smart:
        return None
    return scene.Rules(tuple(c.line), c.line_one_way, c.line_all, c.loiter * 60,
                       tuple((z["name"], tuple(z["box"])) for z in c.pets))


def in_schedule(config, when):
    """O horario de avisos desta camera inclui este instante?"""
    if not config.alert_from:
        return True
    moment = time.localtime(when)
    now, day = time.strftime("%H:%M", moment), moment.tm_wday
    if config.alert_from < config.alert_to:
        inside = config.alert_from <= now < config.alert_to
    else:  # passa da meia-noite: a madrugada pertence ao dia em que comecou
        inside = now >= config.alert_from or now < config.alert_to
        if now < config.alert_to and now < config.alert_from:
            day = (day - 1) % 7
    return inside and config.alert_days[day] == "1"


def _minutes(seconds):
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def read_time(text):
    """'7:05', '07:05' ou '22' -> 'HH:MM'; '' se invalido."""
    found = re.fullmatch(r"(\d{1,2})(?:[:h](\d{2})?)?", text.strip().lower())
    if not found:
        return ""
    hour, minute = int(found[1]), int(found[2] or 0)
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else ""


def read_form(data):
    """Formulario -> (campos da camera, senha). ValueError traz o texto do erro."""
    text = str(data.get("address") or "").strip()
    profile = data.get("profile")
    if profile not in (PROFILE_RTSP, PROFILE_DVRIP):
        profile = PROFILE_YOOSEE
    path = str(data.get("path") or "").strip()
    user = str(data.get("user") or "").strip()
    password = str(data.get("password") or "")
    if text.lower().startswith("rtsp://"):  # endereco completo colado
        try:
            url = urlsplit(text)
            text = f"{url.hostname or ''}:{url.port or 554}"
        except ValueError:
            raise ValueError("Endereço RTSP inválido") from None
        profile = PROFILE_RTSP
        path = url.path.lstrip("/") + (f"?{url.query}" if url.query else "")
        user = unquote(url.username or "") or user
        password = unquote(url.password or "") or password
    address = parse_address(text, usual_port(profile))
    if address is None:
        raise ValueError("Digite um IP válido, como 192.168.1.20")
    if profile != PROFILE_RTSP:
        path = ""
    channel = 0
    if profile == PROFILE_DVRIP:
        number = str(data.get("channel") or "").strip() or "1"
        if not re.fullmatch(r"\d{1,3}", number) or not 1 <= int(number) <= 256:
            raise ValueError("O canal vai de 1 a 256")
        channel = int(number) - 1
    path, found = extract_password(path)
    fields = dict(name=str(data.get("name") or "").strip()[:60], host=address[0],
                  port=address[1], profile=profile, path=path, user=user or "admin",
                  channel=channel)
    password = password or found or ""
    # senha vazia so quando a pessoa diz que e assim: errar bloqueia a conta
    fields["no_password"] = (profile == PROFILE_DVRIP and not password
                             and bool(data.get("noPassword")))
    return fields, password


class Backend(QObject):
    camerasChanged = Signal()
    currentChanged = Signal()
    noticeChanged = Signal()
    scanChanged = Signal()
    themeChanged = Signal()
    historyChanged = Signal()
    historyOpenChanged = Signal()
    alert = Signal(str, str, QImage, float)  # id da camera, titulo, imagem, hora
    eventsChanged = Signal()
    trouble = Signal(str, str, str)  # id da camera, titulo, texto
    windowClosed = Signal()
    privacyChanged = Signal()
    settingsChanged = Signal()
    floatingChanged = Signal()
    guardChanged = Signal()
    allHistoryChanged = Signal()
    summaryReady = Signal(str, str)  # titulo, texto
    summaryAsked = Signal(str)  # dia que a tela deve mostrar
    revealAsked = Signal()  # a janela principal precisa aparecer
    exportingChanged = Signal()

    _exported = Signal(str, str)  # arquivo, erro (thread que salva o trecho)

    # vem da thread da busca
    _scan_found = Signal(int, object)
    _scan_progress = Signal(int, float)
    _scan_done = Signal(int, bool)

    def __init__(self, store, use_gpu=True, parent=None):
        super().__init__(parent)
        self._store = store
        self._use_gpu = use_gpu
        self._cameras = []
        self._current = None
        self._history = History(store.dir / "history.db")
        self._history_open = False
        self._target = None  # (camera, hora) que a tela de gravacoes deve abrir
        self._window_shown = True
        self._floating = None  # camera na janelinha
        self._guard = False  # tela de vigia aberta
        self._all_history = False  # gravacoes de todas as cameras juntas
        self._without_image = {}  # camera -> segundos sem imagem
        self._export = None  # thread que salva um trecho
        self._cancel_export = threading.Event()
        self._exported.connect(self._on_exported, Qt.ConnectionType.QueuedConnection)
        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self._tick)
        self._events = {}  # (camera, tipo) -> evento em andamento no historico
        self._labels = {}  # evento de movimento em andamento -> quem apareceu
        self._alerted = {}  # (camera, tipo) -> hora do ultimo aviso
        self._failing = set()  # cameras cuja gravacao continua ja foi avisada
        self._notice, self._notice_url = store.problem or self._history.problem, QUrl()
        self._updates = Updates(store, self)
        self._updates.found.connect(lambda version: self._set_notice(
            f"SeeYoo {version} disponível. Abra os Ajustes para atualizar."))
        self._scan_id = 0
        self._scanning = False
        self._progress = 0.0
        self._devices = []
        self._scan_message = ""
        self._scan_found.connect(self._on_found)
        self._scan_progress.connect(self._on_progress)
        self._scan_done.connect(self._on_done)
        self._access = Access(store, self._find, self)
        self._access.remote = self._remote = Remote(self, self._history)
        self._access.lockedChanged.connect(self._on_locked)
        self._access.entered.connect(lambda address: self._set_notice(
            f"Um aparelho entrou pelo navegador: {address}"))
        self.camerasChanged.connect(lambda: self._access.publish(self._cameras))

    # -------------------------------------------------------------- cameras

    def begin(self):
        count = self._store.import_from_yoofree()
        if count:
            names = ", ".join(c.name or c.host for c in self._store.cameras)
            self._set_notice(f"Importado do YooFree: {names}")
        self._open_all()
        self._access.begin()
        self._timer.start()

    def _open_all(self):
        self._cameras = [self._build(c) for c in self._store.cameras]
        self.camerasChanged.emit()
        self.openCamera(self._cameras[0] if len(self._cameras) == 1 else None)

    def shutdown(self):
        self.cancelScan()
        self._updates.close()
        self._timer.stop()
        self._access.close()
        awake.keep(False)
        self._cancel_export.set()
        if self._export is not None:
            self._export.join(10)
        for cam in self._cameras:
            cam.stop()  # todas param antes de esperar os arquivos
        for cam in self._cameras:
            cam.close()
        objects.close_shared()
        for event in self._events.values():  # visita do pet ainda aberta
            self._history.end_event(event, time.time())
        self._history.close()

    def _build(self, config, password=None):
        if password is None:
            password = "" if config.no_password else vault.get(config.id) or ""
        cam = Camera(config.host, config.port, fill_password(config.path, password),
                     config.user, password, config.profile, config.name,
                     self._use_gpu, config.rotation, config.auth_failed, config.channel,
                     config.no_password, parent=self)
        cam.config = config
        cam.invert = (config.invert_x, config.invert_y)
        cam.setOwnZoom(config.own_zoom)
        cam.muted = bool(self._store.prefs.get("muted", True))
        cam.mutedChanged.connect(lambda: self._on_muted(cam))
        cam.brighten = config.brighten
        cam.brightenChanged.connect(lambda: self._keep(config, brighten=cam.brighten))
        cam.enhance = config.enhance
        cam.enhanceChanged.connect(lambda: self._keep(config, enhance=cam.enhance))
        cam.rotationChanged.connect(lambda: self._keep(config, rotation=cam.rotation))
        cam.passwordRefused.connect(lambda: self._keep(config, auth_failed=True))
        cam.connected.connect(lambda: self._keep(config, auth_failed=False))
        cam.message.connect(self._set_notice)
        cam.message.connect(lambda text, url: self._remote.heard(config.id, text))
        cam.pilotChanged.connect(lambda: self._access.publish(self._cameras))  # a pagina ve na hora
        cam.segment.connect(lambda event: self._on_segment(config, event))
        cam.setRecordMode(config.record)
        cam.detected.connect(lambda *args: self._on_detected(config, cam, *args))
        cam.recognized.connect(lambda *args: self._on_recognized(config, cam, *args))
        cam.setMapFile(self._map_file(config.id))
        cam.setPositions(config.positions)
        cam.newLight.connect(lambda key, picture: self._on_new_light(config, key, picture))
        self._apply_watch(cam)
        if self._get_privacy():
            cam.setPrivate(True, self._privacy_text())
        cam.begin()
        return cam

    def _map_file(self, config_id):
        return self._store.dir / "mapas" / f"{config_id}.npz"

    # ------------------------------------------------------------- posicoes

    def _set_positions(self, cam, positions):
        self._keep(cam.config, positions=positions)
        cam.setPositions(positions)

    @Slot(QObject, str, str, result=str)
    def savePosition(self, cam, position_id, name):
        """Guarda para onde a camera aponta agora; id vazio = posicao nova. Devolve o erro, ou ''."""
        positions, name = cam.config.positions, name.strip()[:30]
        if not position_id and len(positions) >= MOST_POSITIONS:
            return f"Já são {MOST_POSITIONS} posições, o máximo"
        if cam.pilotState:
            return "Espere a câmera parar"
        portrait = cam.portrait() if cam.status == LIVE else None
        if portrait is None:
            return "Espere a imagem aparecer"
        if portrait.flat:
            return "Aqui a imagem é lisa demais para reconhecer depois. Aponte para algo com detalhes."
        old = next((p for p in positions if p["id"] == position_id), None)
        if position_id and old is None:
            return "Essa posição não existe mais"
        number = next(n for n in range(1, 99) if f"Posição {n}" not in [p["name"] for p in positions])
        new = dict(id=position_id or uuid.uuid4().hex[:8],
                   name=name or (old["name"] if old else f"Posição {number}"),
                   pictures=[portrait.pack()], photo=self._image_url(cam.picture(200)))
        self._set_positions(cam, [new if p is old else p for p in positions] if old
                            else [*positions, new])
        cam.arrivedAt(new)
        return ""

    @Slot(QObject, str, str)
    def renamePosition(self, cam, position_id, name):
        name = name.strip()[:30]
        if name:
            self._set_positions(cam, [{**p, "name": name} if p["id"] == position_id else p
                                      for p in cam.config.positions])

    @Slot(QObject, str)
    def removePosition(self, cam, position_id):
        self._set_positions(cam, [p for p in cam.config.positions if p["id"] != position_id])

    def _on_new_light(self, config, position_id, picture):
        cam = self._find(config.id)
        if cam is not None:  # o primeiro e o que a pessoa guardou; os outros se revezam
            self._set_positions(cam, [
                {**p, "pictures": p["pictures"][:1] + [*p["pictures"][1:], picture][-2:]}
                if p["id"] == position_id else p for p in config.positions])

    def _keep(self, config, **values):
        if all(getattr(config, key) == value for key, value in values.items()):
            return
        for key, value in values.items():
            setattr(config, key, value)
        self._store.save()

    def _on_muted(self, cam):
        self._store.set_pref("muted", cam.muted)
        for other in self._cameras:
            other.muted = cam.muted

    def _find(self, config_id):
        return next((c for c in self._cameras if c.config.id == config_id), None)

    def findCamera(self, config_id):
        return self._find(config_id)

    @Slot(QObject)
    def openCamera(self, cam):
        self._current = cam
        if self._history_open:
            self._history_open = False
            self.historyOpenChanged.emit()
        self.setGuard(False)
        self.showAllHistory(False)
        self._update_sound()
        self.currentChanged.emit()

    def _update_sound(self):
        """So uma fala por vez: a da janelinha ou a que esta aberta ao vivo na tela."""
        seen = self._window_shown and not self._history_open and not self._access.locked
        live = self._current if seen else None
        for cam in self._cameras:
            cam.setAudible(cam is (self._floating or live))

    @Slot(QObject)
    def setFloating(self, cam):
        """Camera na janelinha por cima dos outros programas; None fecha."""
        if cam is self._floating:
            return
        self._floating = cam
        self._update_sound()
        self.floatingChanged.emit()
        if cam is None and not self._window_shown and not self.keepsRunning:
            self.windowClosed.emit()  # nao sobrou nada aberto nem vigiando

    @Slot()
    def openFloating(self):
        """Da janelinha de volta para a janela principal."""
        cam = self._floating
        if cam is not None:
            self.openCamera(cam)
            self.revealAsked.emit()
            self.setFloating(None)

    @Slot(result="QVariantMap")
    def floatState(self):
        state = self._on_screen(self._store.prefs.get("float"))
        return state or {}

    @Slot(int, int, int, int)
    def saveFloat(self, x, y, width, height):
        self._store.set_pref("float", dict(x=x, y=y, width=width, height=height))

    @Slot(bool)
    def setGuard(self, on):
        if on != self._guard:
            self._guard = on
            awake.keep(on)
            self.guardChanged.emit()
            if not on:
                self._access.guard_left()

    def _on_locked(self):
        if self._access.locked:
            self.setGuard(False)
        self._update_sound()

    @Slot()
    def lockNow(self):
        """Pedido da pessoa: some tudo, ate a janelinha."""
        if self._access.hasLock:
            self._access.lock()
            self.setFloating(None)

    def _get_guard_single(self):
        return bool(self._store.prefs.get("guard_single"))

    def _set_guard_single(self, on):
        self._store.set_pref("guard_single", bool(on))
        self.settingsChanged.emit()

    @Slot()
    def showGrid(self):
        self.openCamera(None)

    def _duplicate(self, fields, ignore=""):
        same = ("host", "port", "path", "channel")
        return any(all(getattr(c, k) == fields[k] for k in same)
                   and c.id != ignore for c in self._store.cameras)

    def _save_password(self, config, password):
        if password and not vault.set(config.id, password):
            self._set_notice("Não consegui guardar a senha no Windows. "
                             "Ela vale só até fechar o SeeYoo.")

    @Slot("QVariantMap", result=str)
    def addCamera(self, data):
        """Devolve o erro para mostrar no formulario, ou ''."""
        try:
            fields, password = read_form(data)
        except ValueError as e:
            return str(e)
        if self._duplicate(fields):
            return "Essa câmera já está no SeeYoo"
        config = CameraConfig(**fields)
        self._save_password(config, password)
        self._store.add(config)
        cam = self._build(config, password)
        self._cameras.append(cam)
        self.camerasChanged.emit()
        self.openCamera(cam)
        return ""

    @Slot(str, "QVariantMap", result=str)
    def updateCamera(self, config_id, data):
        old = self._find(config_id)
        if old is None:
            return "Essa câmera não existe mais"
        try:
            fields, password = read_form(data)
        except ValueError as e:
            return str(e)
        if self._duplicate(fields, ignore=config_id):
            return "Essa câmera já está no SeeYoo"
        config = old.config
        reconnect = bool(password) or any(
            getattr(config, k) != v for k, v in fields.items() if k != "name")
        self._save_password(config, password)
        self._keep(config, **fields, invert_x=bool(data.get("invertX")),
                   invert_y=bool(data.get("invertY")), own_zoom=bool(data.get("ownZoom")))
        old.invert = (config.invert_x, config.invert_y)
        old.setOwnZoom(config.own_zoom)
        old.setName(config.name or config.host)
        if config.no_password:
            vault.delete(config.id)
        if reconnect:  # endereco ou senha mudou: conexao nova
            self._keep(config, auth_failed=False)
            old.close()
            new = self._build(config, password or None)
            self._cameras[self._cameras.index(old)] = new
            was_open = self._current is old
            if was_open:
                self.openCamera(new)
            else:
                new.setAudible(False)
            if self._floating is old:
                self.setFloating(new)
            self.camerasChanged.emit()
            old.deleteLater()
        return ""

    @Slot(str)
    def removeCamera(self, config_id):
        cam = self._find(config_id)
        if cam is None:
            return
        if self._floating is cam:
            self.setFloating(None)
        cam.close()
        self._cameras.remove(cam)
        self._store.remove(config_id)
        vault.delete(config_id)
        self._map_file(config_id).unlink(missing_ok=True)
        if self._current is cam:
            self.showGrid()
        self.camerasChanged.emit()
        cam.deleteLater()

    @Slot(QObject, result="QVariantMap")
    def cameraData(self, cam):
        """Dados para o formulario de edicao. A senha nunca volta para a tela."""
        c = cam.config
        port = "" if c.port == usual_port(c.profile) else f":{c.port}"
        return dict(id=c.id, name=c.name, address=c.host + port, user=c.user, path=c.path,
                    profile=c.profile, invertX=c.invert_x, invertY=c.invert_y,
                    ownZoom=c.own_zoom, noPassword=c.no_password, channel=str(c.channel + 1))

    # -------------------------------------------------- gravacao automatica

    def _on_segment(self, config, event):
        kind, *rest = event
        if kind == "segment_failed":
            if config.id not in self._failing:
                self._failing.add(config.id)
                self._set_notice(f"A gravação de {config.name or config.host} "
                                 f"parou: {rest[0]}. Vou tentar de novo.")
            return
        path, start, end, size = rest
        self._history.save(config.id, path, start, end, size, kind != "segment_close")
        if kind == "segment_grow":
            self._failing.discard(config.id)
        else:
            self._history.prune(self._get_limit() * 1_000_000_000)
        self.historyChanged.emit()

    @Slot(QObject, str)
    def setRecordMode(self, cam, mode):
        c = cam.config
        if mode not in recorder.MODES:
            return
        self._failing.discard(c.id)
        self._keep(c, record=mode)
        if mode == "motion" and not (c.motion or c.sound):
            # quem so quer gravar nao pediu avisos
            self._keep(c, motion=True, motion_alert=False)
            self._apply_watch(cam)
            self._set_notice("Liguei também a detecção de movimento. "
                             "Para receber avisos, use o sino na câmera.")
        cam.setRecordMode(mode)
        self.historyChanged.emit()

    @Slot(bool)
    def showHistory(self, visible):
        """Tela de gravacoes da camera aberta; o som ao vivo cala enquanto isso."""
        if self._current is None or visible == self._history_open:
            return
        self._history_open = visible
        self._update_sound()
        self.historyOpenChanged.emit()

    @Slot(bool)
    def showAllHistory(self, visible):
        if visible != self._all_history:
            self._all_history = visible
            self.allHistoryChanged.emit()

    @Slot(QObject, str, float)
    def openMoment(self, cam, day, second):
        """Gravacoes so desta camera, nesta hora."""
        self.openCamera(cam)
        self._target = day_bounds(day)[0] + second
        self.showHistory(True)

    @Slot(result="QVariantMap")
    def takeTarget(self):
        """Dia e segundo pedidos pelo aviso clicado; vale uma vez."""
        target, self._target = self._target, None
        if target is None:
            return {}
        day = time.strftime("%Y-%m-%d", time.localtime(target))
        return dict(day=day, second=target - day_bounds(day)[0])

    @Slot(str, float)
    def openEvent(self, config_id, when):
        """Aviso clicado: a gravacao daquela hora ou, sem gravacao, o ao vivo."""
        cam = self._find(config_id)
        if cam is None:
            return
        self.openCamera(cam)
        if self._history.covers(config_id, when):
            self._target = when
            self.showHistory(True)

    @Slot(QObject, result="QStringList")
    def recordedDays(self, cam):
        return self._history.days(cam.config.id)

    @Slot(QObject, str, bool, result="QVariantList")
    def recordedParts(self, cam, day, check_files):
        """Partes do dia; start/end em segundos desde a meia-noite."""
        if check_files:
            self._history.forget_missing(cam.config.id, day)
        midnight = day_bounds(day)[0]
        return [dict(url=QUrl.fromLocalFile(path), start=start - midnight, end=end - midnight,
                     protected=bool(kept))
                for path, start, end, kept in self._history.segments(cam.config.id, day)]

    @Slot(QObject, str, float, float, bool)
    def protect(self, cam, day, start, end, on):
        """Protege as partes inteiras que tocam o intervalo."""
        midnight = day_bounds(day)[0]
        if self._history.protect(cam.config.id, midnight + start, midnight + end, on):
            self._set_notice("Protegido. O limite de espaço não apaga mais este pedaço." if on
                             else "Proteção retirada")
            if not on:
                self._history.prune(self._get_limit() * 1_000_000_000)
            self.historyChanged.emit()

    @Slot(QObject, str, float, float)
    def saveClip(self, cam, day, start, end):
        if self._export is not None:
            return
        midnight = day_bounds(day)[0]
        start, end = midnight + start, midnight + end
        parts = [row[:3] for row in self._history.segments(cam.config.id, day)]
        try:
            path = recorder.new_file("video", f"{cam.name} trecho", "mp4",
                                     dt.datetime.fromtimestamp(start))
        except OSError as e:
            self._set_notice(f"Não consegui salvar o trecho: {recorder.explain(e)}")
            return

        def run():
            error = ""
            try:
                if not clip.export(parts, start, end, path, self._cancel_export.is_set):
                    error = "não há gravação nesse intervalo"
            except Exception as e:  # noqa: BLE001  (a tela precisa saber o motivo)
                logging.exception("falha ao salvar trecho")
                error = recorder.explain(e)
            try:
                self._exported.emit(str(path), error)
            except RuntimeError:
                pass  # o app fechou

        self._export = threading.Thread(target=run, name="trecho", daemon=True)
        self._export.start()
        self.exportingChanged.emit()

    def _on_exported(self, path, error):
        self._export = None
        self.exportingChanged.emit()
        if error:
            self._set_notice(f"Não consegui salvar o trecho: {error}")
        else:
            self._set_notice("Trecho salvo em Vídeos", QUrl.fromLocalFile(str(Path(path).parent)))

    @Slot(QObject, str, result="QVariantList")
    def recordedEvents(self, cam, day):
        midnight = day_bounds(day)[0]
        return [dict(start=start - midnight, end=end - midnight, kind=kind)
                for start, end, kind in self._history.events(cam.config.id, day)]

    @Slot(QObject, result=str)
    def pictureUrl(self, cam):
        """Imagem de agora sem girar, para desenhar por cima; '' se nao ha."""
        return self._image_url(cam.picture(640, rotated=False))

    @staticmethod
    def _image_url(image):
        if image.isNull():
            return ""
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "JPG", 85)
        return "data:image/jpeg;base64," + bytes(buffer.data().toBase64()).decode()

    @staticmethod
    def _area_cells(box):
        """Retangulo x0, y0, x1, y1 (0 a 1) -> quadradinhos que ele toca."""
        x0, x1 = sorted((box[0], box[2]))
        y0, y1 = sorted((box[1], box[3]))
        x0, y0 = min(x0, 0.999), min(y0, 0.999)  # um clique vale o quadradinho dele
        x1, y1 = max(x1, x0 + 0.001), max(y1, y0 + 0.001)
        return "".join(
            "1" if (c + 1) / motion.COLS > x0 and c / motion.COLS < x1
            and (r + 1) / motion.ROWS > y0 and r / motion.ROWS < y1 else "0"
            for r in range(motion.ROWS) for c in range(motion.COLS))

    @Slot(int, str, str, result="QVariantList")
    @Slot(int, str, str, "QVariantList", result="QVariantList")
    def events(self, limit, kind, config_id, area=()):
        """Lista de eventos, do mais novo ao mais antigo; area = [x0, y0, x1, y1]."""
        names = {c.id: c.name or c.host for c in self._store.cameras}
        rows = []
        for event, camera, what, start, end, recorded, note in self._history.latest_events(
                limit, kind, config_id, self._area_cells(area) if len(area) == 4 else ""):
            photo = self._history.photo(event)
            rows.append(dict(
                id=event, cameraId=camera, camera=names.get(camera, "Câmera removida"), kind=what,
                title=event_title(what, note), day=_day_title(start), when=start,
                time=time.strftime("%H:%M:%S", time.localtime(start)),
                length=_length(end - start), recorded=bool(recorded) and camera in names,
                photo=QUrl.fromLocalFile(str(photo)) if photo.exists() else QUrl()))
        return rows

    @Slot(str, result="QStringList")
    def petSummary(self, config_id):
        """Uma frase por area do pet, so de hoje; '' = todas as cameras."""
        out, today = [], dt.date.today().isoformat()
        for c in self._store.cameras:
            if not c.pets or not c.smart or config_id not in ("", c.id):
                continue
            seen = {note: (count, last) for note, count, last in self._history.visits(c.id, today)}
            for zone in c.pets:
                count, last = seen.get(zone["name"], (0, 0))
                text = "nenhuma visita hoje" if not count else (
                    f"{count} visita{'s' if count > 1 else ''} hoje · última às "
                    + time.strftime("%H:%M", time.localtime(last)))
                out.append(f"{zone['name']}: {text}")
        return out

    # ------------------------------------------------------- resumo do dia

    @Slot(result="QStringList")
    def eventDays(self):
        return self._history.event_days()

    @Slot(str, result="QVariantList")
    def daySummary(self, day):
        """Por camera: frases, acontecimentos por hora, fotos e tempo gravado."""
        out = []
        for c in self._store.cameras:
            hours, groups, photos = [0] * 24, {}, []
            for event, kind, start, note, recorded in self._history.day_events(c.id, day):
                title = event_title(kind, note)
                groups.setdefault((SUMMARY_ORDER.index(kind) if kind in SUMMARY_ORDER else 99,
                                   title, kind), []).append(start)
                if kind in EXTRA:  # a mesma aparicao ja contou como movimento
                    continue
                hours[time.localtime(start).tm_hour] += 1
                photo = self._history.photo(event)
                if photo.exists():
                    photos.append(dict(kind=kind, title=title, when=start, cameraId=c.id,
                                       recorded=bool(recorded),
                                       time=time.strftime("%H:%M:%S", time.localtime(start)),
                                       photo=QUrl.fromLocalFile(str(photo))))
            lines = [dict(kind=kind, title=title, text=_times(starts))
                     for (_, title, kind), starts in sorted(groups.items())]
            # as mais importantes entram primeiro; na tela ficam por hora
            photos.sort(key=lambda p: (SUMMARY_ORDER.index(p["kind"]), -p["when"]))
            photos = sorted(photos[:SUMMARY_PHOTOS], key=lambda p: p["when"])
            recorded = self._history.recorded_secs(c.id, day)
            out.append(dict(
                name=c.name or c.host, lines=lines, hours=hours, photos=photos,
                footer=f"{_minutes(recorded)} de gravação" if recorded >= 1 else "",
                empty="Nada aconteceu." if self._watched(c) else
                      "Esta câmera não está vigiando nada. Ligue no sino, na tela dela."))
        return out

    @staticmethod
    def _watched(c):
        return c.motion or c.sound or c.tamper

    def _summary_text(self, day):
        """Uma linha para o aviso: 'Pessoa 4, Animal 2'."""
        counts = {}
        for c in self._store.cameras:
            for _, kind, _, note, _ in self._history.day_events(c.id, day):
                title = event_title(kind, note)
                counts[title, kind] = counts.get((title, kind), 0) + 1
        order = sorted(counts.items(), key=lambda i: (SUMMARY_ORDER.index(i[0][1])
                                                      if i[0][1] in SUMMARY_ORDER else 99, i[0][0]))
        return " · ".join(f"{title}: {n}" for (title, _), n in order) or "Nada aconteceu"

    def _check_summary(self):
        """Uma vez por dia, na hora escolhida; com o PC desligado na hora, assim que abrir."""
        at, today = self._get_summary_time(), dt.date.today().isoformat()
        if (not at or self._store.prefs.get("summary_last") == today
                or time.strftime("%H:%M") < at
                or not any(map(self._watched, self._store.cameras))):
            return
        self._store.set_pref("summary_last", today)
        self.summaryReady.emit("Resumo do dia", self._summary_text(today))

    @Slot()
    def openSummary(self):
        self.summaryAsked.emit("")

    def _get_summary_time(self):
        return read_time(str(self._store.prefs.get("summary_time") or ""))

    @Slot(str, result=str)
    def setSummaryTime(self, text):
        """'' desliga. Devolve o erro, ou ''."""
        at = read_time(text) if text.strip() else ""
        if text.strip() and not at:
            return "Digite o horário assim: 21:00"
        if at != self._get_summary_time():
            self._store.set_pref("summary_time", at)
            # hora que ja passou: comeca amanha
            passed = at and at <= time.strftime("%H:%M")
            self._store.set_pref("summary_last", dt.date.today().isoformat() if passed else "")
            self.settingsChanged.emit()
        return ""

    def _get_limit(self):
        limit = self._store.prefs.get("limit_gb")
        return limit if limit in LIMITS else DEFAULT_LIMIT

    def _set_limit(self, limit):
        if limit in LIMITS and limit != self._get_limit():
            self._store.set_pref("limit_gb", limit)
            self._history.prune(limit * 1_000_000_000)
            self.historyChanged.emit()

    def _storage_text(self):
        modes = [c.record for c in self._store.cameras]
        if "motion" in modes:
            rate = self._history.calendar_rate()
        else:
            rate = self._history.daily_rate() * max(1, modes.count("always"))
        text = f"{_amount(self._history.total())} usados de {self._get_limit()} GB"
        kept = self._history.total(protected=True)
        if kept:
            text += f" + {_amount(kept)} protegidos"
        if rate:
            days = self._get_limit() * 1e9 / rate
            text += f" · guarda cerca de {days:.0f} dias" if days >= 2 else " · guarda cerca de 1 dia"
        return text

    @Slot()
    def openRecordings(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(recorder.folder("continua")))

    # ------------------------------------------------------- eventos e avisos

    def _apply_watch(self, cam):
        c = cam.config
        cam.setMotion(c.motion, c.motion_level, c.motion_ignored)
        cam.setSound(c.sound, c.sound_level)
        cam.setTamper(c.tamper)
        cam.setRules(scene_rules(c))
        cam.setFollow(c.follow if c.smart else ())

    def _on_detected(self, config, cam, kind, active, when, cells):
        key = (config.id, kind)
        if not active:
            event = self._events.pop(key, None)
            self._labels.pop(event, None)
            if event is not None:
                self._history.end_event(event, when, cells)
                self.historyChanged.emit()
                self.eventsChanged.emit()
            return
        event = self._events[key] = self._history.begin_event(config.id, when, kind)
        image = cam.picture(640)
        self._save_photo(event, image)
        QTimer.singleShot(PHOTO_DELAY_MS, self, lambda: self._photo_again(key, event, cam))
        self.historyChanged.emit()
        self.eventsChanged.emit()
        if kind == "motion" and config.smart and not objects.shared().problem:
            # espera saber quem e antes de incomodar
            QTimer.singleShot(RECOGNISE_MS, self,
                              lambda: self._on_unknown(config, cam, key, event, when))
        else:
            self._tell(config, kind, KINDS[kind], image, when)

    def _tell(self, config, kind, title, image, when):
        key = (config.id, title)
        wanted = config.motion_alert and (kind == "tamper" or in_schedule(config, when))
        if wanted and when - self._alerted.get(key, 0) >= ALERT_EVERY:
            self._alerted[key] = when
            self.alert.emit(config.id, f"{title}: {config.name or config.host}", image, when)

    def _on_unknown(self, config, cam, key, event, when):
        if (self._events.get(key) == event and event not in self._labels
                and ("other" in config.smart_alerts or objects.shared().problem)):
            self._tell(config, "motion", KINDS["motion"], cam.picture(640), when)

    def _on_recognized(self, config, cam, kind, new, when, detail):
        if kind == "pet_end":
            event = self._events.pop((config.id, "pet", detail), None)
            if event is not None:
                self._history.end_event(event, when)
                self.eventsChanged.emit()
            return
        if kind in RANK:
            event = self._events.get((config.id, "motion"))
            if event is not None and (RANK.index(kind)
                                      > RANK.index(self._labels.get(event, "motion"))):
                self._labels[event] = kind
                self._history.set_kind(event, kind)
                self._save_photo(event, cam.picture(640))
                self.historyChanged.emit()
                self.eventsChanged.emit()
            if new and kind in config.smart_alerts:
                self._tell(config, kind, KINDS[kind], cam.picture(640), when)
            return
        event, image = self._history.begin_event(config.id, when, kind, detail), cam.picture(640)
        self._save_photo(event, image)
        if kind == "pet":
            self._events[config.id, "pet", detail] = event
        if kind != "pet" or config.pet_alert:
            self._tell(config, kind, event_title(kind, detail), image, when)
        self.historyChanged.emit()
        self.eventsChanged.emit()

    def _save_photo(self, event, image):
        if not image.isNull() and not image.save(str(self._history.photo(event)), "JPG", 82):
            logging.warning("não salvei a foto do evento %s", event)

    def _photo_again(self, key, event, cam):
        # ainda acontecendo, e sem uma foto melhor de quem foi reconhecido
        if self._events.get(key) == event and event not in self._labels:
            self._save_photo(event, cam.picture(640))
            self.eventsChanged.emit()

    @Slot(QObject, result="QVariantMap")
    def alertData(self, cam):
        """Para a tela de avisos. A imagem vai sem girar, como o detector a ve."""
        c, url = cam.config, self.pictureUrl(cam)
        return dict(motion=c.motion, sound=c.sound, tamper=c.tamper, alert=c.motion_alert,
                    level=c.motion_level if c.motion_level in motion.LEVELS
                    else motion.DEFAULT_LEVEL,
                    soundLevel=c.sound_level if c.sound_level in loudness.LEVELS
                    else loudness.DEFAULT_LEVEL,
                    cells=[bool(v) for v in motion.parse_ignored(c.motion_ignored).flat],
                    columns=motion.COLS, rows=motion.ROWS, image=url,
                    chime=self.chimeOf(c.id), days=[d == "1" for d in c.alert_days],
                    smart=c.smart, smartAlerts=list(c.smart_alerts), line=list(c.line),
                    lineOneWay=c.line_one_way, lineAll=c.line_all, loiter=c.loiter,
                    pets=[dict(name=z["name"], box=list(z["box"])) for z in c.pets],
                    petAlert=c.pet_alert, follow=list(c.follow), canFollow=cam.canAim,
                    smartProblem=objects.shared().problem,
                    **{"from": c.alert_from, "to": c.alert_to})

    @Slot(QObject, "QVariantMap", result=str)
    def setAlerts(self, cam, data):
        """Guarda so o que veio em `data`. Devolve o erro, ou ''."""
        c = cam.config
        begin, end = (str(data.get(k, old)).strip() for k, old in
                      (("from", c.alert_from), ("to", c.alert_to)))
        if begin or end:
            begin, end = read_time(begin), read_time(end)
            if not begin or not end:
                return "Digite o horário assim: 22:00"
        days = data.get("days")
        days = c.alert_days if days is None else "".join("1" if d else "0" for d in days)
        if begin and "1" not in days:
            return "Escolha pelo menos um dia"
        cells = data.get("cells")
        ignored = c.motion_ignored if cells is None else (
            "".join("1" if v else "0" for v in cells) if any(cells) else "")
        watch_motion = bool(data.get("motion", c.motion))
        smart = bool(data.get("smart", c.smart and watch_motion))
        chosen = data.get("smartAlerts", c.smart_alerts)
        loiter = int(data.get("loiter", c.loiter))
        self._keep(c, smart=smart, smart_alerts=[k for k in OBJECTS if k in chosen],
                   line=clean_line(data.get("line", c.line)),
                   line_one_way=bool(data.get("lineOneWay", c.line_one_way)),
                   line_all=bool(data.get("lineAll", c.line_all)),
                   loiter=loiter if loiter in LOITER else 0,
                   pets=clean_pets(data.get("pets", c.pets)),
                   pet_alert=bool(data.get("petAlert", c.pet_alert)),
                   follow=[k for k in FOLLOW if k in data.get("follow", c.follow)],
                   motion=watch_motion or smart,
                   motion_level=str(data.get("level", c.motion_level)), motion_ignored=ignored,
                   motion_alert=bool(data.get("alert", c.motion_alert)),
                   sound=bool(data.get("sound", c.sound)),
                   sound_level=str(data.get("soundLevel", c.sound_level)),
                   tamper=bool(data.get("tamper", c.tamper)),
                   alert_from=begin, alert_to=end, alert_days=days,
                   chime=str(data.get("chime", c.chime)))
        self._apply_watch(cam)
        if c.record == "motion" and not (c.motion or c.sound):
            self.setRecordMode(cam, "off")
            self._set_notice("A gravação só com movimento também foi desligada")
        return ""

    def chimeOf(self, config_id):
        name = next((c.chime for c in self._store.cameras if c.id == config_id), chime.WINDOWS)
        return name if name in dict(chime.NAMES) else chime.WINDOWS

    @Slot(str)
    def playChime(self, name):
        if name in dict(chime.NAMES):
            chime.play(name)

    @property
    def keepsRunning(self):
        """Ha trabalho a fazer com a janela fechada?"""
        return self._floating is not None or self._access.webOn or any(
            c.record != "off" or c.motion or c.sound or c.tamper for c in self._store.cameras)

    def setWindowShown(self, shown):
        self._window_shown = shown
        if not shown:
            self.showHistory(False)
            self.showAllHistory(False)
            self.setGuard(False)
            self._access.lock()
        self._update_sound()

    @Slot()
    def tellDrag(self):
        if self.firstTime("told_drag"):
            self._set_notice("Dica: arraste a imagem para apontar a câmera para outro lado")

    def firstTime(self, what):
        """True so na primeira vez que perguntarem por isto."""
        first = not self._store.prefs.get(what)
        self._store.set_pref(what, True)
        return first

    def _tick(self):
        self._access.tick(self._guard)
        self._access.publish(self._cameras)
        self._check_summary()
        if self._get_privacy():
            until = self._store.prefs.get("privacy_until")
            if until != -1 and time.time() >= until:
                self.setPrivacy(0)
            return
        for cam in self._cameras:
            c, before = cam.config, self._without_image.get(cam.config.id, 0)
            if cam.status in (LIVE, PRIVATE):
                self._without_image.pop(c.id, None)
                if before >= OFFLINE_SECS and self._get_offline_alert():
                    self._tell_trouble(c, "A imagem voltou", f"Ficou fora por {_minutes(before)}")
                continue
            # conta batidas do relogio, e nao horas: o PC pode ter dormido no meio
            self._without_image[c.id] = before + 1
            if before + 1 == OFFLINE_SECS and self._get_offline_alert():
                since = time.strftime("%H:%M", time.localtime(time.time() - OFFLINE_SECS))
                self._tell_trouble(c, "Sem imagem", f"Desde {since} · clique para ver")

    def _tell_trouble(self, config, title, text):
        name = config.name or config.host
        self._set_notice(f"{name}: {title.lower()}. {text.split(' · ')[0]}")
        self.trouble.emit(config.id, f"{title}: {name}", text)

    def _get_offline_alert(self):
        return bool(self._store.prefs.get("offline_alert", True))

    def _set_offline_alert(self, on):
        self._store.set_pref("offline_alert", bool(on))
        self.settingsChanged.emit()

    def openById(self, config_id):
        cam = self._find(config_id)
        if cam is not None:
            self.openCamera(cam)

    # --------------------------------------------------------- privacidade

    def _get_privacy(self):
        """Vale mesmo se o app reabrir: privacidade nao pode acabar por acaso."""
        return bool(self._store.prefs.get("privacy_until"))

    def _privacy_text(self):
        until = self._store.prefs.get("privacy_until")
        end = ("Até você desligar" if until == -1
               else time.strftime("Volta às %H:%M", time.localtime(until)))
        return (f"{end}. O SeeYoo não recebe imagem nem som e não grava. "
                "A câmera segue ligada: outros aplicativos ainda podem vê-la.")

    @Slot(int)
    def setPrivacy(self, minutes):
        """Minutos; -1 = ate desligar; 0 = desligar agora."""
        until = minutes if minutes <= 0 else time.time() + minutes * 60
        self._store.set_pref("privacy_until", until)
        for cam in self._cameras:
            if until:
                cam.setPrivate(True, self._privacy_text())
            else:
                cam.setPrivate(False)
        self._without_image.clear()
        self.privacyChanged.emit()

    # ------------------------------------------------------ ajustes e backup

    @Slot(result=bool)
    def startsWithWindows(self):
        return startup.enabled()

    @Slot(bool, result=str)
    def setStartsWithWindows(self, on):
        try:
            startup.set_enabled(on)
        except OSError as e:
            return f"O Windows não deixou mudar: {recorder.explain(e)}"
        return ""

    @Slot(result=QUrl)
    def backupName(self):
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation)
        return QUrl.fromLocalFile(str(Path(documents) / f"SeeYoo {dt.date.today()}.json"))

    @Slot(QUrl, result=str)
    def saveBackup(self, url):
        """Devolve o erro, ou ''."""
        try:
            self._store.backup(url.toLocalFile())
        except OSError as e:
            return f"Não consegui salvar: {recorder.explain(e)}"
        return ""

    @Slot(QUrl, result=str)
    def restoreBackup(self, url):
        try:
            cameras, prefs = Store.read_backup(url.toLocalFile())
            if any(parse_address(f"{c.host}:{c.port}") is None for c in cameras):
                raise ValueError("O backup tem uma câmera com endereço inválido")
            self._store.replace(cameras, prefs)
        except ValueError as e:
            return str(e)
        except OSError as e:
            return f"Não consegui restaurar: {recorder.explain(e)}"
        self.setFloating(None)
        self.openCamera(None)
        old = self._cameras
        for cam in old:
            cam.stop()
        for cam in old:
            cam.close()
        self._without_image.clear()
        self._open_all()
        for cam in old:
            cam.deleteLater()
        self.themeChanged.emit()
        self.settingsChanged.emit()
        self.historyChanged.emit()
        return ""

    # -------------------------------------------------------- busca na rede

    @Slot()
    def scanNetwork(self):
        self._scan_id += 1
        scan_id = self._scan_id
        self._scanning, self._progress = True, 0.0
        self._devices, self._scan_message = [], ""
        self.scanChanged.emit()

        def run():
            try:
                online = discovery.scan(
                    lambda d: self._scan_found.emit(scan_id, d),
                    lambda p: self._scan_progress.emit(scan_id, p),
                    lambda: scan_id != self._scan_id)
                self._scan_done.emit(scan_id, online)
            except RuntimeError:
                pass  # o app fechou durante a busca

        threading.Thread(target=run, name="busca", daemon=True).start()

    @Slot()
    def cancelScan(self):
        if self._scanning:
            self._scan_id += 1
            self._scanning = False
            self.scanChanged.emit()

    def _on_found(self, scan_id, device):
        if scan_id == self._scan_id:
            self._devices.append(device)
            self._devices.sort(key=lambda d: socket.inet_aton(d.ip))
            self.scanChanged.emit()

    def _on_progress(self, scan_id, progress):
        # um aviso a cada 2% basta para a barra andar
        if scan_id == self._scan_id and progress - self._progress >= 0.02:
            self._progress = progress
            self.scanChanged.emit()

    def _on_done(self, scan_id, online):
        if scan_id != self._scan_id:
            return
        self._scanning = False
        if not online:
            self._scan_message = "Este computador está sem rede."
        elif not self._devices:
            self._scan_message = ("Nenhuma câmera respondeu. Confira se ela está ligada e na "
                                  "mesma rede, ou digite o IP.")
        self.scanChanged.emit()

    def _scan_results(self):
        added = {c.host for c in self._store.cameras}
        return [dict(ip=d.ip, label=d.label, profile=d.profile, added=d.ip in added,
                     address=d.ip if d.port == usual_port(d.profile) else f"{d.ip}:{d.port}")
                for d in self._devices]

    # ------------------------------------------------- preferencias e avisos

    def _set_notice(self, text, url=None):
        self._notice, self._notice_url = text, url or QUrl()
        self.noticeChanged.emit()

    def _get_theme(self):
        theme = self._store.prefs.get("theme")
        return theme if theme in THEMES else "system"

    def _set_theme(self, theme):
        if theme in THEMES and theme != self._get_theme():
            self._store.set_pref("theme", theme)
            self.themeChanged.emit()

    @Slot(result="QVariantMap")
    def windowState(self):
        """Ultima posicao da janela, se ela ainda cabe em algum monitor."""
        state = dict(self._store.prefs.get("window") or {})
        return self._on_screen(state) or {"maximized": bool(state.get("maximized"))}

    @staticmethod
    def _on_screen(state):
        """A posicao guardada, se ainda aparece em algum monitor; senao None."""
        try:
            rect = QRect(state["x"], state["y"], state["width"], state["height"])
        except (KeyError, TypeError):
            return None
        for screen in QGuiApplication.screens():
            seen = screen.availableGeometry().intersected(rect)
            if seen.width() >= min(200, rect.width()) and seen.height() >= min(150, rect.height()):
                return dict(state)
        return None

    @Slot(int, int, int, int, bool)
    def saveWindow(self, x, y, width, height, maximized):
        self._store.set_pref("window", dict(x=x, y=y, width=width, height=height,
                                            maximized=maximized))

    cameras = Property("QVariantList", lambda self: list(self._cameras), notify=camerasChanged)
    access = Property(QObject, lambda self: self._access, constant=True)
    updates = Property(QObject, lambda self: self._updates, constant=True)
    current = Property(QObject, lambda self: self._current, notify=currentChanged)
    notice = Property(str, lambda self: self._notice, notify=noticeChanged)
    noticeUrl = Property(QUrl, lambda self: self._notice_url, notify=noticeChanged)
    theme = Property(str, _get_theme, _set_theme, notify=themeChanged)
    historyOpen = Property(bool, lambda self: self._history_open, notify=historyOpenChanged)
    limitGb = Property(int, _get_limit, _set_limit, notify=historyChanged)
    privacy = Property(bool, _get_privacy, notify=privacyChanged)
    offlineAlert = Property(bool, _get_offline_alert, _set_offline_alert, notify=settingsChanged)
    allHistoryOpen = Property(bool, lambda self: self._all_history, notify=allHistoryChanged)
    summaryTime = Property(str, _get_summary_time, notify=settingsChanged)
    floating = Property(QObject, lambda self: self._floating, notify=floatingChanged)
    guard = Property(bool, lambda self: self._guard, notify=guardChanged)
    guardSingle = Property(bool, _get_guard_single, _set_guard_single, notify=settingsChanged)
    exporting = Property(bool, lambda self: self._export is not None, notify=exportingChanged)
    chimes = Property("QVariantList", lambda self: [dict(value=v, text=t) for v, t in chime.NAMES],
                      constant=True)
    limits = Property("QVariantList", lambda self: list(LIMITS), constant=True)
    storageText = Property(str, _storage_text, notify=historyChanged)
    scanning = Property(bool, lambda self: self._scanning, notify=scanChanged)
    scanProgress = Property(float, lambda self: self._progress, notify=scanChanged)
    scanResults = Property("QVariantList", _scan_results, notify=scanChanged)
    scanMessage = Property(str, lambda self: self._scan_message, notify=scanChanged)
    version = Property(str, lambda self: __version__, constant=True)
    licenseUrl = Property(QUrl, lambda self: QUrl.fromLocalFile(ROOT / "LICENSE.txt"),
                          constant=True)
    dataUrl = Property(QUrl, lambda self: QUrl.fromLocalFile(self._store.dir), constant=True)
