"""Uma camera: junta conexao, video, som, movimento e gravacao para o QML."""

import threading
import time

import numpy as np
import shiboken6
from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImage, QTransform
from PySide6.QtMultimedia import QVideoFrame, QVideoSink

from .core import rtsp
from .core.dvrip_live import DvripLiveClient
from .core.hevc import HevcDepacketizer
from .core.onvif_ptz import OnvifPtz
from .media import live, loudness, motion, objects, pilot, place, recorder, scene, tamper
from .media.audio import AudioPlayer, RateDetector, decode_g711
from .media.video import VideoDecoder

NO_IMAGE_SECS = 8
MOVE_REPEAT_SECS = 0.4  # so sem ONVIF; com ele, o proximo sai assim que a camera responde
MOST_TAPS = 3  # toques rapidos guardados enquanto a camera responde
SLACK_STEPS = 5  # ao inverter, os primeiros passos do motor nao mexem a imagem
TURNING_SECS = 2.5  # depois do ultimo comando, a imagem ainda pode andar
PILOT_STEP_SECS = 0.7  # sem ONVIF a resposta e na hora: espera o motor
MOVE_MAX_SECS = 30  # se o "soltar" se perder, a camera para sozinha

# estados que a tela conhece
CONNECTING, LIVE, NO_IMAGE, OFFLINE, ERROR, PRIVATE = (
    "connecting", "live", "noimage", "offline", "error", "private")

_MIRROR_X = {"LEFT": "RIGHT", "RIGHT": "LEFT"}
_MIRROR_Y = {"UP": "DOWN", "DOWN": "UP"}
_MOVES = ("LEFT", "RIGHT", "UP", "DOWN", "ZOOM_IN", "ZOOM_OUT")


