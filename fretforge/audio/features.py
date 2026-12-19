"""Noten-Ereignisse aus einer Instrumentenspur: Anschlagzeit, Stärke, Tonhöhe, Akkord-Anteil, Dauer."""

from __future__ import annotations

from dataclasses import dataclass

import librosa
import numpy as np
from scipy.ndimage import maximum_filter1d, uniform_filter1d

from .beats import FPS, HOP, ONSET_LATENCY, onset_envelope
from .io import SAMPLE_RATE

CQT_HOP = 512
CQT_FMIN = librosa.midi_to_hz(28)  # E1
CQT_BINS = 72  # 6 Oktaven
CQT_FPS = SAMPLE_RATE / CQT_HOP
HARMONIC_OFFSETS = (0, 12, 19, 24, 28)
HARMONIC_WEIGHTS = (1.0, 0.6, 0.4, 0.3, 0.2)


@dataclass
class Onset:
    time: float  # Sekunden im Originalaudio
    strength: float  # 0..1, relativ zur Umgebung
    raw: float  # 0..1, relativ zum lautesten Anschlag der Spur
    pitch: float | None  # MIDI-Tonhöhe des Grundtons
    chord: float  # 0..1, wie deutlich mehrere Töne gleichzeitig klingen
    duration: float  # Sekunden, wie lange der Ton klingt
    source: str = ""
    kind: str = ""  # bei Schlagzeug: "kick", "snare", "hat"


@dataclass
class SourceFeatures:
    name: str
    onsets: list[Onset]
    rms: np.ndarray  # Lautheit je Frame (HOP), linear
    present: float  # Anteil des Songs, in dem die Spur hörbar ist
    cqt: np.ndarray | None = None  # Betragsspektrum (CQT_BINS x Frames, CQT_HOP), nur tonale Spuren
    sal: np.ndarray | None = None  # Grundton-Salienz (gleiche Form)

    def _frames(self, t: float, length: float = 0.09) -> tuple[int, int]:
        c0 = int((t + 0.03) * CQT_FPS)
        return c0, max(c0 + 1, int((t + 0.03 + length) * CQT_FPS))

    def tone_at(self, t: float) -> tuple[float, float] | None:
        """(Tonhöhe, Akkord-Anteil) dieser Spur zum Zeitpunkt t – auch ohne eigenen Anschlag dort."""
        if self.cqt is None or self.sal is None:
            return None
        c0, c1 = self._frames(t)
        if c0 >= self.cqt.shape[1]:
            return None
        f = min(len(self.rms) - 1, int((t + 0.05) * FPS))
        if self.rms[f] < 0.05 * (np.percentile(self.rms, 98) + 1e-9):
            return None  # Spur schweigt hier
        return _pitch_chord(self.sal, self.cqt, c0, c1)[:2]

    def duration_at(self, t: float, until: float) -> float:
        """Wie lange klingt der Ton ab t (höchstens bis `until`)?"""
        if self.cqt is None or self.sal is None:
            return 0.0
        c0, c1 = self._frames(t)
        if c0 >= self.cqt.shape[1]:
            return 0.0
        root = _pitch_chord(self.sal, self.cqt, c0, c1)[2]
        return _ring_time(self.cqt, root, c0, c1, until)


def _rms(y: np.ndarray) -> np.ndarray:
    return librosa.feature.rms(y=y, frame_length=2048, hop_length=HOP)[0]


def _local_norm(values: np.ndarray, times: np.ndarray, window: float = 4.0) -> np.ndarray:
    """Normiert Anschlagstärken auf das lokale Umfeld, damit leise Strophen nicht leer bleiben."""
    out = np.empty_like(values)
    for i, t in enumerate(times):
        sel = values[(times >= t - window) & (times <= t + window)]
        ref = np.percentile(sel, 90) if sel.size else values[i]
        out[i] = values[i] / (ref + 1e-9)
    return np.clip(out, 0, 1.5) / 1.5


