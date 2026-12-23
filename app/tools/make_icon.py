"""Gera assets/icon.ico (16 a 256 px) a partir do icon.svg."""

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ASSETS = Path(__file__).resolve().parents[1] / "seeyoo" / "assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def png(renderer, size):
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def main():
    renderer = QSvgRenderer(str(ASSETS / "icon.svg"))
    images = [png(renderer, s) for s in SIZES]
    offset = 6 + 16 * len(SIZES)
    header = struct.pack("<HHH", 0, 1, len(SIZES))
    for size, data in zip(SIZES, images):
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                              len(data), offset)
        offset += len(data)
    (ASSETS / "icon.ico").write_bytes(header + b"".join(images))


if __name__ == "__main__":
    main()
