"""Grava a camera: pelo botao (um arquivo) e sozinho (partes de ate 10 min).

Sozinho pode ser o tempo todo ou so quando ha movimento; nesse caso guarda
tambem alguns segundos antes e depois.

Tudo roda numa thread propria: disco lento nao atrasa a rede nem a tela. Os
acontecimentos ficam em `events`, e `notify` avisa que ha algo para ler.
"""

import collections
import datetime as dt
import logging
import os
import queue
import re
import shutil
import threading
import time
from pathlib import Path

import av
from PySide6.QtCore import QStandardPaths

from .writer import Mp4Writer

MIN_FREE = 1_000_000_000  # nunca encher o disco
SEGMENT_SECS = 600
GROW_SECS = 5             # de quanto em quanto tempo o historico e atualizado
SOUND_WAIT_SECS = 5       # espera o som ser reconhecido antes da primeira parte
RETRY_SECS = 60
MAX_RECENT = 900
BEFORE_SECS = 5           # gravar so com movimento: quanto guardar antes
AFTER_SECS = 4            # e depois (o detector ja espera 6 s para dizer que acabou)
MODES = ("off", "always", "motion")
MAX_QUEUE = 3000          # mais de 1 min parado: o disco nao acompanha

_ERRORS = (OSError, ValueError, av.error.FFmpegError)