def refine_times(y: np.ndarray, times: np.ndarray, before: float = 0.06,
                 after: float = 0.03) -> tuple[np.ndarray, np.ndarray]:
    """Verfeinert Anschlagzeiten auf ~1,5 ms: Stelle des steilsten Lautheitsanstiegs im Rohsignal.

    Gibt (Zeiten, Anstieg in dB) zurück.
    """
    hop, win = 64, 256
    sq = np.concatenate([[0.0], np.cumsum(y.astype(np.float64) ** 2)])
    out = times.copy()
    rise = np.zeros_like(times)
    for i, t in enumerate(times):
        a = int(max(0, (t - before) * SAMPLE_RATE))
        b = int(min(len(y) - win, (t + after) * SAMPLE_RATE))
        if b - a < 4 * hop:
            continue
        starts = np.arange(a, b, hop)
        e = (sq[starts + win] - sq[starts]) / win
        loge = np.log10(e + 1e-10)
        d = loge[2:] - loge[:-2]
        k = int(np.argmax(d)) + 1
        # Zeitpunkt, an dem das Analysefenster den Anstieg erfasst -> Fensterende ~ Anschlag
        out[i] = (starts[k] + win * 0.75) / SAMPLE_RATE
        rise[i] = 10 * float(loge[min(len(loge) - 1, k + 4)] - loge[max(0, k - 4)])
    return out, rise


def _pitch_salience(cqt_db: np.ndarray) -> np.ndarray:
    """Harmonische Summation: Salienz je Grundton (Bins x Frames)."""
    lin = librosa.db_to_amplitude(cqt_db)
    sal = np.zeros_like(lin)
    for off, w in zip(HARMONIC_OFFSETS, HARMONIC_WEIGHTS):
        sal[: lin.shape[0] - off] += w * lin[off:]
    return sal


def pick_onsets(env: np.ndarray, delta: float = 0.06, wait_s: float = 0.045) -> np.ndarray:
    env = env / (np.percentile(env, 99.5) + 1e-9)
    frames = librosa.onset.onset_detect(onset_envelope=env, sr=SAMPLE_RATE, hop_length=HOP, backtrack=False,
                                        pre_max=int(0.03 * FPS), post_max=int(0.03 * FPS),
                                        pre_avg=int(0.10 * FPS), post_avg=int(0.07 * FPS),
                                        delta=delta, wait=int(wait_s * FPS), normalize=False)
    return frames


def _pitch_chord(sal: np.ndarray, cqt: np.ndarray, c0: int, c1: int) -> tuple[float, float, int]:
    s = sal[:, c0:c1].mean(axis=1)
    root = int(np.argmax(s[: CQT_BINS - 24]))
    # Akkord: Energie auf weiteren Grundtönen innerhalb einer Oktave um den Grundton.
    # (Oberton-Positionen liegen alle >= 12 Halbtöne darüber und stören hier nicht.)
    lin = cqt[:, c0:c1].mean(axis=1)
    near = [j for j in range(root - 10, root + 11) if abs(j - root) >= 2 and 0 <= j < len(lin)]
    second = float(lin[near].max()) if near else 0.0
    chord = float(np.clip((second / (lin[root] + 1e-9) - 0.3) / 0.4, 0, 1))
    return float(28 + root), chord, root


def _ring_time(cqt: np.ndarray, root: int, c0: int, c1: int, until: float) -> float:
    """Dauer, bis die Energie des Grundtons (inkl. Oktave) unter 30 % des Anschlags fällt."""
    band = cqt[max(0, root - 1): root + 2].sum(axis=0) + cqt[root + 11: root + 14].sum(axis=0)
    peak = band[c0:c1].max() if c1 > c0 else band[c0]
    end_f = min(int(until * CQT_FPS), band.shape[0])
    seg = band[c0:end_f]
    below = np.nonzero(seg < 0.3 * peak)[0]
    dur_frames = below[0] if below.size else len(seg)
    t0 = c0 / CQT_FPS - 0.03
    return float(max(0.0, min(dur_frames / CQT_FPS + 0.03, until - t0)))


