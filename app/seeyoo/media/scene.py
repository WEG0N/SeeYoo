"""Segue quem aparece numa camera e aplica as regras: linha, parado demais, pet.

Coordenadas de 0 a 1 na imagem ja em pe (com a rotacao da camera aplicada).
"""

import math
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from .objects import SIDE, overlap

PACE = 0.5             # segundos entre olhadas quando algo se mexe
KNOWN_PACE = 1.0       # ja sabe quem e, e nao ha linha para vigiar
LAZY_PACE = 3.0        # so ruido ate agora, ou alguem parado
LAZY_AFTER = 20        # olhadas seguidas sem achar nada (cortina, arvore)
FRESH_SECS = 5         # depois de um sossego, volta a olhar com vontade
LEAST_VIEW = 0.45      # menor pedaco da imagem que vai para o modelo
SURE = 0.8             # com esta certeza uma olhada basta; senao, duas
MOVED = 0.08           # fracao da caixa que precisa ter mudado
FORGET_SECS = 120      # sem ver por esse tempo, quem voltar e novo
HIDDEN_SECS = 15       # sumido por mais que isso, a conta de parado recomeca
GONE_SECS = 30         # olhou e nao estava mais la
LINE_MARGIN = 0.015    # distancia da linha para ter certeza do lado
VISIT_SECS = 2         # tempo na area do pet para contar
LEAVE_SECS = 60        # tempo fora para a visita acabar


def turn(x, y, degrees):
    """Gira um ponto junto com a imagem, no sentido do relogio."""
    return {90: (1 - y, x), 180: (1 - x, 1 - y), 270: (y, 1 - x)}.get(degrees, (x, y))


def turn_box(box, degrees):
    (a, b), (c, d) = turn(box[0], box[1], degrees), turn(box[2], box[3], degrees)
    return min(a, c), min(b, d), max(a, c), max(b, d)


