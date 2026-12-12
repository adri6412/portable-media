"""Rebuild / repair catalog.json from the files already on the stick.

Walks `media/movies/<id>/*.mp4` and `media/series/<id>/sNNeMM.mp4` and adds to the
catalog every file it does not already list. Entries already in the catalog are
left untouched (the final write MERGES with the existing file). With a TMDB key
and a real TMDB folder id, titles / overviews / posters are fetched; otherwise the
title is guessed from the file name (movies) or set to "Serie <id>" (series).
"""
from __future__ import annotations

import os
import re
import threading
from typing import Optional

from . import ffmpeg as ff
from . import util
from .catalog import CatalogBuilder
from .ffmpeg import Cancelled, Tools
from .model import EpisodeMatch, MovieMatch, ScannedFile, SeriesMatch
from .pipeline import Reporter, Summary
from .tmdb import TMDB

SYNTHETIC_MIN = 1_000_000_000            # ids >= this are not real TMDB ids
_EP_RE = re.compile(r"^s(\d{1,3})e(\d{1,3})\.mp4$", re.I)


def _check(cancel: Optional[threading.Event]):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def _int_dirs(root: str) -> list[tuple[int, str]]:
    out = []
    try:
        for name in sorted(os.listdir(root)):
            p = os.path.join(root, name)
            if name.isdigit() and os.path.isdir(p):
                out.append((int(name), p))
    except OSError:
        pass
    return out


def _known_files(existing: Optional[dict]) -> tuple[set[str], dict[int, dict]]:
    files: set[str] = set()
    series: dict[int, dict] = {}
    if not existing:
        return files, series
    for m in existing.get("movies", []):
        files.add(m.get("file_path", ""))
    for s in existing.get("series", []):
        series[s["id"]] = s
        for sn in s.get("seasons", []):
            for e in sn.get("episodes", []):
                files.add(e.get("file_path", ""))
    return files, series