def analyze_pitched(name: str, y: np.ndarray, fmin: float = 60, fmax: float = 5000) -> SourceFeatures:
    rms = _rms(y)
    present = float(np.mean(rms > 0.08 * (np.percentile(rms, 98) + 1e-9)))
    env = onset_envelope(y, fmin=fmin, fmax=fmax)
    frames = pick_onsets(env)
    cqt = np.abs(librosa.cqt(y, sr=SAMPLE_RATE, hop_length=CQT_HOP, fmin=CQT_FMIN, n_bins=CQT_BINS,
                             bins_per_octave=12))
    cqt_db = librosa.amplitude_to_db(cqt, ref=np.max)
    sal = _pitch_salience(np.maximum(cqt_db, -60))
    rms_ref = np.percentile(rms, 98) + 1e-9
    if len(frames) == 0:
        return SourceFeatures(name, [], rms, present, cqt=cqt.astype(np.float32), sal=sal.astype(np.float32))

    times, rise = refine_times(y, librosa.frames_to_time(frames, sr=SAMPLE_RATE, hop_length=HOP) - ONSET_LATENCY)
    env_n = env / (np.percentile(env, 99.5) + 1e-9)
    loud = np.array([rms[min(f + 3, len(rms) - 1)] for f in frames]) / rms_ref
    raw = (0.35 * np.clip(env_n[frames], 0, 1) + 0.35 * np.clip(rise / 15.0, 0, 1)
           + 0.3 * np.clip(loud, 0, 1))
    loc = _local_norm(raw, times)

    onsets: list[Onset] = []
    for i, (f, t) in enumerate(zip(frames, times)):
        # Spur an dieser Stelle praktisch stumm -> Übersprechen, ignorieren
        if rms[min(f + 2, len(rms) - 1)] < 0.03 * rms_ref:
            continue
        c0 = int((t + 0.03) * CQT_FPS)
        c1 = max(c0 + 1, int((t + 0.12) * CQT_FPS))
        if c0 >= sal.shape[1]:
            continue
        pitch, chord, root = _pitch_chord(sal, cqt, c0, c1)
        nxt = times[i + 1] if i + 1 < len(times) else t + 4.0
        duration = _ring_time(cqt, root, c0, c1, nxt)
        onsets.append(Onset(time=float(t), strength=float(loc[i]), raw=float(raw[i]), pitch=float(pitch),
                            chord=chord, duration=duration, source=name))
    return SourceFeatures(name, onsets, rms, present, cqt=cqt.astype(np.float32), sal=sal.astype(np.float32))


def analyze_drums(name: str, y: np.ndarray) -> SourceFeatures:
    """Schlagzeug: Bass-Drum, Snare und Becken getrennt erkennen."""
    rms = _rms(y)
    present = float(np.mean(rms > 0.08 * (np.percentile(rms, 98) + 1e-9)))
    bands = {"kick": (30, 130), "snare": (150, 2500), "hat": (6000, 16000)}
    onsets: list[Onset] = []
    envs = {k: onset_envelope(y, fmin=lo, fmax=hi) for k, (lo, hi) in bands.items()}
    for kind, env in envs.items():
        frames = pick_onsets(env, delta=0.08 if kind != "hat" else 0.1)
        if len(frames) == 0:
            continue
        env_n = env / (np.percentile(env, 99.5) + 1e-9)
        times, _ = refine_times(y, librosa.frames_to_time(frames, sr=SAMPLE_RATE, hop_length=HOP) - ONSET_LATENCY)
        raw = np.clip(env_n[frames], 0, 1.2) / 1.2
        loc = _local_norm(raw, times)
        for t, r, s in zip(times, raw, loc):
            onsets.append(Onset(time=float(t), strength=float(s), raw=float(r), pitch=None, chord=0.0,
                                duration=0.0, source=name, kind=kind))
    onsets.sort(key=lambda o: o.time)
    return SourceFeatures(name, onsets, rms, present)


def activity(rms: np.ndarray, mix_rms: np.ndarray, t0: float, t1: float) -> float:
    """Verhältnis Spur- zu Mix-Lautheit in einem Zeitfenster (0..~1)."""
    a, b = int(t0 * FPS), max(int(t0 * FPS) + 1, int(t1 * FPS))
    s = rms[a:b]
    m = mix_rms[a:b]
    if s.size == 0 or m.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(s ** 2)) / (np.sqrt(np.mean(m ** 2)) + 1e-9))


def smooth_max(x: np.ndarray, size: int) -> np.ndarray:
    return uniform_filter1d(maximum_filter1d(x, size), size)


def rhythm_score(onsets: list[Onset], to_beat_frac, t0: float, t1: float) -> float:
    """Wie deutlich liegen die Anschläge einer Spur im Zeitfenster auf Beats/Achteln?

    1.0 = zufällig verteilt, > 1.6 = klar rhythmisch. `to_beat_frac(t)` liefert die Position im Beat (0..1).
    """
    sel = [o for o in onsets if t0 <= o.time < t1]
    if len(sel) < 4:
        return 0.0
    w_total = w_on = 0.0
    for o in sel:
        frac = to_beat_frac(o.time)
        d = abs(((frac * 2) + 0.5) % 1 - 0.5) / 2  # Abstand zur nächsten Achtel in Beats
        w = 0.3 + o.raw
        w_total += w
        if d < 0.06:
            w_on += w
    chance = 0.24
    return (w_on / w_total) / chance
