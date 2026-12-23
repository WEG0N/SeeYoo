"""Historico da gravacao automatica (SQLite) e limite de espaco.

So apaga arquivos que a propria gravacao automatica criou, que estao no
historico e que a pessoa nao protegeu. Fotos e gravacoes feitas pelo botao nunca entram aqui.
"""

import datetime as dt
import logging
import shutil
import sqlite3
import time
from pathlib import Path

import av

EVENT_DAYS = 90
KEEP_FREE = 3_000_000_000  # comeca a apagar as antigas antes de faltar disco

_SCHEMA = """
CREATE TABLE IF NOT EXISTS segments (
    path TEXT PRIMARY KEY, camera TEXT NOT NULL,
    start REAL NOT NULL, end REAL NOT NULL,
    size INTEGER NOT NULL, open INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS by_time ON segments (camera, start);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, camera TEXT NOT NULL,
    start REAL NOT NULL, end REAL NOT NULL);
CREATE INDEX IF NOT EXISTS events_by_time ON events (camera, start);
"""


def _touches(cells, area):
    return len(cells) == len(area) and int(cells, 2) & int(area, 2) != 0


def day_bounds(day):
    """(inicio, fim) de um dia 'AAAA-MM-DD' no horario local."""
    first = dt.datetime.combine(dt.date.fromisoformat(day), dt.time())
    return first.timestamp(), (first + dt.timedelta(days=1)).timestamp()


