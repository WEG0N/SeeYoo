"""Camera tapada ou virada: as bordas da cena sumiram ou sairam do lugar.

Olha so ONDE ha bordas, nao o brilho delas, para a luz do dia nao atrapalhar.
"""

import threading

import numpy as np

from .motion import shrink

SAMPLE_SECS = 1.0
LEARN_SAMPLES = 5
SAME = 0.3              # semelhanca minima com a cena conhecida
WAIT_SECS = 8           # diferente por esse tempo = avisar
BACK_SECS = 3
ACCEPT_SECS = 600       # depois disso a cena nova vira a normal
LEAST_EDGE = 1.5        # abaixo disso e ruido, nao borda


def edges(luma):
    """Mapa 0/1 das bordas mais fortes, engrossadas para tolerar um tremor."""
    image = shrink(luma)
    size = np.zeros_like(image)
    size[:, 1:] += np.abs(np.diff(image, axis=1))
    size[1:] += np.abs(np.diff(image, axis=0))
    strong = size > max(float(np.percentile(size, 85)), LEAST_EDGE)
    wide = np.pad(strong, 1)
    return np.maximum.reduce([wide[1 + dy:wide.shape[0] - 1 + dy, 1 + dx:wide.shape[1] - 1 + dx]
                              for dy in (-1, 0, 1) for dx in (-1, 0, 1)]).astype(np.float32)


def likeness(a, b):
    """Correlacao de -1 a 1; 0 quando uma das imagens nao tem borda nenhuma."""
    a, b = a - a.mean(), b - b.mean()
    scale = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum()) / scale if scale > 1e-3 else 0.0


class TamperDetector:
    """feed() roda na thread do video; o resto pode vir de qualquer uma."""

    def __init__(self, on_change):
        self._on_change = on_change  # (comecou: bool, instante)
        self._lock = threading.Lock()
        self._known = None
        self._seen = 0
        self._next = 0.0
        self._pause_until = 0.0
        self._since = None        # desde quando esta diferente (ou, avisado, igual de novo)
        self._began = 0.0
        self.active = False

    def wants(self, now):
        return now >= self._next

    def pause(self, now, seconds=3.0):
        """Foi o proprio SeeYoo que moveu a camera: aprende a cena nova."""
        with self._lock:
            self._pause_until = now + seconds
            self._known = None
        self.finish(now)

    def finish(self, now):
        with self._lock:
            was, self.active, self._since = self.active, False, None
        if was:
            self._on_change(False, now)

    def feed(self, luma, now):
        with self._lock:
            self._next = now + SAMPLE_SECS
            change = self._step(luma, now)
        if change is not None:
            self._on_change(change, now)

    def _step(self, luma, now):
        if now < self._pause_until:
            return None
        current = edges(luma)
        if self._known is None:
            self._known, self._seen = current, 1
            return None
        if self._seen < LEARN_SAMPLES:
            self._seen += 1
            self._known += (current - self._known) / self._seen
            return None
        same = likeness(current, self._known) >= SAME
        if self._seen == LEARN_SAMPLES:  # so vale uma cena que se repete; no escuro e so chiado
            if same:
                self._seen += 1
            else:
                self._known, self._seen = current, 1
            return None
        if same and not self.active:
            self._known += 0.02 * (current - self._known)  # sombras e moveis mudam aos poucos
        if same == self.active:  # voltou ao normal, ou acabou de sair dele
            self._since = self._since or now
        else:
            self._since = None
        if self.active:
            back = self._since is not None and now - self._since >= BACK_SECS
            if back or now - self._began >= ACCEPT_SECS:
                self.active, self._since = False, None
                if not back:
                    self._known, self._seen = current, 1
                return False
        elif self._since is not None and now - self._since >= WAIT_SECS:
            self.active, self._since, self._began = True, None, now
            return True
        return None
