"""Einlesen verschiedener Dateivarianten (läuft auch unter Windows in der CI)."""

import subprocess
import wave

import numpy as np
import pytest

from fretforge.audio import io as aio


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    d = tmp_path_factory.mktemp("io")
    t = np.arange(44100 * 4) / 44100
    y = (np.sin(2 * np.pi * 220 * t) * 0.3 * 32767).astype(np.int16)
    path = d / "src.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(np.repeat(y, 2).tobytes())
    cover = d / "cover.jpg"
    subprocess.run([aio._require("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=300x300",
                    "-frames:v", "1", str(cover)], check=True)
    return d, path, cover


VARIANTS = {
    "plain.flac": [],
    "hires.flac": ["-ar", "96000", "-sample_fmt", "s32"],
    "mono.flac": ["-ac", "1"],
    "tags.flac": ["-metadata", "title=Ōsaka – Ärger Á ő ‘x’ 東京", "-metadata", "artist=Mötley Crüe"],
    "song.mp3": [],
    "song.m4a": ["-c:a", "aac"],
    "song.ogg": ["-c:a", "libopus"],
}


@pytest.mark.parametrize("name", list(VARIANTS) + ["cover.flac", "cover.mp3"])
def test_probe_and_decode(src, name):
    d, wav, cover = src
    out = d / name
    ff = aio._require("ffmpeg")
    if name.startswith("cover."):
        cmd = [ff, "-v", "error", "-y", "-i", str(wav), "-i", str(cover), "-map", "0:a", "-map", "1:v",
               "-c:v", "mjpeg", "-disposition:v", "attached_pic",
               "-metadata", "title=Bjørk – Ångström", "-metadata:s:v", "comment=Cover (front)", str(out)]
    else:
        cmd = [ff, "-v", "error", "-y", "-i", str(wav), *VARIANTS[name], str(out)]
    subprocess.run(cmd, check=True)
    info = aio.probe(out)
    assert info.has_audio, name
    assert 3.5 < info.duration < 4.5
    if name.startswith("cover."):
        assert info.has_cover and not info.has_video
    if name == "tags.flac":
        assert info.tags.get("title", "").startswith("Ōsaka")
    audio = aio.decode(out)
    assert audio.shape[0] == 2 and abs(audio.shape[1] / 44100 - 4.0) < 0.1
