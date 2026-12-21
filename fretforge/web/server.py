"""Webserver: Datei hochladen, Fortschritt verfolgen, Vorschau ansehen, .sng herunterladen."""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import buildinfo, diagnostics, library, update
from ..audio import io as aio
from ..audio.separation import demucs_available, device_info
from ..charting.events import MODES
from ..charting.model import OPEN, Instrument
from ..meta.identify import Guess, MusicBrainz, guess_from_tags_and_name
from ..meta.lyrics import fetch_lyrics
from ..pipeline import Analysis, BuildOptions, BuildResult, SongMeta, analyze_file, build_package

log = logging.getLogger("fretforge")
diagnostics.install()
STATIC = Path(__file__).parent / "static"
WORK = Path(os.environ.get("FRETFORGE_WORKDIR", tempfile.gettempdir())) / "fretforge-jobs"
MAX_UPLOAD_MB = int(os.environ.get("FRETFORGE_MAX_UPLOAD_MB", "1024"))
JOB_TTL = 6 * 3600
OFFLINE = os.environ.get("FRETFORGE_OFFLINE", "") == "1"


@dataclass
class Job:
    id: str
    filename: str
    dir: Path
    stage: str = "queued"  # queued, analyzing, metadata, building, done, error
    progress: float = 0.0
    message: str = "Wartet …"
    error: str = ""
    trace: str = ""
    saved: str = ""  # Pfad der in den Ausgabeordner gespeicherten .sng
    saved_stale: bool = False  # nach dem Speichern wurde neu gebaut
    save_error: str = ""
    created: float = field(default_factory=time.time)
    analysis: Analysis | None = None
    meta: SongMeta = field(default_factory=SongMeta)
    guess: Guess | None = None
    options: BuildOptions = field(default_factory=BuildOptions)
    result: BuildResult | None = None
    preview_audio: Path | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


JOBS: dict[str, Job] = {}
MAX_PARALLEL = 4


class Limiter:
    """Zählsperre mit änderbarer Obergrenze: so viele Analysen gleichzeitig, wie eingestellt."""

    def __init__(self, limit: int):
        self.limit, self.active, self._cv = limit, 0, threading.Condition()

    def set(self, limit: int) -> None:
        with self._cv:
            self.limit = max(1, min(MAX_PARALLEL, limit))
            self._cv.notify_all()

    def __enter__(self):
        with self._cv:
            while self.active >= self.limit:
                self._cv.wait()
            self.active += 1

    def __exit__(self, *exc):
        with self._cv:
            self.active -= 1
            self._cv.notify_all()


def _ram_gb() -> float:
    try:
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("pt", ctypes.c_ulonglong), ("pa", ctypes.c_ulonglong),
                            ("vt", ctypes.c_ulonglong), ("va", ctypes.c_ulonglong), ("ve", ctypes.c_ulonglong)]

            ms = MS()
            ms.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return round(ms.total / 2 ** 30, 1)
        with open("/proc/meminfo") as f:
            return round(int(f.readline().split()[1]) / 2 ** 20, 1)
    except Exception:
        return 0.0


def _default_parallel() -> int:
    env = os.environ.get("FRETFORGE_PARALLEL", "")
    if env.isdigit():
        return max(1, min(MAX_PARALLEL, int(env)))
    return 2


GATE = Limiter(_default_parallel())
ANALYZER = ThreadPoolExecutor(max_workers=MAX_PARALLEL)  # Wie viele wirklich gleichzeitig trennen, regelt GATE
BUILDER = ThreadPoolExecutor(max_workers=2)

app = FastAPI(title="FretForge")


def _cleanup():
    now = time.time()
    for jid, job in list(JOBS.items()):
        if now - job.created > JOB_TTL:
            shutil.rmtree(job.dir, ignore_errors=True)
            JOBS.pop(jid, None)


