"""Beat-, Takt- und Tempo-Erkennung.

Ergebnis ist ein Beat-Raster: Liste von Beat-Zeitpunkten, Taktart und welcher Beat
ein Taktanfang ist. Daraus entsteht später die Tempokarte des Charts.

Vorgehen:
1. Onset-Hüllkurve aus Schlagzeug (+ Bass), sonst aus dem perkussiven Anteil.
2. Tempo-Schätzung + dynamische Beat-Verfolgung (librosa).
3. Beats werden stückweise durch Geraden angenähert: konstante Tempoabschnitte
   bleiben exakt konstant (keine zitternde Tempokarte), echte Tempowechsel bleiben erhalten.
4. Taktart (3/4 oder 4/4) und Position der Eins über Bass-Drum- und Harmoniewechsel.
"""

from __future__ import annotations

from dataclasses import dataclass

import librosa
import numpy as np

from .io import SAMPLE_RATE
from .separation import Stems

HOP = 256
FPS = SAMPLE_RATE / HOP
# Die Onset-Hüllkurve (Fensterlänge, Differenz über 2 Frames) meldet Anschläge systematisch
# etwas zu spät. Gemessen an synthetischen Signalen mit exakt bekannten Anschlägen.
ONSET_LATENCY = 0.014


@dataclass
class BeatGrid:
    beats: np.ndarray  # Beat-Zeiten in Sekunden (Originalaudio), streng steigend, deckt ganzen Song ab
    meter: int  # Schläge pro Takt
    downbeat_index: int  # Index des ersten Beats, der eine Eins ist
    bpm: float  # dominantes Tempo
    confidence: float  # 0..1, wie gut Beats und Onsets zusammenpassen

    def period_at(self, t: float) -> float:
        i = int(np.clip(np.searchsorted(self.beats, t) - 1, 0, len(self.beats) - 2))
        return float(self.beats[i + 1] - self.beats[i])


def onset_envelope(y: np.ndarray, sr: int = SAMPLE_RATE, fmin: float | None = None,
                   fmax: float | None = None) -> np.ndarray:
    lo, hi = fmin or 0.0, fmax or sr / 2
    n_mels = 96 if hi - lo > 3000 else 48 if hi - lo > 600 else 16
    # Höchstens ein Filter je zwei FFT-Bins im Band, sonst bleiben Filter leer.
    n_mels = int(max(2, min(n_mels, (hi - lo) / (sr / 2048) / 2)))
    S = librosa.feature.melspectrogram(y=y, sr=sr, n_fft=2048, hop_length=HOP, n_mels=n_mels,
                                       fmin=fmin or 0.0, fmax=fmax)
    S_db = librosa.power_to_db(S, ref=np.max)
    env = librosa.onset.onset_strength(S=S_db, sr=sr, hop_length=HOP, lag=2, max_size=3)
    return env.astype(np.float64)


def _beat_source(stems: Stems) -> np.ndarray:
    if stems.separated:
        y = stems.mono("drums") + 0.5 * stems.mono("bass")
        # Song ohne Schlagzeug (Ballade, Akustik): auf den Mix zurückfallen
        if np.sqrt(np.mean(stems.mono("drums") ** 2)) < 0.02 * np.sqrt(np.mean(stems.mono("mix") ** 2)) + 1e-9:
            y = stems.mono("mix")
        return y
    return stems.mono("percussive")


def _fold_tempo(bpm: float) -> float:
    while bpm < 70:
        bpm *= 2
    while bpm > 190:
        bpm /= 2
    return bpm


