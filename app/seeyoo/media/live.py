"""Ao vivo para o navegador: o video original da camera em pedacos de MP4.

Nao abre outra conexao com a camera nem recomprime. O `Hub` guarda o que chegou
desde o ultimo quadro-chave, para quem entra ver a imagem na hora. Quem esta com
a rede lenta perde quadros, mas nunca fica atrasado nem segura os outros.
"""

import collections
import re
import struct
import threading
import time

from .writer import Mp4Writer

MOST_WAITING = 150  # pedacos parados de um espectador, alem dos que ja recebeu ao entrar
MOST_GROUP = 1500
# tipo 7 com qualquer prioridade: ha camera que manda 27 e camera que manda 67
SPS = re.compile(rb"\x00\x00\x01[\x07\x27\x47\x67](...)", re.S)
START = re.compile(rb"\x00\x00\x00?\x01")
PARAMETERS = {"h264": (7, 8), "hevc": (32, 33, 34)}  # ja estao no comeco do MP4
OPTIONS = {"movflags": "empty_moov+default_base_moof"}
_SYNC, _OTHER = 0x02000000, 0x01010000


def content_type(codec, key, sound):
    """O que o navegador precisa saber para tocar; key: quadro-chave em Annex B."""
    if codec == "h264":
        found = SPS.search(key)
        if found is None:
            raise ValueError("sem SPS")
        name = "avc1." + found[1].hex().upper()
    else:
        name = "hev1.1.6.L153.B0"
    return f'video/mp4; codecs="{name}{", mp4a.40.2" if sound else ""}"'


class Viewer:
    """Um navegador assistindo. `next` espera; None = acabou."""

    def __init__(self, items):
        self._items = collections.deque(items)
        self._most = len(self._items) + MOST_WAITING
        self._ready = threading.Condition()
        self._skipping = self._closed = False

    def put(self, item):
        with self._ready:
            key = item[0] == "video" and item[4]
            if len(self._items) >= self._most and not key:
                self._items.clear()
                self._skipping = True
            elif key and (self._skipping or len(self._items) >= self._most):
                self._items.clear()
                self._skipping = False
                self._most = MOST_WAITING
            if not self._skipping:
                self._items.append(item)
                self._ready.notify()

    def next(self, timeout):
        """Proximo pedaco; TimeoutError se nada chegou."""
        with self._ready:
            if not self._ready.wait_for(lambda: self._items or self._closed, timeout):
                raise TimeoutError
            return None if self._closed else self._items.popleft()

    def close(self):
        with self._ready:
            self._closed = True
            self._ready.notify()


class Hub:
    def __init__(self):
        self._lock = threading.Lock()
        self._on = False
        self._group = []
        self._viewers = []
        self._clock = None  # (chegada, pts) do ultimo quadro
        self.rate = None    # do som; None = sem som

    @property
    def on(self):
        return self._on

    @on.setter
    def on(self, on):
        self._on = bool(on)
        if not on:
            self.end()

    def video(self, data, pts, codec, key):
        if not self._on:
            return
        with self._lock:
            if key or len(self._group) > MOST_GROUP:
                self._group = []
            self._clock = (time.monotonic(), pts)
            if key or self._group:
                self._give(("video", data, pts, codec, key))

    def audio(self, samples, rate):
        if not self._on:
            return
        with self._lock:
            self.rate = rate
            if self._clock is None or not self._group:
                return
            arrived, pts = self._clock
            self._give(("audio", samples, pts + int((time.monotonic() - arrived) * 1e6)))

    def _give(self, item):
        self._group.append(item)
        for viewer in self._viewers:
            viewer.put(item)

    def join(self):
        with self._lock:
            viewer = Viewer(self._group)
            self._viewers.append(viewer)
            return viewer

    def leave(self, viewer):
        viewer.close()
        with self._lock:
            if viewer in self._viewers:
                self._viewers.remove(viewer)

    @property
    def watching(self):
        return len(self._viewers)

    def end(self):
        """A conexao com a camera acabou ou recomecou: quem assiste entra de novo."""
        with self._lock:
            viewers, self._viewers = self._viewers, []
            self._group, self._clock, self.rate = [], None, None
        for viewer in viewers:
            viewer.close()


