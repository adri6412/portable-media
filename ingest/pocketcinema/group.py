"""Group scanned files into MovieMatch / SeriesMatch candidates.

This runs before TMDB resolution, so titles are still the guessed ones and
tmdb_id is 0. The GUI lets the user confirm/correct each group, then
tmdb.resolve() fills metadata.
"""
from __future__ import annotations

from .model import ScannedFile, MovieMatch, SeriesMatch, EpisodeMatch


def _series_key(f: ScannedFile) -> str:
    return (f.title or "").strip().lower()


def group(files: list[ScannedFile]) -> tuple[list[MovieMatch], list[SeriesMatch]]:
    movies: list[MovieMatch] = []
    series_by_key: dict[str, SeriesMatch] = {}

    for f in files:
        if f.kind == "episode" and f.season is not None and f.episode is not None:
            key = _series_key(f)
            sm = series_by_key.get(key)
            if sm is None:
                sm = SeriesMatch(title=f.title, year=f.year)
                series_by_key[key] = sm
            elif f.year and not sm.year:
                sm.year = f.year
            sm.episodes.append(EpisodeMatch(season=f.season, episode=f.episode, src=f))
        else:
            movies.append(MovieMatch(title=f.title, year=f.year, src=f))

    for sm in series_by_key.values():
        sm.episodes.sort(key=lambda e: (e.season, e.episode))

    movies.sort(key=lambda m: (m.title.lower(), m.year or 0))
    series = sorted(series_by_key.values(), key=lambda s: s.title.lower())
    return movies, series
