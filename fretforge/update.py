"""Update-Prüfung und -Installation über GitHub-Releases.

Der Windows-Build veröffentlicht jede Version als Release `windows-dev`. Im Text steht `build:<Nummer>`; ist die
Nummer größer als die der laufenden App, bietet FretForge das Update an. Es wird nur der Installer aus genau
diesem Repository geladen (die Adresse kommt nie vom Browser) und, wenn GitHub eine Prüfsumme liefert, gegen sie
geprüft.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import httpx

from . import buildinfo
from .meta.http import USER_AGENT

log = logging.getLogger("fretforge")

REPO = os.environ.get("FRETFORGE_UPDATE_REPO", "FinnH2008/fretforge")
TAG = os.environ.get("FRETFORGE_UPDATE_TAG", "windows-dev")
ASSET = "FretForge-Setup.exe"
CACHE_SECONDS = 600

_cache: tuple[float, dict] | None = None
_state: dict = {"stage": "idle", "progress": 0.0, "message": "", "error": ""}
_lock = threading.Lock()


def _fetch_release() -> dict:
    r = httpx.get(f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}", timeout=10, follow_redirects=True,
                  headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    if r.status_code == 404:
        raise LookupError("Release nicht öffentlich erreichbar (Repository privat oder noch nicht gebaut)")
    r.raise_for_status()
    return r.json()


def parse_release(rel: dict) -> dict:
    """Zieht Build-Nummer, Notizen und Installer aus der GitHub-Antwort."""
    body = rel.get("body") or ""
    m = re.search(r"build:(\d+)", body)
    asset = next((a for a in rel.get("assets", []) if a.get("name") == ASSET and a.get("state", "uploaded") == "uploaded"),
                 None)
    notes = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
    return {"latest": int(m.group(1)) if m else 0, "notes": notes, "page": rel.get("html_url", ""),
            "asset_url": asset.get("browser_download_url") if asset else None,
            "asset_size": asset.get("size") if asset else 0,
            "digest": (asset.get("digest") or "") if asset else ""}


def check(force: bool = False) -> dict:
    """Ergebnis für die Oberfläche. Netzwerkfehler werden zu `error`, nie zu einer Ausnahme."""
    global _cache
    now = time.time()
    if not force and _cache and now - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    out = {"current": buildinfo.BUILD, "latest": 0, "available": False, "notes": "", "page": f"https://github.com/{REPO}/releases/tag/{TAG}",
           "can_install": False, "size": 0, "error": ""}
    try:
        p = parse_release(_fetch_release())
        out.update(latest=p["latest"], notes=p["notes"], page=p["page"] or out["page"], size=p["asset_size"])
        out["available"] = bool(buildinfo.BUILD and p["latest"] > buildinfo.BUILD and p["asset_url"])
        out["can_install"] = out["available"] and buildinfo.FROZEN and os.name == "nt"
    except Exception as exc:
        out["error"] = str(exc) or exc.__class__.__name__
        log.info("Update-Prüfung nicht möglich: %s", out["error"])
    _cache = (now, out)
    return out


def status() -> dict:
    with _lock:
        return dict(_state)


def _set(**kw) -> None:
    with _lock:
        _state.update(kw)


def start_install() -> dict:
    """Lädt den Installer und startet ihn leise; die App beendet sich danach selbst."""
    if not (buildinfo.FROZEN and os.name == "nt"):
        raise RuntimeError("Automatische Installation gibt es nur in der Windows-App.")
    with _lock:
        if _state["stage"] in ("download", "launch"):
            return dict(_state)
        _state.update(stage="download", progress=0.0, message="Update wird geladen …", error="")
    threading.Thread(target=_install, daemon=True).start()
    return status()


def _install() -> None:
    try:
        info = check(force=True)
        if not info["available"]:
            raise RuntimeError("Kein neueres Update verfügbar.")
        p = parse_release(_fetch_release())
        url = p["asset_url"] or ""
        if not url.startswith(f"https://github.com/{REPO}/releases/download/"):
            raise RuntimeError("Unerwartete Download-Adresse.")
        dest_dir = Path(os.environ.get("FRETFORGE_WORKDIR", tempfile.gettempdir())) / "update"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / ASSET
        sha = hashlib.sha256()
        total = p["asset_size"] or 0
        done = 0
        with httpx.stream("GET", url, timeout=60, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as r:
            r.raise_for_status()
            total = total or int(r.headers.get("content-length", 0))
            with open(dest, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
                    sha.update(chunk)
                    done += len(chunk)
                    if total:
                        _set(progress=min(0.99, done / total), message=f"Update wird geladen … {done >> 20} / {total >> 20} MB")
        want = p["digest"].removeprefix("sha256:") if p["digest"].startswith("sha256:") else ""
        if want and sha.hexdigest() != want:
            dest.unlink(missing_ok=True)
            raise RuntimeError("Prüfsumme des Downloads stimmt nicht – Update abgebrochen.")
        _launch(dest)
    except Exception as exc:
        log.exception("Update fehlgeschlagen")
        _set(stage="error", error=str(exc) or exc.__class__.__name__, message="Update fehlgeschlagen")


def _launch(dest: Path) -> None:
    """Startet den Installer leise und beendet FretForge kurz danach, damit Dateien ersetzt werden können."""
    _set(stage="launch", progress=1.0, message="Installer startet. FretForge schließt sich und öffnet sich neu …")
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(dest), "/SILENT", "/CLOSEAPPLICATIONS", "/NORESTART"], creationflags=flags, close_fds=True)
    threading.Timer(2.0, os._exit, args=(0,)).start()


# Der Windows-Build schreibt "FretForge Setup Build <N>" in die Versionsinfo des Installers (UTF-16).
_MARK = "FretForge Setup Build ".encode("utf-16-le")
_MARK_RE = re.compile(re.escape(_MARK) + rb"((?:\d\x00)+)")


def installer_build(path: Path) -> int | None:
    """Build-Nummer eines FretForge-Installers oder None, wenn es keiner (oder ein sehr alter) ist."""
    try:
        with open(path, "rb") as f:
            head = f.read(8 << 20)  # die Versionsinfo liegt im Startprogramm ganz vorn
    except OSError:
        return None
    if head[:2] != b"MZ":
        return None
    m = _MARK_RE.search(head)
    return int(m.group(1).decode("utf-16-le")) if m else None


def install_file(path: Path) -> dict:
    """Update aus einer heruntergeladenen FretForge-Setup.exe, ohne Internet. Prüft vorher, ob sie passt."""
    if not (buildinfo.FROZEN and os.name == "nt"):
        raise RuntimeError("Installation aus Datei gibt es nur in der Windows-App. Starte die Setup.exe direkt.")
    build = installer_build(path)
    if build is None:
        raise ValueError("Das ist kein FretForge-Installer (oder ein sehr alter ohne Build-Nummer).")
    if buildinfo.BUILD and build <= buildinfo.BUILD:
        raise ValueError(f"Die Datei ist Build {build}, installiert ist schon Build {buildinfo.BUILD}. Nur neuere Versionen werden eingespielt.")
    _launch(path)
    return {"build": build}


def changelog(path: Path | None = None) -> list[dict]:
    """CHANGELOG.md als Liste {title, items[]}; neueste zuerst (so steht es in der Datei)."""
    candidates = [path] if path else [Path(__file__).with_name("CHANGELOG.md"), Path(__file__).resolve().parents[1] / "CHANGELOG.md"]
    text = ""
    for c in candidates:
        if c and c.is_file():
            text = c.read_text(encoding="utf-8")
            break
    out: list[dict] = []
    for line in text.splitlines():
        if line.startswith("## "):
            out.append({"title": line[3:].strip(), "items": []})
        elif out and line.lstrip().startswith(("- ", "* ")):
            out[-1]["items"].append(line.lstrip()[2:].strip())
    return out
