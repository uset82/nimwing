"""Passive discovery. Agent arguments never specify an executable or network address."""

from __future__ import annotations

import os
import shutil

ROUTES = {"android": ("adb",), "iphone": ("usb", "airplay")}


def capabilities() -> dict:
    """No subprocess, permission change, server start, account lookup or device contact."""
    return {
        "android": {
            "transports": list(ROUTES["android"]),
            "adb_on_path": bool(shutil.which("adb")),
            "scrcpy_on_path": bool(shutil.which("scrcpy")),
            "companion_requested": os.getenv("NIMWING_ANDROID_COMPANION") == "1",
        },
        "iphone": {
            "transports": list(ROUTES["iphone"]),
            "ios_version_configured": bool(os.getenv("NIMWING_IOS_VERSION")),
            "usb_device_configured": bool(os.getenv("NIMWING_IOS_UDID")),
            "usb_requires": "iOS 18+, local Appium XCUITest, signed WebDriverAgent, RemoteXPC tunnel",
            "airplay_requires": "Paired local Manina bridge, AirPlay and Bluetooth LE AssistiveTouch",
        },
        "modes": ["dry-run", "drive"],
        "live_input": "Physical F8 per command. Resume locally after any pause.",
        "discovery": "Prerequisites only. A device is checked after local consent.",
    }


def resolve(device: str, transport: str, device_id: str) -> str:
    if device not in ROUTES:
        raise ValueError("Choose android or iphone.")
    choices = ROUTES[device]
    if transport == "auto":
        transport = choices[0]
    if transport not in choices:
        raise ValueError(f"Unsupported transport for {device}. Choose {' or '.join(choices)}.")
    if len(device_id) > 128 or (device_id and not device_id.isprintable()):
        raise ValueError("Invalid device identifier.")
    return transport


def create_adapter(transport, device_id, pause, stop):
    if transport == "adb":
        from .android import AndroidAdapter

        return AndroidAdapter(device_id, pause, stop)
    if transport == "usb":
        from .xcuitest import XCUITestAdapter

        return XCUITestAdapter(device_id, pause, stop)
    if transport == "airplay":
        from .airplay import AirPlayAdapter

        return AirPlayAdapter(device_id, pause, stop)
    raise ValueError("Unsupported phone connection.")