def _segment_fit(beats: np.ndarray, tol: float = 0.022) -> np.ndarray:
    """Nähert Beat-Zeiten stückweise linear an (konstantes Tempo je Abschnitt)."""
    n = len(beats)
    if n < 4:
        return beats.copy()
    fitted = np.zeros(n)
    weight = np.zeros(n)
    i = 0
    while i < n - 1:
        j = min(n, i + 4)
        best = None
        while j <= n:
            k = np.arange(i, j)
            coef = np.polyfit(k, beats[i:j], 1)
            res = np.abs(np.polyval(coef, k) - beats[i:j])
            # einzelne Ausreißer (verschluckter Beat) tolerieren, systematische Drift nicht
            if np.percentile(res, 90) > tol or res.max() > 2.5 * tol:
                break
            best = (j, coef)
            j += 1
        if best is None:  # selbst 4 Beats passen nicht: kurzen Abschnitt direkt übernehmen
            end = min(n, i + 2)
            fitted[i:end] += beats[i:end]
            weight[i:end] += 1
            i = end - 1 if end < n else n
            continue
        end, coef = best
        k = np.arange(i, end)
        fitted[i:end] += np.polyval(coef, k)
        weight[i:end] += 1
        if end >= n:
            break
        i = end - 1  # Grenzbeat gehört zu beiden Abschnitten
    weight[weight == 0] = 1
    fitted /= weight
    # streng steigend erzwingen
    for k in range(1, n):
        if fitted[k] <= fitted[k - 1] + 0.1:
            fitted[k] = fitted[k - 1] + max(0.1, beats[k] - beats[k - 1])
    return fitted


def _smooth_fit(beats: np.ndarray, window: int = 17) -> np.ndarray:
    """Für frei gespielte Songs (ohne Klick): Tempo driftet langsam. Beat-Zeiten glätten
    (lokale quadratische Regression), damit Tracker-Zittern verschwindet, die Drift aber bleibt."""
    from scipy.signal import savgol_filter

    if len(beats) < window + 2:
        return beats.copy()
    k = np.arange(len(beats))
    # erst grob linear, dann Rest glätten -> stabil auch am Rand
    coef = np.polyfit(k, beats, 1)
    rest = beats - np.polyval(coef, k)
    smooth = np.polyval(coef, k) + savgol_filter(rest, window, 2, mode="interp")
    for i in range(1, len(smooth)):
        if smooth[i] <= smooth[i - 1] + 0.1:
            smooth[i] = smooth[i - 1] + 0.1
    return smooth


