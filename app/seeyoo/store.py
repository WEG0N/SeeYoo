"""Cameras e preferencias do SeeYoo, num arquivo so dele.

Senha nunca vai para o arquivo: fica no cofre do Windows (core/vault.py).
SEEYOO_DATA troca a pasta (usado nos testes).
"""

import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .core import vault
from .core.rtsp import PROFILE_DVRIP, PROFILE_RTSP, PROFILE_YOOSEE, extract_password
from .media.place import Picture

VERSION = 1


def _is_time(text):
    return bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(text)))


OBJECTS = ("person", "animal", "vehicle", "other")
LOITER = (0, 1, 2, 5, 10, 30)  # minutos
FOLLOW = ("person", "animal")


def _numbers(value):
    """Quatro numeros de 0 a 1, ou []."""
    try:
        value = [min(1.0, max(0.0, float(v))) for v in value]
    except (TypeError, ValueError):
        return []
    return value if len(value) == 4 and all(v == v for v in value) else []


def clean_line(value):
    line = _numbers(value)
    long = line and (line[2] - line[0]) ** 2 + (line[3] - line[1]) ** 2 >= 0.05 ** 2
    return line if long else []


def clean_pets(value):
    """Ate 4 areas com nome; [{name, box: [x0, y0, x1, y1]}]."""
    out = []
    for item in value if isinstance(value, (list, tuple)) else []:
        box = _numbers(item.get("box")) if isinstance(item, dict) else []
        if not box:
            continue
        box = [min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])]
        if box[2] - box[0] < 0.02 or box[3] - box[1] < 0.02:
            continue
        name = base = str(item.get("name") or "").strip()[:30] or f"Área {len(out) + 1}"
        number = 2
        while name in [o["name"] for o in out]:
            name, number = f"{base} {number}", number + 1
        out.append(dict(name=name, box=box))
    return out[:4]


MOST_POSITIONS = 8


def clean_positions(value):
    """Lugares para onde a camera sabe voltar; [{id, name, pictures, photo}]."""
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("pictures"), list):
            continue
        pictures = [p for p in item["pictures"] if Picture.unpack(p) is not None]
        key, photo = str(item.get("id") or ""), item.get("photo")
        if pictures and key and key not in [o["id"] for o in out]:
            out.append(dict(id=key, name=str(item.get("name") or "").strip()[:30] or "Posição",
                            pictures=pictures, photo=photo if isinstance(photo, str) else ""))
    return out[:MOST_POSITIONS]


@dataclass
class CameraConfig:
    name: str = ""
    host: str = ""
    port: int = 554
    profile: str = PROFILE_YOOSEE
    path: str = ""
    user: str = "admin"
    # so XMEye/iCSee: a pessoa disse que a camera nao tem senha; canal do gravador
    no_password: bool = False
    channel: int = 0
    rotation: int = 0
    brighten: int = 0  # clarear a imagem na tela: 0 a 3
    enhance: bool = True  # realce: abre sombras e afia o detalhe
    invert_x: bool = False
    invert_y: bool = False
    own_zoom: bool = False  # a camera tem zoom proprio (poucas tem)
    record: str = "off"  # gravacao automatica: off, always ou motion
    motion: bool = False  # procura movimento
    motion_alert: bool = True  # avisa no Windows (vale para tudo que a camera vigia)
    motion_level: str = "media"
    motion_ignored: str = ""  # quadradinhos que nao contam (media/motion.py)
    sound: bool = False  # procura som alto
    sound_level: str = "media"
    tamper: bool = False  # procura camera tapada ou virada
    alert_from: str = ""  # "22:00"; vazio = avisa a qualquer hora
    alert_to: str = ""
    alert_days: str = "1111111"  # segunda a domingo
    chime: str = "windows"  # som do aviso (chime.py)
    smart: bool = False  # reconhece pessoa, animal e veiculo no movimento
    smart_alerts: list = field(default_factory=lambda: list(OBJECTS[:3]))  # quais avisam
    line: list = field(default_factory=list)  # linha virtual: x0, y0, x1, y1 (0 a 1)
    line_one_way: bool = False
    line_all: bool = False  # animal e veiculo tambem
    loiter: int = 0  # minutos com uma pessoa parada; 0 = nao avisa
    pets: list = field(default_factory=list)  # areas do pet: name, box
    pet_alert: bool = False
    positions: list = field(default_factory=list)  # lugares guardados (clean_positions)
    follow: list = field(default_factory=list)  # a camera vira atras de: person, animal
    # a camera recusou a senha: nao tenta de novo sozinho, para nao bloquear a conta
    auth_failed: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @classmethod
    def from_dict(cls, data):
        known = {f.name for f in fields(cls)}
        cam = cls(**{k: v for k, v in data.items() if k in known})
        cam.port = int(cam.port or 554)
        xmeye = cam.profile == PROFILE_DVRIP
        cam.no_password = xmeye and cam.no_password is True
        cam.channel = cam.channel if xmeye and cam.channel in range(256) else 0
        cam.motion_ignored = str(cam.motion_ignored or "")
        if "record" not in data and data.get("continuous"):  # versao anterior
            cam.record = "always"
        cam.record = cam.record if cam.record in ("off", "always", "motion") else "off"
        cam.sound = bool(cam.sound)
        # gravar so quando algo acontece precisa de algo procurando
        cam.motion = bool(cam.motion) or (cam.record == "motion" and not cam.sound)
        cam.smart = bool(cam.smart)
        cam.motion = cam.motion or cam.smart
        chosen = cam.smart_alerts if isinstance(cam.smart_alerts, list) else OBJECTS[:3]
        cam.smart_alerts = [k for k in OBJECTS if k in chosen]
        cam.line, cam.pets = clean_line(cam.line), clean_pets(cam.pets)
        cam.loiter = cam.loiter if cam.loiter in LOITER else 0
        cam.positions = clean_positions(cam.positions)
        chosen = cam.follow if isinstance(cam.follow, list) else ()
        cam.follow = [k for k in FOLLOW if k in chosen]
        if not (_is_time(cam.alert_from) and _is_time(cam.alert_to)):
            cam.alert_from = cam.alert_to = ""
        if not re.fullmatch("[01]{7}", str(cam.alert_days)):
            cam.alert_days = "1111111"
        cam.rotation = cam.rotation if cam.rotation in (0, 90, 180, 270) else 0
        cam.brighten = cam.brighten if cam.brighten in (0, 1, 2, 3) else 0
        cam.enhance = cam.enhance is not False
        return cam


