"""Som ao vivo: G.711 da camera -> placa de som."""

import collections
import math

import av
import numpy as np
from PySide6.QtCore import QObject
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices

PT_PCMU, PT_PCMA = 0, 8


def _alaw_table():
    x = np.arange(256, dtype=np.int32) ^ 0x55
    exp, man = (x >> 4) & 7, (x & 0x0F) << 4
    mag = np.where(exp == 0, man + 8, (man + 0x108) << np.maximum(exp - 1, 0))
    return np.where(x & 0x80, mag, -mag).astype(np.int16)


def _ulaw_table():
    x = ~np.arange(256, dtype=np.int32) & 0xFF
    mag = ((((x & 0x0F) << 3) + 0x84) << ((x >> 4) & 7)) - 0x84
    return np.where(x & 0x80, -mag, mag).astype(np.int16)


TABLES = {PT_PCMU: _ulaw_table(), PT_PCMA: _alaw_table()}


def decode_g711(pt, payload):
    """Amostras int16, ou None se o formato nao for G.711."""
    table = TABLES.get(pt)
    return None if table is None else table[np.frombuffer(payload, np.uint8)]


class RateDetector:
    """Descobre a taxa real pelo ritmo de chegada.

    O G.711 e 8 kHz por norma, mas ha Yoosee que manda 16 kHz com o mesmo
    payload type. Tocar a 8 kHz deixaria o som grave, lento e atrasado.
    """

    SETTLE = 0.6   # a camera despeja um lote guardado logo apos o PLAY
    WINDOW = 1.5

    def __init__(self):
        self.rate = None
        self._first = None
        self._start = None

    def observe(self, now, rtp_ts):
        if self.rate is not None:
            return self.rate
        if self._first is None:
            self._first = now
        if now - self._first < self.SETTLE:
            return None
        if self._start is None:
            self._start = (now, rtp_ts)
            return None
        elapsed = now - self._start[0]
        if elapsed < self.WINDOW:
            return None
        measured = ((rtp_ts - self._start[1]) & 0xFFFFFFFF) / elapsed
        if not 4000 < measured < 64000:  # relogio pulou: mede de novo
            self._start = (now, rtp_ts)
            return None
        self.rate = min((8000, 16000, 32000, 48000),
                        key=lambda r: abs(math.log(measured / r)))
        return self.rate


class AudioPlayer(QObject):
    """Toca as amostras com uma folga curta contra variacao da rede.

    Vive na thread da interface. A folga cresce quando os relogios da camera e
    da placa de som divergem; acima de MAX_MS o excesso e descartado.
    """

    START_MS = 160
    MAX_MS = 450

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sink = None
        self._io = None
        self._resampler = None
        self._in_rate = None
        self._pending = collections.deque()
        self._pending_bytes = 0
        self._bytes_per_ms = 0
        self._primed = False
        self.underruns = 0
        self.dropped_ms = 0
        self._devices = QMediaDevices(self)
        self._devices.audioOutputsChanged.connect(self.stop)

    def _open(self, rate):
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            return False
        fmt = device.preferredFormat()
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if fmt.channelCount() > 2:
            fmt.setChannelCount(2)
        if not device.isFormatSupported(fmt):
            return False
        layout = "mono" if fmt.channelCount() == 1 else "stereo"
        self._resampler = av.AudioResampler("s16", layout, fmt.sampleRate())
        self._bytes_per_ms = fmt.bytesPerFrame() * fmt.sampleRate() / 1000
        self._sink = QAudioSink(device, fmt, self)
        self._sink.setBufferSize(int(self._bytes_per_ms * self.MAX_MS))
        self._io = self._sink.start()
        self._in_rate = rate
        return self._io is not None

    def stop(self):
        if self._sink is not None:
            self._sink.stop()
            self._sink.deleteLater()
        self._sink = self._io = self._resampler = self._in_rate = None
        self._pending.clear()
        self._pending_bytes = 0
        self._primed = False

    def play(self, samples, rate):
        if self._sink is not None and self._in_rate != rate:
            self.stop()
        if self._sink is None and not self._open(rate):
            self.stop()
            return
        frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), "s16", "mono")
        frame.sample_rate = rate
        for out in self._resampler.resample(frame):
            data = out.to_ndarray().tobytes()
            self._pending.append(data)
            self._pending_bytes += len(data)
        self._flush()

    def _flush(self):
        if self._primed and self._sink.state() == QAudio.State.IdleState:
            self._primed = False  # a folga acabou: junta de novo
            self.underruns += 1
        if not self._primed:
            if self._pending_bytes < self.START_MS * self._bytes_per_ms:
                return
            self._primed = True
        while self._pending:
            data = self._pending.popleft()
            self._pending_bytes -= len(data)
            if len(data) > self._sink.bytesFree():
                self.dropped_ms += round(len(data) / self._bytes_per_ms)
                continue
            self._io.write(data)
