"""Orchestrate the full ingest: normalize video + download art + write catalog.json.

Designed to run on a worker thread: pass a threading.Event as `cancel` and a
Reporter for progress/log. No PySide6 import here, so it is unit-testable and
usable from a CLI.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
import zlib
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import ffmpeg as ff
from .catalog import CatalogBuilder
from .ffmpeg import Cancelled, Profile, Tools
from .model import MovieMatch, SeriesMatch
from .tmdb import TMDB
from . import util


def _synthetic_id(title: str, year: Optional[int]) -> int:
    # Stable across runs (unlike hash()); only used when TMDB id is missing.
    # Offset into a high range to avoid clashing with real TMDB ids.
    base = zlib.crc32(f"{title}|{year or 0}".encode("utf-8"))
    return 1_000_000_000 + base


@dataclass
class Reporter:
    on_log: Callable[[str], None] = lambda m: None
    on_overall: Callable[[int, int], None] = lambda done, total: None
    on_file: Callable[[float], None] = lambda frac: None
    on_ff: Callable[[str], None] = lambda line: None   # raw ffmpeg output lines


@dataclass
class Summary:
    movies_added: int = 0
    episodes_added: int = 0
    transcoded: int = 0
    copied: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    catalog_path: str = ""


# Cancelled is defined in ffmpeg (so the ffmpeg job can raise it too) and
# re-exported here: callers and workers keep using pipeline.Cancelled.
__all__ = ["run", "Reporter", "Summary", "Cancelled"]


def _check(cancel: Optional[threading.Event]):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def _copy_to_usb(src: str, dst: str, on_frac: Callable[[float], None],
                 cancel: Optional[threading.Event] = None) -> None:
    """Copy a finished file to the (slow) USB destination with progress.

    Robust against a full / disconnected stick: on any OSError the partial
    .part file is removed and a clear error is raised. Honors `cancel` mid-copy
    (removes the .part and raises Cancelled). Verifies the written size."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    total = os.path.getsize(src) or 1
    done = 0
    tmp = dst + ".part"
    last_ip = -1
    try:
        with open(src, "rb") as fi, open(tmp, "wb") as fo:
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                chunk = fi.read(1024 * 1024)
                if not chunk:
                    break
                fo.write(chunk)
                done += len(chunk)
                ip = int(done * 100 / total)
                if ip != last_ip:            # throttle progress emits
                    last_ip = ip
                    on_frac(max(0.0, min(1.0, done / total)))
            fo.flush()
            try:
                os.fsync(fo.fileno())
            except OSError:
                pass                          # fsync unsupported on some FS/USB
        written = os.path.getsize(tmp)
        src_size = os.path.getsize(src)
        if written != src_size:
            raise RuntimeError(
                f"copia incompleta: {written}/{src_size} byte (spazio sulla chiavetta?)")
        os.replace(tmp, dst)
    except BaseException:
        # Never leave a half-written .part behind (cancel, ENOSPC, yanked stick…).
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def _process_video(tools: Tools, src: str, dst_abs: str, profile: Profile,
                   reporter: Reporter, force: bool,
                   cancel: Optional[threading.Event] = None) -> tuple[ff.Probe, str]:
    """Normalize src into a local temp file, then copy it onto the USB (dst_abs).

    Writing ffmpeg's output straight to the slow USB stick is fragile (stalls,
    partial files); transcoding locally and copying the finished file is both
    faster and safer. Returns (output_probe, action).
    """
    p = ff.probe(tools, src)
    if not p.ok:
        raise RuntimeError(p.error or "ffprobe non riuscito")

    if (profile.mode or "auto").lower() == "copy":
        # Forced copy: remux every file, never re-encode (even if the codec is
        # not device-compatible — the user opted into this).
        copy = True
        reporter.on_log("  modalità copy: remux senza conversione")
        if p.vcodec not in ("h264", "") or p.acodec not in ("aac", ""):
            reporter.on_log(f"  ! attenzione: {p.vcodec or '?'}/{p.acodec or '?'} "
                            "non è H.264/AAC — potrebbe non riprodursi sul device")
    else:
        copy = ff.can_copy(p, profile)
    action = "copy" if copy else "transcode"
    if not copy:
        enc = ff.resolve_encoder(tools, profile)
        reporter.on_log("  transcodifica " + ("(GPU NVIDIA / NVENC)" if enc == "nvenc"
                                               else "(CPU / libx264)"))

    if os.path.isfile(dst_abs) and not force:
        try:
            if os.path.getsize(dst_abs) > 0:
                out = ff.probe(tools, dst_abs)
                return (out if out.ok else p), "skip"
        except OSError:
            pass

    reporter.on_file(0.0)
    tmpdir = tempfile.mkdtemp(prefix="pocketcinema-")
    try:
        tmp_out = os.path.join(tmpdir, os.path.basename(dst_abs) or "out.mp4")
        ff.normalize(tools, src, tmp_out, profile, copy,
                     on_progress=reporter.on_file, total_duration_s=p.duration_s,
                     on_line=reporter.on_ff, cancel=cancel)
        reporter.on_log("  copia su USB…")
        _copy_to_usb(tmp_out, dst_abs, reporter.on_file, cancel=cancel)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    out = ff.probe(tools, dst_abs)
    return (out if out.ok else p), action


