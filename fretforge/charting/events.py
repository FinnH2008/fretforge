"""Vom Audio-Ereignis zur Notenkandidatin: Quellenwahl je Abschnitt, Raster-Einrasten, Auswahl."""

from __future__ import annotations

import bisect
from dataclasses import dataclass, replace

import numpy as np

from ..audio.features import Onset, SourceFeatures, activity, rhythm_score
from .grid import ChartGrid
from .model import RESOLUTION
from .rules import LEVEL_THRESHOLD, LEVEL_WEIGHT, DifficultyRules

# Modi
AUTO = "auto"  # je Abschnitt: Gitarre, wenn da – sonst Lead-Instrument – sonst Groove
GUITAR = "guitar"  # nur Gitarre (Fallback Lead/Groove, wenn keine Gitarre spielt)
GROOVE = "groove"  # im Takt zu Schlagzeug & Bass spielen (gut für Pop/Elektro)
VOCALS = "vocals"  # der Gesang ist die Melodie (Gesangsgitarre) – nur auf ausdrücklichen Wunsch
MODES = (AUTO, GUITAR, GROOVE, VOCALS)

# Genres, in denen Gitarre oft nur Beiwerk ist -> Gitarre muss deutlicher hörbar sein
_POP_GENRES = ("pop", "dance", "electro", "edm", "house", "techno", "hip hop", "hip-hop", "rap", "r&b", "schlager",
               "trance", "disco", "k-pop", "synth")
_ROCK_GENRES = ("rock", "metal", "punk", "grunge", "core", "emo", "indie", "alternative", "blues", "country")


def genre_bias(genre: str | None) -> float:
    g = (genre or "").lower()
    if any(k in g for k in _ROCK_GENRES):
        return -0.05
    if any(k in g for k in _POP_GENRES):
        return 0.08
    return 0.0


@dataclass
class Candidate:
    tick: int
    time: float  # Sekunden im (verlängerten) Chart-Audio
    level: int
    strength: float
    pitch: float | None
    chord: float
    duration: float
    source: str
    kind: str = ""

    def priority(self, prev_pitch: float | None) -> float:
        melodic = 0.0
        if self.pitch is not None and prev_pitch is not None and abs(self.pitch - prev_pitch) >= 1:
            melodic = 0.08
        return LEVEL_WEIGHT[self.level] * 0.55 + self.strength * 0.37 + melodic + 0.04 * self.chord


RHYTHM_OK = 1.6  # ab hier gelten die Anschläge einer Spur als rhythmisch verlässlich


@dataclass
class SectionPlan:
    start_tick: int
    end_tick: int
    source: str  # "guitar", "lead:<stem>", "hybrid:<stem>", "groove"


# ---------------------------------------------------------------- Quellenwahl

def plan_sources(features: dict[str, SourceFeatures], mix_rms: np.ndarray, grid: ChartGrid, mode: str,
                 genre: str | None, separated: bool, end_tick: int) -> list[SectionPlan]:
    win = 2 * grid.bar_ticks
    guitar_th = 0.16 + genre_bias(genre)

    def beat_frac(t: float) -> float:
        return grid.sec_to_tick(t + grid.pad) / RESOLUTION % 1.0

    plans: list[SectionPlan] = []
    for start in range(0, end_tick, win):
        end = start + win
        t0 = grid.tick_to_sec(start) - grid.pad
        t1 = grid.tick_to_sec(end) - grid.pad
        if t1 <= 0:
            plans.append(SectionPlan(start, end, "groove"))
            continue

        def count(name):
            f = features.get(name)
            return 0 if f is None else sum(1 for o in f.onsets if t0 <= o.time < t1)

        def act(name):
            f = features.get(name)
            return 0.0 if f is None else activity(f.rms, mix_rms, max(0.0, t0), t1)

        def rhythmic(name):
            f = features.get(name)
            return 0.0 if f is None else rhythm_score(f.onsets, beat_frac, max(0.0, t0), t1)

        def tonal(name):
            # klare Anschläge im Takt -> direkt; sonst Rhythmus von Drums/Bass, Töne von dieser Spur
            return name if rhythmic(name) >= RHYTHM_OK else f"hybrid:{name}"

        if mode == GROOVE:
            src = "groove"
        elif not separated:
            if count("harmonic") < 2:
                src = "groove"
            else:
                src = "lead:harmonic" if rhythmic("harmonic") >= RHYTHM_OK else "hybrid:harmonic"
        elif act("guitar") >= (0.10 if mode == GUITAR else guitar_th) and count("guitar") >= 2:
            src = tonal("guitar")
        elif mode == VOCALS and act("vocals") >= 0.12 and count("vocals") >= 3:
            src = tonal("vocals")
            src = src if src.startswith("hybrid:") else "lead:vocals"
        else:
            # Standard: dem Lied folgen (Instrumente), nie dem Gesang – der ist nur im Modus "Gesang" Quelle
            leads = sorted((s for s in ("other", "piano") if s in features), key=act, reverse=True)
            best_lead = next((s for s in leads if act(s) >= 0.18 and count(s) >= 3), None)
            if best_lead is None:
                src = "groove"
            else:
                t = tonal(best_lead)
                src = t if t.startswith("hybrid:") else f"lead:{best_lead}"
        plans.append(SectionPlan(start, end, src))

    # Glätten: einzelne abweichende Abschnitte an Nachbarn angleichen (kein ständiges Hin und Her)
    for i in range(1, len(plans) - 1):
        if plans[i - 1].source == plans[i + 1].source != plans[i].source:
            plans[i].source = plans[i - 1].source
    return plans


