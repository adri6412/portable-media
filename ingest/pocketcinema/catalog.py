"""Build and write catalog.json exactly per docs/USB-LAYOUT.md (schema_version 1).

Only the *_path / scalar fields are written; the computed fields
(poster/backdrop/still/stream_url) are added by mediad at runtime and must NOT
appear here. json.dumps with ensure_ascii=False keeps accented titles readable.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import shutil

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

    # ----- merge with what is already on the stick -----

    @staticmethod
    def _load_existing(path: str) -> dict | None:
        """Return the catalog already on the stick, or None if absent/unusable."""
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or int(data.get("schema_version", 1)) > SCHEMA_VERSION:
            return None
        return data

    @staticmethod
    def _merge_series(old: dict, new: dict) -> dict:
        """New run wins on metadata; seasons/episodes are unioned (episode id is the key)."""
        seasons: dict[int, dict] = {}
        for sn in old.get("seasons", []):
            seasons[sn["season_no"]] = {**sn, "episodes": {e["id"]: e for e in sn.get("episodes", [])}}
        for sn in new.get("seasons", []):
            cur = seasons.setdefault(sn["season_no"], {**sn, "episodes": {}})
            cur.update({k: v for k, v in sn.items() if k != "episodes"})
            for e in sn.get("episodes", []):
                cur["episodes"][e["id"]] = e
        merged = dict(new)
        merged["seasons"] = [
            {**seasons[n], "episodes": sorted(seasons[n]["episodes"].values(),
                                              key=lambda e: e["episode_no"])}
            for n in sorted(seasons)
        ]
        return merged

    def merge_existing(self, existing: dict) -> None:
        """Fold the catalog already on the stick into this builder (this run's entries win)."""
        mine_m = {m["id"]: m for m in self.movies}
        merged_m = {m["id"]: m for m in existing.get("movies", []) if "id" in m}
        merged_m.update(mine_m)
        self.movies = list(merged_m.values())

        mine_s = {s["id"]: s for s in self.series}
        merged_s = {s["id"]: s for s in existing.get("series", []) if "id" in s}
        for sid, new in mine_s.items():
            merged_s[sid] = self._merge_series(merged_s[sid], new) if sid in merged_s else new
        self.series = list(merged_s.values())

    def write(self, dest_root: str, merge: bool = True) -> str:
        """Write <dest_root>/catalog.json atomically. Returns the path.

        By default the catalog already on the stick is MERGED, not replaced, so
        ingesting a few files never wipes the rest of the library. The previous
        file is kept as catalog.json.bak.
        """
        path = os.path.join(dest_root, "catalog.json")
        if os.path.isfile(path):
            existing = self._load_existing(path) if merge else None
            try:
                shutil.copy2(path, path + ".bak")
            except OSError:
                pass
            if existing:
                self.merge_existing(existing)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return path