def _set(job: Job, stage: str | None = None, progress: float | None = None, message: str | None = None):
    if stage:
        job.stage = stage
    if progress is not None:
        job.progress = max(0.0, min(1.0, progress))
    if message:
        job.message = message


def _lookup_meta(job: Job):
    media = job.analysis.media if job.analysis else None
    guess = guess_from_tags_and_name(media.tags if media else {}, job.filename)
    job.meta.title, job.meta.artist, job.meta.album = guess.title, guess.artist, guess.album
    job.meta.year, job.meta.genre = guess.year, guess.genre
    if OFFLINE:
        job.guess = guess
        return
    try:
        mb = MusicBrainz()
        _set(job, progress=0.1, message="Song wird in MusicBrainz gesucht …")
        found = mb.search(guess, duration=job.analysis.duration if job.analysis else None)
        job.guess = found
        job.meta.title, job.meta.artist = found.title or guess.title, found.artist or guess.artist
        job.meta.album, job.meta.year = found.album or guess.album, found.year or guess.year
        job.meta.genre = found.genre or guess.genre
        if found.release_id or found.release_group_id:
            _set(job, progress=0.45, message="Cover wird geladen …")
            raw = mb.cover(found.release_id, found.release_group_id, found.more_release_ids,
                           found.more_release_group_ids)
            if raw:
                out = job.dir / "cover.jpg"
                if aio.normalize_image(raw, out):
                    job.meta.cover_jpg = out.read_bytes()
    except Exception as exc:  # Netzwerkfehler dürfen den Song nicht verhindern
        log.warning("Metadatensuche fehlgeschlagen: %s", exc)
    _fetch_lyrics(job)


def _fetch_lyrics(job: Job):
    if OFFLINE:
        return
    try:
        _set(job, progress=0.75 if job.stage == "metadata" else None, message="Songtext wird gesucht …")
        job.meta.lyrics = fetch_lyrics(job.meta.artist, job.meta.title, job.meta.album,
                                       job.analysis.duration if job.analysis else None)
    except Exception as exc:
        log.warning("Lyrics-Suche fehlgeschlagen: %s", exc)


def _build(job: Job):
    with job.lock:
        _set(job, "building", 0.0, "Chart wird gebaut …")
        job.result = build_package(job.analysis, job.meta, job.options,
                                   progress=lambda m, f: _set(job, progress=f, message=m))
        # Vorschau-Audio = Mix (mit Vorlauf), damit Noten und Ton synchron laufen
        from ..formats.sng import SngPackage

        pkg = SngPackage.from_bytes(job.result.sng)
        job.preview_audio = job.dir / "preview.opus"
        job.preview_audio.write_bytes(pkg.files["song.opus"])
        (job.dir / "preview_guitar.opus").unlink(missing_ok=True)
        if "guitar.opus" in pkg.files:
            (job.dir / "preview_guitar.opus").write_bytes(pkg.files["guitar.opus"])
        _autosave(job)
        _set(job, "done", 1.0, "Fertig – ab auf die Bühne!")


def _save_job(job: Job) -> Path:
    path = library.save_song(job.result.sng, job.meta.artist or "Unbekannter Interpret",
                             job.meta.title or "Unbekannter Titel", previous=job.saved or None)
    job.saved, job.saved_stale, job.save_error = str(path), False, ""
    return path


def _autosave(job: Job) -> None:
    """Fertigen Song direkt in den Clone-Hero-Ordner legen, wenn gewünscht."""
    st = library.load_settings()
    job.saved_stale = bool(job.saved)
    if not (st["auto_save"] and st["output_dir"]):
        return
    try:
        _save_job(job)
    except (OSError, ValueError) as exc:
        job.save_error = str(exc)
        log.warning("Automatisches Speichern fehlgeschlagen: %s", exc)


