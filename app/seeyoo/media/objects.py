"""Reconhece pessoa, animal e veiculo no proprio computador (modelo D-FINE Small).

Uma thread so atende todas as cameras e olha sempre o pedido mais novo de cada
uma. O modelo so vai para a memoria no primeiro pedido.
"""

import logging
import threading
from pathlib import Path

import numpy as np

MODEL = Path(__file__).resolve().parents[1] / "assets" / "modelos" / "dfine-small.onnx"
SIDE = 640
THREADS = 3
SCORE = 0.5
# numeros das classes COCO. Gato e cachorro se confundem: somam como "animal"
GROUPS = {"person": (0,), "animal": tuple(range(14, 24)), "vehicle": (1, 2, 3, 5, 7)}


def overlap(a, b):
    """Area em comum dividida pela area da menor caixa."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / smaller if smaller > 0 else 0.0


def read_output(logits, boxes):
    """Saida do modelo -> [(grupo, certeza, (x0, y0, x1, y1))], de 0 a 1."""
    scores = 1 / (1 + np.exp(-logits))
    found = []
    for group, classes in GROUPS.items():
        part = scores[:, classes]
        part = np.where(part > 0.15, part, 0)
        sure = 1 - np.prod(1 - part, axis=1)
        kept = []
        for i in np.argsort(-sure):
            if sure[i] < SCORE:
                break
            cx, cy, w, h = (float(v) for v in boxes[i])
            box = (max(0.0, cx - w / 2), max(0.0, cy - h / 2),
                   min(1.0, cx + w / 2), min(1.0, cy + h / 2))
            if all(overlap(box, other) < 0.7 for other in kept):  # o modelo repete caixas
                kept.append(box)
                found.append((group, float(sure[i]), box))
    return found


class Recognizer:
    def __init__(self, model=MODEL):
        self._model = model
        self._session = None
        self._jobs = {}  # quem pediu -> (preparar imagem, entregar resposta)
        self._cv = threading.Condition()
        self._thread = None
        self._running = True
        self.problem = "" if model.is_file() else "falta o arquivo do modelo"

    def ask(self, owner, prepare, answer):
        """prepare() -> imagem RGB; answer(lista) roda na thread do reconhecedor."""
        with self._cv:
            if not self._running or self.problem:
                return False
            self._jobs[owner] = (prepare, answer)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="reconhecer", daemon=True)
                self._thread.start()
            self._cv.notify()
        return True

    def forget(self, owner):
        with self._cv:
            self._jobs.pop(owner, None)

    def close(self):
        with self._cv:
            self._running = False
            self._jobs.clear()
            self._cv.notify()
            thread = self._thread
        if thread is not None:
            thread.join(5)

    def _load(self):
        import onnxruntime as ort  # so quem usa paga a memoria

        options = ort.SessionOptions()
        options.intra_op_num_threads = THREADS
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self._session = ort.InferenceSession(str(self._model), options,
                                             providers=["CPUExecutionProvider"])

    def detect(self, image):
        """image: matriz RGB 640x640 (uint8)."""
        if self._session is None:
            self._load()
        data = image.transpose(2, 0, 1)[None].astype(np.float32) / 255
        logits, boxes = self._session.run(["logits", "pred_boxes"], {"pixel_values": data})
        return read_output(logits[0], boxes[0])

    def _run(self):
        try:
            self._load()
        except Exception as e:  # noqa: BLE001  (o app segue sem reconhecer)
            logging.exception("reconhecimento indisponível")
            with self._cv:
                self.problem = str(e) or type(e).__name__
                self._jobs.clear()
            return
        while True:
            with self._cv:
                while self._running and not self._jobs:
                    self._cv.wait()
                if not self._running:
                    return
                owner = next(iter(self._jobs))
                prepare, answer = self._jobs.pop(owner)
            try:
                answer(self.detect(prepare()))
            except Exception:  # noqa: BLE001  (uma imagem ruim nao para o resto)
                logging.exception("falha ao reconhecer")
                answer(None)


_shared = None


def shared():
    global _shared
    if _shared is None:
        _shared = Recognizer()
    return _shared


def close_shared():
    global _shared
    if _shared is not None:
        _shared.close()
        _shared = None
