"""Botões do console lidos direto de /dev/input/event1 (mesmo mapa do Z3yt)."""
import os
import select
import struct

DEVICE = os.environ.get("JJ_INPUT", "/dev/input/event1")
EVENT = struct.Struct("<qqHHi")  # timeval (16 bytes) + tipo + código + valor

KEYS = {0x130: "A", 0x131: "B", 0x132: "Y", 0x133: "X", 0x134: "L1", 0x135: "R1",
        0x136: "SELECT", 0x137: "START", 0x138: "MENU", 0x13a: "L2", 0x13b: "R2"}

_fd = os.open(DEVICE, os.O_RDONLY | os.O_NONBLOCK)
_buffer = b""


def _decode(raw):
    _, _, kind, code, value = EVENT.unpack(raw)
    if kind == 1 and code in KEYS and value == 1:
        return KEYS[code], 1
    if kind == 3 and code == 0x11 and value:      # direcional vertical
        return "DY", -value                        # cima = +1, como no Z3yt
    if kind == 3 and code == 0x10 and value:      # direcional horizontal
        return "DX", value                         # direita = +1
    return None


_queue = []


def poll(timeout):
    """Devolve (botão, valor) ou None se nada foi apertado dentro do tempo."""
    global _buffer
    if _queue:
        return _queue.pop(0)
    ready, _, _ = select.select([_fd], [], [], timeout)
    if not ready:
        return None
    try:
        _buffer += os.read(_fd, EVENT.size * 32)
    except BlockingIOError:
        return None
    while len(_buffer) >= EVENT.size:
        raw, _buffer = _buffer[:EVENT.size], _buffer[EVENT.size:]
        decoded = _decode(raw)
        if decoded:
            _queue.append(decoded)
    return _queue.pop(0) if _queue else None


def flush():
    """Descarta o que foi apertado enquanto o emulador estava aberto."""
    global _buffer
    _buffer = b""
    _queue.clear()
    while True:
        try:
            if not os.read(_fd, 4096):
                break
        except (BlockingIOError, OSError):
            break
