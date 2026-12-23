"""Video: access units H.264/H.265 -> QVideoFrame, com a placa de video.

O quadro sai do decodificador em NV12/YUV e vai assim para o Qt Quick; a
conversao para RGB acontece no shader, nao no processador.
"""

import collections
import threading

import av
import numpy as np
from av.codec.hwaccel import HWAccel
from PySide6.QtCore import QSize
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat

_PF = QVideoFrameFormat.PixelFormat
_FORMATS = {
    "nv12": _PF.Format_NV12,
    "yuv420p": _PF.Format_YUV420P,
    "yuvj420p": _PF.Format_YUV420P,
}
_FULL_RANGE = 2  # AVCOL_RANGE_JPEG


def to_qt(frame):
    """Copia um av.VideoFrame para um QVideoFrame, sem converter cor."""
    full = frame.format.name.startswith("yuvj") or frame.color_range == _FULL_RANGE
    if frame.format.name not in _FORMATS:
        frame = frame.reformat(format="nv12")
    fmt = QVideoFrameFormat(QSize(frame.width, frame.height), _FORMATS[frame.format.name])
    fmt.setColorSpace(
        QVideoFrameFormat.ColorSpace.ColorSpace_BT709 if frame.height >= 720
        else QVideoFrameFormat.ColorSpace.ColorSpace_BT601
    )
    fmt.setColorRange(
        QVideoFrameFormat.ColorRange.ColorRange_Full if full
        else QVideoFrameFormat.ColorRange.ColorRange_Video
    )
    out = QVideoFrame(fmt)
    if not out.map(QVideoFrame.MapMode.WriteOnly):
        raise RuntimeError("o Qt não liberou memória para o quadro")
    try:
        for i, plane in enumerate(frame.planes):
            src_step, dst_step, rows = plane.line_size, out.bytesPerLine(i), plane.height
            src = np.frombuffer(plane, np.uint8)[:src_step * rows].reshape(rows, src_step)
            dst = np.frombuffer(out.bits(i), np.uint8)[:dst_step * rows].reshape(rows, dst_step)
            step = min(src_step, dst_step)
            dst[:, :step] = src[:, :step]
    finally:
        out.unmap()
    return out


class VideoDecoder:
    """Decodifica em thread propria, com fila curta.

    Se atrasar, esvazia a fila e espera o proximo quadro-chave, em vez de
    acumular atraso. Se a placa de video falhar, continua pelo processador.
    """

    MAX_QUEUE = 12
    MAX_HW_ERRORS = 3

    def __init__(self, on_frame, use_gpu=True, on_picture=None, before=None):
        self._on_frame = on_frame  # chamado na thread do decodificador
        self._before = before  # idem, com o av.VideoFrame, antes de on_frame
        self._on_picture = on_picture  # idem, com o av.VideoFrame original
        self._use_gpu = use_gpu
        self._queue = collections.deque()
        self._cv = threading.Condition()
        self._codec = None
        self._running = True
        self._wait_key = True
        self.on_gpu = False
        self.frames = 0
        self.dropped = 0
        self.errors = 0
        self._thread = threading.Thread(target=self._run, name="video", daemon=True)
        self._thread.start()

    def set_codec(self, codec):
        with self._cv:
            self._queue.clear()
            self._queue.append(("codec", codec))
            self._wait_key = True
            self._cv.notify()

    def put(self, annexb, pts, key):
        with self._cv:
            if self._wait_key and not key:
                self.dropped += 1
                return
            if len(self._queue) >= self.MAX_QUEUE:
                kept = [q for q in self._queue if q[0] == "codec"]
                self.dropped += len(self._queue) - len(kept)
                self._queue = collections.deque(kept)
                if not key:
                    self._wait_key = True
                    self.dropped += 1
                    return
            self._wait_key = False
            self._queue.append(("data", annexb, pts))
            self._cv.notify()

    def stop(self, timeout=2.0):
        with self._cv:
            self._running = False
            self._queue.clear()
            self._cv.notify()
        self._thread.join(timeout)

    def _open(self, name):
        self.on_gpu = False
        if self._use_gpu:
            try:
                hw = HWAccel(device_type="d3d11va", allow_software_fallback=False)
                codec = av.CodecContext.create(name, "r", hwaccel=hw)
                codec.open()
                self.on_gpu = True
                return codec
            except Exception:  # noqa: BLE001  (sem suporte: segue pelo processador)
                self._use_gpu = False
        return av.CodecContext.create(name, "r")

    def _run(self):
        name, streak = None, 0
        while True:
            with self._cv:
                while self._running and not self._queue:
                    self._cv.wait()
                if not self._running:
                    return
                item = self._queue.popleft()
            if item[0] == "codec":
                name, streak = item[1], 0
                self._codec = self._open(name)
                continue
            if self._codec is None:
                continue
            try:
                packet = av.Packet(item[1])
                packet.pts = packet.dts = item[2]
                for frame in self._codec.decode(packet):
                    if self._before is not None:
                        self._before(frame)
                    self._on_frame(to_qt(frame))
                    if self._on_picture is not None:
                        self._on_picture(frame)
                    self.frames += 1
                streak = 0
            except Exception:  # noqa: BLE001
                self.errors += 1
                streak += 1
                if self.on_gpu and streak >= self.MAX_HW_ERRORS:
                    self._use_gpu, streak = False, 0
                    self._codec = self._open(name)
                    with self._cv:
                        self._wait_key = True
