"""Descobre para onde a camera esta apontando, so pela imagem.

Muitas cameras nao guardam posicoes nem dizem o angulo. Aqui cada imagem vira um
retrato pequeno (64x36) e `offset` acha quanto a camera andou entre dois retratos,
testando todos os deslocamentos. `Map` junta retratos num mapa da sala.
Medidas em larguras e alturas de imagem; x cresce para a direita, y para baixo.
"""

import base64
import binascii
import threading

import numpy as np

W, H = 64, 36
FINE_W, FINE_H = 384, 216  # para medir um salto com precisao de fracao de ponto
LEAST_SLIP = 0.005     # menos que isso e tremor, nao giro
MATCH = 0.7            # em gravacoes reais, lugares diferentes ficaram abaixo de 0,67
OTHER_LIGHT = 0.4      # mesmo lugar com outra luz: so vale quase sem deslocamento
LEAST_W, LEAST_H = 0.35, 0.5  # quanto as duas imagens precisam ter em comum
FLAT = 4.0             # contraste (ao quadrado) abaixo disso e parede lisa
KEY_STEP = 0.12        # distancia entre retratos guardados no mapa
MOST_KEYS = 160
_SIZE = (2 * H, 2 * W)

_seen = np.ones((H, W), np.float32)
_seen[:4, :W // 3 + 1] = 0  # o relogio da camera nao anda com a cena
_fseen = np.fft.rfft2(_seen, _SIZE)
_count = np.maximum(np.fft.irfft2(_fseen.conj() * _fseen, _SIZE), 1)
_rows = np.minimum(np.arange(2 * H), 2 * H - np.arange(2 * H))
_cols = np.minimum(np.arange(2 * W), 2 * W - np.arange(2 * W))
_allowed = (H - _rows >= H * LEAST_H)[:, None] & (W - _cols >= W * LEAST_W)[None]


def _blur(image, n):
    """Media numa janela de 2n+1 pontos, nos dois sentidos."""
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (n + 1, n)
        total = np.cumsum(np.pad(image, pad, mode="edge"), axis=axis, dtype=np.float32)
        size = image.shape[axis]
        ahead = np.take(total, np.arange(2 * n + 1, size + 2 * n + 1), axis=axis)
        image = (ahead - np.take(total, np.arange(size), axis=axis)) / (2 * n + 1)
    return image


class Picture:
    """Retrato de um lugar."""

    def __init__(self, image):
        self.image = image
        self._f = np.fft.rfft2(image, _SIZE)
        self._f2 = np.fft.rfft2(image * image, _SIZE)

    @classmethod
    def of(cls, luma):
        """Do brilho em qualquer tamanho."""
        h, w = luma.shape
        rows, cols = np.arange(H * 4) * h // (H * 4), np.arange(W * 4) * w // (W * 4)
        small = luma[rows][:, cols].astype(np.float32).reshape(H, 4, W, 4).mean(axis=(1, 3))
        small -= _blur(small, 12)  # tira a luz, fica o desenho
        small = (small - small[_seen > 0].mean()) * _seen
        return cls(np.clip(np.round(small), -127, 127).astype(np.float32))

    @property
    def flat(self):
        """Parede lisa ou escuro: nao da para saber onde e."""
        return float((self.image ** 2).sum() / _seen.sum()) < FLAT

    def pack(self):
        return base64.b64encode(self.image.astype(np.int8).tobytes()).decode()

    @classmethod
    def unpack(cls, text):
        """None se o texto estiver estragado."""
        try:
            data = np.frombuffer(base64.b64decode(text, validate=True), np.int8)
        except (binascii.Error, ValueError, TypeError):
            return None
        return cls(data.reshape(H, W).astype(np.float32)) if data.size == W * H else None


def _back(f):
    return np.fft.irfft2(f, _SIZE)


def _scores(a, b):
    """Semelhanca (-1 a 1) para cada deslocamento, contando so a parte em comum."""
    sum_a, sum_b = _back(a._f.conj() * _fseen), _back(_fseen.conj() * b._f)
    var_a = _back(a._f2.conj() * _fseen) - sum_a * sum_a / _count
    var_b = _back(_fseen.conj() * b._f2) - sum_b * sum_b / _count
    least = _count * FLAT
    top = _back(a._f.conj() * b._f) - sum_a * sum_b / _count
    return np.where(_allowed, top / np.sqrt(np.maximum(var_a, least) * np.maximum(var_b, least)), -1)


def _peak(low, mid, high):
    curve = low - 2 * mid + high
    return 0.0 if abs(curve) < 1e-9 else float(np.clip((low - high) / (2 * curve), -0.5, 0.5))


def offset(a, b):
    """(dx, dy, semelhanca): quanto a CAMERA andou de a para b (a cena anda ao contrario)."""
    s = _scores(a, b)
    y, x = (int(v) for v in np.unravel_index(np.argmax(s), s.shape))
    dy = _peak(s[y - 1, x], s[y, x], s[(y + 1) % (2 * H), x])
    dx = _peak(s[y, x - 1], s[y, x], s[y, (x + 1) % (2 * W)])
    return (-((x if x < W else x - 2 * W) + dx) / W, -((y if y < H else y - 2 * H) + dy) / H,
            float(s[y, x]))


def sure(found):
    """A resposta de `offset` vale? Quanto menos ha em comum, mais parecido tem que ser."""
    dx, dy, score = found
    missing = 1 - (1 - abs(dx)) * (1 - abs(dy))
    return score >= MATCH + 0.4 * max(0.0, missing - 0.3)


class Glance:
    """Um quadro visto durante o giro."""

    def __init__(self, luma):
        self.picture = Picture.of(luma)
        h, w = luma.shape
        rows = np.arange(FINE_H * 2) * h // (FINE_H * 2)
        cols = np.arange(FINE_W * 2) * w // (FINE_W * 2)
        self.fine = luma[rows][:, cols].astype(np.float32).reshape(
            FINE_H, 2, FINE_W, 2).mean(axis=(1, 3))


def slip(a, b, reach=3):
    """(dx, dy) que a camera andou entre dois Glance, com erro bem menor que um ponto;
    None se nao andou ou nao da para saber."""
    found = offset(a.picture, b.picture)
    if not sure(found) or max(abs(found[0]), abs(found[1])) < LEAST_SLIP:
        return None
    cx, cy = round(found[0] * FINE_W), round(found[1] * FINE_H)
    top = FINE_H // 10  # o relogio da camera nao anda com a cena
    costs = np.full((2 * reach + 1, 2 * reach + 1), np.inf)
    for i, y in enumerate(range(cy - reach, cy + reach + 1)):
        for j, x in enumerate(range(cx - reach, cx + reach + 1)):
            one = a.fine[top + max(0, y):FINE_H + min(0, y), max(0, x):FINE_W + min(0, x)]
            two = b.fine[top + max(0, -y):FINE_H + min(0, -y), max(0, -x):FINE_W + min(0, -x)]
            costs[i, j] = np.abs(one[::2, ::2] - two[::2, ::2]).mean()
    i, j = (int(v) for v in np.unravel_index(np.argmin(costs), costs.shape))
    if not (0 < i < 2 * reach and 0 < j < 2 * reach):
        return found[:2]  # o palpite estava longe demais para refinar

    def between(low, mid, high):  # o custo cai em V, nao em parabola
        steep = max(low, high) - mid
        return (low - high) / (2 * steep) if steep > 0 else 0.0

    return (float(cx - reach + j + between(costs[i, j - 1], costs[i, j], costs[i, j + 1])) / FINE_W,
            float(cy - reach + i + between(costs[i - 1, j], costs[i, j], costs[i + 1, j])) / FINE_H)


def same_place(a, b):
    """A camera nao se mexeu, mesmo que a luz tenha mudado (dia e noite)?"""
    dx, dy, score = offset(a, b)
    return score >= OTHER_LIGHT and abs(dx) < 0.03 and abs(dy) < 0.05


class Map:
    """Retratos ja vistos e onde a camera estava em cada um."""

    def __init__(self):
        self._lock = threading.Lock()
        self._keys = []  # [(x, y, Picture)]
        self.changed = False

    def __len__(self):
        return len(self._keys)

    def locate(self, picture, near=None):
        """(x, y) ou None. `near` = lugar provavel: so confere os retratos perto dele."""
        with self._lock:
            keys = list(self._keys)
        if near is not None:
            keys = [k for k in keys if abs(k[0] - near[0]) < 0.6 and abs(k[1] - near[1]) < 0.45]
            keys = sorted(keys, key=lambda k: abs(k[0] - near[0]) + abs(k[1] - near[1]))[:5]
        best = None
        for x, y, key in keys:
            dx, dy, score = found = offset(key, picture)
            if sure(found) and (best is None or score > best[2]):
                best = (x + dx, y + dy, score)
        return best and best[:2]

    def learn(self, picture, place):
        """Guarda o retrato se ainda nao ha outro perto deste lugar."""
        with self._lock:
            near = min((max(abs(k[0] - place[0]), abs(k[1] - place[1])) for k in self._keys),
                       default=1.0)
            if near < KEY_STEP or len(self._keys) >= MOST_KEYS or picture.flat:
                return False
            self._keys.append((float(place[0]), float(place[1]), picture))
            self.changed = True
            return True

    def clear(self):
        with self._lock:
            self.changed = bool(self._keys)
            self._keys = []

    def save(self, file):
        with self._lock:
            keys, self.changed = list(self._keys), False
        tmp = file.with_suffix(".tmp.npz")
        np.savez_compressed(
            tmp, xy=np.array([k[:2] for k in keys], np.float32).reshape(-1, 2),
            images=np.array([k[2].image for k in keys], np.int8).reshape(-1, H, W))
        tmp.replace(file)

    def load(self, file):
        """Mapa que faltar ou estiver estragado comeca vazio."""
        try:
            with open(file, "rb") as f, np.load(f) as data:
                xy, images = data["xy"], data["images"]
            if images.shape[1:] != (H, W) or xy.shape != (len(images), 2):
                return
        except Exception:  # noqa: BLE001  (zip cortado da varios erros; o mapa se refaz)
            return
        with self._lock:
            self._keys = [(float(x), float(y), Picture(image.astype(np.float32)))
                          for (x, y), image in zip(xy, images)]
