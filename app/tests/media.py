"""Gera os videos sinteticos usados nos testes (nada vem de camera real)."""
import hashlib
import os
import shutil
import tempfile

import av
import numpy as np


def sample(codec, frames=200, width=640, height=360, fps=25):
    """Caminho de um Annex-B "h264" ou "hevc" com um IDR a cada segundo.

    Fica guardado: comprimir de novo a cada suite custa mais que os testes.
    """
    with open(__file__, "rb") as f:  # mudou a receita, muda o arquivo
        recipe = hashlib.sha256(f.read() + av.__version__.encode()).hexdigest()[:10]
    folder = os.path.join(tempfile.gettempdir(), "seeyoo-amostras")
    os.makedirs(folder, exist_ok=True)
    ready = os.path.join(folder, f"{recipe}-{frames}-{width}x{height}-{fps}.{codec}")
    if os.path.exists(ready):
        return ready
    draft = tempfile.mkdtemp(dir=folder)
    path = _make(os.path.join(draft, "sample." + codec), codec, frames, width, height, fps)
    try:
        os.replace(path, ready)  # pronto de uma vez: outra suite pode estar lendo
    except OSError:
        if not os.path.exists(ready):
            raise
    shutil.rmtree(draft, ignore_errors=True)
    return ready


def _make(path, codec, frames, width, height, fps):
    encoder = "libx264" if codec == "h264" else "libx265"
    with av.open(path, "w", format=codec) as out:
        stream = out.add_stream(encoder, rate=fps)
        stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
        if codec == "h264":
            stream.options = {"g": str(fps), "bf": "0", "x264-params": "repeat-headers=1:scenecut=0"}
        else:
            stream.options = {"x265-params": f"keyint={fps}:min-keyint={fps}:bframes=0:"
                                             "scenecut=0:repeat-headers=1:log-level=error"}
        x = np.arange(width, dtype=np.uint16)
        for i in range(frames):
            img = np.zeros((height, width, 3), dtype=np.uint8)
            img[:, :, 0] = (x + i * 4) % 256
            img[:, :, 1] = (i * 3) % 256
            img[(i * 5) % (height - 40):, :, 2][:40] = 255
            for packet in stream.encode(av.VideoFrame.from_ndarray(img, format="rgb24")):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return path
