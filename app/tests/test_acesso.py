"""A trava do app e a pagina no navegador. So usa pastas temporarias e 127.0.0.1."""

import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import av  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402
from PySide6.QtQml import QJSEngine  # noqa: E402

import media  # noqa: E402
from seeyoo import access as access_module, backend as backend_module, hello, web  # noqa: E402
from seeyoo.access import Access  # noqa: E402
from seeyoo.backend import Backend  # noqa: E402
from seeyoo.camera import Camera  # noqa: E402
from seeyoo.media import live  # noqa: E402
from seeyoo.store import CameraConfig, Store  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication([])
ROOT = Path(__file__).resolve().parents[1] / "seeyoo"
PASSWORD = "Pão de queijo ☕ 7"
SECRET = web.make_secret(PASSWORD, 500)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def until(ready, secs=5):
    end = time.monotonic() + secs
    while not ready() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return ready()


class ProofTests(unittest.TestCase):
    """A conta do navegador (prova.js) tem que dar igual a do Python."""

    @classmethod
    def setUpClass(cls):
        cls.js = QJSEngine()
        result = cls.js.evaluate((ROOT / "assets/web/prova.js").read_text(encoding="utf-8"))
        assert not result.isError(), result.toString()

    def run_js(self, code):
        result = self.js.evaluate(code)
        self.assertFalse(result.isError(), result.toString())
        return result.toString()

    def test_sha256_em_todos_os_tamanhos(self):
        for size in (0, 1, 3, 55, 56, 63, 64, 65, 119, 120, 200):
            data = bytes(i * 7 % 256 for i in range(size))
            self.assertEqual(self.run_js(f"toHex(sha256({list(data)}))"),
                             hashlib.sha256(data).hexdigest(), size)

    def test_prova_igual_e_aceita(self):
        for password in (PASSWORD, "a", "x" * 90, "e\u0301cole"):
            secret, nonce = web.make_secret(password, 50), "ab12" * 8
            code = (f"(() => {{ const s = stretch({json.dumps(password)}, fromHex('{secret['salt']}'), 50);"
                    f" let k; while (!(k = s.run(7))); return prove(k, '{nonce}') }})()")
            answer = self.run_js(code)
            self.assertEqual(answer, web.proof(password, secret, nonce))
            self.assertTrue(web.proven(answer, secret, nonce))
            self.assertFalse(web.proven(answer, secret, "outro"))

    def test_lixo_nao_prova_nada(self):
        for answer in (None, 5, "", "zz", "00", "00" * 32, [], {}):
            self.assertFalse(web.proven(answer, SECRET, "n"))
        self.assertFalse(web.proven(web.proof("errada", SECRET, "n"), SECRET, "n"))


class DoorTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        patch = mock.patch.object(web.time, "monotonic", lambda: self.now)
        patch.start()
        self.addCleanup(patch.stop)
        self.door = web.Door(SECRET)

    def enter(self, password=PASSWORD, address="192.168.1.9", keep=False):
        nonce = self.door.question()["nonce"]
        return self.door.enter(address, nonce, web.proof(password, SECRET, nonce), keep)

    def test_entra_e_sai(self):
        token, _ = self.enter()
        self.assertTrue(self.door.knows(token))
        self.assertNotIn(token, json.dumps(self.door.sessions()))
        for wrong in ("", "x", token[:-1], token + "a"):
            self.assertFalse(self.door.knows(wrong))
        self.door.forget(token)
        self.assertFalse(self.door.knows(token))

    def test_a_mesma_prova_nao_vale_duas_vezes(self):
        nonce = self.door.question()["nonce"]
        answer = web.proof(PASSWORD, SECRET, nonce)
        self.assertTrue(self.door.enter("a", nonce, answer, False)[0])
        self.assertIsNone(self.door.enter("a", nonce, answer, False)[0])
        nonce = self.door.question()["nonce"]
        self.now += web.NONCE_SECS + 1
        self.assertIsNone(self.door.enter("a", nonce, web.proof(PASSWORD, SECRET, nonce), False)[0])
        self.assertIsNone(self.door.enter("a", "inventado", web.proof(PASSWORD, SECRET, "inventado"), False)[0])

    def test_erros_fazem_esperar_ate_com_a_senha_certa(self):
        waits = [self.enter("errada")[1] for _ in range(5)]
        self.assertEqual(waits, [0, 0, 0, 0, 30])
        self.assertIsNone(self.enter()[0])
        self.assertTrue(self.enter(address="192.168.1.10")[0])  # outro aparelho nao paga
        self.now += 31
        self.assertEqual(self.enter("errada")[1], 60)
        self.now += 61
        self.assertTrue(self.enter()[0])
        self.assertEqual(self.enter("errada")[1], 0)

    def test_muitos_enderecos_tambem_esperam(self):
        for i in range(40):
            self.enter("errada", address=f"10.0.0.{i}")
        self.assertIsNone(self.enter(address="10.0.1.1")[0])

    def test_lembra_quem_entrou_depois_de_reabrir(self):
        token, _ = self.enter(keep=True)
        again = web.Door(SECRET, self.door.sessions())
        self.assertTrue(again.knows(token))
        with mock.patch.object(web.time, "time", lambda real=time.time(): real + web.KEEP_SECS + 5):
            self.assertFalse(again.knows(token))
            self.assertFalse(web.Door(SECRET, self.door.sessions()).knows(token))
        for bad in (None, "x", [1], [{}], [dict(key="k", until="x")], [dict(key="k", until=9e99)]):
            self.assertEqual(web.Door(SECRET, bad).sessions(), [])

    def test_nao_acumula(self):
        for _ in range(web.MOST_NONCES + 50):
            self.door.question()
        self.assertLessEqual(len(self.door._nonces), web.MOST_NONCES)
        for _ in range(web.MOST_SESSIONS + 5):
            self.assertTrue(self.enter()[0])
        self.assertEqual(len(self.door.sessions()), web.MOST_SESSIONS)


