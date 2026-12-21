"""Songverwaltung: Ausgabeordner, direktes Speichern, Liste der erzeugten Songs, Löschen."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .formats import sng

DEFAULTS = {"output_dir": "", "subfolder": "FretForge", "auto_save": True}
_TAGS = re.compile(r"<[^>]+>")
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _settings_file() -> Path:
    return Path(os.environ.get("FRETFORGE_WORKDIR", tempfile.gettempdir())) / "settings.json"


def load_settings() -> dict:
    out = dict(DEFAULTS)
    env_dir = os.environ.get("FRETFORGE_OUTPUT_DIR", "")
    if env_dir:
        out["output_dir"] = env_dir
    try:
        out.update({k: v for k, v in json.loads(_settings_file().read_text(encoding="utf-8")).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return out


def save_settings(output_dir: str | None = None, subfolder: str | None = None, auto_save: bool | None = None) -> dict:
    cur = load_settings()
    if output_dir is not None:
        d = output_dir.strip().strip('"')
        if d:
            path = Path(d).expanduser()
            if not path.is_absolute():
                raise ValueError("Bitte einen vollständigen Ordnerpfad angeben (z. B. C:\\Clone Hero\\Songs).")
            path.mkdir(parents=True, exist_ok=True)
            if not os.access(path, os.W_OK):
                raise ValueError("In diesen Ordner darf nicht geschrieben werden.")
            d = str(path)
        cur["output_dir"] = d
    if subfolder is not None:
        sub = _BAD.sub("", subfolder).strip(" .")
        cur["subfolder"] = sub
    if auto_save is not None:
        cur["auto_save"] = bool(auto_save)
    f = _settings_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return cur


def candidates() -> list[str]:
    """Wo Clone Hero seine Songs üblicherweise sucht; nur vorhandene Ordner."""
    home = Path.home()
    names = [home / "Clone Hero" / "Songs", home / "Documents" / "Clone Hero" / "Songs", home / "Clone Hero" / "songs",
             home / "Music" / "Clone Hero", home / "Documents" / "Clone Hero" / "songs"]
    if os.name == "nt":
        for drive in "CDE":
            names += [Path(f"{drive}:/Clone Hero/Songs"), Path(f"{drive}:/Clone Hero/songs")]
    seen, out = set(), []
    for n in names:
        try:
            if n.is_dir() and str(n).lower() not in seen:
                seen.add(str(n).lower())
                out.append(str(n))
        except OSError:
            pass
    return out


def managed_dir(settings: dict | None = None) -> Path | None:
    s = settings or load_settings()
    if not s["output_dir"]:
        return None
    return Path(s["output_dir"]) / s["subfolder"] if s["subfolder"] else Path(s["output_dir"])


def plain(text: str) -> str:
    """Ohne Farb-Tags, wie die Oberfläche den Titel zeigen soll."""
    return _TAGS.sub("", text)


def _ours(path: Path) -> bool:
    try:
        meta, _, _ = sng.read_info(path)
        return meta.get("charter", "") == "FretForge"
    except (OSError, ValueError):
        return False


def save_song(data: bytes, artist: str, title: str, previous: str | None = None) -> Path:
    """Schreibt die .sng in den Ausgabeordner. Eigene frühere Fassung wird ersetzt, fremde Dateien bleiben unberührt."""
    folder = managed_dir()
    if folder is None:
        raise ValueError("Noch kein Ausgabeordner gewählt.")
    folder.mkdir(parents=True, exist_ok=True)
    base = _BAD.sub("", f"{artist} - {title}").strip(" .") or "song"
    target, n = folder / f"{base}.sng", 2
    while target.exists() and not (_ours(target) or (previous and Path(previous) == target)):
        target = folder / f"{base} ({n}).sng"
        n += 1
    tmp = target.with_suffix(".sng.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)  # erst fertig schreiben, dann ersetzen: nie eine halbe Datei im Songordner
    if previous:
        old = Path(previous)
        if old != target and old.parent == folder and old.suffix == ".sng" and old.exists() and _ours(old):
            old.unlink()  # Titel wurde umbenannt: alte Fassung entfernen
    return target


def inside(path: str | os.PathLike) -> Path:
    """Prüft, dass ein Pfad eine .sng im verwalteten Ordner ist (Schutz vor Zugriff auf fremde Dateien)."""
    folder = managed_dir()
    p = Path(path).resolve()
    if folder is None or p.suffix.lower() != ".sng":
        raise ValueError("Kein Song im Ausgabeordner.")
    try:
        p.relative_to(folder.resolve())
    except ValueError:
        raise ValueError("Kein Song im Ausgabeordner.") from None
    return p


def list_songs() -> list[dict]:
    folder = managed_dir()
    if folder is None or not folder.is_dir():
        return []
    out = []
    for f in sorted(folder.rglob("*.sng"), key=lambda x: x.stat().st_mtime, reverse=True)[:2000]:
        try:
            meta, files, _ = sng.read_info(f)
            st = f.stat()
        except (OSError, ValueError):
            continue
        out.append({
            "path": str(f), "file": f.name, "name": plain(meta.get("name", f.stem)), "artist": plain(meta.get("artist", "")),
            "album": plain(meta.get("album", "")), "year": meta.get("year", ""), "size": st.st_size,
            "mtime": int(st.st_mtime), "ours": meta.get("charter", "") == "FretForge",
            "cover": any(n.startswith("album.") for n in files),
            "ghl": meta.get("diff_guitarghl", "-1") not in ("-1", ""), "five": meta.get("diff_guitar", "-1") not in ("-1", ""),
            "lyrics": meta.get("lyrics", "") == "True",
        })
    return out


def cover(path: str | os.PathLike) -> tuple[bytes, str] | None:
    p = inside(path)
    _, files, _ = sng.read_info(p)
    for name in files:
        if name.startswith("album."):
            data = sng.read_file(p, name)
            if data:
                return data, "image/png" if name.endswith(".png") else "image/jpeg"
    return None


def reveal(path: str | os.PathLike | None = None) -> None:
    """Zeigt Ordner oder Datei im Explorer/Finder."""
    target = Path(path) if path else managed_dir()
    if target is None:
        raise ValueError("Noch kein Ausgabeordner gewählt.")
    if os.name == "nt":
        if target.is_file():
            subprocess.Popen(["explorer", "/select,", str(target)])
        else:
            os.startfile(str(target))  # noqa: S606
    elif os.uname().sysname == "Darwin":
        subprocess.Popen(["open", "-R", str(target)] if target.is_file() else ["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target.parent if target.is_file() else target)])
