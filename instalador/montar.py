"""Monta o instalador do SeeYoo: copia enxuta -> zip -> SeeYoo-Instalador.exe.

Uso, na pasta que tem `app` e `python`:
    python\\python.exe instalador\\montar.py [--so-copia]

Precisa so do Windows: o compilador C# vem com o .NET Framework do sistema.
"""

import argparse
import compileall
import hashlib
import mmap
import os
import py_compile
import re
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "saida"
COPY = OUT / "copia"
NET = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319"

SITE = "Lib/site-packages"
QT = SITE + "/PySide6"

# pastas inteiras de site-packages; o resto (ferramentas, conversores) fica de fora
PACKAGES = ("av", "av.libs", "keyring", "jaraco", "more_itertools", "win32ctypes",
            "numpy", "numpy.libs", "shiboken6")
SKIP_PYTHON = {"python.cat", "_msi.pyd"}
QT_MODULES = ("QtCore", "QtGui", "QtMultimedia", "QtNetwork", "QtQml", "QtWidgets")
QT_PLUGINS = ("iconengines/qsvgicon", "imageformats/qico", "imageformats/qjpeg",
              "imageformats/qsvg", "multimedia/ffmpegmediaplugin",
              "multimedia/windowsmediaplugin", "platforms/qwindows", "platforms/qoffscreen",
              "styles/qmodernwindowsstyle", "tls/qschannelbackend")
QT_QML = ("QtCore", "QtMultimedia", "QtQml", "QtQuick/Controls/Basic", "QtQuick/Controls/impl",
          "QtQuick/Dialogs", "QtQuick/Layouts", "QtQuick/Shapes", "QtQuick/Templates",
          "QtQuick/Window", "Qt/labs/folderlistmodel")
JUNK_DIRS = {"__pycache__", "tests", "_pyinstaller", "f2py", "typing", "doc", "include", "designer"}
JUNK_FILES = re.compile(r"(\.(pyi|pxd|pyx|h|c|cpp|lib|a|exe|qmltypes|pdb|typed)$)"
                        r"|^(RECORD|INSTALLER|REQUESTED|direct_url\.json)$")
VC = re.compile(r"^(vcruntime|msvcp|concrt|vccorlib)", re.I)


def imports(path):
    """DLLs que um .dll/.pyd pede, inclusive as de carga atrasada."""
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        u16, u32 = (lambda o: struct.unpack_from("<H", m, o)[0]), (
            lambda o: struct.unpack_from("<I", m, o)[0])
        pe = u32(0x3C)
        if m[:2] != b"MZ" or m[pe:pe + 4] != b"PE\0\0":
            return set()
        opt, count = pe + 24, u16(pe + 6)
        dirs = opt + (112 if u16(opt) == 0x20B else 96)
        table = opt + u16(pe + 20)
        sections = [(u32(s + 12), max(u32(s + 8), u32(s + 16)), u32(s + 20))
                    for s in range(table, table + 40 * count, 40)]

        def place(rva):
            return next((raw + rva - va for va, size, raw in sections if va <= rva < va + size), 0)

        found = set()
        for index, step, name in ((1, 20, 12), (13, 32, 4)):
            at = place(u32(dirs + 8 * index)) if u32(dirs + 8 * index) else 0
            while at and u32(at + name):
                start = place(u32(at + name))
                found.add(m[start:m.find(b"\0", start)].decode("ascii", "replace"))
                at += step
        return found


class Copy:
    def __init__(self, source, target):
        self.source, self.target = source, target

    def file(self, rel):
        to = self.target / rel
        if not to.exists():
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.source / rel, to)

    def tree(self, rel, keep=lambda p: True):
        base = self.source / rel
        if not base.is_dir():
            sys.exit(f"Falta a pasta {base}")
        for path in base.rglob("*"):
            inside = path.relative_to(base)
            if (path.is_file() and not JUNK_DIRS & set(inside.parts[:-1])
                    and not JUNK_FILES.search(path.name) and keep(path)):
                self.file(path.relative_to(self.source))


