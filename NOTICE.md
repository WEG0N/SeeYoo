# SeeYoo

Versão modificada do **YooFree** (https://github.com/Wennington123/YooFree),
distribuída sob a mesma licença, **GPL-3.0-or-later** (arquivo `LICENSE.txt`).
Não é uma versão oficial do YooFree e não tem ligação com a Yoosee ou a Gwell.

## O que veio do YooFree

`app/seeyoo/core/`: `rtsp.py`, `h264.py`, `hevc.py` e `dvrip.py`, a partir do
código da versão 0.3.2 para computador. `app/tests/fake_dvrip.py` também.

## O que foi modificado (23/12/2026)

- `h264.py`: separa SPS, PPS e IDR colados no mesmo NAL (issue #63 do YooFree).
- `rtsp.py`: pede e entrega a trilha de som da câmera; reconhece H.264/H.265
  também pelas fatias comuns, sem depender de um quadro-chave no início.
- `onvif_ptz.py`: reconhece porta fechada no Windows e usa o comando RTSP.
- `discovery.py`: busca na rede refeita a partir da do YooFree, sem o anúncio XMEye.
- `dvrip.py`: mensagens novas, sem a parte das gravações do cartão.
- `dvrip_live.py`: câmeras XMEye/iCSee, refeito a partir de `dvrip_live.py`,
  `dvrip_ptz.py` e `dvrip_records.py` do YooFree, agora com som e com o
  movimento na mesma conexão.
- `muxer.py`: retirado; a gravação agora usa o FFmpeg (`media/writer.py`).
- `vault.py`: cofre com nome próprio (SeeYoo); lê o do YooFree só na importação.
- Todo o restante (`media/`, `ui/`, `camera.py`, `history.py`, `tray.py`,
  `startup.py`, `chime.py`, `access.py`, `hello.py`, `web.py`, `remote.py`, `update.py`, `assets/web/`,
  `main.py`) e a pasta `instalador/` são novos. Os sons de aviso foram criados para o SeeYoo.

## Câmeras XMEye/iCSee

Partes de `dvrip.py` e `dvrip_live.py` vêm de https://github.com/OpenIPC/python-dvr,
licença MIT, Copyright (c) 2017 Eliot Kent Woodrich (texto completo em `dvrip.py`).

## Bibliotecas do instalador

- Qt e PySide6, usados aqui sob a GPL-3.0 (também saem sob a LGPL-3.0). Código em
  https://code.qt.io/ e https://code.qt.io/cgit/pyside/pyside-setup.git
- FFmpeg, com x264 e x265 (GPL-2.0-or-later), pelo PyAV: https://github.com/PyAV-Org/PyAV
- Python (licença PSF), NumPy (BSD) e keyring (MIT). As licenças completas vão junto,
  na pasta `python` do programa instalado.

## Reconhecimento

- `app/seeyoo/assets/modelos/dfine-small.onnx`: modelo D-FINE Small (COCO), de
  https://github.com/Peterande/D-FINE, licença Apache 2.0; convertido para ONNX em
  https://huggingface.co/onnx-community/dfine_s_coco-ONNX
- ONNX Runtime (licença MIT), flatbuffers (Apache 2.0), packaging (Apache 2.0 ou
  BSD-2-Clause) e protobuf (BSD-3-Clause).