def turn_vector(dx, dy, angle):
    """Deslocamento da imagem da camera -> da imagem girada na tela (como scene.turn_box)."""
    for _ in range(angle // 90 % 4):
        dx, dy = -dy, dx
    return dx, dy


def luma_of(frame):
    plane = frame.planes[0]
    return np.frombuffer(plane, np.uint8)[:plane.line_size * frame.height].reshape(
        frame.height, plane.line_size)[:, :frame.width]


class ParameterSets:
    """Guarda VPS/SPS/PPS e recoloca no quadro-chave quando vierem separados."""

    TYPES = {"h264": (7, 8), "hevc": (32, 33, 34)}

    def __init__(self):
        self._saved = {}

    @staticmethod
    def _type(nal, codec):
        return nal[0] & 0x1F if codec == "h264" else (nal[0] >> 1) & 0x3F

    def apply(self, nals, codec, key):
        wanted = self.TYPES[codec]
        present = set()
        for nal in nals:
            kind = self._type(nal, codec) if nal else -1
            if kind in wanted:
                self._saved[codec, kind] = nal
                present.add(kind)
        if not key:
            return nals
        missing = [self._saved[codec, k] for k in wanted
                   if k not in present and (codec, k) in self._saved]
        return missing + list(nals)


class Camera(QObject):
    statusChanged = Signal()
    statsChanged = Signal()
    mutedChanged = Signal()
    hasAudioChanged = Signal()
    rotationChanged = Signal()
    brightenChanged = Signal()
    enhanceChanged = Signal()
    # a camera deu um salto (dx, dy); True = ainda vem mais: a tela o transforma num deslize
    slid = Signal(float, float, bool)
    nameChanged = Signal()
    ownZoomChanged = Signal()
    recordingChanged = Signal()
    recordModeChanged = Signal()
    segment = Signal(object)  # acontecimentos da gravacao automatica
    watchChanged = Signal()
    detected = Signal(str, bool, float, str)  # o que, comecou/acabou, hora, onde
    recognized = Signal(str, bool, float, str)  # quem ou qual regra, novo, hora, detalhe
    passwordRefused = Signal()
    connected = Signal()  # primeira imagem de cada conexao
    message = Signal(str, QUrl)
    pilotChanged = Signal()
    motorChanged = Signal()
    positionsChanged = Signal()
    newLight = Signal(str, str)  # posicao, retrato dela com a luz de agora

    _state = Signal(int, str, str)
    _frame_ready = Signal()
    _recorded = Signal()
    _sound = Signal(int, object, int)
    _seen = Signal(int, str, bool, float, str)
    _sight = Signal(int, str, bool, float, str)
    _piloted = Signal(str, object)
    _motorless = Signal(int)

    def __init__(self, host, port=554, path="", user="admin", password="",
                 profile=rtsp.PROFILE_YOOSEE, name="", use_gpu=True, rotation=0,
                 refused=False, channel=0, no_password=False, parent=None):
        super().__init__(parent)
        self._args = dict(host=host, port=port, path=path or None, user=user,
                          password=password, profile=profile)
        self._xmeye = dict(channel=channel, allow_empty=no_password)
        self._motor = profile != rtsp.PROFILE_RTSP
        self._name = name or host
        self._use_gpu = use_gpu
        self._rotation = rotation
        self._refused = refused
        self._needs_password = refused
        self.invert = (False, False)  # (horizontal, vertical)
        self._own_zoom = False
        self._sinks = []  # telas que mostram esta camera agora
        self._behind = []  # telas que mostram o quadro de antes do salto
        self._brighten = 0
        self._enhance = True
        self._client = None
        self._decoder = None
        self._onvif = None
        self._params = ParameterSets()
        self._recorder = recorder.Recorder(self._name, self._recorded.emit)
        self.live = live.Hub()  # quem assiste pelo navegador
        self._recording_since = None
        self._record_mode = "off"
        self._private = False
        self._eye = self._ear = self._guard = None  # detectores da conexao atual
        self._scene = None   # segue quem o reconhecedor achou
        self._rules = None   # scene.Rules; None = nao reconhece
        self._label = ""     # quem apareceu no movimento de agora
        self._motion_setup = (False, motion.DEFAULT_LEVEL, "")  # ligado, nivel, ignoradas
        self._sound_setup = (False, loudness.DEFAULT_LEVEL)
        self._tamper_on = False
        self._active = set()  # o que esta acontecendo agora: motion, sound, tamper
        self._gen = 0
        self._latest = None
        self._latest_lock = threading.Lock()
        self._turning_until = 0.0
        self._glance = None      # ultimo quadro visto durante o giro (thread do video)
        self._drift = (0.0, 0.0)  # quanto a camera ja andou, somado
        self._drift_shown = (0.0, 0.0)
        self._last_frame = None
        self._status, self._detail = CONNECTING, ""
        self._muted = True
        self._audible = True
        self._has_audio = False
        self._size = ""
        self._fps = 0
        self.shown = 0
        self.reconnections = 0
        self._shown_before = 0
        self._last_shown = 0.0
        self._audio = AudioPlayer(self)
        # a conexao e o decodificador emitem de outras threads
        queued = Qt.ConnectionType.QueuedConnection
        self._state.connect(self._on_state, queued)
        self._frame_ready.connect(self._show_frame, queued)
        self._sound.connect(self._on_sound, queued)
        self._recorded.connect(self._drain_recorder, queued)
        self._seen.connect(self._on_detected, queued)
        self._sight.connect(self._on_sight, queued)
        self._piloted.connect(self._on_piloted, queued)
        self._motorless.connect(self._on_motorless, queued)
        self.rotationChanged.connect(self._apply_rules)
        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self._tick)
        self._positions = []
        self._pilot_state, self._pilot_goal, self._at = "", "", ""
        self._wanted = None  # (evento, lista) de quem espera o proximo quadro
        self._pilot = pilot.Pilot(self._pilot_drive, self._pilot_look, self._pilot_hold,
                                  self._piloted.emit)
        self._moving = self._last_move = None
        self._move_start = self._move_sent = 0.0
        self._last_way = {}      # eixo -> ultima direcao pedida
        self._owed = 0           # passos que um toque ainda pode dar ate a imagem andar
        self._drift_before = None  # nao None = ja soltaram o botao
        self._move_timer = QTimer(self, interval=20)
        self._move_timer.timeout.connect(self._repeat_move)

    # ------------------------------------------------------------- controle

    @Slot(QVideoSink)
    def setSink(self, sink):
        """Mais uma tela mostrando esta camera; as que fecharam saem sozinhas."""
        if sink is None:
            return
        self._sinks = [s for s in self._sinks if shiboken6.isValid(s) and s is not sink] + [sink]
        if self._last_frame is not None:
            sink.setVideoFrame(self._last_frame)  # troca de tela sem piscar preto

    @Slot(QVideoSink)
    def setBehind(self, sink):
        if sink is not None:
            self._behind = [s for s in self._behind if shiboken6.isValid(s) and s is not sink] + [sink]

    def _paint(self, frame):
        for sink in self._sinks:
            if shiboken6.isValid(sink):
                sink.setVideoFrame(frame)

    @Slot()
    def begin(self):
        """Ao abrir o app. Senha ja recusada so e reenviada se a pessoa pedir."""
        if self._private:
            return
        if self._refused:
            self._set_status(ERROR, "A câmera recusou a senha salva. Não tentei de novo "
                                    "para não bloquear a câmera.")
        else:
            self.start()

    @Slot()
    def start(self):
        self.stop()
        if self._private:
            return
        self._gen += 1
        gen = self._gen
        self._params = params = ParameterSets()
        clock = RateDetector()

        def report(kind):
            def seen(began, _, cells=""):
                if kind != "tamper":
                    self._recorder.motion(began, kind)  # direto: a tela pode estar ocupada
                self._seen.emit(gen, kind, began, time.time(), cells)
            return seen

        self._eye = eye = motion.MotionDetector(report("motion"), *self._motion_setup[1:])
        self._ear = ear = loudness.LoudnessDetector(report("sound"), self._sound_setup[1])
        self._guard = guard = tamper.TamperDetector(report("tamper"))

        def sight(kind, new, when, detail):
            if new and kind in objects.GROUPS:
                eye.begin(time.monotonic())  # pouca coisa mexeu, mas havia alguem
            self._sight.emit(gen, kind, new, when, detail)

        self._scene = seen = scene.SceneWatcher(objects.shared(), sight, self._rules, self._rotation)
        seen.on_spot = lambda kind, box, when: self._pilot.notice(kind, self._unturned(box), when)

        def on_picture(frame):
            now = time.monotonic()
            watchers = [w for w, on in ((eye, self._motion_setup[0]), (guard, self._tamper_on))
                        if on and w.wants(now)]
            if self.canAim and self._pilot.wants(now):
                watchers.append(self._pilot)
            wanted, self._wanted = self._wanted, None
            if wanted is not None:
                wanted[1].append(frame)
                wanted[0].set()
            if watchers:
                image = luma_of(frame)
                for watcher in watchers:
                    if watcher is self._pilot:
                        watcher.see(image, now)
                    else:
                        watcher.feed(image, now)
                if eye in watchers and self._rules is not None:
                    seen.offer(frame, now, eye.mask)

        decoder = VideoDecoder(lambda f: self._on_decoded(gen, f), self._use_gpu, on_picture,
                               self._follow_turn)

        def on_au(nals, pts):
            codec = client.codec
            key = client.is_keyframe(nals)
            nals = params.apply(nals, codec, key)
            data = HevcDepacketizer.annexb(nals)
            self._recorder.video(data, pts, codec, key)
            self.live.video(data, pts, codec, key)
            decoder.put(data, pts, key)

        def on_audio(pt, ts, payload, rate=None):
            now = time.monotonic()
            rate = rate or clock.observe(now, ts)
            if rate is None:
                return
            samples = decode_g711(pt, payload)
            if samples is not None:
                self._recorder.audio(samples, rate)
                self.live.audio(samples, rate)
                if self._sound_setup[0]:
                    ear.feed(samples, rate, now)
                self._sound.emit(gen, samples, rate)

        def on_state(kind, msg):
            if kind == rtsp.RECONNECTING:
                self._recorder.gap()
                self.live.end()
                seen.reset()
                eye.finish(time.monotonic())
                ear.finish(time.monotonic())
            self._state.emit(gen, kind, msg)

        calls = dict(on_access_unit=on_au, on_audio=on_audio, on_codec=decoder.set_codec,
                     on_state=on_state)
        a = self._args
        if a["profile"] == rtsp.PROFILE_DVRIP:
            client = DvripLiveClient(a["host"], a["port"], a["user"], a["password"],
                                     on_no_motor=lambda: self._motorless.emit(gen),
                                     **self._xmeye, **calls)
        else:
            client = rtsp.RtspClient(**calls, **a)
        self._client, self._decoder = client, decoder
        if self.canAim:
            self._onvif = OnvifPtz(self._args["host"], self._args["user"], self._args["password"])
            self._onvif.probe()
        self._last_shown = time.monotonic()
        self._needs_password = False
        self._set_status(CONNECTING, "Conectando…")
        self._timer.start()
        client.start()

    @Slot()
    def stop(self):
        self.stopMove()
        self._pilot.cancel()
        self._gen += 1
        self._timer.stop()
        if self._client is not None:
            self._client.stop()
            self._client.join(3)
            self._client = None
        if self._onvif is not None:
            self._onvif.shutdown()
            self._onvif = None
        if self._decoder is not None:
            self._decoder.stop()
            self._decoder = None
        if self._scene is not None:
            self._scene.reset()
            self._scene = None
        cells = self._eye.cells() if self._eye is not None else ""
        self._eye = self._ear = self._guard = None
        for kind in list(self._active):
            self._on_detected(self._gen, kind, False, time.time(), cells if kind == "motion" else "")
        with self._latest_lock:
            self._latest = None
        self._audio.stop()
        self._recorder.end()
        self.live.end()

    def setPrivate(self, private, detail=""):
        """Modo privacidade: sem conexao, sem imagem na tela, sem gravar."""
        if private:
            self._private = True
            self.stop()
            self._last_frame = None
            self._paint(QVideoFrame())
            self._set_status(PRIVATE, detail)
        elif self._private:
            self._private = False
            self.begin()

    def close(self):
        """De vez: espera os arquivos fecharem direito."""
        self.stop()
        self._pilot.close()
        self._recorder.close()
        self._drain_recorder()

    # ------------------------------------------------------------- movimento

    @Slot(str)
    def move(self, command):
        """Botao apertado: move ja, e repete ate stopMove()."""
        if command not in _MOVES or not self.canMove:
            return
        if self.invert[0]:
            command = _MIRROR_X.get(command, command)
        if self.invert[1]:
            command = _MIRROR_Y.get(command, command)
        if not command.startswith("ZOOM"):
            self._pilot.moved(time.monotonic())
        if self._onvif is not None and command != self._last_move:
            self._onvif.clear()
        axis = "x" if command in _MIRROR_X else "y"
        # sentido anterior desconhecido (acabou de abrir) tambem pode ter folga
        turned = not command.startswith("ZOOM") and self._last_way.get(axis) != command
        self._last_way[axis] = command
        self._owed = SLACK_STEPS if turned else 0
        self._drift_before = None
        self._press_drift = self._drift
        self._moving = self._last_move = command
        self._move_start = self._move_sent = time.monotonic()
        self._send_move(command)
        self._move_timer.start()

    @Slot()
    def stopMove(self):
        self._move_timer.stop()
        self._drift_before = None
        if self._moving is not None:
            zoom = self._moving.startswith("ZOOM")
            self._moving = None
            self._send_move("ZOOM_STOP" if zoom else "STOP")

    @Slot()
    def releaseMove(self):
        """Soltaram o botao. Um toque que caiu na folga do motor ganha mais uns passos."""
        onvif = self._onvif
        if (self._moving is None or self._owed <= 0 or onvif is None or not onvif.available
                or onvif.stops or self._drift != self._press_drift):
            self.stopMove()
        else:
            self._drift_before = self._press_drift

    def _repeat_move(self):
        now = time.monotonic()
        released = self._drift_before is not None and (
            self._owed <= 1 or self._drift != self._drift_before)
        if self._moving is None or released or now - self._move_start > MOVE_MAX_SECS:
            self.stopMove()
        elif not self._onvif.busy if self._onvif and self._onvif.available else \
                now - self._move_sent >= MOVE_REPEAT_SECS:
            # a camera leva ate 0,7 s por comando: enfileirar faria ela seguir
            # andando depois de soltar
            self._move_sent = now
            self._owed -= 1
            self._send_move(self._moving)

    def _send_move(self, command):
        client, onvif = self._client, self._onvif
        if client is None:
            return
        self._ignore_turning()
        if onvif is None or not onvif.available:
            client.send_ptz(command)
            return

        def fallback():
            onvif.available = False
            client.send_ptz(command)

        if command not in _MOVES or onvif.busy < MOST_TAPS:
            onvif.send(command, on_fail=fallback)

    def _on_motorless(self, gen):
        if gen == self._gen and self._motor:
            self._motor = False
            self._move_timer.stop()
            self._moving = None
            self.motorChanged.emit()
            self.message.emit(f"{self._name} não tem motor: ela não se move", QUrl())

    def _ignore_turning(self):
        """A imagem toda anda: nao e nada na sala."""
        self._turning_until = time.monotonic() + TURNING_SECS
        for watcher in (self._eye, self._guard):
            if watcher is not None:
                watcher.pause(time.monotonic())
        if self._scene is not None:
            self._scene.reset()

    # -------------------------------------------- posicoes e seguir (o piloto)

    def _unturned(self, box):
        """Da imagem em pe para a da camera, que e onde o motor anda."""
        return scene.turn_box(box, (360 - self._rotation) % 360)

    def _pilot_drive(self, command):
        """Thread do piloto: um passo, e so volta quando a camera respondeu."""
        client, onvif = self._client, self._onvif
        if client is None or client.state != rtsp.LIVE:
            return False
        self._ignore_turning()
        if onvif is not None and onvif.available and onvif.step(command):
            return True
        client.send_ptz(command)
        time.sleep(PILOT_STEP_SECS)
        return True

    def _pilot_look(self):
        """Thread do piloto: quem aparece agora, na imagem inteira. None = nao deu."""
        got = self._wanted = (threading.Event(), [])
        if not got[0].wait(2):
            return None
        done, found, turned = threading.Event(), [], self._rotation

        def answer(result):
            found.append(result)
            done.set()

        frame = got[1][0]
        if not objects.shared().ask(self._pilot, lambda: scene.cut(frame, (0.0, 0.0, 1.0, 1.0), turned),
                                    answer) or not done.wait(4) or found[0] is None:
            return None
        return [(kind, self._unturned(box)) for kind, _, box in found[0]]

    def _pilot_hold(self, kind):
        """Girar atras de alguem nao acaba o evento nem a gravacao dele."""
        eye, watcher, now = self._eye, self._scene, time.monotonic()
        if eye is not None and eye.active:
            eye.begin(now)
        if watcher is not None:
            watcher.expect(kind, now)

    def _on_piloted(self, what, value):
        if what == "state":
            self._pilot_state, self._pilot_goal = value
            self.pilotChanged.emit()
        elif what == "at":
            self._at = value
            self.pilotChanged.emit()
        elif what == "light":
            self.newLight.emit(value[0], value[1].pack())
        elif self._client is not None:  # desligar a camera no meio nao e falha dela
            self.message.emit(value, QUrl())

    def setMapFile(self, file):
        self._pilot.file = file

    def setFollow(self, kinds):
        self._pilot.follow = tuple(kinds)

    def setPositions(self, positions):
        """[{id, name, pictures, photo}] ja conferidos por store.clean_positions."""
        self._positions = positions
        if self._at and self._at not in [p["id"] for p in positions]:
            self._pilot.arrived("", [])
        self.positionsChanged.emit()

    def portrait(self):
        """Retrato do lugar para onde aponta agora, ou None sem imagem."""
        image = self.picture(place.W * 4, rotated=False).convertToFormat(
            QImage.Format.Format_Grayscale8)
        if image.isNull():
            return None
        data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1)
        return place.Picture.of(data[:, :image.width()])

    def arrivedAt(self, position):
        self._pilot.arrived(position["id"], map(place.Picture.unpack, position["pictures"]))

    @Slot(str)
    def goTo(self, position_id):
        position = next((p for p in self._positions if p["id"] == position_id), None)
        if position is None or not self.canAim:
            return
        if self._status != LIVE:
            self.message.emit("Espere a imagem aparecer para girar a câmera", QUrl())
            return
        self.stopMove()
        self._pilot.go(position_id, position["name"],
                       map(place.Picture.unpack, position["pictures"]))

    @Slot(float, float)
    def aim(self, dx, dy):
        """Arrastaram a imagem: vira a camera ate ela mostrar o que esta (dx, dy) ao lado."""
        if not self.canAim or self._status != LIVE:
            return
        self.stopMove()
        if self._onvif is not None:
            self._onvif.clear()
        dx, dy = turn_vector(max(-0.6, min(0.6, dx)), max(-0.6, min(0.6, dy)),
                             (360 - self._rotation) % 360)
        self._pilot.aim(dx, dy)

    @Slot()
    def stopPilot(self):
        self._pilot.moved(time.monotonic())

    # ------------------------------------------------------- foto e gravacao

    @Slot()
    def takePhoto(self):
        if self._last_frame is None:
            self.message.emit("Ainda não há imagem para fotografar", QUrl())
            return
        try:
            image = self._last_frame.toImage()
            if self._rotation:
                image = image.transformed(QTransform().rotate(self._rotation))
            path = recorder.new_file("foto", self._name, "jpg")
            if image.isNull() or not image.save(str(path), "JPG", 95):
                raise OSError("o arquivo não foi gravado")
        except OSError as e:
            self.message.emit(f"Não consegui salvar a foto: {e.strerror or e}", QUrl())
            return
        self.message.emit("Foto salva em Imagens", QUrl.fromLocalFile(path.parent))

    @Slot()
    def toggleRecording(self):
        if self._recording_since is not None:
            self._recorder.stop_manual()  # a resposta chega em _drain_recorder
            return
        if self._status != LIVE:
            self.message.emit("Espere a imagem aparecer para gravar", QUrl())
            return
        try:
            path = recorder.new_file("video", self._name, "mp4")
        except OSError as e:
            self.message.emit(f"Não consegui gravar: {recorder.explain(e)}", QUrl())
            return
        self._recorder.start_manual(path)
        self._recording_since = time.monotonic()
        self.recordingChanged.emit()

    def setRecordMode(self, mode):
        if mode != self._record_mode:
            self._record_mode = mode
            self._recorder.set_mode(mode)
            self.recordModeChanged.emit()

    def _drain_recorder(self):
        while self._recorder.events:
            event = self._recorder.events.popleft()
            if event[0] != "manual_end":
                self.segment.emit(event)
                continue
            _, path, reason = event
            text = "Gravação salva em Vídeos" if path else "Nada foi gravado"
            if reason:
                text = f"Gravação interrompida: {reason}"
            self._recording_since = None
            self.message.emit(text, QUrl.fromLocalFile(path.parent) if path else QUrl())
            self.recordingChanged.emit()

    # -------------------------------------------------------------- deteccao

    def setMotion(self, enabled, level, ignored):
        self._motion_setup = (enabled, level, ignored)
        if self._eye is not None:
            self._eye.configure(level, ignored)
        self._watch_changed("motion", self._eye)

    def setSound(self, enabled, level):
        self._sound_setup = (enabled, level)
        if self._ear is not None:
            self._ear.configure(level)
        self._watch_changed("sound", self._ear)

    def setTamper(self, enabled):
        if enabled != self._tamper_on:
            self._tamper_on = enabled
            if self._guard is not None:
                self._guard.pause(time.monotonic(), 0)  # aprende a cena de agora
            self._watch_changed("tamper", self._guard)

    def setRules(self, rules):
        """scene.Rules para reconhecer quem se mexe; None desliga."""
        self._rules = rules
        self._apply_rules()

    def _apply_rules(self):
        if self._scene is not None:
            if self._rules is None:
                self._scene.reset()
            else:
                self._scene.configure(self._rules, self._rotation)

    def _on_sight(self, gen, kind, new, when, detail):
        # a visita do pet que acabou precisa ser fechada mesmo depois de desligar
        if kind != "pet_end" and (gen != self._gen or self._rules is None):
            return
        if kind in objects.GROUPS and "motion" in self._active and kind != self._label:
            if self._label != "person":
                self._label = kind
                self.watchChanged.emit()
        self.recognized.emit(kind, new, when, detail)

    def _watches(self, kind):
        return dict(motion=self._motion_setup[0], sound=self._sound_setup[0],
                    tamper=self._tamper_on)[kind]

    def _watch_changed(self, kind, detector):
        if not self._watches(kind):
            cells = ""
            if detector is not None:
                cells = detector.cells() if kind == "motion" else ""
                detector.finish(time.monotonic())
            self._on_detected(self._gen, kind, False, time.time(), cells)
        self.watchChanged.emit()

    def _on_detected(self, gen, kind, active, when, cells=""):
        if gen != self._gen or active == (kind in self._active):
            return
        if active and not self._watches(kind):
            return  # desligaram enquanto o aviso vinha da outra thread
        (self._active.add if active else self._active.discard)(kind)
        if kind == "motion":
            self._label = ""
        self.detected.emit(kind, active, when, cells)
        self.watchChanged.emit()

    def _happening(self):
        if "motion" in self._active and self._label:
            return self._label
        return next((k for k in ("tamper", "sound", "motion") if k in self._active), "")

    def picture(self, width, rotated=True):
        """Imagem atual reduzida (0 = inteira); vazia se ainda nao chegou nenhuma."""
        if self._last_frame is None:
            return QImage()
        image = self._last_frame.toImage()
        if width:
            image = image.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
        if rotated and self._rotation:
            image = image.transformed(QTransform().rotate(self._rotation))
        return image

    # ---------------------------------------------------- eventos das threads

    def _follow_turn(self, frame):
        """Thread do video, enquanto gira: quanto a camera andou desde o quadro anterior."""
        if time.monotonic() > self._turning_until:
            self._glance = None
            return
        before, self._glance = self._glance, place.Glance(luma_of(frame))
        moved = place.slip(before, self._glance) if before is not None else None
        if moved is not None:
            self._drift = (self._drift[0] + moved[0], self._drift[1] + moved[1])

    def _on_decoded(self, gen, frame):
        """Thread do video: guarda so o quadro mais novo."""
        with self._latest_lock:
            if gen != self._gen:
                return
            waiting = self._latest is not None
            self._latest = (frame, self._drift)
        if not waiting:
            self._frame_ready.emit()

    def _show_frame(self):
        with self._latest_lock:
            latest, self._latest = self._latest, None
        if latest is None:
            return
        frame, drift = latest
        if drift != self._drift_shown:
            dx, dy = drift[0] - self._drift_shown[0], drift[1] - self._drift_shown[1]
            self._drift_shown = drift
            self._behind = [s for s in self._behind if shiboken6.isValid(s)]
            for sink in self._behind:
                sink.setVideoFrame(self._last_frame or QVideoFrame())
            self.slid.emit(*turn_vector(dx, dy, self._rotation),
                           self._moving is not None or self._pilot_state != "")
        self._last_frame = frame
        self._paint(frame)
        self.shown += 1
        self._last_shown = time.monotonic()
        size = f"{frame.width()}×{frame.height()}"
        if size != self._size:
            self._size = size
            self.statsChanged.emit()
        # "ao vivo" so quando ha imagem, nao quando a rede conecta
        if self._status != LIVE:
            self._refused = False
            self._set_status(LIVE, "")
            self.connected.emit()

    def _on_sound(self, gen, samples, rate):
        if gen != self._gen:
            return
        if not self._has_audio:
            self._has_audio = True
            self.hasAudioChanged.emit()
        if self._audible and not self._muted:
            self._audio.play(samples, rate)

    def _on_state(self, gen, kind, msg):
        if gen != self._gen:
            return
        if kind == rtsp.RECONNECTING:
            self.reconnections += 1
            self._set_status(OFFLINE, msg)
        elif kind in rtsp.STOP_KINDS:
            self._needs_password = kind in (rtsp.AUTH_FAILED, rtsp.NEED_PASSWORD)
            self._set_status(ERROR, msg)
            if kind == rtsp.AUTH_FAILED:
                self._refused = True
                self.passwordRefused.emit()
        elif kind == rtsp.CONNECTING and self._status not in (LIVE, OFFLINE):
            self._set_status(CONNECTING, msg)

    def _tick(self):
        self._fps, self._shown_before = self.shown - self._shown_before, self.shown
        self.statsChanged.emit()
        if self._recording_since is not None:
            self.recordingChanged.emit()  # anda o relogio
        connected = self._client is not None and self._client.state == rtsp.LIVE
        if connected and time.monotonic() - self._last_shown > NO_IMAGE_SECS:
            self._set_status(NO_IMAGE, "A câmera está conectada, mas a imagem não chegou.")

    def _set_status(self, status, detail):
        if (status, detail) != (self._status, self._detail):
            self._status, self._detail = status, detail
            self.statusChanged.emit()

    def report(self):
        d = self._decoder
        return dict(status=self._status, shown=self.shown, fps=self._fps,
                    gpu=bool(d and d.on_gpu), dropped=d.dropped if d else 0,
                    errors=d.errors if d else 0, reconnections=self.reconnections,
                    audio=self._has_audio, underruns=self._audio.underruns,
                    audio_dropped_ms=self._audio.dropped_ms)

    # --------------------------------------------------------- propriedades

    def setAudible(self, audible):
        self._audible = audible
        if not audible:
            self._audio.stop()

    def setName(self, name):
        if name != self._name:
            self._name = self._recorder.name = name
            self.nameChanged.emit()

    def setOwnZoom(self, own_zoom):
        if own_zoom != self._own_zoom:
            self._own_zoom = own_zoom
            self.ownZoomChanged.emit()

    def _set_muted(self, muted):
        if muted != self._muted:
            self._muted = muted
            if muted:
                self._audio.stop()
            self.mutedChanged.emit()

    def _set_rotation(self, rotation):
        if rotation != self._rotation:
            self._rotation = rotation
            self.rotationChanged.emit()

    def _set_brighten(self, level):
        level = max(0, min(3, level))
        if level != self._brighten:
            self._brighten = level
            self.brightenChanged.emit()

    def _set_enhance(self, on):
        if on != self._enhance:
            self._enhance = on
            self.enhanceChanged.emit()

    def _get_stats(self):
        if not self._size:
            return ""
        where = "placa de vídeo" if self._decoder and self._decoder.on_gpu else "processador"
        return f"{self._size} · {self._fps} quadros/s · {where}"

    name = Property(str, lambda self: self._name, notify=nameChanged)
    status = Property(str, lambda self: self._status, notify=statusChanged)
    detail = Property(str, lambda self: self._detail, notify=statusChanged)
    needsPassword = Property(bool, lambda self: self._needs_password, notify=statusChanged)
    stats = Property(str, _get_stats, notify=statsChanged)
    hasAudio = Property(bool, lambda self: self._has_audio, notify=hasAudioChanged)
    muted = Property(bool, lambda self: self._muted, _set_muted, notify=mutedChanged)
    rotation = Property(int, lambda self: self._rotation, _set_rotation, notify=rotationChanged)
    brighten = Property(int, lambda self: self._brighten, _set_brighten, notify=brightenChanged)
    enhance = Property(bool, lambda self: self._enhance, _set_enhance, notify=enhanceChanged)
    canMove = Property(bool, lambda self: self._motor, notify=motorChanged)
    # posicoes guardadas e seguir: so onde cada passo do motor foi medido
    canAim = Property(bool, lambda self: self._args["profile"] == rtsp.PROFILE_YOOSEE,
                      constant=True)
    positions = Property("QVariantList", lambda self: [
        dict(id=p["id"], name=p["name"], photo=p["photo"]) for p in self._positions],
        notify=positionsChanged)
    pilotState = Property(str, lambda self: self._pilot_state, notify=pilotChanged)
    pilotGoal = Property(str, lambda self: self._pilot_goal, notify=pilotChanged)
    position = Property(str, lambda self: self._at, notify=pilotChanged)  # onde esta parada
    ownZoom = Property(bool, lambda self: self._own_zoom, notify=ownZoomChanged)
    recordMode = Property(str, lambda self: self._record_mode, notify=recordModeChanged)
    watching = Property(bool, lambda self: any(map(self._watches, ("motion", "sound", "tamper"))),
                        notify=watchChanged)
    soundOn = Property(bool, lambda self: self._sound_setup[0], notify=watchChanged)
    happening = Property(str, lambda self: self._happening(), notify=watchChanged)
    recording = Property(bool, lambda self: self._recording_since is not None,
                         notify=recordingChanged)
    recordingSeconds = Property(int, lambda self: int(time.monotonic() - self._recording_since)
                                if self._recording_since is not None else 0,
                                notify=recordingChanged)
