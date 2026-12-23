"""Versao nova pelo GitHub: avisa, baixa, confere e chama o instalador.

A ideia de conferir tamanho e SHA-256 veio do update.py do YooFree. O hash vem
do mesmo GitHub que serve o arquivo: pega download estragado ou trocado no
caminho, nao uma conta invadida. Nada e instalado sem a pessoa clicar, e a
consulta nao leva nenhum dado das cameras nem da pessoa.
"""

import hashlib
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from . import REPO, __version__

PAGE = f"https://github.com/{REPO}"
API = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
FILE = "SeeYoo-Instalador.exe"
EVERY = 24 * 3600
FIRST_MS = 60_000  # deixa as cameras abrirem primeiro
MOST_JSON, MOST_FILE = 2 << 20, 600 << 20
ROOT = Path(__file__).resolve().parents[2]
MARK = "instalado.txt"  # posto pelo instalador; sem ele, e uma copia solta

CHECKING, CURRENT, FOUND, DOWNLOADING, FAILED = (
    "checking", "current", "found", "downloading", "failed")


class UpdateError(Exception):
    """A mensagem aparece para a pessoa."""


def read_version(text):
    """'1.2' ou 'v1.2.0' -> (1, 2, 0); None se nao for uma versao."""
    if not isinstance(text, str) or not re.fullmatch(r"v?\d{1,4}(\.\d{1,4}){1,2}", text):
        return None
    numbers = [int(n) for n in text.lstrip("v").split(".")]
    return tuple(numbers + [0] * (3 - len(numbers)))


def newest(releases):
    """Lancamento mais novo com instalador: {version, url, size, sha256}, ou None."""
    best = None
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name")
        version = read_version(tag)
        if version is None or (best and version <= best[0]):
            continue
        for asset in release.get("assets") or []:
            if not isinstance(asset, dict) or asset.get("name") != FILE:
                continue
            url, size = asset.get("browser_download_url"), asset.get("size")
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", str(asset.get("digest")))
            if (url == f"{PAGE}/releases/download/{tag}/{FILE}" and digest
                    and type(size) is int and 0 < size <= MOST_FILE):
                best = version, dict(version=tag.lstrip("v"), url=url, size=size,
                                     sha256=digest[1])
    return best[1] if best else None