# ---------------------------------------------------------------- Raster

STRAIGHT = ((0.0, 1), (0.25, 3), (0.5, 2), (0.75, 3))
TRIPLET = ((0.0, 1), (1 / 3, 4), (2 / 3, 4))


def detect_triplet_feel(times: list[float], grid: ChartGrid) -> bool:
    """Swing/Triolen nur, wenn Anschläge klar häufiger auf 1/3 und 2/3 als auf 1/4, 1/2, 3/4 liegen.

    Verglichen wird die Dichte je Position, sonst gewinnen Triolen bei zufällig verteilten
    Anschlägen (zwei breite Fenster gegen eines).
    """
    w = 0.05
    straight = triplet = 0
    for t in times:
        frac = grid.sec_to_tick(t) / RESOLUTION % 1.0
        if min(abs(frac - x) for x in (0.25, 0.5, 0.75)) < w:
            straight += 1
        if min(abs(frac - x) for x in (1 / 3, 2 / 3)) < w:
            triplet += 1
    per_straight = straight / 3
    per_triplet = triplet / 2
    return triplet >= 16 and per_triplet > 2.0 * per_straight


def snap(t: float, grid: ChartGrid, triplet: bool) -> tuple[int, int] | None:
    tf = grid.sec_to_tick(t)
    beat = int(np.floor(tf / RESOLUTION))
    frac = tf / RESOLUTION - beat
    positions = TRIPLET if triplet else STRAIGHT
    best = None
    for pos, level in positions + ((1.0, 1),):
        d = abs(frac - pos)
        if best is None or d < best[0]:
            best = (d, pos, level)
    d, pos, level = best
    tol = 0.13 if triplet else 0.11  # in Beats
    if d > tol:
        return None
    tick = int(round((beat + pos) * RESOLUTION))
    if tick % (grid.meter * RESOLUTION) == 0:
        level = 0
    return tick, level


# ---------------------------------------------------------------- Kandidaten

def _groove_pitch(features: dict[str, SourceFeatures], t: float, kind: str) -> float:
    bass = features.get("bass")
    base = 40.0
    if bass is not None and bass.onsets:
        times = [o.time for o in bass.onsets]
        i = bisect.bisect_right(times, t + 0.03) - 1
        if i >= 0 and t - times[i] < 2.0 and bass.onsets[i].pitch is not None:
            base = bass.onsets[i].pitch
    return base + {"kick": 0.0, "snare": 7.0, "hat": 12.0}.get(kind, 0.0)


