"""Video, som e movimento das cameras XMEye/iCSee pela porta 34567.

A camera.py usa esta classe no lugar do RtspClient: start/stop/join, state,
codec, is_keyframe, send_ptz e os avisos on_access_unit(nals, pts_us),
on_audio(tipo, ts, dados, taxa), on_state(kind, msg) e on_codec(codec).

Baseado no dvrip_live.py, no dvrip_ptz.py e no dvrip_records.py do YooFree.
Fluxo do protocolo: login, claim (1413) e start (1410) do OPMonitor na mesma
conexao, por onde chega a midia (1412). Se a camera nao aceitar assim, uma
segunda conexao leva a midia e a primeira fica com os comandos.

Conta: um login por tentativa. So reconecta sozinho por erro de rede com a
senha ja aceita, ou quando o login nem chegou a ser enviado. Nenhuma mensagem
leva senha ou dado cru da camera.

Corpos do OPMonitor e do OPPTZControl portados de OpenIPC/python-dvr, licenca
MIT, Copyright (c) 2017 Eliot Kent Woodrich (texto completo em dvrip.py).
"""

import logging
import queue
import socket
import struct
import threading
import time

from .dvrip import (
    ALREADY_LOGGED_IN,
    AUTH_UNKNOWN,
    DEFAULT_PORT,
    DVRIP_AUTH_KINDS,
    HEAD_FLAG,
    HEADER,
    LOGIN_BUSY,
    MAX_JSON,
    MESSAGES,
    MSG_KEEPALIVE,
    MSG_MONITOR,
    MSG_MONITOR_CLAIM,
    MSG_MONITOR_DATA,
    MSG_PTZ,
    OFFLINE,
    REPLY_TIMEOUT,
    RET_BUSY,
    RET_OK,
    DvripError,
    DvripSession,
    close_socket,
    decode_json,
    net_reason,
    pack_packet,
    read_packet,
    reply_ret,
    ret_text,
)
from .h264 import H264Depacketizer
from .hevc import HevcDepacketizer
from .rtsp import AUTH_FAILED, CONNECTING, FATAL, LIVE, NEED_PASSWORD, RECONNECTING

MODE_MAIN = "main"  # a midia vem na conexao do login
MODE_DATA = "data"  # a midia vem numa segunda conexao
MAX_PACKET = 4 * 1024 * 1024
MAX_FRAME = 8 * 1024 * 1024

_CODECS = {2: "h264", 3: "hevc"}
_SOUNDS = {0x0E: 8, 0x0A: 0}  # G.711 A e U, com os numeros que o RTP usa
_RATES = (4000, 8000, 11025, 16000, 20050, 22050, 32000, 44100, 48000)

_MOVES = {
    "UP": "DirectionUp", "DOWN": "DirectionDown",
    "LEFT": "DirectionLeft", "RIGHT": "DirectionRight",
    "ZOOM_IN": "ZoomTile", "ZOOM_OUT": "ZoomWide",  # grafia do firmware
}
_SPEED = 5  # de 1 a 8
_GO, _HALT = 65535, -1
_NO_MOTOR = (118, 502, 605)


