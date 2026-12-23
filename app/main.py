"""SeeYoo - entrada do aplicativo."""

import argparse
import ctypes
import json
import logging
import logging.handlers
import sys
import time
from pathlib import Path

from PySide6.QtCore import QMetaObject, QTimer, qInstallMessageHandler
from PySide6.QtGui import QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from seeyoo import __version__, startup
from seeyoo.backend import Backend, parse_address
from seeyoo.store import CameraConfig, Store, data_dir
from seeyoo.tray import SingleInstance, Tray

PACKAGE = Path(__file__).resolve().parent / "seeyoo"


def start_log(folder):
    """Sem console, os erros vao para um arquivo pequeno na pasta de dados."""
    folder.mkdir(parents=True, exist_ok=True)
    handlers = [logging.handlers.RotatingFileHandler(
        folder / "seeyoo.log", maxBytes=300_000, backupCount=1, encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.WARNING, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(message)s")
    sys.excepthook = lambda *exc: logging.error("erro inesperado", exc_info=exc)
    qInstallMessageHandler(lambda kind, ctx, text: logging.warning("qt: %s", text))


def main():
    parser = argparse.ArgumentParser(prog="SeeYoo")
    parser.add_argument("--host", help="abre este IP sem cadastrar")
    parser.add_argument("--cpu", action="store_true", help="não usa a placa de vídeo")
    parser.add_argument("--relatorio", help="grava medições neste arquivo a cada 10 s")
    parser.add_argument("--escondido", action="store_true", help="abre só perto do relógio")
    args = parser.parse_args()

    if sys.platform == "win32":  # icone proprio na barra de tarefas, nao o do Python
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SeeYoo")
        # se ja houver um SeeYoo aberto, ele pode vir para a frente
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("SeeYoo")
    app.setApplicationVersion(__version__)
    icon = PACKAGE / "assets" / "icon.ico"
    app.setWindowIcon(QIcon(str(icon)))
    single = SingleInstance(data_dir(), app)
    if not args.host and single.already_running():
        return

    store = Store()
    start_log(store.dir)
    backend = Backend(store, use_gpu=not args.cpu)
    if args.host:
        address = parse_address(args.host)
        if address is None:
            parser.error("IP inválido")
        store.only(CameraConfig(host=address[0], port=address[1]))
    hidden = args.escondido and QSystemTrayIcon.isSystemTrayAvailable()
    backend.begin()
    backend.updates.begin()
    startup.refresh()

    engine = QQmlApplicationEngine()
    engine.setInitialProperties({"backend": backend, "startHidden": hidden})
    engine.load(PACKAGE / "ui" / "Main.qml")
    if not engine.rootObjects():
        sys.exit("A interface não abriu. Veja o arquivo seeyoo.log.")
    window = engine.rootObjects()[0]
    # na tela de vigia o aviso toca mesmo com a janela na frente
    tray = Tray(backend, icon, lambda: window.isActive() and not backend.guard
                and not backend.access.locked, app)
    app.setQuitOnLastWindowClosed(False)  # quem decide e on_closed

    def reveal():
        backend.setWindowShown(True)
        QMetaObject.invokeMethod(window, "reveal")

    def on_closed():
        if not (backend.keepsRunning and QSystemTrayIcon.isSystemTrayAvailable()):
            app.quit()
            return
        backend.setWindowShown(False)
        if backend.firstTime("told_tray"):
            tray.tell_hidden()

    def leave():
        backend.windowClosed.disconnect(on_closed)
        app.quit()

    if hidden:
        backend.setWindowShown(False)
    backend.windowClosed.connect(on_closed)
    tray.opened.connect(reveal)
    backend.revealAsked.connect(reveal)
    tray.quit.connect(leave)
    backend.updates.quitAsked.connect(leave)
    single.asked.connect(reveal)

    if args.relatorio:
        start = time.monotonic()

        def write():
            if not backend.cameras:
                return
            row = dict(t=round(time.monotonic() - start), **backend.cameras[0].report())
            with open(args.relatorio, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")

        timer = QTimer(app, interval=10_000)
        timer.timeout.connect(write)
        timer.start()

    code = app.exec()
    tray.hide()
    backend.shutdown()
    del engine  # o QML sai antes da camera
    sys.exit(code)


if __name__ == "__main__":
    main()
