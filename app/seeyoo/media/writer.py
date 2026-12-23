"""MP4 com o video original da camera (sem recomprimir) e som em AAC.

O arquivo e gravado em fragmentos de 1 s: se faltar luz, perde-se so o ultimo.
Ao fechar, o FFmpeg o transforma num MP4 comum, que abre em qualquer player.
"""

import fractions
import io

import av
import numpy as np

VIDEO_TB = fractions.Fraction(1, 1_000_000)
AAC_FRAME = 1024
FRAME_US = 66_000
JUMP_US = 10_000_000  # salto maior que isso = relogio novo da camera
AUDIO_DRIFT = 0.3     # segundos

OPTIONS = {
    "movflags": "hybrid_fragmented+frag_keyframe",
    "frag_duration": "1000000",
    "flush_packets": "1",
    "max_interleave_delta": "2000000",
}


class Mp4Writer:
    def __init__(self, path, codec, key, rate=None, options=OPTIONS):
        """path: arquivo, ou algo com write(). key: primeiro quadro-chave (Annex B, com SPS/PPS).

        rate: do som; None = sem som.
        """
        self.path = path
        self.rate = rate
        self.frames = 0
        self._offset = None
        self._last = 0
        self._samples = 0           # quantas amostras ja sairam para o AAC
        self._pending = np.zeros(0, np.int16)
        with av.open(io.BytesIO(key), format=codec) as template:
            source = template.streams.video[0]
            if not source.codec_context.width:
                raise ValueError("a câmera não informou o tamanho da imagem")
            self._out = av.open(path if hasattr(path, "write") else str(path), "w", format="mp4",
                                options=options)
            self._video = self._out.add_stream_from_template(source)
        self._audio = None
        if rate:
            self._audio = self._out.add_stream("aac", rate=rate, layout="mono")
            self._audio.codec_context.bit_rate = 32_000 if rate <= 16_000 else 64_000

    @property
    def seconds(self):
        return (self._last + FRAME_US) / 1e6 if self.frames else 0.0

    def video(self, data, pts, key):
        if self._offset is None:
            self._offset = -pts
        t = pts + self._offset
        if self.frames and not 0 < t - self._last < JUMP_US:
            self._offset += self._last + FRAME_US - t  # reconexao: segue de onde parou
            t = self._last + FRAME_US
        packet = av.Packet(data)
        packet.stream = self._video
        packet.time_base = VIDEO_TB
        packet.pts = packet.dts = t
        packet.is_keyframe = key
        self._put([packet])
        self._last = t
        self.frames += 1

    def audio(self, samples, pts):
        """pts no relogio do video. Falha curta vira silencio, para nao dessincronizar."""
        if self._audio is None or self._offset is None:
            return
        due = round((pts + self._offset) * self.rate / 1e6)
        ahead = due - (self._samples + len(self._pending))
        limit = AUDIO_DRIFT * self.rate
        if ahead < -limit:
            return
        parts = [self._pending]
        if ahead > (limit if self._samples or len(self._pending) else 0):
            parts.append(np.zeros(ahead, np.int16))
        self._pending = np.concatenate([*parts, samples])
        while len(self._pending) >= AAC_FRAME:
            self._encode(self._pending[:AAC_FRAME])
            self._pending = self._pending[AAC_FRAME:]

    def _encode(self, samples):
        frame = av.AudioFrame.from_ndarray(samples[None], format="s16", layout="mono")
        frame.sample_rate = self.rate
        frame.time_base = fractions.Fraction(1, self.rate)
        frame.pts = self._samples
        self._samples += len(samples)
        self._put(self._audio.encode(frame))

    def _put(self, packets):
        self._out.mux(packets)

    def close(self):
        out, self._out = self._out, None
        if out is None:
            return
        try:
            if self._audio is not None:
                out.mux(self._audio.encode(None))
        finally:
            out.close()
