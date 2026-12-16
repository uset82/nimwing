"""Test the memory stream and native lifecycle without touching an audio device."""

import ctypes as c
import struct
from unittest.mock import Mock

import pytest

from freefall import skydive_playback as audio

_PCM = b"\x00\x00\xf1\xff" * 500


def _wav(data=_PCM, *, kind=1, channels=1, rate=24000, bits=16):
    fmt = struct.pack("<HHIIHH", kind, channels, rate, rate * 2, 2, bits)
    chunks = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + b"JUNK\x03\0\0\0abc\0"
    chunks += b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(chunks)) + chunks


@pytest.fixture(autouse=True)
def driver(monkeypatch):
    api = Mock()
    for action in ("Open", "PrepareHeader", "Write", "Reset", "UnprepareHeader", "Close"):
        getattr(api, "waveOut" + action).return_value = 0

    def open_handle(handle, device, fmt, callback, instance, flags):
        c.cast(handle, c.POINTER(c.c_void_p))[0] = 89
        return 0

    api.waveOutOpen.side_effect = open_handle
    monkeypatch.setattr(audio, "_winmm", lambda: api)
    monkeypatch.setattr(audio, "_stuck", None)
    return api


@pytest.mark.parametrize(("encoding", "data", "rate"), [("wav", _wav(), 24000), ("pcm", _PCM, 44100)])
def test_mono_speech_plays_once_in_memory(driver, encoding, data, rate):
    def write(handle, pointer, size):
        header = c.cast(pointer, c.POINTER(audio._Header)).contents
        assert handle.value == 89 and size == c.sizeof(header)
        assert c.string_at(header.data, header.length) == _PCM
        header.flags |= 1
        return 0

    driver.waveOutWrite.side_effect = write
    assert audio.play(data, lambda: False, encoding=encoding, sample_rate=44100)
    assert struct.unpack("<HHIIHHH", driver.waveOutOpen.call_args.args[2]) == (1, 1, rate, 2 * rate, 2, 16, 0)
    assert [entry[0] for entry in driver.mock_calls] == [
        "waveOutOpen",
        "waveOutPrepareHeader",
        "waveOutWrite",
        "waveOutUnprepareHeader",
        "waveOutClose",
    ]


@pytest.mark.parametrize(
    ("data", "encoding", "rate"),
    [
        ("C:/voice.wav", "wav", 24000),
        (b"", "pcm", 24000),
        (_PCM + b"\0", "pcm", 44100),
        (b"\0" * (audio.MAX_BYTES + 2), "pcm", 48000),
        (b"\0" * (45 * 16000 + 2), "pcm", 8000),
        (_PCM, "mp3", 44100),
        (_PCM, "pcm", 7999),
        (_PCM, "pcm", 48001),
        (_PCM, "pcm", 24000.0),
        (_wav(), "pcm", 24000),
        (b'{"error":"forbidden"} ', "pcm", 24000),
        (_PCM, "wav", 24000),
        (_wav(kind=3), "wav", 24000),
        (_wav(bits=12), "wav", 24000),
        (_wav(channels=2), "wav", 24000),
        (_wav(rate=96000), "wav", 24000),
        (_wav(data=b""), "wav", 24000),
        (_wav()[:-2], "wav", 24000),
        (_wav().replace(b"data", b"JUNK"), "wav", 24000),
        (_wav().replace(b"data", b"data\xff\xff\xff\xff")[:-4], "wav", 24000),
    ],
)
def test_reject_bad_stream_before_playback(driver, data, encoding, rate):
    with pytest.raises(ValueError):
        audio.play(data, lambda: False, encoding=encoding, sample_rate=rate)
    driver.waveOutOpen.assert_not_called()


def test_early_cancellation(driver):
    assert not audio.play(_PCM, lambda: True, encoding="pcm")
    driver.waveOutOpen.assert_not_called()
    assert not audio.play(_wav(), lambda: driver.waveOutPrepareHeader.called)
    driver.waveOutWrite.assert_not_called()
    driver.waveOutUnprepareHeader.assert_called_once()
    driver.waveOutClose.assert_called_once()


@pytest.mark.parametrize("reason", ["cancel", "timeout"])
def test_reset_only_our_handle_before_freeing_the_buffer(driver, reason, monkeypatch):
    clock = Mock(monotonic=Mock(side_effect=[1, 1, 100]))
    monkeypatch.setattr(audio, "time", clock)
    assert not audio.play(_wav(), lambda: reason == "cancel" and clock.sleep.called)
    assert [entry[0] for entry in driver.mock_calls][-3:] == [
        "waveOutReset",
        "waveOutUnprepareHeader",
        "waveOutClose",
    ]
    assert driver.waveOutReset.call_args.args[0].value == 89


@pytest.mark.parametrize("step", ["waveOutPrepareHeader", "waveOutWrite", "waveOutUnprepareHeader"])
def test_device_errors_close_private_handle_and_prevent_unsafe_reuse(driver, step):
    getattr(driver, step).return_value = 1
    with pytest.raises(RuntimeError):
        audio.play(_wav(), lambda: driver.waveOutWrite.called)
    driver.waveOutClose.assert_called_once()
    if step == "waveOutUnprepareHeader":
        with pytest.raises(RuntimeError, match="Restart"):
            audio.play(_wav(), lambda: False)
        driver.waveOutOpen.assert_called_once()
