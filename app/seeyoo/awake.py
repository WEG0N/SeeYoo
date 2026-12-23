"""Tela de vigia: a tela nao apaga e o computador nao dorme enquanto ela estiver aberta."""

import ctypes
import sys

_CONTINUOUS, _SYSTEM, _DISPLAY = 0x80000000, 0x1, 0x2


def keep(on):
    """Vale para a thread que chama; o Windows desfaz sozinho se o app fechar."""
    if sys.platform == "win32":
        flags = _CONTINUOUS | (_SYSTEM | _DISPLAY if on else 0)
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags))
