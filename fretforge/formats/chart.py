"""Schreibt `.chart`-Dateien (Moonscraper/Clone-Hero-Textformat)."""

from __future__ import annotations

from ..charting.model import OPEN, Instrument, Song, Track

FIVE_LANE_CODES = {"G": 0, "R": 1, "Y": 2, "B": 3, "O": 4, OPEN: 7}
GHL_LANE_CODES = {"W1": 0, "W2": 1, "W3": 2, "B1": 3, "B2": 4, "B3": 8, OPEN: 7}
FORCED_CODE = 5
TAP_CODE = 6

TRACK_SUFFIX = {Instrument.FIVE: "Single", Instrument.GHL: "GHLGuitar"}


def _q(value: str) -> str:
    return value.replace('"', "'").replace("\r", " ").replace("\n", " ").strip()


def _track_lines(track: Track, codes: dict[str, int]) -> list[str]:
    rows: list[tuple[int, int, str]] = []
    for note in track.notes:
        for lane in note.lanes:
            code = codes[lane]
            rows.append((note.tick, code, f"N {code} {max(0, int(note.sustain))}"))
        if note.forced:
            rows.append((note.tick, FORCED_CODE, f"N {FORCED_CODE} 0"))
        if note.tap:
            rows.append((note.tick, TAP_CODE, f"N {TAP_CODE} 0"))
    for sp in track.star_power:
        rows.append((sp.tick, 100, f"S 2 {max(1, sp.length)}"))
    for start, end in track.solos:
        rows.append((start, 200, 'E solo'))
        rows.append((end, 201, 'E soloend'))
    rows.sort(key=lambda r: (r[0], r[1]))
    return [f"  {t} = {txt}" for t, _, txt in rows]


def write_chart(song: Song, *, name: str = "", artist: str = "", album: str = "", year: str = "",
                genre: str = "", charter: str = "FretForge", preview_start_sec: float = 0.0,
                music_stream: str = "song.opus", guitar_stream: str | None = None) -> str:
    out: list[str] = ["[Song]", "{"]
    out += [
        f'  Name = "{_q(name)}"',
        f'  Artist = "{_q(artist)}"',
        f'  Charter = "{_q(charter)}"',
        f'  Album = "{_q(album)}"',
        f'  Year = ", {_q(year)}"',
        "  Offset = 0",
        f"  Resolution = {song.tempo.resolution}",
        '  Player2 = "bass"',
        "  Difficulty = 0",
        f"  PreviewStart = {preview_start_sec:.2f}",
        "  PreviewEnd = 0",
        f'  Genre = "{_q(genre)}"',
        '  MediaType = "cd"',
        f'  MusicStream = "{music_stream}"',
    ]
    if guitar_stream:
        out.append(f'  GuitarStream = "{guitar_stream}"')
    out.append("}")

    out += ["[SyncTrack]", "{"]
    sync: list[tuple[int, int, str]] = []
    for ts in song.tempo.time_signatures:
        exp = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4, 32: 5}[ts.denominator]
        sync.append((ts.tick, 0, f"TS {ts.numerator}" + (f" {exp}" if exp != 2 else "")))
    for m in song.tempo.markers:
        sync.append((m.tick, 1, f"B {int(round(m.bpm * 1000))}"))
    sync.sort(key=lambda r: (r[0], r[1]))
    out += [f"  {t} = {txt}" for t, _, txt in sync]
    out.append("}")

    out += ["[Events]", "{"]
    events: list[tuple[int, int, str]] = []
    for tick, sname in song.sections:
        events.append((tick, 0, f'E "section {_q(sname)}"'))
    for phrase in song.lyrics:
        events.append((phrase.start, 1, 'E "phrase_start"'))
        for w in phrase.words:
            text = _q(w.text)
            if text:
                events.append((w.tick, 2, f'E "lyric {text}"'))
        events.append((phrase.end, 3, 'E "phrase_end"'))
    if song.end_tick:
        events.append((song.end_tick, 9, 'E "end"'))
    events.sort(key=lambda r: (r[0], r[1]))
    out += [f"  {t} = {txt}" for t, _, txt in events]
    out.append("}")

    for instrument, codes in ((Instrument.FIVE, FIVE_LANE_CODES), (Instrument.GHL, GHL_LANE_CODES)):
        for diff in ("Expert", "Hard", "Medium", "Easy"):
            track = song.tracks.get((instrument, diff))
            if not track or not track.notes:
                continue
            out += [f"[{diff}{TRACK_SUFFIX[instrument]}]", "{"]
            out += _track_lines(track, codes)
            out.append("}")
    return "\r\n".join(out) + "\r\n"