def _process(job: Job, path: Path):
    try:
        _set(job, "queued", 0.0, "Wartet auf freien Platz …")
        with GATE:  # Demucs ist schwer: nur so viele gleichzeitig, wie eingestellt
            _set(job, "analyzing", 0.0, "Datei wird gelesen …")
            job.analysis = analyze_file(path, progress=lambda m, f: _set(job, progress=f, message=m))
        _set(job, "metadata", 0.0, "Infos zum Song werden gesucht …")
        _lookup_meta(job)
        _build(job)
    except Exception as exc:
        log.exception("Job %s fehlgeschlagen", job.id)
        _set(job, "error", message="Fehler")
        job.error = str(exc) or exc.__class__.__name__
        job.trace = traceback.format_exc()


def _safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", s).strip(" .")
    return s or "song"


def _job(jid: str) -> Job:
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404, "Unbekannter Auftrag")
    return job


def _report(job: Job) -> str:
    ctx = {"Datei": (Path(job.filename).suffix or "?").lower() + " (Name nicht enthalten)", "Schritt": job.message}
    if job.analysis is not None:
        ctx["Audio"] = f"{job.analysis.duration:.0f} s" if hasattr(job.analysis, "duration") else "gelesen"
    return diagnostics.build_report(job.error, job.trace, ctx)


def _job_json(job: Job) -> dict:
    out = {
        "id": job.id, "filename": job.filename, "stage": job.stage, "progress": round(job.progress, 3),
        "message": job.message, "error": job.error,
        "report": _report(job) if job.stage == "error" else "",
        "saved": job.saved, "saved_stale": job.saved_stale, "save_error": job.save_error,
        "meta": {"title": job.meta.title, "artist": job.meta.artist, "album": job.meta.album, "year": job.meta.year,
                 "genre": job.meta.genre, "cover": bool(job.meta.cover_jpg),
                 "lyrics": ("synced" if job.meta.lyrics and job.meta.lyrics.synced else
                            "plain" if job.meta.lyrics and job.meta.lyrics.plain else "none")},
        "options": {"mode": job.options.mode, "instruments": [i.value for i in job.options.instruments],
                    "split_guitar_audio": job.options.split_guitar_audio, "include_video": job.options.include_video,
                    "brand_icon": job.options.brand_icon, "style_text": job.options.style_text},
        "alternatives": job.guess.alternatives if job.guess else [],
        "guitar_audio": (job.dir / "preview_guitar.opus").exists() and job.stage == "done",
    }
    if job.analysis:
        a = job.analysis
        out["analysis"] = {"duration": round(a.duration, 2), "bpm": round(a.beats.bpm, 1), "meter": a.beats.meter,
                           "separated": a.stems.separated, "beat_confidence": round(a.beats.confidence, 2),
                           "video": bool(a.media and a.media.has_video)}
    if job.result:
        r = job.result.report
        out["report"] = {"sources": r.sources, "triplet_feel": r.triplet_feel, "notes": r.note_counts,
                         "rating": r.rating, "problems": sum(len(v) for v in r.problems.values()),
                         "size": len(job.result.sng), "sections": len(job.result.song.sections),
                         "solos": len(r.solos)}
    return out


# ---------------------------------------------------------------- API

@app.get("/api/health")
def health():
    return {"ok": True, "demucs": demucs_available(), "offline": OFFLINE, "modes": list(MODES),
            "device": device_info(), "build": buildinfo.info(), "settings": _settings()}


