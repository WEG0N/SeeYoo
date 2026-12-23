"""Procura cameras na rede de casa. Nao faz login nem envia senha.

Baseado no discovery.py do YooFree. So a varredura das portas de video. O
anuncio das XMEye fica de fora: para ouvi-lo, o Windows pediria para abrir o
firewall, e a porta delas ja as entrega.
"""

import re
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from .core.dvrip import DEFAULT_PORT as XMEYE_PORT
from .core.rtsp import PROFILE_DVRIP, PROFILE_RTSP, PROFILE_YOOSEE

# 34567 = XMEye/iCSee, primeiro porque elas tambem atendem na 554;
# 554 = Yoosee e a maioria; 10554/10555 = O-KAM/VeePai/QC12
PORTS = (XMEYE_PORT, 554, 10554, 10555)
WORKERS = 96
CONNECT_SECS = 0.7
REPLY_SECS = 2.0


@dataclass
class Device:
    ip: str
    port: int
    label: str
    profile: str


def local_prefix():
    """Primeiros 3 octetos da rede local ("192.168.1."), ou ""."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # UDP: so escolhe a rota, nada e enviado
            ip = s.getsockname()[0]
    except OSError:
        return ""
    return "" if ip.startswith("127.") else ip.rsplit(".", 1)[0] + "."


def describe(ip, port, reply):
    """Decide o tipo pela resposta RTSP; None se quem atendeu nao fala RTSP."""
    if not reply.startswith("RTSP/1.0"):
        return None
    if "H264DVR" in reply:  # servidor das Xiongmai/iCSee
        return Device(ip, port, "Câmera iCSee/XMEye", PROFILE_RTSP)
    if "HIipCamera" in reply or "GWELL" in reply.upper():
        return Device(ip, port, "Câmera Yoosee", PROFILE_YOOSEE)
    if port != 554:
        return Device(ip, port, "Câmera O-KAM/VeePai", PROFILE_YOOSEE)
    # texto vindo da rede: so imprimivel e curto
    server = re.search(r"(?im)^server:[ \t]*(.*)$", reply)
    name = "".join(c for c in server[1] if c.isprintable())[:40].strip() if server else ""
    return Device(ip, port, name or "Câmera", PROFILE_YOOSEE)


def probe(ip, ports=PORTS):
    for port in ports:
        try:
            with socket.create_connection((ip, port), CONNECT_SECS) as s:
                if port == XMEYE_PORT:
                    return Device(ip, port, "Câmera iCSee/XMEye", PROFILE_DVRIP)
                s.settimeout(REPLY_SECS)
                s.sendall(f"DESCRIBE rtsp://{ip}:{port}/onvif1 RTSP/1.0\r\nCSeq: 1\r\n"
                          "Accept: application/sdp\r\n\r\n".encode())
                reply = s.recv(2048).decode("latin-1")
        except TimeoutError:
            continue
        except OSError:
            continue
        device = describe(ip, port, reply)
        if device:
            return device
    return None


def scan(on_found, on_progress, cancelled, hosts=None):
    """Varre a rede /24. Devolve False se o computador esta sem rede."""
    if hosts is None:
        prefix = local_prefix()
        if not prefix:
            return False
        hosts = [f"{prefix}{i}" for i in range(1, 255)]
    with ThreadPoolExecutor(WORKERS, thread_name_prefix="busca") as pool:
        jobs = [pool.submit(lambda ip=ip: None if cancelled() else probe(ip)) for ip in hosts]
        for done, job in enumerate(as_completed(jobs), 1):
            device = job.result()
            if cancelled():
                break
            if device:
                on_found(device)
            on_progress(done / len(hosts))
    return True