class _Pipe:
    """Arquivo so de escrita, na memoria."""

    def __init__(self):
        self._parts = []

    def write(self, data):
        self._parts.append(bytes(data))
        return len(data)

    def take(self):
        parts, self._parts = self._parts, []
        return b"".join(parts)


def _box(kind, *parts):
    data = b"".join(parts)
    return struct.pack(">I4s", len(data) + 8, kind) + data


class LiveWriter(Mp4Writer):
    """MP4 em que cada quadro ou som ja sai como um pedaco pronto.

    O FFmpeg escreve so o comeco: ao mandar quadro a quadro com som junto, ele
    erra o tempo de alguns, e o navegador para no buraco. O video sai um quadro
    atras, para dizer exatamente quanto cada um dura.
    """

    def __init__(self, codec, key, rate):
        self._pipe, self._parts = _Pipe(), []
        self._codec, self._count, self._held = codec, 0, None
        super().__init__(self._pipe, codec, key, rate, OPTIONS)
        self._out.start_encoding()
        begin = self._pipe.take()
        self._scales = [self._scale(begin, m.start()) for m in re.finditer(b"mdhd", begin)]
        self._parts.append(begin)

    @staticmethod
    def _scale(data, at):
        """Unidade de tempo da trilha, na caixa mdhd."""
        skip = 4 + 4 + (16 if data[at + 4] else 8)
        return struct.unpack(">I", data[at + skip:at + skip + 4])[0]

    def take(self):
        parts, self._parts = self._parts, []
        return b"".join(parts)

    def _put(self, packets):
        for packet in packets:
            track = packet.stream.index
            when = int(packet.pts * packet.time_base * self._scales[track])
            if packet.stream is self._video:
                before, self._held = self._held, (when, packet.is_keyframe, self._plain(bytes(packet)))
                if before is not None:
                    self._piece(track, before[0], when - before[0], before[1], before[2])
            elif when >= 0:  # antes disso e so o preparo do AAC
                lasts = int(packet.duration * packet.time_base * self._scales[track])
                self._piece(track, when, lasts, True, bytes(packet))

    def _plain(self, data):
        """Annex B -> cada NAL com o tamanho na frente, como o MP4 pede."""
        skip = PARAMETERS[self._codec]
        nals = [n for n in START.split(data) if n and self._type(n) not in skip]
        return b"".join(struct.pack(">I", len(n)) + n for n in nals)

    def _type(self, nal):
        return nal[0] & 0x1F if self._codec == "h264" else (nal[0] >> 1) & 0x3F

    def _piece(self, track, when, lasts, key, data):
        self._count += 1

        def moof(offset):
            return _box(b"moof", _box(b"mfhd", struct.pack(">II", 0, self._count)), _box(
                b"traf", _box(b"tfhd", struct.pack(">II", 0x020000, track + 1)),
                _box(b"tfdt", struct.pack(">IQ", 0x01000000, when)),
                _box(b"trun", struct.pack(">IIiIII", 0x701, 1, offset, lasts, len(data),
                                          _SYNC if key else _OTHER))))
        self._parts += [moof(len(moof(0)) + 8), _box(b"mdat", data)]


class Mp4Stream:
    """Junta os pedacos de um espectador em MP4. `type` diz o formato."""

    def __init__(self, hub, sound=False, wait=8):
        self._hub = hub
        self._viewer = hub.join()
        self._writer = None
        try:
            end = time.monotonic() + wait
            while True:
                item = self._viewer.next(max(0.01, end - time.monotonic()))
                if item is None:
                    raise TimeoutError
                if item[0] == "video" and item[4]:
                    break
            _, data, pts, codec, _ = item
            rate = hub.rate if sound else None
            self.type = content_type(codec, data, rate)
            self._writer = LiveWriter(codec, data, rate)
            self._writer.video(data, pts, True)
        except BaseException:
            self.close()
            raise

    def read(self, timeout=1):
        """Bytes prontos (talvez nenhum); None = acabou."""
        try:
            item = self._viewer.next(timeout)
        except TimeoutError:
            return b""
        if item is None:
            return None
        if item[0] == "video":
            self._writer.video(item[1], item[2], item[4])
        else:
            self._writer.audio(item[1], item[2])
        return self._writer.take()

    def close(self):
        self._hub.leave(self._viewer)
        if self._writer is not None:
            self._writer.close()
            self._writer = None