def copy_python(python, target):
    c = Copy(python, target)
    for path in python.iterdir():
        if path.is_file() and path.name not in SKIP_PYTHON:
            c.file(path.name)
    for name in PACKAGES:
        c.tree(f"{SITE}/{name}")
    c.tree(f"{SITE}/onnxruntime/capi")
    for name in ("__init__.py", "LICENSE", "ThirdPartyNotices.txt"):
        c.file(f"{SITE}/onnxruntime/{name}")
    # sem os .spdx/.cdx.json do Qt; as licencas ficam
    for info in (python / SITE).glob("*.dist-info"):
        if not info.name.startswith(("protobuf", "flatbuffers", "packaging")):
            c.tree(f"{SITE}/{info.name}", lambda p: ".spdx" not in p.name and ".cdx" not in p.name)

    for path in (python / QT).glob("*.py"):
        c.file(f"{QT}/{path.name}")
    for name in QT_MODULES:
        c.file(f"{QT}/{name}.pyd")
    for name in QT_PLUGINS:
        c.file(f"{QT}/plugins/{name}.dll")
    c.tree(f"{QT}/qml/QtQuick", lambda p: p.parent.name == "QtQuick")
    for name in QT_QML:
        c.tree(f"{QT}/qml/{name}")

    # daqui para baixo, so as DLLs que alguem pede
    where = {}
    for folder in (python, python / SITE / "shiboken6", python / QT):
        for path in folder.glob("*.dll"):
            where[path.name.lower()] = path
    seen, todo, missing = set(), [p for p in target.rglob("*") if p.suffix in (".dll", ".pyd", ".exe")], set()
    local = {p.name.lower() for p in todo}
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        for name in imports(path):
            low = name.lower()
            # o runtime do C++ vai junto mesmo que este PC tenha o dele
            if low in where:
                rel = where[low].relative_to(python)
                if not (target / rel).exists():
                    c.file(rel)
                    todo.append(target / rel)
            elif low not in local and VC.match(low):
                missing.add(f"{low} (pedida por {path.name})")
    if missing:
        sys.exit("Faltam DLLs do C++: " + ", ".join(sorted(missing)))


def copy_app(target):
    c = Copy(ROOT, target)
    for path in (ROOT / "app").rglob("*"):
        rel = path.relative_to(ROOT)
        if path.is_file() and not {"__pycache__", "tests", "tools"} & set(rel.parts):
            c.file(rel)
    for name in ("LICENSE.txt", "NOTICE.md"):
        c.file(name)
    if not (target / "app/seeyoo/assets/modelos/dfine-small.onnx").is_file():
        sys.exit("Falta o modelo app/seeyoo/assets/modelos/dfine-small.onnx (veja o README)")