def fit_beats(beats: np.ndarray) -> np.ndarray:
    """Konstantes Tempo bleibt exakt konstant (Studio/Klick), driftendes Tempo wird geglättet (Live-Band)."""
    pieces = _segment_fit(beats)
    seg_count = int(np.sum(np.abs(np.diff(np.diff(pieces))) > 1e-6))
    if seg_count <= max(3, len(beats) // 48):
        return pieces
    return _smooth_fit(beats)


def _extend(beats: np.ndarray, duration: float) -> np.ndarray:
    """Raster bis Liedanfang (0 s) und über das Liedende hinaus fortsetzen."""
    beats = list(beats)
    p0 = beats[1] - beats[0]
    while beats[0] - p0 > -1e-6:
        beats.insert(0, beats[0] - p0)
    p1 = beats[-1] - beats[-2]
    while beats[-1] < duration + 4 * p1:
        beats.append(beats[-1] + p1)
    return np.array(beats)


def _downbeat(beats: np.ndarray, stems: Stems) -> tuple[int, int]:
    """Bestimmt Taktart (3 oder 4) und den Index der ersten Eins."""
    sr = SAMPLE_RATE
    low_src = stems.mono("drums") if stems.separated else stems.mono("mix")
    low = onset_envelope(low_src, sr, fmin=30, fmax=120)
    harm_src = stems.mono("bass") + stems.mono("other") if stems.separated else stems.mono("harmonic")
    chroma = librosa.feature.chroma_stft(y=harm_src, sr=sr, hop_length=HOP * 4, n_fft=4096)
    chroma = chroma / (np.linalg.norm(chroma, axis=0, keepdims=True) + 1e-9)

    def at(env, t, hop):
        f = int(round(t * sr / hop))
        lo, hi = max(0, f - 2), min(len(env) if env.ndim == 1 else env.shape[1], f + 3)
        return env[lo:hi].max() if hi > lo else 0.0

    valid = [b for b in beats if 0 <= b < len(low) / FPS]
    if len(valid) < 16:
        return 4, 0
    offset = int(np.searchsorted(beats, valid[0]))
    kick = np.array([at(low, t, HOP) for t in valid])
    kick = kick / (np.percentile(kick, 95) + 1e-9)
    change = np.zeros(len(valid))
    for i, t in enumerate(valid):
        f = int(t * sr / (HOP * 4))
        a = chroma[:, max(0, f - 6):f].mean(axis=1) if f > 0 else None
        b = chroma[:, f:f + 6].mean(axis=1) if f < chroma.shape[1] else None
        if a is not None and b is not None and a.size and b.size:
            change[i] = 1 - float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
    change = change / (np.percentile(change, 95) + 1e-9)
    score = 0.6 * kick + 0.4 * change

    best = (-1e9, 4, 0)
    for meter in (4, 3):
        for phase in range(meter):
            on = score[phase::meter]
            off = np.delete(score, np.arange(phase, len(score), meter))
            contrast = on.mean() - off.mean()
            if meter == 3:
                contrast -= 0.08  # 4/4 ist deutlich häufiger: nur bei klarem Befund 3/4
            if contrast > best[0]:
                best = (contrast, meter, phase)
    _, meter, phase = best
    return meter, (offset + phase) % meter


def _backbeat_between(env: np.ndarray, mid_env: np.ndarray, tempo: float) -> bool:
    """Liegen kräftige (Snare-)Schläge genau zwischen den Beats, ist das Tempo halbiert erkannt worden."""
    _, frames = librosa.beat.beat_track(onset_envelope=env, sr=SAMPLE_RATE, hop_length=HOP, bpm=tempo,
                                        tightness=200, trim=True)
    if len(frames) < 8:
        return False
    mids = ((frames[:-1] + frames[1:]) / 2).astype(int)

    def peak(fr):
        return np.array([mid_env[max(0, f - 2):f + 3].max() for f in fr if f + 3 < len(mid_env)])

    on, between = peak(frames), peak(mids)
    ratio = float(np.median(between)) / (float(np.median(on)) + 1e-9)
    return ratio >= 0.5


def detect_beats(stems: Stems) -> BeatGrid:
    y = _beat_source(stems)
    duration = y.shape[0] / SAMPLE_RATE
    env = onset_envelope(y)
    tempo = float(np.atleast_1d(librosa.feature.tempo(onset_envelope=env, sr=SAMPLE_RATE, hop_length=HOP,
                                                      start_bpm=120, std_bpm=1.0))[0])
    tempo = _fold_tempo(tempo)
    if tempo < 100 and _backbeat_between(env, onset_envelope(y, fmin=180, fmax=4000), tempo):
        tempo *= 2
    _, frames = librosa.beat.beat_track(onset_envelope=env, sr=SAMPLE_RATE, hop_length=HOP, bpm=tempo,
                                        tightness=200, trim=True)
    raw = librosa.frames_to_time(frames, sr=SAMPLE_RATE, hop_length=HOP) - ONSET_LATENCY
    if len(raw) < 8:  # kein erkennbarer Puls: festes Raster mit geschätztem Tempo
        period = 60.0 / tempo
        raw = np.arange(0.0, duration, period)
    fitted = fit_beats(raw)
    beats = _extend(fitted, duration)

    # Konfidenz: Anteil Onset-Energie nahe der Beats
    norm = env / (env.max() + 1e-9)
    near = np.zeros_like(norm, dtype=bool)
    for b in beats:
        f = int(round(b * FPS))
        near[max(0, f - 3):f + 4] = True
    near = near[: len(norm)]
    confidence = float(np.clip((norm[near].sum() / (norm.sum() + 1e-9) - near.mean()) / (1 - near.mean() + 1e-9) * 2,
                               0, 1))

    meter, downbeat = _downbeat(beats, stems)
    periods = np.diff(beats)
    bpm = float(60.0 / np.median(periods))
    return BeatGrid(beats=beats, meter=meter, downbeat_index=downbeat, bpm=bpm, confidence=confidence)
