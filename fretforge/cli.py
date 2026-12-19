"""Kommandozeile: `fretforge song.mp3` erzeugt `Interpret - Titel.sng`. `fretforge serve` startet die Weboberfläche."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .charting.events import MODES
from .charting.model import Instrument


def _progress(msg: str, frac: float) -> None:
    sys.stderr.write(f"\r[{int(frac * 100):3d}%] {msg:<50}")
    sys.stderr.flush()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "serve":
        from .web.server import main as serve

        sys.argv = [sys.argv[0]] + argv[1:]
        serve()
        return 0

    ap = argparse.ArgumentParser(prog="fretforge", description="Erzeugt Clone-Hero-Charts (.sng) aus Audiodateien. "
                                                               "'fretforge serve' startet die Weboberfläche.")
    ap.add_argument("inputs", nargs="+", help="Audio- oder Videodateien")
    ap.add_argument("-o", "--out", default=".", help="Zielordner")
    ap.add_argument("--mode", choices=MODES, default="auto",
                    help="auto: Gitarre wo vorhanden, sonst Lead/Groove; guitar: Gitarre bevorzugen; "
                         "groove: im Takt zu Schlagzeug und Bass")
    ap.add_argument("--only", choices=("ghl", "five"), help="nur 6-Bund (ghl) oder nur 5-Bund (five)")
    ap.add_argument("--no-demucs", action="store_true", help="ohne Stem-Trennung (schneller, ungenauer)")
    ap.add_argument("--offline", action="store_true", help="keine Online-Suche nach Metadaten/Cover/Lyrics")
    ap.add_argument("--title")
    ap.add_argument("--artist")
    ap.add_argument("--chart", action="store_true", help="notes.chart zusätzlich als Datei speichern")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    from .audio import io as aio
    from .meta.identify import MusicBrainz, guess_from_tags_and_name
    from .meta.lyrics import fetch_lyrics
    from .pipeline import BuildOptions, SongMeta, analyze_file, build_package

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    instruments = (Instrument(args.only),) if args.only else (Instrument.GHL, Instrument.FIVE)
    status = 0
    for inp in args.inputs:
        path = Path(inp)
        print(f"\n♪ {path.name}", file=sys.stderr)
        try:
            analysis = analyze_file(path, use_demucs=not args.no_demucs, progress=_progress)
            guess = guess_from_tags_and_name(analysis.media.tags if analysis.media else {}, path.name)
            if args.title:
                guess.title = args.title
            if args.artist:
                guess.artist = args.artist
            meta = SongMeta(title=guess.title, artist=guess.artist, album=guess.album, year=guess.year,
                            genre=guess.genre)
            if not args.offline:
                try:
                    mb = MusicBrainz()
                    found = mb.search(guess, analysis.duration)
                    meta = SongMeta(title=found.title, artist=found.artist, album=found.album, year=found.year,
                                    genre=found.genre)
                    raw = mb.cover(found.release_id, found.release_group_id)
                    if raw:
                        tmp = out_dir / ".cover.jpg"
                        if aio.normalize_image(raw, tmp):
                            meta.cover_jpg = tmp.read_bytes()
                            tmp.unlink()
                except Exception as exc:
                    print(f"\n  (Metadatensuche fehlgeschlagen: {exc})", file=sys.stderr)
                meta.lyrics = fetch_lyrics(meta.artist, meta.title, meta.album, analysis.duration)
            res = build_package(analysis, meta, BuildOptions(mode=args.mode, instruments=instruments),
                                progress=_progress)
            name = f"{meta.artist} - {meta.title}" if meta.artist else (meta.title or path.stem)
            name = "".join(ch for ch in name if ch not in '<>:"/\\|?*').strip() or path.stem
            target = out_dir / f"{name}.sng"
            target.write_bytes(res.sng)
            if args.chart:
                (out_dir / f"{name}.chart").write_text(res.chart_text, encoding="utf-8")
            r = res.report
            print(f"\n  ✔ {target}  ({analysis.beats.bpm:.1f} BPM, Noten Expert: "
                  f"{', '.join(f'{k}={v}' for k, v in r.note_counts.items() if k.endswith('Expert'))})",
                  file=sys.stderr)
        except Exception as exc:
            print(f"\n  ✘ Fehler: {exc}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
