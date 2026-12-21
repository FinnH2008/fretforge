"""Metadaten finden: Datei-Tags, Dateiname, MusicBrainz (Titel/Interpret/Album/Jahr/Genre) und Cover Art Archive."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import httpx

from .http import USER_AGENT

MB = "https://musicbrainz.org/ws/2"
CAA = "https://coverartarchive.org"
log = logging.getLogger("fretforge")

_NOISE = re.compile(
    r"[\(\[][^\)\]]*(official|video|audio|lyrics?|lyric video|visuali[sz]er|hd|hq|4k|remaster(ed)?|live|"
    r"music video|clip|offiziell|explicit)[^\)\]]*[\)\]]", re.I)


@dataclass
class Guess:
    title: str = ""
    artist: str = ""
    album: str = ""
    year: str = ""
    genre: str = ""
    release_id: str = ""
    release_group_id: str = ""
    more_release_ids: list[str] = field(default_factory=list)  # weitere Veröffentlichungen derselben Aufnahme (Cover-Ersatz)
    more_release_group_ids: list[str] = field(default_factory=list)
    score: float = 0.0
    alternatives: list[dict] = field(default_factory=list)


def clean_title(s: str) -> str:
    s = _NOISE.sub("", s)
    s = re.sub(r"\s+(ft\.?|feat\.?)\s+.*$", "", s, flags=re.I)
    s = s.replace("_", " ")
    return re.sub(r"\s{2,}", " ", s).strip(" -–—")


def guess_from_tags_and_name(tags: dict[str, str], filename: str) -> Guess:
    g = Guess()
    g.title = tags.get("title", "").strip()
    g.artist = (tags.get("artist") or tags.get("album_artist") or "").strip()
    g.album = tags.get("album", "").strip()
    date = tags.get("date") or tags.get("year") or ""
    g.year = date[:4] if re.match(r"^\d{4}", date) else ""
    g.genre = tags.get("genre", "").strip()
    if not g.title or not g.artist:
        stem = clean_title(Path(filename).stem)
        stem = re.sub(r"^\d{1,3}[\s.\-_]+", "", stem)  # Tracknummer
        parts = re.split(r"\s+[-–—]\s+|\s*[-–—]{1,2}\s*(?=[A-ZÄÖÜ0-9])", stem, maxsplit=1)
        if len(parts) == 2:
            g.artist = g.artist or parts[0].strip()
            g.title = g.title or clean_title(parts[1])
        else:
            g.title = g.title or stem
    g.title = clean_title(g.title)
    return g


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


def _rel_rank(rel: dict):
    """Originalalbum bevorzugen: offizielle Alben, keine Compilations/Live, frühestes Jahr."""
    rg = rel.get("release-group", {})
    prim = rg.get("primary-type") or ""
    sec = rg.get("secondary-types") or []
    y = (rel.get("date") or "")[:4]
    year = int(y) if y.isdigit() else 9999
    quality = ((rel.get("status") == "Official") * 2 + (prim == "Album") + (prim == "Single") * 0.5
               - 2 * ("Compilation" in sec) - 2 * ("Live" in sec))
    return quality, -year


def _artist_of(rec: dict) -> str:
    return "".join(a.get("name", "") + a.get("joinphrase", "") for a in rec.get("artist-credit", []))


def _esc(s: str) -> str:
    return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", s)


class MusicBrainz:
    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=20, headers={"User-Agent": USER_AGENT,
                                                                  "Accept": "application/json"},
                                             follow_redirects=True)
        self._last = 0.0

    def _get(self, path: str, params: dict) -> dict:
        wait = 1.05 - (time.monotonic() - self._last)  # MusicBrainz: max. 1 Anfrage pro Sekunde
        if wait > 0:
            time.sleep(wait)
        for attempt in range(4):
            self._last = time.monotonic()
            r = self.client.get(f"{MB}/{path}", params={**params, "fmt": "json"})
            if r.status_code in (429, 502, 503) and attempt < 3:  # Drosselung: kurz warten, erneut
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()

    def search(self, guess: Guess, duration: float | None = None) -> Guess:
        def esc(s):
            return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", s)

        q = f'recording:"{esc(guess.title)}"'
        if guess.artist:
            q += f' AND artist:"{esc(guess.artist)}"'
        data = self._get("recording", {"query": q, "limit": 15})
        best: tuple[float, dict, dict | None] | None = None
        alternatives = []
        for rec in data.get("recordings", []):
            artist = "".join(a.get("name", "") + a.get("joinphrase", "") for a in rec.get("artist-credit", []))
            score = 0.45 * _sim(rec.get("title", ""), guess.title) + (0.35 * _sim(artist, guess.artist)
                                                                      if guess.artist else 0.2)
            score += 0.1 * rec.get("score", 0) / 100
            if duration and rec.get("length"):
                score += 0.1 * max(0.0, 1 - abs(rec["length"] / 1000 - duration) / 15)
            # Originalalbum bevorzugen: offizielle Alben, keine Compilations/Live
            releases = rec.get("releases", [])

            rel = max(releases, key=_rel_rank) if releases else None
            alternatives.append({"title": rec.get("title", ""), "artist": artist,
                                 "album": rel.get("title", "") if rel else "", "score": round(score, 3)})
            if best is None or score > best[0]:
                best = (score, rec, rel)
        out = Guess(**{**guess.__dict__})
        out.alternatives = sorted(alternatives, key=lambda a: -a["score"])[:5]
        if best is None or best[0] < 0.55:
            return out
        score, rec, rel = best
        out.score = score
        out.title = rec.get("title", out.title)
        out.artist = "".join(a.get("name", "") + a.get("joinphrase", "") for a in rec.get("artist-credit", [])) \
            or out.artist
        if rel:
            out.album = rel.get("title", out.album)
            out.year = (rel.get("date") or "")[:4] or out.year
            out.release_id = rel.get("id", "")
            out.release_group_id = rel.get("release-group", {}).get("id", "")
            others = sorted((r for r in rec.get("releases", []) if r is not rel), key=_rel_rank, reverse=True)
            out.more_release_ids = [r["id"] for r in others if r.get("id")][:8]
            out.more_release_group_ids = list(dict.fromkeys(
                g for g in (r.get("release-group", {}).get("id", "") for r in others) if g and g != out.release_group_id))[:4]
        try:
            out.genre = self.genre(rec.get("id", ""), out.release_group_id) or out.genre
        except httpx.HTTPError:
            pass
        return out

    def candidates(self, query: str = "", title: str = "", artist: str = "", limit: int = 25) -> list[dict]:
        """Treffer für die manuelle Suche: je Aufnahme die besten Veröffentlichungen (Album, Single …)."""
        if not (title or artist) and " - " in query:
            artist, title = (x.strip() for x in query.split(" - ", 1))
        if title or artist:
            q = " AND ".join(f'{k}:"{_esc(v)}"' for k, v in (("recording", title), ("artist", artist)) if v)
        else:
            q = query.strip()
        if not q:
            return []
        data = self._get("recording", {"query": q, "limit": limit})
        out, seen = [], set()
        for rec in data.get("recordings", []):
            releases = sorted(rec.get("releases", []), key=_rel_rank, reverse=True)
            for rel in releases[:3] or [None]:
                rg = (rel or {}).get("release-group", {})
                key = (rec.get("title", "").lower(), _artist_of(rec).lower(), (rel or {}).get("title", "").lower(),
                       ((rel or {}).get("date") or "")[:4])
                if key in seen:
                    continue
                seen.add(key)
                kind = rg.get("primary-type") or ""
                sec = rg.get("secondary-types") or []
                out.append({
                    "recording_id": rec.get("id", ""), "title": rec.get("title", ""), "artist": _artist_of(rec),
                    "album": (rel or {}).get("title", ""), "year": ((rel or {}).get("date") or "")[:4],
                    "release_id": (rel or {}).get("id", ""), "release_group_id": rg.get("id", ""),
                    "type": " · ".join(x for x in [kind, *sec] if x),
                    "country": (rel or {}).get("country", "") or "",
                    "length": round(rec["length"] / 1000) if rec.get("length") else None,
                    "score": rec.get("score", 0),
                })
        return out[:40]

    def genre(self, recording_id: str, release_group_id: str) -> str:
        tags: dict[str, int] = {}
        for path in (f"recording/{recording_id}", f"release-group/{release_group_id}"):
            if not path.split("/")[1]:
                continue
            d = self._get(path, {"inc": "genres+artist-credits"})
            for g in d.get("genres", []):
                tags[g["name"]] = tags.get(g["name"], 0) + g.get("count", 1)
            if not tags:
                for ac in d.get("artist-credit", [])[:1]:
                    aid = ac.get("artist", {}).get("id")
                    if aid:
                        a = self._get(f"artist/{aid}", {"inc": "genres"})
                        for g in a.get("genres", []):
                            tags[g["name"]] = tags.get(g["name"], 0) + g.get("count", 1)
            if tags:
                break
        if not tags:
            return ""
        return max(tags.items(), key=lambda kv: kv[1])[0].title()

    def cover(self, release_id: str, release_group_id: str = "", more_releases: list[str] | None = None,
              more_groups: list[str] | None = None) -> bytes | None:
        """Frontcover aus dem Cover Art Archive. Probiert erst die gewählte Veröffentlichung, dann weitere
        derselben Aufnahme und die Release-Gruppen, denn nicht jede Ausgabe hat ein Bild."""
        urls: list[str] = []
        for kind, ids in (("release", [release_id, *(more_releases or [])]),
                          ("release-group", [release_group_id, *(more_groups or [])])):
            for i in dict.fromkeys(x for x in ids if x):
                urls += [f"{CAA}/{kind}/{i}/front-500", f"{CAA}/{kind}/{i}/front"]
        tried = 0
        for url in urls[:16]:
            tried += 1
            try:
                # CAA leitet auf archive.org weiter; dort ist "Accept: json" (Standard dieses Clients) falsch
                r = self.client.get(url, headers={"Accept": "image/jpeg,image/png,image/*;q=0.9,*/*;q=0.5"})
            except httpx.HTTPError as exc:
                log.warning("Cover: Abruf fehlgeschlagen (%s)", exc.__class__.__name__)
                continue
            if r.status_code == 200 and r.content:
                return r.content
        log.info("Cover: kein Bild gefunden (%d Adressen probiert)", tried)
        return None
