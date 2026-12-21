"""Gesamtablauf: Datei -> Analyse (langsam, wird gecacht) -> Chart + Paket (schnell, beliebig oft)."""

from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from .audio import io as aio
from .audio.beats import BeatGrid, detect_beats
from .audio.features import SourceFeatures, _rms, analyze_drums, analyze_pitched
from .audio.separation import Stems, separate
from .charting.events import AUTO
from .charting.generate import ChartReport, generate_song
from .charting.grid import ChartGrid, build_chart_grid
from .charting.model import Instrument, Song
from .formats.chart import write_chart
from .formats.sng import SngPackage
from .meta.lyrics import LyricsResult, lyrics_to_phrases
from .meta.sections import detect_sections

log = logging.getLogger(__name__)

Progress = Callable[[str, float], None]

PITCHED = {"guitar": (70, 6000), "other": (60, 8000), "piano": (50, 6000), "vocals": (80, 4000), "bass": (30, 1200),
           "harmonic": (50, 6000)}


@dataclass
class Analysis:
    duration: float
    stems: Stems
    beats: BeatGrid
    features: dict[str, SourceFeatures]
    mix_rms: np.ndarray
    sections: list[tuple[float, str]]  # (Sekunden im Original, Name)
    media: aio.MediaInfo | None = None
    source_path: str | None = None


@dataclass
class BuildOptions:
    mode: str = AUTO
    instruments: tuple[Instrument, ...] = (Instrument.GHL, Instrument.FIVE)
    split_guitar_audio: bool = True  # Gitarre als eigene Spur -> wird bei Fehlern leiser
    include_video: bool = True
    brand_icon: bool = True  # FretForge-Logo als Songsymbol in Clone Hero
    style_text: bool = True  # Titel/Interpret in der Farbe des Covers


@dataclass
class SongMeta:
    title: str = ""
    artist: str = ""
    album: str = ""
    year: str = ""
    genre: str = ""
    cover_jpg: bytes | None = None
    lyrics: LyricsResult | None = None
    extra: dict[str, str] = field(default_factory=dict)


@dataclass
class BuildResult:
    sng: bytes
    song: Song
    grid: ChartGrid
    report: ChartReport
    chart_text: str


def analyze_audio(mix: np.ndarray, *, use_demucs: bool = True, progress: Progress | None = None,
                  stems: Stems | None = None) -> Analysis:
    p = progress or (lambda msg, frac: None)
    duration = mix.shape[1] / aio.SAMPLE_RATE
    if stems is None:
        p("Instrumente werden getrennt …", 0.1)
        stems = separate(mix, use_demucs=use_demucs,
                         progress=lambda f: p("Instrumente werden getrennt …", 0.1 + 0.45 * f))
    p("Takt und Tempo werden erkannt …", 0.55)
    beats = detect_beats(stems)
    p("Noten werden erkannt …", 0.65)
    mix_rms = _rms(stems.mono("mix"))
    features: dict[str, SourceFeatures] = {}
    names = [n for n in stems.stems if n != "drums" and n != "percussive"]
    for i, name in enumerate(names):
        y = stems.mono(name)
        if np.sqrt(np.mean(y ** 2)) < 1e-4:
            continue
        lo, hi = PITCHED.get(name, (50, 6000))
        features[name] = analyze_pitched(name, y, fmin=lo, fmax=hi)
        p("Noten werden erkannt …", 0.65 + 0.25 * (i + 1) / max(1, len(names)))
    drum_name = "drums" if stems.separated else "percussive"
    features[drum_name] = analyze_drums(drum_name, stems.mono(drum_name))
    p("Songstruktur wird analysiert …", 0.93)
    sections = detect_sections(stems.mono("mix"), beats)
    p("Analyse fertig", 1.0)
    return Analysis(duration=duration, stems=stems, beats=beats, features=features, mix_rms=mix_rms,
                    sections=sections)


def analyze_file(path: str | Path, *, use_demucs: bool = True, progress: Progress | None = None) -> Analysis:
    p = progress or (lambda msg, frac: None)
    p("Datei wird gelesen …", 0.02)
    media = aio.probe(path)
    if not media.has_audio:
        log.warning("ffprobe meldet keine Tonspur in %s – versuche trotzdem zu dekodieren", path)
    mix = aio.decode(path)  # meldet selbst verständlich, wenn wirklich kein Ton drin ist
    analysis = analyze_audio(mix, use_demucs=use_demucs, progress=progress)
    analysis.media = media
    analysis.source_path = str(path)
    return analysis


def _first_event_time(analysis: Analysis) -> float:
    times = [o.time for f in analysis.features.values() for o in f.onsets if o.strength > 0.3]
    return min(times) if times else 0.0


def _pad(audio: np.ndarray, pad: float) -> np.ndarray:
    n = int(round(pad * aio.SAMPLE_RATE))
    return np.concatenate([np.zeros((audio.shape[0], n), dtype=np.float32), audio], axis=1)


