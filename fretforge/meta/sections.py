"""Grobe Songstruktur (für Abschnittsnamen im Übungsmodus von Clone Hero)."""

from __future__ import annotations

import librosa
import numpy as np

from ..audio.beats import BeatGrid
from ..audio.io import SAMPLE_RATE


def detect_sections(y: np.ndarray, beats: BeatGrid) -> list[tuple[float, str]]:
    duration = len(y) / SAMPLE_RATE
    hop = 1024
    chroma = librosa.feature.chroma_cqt(y=y, sr=SAMPLE_RATE, hop_length=hop)
    mfcc = librosa.feature.mfcc(y=y, sr=SAMPLE_RATE, hop_length=hop, n_mfcc=13)
    # Takt-synchron mitteln
    bar_times = beats.beats[beats.downbeat_index::beats.meter]
    bar_times = bar_times[(bar_times >= 0) & (bar_times < duration)]
    if len(bar_times) < 12:
        return [(0.0, "Intro")] if duration > 0 else []
    frames = librosa.time_to_frames(bar_times, sr=SAMPLE_RATE, hop_length=hop)
    feats = np.vstack([librosa.util.normalize(chroma, axis=0), librosa.util.normalize(mfcc, axis=1)])
    sync = librosa.util.sync(feats, frames, aggregate=np.median)
    k = int(np.clip(round(duration / 22), 3, 12))
    k = min(k, sync.shape[1] - 1)
    bounds = librosa.segment.agglomerative(sync, k)
    bounds = sorted(set(int(b) for b in bounds) | {0})
    # Bounds sind Indizes in sync; sync[0] gehört zum Teil vor dem ersten Takt
    seg_feats = []
    edges = bounds + [sync.shape[1]]
    for a, b in zip(edges[:-1], edges[1:]):
        seg_feats.append(sync[:, a:b].mean(axis=1))
    labels: list[int] = []
    protos: list[np.ndarray] = []
    for f in seg_feats:
        best, sim = None, 0.0
        for j, pr in enumerate(protos):
            s = float(np.dot(f, pr) / (np.linalg.norm(f) * np.linalg.norm(pr) + 1e-9))
            if s > sim:
                best, sim = j, s
        if best is not None and sim > 0.97:
            labels.append(best)
        else:
            protos.append(f)
            labels.append(len(protos) - 1)
    out: list[tuple[float, str]] = []
    counts: dict[int, int] = {}
    letters: dict[int, str] = {}
    for i, (b, lab) in enumerate(zip(bounds, labels)):
        t = 0.0 if b == 0 else float(bar_times[min(b - 1, len(bar_times) - 1)])
        counts[lab] = counts.get(lab, 0) + 1
        if i == 0:
            name = "Intro"
        elif i == len(bounds) - 1 and len(bounds) > 3:
            name = "Outro"
        else:
            letter = letters.setdefault(lab, chr(ord("A") + len(letters) % 26))
            name = f"Teil {letter}" + (f" {counts[lab]}" if counts[lab] > 1 else "")
        out.append((t, name))
    return out
