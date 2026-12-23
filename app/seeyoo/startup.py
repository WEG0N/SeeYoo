"""Abrir junto com o Windows, escondido perto do relogio (so para este usuario)."""

import sys
import winreg
from pathlib import Path

NAME = "SeeYoo"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
# onde o Gerenciador de Tarefas anota o que a pessoa desligou por la
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


def command():
    python = Path(sys.executable).with_name("pythonw.exe")
    main = Path(__file__).resolve().parents[1] / "main.py"
    return f'"{python}" "{main}" --escondido'


def _read(key):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, NAME)[0]
    except OSError:
        return None


def _delete(key):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, NAME)
    except FileNotFoundError:
        pass


def enabled():
    state = _read(APPROVED)
    blocked = bool(state) and bool(state[0] & 1)  # impar = desligado no Gerenciador
    return _read(RUN) is not None and not blocked


def set_enabled(on):
    """OSError se o Windows nao deixar."""
    if not on:
        _delete(RUN)
        return
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
        winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command())
    _delete(APPROVED)


def refresh():
    """A pasta do SeeYoo mudou de lugar: corrige o caminho anotado."""
    if _read(RUN) not in (None, command()):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command())
