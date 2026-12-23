"""Windows Hello (rosto, dedo ou PIN), pela interface COM do proprio Windows.

Toda chamada roda numa thread curta: a resposta pode levar o tempo que a pessoa
quiser. Sem Windows Hello, `available` responde False e nada mais acontece.
"""

import ctypes
import logging
import threading
import time
import uuid
from ctypes import wintypes

CLASS = "Windows.Security.Credentials.UI.UserConsentVerifier"
_STATICS = "af4f3f91-564c-4ddc-b8b5-973447627c65"  # IUserConsentVerifierStatics
_INTEROP = "39e050c3-4e74-441a-8dc0-b81104df949c"  # IUserConsentVerifierInterop
_ASYNC_INFO = "00000036-0000-0000-c000-000000000046"
_ASYNC_RESULT = "fd596ffd-2318-558f-9dbe-d21df43764a5"  # IAsyncOperation<...VerificationResult>
_STARTED, _COMPLETED = 0, 1
CHECK_SECS = 5
ASK_SECS = 120

_POINTER = ctypes.c_void_p


def _guid(text):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _call(this, index, *args):
    """Metodo de numero `index` da interface; levanta OSError se ele falhar."""
    table = ctypes.cast(this, ctypes.POINTER(ctypes.POINTER(_POINTER))).contents
    kinds = [type(a) if isinstance(a, ctypes._SimpleCData) else _POINTER for a in args]
    method = ctypes.WINFUNCTYPE(ctypes.c_long, _POINTER, *kinds)(table[index])
    code = method(this, *args)
    if code < 0:
        raise OSError(f"0x{code & 0xFFFFFFFF:08X}")


def _release(this):
    if this:
        table = ctypes.cast(this, ctypes.POINTER(ctypes.POINTER(_POINTER))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, _POINTER)(table[2])(this)


class _Text:
    """HSTRING que se apaga sozinha."""

    def __init__(self, text):
        self.value = _POINTER()
        size = len(text.encode("utf-16-le")) // 2
        _check(_combase().WindowsCreateString(ctypes.c_wchar_p(text), ctypes.c_uint32(size),
                                              ctypes.byref(self.value)))

    def __enter__(self):
        return self.value

    def __exit__(self, *_):
        _combase().WindowsDeleteString(self.value)


def _combase():
    return ctypes.WinDLL("combase")


def _check(code):
    if ctypes.c_long(code).value < 0:
        raise OSError(f"0x{code & 0xFFFFFFFF:08X}")


def _wait(operation, secs):
    """Resultado (numero) da operacao; OSError se falhar ou passar do tempo."""
    info = _POINTER()
    _call(operation, 0, ctypes.byref(_guid(_ASYNC_INFO)), ctypes.byref(info))
    try:
        end, status = time.monotonic() + secs, ctypes.c_int(_STARTED)
        while True:
            _call(info, 7, ctypes.byref(status))
            if status.value != _STARTED:
                break
            if time.monotonic() > end:
                _call(info, 9)  # cancela: a janela do Windows some
                raise OSError("sem resposta")
            time.sleep(0.05)
        if status.value != _COMPLETED:
            raise OSError(f"estado {status.value}")
        result = ctypes.c_int(-1)
        _call(operation, 8, ctypes.byref(result))
        return result.value
    finally:
        _release(info)


def _run(iid, start, secs):
    """Abre a fabrica, inicia a operacao com `start(fabrica, saida)` e espera."""
    combase = _combase()
    begun = combase.RoInitialize(1) in (0, 1)  # varias threads; 1 = ja estava aberto
    factory, operation = _POINTER(), _POINTER()
    try:
        with _Text(CLASS) as name:
            _check(combase.RoGetActivationFactory(name, ctypes.byref(_guid(iid)),
                                                  ctypes.byref(factory)))
        start(factory, operation)
        return _wait(operation, secs)
    finally:
        _release(operation)
        _release(factory)
        if begun:
            combase.RoUninitialize()


def available():
    """Ha rosto, dedo ou PIN configurado e liberado? Pode levar um instante."""
    try:
        return _run(_STATICS, lambda f, out: _call(f, 6, ctypes.byref(out)), CHECK_SECS) == 0
    except (OSError, AttributeError) as e:
        logging.info("windows hello: %s", e)
        return False


def verify(window, message):
    """Mostra a janela do Windows por cima de `window`. True so se a pessoa foi reconhecida."""
    def start(factory, out):
        with _Text(message) as text:
            _call(factory, 6, wintypes.HWND(window), text, ctypes.byref(_guid(_ASYNC_RESULT)),
                  ctypes.byref(out))
    try:
        return _run(_INTEROP, start, ASK_SECS) == 0
    except (OSError, AttributeError) as e:
        logging.warning("windows hello: %s", e)
        return False


def in_background(work, answer):
    """Roda `work()` numa thread e entrega o resultado em `answer`."""
    def run():
        result = work()
        try:
            answer(result)
        except RuntimeError:
            pass  # o app fechou antes da resposta

    threading.Thread(target=run, name="windows-hello", daemon=True).start()