def folder(kind):
    """Pasta SeeYoo em Imagens ("foto") ou Videos ("video"/"continua")."""
    base = os.environ.get("SEEYOO_MEDIA")
    if not base:
        place = (QStandardPaths.StandardLocation.PicturesLocation if kind == "foto"
                 else QStandardPaths.StandardLocation.MoviesLocation)
        base = QStandardPaths.writableLocation(place) or Path.home()
    path = Path(base) / "SeeYoo"
    if kind == "continua":
        path /= "Gravação contínua"
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_name(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip(" .") or "Camera"


def _free_path(where, stem, ext):
    path, n = where / f"{stem}.{ext}", 2
    while path.exists():
        path, n = where / f"{stem} ({n}).{ext}", n + 1
    return path


def new_file(kind, name, ext, when=None):
    when = when or dt.datetime.now()
    return _free_path(folder(kind), f"{safe_name(name)} {when:%Y-%m-%d %Hh%Mm%Ss}", ext)


def segment_file(name, start):
    when = dt.datetime.fromtimestamp(start)
    where = folder("continua") / safe_name(name) / f"{when:%Y-%m-%d}"
    where.mkdir(parents=True, exist_ok=True)
    return _free_path(where, f"{when:%Hh%Mm%Ss}", "mp4")


def explain(error):
    if isinstance(error, PermissionError):
        return "o Windows não deixou gravar na pasta"
    return getattr(error, "strerror", None) or str(error)


class _Segment:
    def __init__(self, writer, start):
        self.writer, self.start = writer, start
        self.told = start

    @property
    def end(self):
        return self.start + self.writer.seconds

    def due(self, wall):
        other_day = dt.date.fromtimestamp(wall) != dt.date.fromtimestamp(self.start)
        return wall - self.start >= SEGMENT_SECS or other_day


class Recorder:
    def __init__(self, name, notify=lambda: None):
        self.name = name
        self.events = collections.deque()
        self._notify = notify
        self._queue = queue.Queue()
        self._mode = "off"
        self._moving = set()      # o que esta acontecendo: movimento, som
        self._until = 0.0         # segue gravando ate aqui depois do movimento
        self._segment = None
        self._manual = None
        self._manual_path = None  # pedido, esperando o primeiro quadro
        self._codec = None
        self._rate = None
        self._recent = []         # grupos que comecam em quadro-chave; o ultimo cresce
        self._clock = None        # (chegada, pts) do ultimo quadro
        self._first = None
        self._retry_at = 0.0
        self._overflow = False
        self._thread = threading.Thread(target=self._run, name="gravador", daemon=True)
        self._thread.start()

    # ------------------------------------------------ chamado de fora da thread

    def video(self, data, pts, codec, key):
        self._put(("video", data, pts, codec, key, time.monotonic(), time.time()))

    def audio(self, samples, rate):
        self._put(("audio", samples, rate, time.monotonic()))

    def set_mode(self, mode):
        self._queue.put(("mode", mode))

    def motion(self, active, kind="motion"):
        self._queue.put(("motion", active, time.monotonic(), kind))

    def start_manual(self, path):
        self._queue.put(("start", path))

    def stop_manual(self):
        self._queue.put(("stop", ""))

    def gap(self):
        """A conexao caiu e volta sozinha: a gravacao do botao continua."""
        self._queue.put(("gap",))

    def end(self):
        """A conexao foi encerrada: fecha tudo."""
        self._queue.put(("end",))

    def close(self, timeout=8):
        self._queue.put(None)
        self._thread.join(timeout)

    def _put(self, item):
        if self._queue.qsize() > MAX_QUEUE:
            if not self._overflow:
                self._overflow = True
                self._queue.put(("slow",))
            return
        self._overflow = False
        self._queue.put(item)

    # ------------------------------------------------------- dentro da thread

    def _run(self):
        while True:
            item = self._queue.get()
            if item is None:
                self._do_end()
                return
            try:
                getattr(self, "_do_" + item[0])(*item[1:])
            except Exception:  # noqa: BLE001  (gravar nunca pode derrubar o app)
                logging.exception("falha no gravador")

    def _event(self, *event):
        self.events.append(event)
        try:
            self._notify()
        except RuntimeError:
            pass  # a camera ja saiu; quem fecha le os eventos direto

    def _do_video(self, data, pts, codec, key, now, wall):
        if codec != self._codec:
            if self._codec is not None:
                self._do_end("a câmera mudou o formato do vídeo")
            self._codec = codec
        self._clock = (now, pts)
        self._first = self._first or now
        if key:
            self._recent.append([])
        elif not self._recent:
            return  # ainda sem quadro-chave: nada disso abre num player
        self._remember(("video", data, pts, key, wall))
        if key:
            self._forget(wall)
        self._feed_manual(data, pts, key)
        self._feed_segment(data, pts, key, now, wall)

    def _do_audio(self, samples, rate, now):
        self._rate = rate
        if self._clock is None:
            return
        pts = self._clock[1] + (now - self._clock[0]) * 1e6
        if self._recent:
            self._remember(("audio", samples, pts))
        if self._manual:
            self._guard_manual(self._manual.audio, samples, pts)
        if self._segment:
            self._guard_segment(self._segment.writer.audio, samples, pts)

    def _remember(self, item):
        if len(self._recent[-1]) < MAX_RECENT:
            self._recent[-1].append(item)

    def _forget(self, wall):
        """So quem espera movimento precisa de mais que o ultimo grupo."""
        waiting = self._mode == "motion" and self._segment is None
        while len(self._recent) > 1 and not (
                waiting and self._recent[1][0][4] > wall - BEFORE_SECS):
            del self._recent[0]

    def _open(self, path, groups):
        """Arquivo novo, comecando com o que ja estava na memoria."""
        if shutil.disk_usage(path.parent).free < MIN_FREE:
            raise OSError("pouco espaço livre no disco")
        writer = None
        try:
            writer = Mp4Writer(path, self._codec, groups[0][0][1], self._rate)
            for group in groups:
                for item in group:
                    getattr(writer, item[0])(*item[1:4 if item[0] == "video" else 3])
        except _ERRORS:
            if writer is not None:
                self._shut(writer)
            path.unlink(missing_ok=True)  # recem-criado por nos, sem video util
            raise
        return writer

    @staticmethod
    def _shut(writer):
        try:
            writer.close()
        except _ERRORS as e:
            logging.warning("ao fechar %s: %s", writer.path, e)

    # gravacao do botao

    def _do_start(self, path):
        if self._manual is None:
            self._manual_path = path
            if self._recent:
                self._begin_manual()

    def _begin_manual(self):
        path, self._manual_path = self._manual_path, None
        try:
            self._manual = self._open(path, self._recent[-1:])
        except _ERRORS as e:
            self._event("manual_end", None, explain(e))

    def _feed_manual(self, data, pts, key):
        if self._manual_path is not None:
            self._begin_manual()  # o quadro atual ja esta em _recent
        elif self._manual is not None:
            self._guard_manual(self._manual.video, data, pts, key)

    def _guard_manual(self, call, *args):
        try:
            call(*args)
        except _ERRORS as e:
            self._do_stop(explain(e))

    def _do_stop(self, reason=""):
        if self._manual is None and self._manual_path is None:
            return
        writer, self._manual, self._manual_path = self._manual, None, None
        if writer is not None:
            self._shut(writer)
        self._event("manual_end", writer and writer.path, reason)

    # gravacao automatica

    def _do_mode(self, mode):
        self._mode, self._retry_at = mode, 0.0
        if not self._wanted(time.monotonic()):
            self._close_segment()

    def _do_motion(self, active, now, kind="motion"):
        if active:
            self._moving.add(kind)
        elif kind in self._moving:
            self._moving.discard(kind)
            self._until = now + AFTER_SECS

    def _wanted(self, now):
        return self._mode == "always" or (
            self._mode == "motion" and (bool(self._moving) or now < self._until))

    def _feed_segment(self, data, pts, key, now, wall):
        segment = self._segment
        # so corta em quadro-chave: a parte seguinte comeca onde esta termina
        if segment and key and (segment.due(wall) or segment.writer.rate != self._rate
                                or not self._wanted(now)):
            self._close_segment()
        if self._segment:
            self._guard_segment(self._segment.writer.video, data, pts, key)
            if self._segment and self._segment.end - self._segment.told >= GROW_SECS:
                self._tell("segment_grow")
        elif self._wanted(now) and now >= self._retry_at and (
                self._rate or now - self._first > SOUND_WAIT_SECS):
            start = self._recent[0][0][4]
            try:
                writer = self._open(segment_file(self.name, start), self._recent)
            except _ERRORS as e:
                self._retry_at = now + RETRY_SECS
                self._event("segment_failed", explain(e))
                return
            self._segment = _Segment(writer, start)
            self._tell("segment_open")

    def _guard_segment(self, call, *args):
        try:
            call(*args)
        except _ERRORS as e:
            self._close_segment()
            self._retry_at = time.monotonic() + RETRY_SECS
            self._event("segment_failed", explain(e))

    def _tell(self, kind):
        s = self._segment
        s.told = s.end
        try:
            size = s.writer.path.stat().st_size
        except OSError:
            size = 0
        self._event(kind, str(s.writer.path), s.start, s.end, size)

    def _close_segment(self):
        if self._segment is not None:
            self._shut(self._segment.writer)
            self._tell("segment_close")
            self._segment = None

    # conexao

    def _do_gap(self):
        self._close_segment()
        self._recent, self._clock, self._first = [], None, None

    def _do_slow(self):
        self._do_gap()
        self._event("segment_failed", "o disco não está acompanhando")

    def _do_end(self, reason=""):
        self._moving, self._until = set(), 0.0
        self._do_stop(reason)
        self._do_gap()
        self._rate = None
