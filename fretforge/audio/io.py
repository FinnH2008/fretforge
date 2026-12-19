"""Audio-Ein-/Ausgabe über ffmpeg. Unterstützt alles, was ffmpeg lesen kann (MP3, MP4, WAV, FLAC, OGG, M4A, MKV …)."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SAMPLE_RATE = 44100


class MediaError(RuntimeError):
    pass


def _require(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise MediaError(f"{tool} wurde nicht gefunden. Bitte ffmpeg installieren.")
    return path


@dataclass
class MediaInfo:
    duration: float
    has_audio: bool
    has_video: bool
    video_codec: str | None
    has_cover: bool
    tags: dict[str, str] = field(default_factory=dict)


def probe(path: str | Path) -> MediaInfo:
    cmd = [_require("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    # Bytes lesen und selbst als UTF-8 dekodieren: Unter Windows würde text=True die Systemkodierung
    # (cp1252) nehmen und an Sonderzeichen in Tags scheitern – dann sähe die Datei aus wie ohne Tonspur.
    res = subprocess.run(cmd, capture_output=True)
    stderr = res.stderr.decode("utf-8", errors="replace").strip()
    if res.returncode != 0:
        raise MediaError(f"Datei konnte nicht gelesen werden: {stderr[:300]}")
    data = json.loads(res.stdout.decode("utf-8", errors="replace") or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    tags: dict[str, str] = {}
    for src in [fmt.get("tags", {})] + [s.get("tags", {}) for s in streams if s.get("codec_type") == "audio"]:
        for k, v in (src or {}).items():
            tags.setdefault(k.lower(), str(v))
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    cover = any(s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") for s in streams)
    videos = [s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    duration = float(fmt.get("duration") or 0.0)
    return MediaInfo(duration=duration, has_audio=has_audio, has_video=bool(videos),
                     video_codec=videos[0].get("codec_name") if videos else None, has_cover=cover, tags=tags)


def decode(path: str | Path, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Liefert Stereo-Audio als float32-Array der Form (2, n)."""
    cmd = [_require("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-vn",
           "-ac", "2", "-ar", str(sr), "-f", "f32le", "-acodec", "pcm_f32le", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0:
        raise MediaError(f"Audio konnte nicht dekodiert werden: {res.stderr.decode(errors='replace').strip()[:300]}")
    audio = np.frombuffer(res.stdout, dtype=np.float32)
    if audio.size < sr:
        raise MediaError("Die Datei enthält keine (ausreichend lange) Audiospur.")
    return audio.reshape(-1, 2).T.copy()


def encode_opus(audio: np.ndarray, out_path: str | Path, sr: int = SAMPLE_RATE, bitrate: str = "160k") -> None:
    """Kodiert (2, n)-Audio als Ogg/Opus (von Clone Hero direkt unterstützt)."""
    stereo = np.ascontiguousarray(np.clip(audio, -1.0, 1.0).T.astype(np.float32))
    cmd = [_require("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "2",
           "-i", "-", "-c:a", "libopus", "-b:a", bitrate, str(out_path)]
    res = subprocess.run(cmd, input=stereo.tobytes(), capture_output=True)
    if res.returncode != 0:
        raise MediaError(f"Opus-Kodierung fehlgeschlagen: {res.stderr.decode(errors='replace')[:300]}")


def extract_cover(path: str | Path, out_path: str | Path) -> bool:
    cmd = [_require("ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", str(path), "-an", "-map", "0:v:0",
           "-frames:v", "1", "-vf", "scale='min(512,iw)':-2", str(out_path)]
    res = subprocess.run(cmd, capture_output=True)
    return res.returncode == 0 and Path(out_path).exists() and Path(out_path).stat().st_size > 0


def normalize_image(data: bytes, out_path: str | Path, size: int = 512) -> bool:
    """Bringt ein Coverbild auf ein quadratisches JPEG (Clone Hero mag 512x512)."""
    cmd = [_require("ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", "-", "-vf",
           f"scale={size}:{size}:force_original_aspect_ratio=increase,crop={size}:{size}", "-q:v", "3",
           str(out_path)]
    res = subprocess.run(cmd, input=data, capture_output=True)
    return res.returncode == 0 and Path(out_path).exists()


def extract_video(path: str | Path, out_path: str | Path) -> bool:
    """Übernimmt das Video ohne Ton. Kopiert wenn möglich, sonst VP8/WebM-kompatibel neu kodieren."""
    ff = _require("ffmpeg")
    res = subprocess.run([ff, "-v", "error", "-nostdin", "-y", "-i", str(path), "-map", "0:v:0", "-an",
                          "-c:v", "copy", "-movflags", "+faststart", str(out_path)], capture_output=True)
    if res.returncode == 0:
        return True
    res = subprocess.run([ff, "-v", "error", "-nostdin", "-y", "-i", str(path), "-map", "0:v:0", "-an",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-vf", "scale=-2:'min(720,ih)'",
                          str(out_path)], capture_output=True)
    if res.returncode == 0:
        return True
    # ffmpeg-Builds ohne x264 (z. B. LGPL-Build in der Windows-App): eingebauter MPEG-4-Encoder
    res = subprocess.run([ff, "-v", "error", "-nostdin", "-y", "-i", str(path), "-map", "0:v:0", "-an",
                          "-c:v", "mpeg4", "-q:v", "5", "-vf", "scale=-2:'min(720,ih)'", str(out_path)],
                         capture_output=True)
    return res.returncode == 0