def version():
    text = (ROOT / "app/seeyoo/__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__ = "(\d+\.\d+\.\d+)"', text)[1]


def compile_code(target):
    """.pyc pronto abre mais rapido; sem o caminho deste PC dentro."""
    done = compileall.compile_dir(
        target, quiet=1, force=True, stripdir=str(target), workers=0,
        invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    if not done:
        sys.exit("Algum .py nao compila")


def check_private(target):
    """Nada deste PC pode ir junto."""
    words = {os.environ.get("USERNAME", ""), Path.home().name}
    marks = [f"{sep}{w}{sep}".encode(enc) for w in words if w for sep in ("\\", "/")
             for enc in ("utf-8", "utf-16-le")]
    bad = [p for p in target.rglob("*") if p.is_file() and p.suffix not in (".dll", ".onnx")
           and any(m in p.read_bytes() for m in marks)]
    if bad:
        sys.exit("Caminho deste PC dentro de: " + ", ".join(map(str, bad[:10])))


def try_copy(target):
    """Abre a copia de verdade, sem janela: pega peca que ficou de fora."""
    code = ("import main, onnxruntime, av, keyring.backends.Windows; from seeyoo import web;"
            "from pathlib import Path; base = Path(web.__file__).parent / 'assets' / 'web';"
            "lost = [n for n, _ in web.FILES.values() if not (base / n).is_file()];"
            "assert not lost, lost;"
            "from PySide6.QtWidgets import QApplication; from PySide6.QtQml import QQmlEngine, QQmlComponent;"
            "a = QApplication([]); e = QQmlEngine();"
            "c = QQmlComponent(e, str(Path(web.__file__).parent / 'ui' / 'Main.qml'));"
            "assert not c.isError(), c.errorString(); print('copia abre')")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "SEEYOO"))}
    env.update(QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([target / "python/python.exe", "-c", code], env=env, cwd=target,
                          capture_output=True, text=True, errors="replace")
    if done.returncode:
        sys.exit("A copia nao abre: " + done.stderr[-1500:])
    print(done.stdout.strip())


def pack(target, path):
    files = sorted(p for p in target.rglob("*") if p.is_file())
    total = sum(p.stat().st_size for p in files)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            info = zipfile.ZipInfo(p.relative_to(target).as_posix(), (2026, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0
            z.writestr(info, p.read_bytes())
    return len(files), total


def csc(out, sources, *extra):
    wpf = NET / "WPF"
    refs = [wpf / "PresentationFramework.dll", wpf / "PresentationCore.dll",
            wpf / "WindowsBase.dll", NET / "System.Xaml.dll", NET / "System.dll",
            NET / "System.Core.dll", NET / "System.Windows.Forms.dll", NET / "System.Drawing.dll",
            NET / "System.IO.Compression.dll"]
    done = subprocess.run(
        [NET / "csc.exe", "/nologo", "/target:winexe", "/platform:anycpu", "/optimize+", "/codepage:65001",
         f"/out:{out}", f"/win32icon:{ROOT / 'app/seeyoo/assets/icon.ico'}",
         f"/win32manifest:{HERE / 'instalador.manifest'}",
         *[f"/reference:{r}" for r in refs], *extra, *sources],
        capture_output=True, text=True, encoding="cp850", errors="replace")
    if done.returncode:
        sys.exit(done.stdout + done.stderr)


def build(number):
    info = OUT / "versao.cs"
    info.write_text(
        "using System.Reflection;\n"
        '[assembly: AssemblyTitle("SeeYoo")]\n[assembly: AssemblyProduct("SeeYoo")]\n'
        '[assembly: AssemblyDescription("Instalador do SeeYoo")]\n'
        '[assembly: AssemblyCopyright("GPL-3.0-or-later")]\n'
        f'[assembly: AssemblyVersion("{number}.0")]\n[assembly: AssemblyFileVersion("{number}.0")]\n',
        encoding="utf-8")
    common = [info, HERE / "Comum.cs"]
    remover = OUT / "Desinstalar.exe"
    csc(remover, [*common, HERE / "Desinstalar.cs"])
    shutil.copyfile(remover, COPY / "Desinstalar.exe")
    count, total = pack(COPY, OUT / "SeeYoo.zip")
    setup = OUT / "SeeYoo-Instalador.exe"
    csc(setup, [*common, HERE / "Instalar.cs"], f"/resource:{OUT / 'SeeYoo.zip'},SeeYoo.zip")
    digest = hashlib.sha256(setup.read_bytes()).hexdigest()
    (OUT / "SHA256.txt").write_text(f"{digest}  {setup.name}\n", encoding="ascii")
    print(f"{count} arquivos, {total / 1e6:.0f} MB instalados")
    print(f"{setup.name} {number}: {setup.stat().st_size / 1e6:.0f} MB, SHA-256 {digest}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--so-copia", action="store_true", help="para antes do instalador")
    args = parser.parse_args()
    if COPY.exists():
        shutil.rmtree(COPY)
    copy_python(ROOT / "python", COPY / "python")
    copy_app(COPY)
    compile_code(COPY)
    check_private(COPY)
    try_copy(COPY)
    size = sum(p.stat().st_size for p in COPY.rglob("*") if p.is_file())
    print(f"copia enxuta: {size / 1e6:.0f} MB em {COPY}")
    if not args.so_copia:
        build(version())


if __name__ == "__main__":
    main()