def run(movies: list[MovieMatch], series: list[SeriesMatch], *, dest_root: str,
        tools: Tools, profile: Profile, tmdb: Optional[TMDB] = None,
        reporter: Optional[Reporter] = None,
        cancel: Optional[threading.Event] = None, force: bool = False) -> Summary:
    reporter = reporter or Reporter()
    s = Summary()
    builder = CatalogBuilder()

    total = len(movies) + sum(len(se.episodes) for se in series)
    done = 0
    reporter.on_overall(done, total)

    def bump():
        nonlocal done
        done += 1
        reporter.on_overall(done, total)

    def art(url: str, rel: str):
        # Never raise: a failed/slow artwork download must not abort the run
        # (the catalog + video are what matter; art is best-effort).
        if tmdb and url:
            try:
                abs_path = os.path.join(dest_root, rel.replace("/", os.sep))
                os.makedirs(os.path.dirname(abs_path), exist_ok=True)
                if tmdb.download(url, abs_path):
                    return rel
            except Exception as e:
                reporter.on_log(f"  ! immagine non scaricata: {e}")
        return ""

    # All processing is wrapped so that whatever has been completed is still
    # written to catalog.json in the `finally` — even on an unexpected error or
    # on Cancel. A partial-but-valid catalog is supported by CatalogBuilder.
    try:
        # ----- movies -----
        for m in movies:
            _check(cancel)
            mid = m.tmdb_id or _synthetic_id(m.title, m.year)
            vrel = util.movie_video_rel(mid, m.title)
            vabs = os.path.join(dest_root, vrel.replace("/", os.sep))
            reporter.on_log(f"Film: {m.title} ({m.year or '—'})")
            try:
                if m.src is None:
                    raise RuntimeError("nessun file sorgente")
                out, action = _process_video(tools, m.src.path, vabs, profile, reporter, force, cancel)
                poster = art(m.poster_url, util.movie_art_rel(mid, "poster"))
                backdrop = art(m.backdrop_url, util.movie_art_rel(mid, "backdrop"))
                builder.add_movie(
                    id=mid, tmdb_id=m.tmdb_id, title=m.title, year=m.year or 0,
                    overview=m.overview, runtime_min=m.runtime_min or (out.duration_s // 60),
                    genres=m.genres, rating=m.rating, poster_path=poster,
                    backdrop_path=backdrop, file_path=vrel, duration_s=out.duration_s,
                    width=out.width, height=out.height)
                s.movies_added += 1
                s.__dict__[{"copy": "copied", "transcode": "transcoded", "skip": "skipped"}[action]] += 1
            except Cancelled:
                raise
            except Exception as e:
                s.errors.append(f"{m.title}: {e}")
                reporter.on_log(f"  ! errore: {e}")
            bump()

        # ----- series -----
        for se in series:
            _check(cancel)
            sid = se.tmdb_id or _synthetic_id(se.title, se.year)
            reporter.on_log(f"Serie: {se.title} ({se.year or '—'})")
            try:
                poster = art(se.poster_url, util.series_art_rel(sid, "poster"))
                backdrop = art(se.backdrop_url, util.series_art_rel(sid, "backdrop"))

                seasons_map: dict[int, list[dict]] = {}
                for ep in se.episodes:
                    _check(cancel)
                    vrel = util.episode_video_rel(sid, ep.season, ep.episode)
                    vabs = os.path.join(dest_root, vrel.replace("/", os.sep))
                    tag = util.ep_tag(ep.season, ep.episode)
                    reporter.on_log(f"  {tag}: {ep.title or ep.src.path and os.path.basename(ep.src.path)}")
                    try:
                        out, action = _process_video(tools, ep.src.path, vabs, profile, reporter, force, cancel)
                        still = art(ep.still_url, util.episode_still_rel(sid, ep.season, ep.episode))
                        eid = util.episode_id(sid, ep.season, ep.episode)
                        seasons_map.setdefault(ep.season, []).append(builder.episode(
                            id=eid, season_no=ep.season, episode_no=ep.episode,
                            title=ep.title, overview=ep.overview,
                            runtime_min=ep.runtime_min or (out.duration_s // 60),
                            still_path=still, file_path=vrel, duration_s=out.duration_s))
                        s.episodes_added += 1
                        s.__dict__[{"copy": "copied", "transcode": "transcoded", "skip": "skipped"}[action]] += 1
                    except Cancelled:
                        raise
                    except Exception as e:
                        s.errors.append(f"{se.title} {tag}: {e}")
                        reporter.on_log(f"    ! errore: {e}")
                    bump()

                seasons = []
                for sn in sorted(seasons_map):
                    meta = se.season_meta.get(sn, {})
                    spost = art(meta.get("poster_url", ""), util.season_art_rel(sid, sn))
                    seasons.append(builder.season(
                        season_no=sn, overview=meta.get("overview", ""),
                        poster_path=spost,
                        episodes=sorted(seasons_map[sn], key=lambda e: e["episode_no"])))
                if seasons:
                    builder.add_series(
                        id=sid, tmdb_id=se.tmdb_id, title=se.title, year=se.year or 0,
                        overview=se.overview, genres=se.genres, rating=se.rating,
                        poster_path=poster, backdrop_path=backdrop, seasons=seasons)
            except Cancelled:
                raise
            except Exception as e:
                s.errors.append(f"{se.title}: {e}")
                reporter.on_log(f"  ! errore serie: {e}")
    finally:
        # Always persist what we have (movies/episodes completed so far).
        try:
            s.catalog_path = builder.write(dest_root)
            reporter.on_log(f"catalog.json scritto: {s.catalog_path}")
        except Exception as e:
            reporter.on_log(f"! impossibile scrivere catalog.json: {e}")
    return s
