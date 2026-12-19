"""Findet Soli: Stellen, an denen das Instrument, dem der Chart folgt, allein im Vordergrund steht.

Ein Takt zählt als Solo-Takt, wenn
  * der Chart dort einer Gitarre, einem Synth oder Keys folgt (direkt oder als Tonquelle im Hybrid-Modus),
  * kein Gesang zu hören ist,
  * das Instrument nicht nur Akkorde schlägt (schnelle Läufe klingen ineinander, daher großzügig),
  * es dichter, höher, abwechslungsreicher oder lauter spielt als sonst im Song.

Vor dem ersten Gesang wird nie ein Solo gesetzt (das ist meist das Intro-Riff). Die Lautheit wird gegen die
Band ohne Gesang gemessen, sonst wirkt das Instrument in jeder Gesangspause lauter. Verglichen wird jedes
Instrument nur mit sich selbst: ein Synth-Solo mit dem Synth, nicht mit der Gitarre.

Mehrere solcher Takte am Stück (mindestens vier) bilden ein Solo. Insgesamt höchstens 30 % der Takte mit
Noten werden Solo, sonst ist es kein Solo, sondern einfach der Song.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..audio.features import SourceFeatures, activity
from .events import Candidate, SectionPlan
from .grid import ChartGrid

MIN_BARS = 4
MIN_SECONDS = 6.0
MIN_NOTES = 12
MAX_SHARE = 0.3
VOCALS_ON = 0.12
SOLO_STEMS = ("guitar", "other", "piano")  # Gesang ist nie ein Solo


@dataclass
class _Bar:
    start: int
    end: int
    stem: str  # Spur, der der Chart hier folgt; leer bei Groove oder Gesang
    vocals: float
    loud: float
    n: int
    single: float
    pitch: float | None
    distinct: int
    score: float = 0.0
    quiet: bool = False  # kein Gesang und nicht im Intro


def _bars(features: dict[str, SourceFeatures], plans: list[SectionPlan], mix_rms: np.ndarray,
          grid: ChartGrid, end_tick: int) -> list[_Bar]:
    voc = features.get("vocals")
    band = mix_rms
    if voc is not None:
        v = np.zeros_like(mix_rms)
        k = min(len(v), len(voc.rms))
        v[:k] = voc.rms[:k]
        band = np.sqrt(np.maximum(mix_rms ** 2 - v ** 2, 0.05 * mix_rms ** 2))
    out = []
    for start in range(0, end_tick, grid.bar_ticks):
        end = start + grid.bar_ticks
        t0 = grid.tick_to_sec(start) - grid.pad
        t1 = grid.tick_to_sec(end) - grid.pad
        plan = next((p for p in plans if p.start_tick <= start < p.end_tick), None)
        stem = plan.source.split(":")[-1] if plan is not None and t1 > 0 else ""
        src = features.get(stem) if stem in SOLO_STEMS else None
        ons = [o for o in src.onsets if t0 <= o.time < t1] if src is not None else []
        pitches = [o.pitch for o in ons if o.pitch is not None]
        out.append(_Bar(
            start, end, stem if src is not None else "",
            vocals=activity(voc.rms, mix_rms, max(0.0, t0), t1) if voc is not None and t1 > 0 else 0.0,
            loud=activity(src.rms, band, max(0.0, t0), t1) if src is not None else 0.0,
            n=len(ons),
            single=float(np.mean([o.chord < 0.5 for o in ons])) if ons else 0.0,
            pitch=float(np.median(pitches)) if pitches else None,
            distinct=len({round(p) for p in pitches}),
        ))
    return out


def find_solos(expert: list[Candidate], plans: list[SectionPlan], features: dict[str, SourceFeatures],
               mix_rms: np.ndarray, grid: ChartGrid, end_tick: int, separated: bool) -> list[tuple[int, int]]:
    """Liefert Solo-Bereiche als (Start-Tick, End-Tick), End-Tick exklusiv und auf Taktgrenzen."""
    if not separated or not expert:
        return []  # ohne Stem-Trennung fehlt die Info, wer gerade spielt
    bars = _bars(features, plans, mix_rms, grid, end_tick)
    played = [b for b in bars if b.stem and b.n >= 2]
    if len(played) < 2 * MIN_BARS:
        return []
    ref: dict[str, tuple[float, float, float, float]] = {}
    for stem in {b.stem for b in played}:
        own = [b for b in played if b.stem == stem]
        with_pitch = [b.pitch for b in own if b.pitch is not None]
        ref[stem] = (float(np.median([b.n for b in own])),
                     float(np.median(with_pitch)) if with_pitch else 0.0,
                     float(np.median([b.distinct for b in own])),
                     float(np.median([b.loud for b in own])))

    # Gesang: Schwelle relativ zum Song (getrennte Gesangsspuren haben oft etwas Übersprechen)
    sung = [b.vocals for b in bars if b.vocals >= VOCALS_ON]
    has_vocals = len(sung) >= MIN_BARS
    vocals_on = max(VOCALS_ON, 0.5 * float(np.median(sung))) if has_vocals else float("inf")
    first_sung = next((i for i in range(len(bars) - 1)
                       if bars[i].vocals >= vocals_on and bars[i + 1].vocals >= vocals_on), 0) if has_vocals else 0

    for i, b in enumerate(bars):
        b.quiet = b.vocals < vocals_on and i >= first_sung
        if not b.stem or b.stem not in ref or b.n < grid.meter or not b.quiet or b.single < 0.3:
            continue
        med_n, med_pitch, med_distinct, med_loud = ref[b.stem]
        busier = b.n / max(1.0, med_n) - 1.0
        higher = ((b.pitch - med_pitch) / 7.0) if b.pitch is not None else 0.0
        varied = (b.distinct - med_distinct) / max(2.0, med_distinct)
        louder = b.loud / (med_loud + 1e-9) - 1.0
        b.score = max(0.0, busier) + max(0.0, higher) + max(0.0, varied) + 0.5 * max(0.0, louder)
        if b.score < 0.45:  # mindestens eine Sache muss deutlich herausstechen
            b.score = 0.0

    # zusammenhängende Läufe; ein einzelner schwacher Takt dazwischen wird überbrückt
    runs: list[list[_Bar]] = []
    run: list[_Bar] = []
    gap = 0
    for b in bars:
        if b.score > 0:
            run.append(b)
            gap = 0
        elif run and gap == 0 and b.stem and b.quiet:
            run.append(b)
            gap = 1
        else:
            if run:
                runs.append(run)
            run, gap = [], 0
    if run:
        runs.append(run)

    ticks = np.array([c.tick for c in expert])
    found = []
    for r in runs:
        while r and r[-1].score == 0:
            r = r[:-1]
        if len(r) < MIN_BARS:
            continue
        start, end = r[0].start, r[-1].end
        secs = grid.tick_to_sec(end) - grid.tick_to_sec(start)
        notes = int(((ticks >= start) & (ticks < end)).sum())
        if secs < MIN_SECONDS or notes < MIN_NOTES:
            continue
        found.append((float(np.mean([b.score for b in r])), start, end, len(r)))

    charted = len({int(t) // grid.bar_ticks for t in ticks})  # Takte mit Noten, egal welche Quelle
    budget = MAX_SHARE * charted
    chosen, used = [], 0
    for _, start, end, n in sorted(found, reverse=True):
        if used + n > budget:
            continue
        chosen.append((start, end))
        used += n
    return sorted(chosen)
