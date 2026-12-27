"""Asset-Pfad für Entwicklung und das gepackte Windows-Programm."""

from __future__ import annotations

import sys
from pathlib import Path

REQUIRED_ASSETS = (
    "panel/chassis_background.svg",
    "panel/lcd_bezel.svg",
    "panel/banana_jack_red.svg",
    "panel/banana_jack_black.svg",
    "fonts/DigimessLCD5x7.ttf",
)


def assets_dir() -> Path:
    """Ordner mit SVGs und der LCD-Schrift. Im PyInstaller-Build liegt er unter sys._MEIPASS."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / "assets"
    return Path(__file__).resolve().parent.parent / "assets"


def asset_path(relative: str) -> Path:
    return assets_dir() / relative
