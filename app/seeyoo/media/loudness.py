"""Som alto: compara cada decimo de segundo com o barulho normal do ambiente.

Nao reconhece o que e o som. Barulho que continua (musica, aspirador) vira o
normal depois de uns 15 segundos, e o aviso termina.
"""

import collections
import threading

import numpy as np

BLOCKS_PER_SEC = 10
USUAL_BLOCKS = 300        # 30 s para saber o que e normal
WARM_UP_BLOCKS = 50
QUIET_SECS = 5
FLOOR = -90.0

# (dB acima do normal, dB minimos em relacao ao maximo do microfone)
LEVELS = {"baixa": (25, -18), "media": (18, -26), "alta": (12, -34)}
DEFAULT_LEVEL = "media"


def decibels(block):
    x = block.astype(np.float32)
    power = float(np.mean((x - x.mean()) ** 2)) / 32768 ** 2
    return max(FLOOR, 10 * np.log10(power + 1e-12))


class LoudnessDetector:
    """feed() roda na thread da rede; o resto pode vir de qualquer uma."""

    def __init__(self, on_change, level=DEFAULT_LEVEL):
        self._on_change = on_change  # (comecou: bool, instante)
        self._lock = threading.Lock()
        self._usual = collections.deque(maxlen=USUAL_BLOCKS)
        self._pending = np.zeros(0, np.int16)
        self._hits = 0
        self._last = 0.0
        self.active = False
        self.configure(level)

    def configure(self, level):
        with self._lock:
            self._above, self._least = LEVELS.get(level, LEVELS[DEFAULT_LEVEL])

    def feed(self, samples, rate, now):
        changes = []
        with self._lock:
            size = rate // BLOCKS_PER_SEC
            data = np.concatenate([self._pending, samples])
            count = len(data) // size
            for i in range(count):
                change = self._step(decibels(data[i * size:(i + 1) * size]), now)
                if change is not None:
                    changes.append(change)
            self._pending = data[count * size:]
        for change in changes:
            self._on_change(change, now)

    def finish(self, now):
        """A conexao acabou: nao deixa um evento aberto."""
        with self._lock:
            was, self.active, self._hits = self.active, False, 0
            self._pending = self._pending[:0]
        if was:
            self._on_change(False, now)

    def _step(self, level, now):
        ready = len(self._usual) >= WARM_UP_BLOCKS
        usual = float(np.median(self._usual)) if ready else 0.0
        self._usual.append(level)
        if ready and level > self._least and level > usual + self._above:
            self._hits += 1
            if self._hits >= 2:  # um estalo de um decimo de segundo nao conta
                self._last = now
                if not self.active:
                    self.active = True
                    return True
        else:
            self._hits = 0
            if self.active and now - self._last > QUIET_SECS:
                self.active = False
                return False
        return None
