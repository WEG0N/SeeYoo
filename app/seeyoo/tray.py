"""Icone perto do relogio, avisos do Windows e um SeeYoo por vez."""

import getpass
import hashlib
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import chime

PAUSE_SECS = 3600


class SingleInstance(QObject):
    """O segundo SeeYoo so manda o primeiro aparecer: dois gravariam em dobro."""

    asked = Signal()

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        key = f"{getpass.getuser()}|{folder}".lower()
        self._name = "SeeYoo-" + hashlib.sha256(key.encode()).hexdigest()[:16]
        self._server = None

    def already_running(self):
        socket = QLocalSocket()
        socket.connectToServer(self._name)
        if socket.waitForConnected(500):
            socket.write(b"abrir")
            socket.waitForBytesWritten(500)
            socket.disconnectFromServer()
            return True
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_connection)
        self._server.listen(self._name)
        return False

    def _on_connection(self):
        self._server.nextPendingConnection().deleteLater()
        self.asked.emit()


class Tray(QObject):
    opened = Signal()
    quit = Signal()

    def __init__(self, backend, icon_path, window_active, parent=None):
        super().__init__(parent)
        self._backend = backend
        self._window_active = window_active
        self._paused_until = 0.0
        self._on_click = lambda: None  # o que o ultimo aviso abre
        self._icon = QSystemTrayIcon(QIcon(str(icon_path)), self)
        self._menu = QMenu()
        self._menu.addAction("Abrir o SeeYoo", self.opened.emit)
        self._pause = self._menu.addAction("Pausar avisos por 1 hora")
        self._pause.setCheckable(True)
        self._pause.triggered.connect(self._on_pause)
        # um item so, que muda de texto: esconder submenu aqui derruba o Qt no Windows
        self._privacy = self._menu.addAction("", lambda: self._if_open(self._toggle_privacy))
        self._refresh()
        self._menu.addSeparator()
        self._menu.addAction("Sair e parar de gravar", lambda: self._if_open(self.quit.emit))
        self._menu.aboutToShow.connect(self._refresh)
        self._icon.setContextMenu(self._menu)
        self._icon.activated.connect(self._on_activated)
        self._icon.messageClicked.connect(self._on_clicked)
        self._icon.show()
        backend.alert.connect(self._on_alert)
        backend.trouble.connect(self._on_trouble)
        backend.summaryReady.connect(self._on_summary)
        backend.privacyChanged.connect(self._refresh)
        backend.updates.found.connect(self._on_update)

    def _if_open(self, action):
        """Com a trava ligada, parar de vigiar tambem pede a senha."""
        self.opened.emit() if self._backend.access.locked else action()

    @property
    def paused(self):
        return time.time() < self._paused_until

    def hide(self):
        self._icon.hide()

    def tell_hidden(self):
        self._on_click = lambda: None
        self._icon.showMessage("O SeeYoo continua ligado",
                               "Ele segue gravando e avisando. Para sair, clique com o botão "
                               "direito no ícone perto do relógio.", self._icon.icon(), 8000)

    def _on_alert(self, camera_id, title, image, when):
        text = time.strftime("%H:%M", time.localtime(when)) + " · clique para ver"
        self._tell(camera_id, title, text, image,
                   lambda: self._backend.openEvent(camera_id, when))

    def _on_trouble(self, camera_id, title, text):
        self._tell(camera_id, title, text, QImage(), lambda: self._backend.openById(camera_id))

    def _on_summary(self, title, text):
        if self.paused:
            return
        self._on_click = self._backend.openSummary
        self._icon.showMessage(title, text + "\nClique para ver", self._icon.icon(), 8000)

    def _on_update(self, version):
        if self.paused or self._window_active():
            return  # com a janela na frente, o aviso ja aparece nela
        self._on_click = lambda: None
        self._icon.showMessage(f"SeeYoo {version} disponível",
                               "Abra os Ajustes para atualizar.", self._icon.icon(), 8000)

    def _tell(self, camera_id, title, text, image, on_click):
        if self.paused or self._window_active():
            return
        self._on_click = on_click
        if self._backend.access.locked:
            image = QImage()  # travado: avisa sem mostrar a casa
        own = self._icon.icon()
        name = self._backend.chimeOf(camera_id)
        if name != chime.WINDOWS:
            picture = own.pixmap(64, 64).toImage() if image.isNull() else image
            if chime.show_silent(title, text, picture):
                chime.play(name)
                return
        icon = own if image.isNull() else QIcon(QPixmap.fromImage(image))
        self._icon.showMessage(title, text, icon, 8000)

    def _on_clicked(self):
        self.opened.emit()
        self._on_click()

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.opened.emit()

    def _on_pause(self, checked):
        if self._backend.access.locked:
            self._pause.setChecked(not checked)
            self.opened.emit()
            return
        self._paused_until = time.time() + PAUSE_SECS if checked else 0.0
        self._refresh()

    def _toggle_privacy(self):
        self._backend.setPrivacy(0 if self._backend.privacy else 60)

    def _refresh(self):
        if self._pause.isChecked() and not self.paused:
            self._pause.setChecked(False)
        private = self._backend.privacy
        self._privacy.setText("Sair do modo privacidade" if private else
                              "Modo privacidade por 1 hora")
        self._icon.setToolTip("SeeYoo · modo privacidade" if private else
                              "SeeYoo · avisos pausados" if self.paused else "SeeYoo")