class FrameParser:
    """Remonta video e som do fluxo continuo (um quadro cruza pacotes).

    Cada parte comeca com 00 00 01 e um tipo: FC quadro-chave, FD quadro comum,
    FA som, F9 informacao, FE foto.
    """

    _HEADS = {0xFC: 16, 0xFE: 16, 0xFD: 8, 0xFA: 8, 0xF9: 8}

    def __init__(self):
        self._buf = bytearray()
        self.codec = None
        self.fps = 25
        self.unsupported = False

    def feed(self, data):
        """[("video", nals, key)] e [("audio", tipo, taxa, dados)], na ordem."""
        self._buf += data
        out = []
        while (part := self._next()) is not None:
            if part:
                out.append(part)
        if len(self._buf) > MAX_FRAME + 64:
            del self._buf[:-3]
        return out

    def _next(self):
        """Proxima parte; () se nao interessa; None se ainda nao chegou inteira."""
        buf, start = self._buf, 0
        while True:
            i = buf.find(b"\x00\x00\x01", start)
            if i < 0:
                del buf[:-3]  # pode ser um comeco cortado
                return None
            if i + 3 >= len(buf):
                del buf[:i]
                return None
            if buf[i + 3] in self._HEADS:
                break
            start = i + 1
        del buf[:i]
        kind = buf[3]
        head = self._HEADS[kind]
        if len(buf) < head:
            return None
        if head == 16:
            size = struct.unpack_from("<I", buf, 12)[0]
        elif kind == 0xFD:
            size = struct.unpack_from("<I", buf, 4)[0]
        else:
            size = struct.unpack_from("<H", buf, 6)[0]
        if size > MAX_FRAME:
            del buf[:1]  # nao era um comeco de verdade
            return ()
        if len(buf) < head + size:
            return None
        info, data = bytes(buf[:head]), bytes(buf[head:head + size])
        del buf[:head + size]
        if kind == 0xFA:
            sound, rate = _SOUNDS.get(info[4]), info[5] - 1
            known = sound is not None and 0 <= rate < len(_RATES) and data
            return ("audio", sound, _RATES[rate], data) if known else ()
        if kind == 0xFC:
            codec = _CODECS.get(info[4] & 0x0F)
            if codec is None:
                self.unsupported = True
                return ()
            self.codec, self.fps = codec, (info[5] & 0x1F) or 25
        elif kind != 0xFD or self.codec is None:
            return ()  # sem um quadro-chave antes, nao ha o que mostrar
        nals = H264Depacketizer._split_nals(data)
        return ("video", nals, kind == 0xFC) if nals else ()


class _Fatal(Exception):
    def __init__(self, kind, msg):
        super().__init__(msg)
        self.kind = kind


class _Retry(Exception):
    pass


class _Refused(Exception):
    """A camera recusou o video deste jeito."""


def _refused(ret):
    if ret in RET_BUSY:
        return _Refused(MESSAGES[ALREADY_LOGGED_IN])  # nao e a senha
    return _Refused(f"A câmera recusou o vídeo ao vivo ({ret_text(ret)})")


class _Reader:
    """Pacotes de uma conexao com espera curta, sem perder o alinhamento."""

    def __init__(self, sock):
        self.sock = sock
        self.buf = bytearray()
        self._held = None

    def next(self):
        packet = self.peek()
        self._held = None
        return packet

    def peek(self):
        """(msgid, dados), ou None se nada chegou a tempo."""
        while self._held is None:
            if len(self.buf) >= HEADER.size:
                fields = HEADER.unpack_from(self.buf)
                head, msgid, length = fields[0], fields[-2], fields[-1]
                if head != HEAD_FLAG or length > MAX_PACKET:
                    raise ConnectionError("fluxo invalido")
                total = HEADER.size + length
                if len(self.buf) >= total:
                    self._held = msgid, bytes(self.buf[HEADER.size:total])
                    del self.buf[:total]
                    break
            try:
                chunk = self.sock.recv(262144)
            except socket.timeout:
                return None
            if not chunk:
                raise ConnectionError("a camera fechou o video")
            self.buf += chunk
        return self._held


