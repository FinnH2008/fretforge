"""Bundzuordnung: Tonhöhenverlauf -> Bünde (6-Fret GHL und 5-Fret).

Grundsätze (wie beim Charten von Hand):
- Gleicher Ton innerhalb einer Phrase = gleicher Bund (Riffs bleiben wiedererkennbar).
- Ton geht hoch -> Bund geht nach rechts, Ton geht runter -> nach links.
- Lage/Register bestimmt die Grundposition (tiefe Riffs links bzw. weiße Reihe, hohe Leads rechts bzw. schwarze).
- Akkorde nur als gut greifbare Formen; schnelle Wechsel nur zwischen nahen Bünden.
"""

from __future__ import annotations

import numpy as np

from .events import Candidate
from .model import OPEN, RESOLUTION
from .rules import DifficultyRules

GHL_COLS = 3
GHL_LADDER = (("W", 0), ("B", 0), ("W", 1), ("B", 1), ("W", 2), ("B", 2))


def split_phrases(cands: list[Candidate], bar_ticks: int, pitches: list[float],
                  max_bars: int = 4) -> list[list[int]]:
    """Indizes der Noten je Phrase.

    Neue Phrase bei: Pause >= 1 Beat, Quellenwechsel, Lagenwechsel (Takt-Median springt >= 7 Halbtöne)
    oder an der nächsten Taktgrenze, sobald die Phrase max_bars Takte lang ist.
    """
    bar_median: dict[int, float] = {}
    by_bar: dict[int, list[float]] = {}
    for c, p in zip(cands, pitches):
        by_bar.setdefault(c.tick // bar_ticks, []).append(p)
    for bar, ps in by_bar.items():
        bar_median[bar] = float(np.median(ps))

    phrases: list[list[int]] = []
    cur: list[int] = []
    start_bar = 0
    for i, c in enumerate(cands):
        bar = c.tick // bar_ticks
        if cur:
            prev = cands[cur[-1]]
            prev_bar = prev.tick // bar_ticks
            new_bar = bar != prev_bar
            split = (c.tick - prev.tick >= RESOLUTION or c.source != prev.source
                     or (new_bar and bar - start_bar >= max_bars)
                     or (new_bar and abs(bar_median[bar] - bar_median[prev_bar]) >= 7))
            if split:
                phrases.append(cur)
                cur = []
        if not cur:
            start_bar = bar
        cur.append(i)
    if cur:
        phrases.append(cur)
    return phrases


def _fill_pitches(cands: list[Candidate]) -> list[float]:
    known = [c.pitch for c in cands if c.pitch is not None]
    fallback = float(np.median(known)) if known else 50.0
    out, last = [], None
    for c in cands:
        p = c.pitch if c.pitch is not None else (last if last is not None else fallback)
        out.append(float(round(p)))
        last = p
    return out


class _Register:
    """Wo liegt eine Tonhöhe im Verhältnis zum ganzen Song (0 = tiefste, 1 = höchste)?"""

    def __init__(self, pitches: list[float]):
        self.sorted = np.sort(np.array(pitches)) if pitches else np.array([50.0])

    def __call__(self, p: float) -> float:
        return float(np.searchsorted(self.sorted, p, side="right") / len(self.sorted))


def _ranks(values: list[float], slots: int) -> dict[float, int]:
    distinct = sorted(set(values))
    k = len(distinct)
    if k == 1:
        return {distinct[0]: 0}
    if k <= slots:
        # gleichmäßig verteilen, große Intervalle dürfen Lücken lassen
        lo, hi = distinct[0], distinct[-1]
        if hi - lo >= 2 * (k - 1) and k < slots:
            return {p: int(round((p - lo) / (hi - lo) * (slots - 1))) for p in distinct}
        return {p: i for i, p in enumerate(distinct)}
    lo, hi = distinct[0], distinct[-1]
    return {p: int(round((p - lo) / (hi - lo) * (slots - 1))) for p in distinct}


def _spread(distinct: list[float], slots: int) -> dict[float, int]:
    """Verteilt sortierte Tonhöhen proportional auf Slots; unterschiedliche Töne bekommen (wenn möglich)
    unterschiedliche, streng steigende Slots."""
    lo, hi = distinct[0], distinct[-1]
    k = len(distinct)
    if hi == lo:
        return {lo: 0}
    raw = [int(round((p - lo) / (hi - lo) * (slots - 1))) for p in distinct]
    if k <= slots:
        for i in range(1, k):
            raw[i] = max(raw[i], raw[i - 1] + 1)
        overflow = raw[-1] - (slots - 1)
        if overflow > 0:
            for i in range(k - 1, -1, -1):
                raw[i] = min(raw[i], slots - 1 - (k - 1 - i))
    return dict(zip(distinct, raw))


# ---------------------------------------------------------------- GHL

def ghl_expert(cands: list[Candidate], bar_ticks: int) -> list[tuple[str, ...]]:
    pitches = _fill_pitches(cands)
    reg = _Register(pitches)
    lanes: list[tuple[str, ...]] = [("W1",)] * len(cands)
    for phrase in split_phrases(cands, bar_ticks, pitches):
        ps = [pitches[i] for i in phrase]
        median_reg = reg(float(np.median(ps)))
        distinct = sorted(set(ps))
        home = "B" if median_reg > 0.72 else "W"
        if len(distinct) > 3:
            # Viele Töne: Leiter W1 < B1 < W2 < B2 < W3 < B3 – höher geht immer nach rechts/oben
            ladder = _spread(distinct, len(GHL_LADDER))
            pos = {p: GHL_LADDER[ladder[p]] for p in distinct}
        else:
            ranks = _ranks(ps, GHL_COLS)
            used = max(ranks.values()) + 1
            # schmale Phrasen je nach Register links, mittig oder rechts platzieren
            shift = int(round(median_reg * (GHL_COLS - used))) if used < GHL_COLS else 0
            pos = {p: (home, r + shift) for p, r in ranks.items()}

        # tiefe, schnell wiederholte Grundtöne -> Open-Note (Chugs), wenn die Phrase auch andere Töne hat
        lowest = distinct[0]
        open_ok = len(distinct) >= 2 and reg(lowest) < 0.35
        run: list[int] = []

        def flush_run():
            if len(run) >= 3 and open_ok:
                for j in run:
                    lanes[j] = (OPEN,)

        for idx in phrase:
            row, col = pos[pitches[idx]]
            lanes[idx] = (f"{row}{col + 1}",)
            c = cands[idx]
            if c.chord >= 0.5:
                lanes[idx] = (f"W{col + 1}", f"B{col + 1}")  # Barré: gleicher Finger, beide Reihen
            if pitches[idx] == lowest and c.chord < 0.5 and (
                    not run or c.tick - cands[run[-1]].tick <= RESOLUTION // 2):
                run.append(idx)
            else:
                flush_run()
                run = [idx] if pitches[idx] == lowest and c.chord < 0.5 else []
        flush_run()
    return lanes


def vary_groove(cands: list[Candidate], lanes: list[tuple[str, ...]], neighbor) -> list[tuple[str, ...]]:
    """Groove-Passagen: lange Ketten derselben Einzelnote auflockern (jede zweite Note auf den Nachbarbund).

    Im Groove-Modus kommen Töne vom Schlagzeug; auf leichten Stufen bliebe sonst oft nur ein Bund übrig.
    """
    out = list(lanes)
    i = 0
    while i < len(out):
        j = i
        while j + 1 < len(out) and out[j + 1] == out[i] and len(out[i]) == 1 and cands[j + 1].source == "groove":
            j += 1
        if j - i + 1 >= 4 and cands[i].source == "groove":
            alt = neighbor(out[i])
            for k in range(i + 1, j + 1, 2):
                out[k] = alt
        i = j + 1
    return out


def _ghl_neighbor(lanes: tuple[str, ...]) -> tuple[str, ...]:
    lane = lanes[0]
    if lane == OPEN:
        return ("W1",)
    row, col = lane[0], int(lane[1])
    return (f"{row}{col + 1 if col < 3 else col - 1}",)


def _five_neighbor(lanes: tuple[str, ...]) -> tuple[str, ...]:
    i = FIVE.index(lanes[0])
    return (FIVE[i + 1 if i < 2 else i - 1],)


def _ghl_parse(lane: str) -> tuple[str, int]:
    return lane[0], int(lane[1]) - 1


def ghl_adapt(cands: list[Candidate], expert_lanes: dict[int, tuple[str, ...]],
              rules: DifficultyRules) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    prev_col, prev_time = None, None
    for c in cands:
        lanes = expert_lanes[c.tick]
        if lanes == (OPEN,) and not rules.allow_open:
            lanes = ("W1",)
        if lanes != (OPEN,):
            parsed = [_ghl_parse(x) for x in lanes]
            if "B" not in rules.ghl_rows:
                parsed = [("W", col) for _, col in parsed]
            parsed = sorted(set(parsed), key=lambda rc: (rc[1], rc[0] != "W"))
            limit = rules.max_chord if c.chord >= 0.5 else 1  # Akkord-Budget dieser Stufe
            if len(parsed) > limit:
                parsed = parsed[:limit]
            col = parsed[0][1]
            # schnelle Folgen: keine weiten Sprünge
            if prev_col is not None and c.time - prev_time < rules.fast_gap and abs(col - prev_col) > rules.max_jump_fast:
                new_col = prev_col + rules.max_jump_fast * (1 if col > prev_col else -1)
                parsed = [(r, cc - col + new_col) for r, cc in parsed]
                col = new_col
            lanes = tuple(sorted({f"{r}{cc + 1}" for r, cc in parsed}))
            prev_col = col
        prev_time = c.time
        out.append(lanes)
    return vary_groove(cands, out, _ghl_neighbor)


# ---------------------------------------------------------------- 5-Fret

FIVE = ("G", "R", "Y", "B", "O")


def five_expert(cands: list[Candidate], bar_ticks: int) -> list[tuple[str, ...]]:
    pitches = _fill_pitches(cands)
    reg = _Register(pitches)
    lanes: list[tuple[str, ...]] = [("G",)] * len(cands)
    for phrase in split_phrases(cands, bar_ticks, pitches):
        ps = [pitches[i] for i in phrase]
        ranks = _ranks(ps, 5)
        used = max(ranks.values()) + 1
        shift = int(round(reg(float(np.median(ps))) * (5 - used))) if used < 5 else 0
        for idx in phrase:
            lane = ranks[pitches[idx]] + shift
            if cands[idx].chord >= 0.5:
                second = lane + 2 if lane + 2 <= 4 else lane - 2
                lanes[idx] = tuple(FIVE[i] for i in sorted({lane, second}))
            else:
                lanes[idx] = (FIVE[lane],)
    return lanes


def five_adapt(cands: list[Candidate], expert_lanes: dict[int, tuple[str, ...]],
               rules: DifficultyRules) -> list[tuple[str, ...]]:
    allowed = len(rules.five_lanes)
    out: list[tuple[str, ...]] = []
    prev, prev_time = None, None
    for c in cands:
        idxs = sorted(FIVE.index(x) for x in expert_lanes[c.tick])
        if allowed < 5:
            idxs = sorted({int(round(i * (allowed - 1) / 4)) for i in idxs})
        limit = rules.max_chord if c.chord >= 0.5 else 1  # Akkord-Budget dieser Stufe
        if len(idxs) > limit:
            idxs = idxs[:limit]
        if len(idxs) == 2 and idxs[1] - idxs[0] > 2:
            idxs = [idxs[0], idxs[0] + 2]
        base = idxs[0]
        if prev is not None and c.time - prev_time < rules.fast_gap and abs(base - prev) > rules.max_jump_fast + 1:
            new = prev + (rules.max_jump_fast + 1) * (1 if base > prev else -1)
            idxs = [i - base + new for i in idxs]
            base = new
        idxs = [min(allowed - 1, max(0, i)) for i in idxs]
        out.append(tuple(FIVE[i] for i in sorted(set(idxs))))
        prev, prev_time = base, c.time
    return vary_groove(cands, out, _five_neighbor)
