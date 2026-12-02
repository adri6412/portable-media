"""Walk source folders and parse file names into ScannedFile records.

Uses guessit when available; falls back to a small regex parser so the module
(and its tests) work even without the dependency installed.
"""
from __future__ import annotations

import os
import re
from typing import Iterable

from .model import ScannedFile
from .util import VIDEO_EXTS

try:  # optional dependency
    from guessit import guessit as _guessit
except Exception:  # pragma: no cover - exercised only without guessit
    _guessit = None


_SxxExx = re.compile(r"[sS](\d{1,2})[\s._-]*[eE](\d{1,2})")
_xEx = re.compile(r"(?<!\d)(\d{1,2})x(\d{1,2})(?!\d)")
_YEAR = re.compile(r"(19|20)\d{2}")
_YEAR_BRACKET = re.compile(r"[(\[]((?:19|20)\d{2})[)\]]")


def _find_year(text: str):
    """Prefer a bracketed year (e.g. '(2017)'); else the last bare year.

    Returns (year, cut_index) where cut_index is where the title should end,
    or (None, None).
    """
    mb = _YEAR_BRACKET.search(text)
    if mb:
        return int(mb.group(1)), mb.start()
    bare = list(_YEAR.finditer(text))
    if bare:
        m = bare[-1]  # last 4-digit year — titles like "Blade Runner 2049" keep their number
        return int(m.group(0)), m.start()
    return None, None


def _clean_title(raw: str) -> str:
    raw = re.sub(r"[._]+", " ", raw)
    raw = re.sub(r"\s{2,}", " ", raw)
    # drop leftover opening/closing brackets (e.g. "The Matrix (" after year strip)
    return raw.strip(" -([{)]}")


def _fallback_parse(path: str) -> ScannedFile:
    name = os.path.splitext(os.path.basename(path))[0]
    size = _safe_size(path)

    m = _SxxExx.search(name) or _xEx.search(name)
    if m:
        season, episode = int(m.group(1)), int(m.group(2))
        head = name[: m.start()]
        year, cut = _find_year(head)
        title = _clean_title(head[:cut] if cut is not None else head)
        return ScannedFile(path=path, kind="episode", title=title or name,
                           year=year, season=season, episode=episode, size=size)

    year, cut = _find_year(name)
    title = _clean_title(name[:cut] if cut is not None else name)
    return ScannedFile(path=path, kind="movie", title=title or name, year=year, size=size)


def _guessit_parse(path: str) -> ScannedFile:
    g = _guessit(os.path.basename(path))
    size = _safe_size(path)
    title = str(g.get("title") or "").strip()
    year = g.get("year")
    year = int(year) if isinstance(year, int) else None

    if g.get("type") == "episode" or g.get("season") is not None or g.get("episode") is not None:
        season = g.get("season")
        episode = g.get("episode")
        # guessit may return a list for multi-episode files; take the first
        if isinstance(season, list):
            season = season[0] if season else None
        if isinstance(episode, list):
            episode = episode[0] if episode else None
        if season is not None and episode is not None:
            return ScannedFile(path=path, kind="episode", title=title or os.path.basename(path),
                               year=year, season=int(season), episode=int(episode), size=size)
    return ScannedFile(path=path, kind="movie", title=title or os.path.basename(path),
                       year=year, size=size)


def _safe_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def parse_file(path: str) -> ScannedFile:
    """Parse one video file path into a ScannedFile (guessit if available)."""
    if _guessit is not None:
        try:
            return _guessit_parse(path)
        except Exception:
            pass
    return _fallback_parse(path)


def iter_video_files(folders: Iterable[str]) -> Iterable[str]:
    seen: set[str] = set()
    for folder in folders:
        for root, _dirs, files in os.walk(folder):
            for fn in files:
                if os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                    full = os.path.abspath(os.path.join(root, fn))
                    if full not in seen:
                        seen.add(full)
                        yield full


def scan(folders: Iterable[str]) -> list[ScannedFile]:
    """Scan folders recursively and return parsed ScannedFile records."""
    return [parse_file(p) for p in iter_video_files(folders)]