def build_candidates(features: dict[str, SourceFeatures], plans: list[SectionPlan], grid: ChartGrid,
                     separated: bool) -> tuple[list[Candidate], bool]:
    drum_name = "drums" if separated else "percussive"
    raw: list[tuple[float, object, str]] = []
    for plan in plans:
        t0 = grid.tick_to_sec(plan.start_tick) - grid.pad
        t1 = grid.tick_to_sec(plan.end_tick) - grid.pad
        if plan.source == "groove":
            f = features.get(drum_name)
            if f is None:
                continue
            for o in f.onsets:
                if t0 <= o.time < t1:
                    raw.append((o.time, o, "groove"))
        elif plan.source.startswith("hybrid:"):
            # Rhythmus aus Bass-Drum, Snare und Bass – Tonhöhe/Akkord aus der gewählten Spur
            tone_src = features.get(plan.source.split(":", 1)[1])
            if tone_src is None:
                continue
            rhythm: list[Onset] = []
            for rname, kinds in ((drum_name, ("kick", "snare")), ("bass", None)):
                rf = features.get(rname)
                if rf is not None:
                    rhythm += [o for o in rf.onsets if t0 <= o.time < t1 and (kinds is None or o.kind in kinds)]
            rhythm.sort(key=lambda o: o.time)
            for i, o in enumerate(rhythm):
                tone = tone_src.tone_at(o.time)
                if tone is None:
                    continue  # die Spur klingt hier nicht
                nxt = rhythm[i + 1].time if i + 1 < len(rhythm) else o.time + 2.0
                pitch, chord = tone
                raw.append((o.time, Onset(time=o.time, strength=o.strength, raw=o.raw, pitch=pitch, chord=chord,
                                          duration=tone_src.duration_at(o.time, max(nxt, o.time + 0.5)),
                                          source=tone_src.name, kind=o.kind or "bass"), "hybrid"))
        else:
            name = plan.source.split(":", 1)[1] if ":" in plan.source else plan.source
            f = features.get(name)
            if f is None:
                continue
            for o in f.onsets:
                if t0 <= o.time < t1:
                    raw.append((o.time, o, name))

    triplet = detect_triplet_feel([t + grid.pad for t, o, _ in raw if o.strength > 0.3], grid)
    by_tick: dict[int, Candidate] = {}
    for t, o, src in raw:
        snapped = snap(t + grid.pad, grid, triplet)
        if snapped is None:
            continue
        tick, level = snapped
        strength = 0.6 * o.strength + 0.4 * o.raw
        if src == "groove":
            # Becken nur als Füllung: deutlich schwächer gewichten als Bass-Drum/Snare
            strength *= {"kick": 1.0, "snare": 0.95, "hat": 0.45}.get(o.kind, 0.8)
            pitch = _groove_pitch(features, t, o.kind)
        else:
            pitch = o.pitch
        if src in ("groove", "hybrid") and level == 3:
            # Sechzehntel aus Schlagzeug/Bass (Ghost-Notes, Doppel-Bass) sind seltener Gitarrenrhythmus
            strength *= 0.75
        cand = Candidate(tick=tick, time=grid.tick_to_sec(tick), level=level, strength=float(strength),
                         pitch=pitch, chord=o.chord, duration=o.duration, source=src, kind=o.kind)
        old = by_tick.get(tick)
        if old is None:
            by_tick[tick] = cand
        else:
            keep = cand if cand.strength > old.strength else old
            by_tick[tick] = replace(keep, chord=max(old.chord, cand.chord),
                                    duration=max(old.duration, cand.duration))
    return sorted(by_tick.values(), key=lambda c: c.tick), triplet


# ---------------------------------------------------------------- Auswahl

def expert_filter(cands: list[Candidate]) -> list[Candidate]:
    """Wirft schwache Kandidaten auf feinen Rasterpositionen raus (Hall, Doppelanschläge)."""
    out = [c for c in cands if c.strength >= LEVEL_THRESHOLD[c.level]]
    # Einzelne Sechzehntel direkt neben einer stärkeren Note sind fast immer Artefakte
    res: list[Candidate] = []
    for i, c in enumerate(out):
        if c.level == 3:
            prev = out[i - 1] if i > 0 else None
            nxt = out[i + 1] if i + 1 < len(out) else None
            close_prev = prev is not None and c.tick - prev.tick <= RESOLUTION // 4
            close_next = nxt is not None and nxt.tick - c.tick <= RESOLUTION // 4
            in_run = close_prev and close_next
            if not in_run and (close_prev or close_next):
                neighbor = prev if close_prev else nxt
                if c.strength < 0.85 * neighbor.strength and (
                        c.pitch is None or neighbor.pitch is None or abs(c.pitch - neighbor.pitch) < 1):
                    continue
        res.append(c)
    return res


def select(cands: list[Candidate], rules: DifficultyRules) -> list[Candidate]:
    """Wählt nach Priorität so viele Noten wie die Regeln erlauben (greedy)."""
    allowed = [c for c in cands if (c.level <= rules.max_level and c.level != 4)
               or (c.level == 4 and rules.allow_triplets)]
    prev_pitch: dict[int, float | None] = {}
    last = None
    for c in allowed:
        prev_pitch[c.tick] = last
        if c.pitch is not None:
            last = c.pitch
    order = sorted(allowed, key=lambda c: c.priority(prev_pitch.get(c.tick)), reverse=True)
    times: list[float] = []
    chosen: list[Candidate] = []
    window = 2.0
    cap = int(rules.max_nps * window)
    for c in order:
        i = bisect.bisect_left(times, c.time)
        if i > 0 and c.time - times[i - 1] < rules.min_gap - 1e-6:
            continue
        if i < len(times) and times[i] - c.time < rules.min_gap - 1e-6:
            continue
        lo = bisect.bisect_left(times, c.time - window + 1e-6)
        hi = bisect.bisect_right(times, c.time + window - 1e-6)
        # Prüfe alle 2-s-Fenster, die c enthalten würden
        ok = True
        seg = times[lo:hi]
        if len(seg) + 1 > cap:
            merged = sorted(seg + [c.time])
            j = 0
            for k in range(len(merged)):
                while merged[k] - merged[j] >= window:
                    j += 1
                if k - j + 1 > cap:
                    ok = False
                    break
        if not ok:
            continue
        times.insert(i, c.time)
        chosen.append(c)
    # Dichte begrenzen: nur die wichtigsten Noten (chosen ist nach Priorität sortiert)
    if rules.density < 1.0:
        chosen = chosen[: max(1, int(round(rules.density * len(cands))))]
    return sorted(chosen, key=lambda c: c.tick)