class History:
    def __init__(self, file):
        self.problem = ""
        file.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._db = self._connect(file)
        except sqlite3.DatabaseError:
            # os videos continuam na pasta; so o indice recomeca
            file.replace(file.with_suffix(".corrompido.db"))
            self._db = self._connect(file)
            self.problem = ("O histórico estava danificado e recomeçou. "
                            "Os vídeos continuam na pasta Vídeos.")
        self._recover()
        self.photos = file.parent / "eventos"
        self._db.execute("DELETE FROM events WHERE end < ?",
                         (time.time() - EVENT_DAYS * 86400,))
        self._drop_photos()

    def _drop_photos(self):
        """Foto de evento que saiu do historico sai junto."""
        self.photos.mkdir(exist_ok=True)
        known = {f"{row[0]}.jpg" for row in self._db.execute("SELECT id FROM events")}
        for file in self.photos.glob("*.jpg"):
            if file.stem.isdigit() and file.name not in known:
                try:
                    file.unlink()
                except OSError as e:
                    logging.warning("não apaguei %s: %s", file, e)

    def photo(self, event):
        return self.photos / f"{event}.jpg"

    @staticmethod
    def _connect(file):
        db = sqlite3.connect(file, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(_SCHEMA)
            for table, column in (("segments", "protected INTEGER NOT NULL DEFAULT 0"),
                                  ("events", "cells TEXT NOT NULL DEFAULT ''"),
                                  ("events", "kind TEXT NOT NULL DEFAULT 'motion'"),
                                  ("events", "note TEXT NOT NULL DEFAULT ''")):
                names = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
                if column.split()[0] not in names:  # historico da versao anterior
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        except sqlite3.DatabaseError:
            db.close()
            raise
        return db

    def close(self):
        self._db.close()

    def _recover(self):
        """O app caiu gravando: mede o que ficou no arquivo."""
        for path, start in self._db.execute(
                "SELECT path, start FROM segments WHERE open").fetchall():
            try:
                with av.open(path) as f:
                    seconds = (f.duration or 0) / 1e6
                size = Path(path).stat().st_size
            except (OSError, av.error.FFmpegError):
                seconds = size = 0
            if seconds > 0:
                self._db.execute("UPDATE segments SET open=0, end=?, size=? WHERE path=?",
                                 (start + seconds, size, path))
            else:
                self._db.execute("DELETE FROM segments WHERE path=?", (path,))

    def save(self, camera, path, start, end, size, is_open):
        self._db.execute(
            "INSERT INTO segments (path, camera, start, end, size, open) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT (path) DO UPDATE SET start=excluded.start, end=excluded.end, "
            "size=excluded.size, open=excluded.open",
            (path, camera, start, end, size, int(is_open)))

    def protect(self, camera, start, end, on):
        """Marca as partes que tocam o intervalo. Devolve quantas."""
        return self._db.execute(
            "UPDATE segments SET protected=? WHERE camera=? AND end>? AND start<?",
            (int(on), camera, start, end)).rowcount

    def segments(self, camera, day):
        first, last = day_bounds(day)
        return self._db.execute(
            "SELECT path, start, end, protected FROM segments "
            "WHERE camera=? AND end>? AND start<? "
            "ORDER BY start", (camera, first, last)).fetchall()

    def parts(self, camera, day):
        """[(numero, inicio, fim)] do dia, para quem nao pode ver o caminho do arquivo."""
        first, last = day_bounds(day)
        return self._db.execute(
            "SELECT rowid, start, end FROM segments WHERE camera=? AND end>? AND start<? "
            "ORDER BY start", (camera, first, last)).fetchall()

    def part_at(self, camera, when):
        """(numero, inicio) da gravacao deste instante, ou None."""
        return self._db.execute(
            "SELECT rowid, start FROM segments WHERE camera=? AND start<=? AND (open OR end>=?) "
            "ORDER BY start DESC LIMIT 1", (camera, when, when)).fetchone()

    def part_file(self, number):
        row = self._db.execute("SELECT path FROM segments WHERE rowid=?", (number,)).fetchone()
        return row and row[0]

    def days(self, camera):
        """Dias com gravacao, do mais antigo ao mais novo."""
        rows = self._db.execute("SELECT start, end FROM segments WHERE camera=?", (camera,))
        return sorted({dt.date.fromtimestamp(t).isoformat() for row in rows for t in row})

    def covers(self, camera, when):
        """Ha gravacao desse instante? A parte em andamento ainda esta crescendo."""
        return self._db.execute(
            "SELECT 1 FROM segments WHERE camera=? AND start<=? AND (open OR end>=?)",
            (camera, when, when)).fetchone() is not None

    def begin_event(self, camera, start, kind="motion", note=""):
        event = self._db.execute(
            "INSERT INTO events (camera, start, end, kind, note) VALUES (?,?,?,?,?)",
            (camera, start, start, kind, note)).lastrowid
        self.photo(event).unlink(missing_ok=True)  # numero reaproveitado: a foto antiga nao vale
        return event

    def set_kind(self, event, kind):
        self._db.execute("UPDATE events SET kind=? WHERE id=?", (kind, event))

    def end_event(self, event, end, cells=""):
        self._db.execute("UPDATE events SET end=?, cells=? WHERE id=?", (end, cells, event))

    def events(self, camera, day):
        first, last = day_bounds(day)
        return self._db.execute(
            "SELECT start, end, kind FROM events "
            "WHERE camera=? AND end>=? AND start<? ORDER BY start",
            (camera, first, last)).fetchall()

    def latest_events(self, limit, kind="", camera="", area=""):
        """(id, camera, tipo, inicio, fim, ha gravacao, nota), do mais novo ao mais antigo.

        area = quadradinhos '0110...' (media/motion.py): so o que mexeu em algum deles.
        """
        if area:
            self._db.create_function("touches", 2, _touches, deterministic=True)
        return self._db.execute(
            "SELECT id, camera, kind, start, end, EXISTS ("
            "  SELECT 1 FROM segments s WHERE s.camera=e.camera AND s.start<=e.start "
            "  AND (s.open OR s.end>=e.start)), note "
            "FROM events e WHERE (?='' OR kind=?) AND (?='' OR camera=?) "
            + ("AND touches(cells, ?) " if area else "") +
            "ORDER BY start DESC LIMIT ?",
            (kind, kind, camera, camera, *([area] if area else []), limit)).fetchall()

    def day_events(self, camera, day):
        """(id, tipo, inicio, nota, ha gravacao) do que comecou neste dia."""
        first, last = day_bounds(day)
        return self._db.execute(
            "SELECT id, kind, start, note, EXISTS ("
            "  SELECT 1 FROM segments s WHERE s.camera=e.camera AND s.start<=e.start "
            "  AND (s.open OR s.end>=e.start)) "
            "FROM events e WHERE camera=? AND start>=? AND start<? ORDER BY start",
            (camera, first, last)).fetchall()

    def event_days(self):
        rows = self._db.execute("SELECT start FROM events")
        return sorted({dt.date.fromtimestamp(row[0]).isoformat() for row in rows})

    def recorded_secs(self, camera, day):
        first, last = day_bounds(day)
        return self._db.execute(
            "SELECT COALESCE(SUM(MIN(end, ?) - MAX(start, ?)), 0) FROM segments "
            "WHERE camera=? AND end>? AND start<?", (last, first, camera, first, last)).fetchone()[0]

    def visits(self, camera, day):
        """[(area do pet, quantas vezes, inicio da ultima)] do dia."""
        first, last = day_bounds(day)
        return self._db.execute(
            "SELECT note, COUNT(*), MAX(start) FROM events WHERE kind='pet' AND camera=? "
            "AND start>=? AND start<? GROUP BY note ORDER BY note", (camera, first, last)).fetchall()

    def total(self, protected=False):
        """Bytes que contam no limite, ou os protegidos, que nao contam."""
        return self._db.execute("SELECT COALESCE(SUM(size), 0) FROM segments WHERE protected=?",
                                (int(protected),)).fetchone()[0]

    def daily_rate(self):
        """Bytes por dia de uma camera gravando o tempo todo, pelo que ja existe."""
        size, secs = self._db.execute(
            "SELECT COALESCE(SUM(size), 0), COALESCE(SUM(end-start), 0) FROM segments").fetchone()
        return size / secs * 86400 if secs > 600 else 0

    def calendar_rate(self):
        """Bytes por dia corrido: serve para quem grava so com movimento."""
        size, first, last = self._db.execute(
            "SELECT SUM(size), MIN(start), MAX(end) FROM segments").fetchone()
        return size / (last - first) * 86400 if size and last - first > 86400 else 0

    def prune(self, limit):
        """Apaga as partes mais antigas ate caber no limite. Devolve quantas."""
        total, removed = self.total(), 0
        for path, size in self._db.execute(
                "SELECT path, size FROM segments WHERE NOT open AND NOT protected "
                "ORDER BY start").fetchall():
            file = Path(path)
            if total <= limit and not self._disk_low(file):
                break
            try:
                file.unlink(missing_ok=True)
            except OSError as e:  # aberto num player: fica para a proxima vez
                logging.warning("não apaguei %s: %s", path, e)
                continue
            self._db.execute("DELETE FROM segments WHERE path=?", (path,))
            total -= size
            removed += 1
            for parent in (file.parent, file.parent.parent):  # dia e camera, se vazias
                try:
                    parent.rmdir()
                except OSError:
                    break
        return removed

    def forget_missing(self, camera, day):
        """Tira do historico o que a pessoa apagou pelo Explorador."""
        for path, *_ in self.segments(camera, day):
            if not Path(path).exists():
                self._db.execute("DELETE FROM segments WHERE path=?", (path,))

    @staticmethod
    def _disk_low(file):
        try:
            return shutil.disk_usage(file.anchor).free < KEEP_FREE
        except OSError:
            return False