def _preview_start(analysis: Analysis, grid: ChartGrid) -> float:
    """Vorschau beim Durchblättern: lautester Abschnitt nach dem ersten Drittel."""
    rms = analysis.mix_rms
    fps = len(rms) / analysis.duration
    win = int(12 * fps)
    if len(rms) <= win * 2:
        return grid.pad
    smooth = np.convolve(rms, np.ones(win) / win, mode="valid")
    start = int(len(smooth) * 0.25)
    best = start + int(np.argmax(smooth[start:]))
    return best / fps + grid.pad


def build_package(analysis: Analysis, meta: SongMeta, options: BuildOptions | None = None,
                  progress: Progress | None = None) -> BuildResult:
    options = options or BuildOptions()
    p = progress or (lambda msg, frac: None)
    p("Chart wird erstellt …", 0.1)
    grid = build_chart_grid(analysis.beats, _first_event_time(analysis))
    song, report = generate_song(analysis.features, analysis.mix_rms, grid, mode=options.mode, genre=meta.genre,
                                 separated=analysis.stems.separated, duration=analysis.duration,
                                 instruments=options.instruments)
    song.sections = []
    for t, name in analysis.sections:
        tick = int(round(grid.sec_to_tick(t + grid.pad) / grid.bar_ticks)) * grid.bar_ticks
        if not song.sections or tick > song.sections[-1][0]:
            song.sections.append((tick, name))
    if meta.lyrics and meta.lyrics.lines:
        song.lyrics = lyrics_to_phrases(meta.lyrics, grid)

    preview = _preview_start(analysis, grid)
    files: dict[str, bytes] = {}
    p("Audio wird kodiert …", 0.4)
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        stems = analysis.stems
        guitar_used = report.stems_used.get("guitar", 0.0) > 0.2
        if options.split_guitar_audio and stems.separated and guitar_used and "guitar" in stems.stems:
            guitar = stems.stems["guitar"]
            rest = stems.mix - guitar
            aio.encode_opus(_pad(rest, grid.pad), tmpd / "song.opus")
            aio.encode_opus(_pad(guitar, grid.pad), tmpd / "guitar.opus")
            files["song.opus"] = (tmpd / "song.opus").read_bytes()
            files["guitar.opus"] = (tmpd / "guitar.opus").read_bytes()
        else:
            aio.encode_opus(_pad(stems.mix, grid.pad), tmpd / "song.opus")
            files["song.opus"] = (tmpd / "song.opus").read_bytes()

        if meta.cover_jpg:
            files["album.jpg"] = meta.cover_jpg
        elif analysis.source_path and analysis.media and analysis.media.has_cover:
            if aio.extract_cover(analysis.source_path, tmpd / "album.jpg"):
                files["album.jpg"] = (tmpd / "album.jpg").read_bytes()

        video = False
        if options.include_video and analysis.source_path and analysis.media and analysis.media.has_video:
            p("Video wird übernommen …", 0.7)
            if aio.extract_video(analysis.source_path, tmpd / "video.mp4"):
                files["video.mp4"] = (tmpd / "video.mp4").read_bytes()
                video = True

    chart_text = write_chart(song, name=meta.title, artist=meta.artist, album=meta.album, year=meta.year,
                             genre=meta.genre, preview_start_sec=preview)
    files = {"notes.chart": chart_text.encode("utf-8"), **files}

    ini = {
        "name": meta.title or "Unbekannter Titel",
        "artist": meta.artist or "Unbekannter Interpret",
        "album": meta.album,
        "genre": meta.genre,
        "year": meta.year,
        "charter": "FretForge",
        "song_length": str(int(round((analysis.duration + grid.pad) * 1000))),
        "preview_start_time": str(int(round(preview * 1000))),
        "delay": "0",
        "diff_guitar": str(report.rating.get("five", -1)) if Instrument.FIVE in options.instruments else "-1",
        "diff_guitarghl": str(report.rating.get("ghl", -1)) if Instrument.GHL in options.instruments else "-1",
        "diff_band": "-1",
        "loading_phrase": "Automatisch erstellt mit FretForge",
        "lyrics": "True" if song.lyrics else "False",
    }
    if video:
        # Video läuft ab Songbeginn; vor dem Original liegt die eingefügte Stille
        ini["video_start_time"] = str(-int(round(grid.pad * 1000)))
    if options.style_text and files.get("album.jpg"):
        from .meta.style import accent_color, style_fields

        color = accent_color(files["album.jpg"])
        if color:
            ini["name"], ini["artist"] = style_fields(ini["name"], ini["artist"], color)
    if options.brand_icon:
        icon = Path(__file__).parent / "assets" / "fretforge.png"
        if icon.is_file():
            files["fretforge.png"] = icon.read_bytes()
            ini["icon"] = "fretforge"
    ini.update(meta.extra)
    pkg = SngPackage(metadata={k: v for k, v in ini.items() if v != ""}, files=files)
    p("Fertig", 1.0)
    return BuildResult(sng=pkg.to_bytes(), song=song, grid=grid, report=report, chart_text=chart_text)