def units(path):
    """[(dados, quadro-chave)] de um Annex B."""
    with av.open(path) as f:
        return [(bytes(p), p.is_keyframe) for p in f.demux(video=0) if p.size]


class LiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.units = units(media.sample("h264", 75))

    def setUp(self):
        self.hub = live.Hub()
        self.hub.on = True

    def feed(self, start, stop):
        for i in range(start, stop):
            self.hub.video(self.units[i][0], i * 40_000, "h264", self.units[i][1])

    def drain(self, stream):
        parts = []
        while data := stream.read(0.05):
            parts.append(data)
        return b"".join(parts)

    def test_quem_entra_no_meio_ve_na_hora(self):
        self.feed(0, 40)
        stream = live.Mp4Stream(self.hub)
        self.assertRegex(stream.type, r'^video/mp4; codecs="avc1\.[0-9A-F]{6}"$')
        data = self.drain(stream)
        self.feed(40, 60)
        data += self.drain(stream)
        stream.close()
        self.assertEqual(self.hub.watching, 0)
        with av.open(io.BytesIO(data)) as f:
            frames = list(f.decode(video=0))
        self.assertGreaterEqual(len(frames), 33)  # do quadro-chave 25 em diante
        self.assertEqual((frames[0].width, frames[0].time), (640, 0))

    def test_com_som(self):
        self.feed(0, 26)
        self.hub.audio(np.zeros(1600, np.int16), 8000)
        stream = live.Mp4Stream(self.hub, sound=True)
        self.assertIn("mp4a.40.2", stream.type)
        data = self.drain(stream)
        for i in range(26, 60):
            self.feed(i, i + 1)
            self.hub.audio(np.full(320, 900, np.int16), 8000)
            data += self.drain(stream)
        stream.close()
        for kind in ("video", "audio"):  # um buraco faz o navegador parar
            with av.open(io.BytesIO(data)) as f:
                stream = getattr(f.streams, kind)[0]
                times = [(p.pts, p.duration) for p in f.demux(stream) if p.size]
            self.assertGreater(len(times), 8, kind)
            self.assertEqual([a[0] + a[1] for a in times[:-1]], [b[0] for b in times[1:]], kind)

    def test_lento_perde_quadros_mas_nao_atrasa(self):
        self.feed(0, 5)
        viewer = self.hub.join()
        for _ in range(4):
            self.feed(5, 75)
        self.assertLess(len(viewer._items), live.MOST_WAITING + 60)
        self.assertTrue(viewer.next(0)[4])  # recomeca num quadro-chave

    def test_desligado_nao_guarda_e_camera_que_para_solta_todos(self):
        self.feed(0, 30)
        stream = live.Mp4Stream(self.hub)
        self.hub.end()
        self.assertIsNone(stream.read())
        with self.assertRaises(TimeoutError):
            live.Mp4Stream(self.hub, wait=0.05)
        self.hub.on = False
        self.feed(0, 30)
        self.assertEqual((self.hub._group, self.hub.watching), ([], 0))