def _settings() -> dict:
    ram = _ram_gb()
    return {"parallel": GATE.limit, "max": MAX_PARALLEL, "ram_gb": ram,
            "suggested": max(1, min(MAX_PARALLEL, int(ram // 6))) if ram else 2}


class SettingsRequest(BaseModel):
    parallel: int


@app.get("/api/settings")
def get_settings():
    return _settings()


@app.post("/api/settings")
def set_settings(req: SettingsRequest):
    if not 1 <= req.parallel <= MAX_PARALLEL:
        raise HTTPException(400, f"Zwischen 1 und {MAX_PARALLEL} Songs gleichzeitig")
    GATE.set(req.parallel)
    return _settings()


@app.get("/api/batch.zip")
def batch_zip(ids: str):
    """Alle fertigen Songs eines Stapels als ZIP (ohne Neu-Komprimierung: .sng ist schon komprimiert)."""
    import zipfile

    jobs = [JOBS[i] for i in ids.split(",") if i in JOBS and JOBS[i].result and JOBS[i].stage == "done"]
    if not jobs:
        raise HTTPException(409, "Noch nichts fertig")
    WORK.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(suffix=".zip", dir=WORK)
    os.close(fd)  # unter Windows lässt sich eine offene Datei weder füllen noch löschen
    tmp = Path(name)
    used: set[str] = set()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zf:
        for job in jobs:
            base = _safe_name(f"{job.meta.artist} - {job.meta.title}")
            name, n = base, 2
            while name.lower() in used:
                name, n = f"{base} ({n})", n + 1
            used.add(name.lower())
            zf.writestr(name + ".sng", job.result.sng)
    from starlette.background import BackgroundTask

    return FileResponse(tmp, media_type="application/zip", filename="FretForge-Songs.zip",
                        background=BackgroundTask(lambda: tmp.unlink(missing_ok=True)))


# ---------------------------------------------------------------- Songverwaltung

class LibrarySettings(BaseModel):
    output_dir: str | None = None
    subfolder: str | None = None
    auto_save: bool | None = None


class PathRequest(BaseModel):
    path: str | None = None


def _library_state() -> dict:
    st = library.load_settings()
    folder = library.managed_dir(st)
    return {"settings": st, "folder": str(folder) if folder else "", "configured": bool(st["output_dir"]),
            "candidates": library.candidates(), "songs": library.list_songs()}


@app.get("/api/library")
def get_library():
    return _library_state()


@app.post("/api/library/settings")
def set_library(req: LibrarySettings, request: Request):
    _local_only(request)
    try:
        library.save_settings(req.output_dir, req.subfolder, req.auto_save)
    except (OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return _library_state()


@app.get("/api/library/cover")
def library_cover(path: str):
    try:
        found = library.cover(path)
    except (OSError, ValueError):
        found = None
    if not found:
        raise HTTPException(404, "Kein Cover")
    return Response(found[0], media_type=found[1], headers={"Cache-Control": "max-age=3600"})


@app.delete("/api/library/song")
def library_delete(path: str, request: Request):
    _local_only(request)
    try:
        library.inside(path).unlink()
    except (OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    for job in JOBS.values():  # gelöschte Datei nicht mehr als gespeichert anzeigen
        if job.saved and Path(job.saved) == Path(path):
            job.saved = ""
    return _library_state()


@app.post("/api/library/reveal")
def library_reveal(req: PathRequest, request: Request):
    _local_only(request)
    try:
        library.reveal(library.inside(req.path) if req.path else None)
    except (OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@app.post("/api/jobs/{jid}/save")
def save_job(jid: str, request: Request):
    _local_only(request)
    job = _job(jid)
    if not job.result or job.stage != "done":
        raise HTTPException(409, "Noch nicht fertig")
    try:
        path = _save_job(job)
    except (OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"path": str(path), "name": path.name}


class IdsRequest(BaseModel):
    ids: list[str]


@app.post("/api/batch/save")
def batch_save(req: IdsRequest, request: Request):
    _local_only(request)
    saved, failed = 0, []
    for i in req.ids:
        job = JOBS.get(i)
        if not job or not job.result or job.stage != "done":
            continue
        try:
            _save_job(job)
            saved += 1
        except (OSError, ValueError) as exc:
            failed.append(str(exc))
    if failed and not saved:
        raise HTTPException(400, failed[0])
    return {"saved": saved, "failed": len(failed)}


@app.get("/api/about")
def about():
    return buildinfo.info()


@app.get("/api/changelog")
def changelog():
    return {"entries": update.changelog()}


@app.get("/api/log")
def log_report():
    """Protokoll der letzten Meldungen, immer abrufbar (Info > Protokoll)."""
    return {"report": diagnostics.build_report(context={"Protokoll": "letzte Meldungen"})}


@app.get("/api/update")
def update_check(force: bool = False):
    if OFFLINE:
        return {"current": buildinfo.BUILD, "latest": 0, "available": False, "notes": "", "page": "",
                "can_install": False, "size": 0, "error": "Offline-Modus"}
    return update.check(force=force)


def _local_only(req: Request) -> None:
    """Schützt Endpunkte, die Programme starten: nur von der eigenen Oberfläche, nicht von fremden Webseiten.

    Der eigene Header erzwingt bei fremden Seiten eine CORS-Vorabfrage, die der Server nie bestätigt;
    Host und Origin schließen DNS-Rebinding aus.
    """
    from urllib.parse import urlparse

    local = {"127.0.0.1", "localhost", "::1"}
    host = urlparse("//" + req.headers.get("host", "")).hostname or ""
    origin = req.headers.get("origin")
    if host not in local or (origin and (urlparse(origin).hostname or "") not in local) \
            or req.headers.get("x-fretforge") != "1":
        raise HTTPException(403, "Nur aus der FretForge-Oberfläche erlaubt.")


@app.post("/api/update/file")
async def update_from_file(req: Request, file: UploadFile = File(...)):
    """Update ohne Internet: eine heruntergeladene FretForge-Setup.exe einspielen."""
    _local_only(req)
    dest_dir = WORK / "update-file"
    shutil.rmtree(dest_dir, ignore_errors=True)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "FretForge-Setup.exe"
    with open(dest, "wb") as out:
        while chunk := await file.read(1 << 20):
            out.write(chunk)
    try:
        return update.install_file(dest)
    except (ValueError, RuntimeError) as exc:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/update/install")
def update_install(req: Request):
    _local_only(req)
    try:
        return update.start_install()
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/update/status")
def update_status():
    return update.status()


@app.post("/api/jobs")
async def create_job(file: UploadFile = File(...), mode: str = Form("auto")):
    if mode not in MODES:
        raise HTTPException(400, "Unbekannter Modus")
    _cleanup()
    jid = uuid.uuid4().hex[:12]
    jdir = WORK / jid
    jdir.mkdir(parents=True, exist_ok=True)
    name = Path(file.filename or "song").name
    dest = jdir / ("input" + Path(name).suffix.lower()[:8])
    size = 0
    with dest.open("wb") as fh:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > MAX_UPLOAD_MB * (1 << 20):
                shutil.rmtree(jdir, ignore_errors=True)
                raise HTTPException(413, f"Datei größer als {MAX_UPLOAD_MB} MB")
            fh.write(chunk)
    job = Job(id=jid, filename=name, dir=jdir)
    job.options.mode = mode
    JOBS[jid] = job
    ANALYZER.submit(_process, job, dest)
    return _job_json(job)


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    return _job_json(_job(jid))


class RebuildRequest(BaseModel):
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    year: str | None = None
    genre: str | None = None
    mode: str | None = None
    instruments: list[str] | None = None
    split_guitar_audio: bool | None = None
    include_video: bool | None = None
    brand_icon: bool | None = None
    style_text: bool | None = None
    refetch_lyrics: bool = False


_MB_LOCK = threading.Lock()
_MB: MusicBrainz | None = None


def _mb() -> MusicBrainz:
    global _MB
    if _MB is None:
        _MB = MusicBrainz()
    return _MB


@app.get("/api/jobs/{jid}/musicbrainz")
def musicbrainz_search(jid: str, title: str = "", artist: str = "", q: str = ""):
    """Manuelle Suche: Trefferliste, aus der man den richtigen Song auswählt."""
    job = _job(jid)
    if OFFLINE:
        raise HTTPException(503, "Offline-Modus: keine Online-Suche")
    if not (title or artist or q):
        title, artist = job.meta.title, job.meta.artist
    try:
        with _MB_LOCK:
            hits = _mb().candidates(query=q, title=title.strip(), artist=artist.strip())
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"MusicBrainz nicht erreichbar: {exc}") from exc
    dur = job.analysis.duration if job.analysis else None
    for h in hits:  # passende Länge als Hinweis für die Auswahl
        h["length_match"] = bool(dur and h.get("length") and abs(h["length"] - dur) <= 6)
    return {"results": hits, "duration": round(dur) if dur else None}


class IdentifyRequest(BaseModel):
    recording_id: str = ""
    release_id: str = ""
    release_group_id: str = ""
    title: str
    artist: str
    album: str = ""
    year: str = ""


@app.post("/api/jobs/{jid}/identify")
def identify(jid: str, req: IdentifyRequest):
    """Gewählten Treffer übernehmen: Infos, Genre, Cover und Songtext neu holen, dann neu bauen."""
    job = _job(jid)
    if job.analysis is None or job.stage in ("analyzing", "queued", "metadata"):
        raise HTTPException(409, "Analyse läuft noch")

    def run():
        try:
            job.meta.title, job.meta.artist = req.title.strip(), req.artist.strip()
            job.meta.album, job.meta.year = req.album.strip(), req.year.strip()
            _set(job, progress=0.1, message="Genre wird gesucht …")
            try:
                with _MB_LOCK:
                    genre = _mb().genre(req.recording_id, req.release_group_id)
                if genre:
                    job.meta.genre = genre
            except Exception as exc:
                log.warning("Genre-Suche fehlgeschlagen: %s", exc)
            if req.release_id or req.release_group_id:
                _set(job, progress=0.3, message="Cover wird geladen …")
                try:
                    raw = _mb().cover(req.release_id, req.release_group_id)
                    out = job.dir / "cover.jpg"
                    if raw and aio.normalize_image(raw, out):
                        job.meta.cover_jpg = out.read_bytes()
                except Exception as exc:
                    log.warning("Cover fehlgeschlagen: %s", exc)
            _set(job, progress=0.55, message="Songtext wird gesucht …")
            job.meta.lyrics = None
            _fetch_lyrics(job)
            _build(job)
        except Exception as exc:
            log.exception("Übernehmen fehlgeschlagen")
            _set(job, "error", message="Fehler")
            job.error = str(exc) or exc.__class__.__name__
            job.trace = traceback.format_exc()

    _set(job, "building", 0.0, "Treffer wird übernommen …")
    BUILDER.submit(run)
    return _job_json(job)


@app.post("/api/jobs/{jid}/rebuild")
def rebuild(jid: str, req: RebuildRequest):
    job = _job(jid)
    if job.analysis is None or job.stage in ("analyzing", "queued"):
        raise HTTPException(409, "Analyse läuft noch")
    for f in ("title", "artist", "album", "year", "genre"):
        v = getattr(req, f)
        if v is not None:
            setattr(job.meta, f, v.strip())
    if req.mode is not None:
        if req.mode not in MODES:
            raise HTTPException(400, "Unbekannter Modus")
        job.options.mode = req.mode
    if req.instruments is not None:
        inst = tuple(Instrument(i) for i in req.instruments if i in ("ghl", "five"))
        if not inst:
            raise HTTPException(400, "Mindestens ein Instrument wählen")
        job.options.instruments = inst
    if req.split_guitar_audio is not None:
        job.options.split_guitar_audio = req.split_guitar_audio
    if req.include_video is not None:
        job.options.include_video = req.include_video
    if req.brand_icon is not None:
        job.options.brand_icon = req.brand_icon
    if req.style_text is not None:
        job.options.style_text = req.style_text

    def run():
        try:
            if req.refetch_lyrics:
                _fetch_lyrics(job)
            _build(job)
        except Exception as exc:
            log.exception("Rebuild fehlgeschlagen")
            _set(job, "error", message="Fehler")
            job.error = str(exc) or exc.__class__.__name__
            job.trace = traceback.format_exc()

    _set(job, "building", 0.0, "Chart wird neu gebaut …")
    BUILDER.submit(run)
    return _job_json(job)


@app.get("/api/jobs/{jid}/chart")
def chart_preview(jid: str, instrument: str = "ghl", difficulty: str = "Expert"):
    job = _job(jid)
    if not job.result:
        raise HTTPException(409, "Noch kein Chart")
    res = job.result
    inst = Instrument(instrument)
    track = res.song.tracks.get((inst, difficulty))
    if track is None:
        raise HTTPException(404, "Spur nicht vorhanden")
    g = res.grid
    notes = [{"t": round(g.tick_to_sec(n.tick), 4), "d": round(g.tick_to_sec(n.tick + n.sustain) - g.tick_to_sec(n.tick), 4)
              if n.sustain else 0, "l": ["open" if x == OPEN else x for x in n.lanes]} for n in track.notes]
    sp = [{"t": round(g.tick_to_sec(s.tick), 4), "e": round(g.tick_to_sec(s.tick + s.length), 4)}
          for s in track.star_power]
    ticks = [n.tick for n in track.notes]
    solos = [{"t": round(g.tick_to_sec(a), 4), "e": round(g.tick_to_sec(b), 4),
              "n": sum(1 for x in ticks if a <= x <= b)} for a, b in track.solos]
    beats = []
    end = res.song.end_tick
    for k in range(0, end // 192 + 1):
        beats.append({"t": round(g.tick_to_sec(k * 192), 4), "bar": k % g.meter == 0})
    sections = [{"t": round(g.tick_to_sec(t), 3), "name": n} for t, n in res.song.sections]
    lyrics = [{"t": round(g.tick_to_sec(p.start), 3), "e": round(g.tick_to_sec(p.end), 3),
               "words": [{"t": round(g.tick_to_sec(w.tick), 3), "w": w.text} for w in p.words]}
              for p in res.song.lyrics]
    return {"notes": notes, "star_power": sp, "solos": solos, "beats": beats, "sections": sections, "lyrics": lyrics,
            "pad": round(g.pad, 4)}


@app.get("/api/jobs/{jid}/audio")
def audio(jid: str, stem: str = "song"):
    job = _job(jid)
    path = job.dir / ("preview_guitar.opus" if stem == "guitar" else "preview.opus")
    if not path.exists():
        raise HTTPException(404, "Noch kein Audio")
    return FileResponse(path, media_type="audio/ogg")


@app.get("/api/jobs/{jid}/cover")
def cover(jid: str):
    job = _job(jid)
    if not job.meta.cover_jpg:
        raise HTTPException(404, "Kein Cover")
    return Response(job.meta.cover_jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/jobs/{jid}/cover")
async def upload_cover(jid: str, file: UploadFile = File(...)):
    job = _job(jid)
    raw = await file.read()
    out = job.dir / "cover.jpg"
    if not aio.normalize_image(raw, out):
        raise HTTPException(400, "Bild konnte nicht gelesen werden")
    job.meta.cover_jpg = out.read_bytes()
    return {"ok": True}


@app.get("/api/jobs/{jid}/download")
def download(jid: str):
    job = _job(jid)
    if not job.result or job.stage != "done":
        raise HTTPException(409, "Noch nicht fertig")
    name = _safe_name(f"{job.meta.artist} - {job.meta.title}") + ".sng"
    return Response(job.result.sng, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_quote(name)}"})


def _quote(s: str) -> str:
    from urllib.parse import quote

    return quote(s)


@app.delete("/api/jobs/{jid}")
def delete_job(jid: str):
    job = JOBS.pop(jid, None)
    if job:
        shutil.rmtree(job.dir, ignore_errors=True)
    return {"ok": True}


@app.exception_handler(aio.MediaError)
def media_error(_req, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")


def main():
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser(description="FretForge Webserver")
    ap.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = ap.parse_args()
    print(buildinfo.banner(f"http://{args.host}:{args.port}/"))
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