def rebuild(dest_root: str, tools: Tools, tmdb: Optional[TMDB] = None,
            reporter: Optional[Reporter] = None,
            cancel: Optional[threading.Event] = None) -> Summary:
    rep = reporter or Reporter()
    s = Summary()
    builder = CatalogBuilder()
    cat_path = os.path.join(dest_root, "catalog.json")
    existing = CatalogBuilder._load_existing(cat_path) if os.path.isfile(cat_path) else None
    known, known_series = _known_files(existing)
    use_tmdb = bool(tmdb and tmdb.enabled)

    def art(url: str, rel: str) -> str:
        """Return rel if the image is (or becomes) present on the stick, else ''."""
        absp = os.path.join(dest_root, rel.replace("/", os.sep))
        if os.path.isfile(absp):
            return rel
        if use_tmdb and url:
            try:
                os.makedirs(os.path.dirname(absp), exist_ok=True)
                if tmdb.download(url, absp):
                    return rel
            except Exception as e:
                rep.on_log(f"  ! immagine non scaricata: {e}")
        return ""

    def existing_art(rel: str) -> str:
        return rel if os.path.isfile(os.path.join(dest_root, rel.replace("/", os.sep))) else ""

    movies_root = os.path.join(dest_root, "media", "movies")
    series_root = os.path.join(dest_root, "media", "series")
    movie_dirs = _int_dirs(movies_root)
    series_dirs = _int_dirs(series_root)
    total = len(movie_dirs) + len(series_dirs)
    done = 0
    rep.on_log(f"Ricostruzione catalogo: {len(movie_dirs)} cartelle film, "
               f"{len(series_dirs)} cartelle serie.")

    try:
        # ----- movies -----
        for mid, d in movie_dirs:
            _check(cancel)
            done += 1
            rep.on_overall(done, total)
            mp4s = sorted(f for f in os.listdir(d) if f.lower().endswith(".mp4"))
            if not mp4s:
                continue
            fname = mp4s[0]
            rel = f"media/movies/{mid}/{fname}"
            if rel in known:
                s.skipped += 1
                continue
            p = ff.probe(tools, os.path.join(d, fname))
            if not p.ok:
                s.errors.append(f"film {mid}: {p.error or 'ffprobe non riuscito'}")
                continue
            real = mid < SYNTHETIC_MIN
            m = MovieMatch(title=os.path.splitext(fname)[0].replace("-", " ").title(),
                           tmdb_id=mid if real else 0)
            if real and use_tmdb:
                try:
                    tmdb.apply_movie(m, mid)
                except Exception as e:
                    rep.on_log(f"  ! TMDB film {mid}: {e}")
            rep.on_log(f"Film: {m.title}")
            builder.add_movie(
                id=mid, tmdb_id=m.tmdb_id, title=m.title, year=m.year or 0,
                overview=m.overview, runtime_min=m.runtime_min or (p.duration_s // 60),
                genres=m.genres, rating=m.rating,
                poster_path=art(m.poster_url, util.movie_art_rel(mid, "poster")),
                backdrop_path=art(m.backdrop_url, util.movie_art_rel(mid, "backdrop")),
                file_path=rel, duration_s=p.duration_s, width=p.width, height=p.height)
            s.movies_added += 1

        # ----- series -----
        for sid, d in series_dirs:
            _check(cancel)
            done += 1
            rep.on_overall(done, total)
            found: list[tuple[int, int, str]] = []
            for fname in sorted(os.listdir(d)):
                mt = _EP_RE.match(fname)
                if mt:
                    rel = f"media/series/{sid}/{fname}"
                    if rel in known:
                        s.skipped += 1
                    else:
                        found.append((int(mt.group(1)), int(mt.group(2)), rel))
            if not found:
                continue

            old = known_series.get(sid)
            real = sid < SYNTHETIC_MIN
            sm = SeriesMatch(title=(old or {}).get("title") or f"Serie {sid}",
                             tmdb_id=sid if real else 0)
            for sn, en, rel in found:
                sm.episodes.append(EpisodeMatch(
                    season=sn, episode=en,
                    src=ScannedFile(path=os.path.join(dest_root, rel.replace("/", os.sep)),
                                    kind="episode", title=sm.title, season=sn, episode=en)))
            if real and use_tmdb and not old:
                try:
                    tmdb.apply_series(sm, sid)
                except Exception as e:
                    rep.on_log(f"  ! TMDB serie {sid}: {e}")
            rep.on_log(f"Serie: {sm.title} (+{len(found)} episodi)")

            seasons_map: dict[int, list[dict]] = {}
            for em in sm.episodes:
                _check(cancel)
                p = ff.probe(tools, em.src.path)
                if not p.ok:
                    s.errors.append(f"{sm.title} {util.ep_tag(em.season, em.episode)}: "
                                    f"{p.error or 'ffprobe non riuscito'}")
                    continue
                rel = util.episode_video_rel(sid, em.season, em.episode)
                seasons_map.setdefault(em.season, []).append(builder.episode(
                    id=util.episode_id(sid, em.season, em.episode),
                    season_no=em.season, episode_no=em.episode,
                    title=em.title, overview=em.overview,
                    runtime_min=em.runtime_min or (p.duration_s // 60),
                    still_path=art(em.still_url, util.episode_still_rel(sid, em.season, em.episode)),
                    file_path=rel, duration_s=p.duration_s))
                s.episodes_added += 1
            seasons = [builder.season(
                season_no=sn, overview=sm.season_meta.get(sn, {}).get("overview", ""),
                poster_path=art(sm.season_meta.get(sn, {}).get("poster_url", ""),
                                util.season_art_rel(sid, sn)),
                episodes=eps) for sn, eps in sorted(seasons_map.items())]
            if seasons:
                # Keep the metadata already in the catalog when the series is known.
                o = old or {}
                builder.add_series(
                    id=sid, tmdb_id=o.get("tmdb_id", sm.tmdb_id),
                    title=o.get("title") or sm.title, year=o.get("year") or sm.year or 0,
                    overview=o.get("overview") or sm.overview,
                    genres=o.get("genres") or sm.genres,
                    rating=o.get("rating") or sm.rating,
                    poster_path=o.get("poster_path") or art(sm.poster_url, util.series_art_rel(sid, "poster"))
                    or existing_art(util.series_art_rel(sid, "poster")),
                    backdrop_path=o.get("backdrop_path") or art(sm.backdrop_url, util.series_art_rel(sid, "backdrop"))
                    or existing_art(util.series_art_rel(sid, "backdrop")),
                    seasons=seasons)
    finally:
        try:
            s.catalog_path = builder.write(dest_root)   # merges with the existing catalog
            rep.on_log(f"catalog.json scritto: {s.catalog_path}")
        except Exception as e:
            rep.on_log(f"! impossibile scrivere catalog.json: {e}")
    return s
