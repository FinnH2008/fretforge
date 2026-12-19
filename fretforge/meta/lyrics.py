"""Songtexte über LRCLIB (frei, ohne API-Schlüssel) und Umwandlung in Clone-Hero-Lyrics."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import httpx

from ..charting.grid import ChartGrid
from ..charting.model import LyricPhrase, LyricWord
from .http import USER_AGENT

LRCLIB = "https://lrclib.net/api"
_LRC_LINE = re.compile(r"^\s*((?:\[\d+:\d+(?:[.:]\d+)?\])+)(.*)$")
_LRC_TIME = re.compile(r"\[(\d+):(\d+)(?:[.:](\d+))?\]")


@dataclass
class LyricsResult:
    lines: list[tuple[float, str]] = field(default_factory=list)  # (Sekunden, Text), nur synchronisiert
    plain: str = ""
    source: str = ""

    @property
    def synced(self) -> bool:
        return bool(self.lines)


def parse_lrc(text: str) -> list[tuple[float, str]]:
    out: list[tuple[float, str]] = []
    for raw in text.splitlines():
        m = _LRC_LINE.match(raw)
        if not m:
            continue
        content = m.group(2).strip()
        for mm, ss, frac in _LRC_TIME.findall(m.group(1)):
            t = int(mm) * 60 + int(ss) + (int(frac) / (10 ** len(frac)) if frac else 0.0)
            out.append((t, content))
    out.sort(key=lambda x: x[0])
    return out


def fetch_lyrics(artist: str, title: str, album: str = "", duration: float | None = None,
                 client: httpx.Client | None = None) -> LyricsResult | None:
    if not artist or not title:
        return None
    own = client is None
    client = client or httpx.Client(timeout=15, headers={"User-Agent": USER_AGENT})
    try:
        params = {"artist_name": artist, "track_name": title}
        if album:
            params["album_name"] = album
        if duration:
            params["duration"] = str(int(round(duration)))
        data = None
        r = client.get(f"{LRCLIB}/get", params=params)
        if r.status_code == 200:
            data = r.json()
        else:
            r = client.get(f"{LRCLIB}/search", params={"artist_name": artist, "track_name": title})
            if r.status_code == 200 and r.json():
                results = r.json()
                if duration:
                    results.sort(key=lambda x: abs((x.get("duration") or 0) - duration))
                synced = [x for x in results if x.get("syncedLyrics")]
                data = (synced or results)[0]
        if not data:
            return None
        return LyricsResult(lines=parse_lrc(data.get("syncedLyrics") or ""), plain=data.get("plainLyrics") or "",
                            source="LRCLIB")
    except httpx.HTTPError:
        return None
    finally:
        if own:
            client.close()


def lyrics_to_phrases(lyrics: LyricsResult, grid: ChartGrid) -> list[LyricPhrase]:
    phrases: list[LyricPhrase] = []
    lines = [(t, txt) for t, txt in lyrics.lines]
    for i, (t, text) in enumerate(lines):
        words = text.split()
        if not words:
            continue
        start = t + grid.pad
        nxt = lines[i + 1][0] + grid.pad if i + 1 < len(lines) else start + 6.0
        span = max(0.4, min(nxt - start - 0.15, 0.42 * sum(max(1, len(w) / 4) for w in words) + 0.4))
        weights = [max(1.0, len(w) / 3) for w in words]
        total = sum(weights)
        acc = 0.0
        out_words: list[LyricWord] = []
        last_tick = -1
        for w, wt in zip(words, weights):
            wt_time = start + span * acc / total
            tick = int(round(grid.sec_to_tick(wt_time) / 24) * 24)
            tick = max(tick, last_tick + 24)
            out_words.append(LyricWord(tick, w.replace('"', "'")))
            last_tick = tick
            acc += wt
        start_tick = out_words[0].tick
        end_tick = max(last_tick + 48, int(grid.sec_to_tick(start + span)))
        if i + 1 < len(lines):
            end_tick = min(end_tick, int(grid.sec_to_tick(nxt)) - 1)
        end_tick = max(end_tick, last_tick + 1)
        phrases.append(LyricPhrase(start_tick, end_tick, out_words))
    return phrases
