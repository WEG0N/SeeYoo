"""Som proprio para o aviso de cada camera, no lugar do som do Windows."""

import ctypes
import logging
import os
import winsound
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import Qt, QTimer

FOLDER = Path(__file__).resolve().parent / "assets" / "sons"
WINDOWS, SILENT = "windows", "mudo"
NAMES = ((WINDOWS, "Som do Windows"), ("sino", "Sino"), ("toque", "Dois toques"),
         ("alarme", "Alarme"), (SILENT, "Sem som"))

_NIM_MODIFY, _NIF_INFO = 1, 0x10
_NIIF_USER, _NIIF_NOSOUND, _NIIF_LARGE_ICON = 0x4, 0x10, 0x20
_ICON_SIDE = 64
_ICON_LIFE_MS = 30_000


class _NotifyIconData(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]


def play(name):
    flags = winsound.SND_ASYNC | winsound.SND_NODEFAULT
    try:
        if name == WINDOWS:
            winsound.PlaySound("Notification.Default", flags | winsound.SND_ALIAS)
        elif name != SILENT:
            winsound.PlaySound(str(FOLDER / f"{name}.wav"), flags | winsound.SND_FILENAME)
    except RuntimeError as e:  # sem placa de som
        logging.warning("som do aviso: %s", e)


def _tray_window():
    """A janela invisivel que o Qt criou para o icone perto do relogio."""
    user32, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        pid, name = wintypes.DWORD(), ctypes.create_unicode_buffer(200)
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        if pid.value == os.getpid():
            user32.GetClassNameW(wintypes.HWND(hwnd), name, 200)
            if "TrayIconMessageWindow" in name.value:
                found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found[0] if found else None


def show_silent(title, text, image):
    """Aviso do Windows sem o som dele. False = nao deu; use o do Qt."""
    window = _tray_window()
    if window is None or image.isNull():
        return False
    side = _ICON_SIDE
    small = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                         Qt.TransformationMode.SmoothTransformation)
    small = small.copy((small.width() - side) // 2, (small.height() - side) // 2, side, side)
    icon = small.toHICON()
    data = _NotifyIconData()
    data.cbSize = ctypes.sizeof(data)
    data.hWnd, data.uID, data.uFlags = window, 0, _NIF_INFO
    data.szInfoTitle, data.szInfo = title[:63], text[:255]
    data.dwInfoFlags = _NIIF_USER | _NIIF_NOSOUND | _NIIF_LARGE_ICON
    data.hBalloonIcon = int(icon)
    shown = bool(ctypes.windll.shell32.Shell_NotifyIconW(_NIM_MODIFY, ctypes.byref(data)))
    # o Windows le a foto depois de responder: apagar agora faz o aviso sumir sem erro
    QTimer.singleShot(_ICON_LIFE_MS, lambda: ctypes.windll.user32.DestroyIcon(
        wintypes.HICON(int(icon))))
    return shown
