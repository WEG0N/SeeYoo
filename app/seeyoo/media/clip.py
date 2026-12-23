"""Copia um trecho das gravacoes para um video so, sem recomprimir."""

import shutil

import av

from .recorder import MIN_FREE

FRAME_SECS = 0.066


class FormatChanged(ValueError):
    pass


def _signature(stream):
    c = stream.codec_context
    return c.name, c.width, c.height, bytes(c.extradata or b"")


def export(parts, start, end, path, cancelled=lambda: False):
    """parts: [(arquivo, inicio, fim)] em ordem; start/end no mesmo relogio.

    Comeca no quadro-chave anterior a `start` (ate uns 4 s antes). Buracos entre as
    partes sao pulados. Devolve a duracao em segundos; 0 = nada salvo.
    """
    parts = [p for p in parts if p[2] > start and p[1] < end]
    if not parts:
        return 0
    if shutil.disk_usage(path.parent).free < MIN_FREE:
        raise OSError("pouco espaço livre no disco")
    done = False
    try:
        with av.open(str(path), "w", format="mp4", options={"movflags": "faststart"}) as out:
            seconds = _copy(parts, start, end, out, cancelled)
        done = seconds > 0 and not cancelled()
    finally:
        if not done:
            path.unlink(missing_ok=True)  # arquivo nosso, incompleto
    return seconds if done else 0


def _copy(parts, start, end, out, cancelled):
    video = audio = signature = None
    base = 0.0            # onde esta parte comeca no video novo
    last = {}             # ultimo dts de cada trilha, que so pode crescer
    for file, first, _ in parts:
        with av.open(str(file)) as source:
            v = source.streams.video[0]
            a = source.streams.audio[0] if source.streams.audio else None
            if video is None:
                signature = _signature(v)
                video = out.add_stream_from_template(v)
                if a is not None:
                    audio = out.add_stream_from_template(a)
                    rate = a.codec_context.sample_rate
            elif _signature(v) != signature or (a and audio and a.codec_context.sample_rate != rate):
                raise FormatChanged("a câmera mudou o formato do vídeo no meio do trecho; "
                                    "salve em duas partes")
            begin = max(0.0, start - first)
            if begin:
                source.seek(int(begin / v.time_base), stream=v, backward=True)
            zero, final, waiting = None, base, []
            streams = [v] if a is None or audio is None else [v, a]
            for packet in source.demux(streams):
                if packet.dts is None:
                    continue
                if cancelled():
                    return 0
                at = float(packet.pts * packet.time_base)
                if packet.stream is v:
                    if at > end - first:
                        break
                    if zero is None:
                        if not packet.is_keyframe:
                            continue
                        zero = at
                        for held in waiting:
                            _put(out, held, audio, zero, base, last)
                    final = base + at - zero + FRAME_SECS
                    _put(out, packet, video, zero, base, last)
                elif zero is None:
                    waiting.append(packet)
                else:
                    _put(out, packet, audio, zero, base, last)
            base = final
    return base


def _put(out, packet, stream, zero, base, last):
    shift = round((base - zero) / packet.time_base)
    dts = packet.dts + shift
    if dts < 0 or dts <= last.get(stream.index, -1):
        return
    last[stream.index] = dts
    packet.pts += shift
    packet.dts = dts
    packet.stream = stream
    out.mux(packet)