class TypeTests(unittest.TestCase):
    def test_le_o_formato_com_qualquer_prioridade(self):
        for first in (0x67, 0x27, 0x47):  # a Yoosee manda 27
            data = b"\0\0\0\1\x09\xf0\0\0\0\1" + bytes([first]) + b"\x64\x00\x32\xad\0\0\0\1\x28"
            self.assertEqual(live.content_type("h264", data, None), 'video/mp4; codecs="avc1.640032"')
        with self.assertRaises(ValueError):
            live.content_type("h264", b"\0\0\0\1\x65\1\2\3", None)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.units = LiveTests.units if hasattr(LiveTests, "units") else units(media.sample("h264", 75))

    def setUp(self):
        self.hub = live.Hub()
        self.hub.on = True
        self.entered = []
        self.door = web.Door(SECRET, entered=self.entered.append)
        with mock.patch.object(web, "ADDRESS", "127.0.0.1"):
            self.server = web.Server(free_port(), self.door, lambda: [dict(id="c1", name="Sala")],
                                     {"c1": self.hub}.get, lambda key: b"jpg" if key == "c1" else None)
        self.server.open()
        self.addCleanup(self.server.finish)
        self.addCleanup(self.hub.end)
        self.port = self.server.server_address[1]

    def ask(self, method, path, body=None, **headers):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        self.addCleanup(link.close)
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        if body is not None:
            body = body if isinstance(body, (bytes, str)) else json.dumps(body)
            headers.setdefault("Content-Type", "application/json")
        link.request(method, path, body, headers)
        return link.getresponse()

    def login(self, password=PASSWORD, **more):
        nonce = json.loads(self.ask("GET", "/api/pergunta").read())["nonce"]
        return self.ask("POST", "/api/entrar",
                        dict(nonce=nonce, proof=web.proof(password, SECRET, nonce), **more))

    def cookie(self):
        return self.login().getheader("Set-Cookie").partition(";")[0]

    def test_sem_entrar_nao_ve_nada(self):
        for path in ("/api/cameras", "/imagem/c1", "/aovivo/c1", "/aovivo-som/c1", "/imagem/c1?x=1"):
            for cookie in ("", "seeyoo=" + "a" * 43, "seeyoo="):
                answer = self.ask("GET", path, Cookie=cookie)
                self.assertEqual((path, answer.status), (path, 401))
                self.assertNotIn(b"Sala", answer.read())
        self.assertEqual(self.ask("POST", "/api/sair", {}).status, 401)

    def test_entra_com_a_senha(self):
        self.assertEqual(self.login("errada").status, 403)
        answer = self.login(keep=True)
        cookie = answer.getheader("Set-Cookie")
        self.assertEqual(answer.status, 200)
        for part in ("HttpOnly", "SameSite=Strict", "Max-Age=2592000"):
            self.assertIn(part, cookie)
        self.assertNotIn("Max-Age", self.login().getheader("Set-Cookie"))
        cookie = cookie.partition(";")[0]
        self.assertEqual(json.loads(self.ask("GET", "/api/cameras", Cookie=cookie).read()),
                         dict(cameras=[dict(id="c1", name="Sala")]))
        self.assertEqual(self.ask("GET", "/imagem/c1", Cookie=cookie).read(), b"jpg")
        self.assertEqual(self.ask("GET", "/imagem/outra", Cookie=cookie).status, 404)
        self.assertEqual(self.entered, ["127.0.0.1"] * 2)
        self.assertEqual(self.ask("POST", "/api/sair", {}, Cookie=cookie).status, 200)
        self.assertEqual(self.ask("GET", "/api/cameras", Cookie=cookie).status, 401)

    def test_muitos_erros(self):
        codes = [self.login("errada").status for _ in range(5)]
        self.assertEqual(codes, [403] * 4 + [429])
        answer = self.login()
        self.assertEqual(answer.status, 429)
        self.assertGreater(json.loads(answer.read())["wait"], 20)

    def test_paginas_e_cabecalhos(self):
        for path in web.FILES:
            answer = self.ask("GET", path)
            self.assertEqual((path, answer.status), (path, 200))
            self.assertIn("default-src 'none'", answer.getheader("Content-Security-Policy"))
            self.assertEqual(answer.getheader("X-Content-Type-Options"), "nosniff")
            self.assertNotIn("Python", answer.getheader("Server"))
        page = (web.PAGES / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(page, r"<script>|<style|\sstyle=|\son\w+=|https?://")  # a CSP barraria

    def test_arquivo_em_pedacos(self):
        """Sem pedacos o video nao pula de lugar, e o iPhone nem toca."""
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "a.mp4"
            file.write_bytes(bytes(range(256)) * 4)
            self.server.ask = lambda view, key, data: (200, file) if (view, key) == ("gravacao", "7") else (404, "x")
            cookie = self.cookie()
            whole = file.read_bytes()
            for wanted, code, body, where in (
                    (None, 200, whole, None), ("bytes=0-", 206, whole, "bytes 0-1023/1024"),
                    ("bytes=10-19", 206, whole[10:20], "bytes 10-19/1024"),
                    ("bytes=1000-9999", 206, whole[1000:], "bytes 1000-1023/1024"),
                    ("bytes=-24", 206, whole[-24:], "bytes 1000-1023/1024"),
                    ("bytes=x", 200, whole, None), ("bytes=1024-", 416, None, "bytes */1024"),
                    ("bytes=9-3", 416, None, "bytes */1024")):
                answer = self.ask("GET", "/gravacao/7", Cookie=cookie, **({"Range": wanted} if wanted else {}))
                self.assertEqual((wanted, answer.status, answer.getheader("Content-Range")), (wanted, code, where))
                data = answer.read()
                if body is not None:
                    self.assertEqual(data, body, wanted)
            # a gravacao em andamento cresce; o tamanho combinado nao muda
            answer = self.ask("GET", "/gravacao/7?ate=100", Cookie=cookie, Range="bytes=90-")
            self.assertEqual((answer.getheader("Content-Range"), answer.read()), ("bytes 90-99/100", whole[90:100]))
            self.assertEqual(self.ask("GET", "/gravacao/8", Cookie=cookie).status, 404)
            self.assertEqual(self.ask("GET", "/gravacao/7").status, 401)
            file.unlink()
            self.assertEqual(self.ask("GET", "/gravacao/7", Cookie=cookie).status, 404)

    def test_comando_exige_entrar_e_vir_daqui(self):
        asked = []
        self.server.ask = lambda *a: asked.append(a) or (200, {})
        body = dict(camera="c1", what="mover", way="LEFT")
        self.assertEqual(self.ask("POST", "/api/comando", body).status, 401)
        cookie = self.cookie()
        self.assertEqual(self.ask("POST", "/api/comando", body, Cookie=cookie,
                                  Origin="http://site-ruim.com").status, 403)
        self.assertEqual(self.ask("POST", "/api/comando", body, Cookie=cookie,
                                  Content_Type="text/plain").status, 400)
        self.assertEqual(self.ask("GET", "/api/comando", Cookie=cookie).status, 404)
        for path in ("/api/eventos/c1", "/api/gravacoes/c1", "/foto/c1", "/evento/1", "/gravacao/1"):
            self.assertEqual((path, self.ask("GET", path).status), (path, 401))
        self.assertEqual(asked, [])
        self.assertEqual(self.ask("POST", "/api/comando", body, Cookie=cookie).status, 200)
        self.assertEqual(asked, [("comando", "c1", body)])

    def test_so_serve_os_arquivos_da_lista(self):
        for path in ("/../web.py", "/..%2fweb.py", "/assets/web/app.js", "/C:/Windows/win.ini",
                     "/config.json", "/api", "/imagem/", "/imagem/../c1", "/imagem/c1/x"):
            self.assertIn(self.ask("GET", path).status, (401, 404), path)

    def test_pagina_de_fora_nao_usa_a_daqui(self):
        self.assertEqual(self.ask("GET", "/", Host="site-ruim.com").status, 403)
        self.assertEqual(self.ask("GET", "/", Host="8.8.8.8:8090").status, 403)
        for host in ("192.168.1.50:8090", "localhost", socket.gethostname()):
            self.assertEqual(self.ask("GET", "/", Host=host).status, 200, host)
        cookie = self.cookie()
        self.assertEqual(self.ask("POST", "/api/sair", {}, Cookie=cookie,
                                  Origin="http://site-ruim.com").status, 403)
        self.assertEqual(self.ask("POST", "/api/sair", {}, Cookie=cookie,
                                  Origin=f"http://127.0.0.1:{self.port}").status, 200)

    def test_pedidos_estragados(self):
        for body in ("", "[]", "{", "5", "[" * 4000, "x" * 5000):
            self.assertEqual(self.ask("POST", "/api/entrar", body).status, 400, body[:9])
        self.assertEqual(self.ask("POST", "/api/entrar", "{}", Content_Type="text/plain").status, 400)
        for body in ({}, dict(nonce=[], proof={}), dict(nonce="x", proof=None)):
            self.assertEqual(self.ask("POST", "/api/entrar", body).status, 403)
        for method in ("PUT", "DELETE", "OPTIONS"):
            self.assertEqual(self.ask(method, "/").status, 501)
        with socket.create_connection(("127.0.0.1", self.port), 5) as s:
            s.sendall(b"\x16\x03\x01lixo\r\n\r\n")
            s.recv(1000)
        self.assertEqual(self.ask("GET", "/").status, 200)

    def test_so_a_rede_de_casa(self):
        for address in ("192.168.1.7", "10.1.2.3", "172.20.0.1", "127.0.0.1", "169.254.3.3"):
            self.assertTrue(self.server.verify_request(None, (address, 1)), address)
        for address in ("8.8.8.8", "172.32.0.1", "100.64.0.1", "192.169.0.1", "::1", "", "x", "0.0.0.0"):
            self.assertFalse(self.server.verify_request(None, (address, 1)), address)

    def test_ao_vivo_ate_sair(self):
        feeding = threading.Event()

        def feed():
            i = 0
            while not feeding.wait(0.01):
                data, key = self.units[i % 75]
                self.hub.video(data, i * 40_000, "h264", key)
                i += 1
        thread = threading.Thread(target=feed)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(feeding.set)
        cookie = self.cookie()
        answer = self.ask("GET", "/aovivo/c1", Cookie=cookie)
        self.assertEqual(answer.status, 200)
        self.assertTrue(answer.getheader("Content-Type").startswith("video/mp4; codecs="))
        data = answer.read(60_000)
        frames = 0
        with av.open(io.BytesIO(data)) as f, contextlib.suppress(av.error.FFmpegError):
            for _ in f.decode(video=0):  # o ultimo pedaco veio cortado
                frames += 1
        self.assertGreater(frames, 5)
        self.door.forget()  # "Desconectar aparelhos" corta quem esta assistindo
        start = time.monotonic()
        answer.read()
        self.assertLess(time.monotonic() - start, 3)
        self.assertTrue(until(lambda: self.hub.watching == 0))

    def test_limite_de_gente_assistindo(self):
        cookie = self.cookie()
        for _ in range(web.MOST_VIEWERS):
            self.server.places.acquire()
        self.assertEqual(self.ask("GET", "/aovivo/c1", Cookie=cookie).status, 503)
        self.assertEqual(self.ask("GET", "/aovivo/outra", Cookie=cookie).status, 404)

    def test_porta_ocupada_da_erro(self):
        with mock.patch.object(web, "ADDRESS", "127.0.0.1"), self.assertRaises(OSError):
            web.Server(self.port, self.door, None, None, None)


class AppTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.idle = 0
        self.port = free_port()
        for patch in (mock.patch.dict(os.environ, YOOFREE_CONFIG_DIR=folder.name),
                      mock.patch.object(backend_module, "vault"),
                      mock.patch.object(web, "ADDRESS", "127.0.0.1"),
                      mock.patch.object(web, "PORT", self.port),
                      mock.patch.object(web, "ROUNDS", 500),
                      mock.patch.object(hello, "available", lambda: False),
                      mock.patch.object(access_module, "idle_secs", lambda: self.idle),
                      mock.patch.object(Camera, "start")):
            patch.start()
            self.addCleanup(patch.stop)
        backend_module.vault.get.return_value = ""
        self.dir = Path(folder.name) / "SeeYoo"
        self.backend = self.open([CameraConfig(name="Sala", host="192.168.1.9", id="a")])
        self.access = self.backend.access

    def open(self, cameras=()):
        store = Store(self.dir)
        store.cameras = list(cameras) or store.cameras
        backend = Backend(store)
        self.addCleanup(backend.shutdown)
        backend.begin()
        return backend

    def unlock(self, access, password):
        error = access.unlock(password)
        app.processEvents()
        return error

    def config(self):
        return (self.dir / "config.json").read_text(encoding="utf-8")

    # ---------------------------------------------------------------- trava

    def test_criar_abrir_e_tirar_a_trava(self):
        a = self.access
        self.assertFalse(a.hasLock or a.locked)
        self.backend.lockNow()
        self.assertFalse(a.locked)
        self.assertIn("4", a.setLock("", "123", "123"))
        self.assertIn("diferentes", a.setLock("", "1234", "1235"))
        self.assertEqual(a.setLock("", "segredo", "segredo"), "")
        self.assertFalse(a.locked)  # criar nao tranca na cara da pessoa
        self.assertNotIn("segredo", self.config())
        self.backend.lockNow()
        self.assertTrue(a.locked)
        self.assertEqual(self.unlock(a, "Segredo"), "Senha incorreta")
        self.assertTrue(a.locked)
        self.assertEqual(self.unlock(a, "segredo"), "")
        self.assertFalse(a.locked)
        self.assertIn("atual", a.setLock("errada", "outra1", "outra1"))
        self.assertEqual(a.setLock("segredo", "outra1", "outra1"), "")
        self.assertIn("atual", a.removeLock("segredo"))
        self.assertEqual(a.removeLock("outra1"), "")
        self.assertFalse(a.hasLock)

    def test_ja_abre_trancado_e_a_espera_sobrevive(self):
        self.access.setLock("", "segredo", "segredo")
        self.assertEqual([self.access._try("x") for _ in range(4)], ["Senha incorreta"] * 4)
        self.assertIn("Espere", self.access._try("x"))
        again = self.open().access
        self.assertTrue(again.locked)
        self.assertIn("Espere", self.unlock(again, "segredo"))
        self.assertTrue(again.locked)
        with mock.patch.object(access_module.time, "time", lambda real=time.time(): real + 40):
            self.assertEqual(self.unlock(again, "segredo"), "")

    def test_trava_fecha_o_que_estava_aberto(self):
        cam = self.backend.cameras[0]
        self.access.setLock("", "segredo", "segredo")
        self.backend.openCamera(cam)
        self.assertTrue(cam._audible)
        self.backend.setFloating(cam)
        self.backend.lockNow()
        self.assertIsNone(self.backend.floating)
        self.assertFalse(cam._audible)
        self.unlock(self.access, "segredo")
        self.assertTrue(cam._audible)
        self.assertIs(self.backend.current, cam)  # volta onde estava
        self.backend.setWindowShown(False)
        self.assertTrue(self.access.locked)

    def test_tranca_sozinho_mas_nao_na_tela_de_vigia(self):
        self.access.setLock("", "segredo", "segredo")
        self.idle = 9999
        self.backend._tick()
        self.assertFalse(self.access.locked)  # "Nunca"
        self.access.setLockAfter(5)
        self.idle = 299
        self.backend._tick()
        self.assertFalse(self.access.locked)
        self.backend.setGuard(True)
        self.idle = 301
        self.backend._tick()
        self.assertFalse(self.access.locked)
        self.idle = 0  # mexeu no mouse para sair da tela de vigia
        self.backend._tick()
        self.backend.setGuard(False)
        self.assertTrue(self.access.locked)
        self.unlock(self.access, "segredo")
        self.idle = 301
        self.backend._tick()
        self.assertTrue(self.access.locked)

    def test_windows_hello(self):
        a = self.access
        a.setLock("", "segredo", "segredo")
        a.lock()
        with mock.patch.object(hello, "verify") as verify:
            a.askHello(None)
            verify.assert_not_called()  # nao ha Windows Hello neste PC
        a._on_hello_there(True)
        said = []
        a.refused.connect(said.append)
        a._on_hello_said(False)
        self.assertTrue(a.locked and said)
        a._on_hello_said(True)
        self.assertFalse(a.locked or a.needsCurrent)  # pode trocar a senha esquecida
        self.assertEqual(a.setLock("", "novinha", "novinha"), "")
        self.assertTrue(a.needsCurrent)
        a._on_hello_said(True)  # resposta atrasada, ja aberto
        self.assertTrue(a.needsCurrent)

    def test_trava_estragada_no_arquivo(self):
        for bad in ("x", [], {}, dict(salt="zz"), dict(salt=1, hash=2)):
            self.backend._store.prefs["lock"] = bad
            self.assertFalse(self.access.hasLock)
        self.backend._store.prefs["lock"] = dict(salt="zz", hash="aa", after="x")
        self.assertEqual(self.access.lockAfter, 0)
        self.assertEqual(self.unlock(self.access, "x"), "Senha incorreta")

    def test_backup_nao_leva_senhas(self):
        self.access.setLock("", "segredo", "segredo")
        self.access.setWebPassword("paginacasa", "paginacasa")
        file = self.dir / "b.json"
        self.backend._store.backup(file)
        for word in ("lock", "web", "stored", "salt"):
            self.assertNotIn(f'"{word}"', file.read_text(encoding="utf-8"))

    # ------------------------------------------------------------ navegador

    def test_ligar_a_pagina(self):
        a = self.access
        self.assertTrue(a.setWeb(True))  # sem senha nao liga
        self.assertFalse(a.webOn)
        a.setLock("", "mesmasenha", "mesmasenha")
        for first, second in (("curta1", "curta1"), ("aaaaaaaaaa", "aaaaaaaaaa"),
                              ("paginacasa", "paginacasA"), ("mesmasenha", "mesmasenha")):
            self.assertTrue(a.setWebPassword(first, second), first)
        self.assertFalse(a.webOn or self.backend.cameras[0].live.on)
        self.assertEqual(a.setWebPassword("paginacasa", "paginacasa"), "")
        self.assertTrue(a.webOn and self.backend.cameras[0].live.on and self.backend.keepsRunning)
        self.assertIn(str(self.port), a.webAddress)
        self.assertNotIn("paginacasa", self.config())
        with socket.create_connection(("127.0.0.1", self.port), 2):
            pass
        self.assertEqual(a.setWeb(False), "")
        self.assertFalse(a.webOn or self.backend.cameras[0].live.on)
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", self.port), 0.5)
        self.assertEqual(a.setWeb(True), "")  # lembra a senha

    def enter(self, password):
        door = self.access._server.door
        nonce = door.question()["nonce"]
        return door.enter("192.168.1.7", nonce, web.proof(password, door.secret, nonce), True)[0]

    def test_aparelhos_lembrados_e_desconectados(self):
        a = self.access
        a.setWebPassword("paginacasa", "paginacasa")
        token = self.enter("paginacasa")
        self.assertTrue(until(lambda: "sessions" in self.config() and a.devices == 1))
        self.assertTrue(until(lambda: "192.168.1.7" in self.backend.notice))
        self.assertNotIn(token, self.config())
        self.backend.shutdown()
        a = self.access = self.open().access
        self.assertTrue(a.webOn and a._server.door.knows(token))
        a.disconnectAll()
        self.assertFalse(a._server.door.knows(token))
        token = self.enter("paginacasa")
        a.setWebPassword("outrasenha", "outrasenha")  # trocar a senha tira todo mundo
        self.assertFalse(a._server.door.knows(token))

    def test_porta_ocupada(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", self.port))
            s.listen()
            self.assertIn(str(self.port), self.access.setWebPassword("paginacasa", "paginacasa"))
        self.assertFalse(self.access.webOn)
        self.assertEqual(self.access.setWeb(True), "")
        self.assertEqual(self.access.webProblem, "")

    def test_lista_e_foto_para_o_navegador(self):
        cam = self.backend.cameras[0]
        self.access.setWebPassword("paginacasa", "paginacasa")
        self.backend._tick()
        listed = self.access._server.cameras()
        self.assertEqual([(c["id"], c["name"]) for c in listed], [("a", "Sala")])
        self.assertNotIn("192.168.1.9", json.dumps(listed))
        image = QImage(64, 36, QImage.Format.Format_RGB32)
        image.fill(0x336699)
        answer = []
        with mock.patch.object(cam, "picture", lambda width: image):
            for key in ("a", "outra"):
                thread = threading.Thread(target=lambda: answer.append(self.access._picture(key)))
                thread.start()
                until(lambda: not thread.is_alive())
        self.assertEqual((answer[0][:2], answer[1]), (b"\xff\xd8", None))

    def ask(self, view, key, data=None):
        """Como a pagina pede: de outra thread, com a tela viva."""
        answer = []
        thread = threading.Thread(target=lambda: answer.append(self.access._ask(view, key, data or {})))
        thread.start()
        until(lambda: not thread.is_alive())
        return answer[0]

    def command(self, what, **more):
        return self.ask("comando", "a", dict(what=what, **more))

    def live_camera(self):
        cam = self.backend.cameras[0]
        cam._status = "live"
        for name in ("move", "releaseMove", "stopMove", "aim", "goTo", "stopPilot", "toggleRecording"):
            patch = mock.patch.object(cam, name)
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)
        return cam

    def test_comandos_da_pagina(self):
        cam = self.live_camera()
        self.assertEqual(self.command("mover", way="LEFT")[0], 200)
        self.move.assert_called_once_with("LEFT")
        self.assertEqual(self.command("mover", way="LEFT", again=True)[0], 200)
        self.assertEqual(self.move.call_count, 1)  # so avisa que ainda segura
        self.command("soltar")
        self.releaseMove.assert_called_once_with()
        self.command("mover", way="LEFT", again=True)  # chegou depois de soltar
        self.assertEqual(self.move.call_count, 1)
        self.command("apontar", x=0.3, y=-7)
        self.aim.assert_called_once_with(0.3, -1)
        for what, more, name, value in (("clarear", dict(level=2), "brighten", 2), ("realce", dict(on=False), "enhance", False),
                                        ("girar", dict(rotation=90), "rotation", 90)):
            code, answer = self.command(what, **more)
            self.assertEqual((what, code, answer["camera"][name], getattr(cam, name)), (what, 200, value, value))
        self.command("gravar", on=True)
        self.command("gravar", on=False)  # ja estava parado
        self.assertEqual(self.toggleRecording.call_count, 1)
        self.command("gravacao", mode="always")
        self.assertEqual(cam.config.record, "always")
        self.command("privacidade", minutes=15)
        self.assertTrue(self.backend.privacy)
        self.command("privacidade", minutes=0)
        self.assertFalse(self.backend.privacy)

    def test_pagina_que_some_nao_deixa_a_camera_girando(self):
        self.live_camera()
        remote = self.access.remote
        remote._timer.setInterval(120)
        self.command("mover", way="UP")
        self.assertTrue(until(lambda: self.stopMove.called))
        self.assertIsNone(remote._holding)

    def test_pedidos_errados_nao_fazem_nada(self):
        self.live_camera()
        for what, more in (("mover", {}), ("mover", dict(way="STOP")), ("mover", dict(way=["LEFT"])), ("apontar", dict(x="1", y=0)),
                           ("apontar", dict(x=float("nan"), y=0)), ("apontar", dict(x=True, y=0)), ("clarear", dict(level=9)),
                           ("clarear", dict(level=True)), ("realce", dict(on=1)), ("girar", dict(rotation=45)), ("privacidade", dict(minutes=5)),
                           ("gravacao", dict(mode="x")), ("ir", dict(position="nada")), ("apagar", {}), ("nomear", dict(position="x", name="")),
                           ("removeCamera", {}), ("__init__", {}), (None, {}), ([], {})):
            self.assertEqual((what, more, self.ask("comando", "a", dict(what=what, **more))[0]), (what, more, 409))
        self.assertEqual(self.ask("comando", "outra", dict(what="mover", way="LEFT"))[0], 404)
        self.assertFalse(self.move.called or self.aim.called or self.goTo.called)
        self.backend.cameras[0]._status = "offline"
        self.assertIn("Espere", self.command("mover", way="LEFT")[1])

    def test_so_ver_desliga_o_controle(self):
        self.live_camera()
        self.access.setWebPassword("paginacasa", "paginacasa")
        self.assertTrue(self.access.webControl)
        self.backend._tick()
        self.assertTrue(self.access._server.cameras()[0]["control"])
        self.access.setWebControl(False)
        self.backend._tick()
        self.assertNotIn("control", self.access._server.cameras()[0])
        for view in ("comando", "eventos", "gravacoes", "foto"):
            self.assertEqual((view, self.ask(view, "a", dict(what="mover", way="LEFT"))[0]), (view, 403))
        self.assertFalse(self.move.called)
        self.access.setWebPassword("outrasenha", "outrasenha")  # trocar a senha nao religa
        self.assertFalse(self.access.webControl)

    def test_eventos_e_gravacoes_para_a_pagina(self):
        file = self.dir / "a.mp4"
        file.write_bytes(b"mp4")
        now, history = time.time(), self.backend._history
        history.save("a", str(file), now - 60, now - 10, 3, False)
        event = history.begin_event("a", now - 30, "person")
        history.end_event(event, now - 25)
        history.photo(event).write_bytes(b"jpg")
        history.begin_event("a", now - 500, "motion")
        code, answer = self.ask("eventos", "a")
        self.assertEqual((code, len(answer["events"])), (200, 2))
        first, second = answer["events"]
        self.assertEqual((first["title"], first["photo"], second["part"], second["photo"]), ("Pessoa", True, None, False))
        self.assertAlmostEqual(first["at"], 27, delta=0.2)
        self.assertEqual(self.ask("evento", str(event)), (200, history.photo(event)))
        self.assertEqual(self.ask("gravacao", str(first["part"])), (200, file))
        self.assertEqual(self.ask("gravacao", "999")[0], 404)
        self.assertEqual(self.ask("eventos", "outra")[0], 404)
        code, answer = self.ask("gravacoes", "a", dict(dia="../x"))
        self.assertEqual((code, answer["parts"][-1]["seconds"]), (200, 50))
        self.assertNotIn(str(self.dir), json.dumps(answer))
        self.assertEqual(self.ask("foto", "a")[0], 404)  # ainda sem imagem

    def test_nomes_usados_nas_telas_existem(self):
        for name in ("LockScreen", "AccessDialog"):
            text = (ROOT / "ui" / f"{name}.qml").read_text(encoding="utf-8")
            for word in set(re.findall(r"\baccess\.(\w+)", text)):
                meta = Access.staticMetaObject
                names = {bytes(meta.method(i).name()).decode() for i in range(meta.methodCount())}
                self.assertTrue(word in names or meta.indexOfProperty(word) >= 0, (name, word))


if __name__ == "__main__":
    unittest.main()
