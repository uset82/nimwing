"""One utterance using the built-in offline Windows recognizer. No audio file."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import subprocess

# Fixed script only. Speech and command text are never interpolated into a shell command.
_SPEECH = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$available = @([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers())
if (!$available.Count) { throw 'No local Windows speech recognizer installed.' }
$english = $available | Where-Object { $_.Culture.Name -eq 'en-US' } | Select-Object -First 1
if (!$english) { $english = $available[0] }
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($english)
try {
    $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    $engine.SetInputToDefaultAudioDevice()
    $answer = $engine.Recognize([TimeSpan]::FromSeconds(7))
    if ($answer) { [Console]::Write($answer.Text) }
} finally { $engine.Dispose() }
"""


async def listen() -> str:
    """Listen once on button press. Always stop recording on timeout or cancellation."""
    if os.name != "nt":
        raise RuntimeError("Voice input needs Windows Speech Recognition.")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    proc = await asyncio.create_subprocess_exec(
        str(shell),
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        _SPEECH,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=12)
    except TimeoutError as exc:
        raise RuntimeError("No speech detected. Try again or type a command.") from exc
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode:
        raise RuntimeError("Check your microphone and installed Windows speech language.")
    text = out.decode("utf-8").strip()
    if not text:
        raise RuntimeError("I didn't hear a command. Try again or type it.")
    return text
