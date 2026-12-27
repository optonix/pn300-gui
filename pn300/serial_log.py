"""Serielles Protokoll für den Hardwaretest. Datei unter ~/.pn300-gui/serial.log."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

_MAX_TAIL = 400


def log_path() -> Path:
    override = os.environ.get("PN300_SERIAL_LOG")
    if override is not None and override.strip():
        return Path(override.strip())
    return Path.home() / ".pn300-gui" / "serial.log"


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _visible(data: bytes) -> str:
    chars: list[str] = []
    for byte in data:
        if byte == 0x09:
            chars.append("<HT>")
        elif byte == 0x0A:
            chars.append("<LF>")
        elif byte == 0x0D:
            chars.append("<CR>")
        elif 32 <= byte < 127:
            chars.append(chr(byte))
        else:
            chars.append(f"<{byte:02X}>")
    return "".join(chars)


def _hex(data: bytes) -> str:
    return " ".join(f"{byte:02X}" for byte in data)


def write(kind: str, detail: str, raw: bytes | None = None) -> None:
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = f"{_stamp()} {kind} {detail}"
        if raw is not None:
            line += f" | {_hex(raw)} | {_visible(raw)}"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        return


def read_tail(limit: int = _MAX_TAIL) -> str:
    path = log_path()
    if not path.is_file():
        return f"Noch kein Protokoll unter {path}"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return f"Protokoll nicht lesbar: {exc}"
    if not lines:
        return f"Protokoll ist leer: {path}"
    return "\n".join(lines[-limit:])
