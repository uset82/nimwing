"""Play one short, in-memory PCM utterance on a private Windows audio handle."""

from __future__ import annotations

import ctypes as c
import struct
import sys
import time
from collections.abc import Callable

_SECONDS = 45
MAX_BYTES = 48000 * 2 * _SECONDS + 65536
_WAVE_MAPPER = 0xFFFFFFFF
_WHDR_DONE = 1
_stuck = None


def _pcm(data, encoding, rate):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Invalid audio size.")
    if encoding == "wav":
        if data[:4] != b"RIFF" or data[8:12] != b"WAVE" or int.from_bytes(data[4:8], "little") != len(data) - 8:
            raise ValueError("Expected a complete WAVE file.")
        pos, rate = 12, None
        while pos + 8 <= min(65536, len(data)):
            tag, size = struct.unpack_from("<4sI", data, pos)
            pos += 8
            if pos + size > len(data):
                raise ValueError("Incomplete WAVE chunk.")
            if tag == b"fmt ":
                if rate is not None or size < 16:
                    raise ValueError("Invalid WAVE format.")
                kind, channels, rate, speed, align, bits = struct.unpack_from("<HHIIHH", data, pos)
                if (kind, channels, speed, align, bits) != (1, 1, 2 * rate, 2, 16):
                    raise ValueError("Expected mono 16-bit PCM.")
            if tag == b"data":
                data = data[pos : pos + size]
                break
            pos += size + size % 2
        else:
            raise ValueError("Missing WAVE audio.")
    elif encoding != "pcm" or data.lstrip().startswith(
        (b"RIFF", b"OggS", b"fLaC", b"ID3", b'{"', b"<html", b"<!DOCTYPE")
    ):
        raise ValueError("Expected raw PCM audio.")
    if type(rate) is not int or not 8000 <= rate <= 48000 or not 0 < len(data) <= rate * 2 * _SECONDS or len(data) % 2:
        raise ValueError("Invalid PCM rate, alignment or duration.")
    return data, rate


class _Header(c.Structure):
    _fields_ = [
        ("data", c.c_void_p),
        ("length", c.c_uint32),
        ("recorded", c.c_uint32),
        ("user", c.c_size_t),
        ("flags", c.c_uint32),
        ("loops", c.c_uint32),
        ("next", c.c_void_p),
        ("reserved", c.c_size_t),
    ]


def _winmm():
    if sys.platform != "win32":
        raise RuntimeError("Speech playback requires Windows.")
    api = c.WinDLL("winmm.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    handle, uint = c.c_void_p, c.c_uint32
    api.waveOutOpen.argtypes = [c.POINTER(handle), uint, c.c_void_p, c.c_size_t, c.c_size_t, uint]
    for fn in (api.waveOutPrepareHeader, api.waveOutWrite, api.waveOutUnprepareHeader):
        fn.argtypes = [handle, c.POINTER(_Header), uint]
    api.waveOutReset.argtypes = api.waveOutClose.argtypes = [handle]
    return api


def _check(code):
    if code:
        raise RuntimeError("Windows could not play the voice on this output device.")


def play(data: bytes, cancelled: Callable[[], bool], *, encoding: str = "wav", sample_rate: int = 24000) -> bool:
    """Run in a worker thread. Input is PCM16 little endian, mono. Caller owns the Nimwing lease."""
    global _stuck
    pcm, rate = _pcm(data, encoding, sample_rate)
    if cancelled():
        return False
    if _stuck is not None:
        raise RuntimeError("Windows did not release the previous audio buffer. Restart Nimwing.")
    api = _winmm()
    handle = c.c_void_p()
    fmt = struct.pack("<HHIIHHH", 1, 1, rate, 2 * rate, 2, 16, 0)  # WAVEFORMATEX
    buffer = c.create_string_buffer(pcm, len(pcm))
    header = _Header(c.addressof(buffer), len(pcm))
    params = handle, c.byref(header), c.sizeof(header)
    _check(api.waveOutOpen(c.byref(handle), _WAVE_MAPPER, fmt, 0, 0, 0))
    try:
        _check(api.waveOutPrepareHeader(*params))
        try:
            if cancelled():
                return False
            deadline = time.monotonic() + len(pcm) / (rate * 2) + 2
            _check(api.waveOutWrite(*params))
            while not cancelled() and time.monotonic() < deadline:
                if header.flags & _WHDR_DONE:
                    return True
                time.sleep(0.02)
            return False
        finally:
            if not header.flags & _WHDR_DONE:
                api.waveOutReset(handle)
            if api.waveOutUnprepareHeader(*params):
                _stuck = header, buffer
                raise RuntimeError("Windows did not release the audio buffer.")
    finally:
        _check(api.waveOutClose(handle))