def _side(line, p):
    """Distancia com sinal ate a reta; positivo = lado direito de quem vai de A a B."""
    ax, ay, bx, by = line
    size = math.hypot(bx - ax, by - ay) or 1
    return ((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) / size


def crossed(line, before, after):
    """0 = nao cruzou; 1 ou -1 = para que lado."""
    a, b = _side(line, before), _side(line, after)
    if a * b >= 0:
        return 0
    path = (*before, *after)
    if _side(path, line[:2]) * _side(path, line[2:]) > 0:  # passou fora das pontas
        return 0
    return 1 if b > 0 else -1


def busiest(mask, reach=0.2):
    """Caixa em volta do maior foco de movimento; pontos soltos longe dele nao contam."""
    h, w = mask.shape
    sums = np.pad(mask.astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    a, b = h // 6, w // 6
    near = sums[a:, b:] - sums[:-a, b:] - sums[a:, :-b] + sums[:-a, :-b]
    y, x = np.unravel_index(near.argmax(), near.shape)
    ys, xs = np.nonzero(mask[y:y + a, x:x + b])
    cy, cx = y + ys.mean(), x + xs.mean()
    ys, xs = np.nonzero(mask)
    close = (np.abs(ys - cy) < reach * h) & (np.abs(xs - cx) < reach * w)
    ys, xs = ys[close], xs[close]
    return xs.min() / w, ys.min() / h, (xs.max() + 1) / w, (ys.max() + 1) / h


@dataclass
class Rules:
    line: tuple = ()          # (x0, y0, x1, y1) na imagem original
    one_way: bool = False     # so para a direita de quem vai do inicio ao fim da linha
    line_all: bool = False    # animal e veiculo tambem contam
    loiter_secs: float = 0
    zones: tuple = ()         # ((nome, (x0, y0, x1, y1)), ...)


@dataclass
class Track:
    kind: str
    box: tuple
    seen: float
    hits: int = 0
    best: float = 0.0
    moved: bool = False
    known: bool = False       # ja foi anunciado
    sure_point: tuple = None  # ultimo lugar longe da linha
    anchor: tuple = None
    since: float = 0.0
    told: bool = False        # ja avisou que esta parado

    @property
    def foot(self):
        return (self.box[0] + self.box[2]) / 2, self.box[3]


@dataclass
class Visit:
    since: float = None
    last: float = 0.0
    open: bool = False


@dataclass
class _Look:
    now: float
    mask: np.ndarray
    view: tuple
    tracks: list = field(default_factory=list)


class SceneWatcher:
    """offer() roda na thread do video; as respostas, na do reconhecedor.

    report(tipo, novo, instante, detalhe): tipo person, animal, vehicle, line,
    loiter, pet ou pet_end.
    """

    def __init__(self, recognizer, report, rules=None, rotation=0):
        self._recognizer = recognizer
        self._report = report
        self.on_spot = None  # (tipo, caixa em pe, instante) de quem se mexe
        self._expected = {}  # tipo -> ate quando ja se sabia dele, apesar de a camera girar
        self._lock = threading.RLock()
        self._tracks = []
        self._visits = {}
        self._busy = False
        self._last = -math.inf
        self._empty = 0
        self._round = 0  # respostas de antes de uma mudanca nao valem
        self.configure(rules or Rules(), rotation)

    def configure(self, rules, rotation):
        with self._lock:
            self._rotation = rotation
            line = rules.line and (*turn(*rules.line[:2], rotation), *turn(*rules.line[2:], rotation))
            self._rules = Rules(tuple(line), rules.one_way, rules.line_all, rules.loiter_secs,
                                tuple((n, turn_box(b, rotation)) for n, b in rules.zones))
            for track in self._tracks:
                track.sure_point = None
            self._send(self._close_visits(keep={n for n, _ in self._rules.zones}))

    def reset(self):
        """A camera girou ou a conexao caiu: ninguem esta mais onde estava."""
        self._recognizer.forget(self)
        with self._lock:
            self._round += 1
            self._busy = False
            self._tracks = []
            self._send(self._close_visits())

    def expect(self, kind, now, secs=60):
        """A camera gira atras de alguem ja anunciado: reencontrar nao e novidade."""
        with self._lock:
            self._expected[kind] = now + secs

    # ------------------------------------------------------------ quando olhar

    def offer(self, frame, now, mask):
        """mask: onde mexeu (matriz 72x128 da imagem original) ou None."""
        with self._lock:
            self._send(self._leave(now))
            look = self._plan(now, mask)
            turned, number = self._rotation, self._round
        if look is None:
            return

        def prepare():
            return cut(frame, look.view, turned)

        def answer(found):
            with self._lock:
                if number != self._round:
                    return
                self._busy = False
                if found is not None and turned == self._rotation:
                    self._send(self._update(found, look))

        if not self._recognizer.ask(self, prepare, answer):
            with self._lock:
                self._busy = False

    def _plan(self, now, mask):
        if self._busy:
            return None
        staying = self._staying(now)
        if now - self._last > FRESH_SECS:
            self._empty = 0
        lazy = mask is None or (self._empty >= LAZY_AFTER and not staying)
        known = not self._rules.line and any(t.known and now - t.seen < 3 for t in self._tracks)
        pace = LAZY_PACE if lazy else KNOWN_PACE if known else PACE
        if (mask is None and not staying) or now - self._last < pace:
            return None
        if mask is not None:
            mask = np.rot90(mask, -self._rotation // 90)
        self._last, self._busy = now, True
        return _Look(now, mask, self._view(mask, now))

    def _staying(self, now):
        """Caixas de quem precisa ser visto mesmo sem se mexer."""
        boxes = [t.box for t in self._tracks if t.kind == "person" and t.known
                 and self._rules.loiter_secs and now - t.seen < GONE_SECS]
        return boxes + [b for n, b in self._rules.zones if n in self._visits]

    def _view(self, mask, now):
        """O pedaco que importa, com folga: mais detalhe em quem esta longe."""
        if self._empty % 3 == 2:  # de perto nao achou: tenta a imagem inteira
            return 0.0, 0.0, 1.0, 1.0
        boxes = self._staying(now) + [t.box for t in self._tracks if now - t.seen < 3]
        if mask is not None:
            boxes.append(busiest(mask))
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        side = min(1.0, max(LEAST_VIEW, 1.6 * (x1 - x0), 1.6 * (y1 - y0)))
        left = min(max((x0 + x1 - side) / 2, 0.0), 1 - side)
        top = min(max((y0 + y1 - side) / 2, 0.0), 1 - side)
        return float(left), float(top), float(left + side), float(top + side)

    # ------------------------------------------------------------ quem e quem

    def _update(self, found, look):
        now, (left, top, right, _) = look.now, look.view
        side = right - left
        found = [(kind, score, (left + b[0] * side, top + b[1] * side,
                                left + b[2] * side, top + b[3] * side)) for kind, score, b in found]
        out, free = [], [t for t in self._tracks if now - t.seen < FORGET_SECS]
        self._tracks = list(free)
        for kind, score, box in sorted(found, key=lambda f: -f[1]):
            track = self._match(kind, box, free)
            if track is None:
                track = Track(kind, box, now)
                self._tracks.append(track)
            else:
                free.remove(track)
            if now - track.seen > HIDDEN_SECS:
                track.anchor = None  # sumiu e voltou: nao ficou parado esse tempo todo
            track.box, track.seen = box, now
            track.hits += 1
            track.best = max(track.best, score)
            track.moved = track.moved or _moved(look.mask, box)
            look.tracks.append(track)
        self._tracks = [t for t in self._tracks if now - t.seen < GONE_SECS
                        or not overlap(t.box, look.view)]
        for track in look.tracks:
            if not track.moved or (track.hits < 2 and track.best < SURE):
                continue
            new, track.known = not track.known, True
            if self.on_spot is not None and look.mask is not None:
                self.on_spot(track.kind, track.box, now)
            new = new and now >= self._expected.get(track.kind, 0)
            if new or look.mask is not None:
                out.append((track.kind, new, now, ""))
            out += self._line(track, now) + self._loiter(track, now)
        out += self._zones(look.tracks, now)
        self._empty = 0 if any(t.moved for t in look.tracks) else self._empty + 1
        return out

    @staticmethod
    def _match(kind, box, tracks):
        best, limit = None, 1.0
        for track in tracks:
            if track.kind != kind:
                continue
            a, b = track.box, box
            distance = math.hypot((a[0] + a[2] - b[0] - b[2]) / 2, (a[1] + a[3] - b[1] - b[3]) / 2)
            reach = 0.15 + 0.5 * max(b[2] - b[0], b[3] - b[1])
            if distance / reach < limit:
                best, limit = track, distance / reach
        return best

    # ----------------------------------------------------------------- regras

    def _line(self, track, now):
        rules = self._rules
        if not rules.line or (track.kind != "person" and not rules.line_all):
            return []
        foot = track.foot
        if abs(_side(rules.line, foot)) < LINE_MARGIN:
            return []  # em cima da linha: espera decidir
        before, track.sure_point = track.sure_point, foot
        way = crossed(rules.line, before, foot) if before else 0
        if not way or (rules.one_way and way < 0):
            return []
        return [("line", True, now, track.kind)]

    def _loiter(self, track, now):
        secs = self._rules.loiter_secs
        if not secs or track.kind != "person":
            return []
        x, y = (track.box[0] + track.box[2]) / 2, (track.box[1] + track.box[3]) / 2
        reach = 0.07 + 0.25 * (track.box[2] - track.box[0])
        if track.anchor is None or math.hypot(x - track.anchor[0], y - track.anchor[1]) > reach:
            track.anchor, track.since, track.told = (x, y), now, False
        if track.told or now - track.since < secs:
            return []
        track.told = True
        return [("loiter", True, now, "")]

    def _zones(self, tracks, now):
        out = []
        pets = [t for t in tracks if t.kind == "animal" and (t.known or t.moved)]
        for name, box in self._rules.zones:
            inside = any(box[0] <= (t.box[0] + t.box[2]) / 2 <= box[2]
                         and box[1] <= (t.box[1] + t.box[3]) / 2 <= box[3] for t in pets)
            if not inside:
                continue
            visit = self._visits.setdefault(name, Visit(since=now))
            visit.last = now
            if not visit.open and now - visit.since >= VISIT_SECS:
                visit.open = True
                out.append(("pet", True, visit.since, name))
        return out

    def _leave(self, now):
        out = []
        for name, visit in list(self._visits.items()):
            if now - visit.last > (LEAVE_SECS if visit.open else 3 * LAZY_PACE):
                del self._visits[name]
                if visit.open:
                    out.append(("pet_end", False, visit.last, name))
        return out

    def _close_visits(self, keep=()):
        out = [("pet_end", False, v.last, n) for n, v in self._visits.items()
               if v.open and n not in keep]
        self._visits = {n: v for n, v in self._visits.items() if n in keep}
        return out

    def _send(self, reports):
        for kind, new, when, detail in reports:
            self._report(kind, new, time.time() - (time.monotonic() - when), detail)


def _moved(mask, box):
    """A propria coisa se mexeu? Foto na parede e roupa na mesa nao."""
    if mask is None:
        return False
    h, w = mask.shape
    part = mask[int(box[1] * h):math.ceil(box[3] * h), int(box[0] * w):math.ceil(box[2] * w)]
    return part.size > 0 and float(part.mean()) >= MOVED


def cut(frame, view, rotation):
    """Pedaco do av.VideoFrame, em pe, no tamanho que o modelo espera."""
    import av

    if view == (0.0, 0.0, 1.0, 1.0):
        image = frame.reformat(width=SIDE, height=SIDE, format="rgb24").to_ndarray()
    else:
        x0, y0, x1, y1 = turn_box(view, (360 - rotation) % 360)
        whole = frame.to_ndarray(format="rgb24")
        h, w = whole.shape[:2]
        part = np.ascontiguousarray(whole[int(y0 * h):round(y1 * h), int(x0 * w):round(x1 * w)])
        image = av.VideoFrame.from_ndarray(part, format="rgb24").reformat(
            width=SIDE, height=SIDE).to_ndarray()
    return np.ascontiguousarray(np.rot90(image, -rotation // 90))