class DvripLiveClient:
    STALL_SECS = 10     # sem quadro por esse tempo = video parado
    MAX_BACKOFF = 30
    STOP_TIMEOUT = 1.5
    CLAIM_TIMEOUT = REPLY_TIMEOUT
    START_WAIT = 2.0    # espera pela resposta do start na conexao do login
    LIVE_RESET = 30     # ao vivo por esse tempo zera a espera entre tentativas
    POLL_SECS = 0.2

    def __init__(self, host, port=DEFAULT_PORT, user="admin", password="", allow_empty=False,
                 channel=0, on_access_unit=None, on_audio=None, on_state=None, on_codec=None,
                 on_no_motor=None):
        self.host = str(host)
        self.port = int(port or DEFAULT_PORT)
        self.user = user or "admin"
        self.channel = int(channel)
        nothing = lambda *args: None  # noqa: E731
        self.on_access_unit = on_access_unit or nothing
        self.on_audio = on_audio or nothing
        self.on_state = on_state or nothing
        self.on_codec = on_codec or nothing
        self.on_no_motor = on_no_motor or nothing
        self.codec = None
        self.state = None
        self._password = password or ""
        self._allow_empty = bool(allow_empty)
        self._running = False
        self._wake = threading.Event()
        self._thread = None
        self._sock = None        # por onde vem a midia
        self._reader = None
        self._session = None
        self._opened = None      # modo com o start aceito (para o stop)
        self._mode = MODE_MAIN
        self._mode_ok = False    # o modo atual ja entregou video
        self._proven = False     # a camera ja aceitou esta senha aqui
        self._after_busy = False
        self._live = False
        self._live_since = 0.0
        self._t0 = None
        self._last_pts = -1
        self._orders = queue.SimpleQueue()
        self._moving = None      # comando que a camera esta cumprindo
        self._motor = True
        self._move_lock = threading.Lock()

    # ------------------------------------------------------------ publico

    def start(self):
        if self._running:
            return
        self._running = True
        name = f"dvrip-{self.host}"
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()
        threading.Thread(target=self._obey, name=name + "-motor", daemon=True).start()

    def stop(self):
        """Pede a parada sem esperar. Nao corta a conexao no meio do login:
        a camera poderia contar como senha errada."""
        self._running = False
        self._orders.put(None)
        self._wake.set()
        sock = self._sock
        if sock is not None and self._opened == MODE_DATA:
            close_socket(sock)  # acorda a leitura; a outra conexao se despede

    def join(self, timeout=None):
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def alive(self):
        return self._thread is not None and self._thread.is_alive()

    def is_keyframe(self, nals):
        kind = H264Depacketizer if self.codec == "h264" else HevcDepacketizer
        return kind.is_keyframe(nals)

    def send_ptz(self, command):
        """LEFT, UP, ZOOM_IN… ate STOP ou ZOOM_STOP. Volta na hora."""
        self._orders.put(command)

    # ----------------------------------------------------------- movimento

    def _obey(self):
        while (command := self._orders.get()) is not None:
            with self._move_lock:
                try:
                    self._move(_MOVES.get(command))
                except DvripError:
                    self._moving = None  # a conexao caiu; quem le o video cuida disso

    def _move(self, name):
        """Comeca `name` (None = parar). Com _move_lock."""
        if name == self._moving or not self._motor:
            return
        session = self._session
        if session is None or self._opened is None:
            self._moving = None
            return
        if self._moving is not None:
            before, self._moving = self._moving, None
            self._send_move(session, before, _HALT)
        if name is not None:
            self._moving = name  # antes de enviar: na duvida, manda parar no fim
            self._send_move(session, name, _GO)

    def _send_move(self, session, name, preset):
        body = {"Name": "OPPTZControl", "OPPTZControl": {"Command": name, "Parameter": {
            "AUX": {"Number": 0, "Status": "On"}, "Channel": self.channel, "MenuOpts": "Enter",
            "POINT": {"bottom": 0, "left": 0, "right": 0, "top": 0}, "Pattern": "SetBegin",
            "Preset": preset, "Step": _SPEED, "Tour": 0}}}
        if self._opened == MODE_MAIN:
            session.send_nowait(MSG_PTZ, body)  # a resposta vem no meio do video
        else:
            self._moved(reply_ret(session.request(MSG_PTZ, body)))

    def _moved(self, ret):
        if ret in _NO_MOTOR and self._motor:
            self._motor = False
            self.on_no_motor()
        elif ret not in RET_OK:
            logging.warning("movimento recusado: %s", ret_text(ret))

    # ------------------------------------------------------------ conexao

    def _emit(self, kind, msg):
        if self._running:
            self.state = kind
            self.on_state(kind, msg)

    def _run(self):
        attempt = 0
        while self._running:
            self._live = False
            try:
                self._attempt()
                break  # so volta sem erro quando pediram para parar
            except _Fatal as e:
                self._emit(e.kind, str(e))
                break
            except (_Retry, DvripError) as e:
                reason = str(e)
            except OSError as e:
                reason = net_reason(e)
            except Exception as e:  # noqa: BLE001
                # sem saber o que a camera recebeu, nao repete o login
                logging.exception("dvrip")
                self._emit(FATAL, f"Erro inesperado: {type(e).__name__}")
                break
            finally:
                self._teardown()
            if not self._running:
                break
            if self._live and time.monotonic() - self._live_since > self.LIVE_RESET:
                attempt = 0
            attempt += 1
            delay = min(2 ** attempt, self.MAX_BACKOFF)
            self._emit(RECONNECTING, f"{reason}. Nova tentativa em {delay} s")
            self._wake.wait(delay)
        self._running = False
        self._orders.put(None)

    def _attempt(self):
        self._emit(CONNECTING, "Conectando…")
        session = DvripSession(self.host, self._password, user=self.user, port=self.port,
                               allow_empty=self._allow_empty)
        after_busy, self._after_busy = self._after_busy, False
        if after_busy and not self._proven and session.last_login_uncertain():
            raise _Fatal(FATAL, MESSAGES[AUTH_UNKNOWN])
        self._session = session
        try:
            session.login()
        except DvripError as e:
            self._login_failed(e)
        self._proven = True
        if session.channels and self.channel >= session.channels:
            raise _Fatal(FATAL, "Este aparelho só tem o canal 1" if session.channels == 1
                         else f"Este aparelho só tem {session.channels} canais")
        if self._running:
            self._open(session)
            self._stream(session)

    def _login_failed(self, e):
        """Decide se pode tentar de novo sozinho."""
        if e.kind == LOGIN_BUSY:
            self._after_busy = True
        if e.kind in (LOGIN_BUSY, OFFLINE):  # nada foi enviado a camera
            raise _Retry(str(e))
        if e.kind in DVRIP_AUTH_KINDS:
            raise _Fatal(AUTH_FAILED, str(e))
        if e.kind == NEED_PASSWORD:
            raise _Fatal(NEED_PASSWORD, str(e))
        if e.kind == AUTH_UNKNOWN and self._proven:
            raise _Retry("A câmera não respondeu")
        raise _Fatal(FATAL, str(e))

    def _body(self, action):
        return {"Name": "OPMonitor", "OPMonitor": {"Action": action, "Parameter": {
            "Channel": self.channel, "CombinMode": "NONE", "StreamType": "Main",
            "TransMode": "TCP"}}}

    def _open(self, session):
        modes = [self._mode]
        if self._mode == MODE_MAIN and not self._mode_ok:
            modes.append(MODE_DATA)
        for mode in modes:
            try:
                (self._open_main if mode == MODE_MAIN else self._open_data)(session)
            except _Refused as e:
                last = e
                if mode == MODE_DATA:
                    self._close_data()
                continue
            self._mode = self._opened = mode
            return
        raise _Fatal(FATAL, str(last))

    def _open_main(self, session):
        try:
            reply = session.request(MSG_MONITOR_CLAIM, self._body("Claim"),
                                    timeout=self.CLAIM_TIMEOUT)
        except DvripError:
            if not self._mode_ok:
                self._mode = MODE_DATA  # a proxima tentativa vai pelo outro jeito
            raise _Retry("A câmera não respondeu ao pedido de vídeo") from None
        ret = reply_ret(reply)
        if ret not in RET_OK:
            raise _refused(ret)
        sock = session.stream_on_main()
        reader = _Reader(sock)
        session.send_nowait(MSG_MONITOR, self._body("Start"))
        # algumas nao respondem ao start: vale a resposta ou ja a midia
        sock.settimeout(self.POLL_SECS)
        end = time.monotonic() + self.START_WAIT
        while time.monotonic() < end and self._running:
            packet = reader.peek()
            if packet is None:
                continue
            if packet[0] == MSG_MONITOR_DATA:
                break
            reader.next()
            if packet[0] == MSG_MONITOR + 1:
                ret = reply_ret(decode_json(packet[1]))
                if ret not in RET_OK:
                    session.end_stream()
                    raise _refused(ret)
                break
        self._sock, self._reader = sock, reader

    def _open_data(self, session):
        self._sock = sock = session.open_data_socket()
        if not self._running:
            raise _Retry("")
        body = dict(self._body("Claim"), SessionID="0x%08X" % session.session_id)
        sock.settimeout(REPLY_TIMEOUT)
        sock.sendall(pack_packet(session.session_id, 0, MSG_MONITOR_CLAIM, body))
        try:
            for _ in range(4):
                packet = read_packet(sock, MAX_JSON)
                if packet.msgid in (MSG_MONITOR_CLAIM, MSG_MONITOR_CLAIM + 1):
                    break
            else:
                raise _Refused("A câmera não aceitou o vídeo ao vivo")
        except socket.timeout:
            raise _Refused("A câmera não respondeu ao pedido de vídeo") from None
        ret = reply_ret(decode_json(packet.data))
        if ret not in RET_OK:
            raise _refused(ret)
        ret = reply_ret(session.request(MSG_MONITOR, self._body("Start")))
        if ret not in RET_OK:
            raise _refused(ret)
        sock.settimeout(self.POLL_SECS)
        self._reader = _Reader(sock)

    def _stream(self, session):
        on_main = self._mode == MODE_MAIN
        parser = FrameParser()
        last_frame = last_alive = time.monotonic()
        alive_every = max(3, session.alive_interval * 3 // 4)
        while self._running:
            now = time.monotonic()
            if now - last_frame > self.STALL_SECS:
                if on_main and not self._mode_ok:
                    self._mode = MODE_DATA
                raise _Retry("O vídeo parou de chegar")
            if on_main and now - last_alive >= alive_every:
                session.send_nowait(MSG_KEEPALIVE, {"Name": "KeepAlive"})
                last_alive = now
            elif not on_main and not session.logged_in:
                raise _Retry("A conexão caiu")
            packet = self._reader.next()
            if packet is None:
                continue
            msgid, data = packet
            if msgid == MSG_PTZ + 1:
                self._moved(reply_ret(decode_json(data)))
            if msgid != MSG_MONITOR_DATA:
                continue
            for kind, *part in parser.feed(data):
                if not self._running:
                    return
                if kind == "audio":
                    sound, rate, payload = part
                    self.on_audio(sound, 0, payload, rate)
                else:
                    self._deliver(parser, part[0])
                    last_frame = time.monotonic()
            if parser.unsupported and self.codec is None:
                raise _Fatal(FATAL, "Não conheço o formato de vídeo desta câmera")

    def _deliver(self, parser, nals):
        if parser.codec != self.codec:
            self.codec = parser.codec  # antes do aviso: a gravacao le este campo
            self.on_codec(parser.codec)
        now = time.monotonic()
        if self._t0 is None:
            self._t0 = now
        # no ritmo que a camera diz, acertando pelo relogio se passar de 1 s;
        # cresce sempre, mesmo entre reconexoes
        wall = int((now - self._t0) * 1_000_000)
        pts = self._last_pts + 1_000_000 // parser.fps
        if self._last_pts < 0 or abs(wall - pts) > 1_000_000:
            pts = max(wall, self._last_pts + 1)
        self._last_pts = pts
        self._mode_ok = True
        if not self._live:
            self._live, self._live_since = True, now
            self._emit(LIVE, "Ao vivo")
        self.on_access_unit(nals, pts)

    def _close_data(self):
        sock, self._sock = self._sock, None
        if sock is not None:
            close_socket(sock)

    def _teardown(self):
        session = self._session
        if session is None:
            return
        with self._move_lock:
            try:
                self._move(None)  # nunca deixa a camera girando sozinha
            except DvripError:
                pass
            self._moving = self._session = None
            opened, self._opened = self._opened, None
        self._reader = None
        if opened != MODE_MAIN:
            self._close_data()
        if opened is not None and session.logged_in:
            try:
                if opened == MODE_MAIN:
                    session.send_nowait(MSG_MONITOR, self._body("Stop"))
                else:
                    session.request(MSG_MONITOR, self._body("Stop"), timeout=self.STOP_TIMEOUT)
            except DvripError:
                pass
        session.logout()
        self._sock = None
