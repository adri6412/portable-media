"""Build and write catalog.json exactly per docs/USB-LAYOUT.md (schema_version 1).

Only the *_path / scalar fields are written; the computed fields
(poster/backdrop/still/stream_url) are added by mediad at runtime and must NOT
appear here. json.dumps with ensure_ascii=False keeps accented titles readable.
"""
from __future__ import annotations

import datetime as _dt
import json
import os

from . import GENERATOR, SCHEMA_VERSION


class CatalogBuilder:
    def __init__(self):
        self.movies: list[dict] = []
        self.series: list[dict] = []
        self._movie_ids: set[int] = set()
        self._series_ids: set[int] = set()

    def add_movie(self, *, id: int, tmdb_id: int, title: str, year: int,
                  overview: str, runtime_min: int, genres: str, rating: float,
                  poster_path: str, backdrop_path: str, file_path: str,
                  duration_s: int, width: int, height: int) -> None:
        if id in self._movie_ids:
            # idempotent: replace a previous entry with the same id
            self.movies = [m for m in self.movies if m["id"] != id]
        self._movie_ids.add(id)
        self.movies.append({
            "id": int(id), "tmdb_id": int(tmdb_id), "title": title,
            "year": int(year or 0), "overview": overview or "",
            "runtime_min": int(runtime_min or 0), "genres": genres or "",
            "rating": round(float(rating or 0.0), 1),
            "poster_path": poster_path or "", "backdrop_path": backdrop_path or "",
            "file_path": file_path, "duration_s": int(duration_s or 0),
            "width": int(width or 0), "height": int(height or 0),
        })

    def add_series(self, *, id: int, tmdb_id: int, title: str, year: int,
                   overview: str, genres: str, rating: float,
                   poster_path: str, backdrop_path: str, seasons: list[dict]) -> None:
        if id in self._series_ids:
            self.series = [s for s in self.series if s["id"] != id]
        self._series_ids.add(id)
        self.series.append({
            "id": int(id), "tmdb_id": int(tmdb_id), "title": title,
            "year": int(year or 0), "overview": overview or "",
            "genres": genres or "", "rating": round(float(rating or 0.0), 1),
            "poster_path": poster_path or "", "backdrop_path": backdrop_path or "",
            "seasons": seasons,
        })

    @staticmethod
    def season(*, season_no: int, overview: str, poster_path: str,
               episodes: list[dict]) -> dict:
        return {
            "season_no": int(season_no), "overview": overview or "",
            "poster_path": poster_path or "", "episodes": episodes,
        }

    @staticmethod
    def episode(*, id: int, season_no: int, episode_no: int, title: str,
                overview: str, runtime_min: int, still_path: str,
                file_path: str, duration_s: int) -> dict:
        return {
            "id": int(id), "season_no": int(season_no), "episode_no": int(episode_no),
            "title": title or "", "overview": overview or "",
            "runtime_min": int(runtime_min or 0), "still_path": still_path or "",
            "file_path": file_path, "duration_s": int(duration_s or 0),
        }

    def to_dict(self) -> dict:
        now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)
        return {
            "schema_version": SCHEMA_VERSION,
            "generated_at": now.isoformat().replace("+00:00", "Z"),
            "generator": GENERATOR,
            "movies": sorted(self.movies, key=lambda m: (m["title"].lower(), m["year"])),
            "series": sorted(self.series, key=lambda s: s["title"].lower()),
        }

    def write(self, dest_root: str) -> str:
        """Write <dest_root>/catalog.json atomically. Returns the path."""
        path = os.path.join(dest_root, "catalog.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return path
