"""QThread workers wrapping the (GUI-free) core so the UI stays responsive.

Imported only by the GUI. Keeping PySide6 here means the rest of the package
imports and tests without Qt installed.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QThread, Signal

from . import scanner, group, pipeline, rebuild
from .ffmpeg import Tools, Profile
from .model import MovieMatch, SeriesMatch
from .tmdb import TMDB


class ScanWorker(QObject):
    done = Signal(list, list)      # movies, series
    log = Signal(str)
    failed = Signal(str)

    def __init__(self, movie_folders, series_folders):
        super().__init__()
        self.movie_folders = movie_folders
        self.series_folders = series_folders

    def run(self):
        try:
            files = scanner.scan(self.movie_folders) + scanner.scan(self.series_folders)
            # Files under "series" folders that parsed as movies are likely
            # mis-parsed episodes; but we respect the parser and let the user fix.
            self.log.emit(f"Trovati {len(files)} file video.")
            movies, series = group.group(files)
            self.done.emit(movies, series)
        except Exception as e:  # pragma: no cover
            self.failed.emit(str(e))


class ResolveWorker(QObject):
    """Resolve TMDB metadata for all matches (first search hit)."""
    progress = Signal(int, int)
    done = Signal(list, list)
    log = Signal(str)
    failed = Signal(str)

    def __init__(self, tmdb: TMDB, movies, series):
        super().__init__()
        self.tmdb = tmdb
        self.movies = movies
        self.series = series

    def run(self):
        try:
            total = len(self.movies) + len(self.series)
            n = 0
            for m in self.movies:
                self.tmdb.resolve_movie(m)
                n += 1
                self.progress.emit(n, total)
            for s in self.series:
                self.tmdb.resolve_series(s)
                n += 1
                self.progress.emit(n, total)
            self.done.emit(self.movies, self.series)
        except Exception as e:
            self.failed.emit(str(e))


class IngestWorker(QObject):
    overall = Signal(int, int)
    file_progress = Signal(float)
    log = Signal(str)
    ff_output = Signal(str)        # raw ffmpeg output lines (live)
    finished = Signal(object)      # pipeline.Summary
    failed = Signal(str)

    def __init__(self, movies, series, dest_root, tools: Tools,
                 profile: Profile, tmdb: TMDB, force: bool = False):
        super().__init__()
        self.movies = movies
        self.series = series
        self.dest_root = dest_root
        self.tools = tools
        self.profile = profile
        self.tmdb = tmdb
        self.force = force
        self.cancel = threading.Event()

    def run(self):
        rep = pipeline.Reporter(
            on_log=self.log.emit,
            on_overall=lambda d, t: self.overall.emit(d, t),
            on_file=lambda f: self.file_progress.emit(f),
            on_ff=lambda line: self.ff_output.emit(line),
        )
        try:
            summary = pipeline.run(
                self.movies, self.series, dest_root=self.dest_root,
                tools=self.tools, profile=self.profile, tmdb=self.tmdb,
                reporter=rep, cancel=self.cancel, force=self.force)
            self.finished.emit(summary)
        except pipeline.Cancelled:
            self.failed.emit("Operazione annullata.")
        except Exception as e:  # pragma: no cover
            self.failed.emit(str(e))


def start(worker: QObject) -> QThread:
    """Move worker to a new QThread and start its run(). Returns the thread."""
    thread = QThread()
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    thread.start()
    return thread


class RebuildWorker(QObject):
    """Rebuild catalog.json from the files already on the stick."""
    overall = Signal(int, int)
    log = Signal(str)
    finished = Signal(object)      # pipeline.Summary
    failed = Signal(str)

    def __init__(self, dest_root, tools: Tools, tmdb: TMDB):
        super().__init__()
        self.dest_root = dest_root
        self.tools = tools
        self.tmdb = tmdb
        self.cancel = threading.Event()

    def run(self):
        rep = pipeline.Reporter(on_log=self.log.emit,
                                on_overall=lambda d, t: self.overall.emit(d, t))
        try:
            self.finished.emit(rebuild.rebuild(self.dest_root, self.tools, self.tmdb,
                                               reporter=rep, cancel=self.cancel))
        except pipeline.Cancelled:
            self.failed.emit("Operazione annullata.")
        except Exception as e:  # pragma: no cover
            self.failed.emit(str(e))
