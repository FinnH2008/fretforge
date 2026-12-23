"""Bundzuordnung: Tonhöhenverlauf -> Bünde (6-Fret GHL und 5-Fret).

Grundsätze (wie beim Charten von Hand):
- Gleicher Ton innerhalb einer Phrase = gleicher Bund (Riffs bleiben wiedererkennbar).
- Wiederholt sich ein Takt (gleicher Rhythmus, ähnliche Töne), bekommt er exakt dieselben Bünde.
- Ton geht hoch -> Bund geht nach rechts, Ton geht runter -> nach links.
- Lage/Register bestimmt die Grundposition (tiefe Riffs links bzw. weiße Reihe, hohe Leads rechts bzw. schwarze).
- Akkorde nur in Formen, die es in offiziellen Guitar-Hero-Live-Songs gibt: meist zwei benachbarte Bünde in einer
  Reihe; Barrés (schwarz+weiß in einer Spalte) nur auf Expert und sparsam auf betonten Akkorden.
- Tonhöhen aus verzerrten Gitarren sind wackelig: Oktavfehler und einzelne Ausreißer werden vorher geglättet,
  sonst springt jeder Anschlag auf einen anderen Bund.
"""

from __future__ import annotations

import bisect as _b
from dataclasses import replace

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


def clean_pitches(cands: list[Candidate], bar_ticks: int) -> list[float]:
    """Tonhöhen für die Bundwahl: Oktavfehler falten, einzelne Ausreißer glätten, Halbton-Wackeln entfernen."""
    raw = np.array(_fill_pitches(cands), dtype=float)
    n = len(raw)
    if n == 0:
        return []
    ticks = np.array([c.tick for c in cands])
    out = raw.copy()
    j0 = j1 = 0
    for i in range(n):  # auf ±6 Halbtöne um den lokalen Median (±1 Takt) falten
        while ticks[j0] < ticks[i] - bar_ticks:
            j0 += 1
        while j1 < n and ticks[j1] <= ticks[i] + bar_ticks:
            j1 += 1
        med = float(np.median(raw[j0:j1]))
        out[i] = raw[i] + 12 * round((med - raw[i]) / 12)
    for i in range(1, n - 1):  # einzelner Ausreißer zwischen zwei gleichen Tönen
        a, b = out[i - 1], out[i + 1]
        if abs(a - b) <= 1 and abs(out[i] - a) >= 2 and not cands[i].chord >= 0.5 > cands[i - 1].chord:
            out[i] = a
    # Hybrid/Groove: Rhythmus kommt vom Schlagzeug, der Ton wird nur geschätzt. Rhythmusgitarren wechseln
    # Akkorde meist auf dem Beat: pro Beat den häufigsten Ton nehmen statt bei jedem Anschlag neu zu raten.
    beats: dict[int, list[int]] = {}
    for i, c in enumerate(cands):
        if c.source in ("hybrid", "groove"):
            beats.setdefault(c.tick // RESOLUTION, []).append(i)
    for idxs in beats.values():
        if len(idxs) >= 2:
            vals, counts = np.unique(out[idxs], return_counts=True)
            first = out[idxs[0]]
            top = vals[counts == counts.max()]
            pick = first if first in top else float(np.median(top))  # Gleichstand: der Ton auf dem Beat
            out[idxs] = pick
    for i in range(1, n):  # Halbton-Wackeln bei geschätzten Tönen (Hybrid/Groove): gleicher Bund
        if cands[i].source in ("hybrid", "groove") and abs(out[i] - out[i - 1]) == 1 \
                and cands[i].tick - cands[i - 1].tick <= RESOLUTION:
            out[i] = out[i - 1]
    return [float(x) for x in out]


def riff_memory(cands: list[Candidate], pitches: list[float], base: list, bar_ticks: int,
                slots: int = 16, min_sim: float = 0.75, link: dict | None = None) -> list:
    """Wiederholte Takte bekommen dieselben Bünde wie ihr erstes Vorkommen.

    Erkannte Anschläge und Töne wackeln von Takt zu Takt etwas, deshalb wird nicht der exakte Rhythmus verglichen,
    sondern ein Raster aus 16 Schritten: welcher Ton klingt gerade? Stimmen mindestens 75 % der Schritte bis auf
    einen Halbton mit einem früheren Takt überein, ist es derselbe Riff, und jede Note bekommt den Bund,
    der im Vorbild an derselben Stelle lag.
    """
    step = bar_ticks / slots
    bars: dict[int, list[int]] = {}
    for i, c in enumerate(cands):
        bars.setdefault(c.tick // bar_ticks, []).append(i)
    out = list(base)
    refs: list[tuple[np.ndarray, list]] = []  # (Tonraster, Bundraster) der Vorbild-Takte
    owners: list[list[int]] = []  # je Vorbild-Takt: Notenindex je Rasterschritt (für `link`)
    for b, idxs in sorted(bars.items()):
        if len(idxs) < 2:
            continue
        prof = np.full(slots, np.nan)
        owner = [-1] * slots
        for i in idxs:
            s0 = min(slots - 1, int(round((cands[i].tick - b * bar_ticks) / step)))
            prof[s0:] = pitches[i]
            owner[s0:] = [i] * (slots - s0)
        best, best_sim = None, min_sim
        best_own = None
        for (rp, rl), own in zip(refs[-48:], owners[-48:]):
            both = ~np.isnan(prof) & ~np.isnan(rp)
            if both.sum() < slots // 2:
                continue
            sim = float(np.mean(np.abs(prof[both] - rp[both]) <= 1.0))
            if sim >= best_sim:
                best, best_sim, best_own = rl, sim, own
        if best is None:
            refs.append((prof, [out[o] if o >= 0 else None for o in owner]))
            owners.append(owner)
            continue
        for i in idxs:
            s0 = min(slots - 1, int(round((cands[i].tick - b * bar_ticks) / step)))
            if best[s0] is not None:
                out[i] = best[s0]
                if link is not None and best_own[s0] >= 0:
                    link[i] = best_own[s0]
    return out


def pick_barres(cands: list[Candidate], share: float) -> set[int]:
    """Welche Akkorde werden Barré? Nur die betontesten (Taktanfang, lang, kräftig), höchstens `share`."""
    chords = [i for i, c in enumerate(cands) if c.chord >= 0.5]
    if not chords or share <= 0:
        return set()

    def score(i):
        c = cands[i]
        return c.chord * c.strength + 0.35 * (c.level == 0) + 0.15 * (c.level == 1) + 0.2 * (c.duration >= 0.4)

    chosen: set[int] = set()
    last_tick = -10 ** 9
    for i in sorted(chords, key=score, reverse=True):
        if len(chosen) >= int(share * len(chords)):
            break
        if cands[i].level > 1:
            continue
        chosen.add(i)
    # nie zwei Barrés direkt hintereinander mit weniger als einem Beat Abstand
    out: set[int] = set()
    for i in sorted(chosen):
        if cands[i].tick - last_tick >= RESOLUTION:
            out.add(i)
            last_tick = cands[i].tick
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

def ghl_shape(row: str, col: int, chord: bool, barre: bool, cross: bool = False) -> tuple[str, ...]:
    """Griffform wie in offiziellen GHL-Songs: Einzelnote, Barré, Kreuzgriff (schwarz + weiß in
    benachbarten Spalten) oder zwei Nachbarn in einer Reihe."""
    if not chord:
        return (f"{row}{col + 1}",)
    if barre:
        return (f"B{col + 1}", f"W{col + 1}")
    other = col + 1 if col < GHL_COLS - 1 else col - 1
    if cross:
        opp = "B" if row == "W" else "W"
        return tuple(sorted({f"{row}{col + 1}", f"{opp}{other + 1}"}, key=lambda x: (x[1], x[0] != "W")))
    return tuple(sorted({f"{row}{col + 1}", f"{row}{other + 1}"}))


CROSS_SHARE = 0.65  # Anteil der Nicht-Barré-Akkorde, die als Kreuzgriff gespielt werden


def is_cross(cand: Candidate, bar_ticks: int, base) -> bool:
    """Deterministische Streuung nach Taktposition und Bund (nicht nach Lautstärke):
    dieselbe Stelle in einem wiederholten Takt bekommt dieselbe Griffform."""
    pos = (cand.tick % bar_ticks) // (RESOLUTION // 4)
    return (pos * 7 + (base[1] if base != OPEN else 0) * 3) % 20 < int(CROSS_SHARE * 20)


def _airy(cands: list[Candidate], i: int, gap: float = 0.2) -> bool:
    """Genug Abstand zu beiden Nachbarnoten für einen Akkord?"""
    t = cands[i].time
    return (i == 0 or t - cands[i - 1].time >= gap) and (i + 1 >= len(cands) or cands[i + 1].time - t >= gap)


def smooth_flow(cands: list[Candidate], rules: DifficultyRules) -> list[Candidate]:
    """Keine Schwierigkeitssprünge: in und um schnelle Läufe gibt es keine Akkorde,
    und Akkorde brauchen Luft zu den Nachbarnoten (Lauf -> Einzelnote -> Akkord ist unangenehm)."""
    n = len(cands)
    if n < 4:
        return cands
    thr = max(0.13, 1.15 * rules.min_gap)
    times = [c.time for c in cands]
    fast = [False] * n  # Note gehört zu einem Lauf (>= 5 Noten mit kurzen Abständen)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and times[j + 1] - times[j] <= thr:
            j += 1
        if j - i + 1 >= 5:
            for k in range(i, j + 1):
                fast[k] = True
        i = j + 1
    out = list(cands)
    zone = 0.4  # Sekunden Abstand zum Lauf, in denen keine Akkorde stehen
    run_times = [t for t, f in zip(times, fast) if f]
    for k, c in enumerate(cands):
        if c.chord < 0.5:
            continue
        near = False
        if run_times:
            p = _b.bisect_left(run_times, c.time - zone)
            near = p < len(run_times) and run_times[p] <= c.time + zone
        prev_gap = times[k] - times[k - 1] if k else 9.0
        next_gap = times[k + 1] - times[k] if k + 1 < n else 9.0
        if near or fast[k] or min(prev_gap, next_gap) < 1.2 * thr:
            out[k] = replace(c, chord=0.0)
    return out


def ghl_expert(cands: list[Candidate], bar_ticks: int, barre_share: float = 0.15) -> list[tuple[str, ...]]:
    pitches = clean_pitches(cands, bar_ticks)
    reg = _Register(pitches)
    base: list = [("W", 0)] * len(cands)  # (Reihe, Spalte) oder OPEN
    for phrase in split_phrases(cands, bar_ticks, pitches):
        ps = [pitches[i] for i in phrase]
        median_reg = reg(float(np.median(ps)))
        distinct = sorted(set(ps))
        home = "B" if median_reg > 0.72 else "W"
        if len(distinct) > 5 and distinct[-1] - distinct[0] >= 9:
            # weite Melodie (Solo, Lead): Leiter W1 < B1 < W2 < B2 < W3 < B3 – höher geht nach rechts/oben
            ladder = _spread(distinct, len(GHL_LADDER))
            pos = {p: GHL_LADDER[ladder[p]] for p in distinct}
        else:
            # sonst eine Reihe: weniger Reihenwechsel, Töne auf drei Spalten verteilt
            ranks = _ranks(ps, GHL_COLS)
            used = max(ranks.values()) + 1
            shift = int(round(median_reg * (GHL_COLS - used))) if used < GHL_COLS else 0
            pos = {p: (home, r + shift) for p, r in ranks.items()}

        # tiefe, schnell wiederholte Grundtöne -> Open-Note (Chugs), wenn die Phrase auch andere Töne hat
        lowest = distinct[0]
        open_ok = len(distinct) >= 2 and reg(lowest) < 0.35
        run: list[int] = []

        def flush_run():
            if len(run) >= 3 and open_ok:
                for j in run:
                    base[j] = OPEN

        for idx in phrase:
            base[idx] = pos[pitches[idx]]
            c = cands[idx]
            if pitches[idx] == lowest and c.chord < 0.5 and (
                    not run or c.tick - cands[run[-1]].tick <= RESOLUTION // 2):
                run.append(idx)
            else:
                flush_run()
                run = [idx] if pitches[idx] == lowest and c.chord < 0.5 else []
        flush_run()

    link: dict[int, int] = {}
    base = riff_memory(cands, pitches, base, bar_ticks, link=link)
    # Wiederholter Riff: gleiche Stelle = gleiche Entscheidung (Akkord oder nicht)
    is_chord = [c.chord >= 0.5 for c in cands]
    root: dict[int, int] = {}
    for i in sorted(link):  # Wiederholungen eines Riffs zu Gruppen zusammenfassen (Wurzel = erstes Vorkommen)
        j = link[i]
        if j < i:
            root[i] = root.get(j, j)
    groups: dict[int, list[int]] = {}
    for i, r in root.items():
        groups.setdefault(r, [r]).append(i)
    for members in groups.values():
        hosts = [k for k in members if cands[k].level <= 2 and _airy(cands, k)]
        votes = sum(is_chord[k] for k in members)
        as_chord = votes * 4 >= len(members) and bool(hosts)
        for k in members:
            is_chord[k] = as_chord and k in hosts
    barres = pick_barres(cands, barre_share)
    lanes: list[tuple[str, ...]] = []
    for i, (c, b) in enumerate(zip(cands, base)):
        if b == OPEN:
            lanes.append((OPEN,))
        else:
            lanes.append(ghl_shape(b[0], b[1], is_chord[i], i in barres, is_cross(c, bar_ticks, b)))
    # Wiederholter Riff: auch Akkordform und Barré vom Vorbild übernehmen (gleiche Stelle = gleicher Griff)
    for i in sorted(link):
        j = link[i]
        if j < i and base[i] == base[j] and is_chord[i] == is_chord[j]:
            lanes[i] = lanes[j]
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
            if len(parsed) == 2 and parsed[0][1] == parsed[1][1] and rules.barre_share <= 0:
                # Barré ist schwer zu greifen: auf leichteren Stufen zwei Nachbarn in der weißen Reihe
                col0 = parsed[0][1]
                other = col0 + 1 if col0 < GHL_COLS - 1 else col0 - 1
                parsed = [("W", col0), ("W", other)]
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
    pitches = clean_pitches(cands, bar_ticks)
    reg = _Register(pitches)
    base = [0] * len(cands)
    for phrase in split_phrases(cands, bar_ticks, pitches):
        ps = [pitches[i] for i in phrase]
        ranks = _ranks(ps, 5)
        used = max(ranks.values()) + 1
        shift = int(round(reg(float(np.median(ps))) * (5 - used))) if used < 5 else 0
        for idx in phrase:
            base[idx] = ranks[pitches[idx]] + shift
    base = riff_memory(cands, pitches, base, bar_ticks)
    lanes: list[tuple[str, ...]] = []
    for c, lane in zip(cands, base):
        if c.chord >= 0.5:
            second = lane + 2 if lane + 2 <= 4 else lane - 2
            lanes.append(tuple(FIVE[i] for i in sorted({lane, second})))
        else:
            lanes.append((FIVE[lane],))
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
