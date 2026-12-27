"""Prüft, ob SVGs und die LCD-Schrift im gepackten dist-Ordner liegen."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pn300_gui.assets import REQUIRED_ASSETS


def _exe_candidates(dist: Path) -> list[Path]:
    return sorted(dist.rglob("PN300.exe")) + sorted(dist.rglob("PN300"))


def _loose_hits(dist: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for relative in REQUIRED_ASSETS:
        matches = list(dist.rglob(Path(relative).name))
        for match in matches:
            if match.as_posix().endswith(relative) or match.name == Path(relative).name:
                found[relative] = match
                break
    return found


def _archive_names(exe: Path) -> set[str]:
    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError:
        return set()
    try:
        archive = CArchiveReader(str(exe))
    except Exception:
        return set()
    names: set[str] = set()
    toc = getattr(archive, "toc", None)
    raw = []
    if toc is None:
        return names
    if hasattr(toc, "data"):
        raw = list(toc.data)
    elif hasattr(toc, "items"):
        raw = [key for key, _value in toc.items()]
    else:
        try:
            raw = list(toc)
        except TypeError:
            raw = []
    for item in raw:
        if isinstance(item, tuple):
            names.add(str(item[0]).replace("\\", "/"))
        else:
            names.add(str(item).replace("\\", "/"))
    return names


def missing_assets(dist: Path) -> list[str]:
    loose = _loose_hits(dist)
    archived: set[str] = set()
    for exe in _exe_candidates(dist):
        if exe.is_file():
            archived |= _archive_names(exe)
    missing = []
    for relative in REQUIRED_ASSETS:
        if relative in loose:
            continue
        needle = relative.replace("\\", "/")
        name = Path(relative).name
        if any(entry.endswith(needle) or entry.endswith("/" + name) or entry == name or entry.endswith("assets/" + needle) for entry in archived):
            continue
        missing.append(relative)
    return missing


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    dist = Path(args[0]) if args else Path("dist")
    if not dist.exists():
        print(f"dist fehlt: {dist}", file=sys.stderr)
        return 1
    missing = missing_assets(dist)
    if missing:
        print("Im Paket fehlen:", ", ".join(missing), file=sys.stderr)
        return 1
    print("SVGs und LCD-Schrift sind im Paket.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
