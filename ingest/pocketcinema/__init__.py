"""PocketCinema ingestion tool — prepares a USB stick for the Orange Pi media server.

Core modules (GUI-independent, importable without PySide6):
    util      — slugging, stable ids, path helpers
    model     — dataclasses for scanned / resolved items
    scanner   — walk folders, parse filenames (guessit)
    tmdb      — TMDB metadata + artwork client
    ffmpeg    — ffprobe analysis + ffmpeg normalize/remux
    catalog   — build and write catalog.json per docs/USB-LAYOUT.md
    pipeline  — orchestrate scan -> match -> normalize -> write
    config    — persisted user settings (TMDB key, profile, last folders)
"""

__version__ = "1.0.0"
GENERATOR = f"pocketcinema-ingest {__version__}"
SCHEMA_VERSION = 1
