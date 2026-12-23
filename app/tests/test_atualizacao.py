"""Atualizacao pelo GitHub, sem ir a internet."""

import hashlib
import io
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_base import Base, app  # noqa: E402

from seeyoo import update  # noqa: E402
from seeyoo.store import Store  # noqa: E402

DATA = b"instalador" * 50_000
HASH = hashlib.sha256(DATA).hexdigest()


def release(tag="v9.1.0", **changes):
    asset = dict(name=update.FILE, size=len(DATA), digest="sha256:" + HASH,
                 browser_download_url=f"{update.PAGE}/releases/download/{tag}/{update.FILE}")
    asset.update(changes)
    return dict(tag_name=tag, draft=False, prerelease=False, assets=[asset])


class ChooseTests(unittest.TestCase):
    def test_versoes(self):
        self.assertEqual(update.read_version("v1.2"), (1, 2, 0))
        self.assertLess(update.read_version("1.9.0"), update.read_version("v1.10.0"))
        for bad in ("", None, "1", "v1.2.3-beta", "desktop-v0.3.2", "1.2.3.4", "x/1.2"):
            self.assertIsNone(update.read_version(bad), bad)

    def test_pega_a_maior_com_instalador(self):
        empty = dict(release("v9.5.0"), assets=[])
        found = update.newest([release("v9.1.0"), empty, dict(release("v9.9.0"), draft=True),
                               dict(release("v9.8.0"), prerelease=True), release("v9.2.0"), "lixo"])
        self.assertEqual((found["version"], found["sha256"]), ("9.2.0", HASH))
        self.assertIsNone(update.newest({"message": "Not Found"}))

    def test_recusa_o_que_nao_da_para_conferir(self):
        for bad in (dict(digest=None), dict(digest="md5:1"), dict(size=0), dict(size=True),
                    dict(size=update.MOST_FILE + 1), dict(name="Outro.exe"),
                    dict(browser_download_url="https://exemplo.com/" + update.FILE)):
            self.assertIsNone(update.newest([release(**bad)]), bad)


class DownloadTests(Base):
    def get(self, data):
        found = update.newest([release()])
        with mock.patch.object(update, "_open", lambda url, timeout: io.BytesIO(data)):
            return update.download(found, self.dir / "a")

    def test_confere_e_guarda(self):
        self.assertEqual(self.get(DATA).read_bytes(), DATA)

    def test_estragado_nao_fica_no_disco(self):
        for data in (DATA[:-1], DATA + b"x", b"y" + DATA[1:], b""):
            with self.assertRaises(update.UpdateError):
                self.get(data)
            self.assertEqual(list((self.dir / "a").iterdir()), [])

    def test_so_https(self):
        answer = mock.MagicMock()
        answer.geturl.return_value = "http://exemplo.com/x"
        with mock.patch.object(update.urllib.request, "urlopen", return_value=answer):
            with self.assertRaises(update.UpdateError):
                update._open("https://github.com/x", 1)


class UpdatesTests(Base):
    def setUp(self):
        super().setUp()
        self.store = Store(self.dir)
        self.u = update.Updates(self.store)
        self.addCleanup(self.u.close)
        self.told, self.left = [], []
        self.u.found.connect(self.told.append)
        self.u.quitAsked.connect(lambda: self.left.append(1))

    def pump(self, cond):
        end = time.monotonic() + 4
        while time.monotonic() < end and not cond():
            app.processEvents()
        self.assertTrue(cond())

    def answer(self, value):
        effect = dict(side_effect=value) if isinstance(value, Exception) else dict(return_value=value)
        return mock.patch.object(update, "fetch", **effect)

    def test_procura_sozinho_uma_vez_por_dia_e_avisa_uma_vez(self):
        with self.answer(update.newest([release()])) as fetch:
            self.u._maybe()
            self.pump(lambda: self.told)
            self.u._maybe()
            self.assertEqual(fetch.call_count, 1)
            self.store.prefs["update_checked"] -= update.EVERY + 1
            self.u._maybe()
            self.pump(lambda: time.time() - self.store.prefs["update_checked"] < 60)
            self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.told, ["9.1.0"])
        self.assertEqual((self.u.text, self.u.ready), ("A versão 9.1.0 está disponível.", True))

    def test_desligado_nao_procura(self):
        self.u.automatic = False
        with self.answer(None) as fetch:
            self.u._maybe()
            self.assertEqual(fetch.call_count, 0)
        self.assertFalse(update.Updates(Store(self.dir)).automatic)

    def test_sem_internet_so_fala_se_perguntaram(self):
        with self.answer(OSError()):
            self.u._look(asked=False)
            time.sleep(0.1)
            app.processEvents()
            self.assertEqual(self.u.text, "")
            self.u.check()
            self.pump(lambda: not self.u.busy)
        self.assertIn("internet", self.u.text)
        self.assertNotIn("update_checked", self.store.prefs)

    def test_versao_igual_ou_antiga(self):
        for tag in ("v" + update.__version__, "v0.0.1"):
            with self.answer(update.newest([release(tag)])):
                self.u.check()
                self.pump(lambda: not self.u.busy)
            self.assertEqual((self.u.ready, self.u.text),
                             (False, "Você já tem a versão mais nova."))

    def ready(self):
        with self.answer(update.newest([release()])):
            self.u.check()
            self.pump(lambda: self.u.ready)

    def test_copia_solta_abre_a_pagina(self):
        self.ready()
        self.assertEqual(self.u.button, "Ver no GitHub")
        with mock.patch.object(update, "QDesktopServices") as services:
            self.u.install()
        opened = services.openUrl.call_args.args[0].toString()
        self.assertTrue(opened.startswith(update.PAGE))

    def test_instalado_baixa_confere_e_chama(self):
        self.ready()
        with mock.patch.object(update.Updates, "installed", True), \
                mock.patch.object(update.subprocess, "Popen") as run, \
                mock.patch.object(update, "_open", lambda url, timeout: io.BytesIO(DATA)):
            self.assertEqual(self.u.button, "Atualizar para 9.1.0")
            self.u.install()
            self.pump(lambda: self.left)
        command = run.call_args.args[0]
        self.assertEqual(Path(command[0]).read_bytes(), DATA)
        self.assertEqual(command[1], "/atualizar")

    def test_arquivo_trocado_nao_roda(self):
        self.ready()
        with mock.patch.object(update.Updates, "installed", True), \
                mock.patch.object(update.subprocess, "Popen") as run, \
                mock.patch.object(update, "_open", lambda url, timeout: io.BytesIO(b"z" * len(DATA))):
            self.u.install()
            self.pump(lambda: not self.u.busy)
        self.assertEqual((run.called, self.left), (False, []))
        self.assertIn("não é o esperado", self.u.text)


if __name__ == "__main__":
    unittest.main()
