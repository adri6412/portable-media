"""Dataclasses shared across the pipeline.

Flow of a title through the tool:
    ScannedFile  (raw file + guessed title/season/episode)
      -> grouped into MovieMatch / SeriesMatch (+ chosen TMDB id, metadata)
      -> pipeline normalizes video + downloads art
      -> catalog.build() emits the JSON structures from these.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ScannedFile:
    path: str                 # absolute path on the PC
    kind: str                 # "movie" | "episode"
    title: str                # guessed show/movie title
    year: Optional[int] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    size: int = 0


@dataclass
class EpisodeMatch:
    season: int
    episode: int
    src: ScannedFile
    # filled from TMDB (optional)
    title: str = ""
    overview: str = ""
    runtime_min: int = 0
    still_url: str = ""
    # filled after normalize
    duration_s: int = 0


@dataclass
class SeriesMatch:
    title: str                      # final (TMDB) title
    year: Optional[int] = None
    tmdb_id: int = 0                # 0 = unresolved; id falls back to a synthetic value
    overview: str = ""
    genres: str = ""
    rating: float = 0.0
    poster_url: str = ""
    backdrop_url: str = ""
    # season_no -> {"overview":..., "poster_url":...}
    season_meta: dict = field(default_factory=dict)
    episodes: list[EpisodeMatch] = field(default_factory=list)


@dataclass
class MovieMatch:
    title: str
    year: Optional[int] = None
    tmdb_id: int = 0
    overview: str = ""
    genres: str = ""
    rating: float = 0.0
    runtime_min: int = 0
    poster_url: str = ""
    backdrop_url: str = ""
    src: Optional[ScannedFile] = None
    # filled after normalize
    duration_s: int = 0
    width: int = 0
    height: int = 0
