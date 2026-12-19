"""Erzeugt synthetische Testsongs mit bekanntem Tempo, Takt und Noten."""

from __future__ import annotations

import numpy as np

SR = 44100


def _kick(n):
    t = np.arange(n) / SR
    f = 50 + 90 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 12)


def _snare(n, rng):
    t = np.arange(n) / SR
    return (rng.standard_normal(n) * 0.6 + np.sin(2 * np.pi * 190 * t)) * np.exp(-t * 18)


def _hat(n, rng):
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    noise = np.diff(np.concatenate([[0], noise]))  # hochpassiger
    return noise * np.exp(-t * 60) * 0.25


def _pluck(freq, n):
    t = np.arange(n) / SR
    env = np.exp(-t * 3.0) * np.minimum(1, t * 400)
    sig = sum(np.sin(2 * np.pi * freq * h * t) / h for h in range(1, 6))
    return np.tanh(2.5 * sig) * env * 0.5


def _add(buf, start, sig):
    s = int(round(start * SR))
    if s >= len(buf):
        return
    e = min(len(buf), s + len(sig))
    buf[s:e] += sig[: e - s]


def make_song(bpm=128.0, bars=24, start=0.7, meter=4, seed=1, guitar=True, drums=True, swing=False):
    """Gibt (stereo, info) zurück. info enthält Beat-Zeiten, Downbeats und Gitarrennoten (Zeit, MIDI)."""
    rng = np.random.default_rng(seed)
    beat = 60.0 / bpm
    total = start + bars * meter * beat + 2.0
    n = int(total * SR)
    drum = np.zeros(n)
    gtr = np.zeros(n)
    bass = np.zeros(n)
    beats = [start + i * beat for i in range(bars * meter)]
    downbeats = beats[::meter]
    riff = [52, 52, 55, 57, 52, 59, 57, 55]  # E-Moll-Riff in Achteln
    notes = []
    for b in range(bars):
        for q in range(meter):
            t = start + (b * meter + q) * beat
            if drums:
                if q == 0 or (meter == 4 and q == 2):
                    _add(drum, t, _kick(int(0.3 * SR)) * (1.0 if q == 0 else 0.8))
                if q % 2 == 1:
                    _add(drum, t, _snare(int(0.25 * SR), rng) * 0.7)
                for e in (0, 1):
                    off = e * beat * (2 / 3 if swing else 0.5)
                    _add(drum, t + off, _hat(int(0.08 * SR), rng))
            root = 40 if (b // 2) % 2 == 0 else 43
            _add(bass, t, _pluck(440 * 2 ** ((root - 69) / 12), int(beat * SR)) * 0.6)
            if guitar:
                for e in (0, 1):
                    off = e * beat * (2 / 3 if swing else 0.5)
                    midi = riff[(q * 2 + e) % len(riff)] + (12 if b >= bars // 2 else 0)
                    _add(gtr, t + off, _pluck(440 * 2 ** ((midi - 69) / 12), int(0.45 * beat * SR)))
                    notes.append((t + off, midi))
    mix = 0.8 * drum + 0.5 * gtr + 0.5 * bass
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.9
    stereo = np.stack([mix, mix]).astype(np.float32)
    stems = {
        "drums": np.stack([drum, drum]).astype(np.float32) * 0.6,
        "guitar": np.stack([gtr, gtr]).astype(np.float32) * 0.4,
        "bass": np.stack([bass, bass]).astype(np.float32) * 0.4,
        "other": np.zeros((2, n), np.float32),
        "vocals": np.zeros((2, n), np.float32),
        "piano": np.zeros((2, n), np.float32),
    }
    return stereo, stems, {"beats": np.array(beats), "downbeats": np.array(downbeats), "notes": notes,
                           "bpm": bpm, "meter": meter}