def _open(url, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": "SeeYoo"})
    answer = urllib.request.urlopen(request, timeout=timeout)
    if not answer.geturl().startswith("https://"):
        answer.close()
        raise UpdateError("O endereço do arquivo não é seguro")
    return answer


def fetch():
    with _open(API, 15) as answer:
        body = answer.read(MOST_JSON + 1)
    if len(body) > MOST_JSON:
        raise UpdateError("O GitHub respondeu algo que não entendi")
    return newest(json.loads(body))


def download(found, folder, progress=lambda part: None, cancelled=lambda: False):
    """Baixa e confere; devolve o arquivo, ou apaga e levanta UpdateError."""
    path, part = folder / FILE, folder / (FILE + ".parte")
    seen, got = hashlib.sha256(), 0
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        with _open(found["url"], 30) as answer, open(part, "wb") as out:
            while chunk := answer.read(1 << 18):
                if cancelled():
                    raise UpdateError("Cancelado")
                got += len(chunk)
                if got > found["size"]:
                    raise UpdateError("O arquivo baixado não é o esperado")
                seen.update(chunk)
                out.write(chunk)
                progress(got / found["size"])
        if got != found["size"]:
            raise UpdateError("O download parou no meio. Tente de novo")
        if seen.hexdigest() != found["sha256"]:
            raise UpdateError("O arquivo baixado não é o esperado")
        os.replace(part, path)
        return path
    except OSError:
        raise UpdateError("Não consegui baixar. Confira a internet e o espaço no disco") from None
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass


class Updates(QObject):
    changed = Signal()
    found = Signal(str)  # versao; so na procura automatica, uma vez por versao
    quitAsked = Signal()  # o instalador esta esperando o app fechar

    _checked = Signal(object, bool, bool)  # achado, deu certo, foi pedido
    _part = Signal(float)
    _done = Signal(object, str)  # arquivo, erro

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self._store = store
        self._state, self._found, self._error, self._progress = "", None, "", 0.0
        self._closing = False
        queued = Qt.ConnectionType.QueuedConnection
        self._checked.connect(self._on_checked, queued)
        self._part.connect(self._on_part, queued)
        self._done.connect(self._on_done, queued)
        self._timer = QTimer(self, interval=3600_000)
        self._timer.timeout.connect(self._maybe)

    def begin(self):
        """So o app de verdade chama: os testes nao vao a internet."""
        QTimer.singleShot(FIRST_MS, self._maybe)
        self._timer.start()
        try:  # o instalador da ultima atualizacao ja fez o trabalho dele
            (self._store.dir / "atualizacao" / FILE).unlink(missing_ok=True)
        except OSError:
            pass  # ainda aberto; sai na proxima vez

    def close(self):
        self._closing = True
        self._timer.stop()

    @property
    def installed(self):
        return (ROOT / MARK).is_file()

    def _maybe(self):
        last, now = self._store.prefs.get("update_checked"), time.time()
        fresh = isinstance(last, (int, float)) and 0 <= now - last < EVERY
        if self._get_automatic() and not fresh:
            self._look(asked=False)

    @Slot()
    def check(self):
        self._look(asked=True)

    def _look(self, asked):
        if self._closing or self._state in (CHECKING, DOWNLOADING):
            return
        if asked:
            self._set(CHECKING)

        def run():
            try:
                result, fine = fetch(), True
            except Exception as e:  # noqa: BLE001  (sem internet nao e problema do app)
                logging.info("atualizacao: %s", type(e).__name__)
                result, fine = None, False
            self._tell(self._checked, result, fine, asked)

        threading.Thread(target=run, name="atualizacao", daemon=True).start()

    @staticmethod
    def _tell(signal, *args):
        try:
            signal.emit(*args)
        except RuntimeError:
            pass  # o app fechou enquanto isso

    def _on_checked(self, result, fine, asked):
        if self._state == DOWNLOADING:
            return
        if not fine:
            if asked:
                self._set(FAILED, "Não consegui falar com o GitHub. Confira a internet.")
            return
        self._store.set_pref("update_checked", time.time())
        if result and read_version(result["version"]) <= read_version(__version__):
            result = None
        self._found = result
        self._set(FOUND if result else CURRENT)
        if result and not asked and self._store.prefs.get("update_told") != result["version"]:
            self._store.set_pref("update_told", result["version"])
            self.found.emit(result["version"])

    @Slot()
    def install(self):
        """Baixa, confere e abre o instalador. Copia solta: abre a pagina."""
        if self._found is None or self._state in (CHECKING, DOWNLOADING):
            return
        if not self.installed:
            QDesktopServices.openUrl(QUrl(PAGE + "/releases/latest"))
            return
        self._progress = 0.0
        self._set(DOWNLOADING)
        found, folder = self._found, self._store.dir / "atualizacao"

        def run():
            try:
                path = download(found, folder, lambda p: self._tell(self._part, p),
                                lambda: self._closing)
                self._tell(self._done, path, "")
            except UpdateError as e:
                self._tell(self._done, None, str(e))

        threading.Thread(target=run, name="atualizacao", daemon=True).start()

    def _on_part(self, part):
        if part - self._progress >= 0.01 or part >= 1:
            self._progress = part
            self.changed.emit()

    def _on_done(self, path, error):
        if path is not None:
            try:
                self._launch(path)
            except OSError:
                error = "O Windows não deixou abrir o instalador"
        if error:
            self._set(FAILED, error)
        else:
            self.quitAsked.emit()

    @staticmethod
    def _launch(path):
        subprocess.Popen([str(path), "/atualizar", f"/pid={os.getpid()}", f"/pasta={ROOT}"],
                         cwd=str(path.parent), close_fds=True)

    def _set(self, state, error=""):
        self._state, self._error = state, error
        self.changed.emit()

    def _text(self):
        version = self._found["version"] if self._found else ""
        return {
            CHECKING: "Procurando…",
            CURRENT: "Você já tem a versão mais nova.",
            FOUND: f"A versão {version} está disponível.",
            DOWNLOADING: f"Baixando a versão {version}: {round(self._progress * 100)}%",
            FAILED: self._error,
        }.get(self._state, "")

    def _button(self):
        if self._found is None:
            return "Procurar atualização"
        return f"Atualizar para {self._found['version']}" if self.installed else "Ver no GitHub"

    def _get_automatic(self):
        return bool(self._store.prefs.get("update_auto", True))

    def _set_automatic(self, on):
        self._store.set_pref("update_auto", bool(on))
        self.changed.emit()

    automatic = Property(bool, _get_automatic, _set_automatic, notify=changed)
    text = Property(str, _text, notify=changed)
    button = Property(str, _button, notify=changed)
    busy = Property(bool, lambda self: self._state in (CHECKING, DOWNLOADING), notify=changed)
    ready = Property(bool, lambda self: self._found is not None, notify=changed)
    page = Property(QUrl, lambda self: QUrl(PAGE), constant=True)
