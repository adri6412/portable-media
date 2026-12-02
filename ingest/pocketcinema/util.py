"""Small pure helpers: slugs, stable ids, USB-relative paths."""
from __future__ import annotations

import re
import unicodedata

VIDEO_EXTS = {
    ".mp4", ".mkv", ".avi", ".mov", ".m4v", ".wmv",
    ".flv", ".webm", ".ts", ".m2ts", ".mpg", ".mpeg", ".3gp",
}


def slugify(text: str, fallback: str = "untitled") -> str:
    """ASCII, lowercase, hyphen-separated slug safe for FAT/exFAT filenames."""
    text = unicodedata.normalize("NFKD", text or "")
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = re.sub(r"-{2,}", "-", text)
    return text or fallback


def episode_id(series_tmdb_id: int, season_no: int, episode_no: int) -> int:
    """Stable, collision-free episode id across all series (see USB-LAYOUT.md)."""
    return int(series_tmdb_id) * 10000 + int(season_no) * 100 + int(episode_no)


def ep_tag(season_no: int, episode_no: int) -> str:
    """Canonical s01e03 tag used in file names."""
    return f"s{int(season_no):02d}e{int(episode_no):02d}"


def season_tag(season_no: int) -> str:
    return f"s{int(season_no):02d}"


# ----- USB-relative path builders (always '/' separated, per the contract) -----

def movie_video_rel(movie_id: int, title: str) -> str:
    return f"media/movies/{movie_id}/{slugify(title)}.mp4"


def movie_art_rel(movie_id: int, kind: str) -> str:
    # kind in {"poster", "backdrop"}
    return f"art/movies/{movie_id}/{kind}.jpg"


def episode_video_rel(series_id: int, season_no: int, episode_no: int) -> str:
    return f"media/series/{series_id}/{ep_tag(season_no, episode_no)}.mp4"


def series_art_rel(series_id: int, kind: str) -> str:
    return f"art/series/{series_id}/{kind}.jpg"


def season_art_rel(series_id: int, season_no: int) -> str:
    return f"art/series/{series_id}/{season_tag(season_no)}/poster.jpg"


def episode_still_rel(series_id: int, season_no: int, episode_no: int) -> str:
    return f"art/series/{series_id}/{ep_tag(season_no, episode_no)}.jpg"
