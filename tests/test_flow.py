"""Kreuzgriffe, ruhiger Spielfluss und Gesang nur auf Wunsch."""

from dataclasses import replace

from fretforge.charting import lanes as L
from fretforge.charting.events import MODES, VOCALS, Candidate
from fretforge.charting.finish import GHL_ALLOWED_CHORDS
from fretforge.charting.model import RESOLUTION
from fretforge.charting.rules import RULES


def _cand(i, t, chord=0.0):
    return Candidate(tick=int(t * 2 * RESOLUTION), time=t, level=1, strength=0.8, pitch=60.0, chord=chord,
                     duration=0.1, source="guitar")


def test_cross_chord_is_black_and_white_in_neighbor_columns():
    for row, col in (("W", 0), ("W", 1), ("W", 2), ("B", 0), ("B", 1), ("B", 2)):
        lanes = L.ghl_shape(row, col, True, False, cross=True)
        assert len(lanes) == 2
        assert {x[0] for x in lanes} == {"B", "W"}
        assert abs(int(lanes[0][1]) - int(lanes[1][1])) == 1
        assert frozenset(lanes) in GHL_ALLOWED_CHORDS


def test_no_chords_inside_or_next_to_fast_runs():
    # Lauf aus 8 schnellen Noten, danach (0.3 s später) ein Akkord, später ein freistehender Akkord
    cands = [_cand(i, 10 + i * 0.12) for i in range(8)]
    cands.append(_cand(8, 10 + 7 * 0.12 + 0.3, chord=1.0))
    cands.append(_cand(9, 14.0, chord=1.0))
    cands.append(_cand(10, 15.5))
    out = L.smooth_flow(cands, RULES["Expert"])
    assert out[8].chord == 0.0  # direkt nach dem Lauf
    assert out[9].chord == 1.0  # mit Luft bleibt der Akkord


def test_vocals_is_explicit_mode():
    assert VOCALS in MODES
    assert "vocals" == VOCALS


def test_quality_metric_penalizes_chords_in_fast_runs():
    from fretforge.charting.grid import ChartGrid  # noqa: F401
    from fretforge.charting.model import Note
    from fretforge.charting.quality import quality_score

    base = {"chord_in_fast_pct": 0.0, "density_cliffs_per_min": 0.0, "run_single_chord_per_min": 0.0,
            "fast_jump_pct": 0.0, "longest_same_run": 4.0, "riff_fidelity_pct": 100.0}
    assert quality_score(base) == 100
    assert quality_score({**base, "chord_in_fast_pct": 80.0}) < quality_score(base) - 10
    assert Note  # Modul importierbar
