"""Pagina para ver as cameras pelo navegador, so dentro de casa.

- So responde a enderecos da rede de casa: mesmo com a porta aberta no roteador,
  quem vem da internet e recusado antes de qualquer resposta.
- A senha nunca passa pela rede: o navegador prova que a conhece (como no SCRAM,
  RFC 5802) e o app guarda so o que serve para conferir a prova.
- Alem de ver, a pagina pode mover a camera, usar as posicoes, gravar e abrir as
  gravacoes (remote.py tem a lista fechada). A pessoa pode deixar so para ver.
  Cadastro, senhas e ajustes nao passam por aqui.
- A ligacao e HTTP comum: quem ja controla a rede de casa poderia ver a imagem,
  como ja pode com a propria camera.
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import socket
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import av

from PySide6.QtCore import QBuffer, QIODevice

from .media.live import Mp4Stream

PAGES = Path(__file__).resolve().parent / "assets" / "web"
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/tela.js": ("tela.js", "text/javascript; charset=utf-8"),
         "/prova.js": ("prova.js", "text/javascript; charset=utf-8"),
         "/estilo.css": ("estilo.css", "text/css; charset=utf-8"),
         "/icon.svg": ("../icon.svg", "image/svg+xml")}
ADDRESS = "0.0.0.0"  # os testes trocam por 127.0.0.1
PORT = 8090
ROUNDS = 100_000
SHORTEST = 8
COOKIE = "seeyoo"
NONCE_SECS = 120
MOST_NONCES = 500
KEEP_SECS = 30 * 86400
VISIT_SECS = 12 * 3600
MOST_SESSIONS = 20
MOST_VIEWERS = 8
MOST_CONNECTIONS = 40
MOST_BODY = 4096
PIECE = 256 * 1024
HOME = [ipaddress.ip_network(n) for n in
        ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")]
SECURITY = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                               "img-src 'self'; media-src 'self' blob:; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def at_home(address):
    try:
        address = ipaddress.ip_address(address)
    except ValueError:
        return False
    return address.version == 4 and any(address in network for network in HOME)


def _hmac(key, message):
    return hmac.digest(key, message, "sha256")


def make_secret(password, rounds=ROUNDS):
    """O que guardar para conferir a senha sem saber qual e."""
    salt = secrets.token_bytes(16)
    text = unicodedata.normalize("NFKC", password).encode()
    key = _hmac(hashlib.pbkdf2_hmac("sha256", text, salt, rounds), b"Client Key")
    return dict(salt=salt.hex(), rounds=rounds, stored=hashlib.sha256(key).hexdigest())


def proof(password, secret, nonce):
    """O que o navegador calcula (assets/web/prova.js); aqui serve aos testes."""
    text = unicodedata.normalize("NFKC", password).encode()
    key = _hmac(hashlib.pbkdf2_hmac("sha256", text, bytes.fromhex(secret["salt"]),
                                    secret["rounds"]), b"Client Key")
    sign = _hmac(hashlib.sha256(key).digest(), nonce.encode())
    return bytes(a ^ b for a, b in zip(key, sign)).hex()


def proven(answer, secret, nonce):
    try:
        answer, stored = bytes.fromhex(answer), bytes.fromhex(secret["stored"])
    except (ValueError, TypeError):
        return False
    if len(answer) != 32:
        return False
    key = bytes(a ^ b for a, b in zip(answer, _hmac(stored, nonce.encode())))
    return hmac.compare_digest(hashlib.sha256(key).digest(), stored)


class Patience:
    """Depois de alguns erros, cada tentativa espera mais."""

    def __init__(self, free=5, first=30, most=900):
        self.free, self.first, self.most = free, first, most
        self.wrong, self.until = 0, 0.0

    def left(self, now):
        """Segundos que faltam para poder tentar."""
        return min(self.most, max(0.0, self.until - now))

    def failed(self, now):
        self.wrong += 1
        if self.wrong >= self.free:
            self.until = now + min(self.most, self.first * 2 ** min(20, self.wrong - self.free))

    def passed(self):
        self.wrong, self.until = 0, 0.0


class Door:
    """Login e aparelhos conectados. Usada por varias threads ao mesmo tempo."""

    def __init__(self, secret, sessions=(), changed=lambda: None, entered=lambda who: None):
        self._lock = threading.Lock()
        self._changed, self._entered = changed, entered
        self._nonces = {}
        self._by_address = {}
        self._everyone = Patience(free=40, first=60)
        self.secret = secret
        now = time.time()
        self._sessions = {}
        for s in sessions if isinstance(sessions, list) else ():
            try:
                if now < float(s["until"]) <= now + KEEP_SECS:
                    self._sessions[str(s["key"])] = float(s["until"])
            except (TypeError, KeyError, ValueError):
                continue

    def question(self):
        now = time.monotonic()
        with self._lock:
            self._nonces = {n: t for n, t in self._nonces.items() if now - t < NONCE_SECS}
            while len(self._nonces) >= MOST_NONCES:
                self._nonces.pop(next(iter(self._nonces)))
            nonce = secrets.token_hex(16)
            self._nonces[nonce] = now
            return dict(salt=self.secret["salt"], rounds=self.secret["rounds"], nonce=nonce)

    def enter(self, address, nonce, answer, keep):
        """(token, 0) se entrou; (None, segundos para esperar) se nao."""
        now = time.monotonic()
        with self._lock:
            if len(self._by_address) > 1000:
                self._by_address.clear()
            mine = self._by_address.setdefault(address, Patience())
            left = max(mine.left(now), self._everyone.left(now))
            if left:
                return None, left
            asked = self._nonces.pop(nonce, None)  # vale uma vez so
            if asked is None or now - asked > NONCE_SECS:
                return None, 0  # pagina aberta ha muito tempo: nao conta como erro
            if not proven(answer, self.secret, nonce):
                mine.failed(now)
                self._everyone.failed(now)
                return None, max(mine.left(now), self._everyone.left(now))
            mine.passed()
            self._everyone.passed()
            token = secrets.token_urlsafe(32)
            while len(self._sessions) >= MOST_SESSIONS:
                self._sessions.pop(min(self._sessions, key=self._sessions.get))
            self._sessions[self._key(token)] = time.time() + (KEEP_SECS if keep else VISIT_SECS)
        self._changed()
        self._entered(address)
        return token, 0

    @staticmethod
    def _key(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def knows(self, token):
        with self._lock:
            return bool(token) and self._sessions.get(self._key(token), 0) > time.time()

    def forget(self, token=None):
        """Sai este aparelho; sem token, saem todos."""
        with self._lock:
            if token is None:
                self._sessions.clear()
            else:
                self._sessions.pop(self._key(token), None)
        self._changed()

    def sessions(self):
        """Para guardar: so o resumo de cada token, nunca o token."""
        now = time.time()
        with self._lock:
            return [dict(key=k, until=t) for k, t in self._sessions.items() if t > now]


class _Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "SeeYoo", ""
    timeout = 10
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    # ------------------------------------------------------------ respostas

    def _start(self, code, kind, size=None, more=()):
        self.send_response(code)
        for name, value in [*SECURITY.items(), ("Content-Type", kind), *more]:
            self.send_header(name, value)
        if size is not None:
            self.send_header("Content-Length", str(size))
        self.end_headers()

    def _send(self, code, body, kind="application/json; charset=utf-8", more=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self._start(code, kind, len(body), more)
        self.wfile.write(body)

    # ------------------------------------------------------------- conferir

    def _right_host(self):
        """Contra pagina de fora que aponta o nome dela para este PC (DNS rebinding)."""
        host = self.headers.get("Host", "")
        name = host.rpartition(":")[0] if ":" in host else host
        own = socket.gethostname().lower()
        return at_home(name) or name.lower() in ("localhost", own, own + ".local")

    def _token(self):
        found = re.search(rf"(?:^|;\s*){COOKIE}=([\w-]{{20,100}})(?:;|$)",
                          self.headers.get("Cookie", ""))
        return found[1] if found else ""

    def _allowed(self):
        if self.server.door.knows(self._token()):
            return True
        self._send(401, dict(error="Entre com a senha"))
        return False

    # ------------------------------------------------------------- pedidos

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if not self._right_host():
            self._send(403, dict(error="Endereço não aceito"))
        elif path in FILES:
            name, kind = FILES[path]
            self._send(200, (PAGES / name).read_bytes(), kind)
        elif path == "/api/pergunta":
            self._send(200, self.server.door.question())
        elif path == "/api/cameras":
            if self._allowed():
                self._send(200, dict(cameras=self.server.cameras()))
        elif found := re.fullmatch(r"/(imagem|aovivo|aovivo-som)/(\w{1,64})", path):
            if self._allowed():
                self._image(found[2]) if found[1] == "imagem" else self._live(
                    found[2], found[1] == "aovivo-som")
        elif found := re.fullmatch(r"/api/(eventos|gravacoes)/(\w{1,64})|/(foto)/(\w{1,64})"
                                   r"|/(evento|gravacao)/(\d{1,15})", path):
            if self._allowed():
                view, key = [part for part in found.groups() if part]
                self._view(view, key, {k: v[0] for k, v in parse_qs(query).items()})
        else:
            self._send(404, dict(error="Não existe"))

    def do_POST(self):
        origin, host = self.headers.get("Origin"), self.headers.get("Host", "")
        size = self.headers.get("Content-Length", "")
        if not self._right_host() or (origin and origin != f"http://{host}"):
            self._send(403, dict(error="Endereço não aceito"))
            return
        # le mesmo o que vai recusar: fechar com o corpo no caminho derruba a resposta
        body = self.rfile.read(min(int(size), 4 * MOST_BODY)) if size.isdigit() else b""
        if not size.isdigit() or int(size) > MOST_BODY or \
                not self.headers.get("Content-Type", "").startswith("application/json"):
            self._send(400, dict(error="Pedido inválido"))
            return
        try:
            data = json.loads(body)
            assert isinstance(data, dict)
        except (ValueError, AssertionError, RecursionError):
            self._send(400, dict(error="Pedido inválido"))
            return
        if self.path == "/api/entrar":
            self._enter(data)
        elif self.path == "/api/sair":
            if self._allowed():
                self.server.door.forget(self._token())
                self._send(200, {}, more=[("Set-Cookie", self._cookie("", 0))])
        elif self.path == "/api/comando":
            if self._allowed():
                code, answer = self.server.ask("comando", str(data.get("camera")), data)
                self._send(code, answer if code == 200 else dict(error=answer))
        else:
            self._send(404, dict(error="Não existe"))

    def _view(self, view, key, query):
        code, answer = self.server.ask(view, key, query)
        if code != 200:
            self._send(code, dict(error=answer))
        elif view == "foto":
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            answer.save(buffer, "JPG", 95)
            name = time.strftime("SeeYoo %Y-%m-%d %H-%M-%S.jpg")
            self._send(200, bytes(buffer.data()), "image/jpeg",
                       [("Content-Disposition", f'attachment; filename="{name}"')])
        elif isinstance(answer, Path):
            self._file(answer, "video/mp4" if view == "gravacao" else "image/jpeg", query.get("ate", ""))
        else:
            self._send(200, answer)

    def _file(self, path, kind, until=""):
        """Arquivo inteiro ou o pedaco pedido: sem isso o video nao pula de lugar.

        until: tamanho combinado; a gravacao em andamento cresce, e o navegador
        desiste do video se o tamanho mudar entre um pedaco e outro.
        """
        try:
            file = open(path, "rb")
        except OSError:
            self._send(404, dict(error="Este arquivo não existe mais"))
            return
        with file:
            size = file.seek(0, 2)
            if re.fullmatch(r"\d{1,15}", until):
                size = min(size, int(until))
            first, last, code, more = 0, size - 1, 200, [("Accept-Ranges", "bytes")]
            wanted = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", self.headers.get("Range", ""))
            if wanted and any(wanted.groups()):
                a, b = wanted.groups()
                if a:
                    first, last = int(a), min(int(b), last) if b else last
                else:  # os ultimos b bytes
                    first = max(0, size - int(b))
                if first > last:
                    self._send(416, dict(error="Pedaço inválido"),
                               more=[("Content-Range", f"bytes */{size}")])
                    return
                code = 206
                more.append(("Content-Range", f"bytes {first}-{last}/{size}"))
            self._start(code, kind, last - first + 1, more)
            file.seek(first)
            left, token = last - first + 1, self._token()
            while left > 0 and self.server.door.knows(token):
                data = file.read(min(left, PIECE))
                if not data:
                    break
                self.wfile.write(data)
                left -= len(data)

    @staticmethod
    def _cookie(token, age):
        limit = "" if age is None else f"; Max-Age={age}"
        return f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict{limit}"

    def _enter(self, data):
        keep = data.get("keep") is True
        token, wait = self.server.door.enter(self.client_address[0], str(data.get("nonce")),
                                             data.get("proof"), keep)
        if token:
            self._send(200, {}, more=[("Set-Cookie", self._cookie(token, KEEP_SECS if keep else None))])
        elif wait:
            self._send(429, dict(error="Muitas tentativas", wait=int(wait) + 1))
        else:
            self._send(403, dict(error="Senha incorreta"))

    def _image(self, camera):
        data = self.server.picture(camera)
        if data:
            self._send(200, data, "image/jpeg")
        else:
            self._send(404, dict(error="Sem imagem"))

    def _live(self, camera, sound):
        hub = self.server.hub(camera)
        if hub is None:
            self._send(404, dict(error="Câmera não encontrada"))
            return
        if not self.server.places.acquire(blocking=False):
            self._send(503, dict(error="Muita gente assistindo ao mesmo tempo"))
            return
        stream = None
        try:
            stream = Mp4Stream(hub, sound)
            self._start(200, stream.type)
            token = self._token()
            while (data := stream.read()) is not None and self.server.door.knows(token):
                if data:
                    self.wfile.write(data)
        except (TimeoutError, ValueError, av.error.FFmpegError) as e:
            if not isinstance(e, TimeoutError):
                logging.warning("video para o navegador: %s", e)
            if stream is None:
                self._send(503, dict(error="Sem imagem agora"))
        finally:
            self.server.places.release()
            if stream is not None:
                stream.close()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # no Windows, deixaria outro programa tomar a porta
    request_queue_size = 32

    def __init__(self, port, door, cameras, hub, picture,
                 ask=lambda view, key, data: (404, "Não existe")):
        """cameras() -> [dict]; hub(id) -> Hub ou None; picture(id) -> JPEG ou None;
        ask(o que, qual, dados) -> (codigo, resposta)."""
        self.door, self.cameras, self.hub, self.picture = door, cameras, hub, picture
        self.ask = ask
        self.places = threading.BoundedSemaphore(MOST_VIEWERS)
        self._connections = threading.BoundedSemaphore(MOST_CONNECTIONS)
        super().__init__((ADDRESS, port), _Handler)

    def server_bind(self):
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()

    def verify_request(self, request, client_address):
        return at_home(client_address[0])

    def process_request(self, request, client_address):
        if not self._connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connections.release()

    def handle_error(self, request, client_address):
        logging.debug("navegador saiu", exc_info=True)

    def open(self):
        threading.Thread(target=self.serve_forever, args=(0.2,), name="navegador",
                         daemon=True).start()

    def finish(self):
        self.shutdown()
        self.server_close()


def own_address(towards="192.168.1.1"):
    """IP deste PC na rede de casa; nada e enviado."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect((towards, 9))
            return s.getsockname()[0]
        except OSError:
            return ""
