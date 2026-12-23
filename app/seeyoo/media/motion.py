"""Deteccao de movimento no proprio computador; nenhuma imagem sai daqui.

Compara o brilho de cada pedacinho da imagem com um fundo que se atualiza aos
poucos. Mudanca de luz, troca dia/noite e a camera girando nao contam.
"""

import threading

import numpy as np

COLS, ROWS = 16, 9        # quadradinhos que a pessoa pode ignorar
_W, _H, _POOL = 128, 72, 3
SAMPLE_SECS = 0.25
QUIET_SECS = 6            # sem movimento por esse tempo = acabou
WARM_UP_SECS = 3
LEAST_HINT = 6            # pontos mudados que ja valem uma olhada do reconhecedor
SCENE_CHANGE = 0.5        # metade da imagem mudou de uma vez: nao e uma pessoa

# (diferenca minima de brilho, fracao minima da imagem)
LEVELS = {"baixa": (22, 0.012), "media": (15, 0.005), "alta": (10, 0.002)}
DEFAULT_LEVEL = "media"


def parse_ignored(text):
    """'0110...' (linha por linha) -> matriz de areas ignoradas."""
    bits = [c == "1" for c in text] if len(text) == COLS * ROWS else [False] * COLS * ROWS
    return np.array(bits, bool).reshape(ROWS, COLS)


def shrink(luma):
    """Reduz para 128x72 tirando a media de 9 pontos, o que corta o ruido."""
    h, w = luma.shape
    rows = np.arange(_H * _POOL) * h // (_H * _POOL)
    cols = np.arange(_W * _POOL) * w // (_W * _POOL)
    points = luma[rows][:, cols].astype(np.float32)
    return points.reshape(_H, _POOL, _W, _POOL).mean(axis=(1, 3))


def _clusters(changed):
    """So conta ponto com vizinhos mudados: ruido solto e o relogio somem."""
    padded = np.pad(changed.astype(np.int8), 1)
    around = sum(padded[1 + dy:_H + 1 + dy, 1 + dx:_W + 1 + dx]
                 for dy in (-1, 0, 1) for dx in (-1, 0, 1))
    return changed & (around >= 5)


class MotionDetector:
    """feed() roda na thread do video; o resto pode vir de qualquer uma."""

    def __init__(self, on_change, level=DEFAULT_LEVEL, ignored=""):
        self._on_change = on_change  # (comecou: bool, instante, quadradinhos)
        self._touched = np.zeros((ROWS, COLS), bool)  # onde mexeu neste evento
        self._lock = threading.Lock()
        self._background = None
        self._ready_at = 0.0
        self._next = 0.0
        self._hits = 0
        self._last_motion = 0.0
        self._pause_until = 0.0
        self.active = False
        self.mask = None  # onde mexeu na ultima amostra, mesmo que pouco
        self.configure(level, ignored)

    def configure(self, level, ignored):
        with self._lock:
            self._contrast, self._area = LEVELS.get(level, LEVELS[DEFAULT_LEVEL])
            watched = ~np.kron(parse_ignored(ignored), np.ones((_H // ROWS, _W // COLS), bool))
            self._watched = watched
            self._watched_count = int(watched.sum())

    def pause(self, now, seconds=3.0):
        """A camera esta sendo movida: espera parar e aprende o fundo de novo."""
        with self._lock:
            self._pause_until = now + seconds
            self._background = None

    def wants(self, now):
        return now >= self._next

    def feed(self, luma, now):
        with self._lock:
            self._next = now + SAMPLE_SECS
            change = self._step(luma, now)
            cells = self._cells()
        if change is not None:
            self._on_change(change, now, cells)

    def begin(self, now):
        """Reconheceram alguem antes de o movimento bastar."""
        with self._lock:
            was, self.active, self._last_motion = self.active, True, now
            cells = self._cells()
        if not was:
            self._on_change(True, now, cells)

    def finish(self, now):
        """A conexao acabou: nao deixa um evento aberto."""
        with self._lock:
            was, self.active, self._background = self.active, False, None
            cells = self._cells()
        if was:
            self._on_change(False, now, cells)

    def cells(self):
        with self._lock:
            return self._cells()

    def _cells(self):
        return "".join("1" if c else "0" for c in self._touched.flat)

    def _step(self, luma, now):
        self.mask = None
        moving = now >= self._pause_until and self._moving(luma, now)
        if moving:
            self._hits += 1
            if self._hits >= 2:  # duas amostras seguidas, para nao valer um piscar
                self._last_motion = now
                if not self.active:
                    self.active = True
                    return True
        else:
            self._hits = 0
            if not self.active:
                self._touched[:] = False
            if self.active and now - self._last_motion > QUIET_SECS:
                self.active = False
                return False
        return None

    def _learn(self, image, now):
        self._background = image
        self._ready_at = now + WARM_UP_SECS

    def _moving(self, luma, now):
        image = shrink(luma)
        if self._background is None:
            self._learn(image, now)
            return False
        diff = image - self._background
        diff -= np.median(diff)  # a luz do comodo mudou por igual
        size = np.abs(diff)
        limit = max(self._contrast, 6 * float(np.median(size)))  # noite = mais ruido
        changed = size > limit
        if changed.mean() > SCENE_CHANGE:
            self._learn(image, now)
            return False
        # onde ha movimento o fundo aprende devagar, senao a pessoa vira fundo
        self._background += np.where(changed, 0.015, 0.1).astype(np.float32) * (
            image - self._background)
        if now < self._ready_at or not self._watched_count:
            return False
        found = _clusters(changed & self._watched)
        if found.sum() >= LEAST_HINT:
            self.mask = found
        if found.sum() <= self._area * _W * _H:
            return False
        self._touched |= found.reshape(ROWS, _H // ROWS, COLS, _W // COLS).any(axis=(1, 3))
        return True