def _folder(env, app):
    if os.environ.get(env):
        return Path(os.environ[env])
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / app


def data_dir():
    return _folder("SEEYOO_DATA", "SeeYoo")


class Store:
    def __init__(self, directory=None):
        self.dir = Path(directory) if directory else data_dir()
        self.path = self.dir / "config.json"
        self.cameras = []
        self.prefs = {}
        self.problem = ""
        self._can_save = True
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.cameras = [CameraConfig.from_dict(c) for c in data["cameras"]]
            self.prefs = dict(data["prefs"])
        except FileNotFoundError:
            pass
        except OSError:
            # existe, mas nao deu para ler: gravar por cima perderia tudo
            self._can_save = False
            self.problem = "Não consegui ler suas configurações. Nada será salvo agora."
        except (ValueError, TypeError, KeyError, AttributeError):
            self.cameras, self.prefs = [], {}
            os.replace(self.path, self.path.with_suffix(".corrompido.json"))
            self.problem = "As configurações estavam danificadas. Guardei uma cópia e comecei de novo."

    def save(self):
        if not self._can_save:
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        data = {"version": VERSION, "cameras": [asdict(c) for c in self.cameras],
                "prefs": self.prefs}
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)  # troca inteira: queda de luz nao corrompe

    def set_pref(self, key, value):
        if self.prefs.get(key) != value:
            self.prefs[key] = value
            self.save()

    def add(self, cam):
        self.cameras.append(cam)
        self.save()

    def remove(self, cam_id):
        self.cameras = [c for c in self.cameras if c.id != cam_id]
        self.save()

    # -------------------------------------------------------------- backup

    BACKUP_PREFS = ("theme", "muted", "limit_gb", "offline_alert", "summary_time", "guard_single")

    def backup(self, file):
        """Senhas ficam de fora: estao no cofre do Windows, nao aqui."""
        data = {"app": "SeeYoo", "version": VERSION,
                "cameras": [asdict(c) for c in self.cameras],
                "prefs": {k: self.prefs[k] for k in self.BACKUP_PREFS if k in self.prefs}}
        Path(file).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def read_backup(cls, file):
        """(cameras, preferencias). ValueError se nao for um backup do SeeYoo."""
        try:
            data = json.loads(Path(file).read_text(encoding="utf-8"))
            if data["app"] != "SeeYoo":
                raise ValueError
            cameras = [CameraConfig.from_dict(c) for c in data["cameras"]]
            prefs = {k: v for k, v in data["prefs"].items() if k in cls.BACKUP_PREFS}
            ids = {c.id for c in cameras}
            if len(ids) != len(cameras) or not all(
                    isinstance(v, str) and v for c in cameras for v in (c.id, c.host)):
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValueError("Este arquivo não é um backup do SeeYoo") from None
        return cameras, prefs

    def replace(self, cameras, prefs):
        """Troca tudo pelo backup, guardando antes uma copia do que havia."""
        if self.path.exists():
            self.path.with_suffix(".antes.json").write_bytes(self.path.read_bytes())
        self.cameras = cameras
        self.prefs.update(prefs)
        self.save()

    def only(self, cam):
        """--host: abre so esta camera, sem ler nem gravar as salvas."""
        self.cameras, self._can_save = [cam], False

    # ------------------------------------------------------------ importacao

    def import_from_yoofree(self):
        """Copia as cameras do YooFree uma unica vez. So le; nao altera nada la.

        Devolve quantas vieram.
        """
        if self.cameras or self.prefs.get("yoofree_imported"):
            return 0
        file = _folder("YOOFREE_CONFIG_DIR", "YooFree") / "cameras.json"
        try:
            found = json.loads(file.read_text(encoding="utf-8"))["cameras"]
        except (OSError, ValueError, KeyError, TypeError):
            return 0
        for data in found:
            if data.get("profile") not in (PROFILE_YOOSEE, PROFILE_RTSP, PROFILE_DVRIP):
                continue
            old_id = data.get("id")
            cam = CameraConfig.from_dict({k: v for k, v in data.items() if k != "id"})
            cam.path, _ = extract_password(cam.path)
            # senha ja recusada nao vem: evita bloquear a conta da camera
            password = None if cam.auth_failed else vault.get(old_id, service="YooFree")
            if password:
                vault.set(cam.id, password)
            cam.auth_failed = False
            self.cameras.append(cam)
        if self.cameras:
            self.prefs["yoofree_imported"] = True
            self.save()
        return len(self.cameras)
