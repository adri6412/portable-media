#!/usr/bin/env python3
"""PocketCinema ingestion tool — entry point.

Default: launch the GUI (PySide6).
Headless/scriptable: `main.py cli --movies DIR --series DIR --dest USB_ROOT [--key TMDB_KEY]`
(the CLI needs no Qt, so it also doubles as a smoke test of the core pipeline).
"""
from __future__ import annotations

import argparse
import sys

from pocketcinema import scanner, group, pipeline
from pocketcinema.config import Settings
from pocketcinema.ffmpeg import locate_tools
from pocketcinema.tmdb import TMDB


def run_cli(args) -> int:
    settings = Settings.load()
    key = args.key or settings.tmdb_api_key
    tools = locate_tools(args.ffmpeg_dir or settings.ffmpeg_dir)
    if not tools.ok:
        print("ERRORE: ffmpeg/ffprobe non trovati (usa --ffmpeg-dir).", file=sys.stderr)
        return 2

    files = scanner.scan(args.movies or []) + scanner.scan(args.series or [])
    print(f"Trovati {len(files)} file video.")
    movies, series = group.group(files)
    print(f"{len(movies)} film, {len(series)} serie.")

    tmdb = TMDB(key, args.language)
    if tmdb.enabled:
        print("Risoluzione metadati TMDB…")
        for m in movies:
            tmdb.resolve_movie(m)
        for s in series:
            tmdb.resolve_series(s)
    else:
        print("TMDB non configurato: procedo senza metadati/locandine.")

    profile = settings.profile()
    if args.mode:
        profile.mode = args.mode
    rep = pipeline.Reporter(
        on_log=lambda m: print(m),
        on_overall=lambda d, t: print(f"\r[{d}/{t}]", end="", flush=True),
        on_file=lambda f: None,
    )
    summary = pipeline.run(movies, series, dest_root=args.dest, tools=tools,
                           profile=profile, tmdb=tmdb, reporter=rep, force=args.force)
    print()
    print(f"Film:{summary.movies_added} Episodi:{summary.episodes_added} "
          f"Transcode:{summary.transcoded} Copy:{summary.copied} Skip:{summary.skipped} "
          f"Errori:{len(summary.errors)}")
    for e in summary.errors:
        print("  !", e)
    print("catalog.json:", summary.catalog_path)
    return 1 if summary.errors else 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(prog="pocketcinema-ingest")
    sub = parser.add_subparsers(dest="cmd")

    c = sub.add_parser("cli", help="esegui senza GUI")
    c.add_argument("--movies", nargs="*", default=[], help="cartelle Film")
    c.add_argument("--series", nargs="*", default=[], help="cartelle Serie TV")
    c.add_argument("--dest", required=True, help="radice chiavetta USB")
    c.add_argument("--key", default="", help="TMDB API key")
    c.add_argument("--language", default="it-IT")
    c.add_argument("--ffmpeg-dir", default="", help="cartella con ffmpeg/ffprobe")
    c.add_argument("--mode", choices=["auto", "copy"], default="",
                   help="auto = copia-o-transcodifica (default); "
                        "copy = solo remux, non converte mai (attenzione: i file "
                        "non H.264/AAC non si riprodurranno sul device)")
    c.add_argument("--force", action="store_true", help="riprocessa anche i file già presenti")

    args = parser.parse_args(argv)
    if args.cmd == "cli":
        return run_cli(args)

    # default: GUI
    try:
        from pocketcinema.ui import run_gui
    except ImportError as e:
        print("PySide6 non installato. Usa 'main.py cli ...' oppure 'pip install PySide6'.",
              file=sys.stderr)
        print("Dettaglio:", e, file=sys.stderr)
        return 2
    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
