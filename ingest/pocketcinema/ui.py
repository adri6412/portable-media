"""PySide6 GUI for the PocketCinema ingestion tool.

Single window, top-to-bottom workflow:
  Settings (TMDB key + transcode profile) -> Sources -> Scan -> TMDB match
  -> Destination (USB) -> Write. Progress + log at the bottom.

All heavy work runs on QThread workers (see workers.py); the UI never blocks.
"""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QGroupBox, QLabel, QLineEdit, QPushButton, QListWidget, QTreeWidget,
    QTreeWidgetItem, QPlainTextEdit, QProgressBar, QSpinBox, QComboBox,
    QFileDialog, QMessageBox, QFormLayout, QWidget as _W,
)

from . import __version__
from .config import Settings
from .ffmpeg import locate_tools
from .tmdb import TMDB
from .model import MovieMatch, SeriesMatch
from . import workers

COL_TITLE, COL_YEAR, COL_TMDB, COL_INFO = range(4)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"PocketCinema — Ingestion {__version__}")
        self.resize(960, 720)

        self.settings = Settings.load()
        self.tools = locate_tools(self.settings.ffmpeg_dir)
        self.movies: list[MovieMatch] = []
        self.series: list[SeriesMatch] = []
        self._threads = []        # keep refs so threads aren't GC'd
        self._ingest_worker = None

        self._build_ui()
        self._load_settings_into_ui()
        self._refresh_tools_label()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        root.addWidget(self._settings_group())
        root.addWidget(self._sources_group())

        actions = QHBoxLayout()
        self.btn_scan = QPushButton("1 · Scansiona cartelle")
        self.btn_scan.clicked.connect(self.on_scan)
        self.btn_resolve = QPushButton("2 · Cerca metadati TMDB")
        self.btn_resolve.clicked.connect(self.on_resolve)
        actions.addWidget(self.btn_scan)
        actions.addWidget(self.btn_resolve)
        actions.addStretch(1)
        root.addLayout(actions)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Titolo", "Anno", "TMDB ID", "Info"])
        self.tree.setColumnWidth(COL_TITLE, 420)
        self.tree.setEditTriggers(QTreeWidget.DoubleClicked | QTreeWidget.EditKeyPressed)
        root.addWidget(self.tree, 1)

        root.addWidget(self._dest_group())

        self.overall = QProgressBar()
        self.overall.setFormat("Totale: %v / %m")
        self.filebar = QProgressBar()
        self.filebar.setFormat("File corrente: %p%")
        root.addWidget(self.overall)
        root.addWidget(self.filebar)

        self.logview = QPlainTextEdit()
        self.logview.setReadOnly(True)
        self.logview.setMaximumBlockCount(2000)
        self.logview.setMinimumHeight(120)
        root.addWidget(self.logview)

        root.addWidget(self._ffmpeg_group())

    def _settings_group(self) -> QGroupBox:
        g = QGroupBox("Impostazioni")
        form = QGridLayout(g)

        self.ed_key = QLineEdit()
        self.ed_key.setPlaceholderText("TMDB API key (v3) o token v4 — opzionale ma consigliato")
        self.ed_key.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        form.addWidget(QLabel("TMDB API key:"), 0, 0)
        form.addWidget(self.ed_key, 0, 1, 1, 3)

        self.cb_lang = QComboBox()
        self.cb_lang.addItems(["it-IT", "en-US", "es-ES", "fr-FR", "de-DE"])
        form.addWidget(QLabel("Lingua:"), 1, 0)
        form.addWidget(self.cb_lang, 1, 1)

        self.lbl_ffmpeg = QLabel("ffmpeg: ?")
        btn_ff = QPushButton("Trova ffmpeg…")
        btn_ff.clicked.connect(self.on_pick_ffmpeg)
        form.addWidget(self.lbl_ffmpeg, 1, 2)
        form.addWidget(btn_ff, 1, 3)

        self.sp_height = QSpinBox(); self.sp_height.setRange(360, 1080); self.sp_height.setSingleStep(120)
        self.sp_vbit = QSpinBox(); self.sp_vbit.setRange(500, 8000); self.sp_vbit.setSingleStep(100); self.sp_vbit.setSuffix(" kbps")
        self.sp_crf = QSpinBox(); self.sp_crf.setRange(16, 30)
        form.addWidget(QLabel("Altezza max:"), 2, 0)
        form.addWidget(self.sp_height, 2, 1)
        form.addWidget(QLabel("Bitrate video max:"), 2, 2)
        form.addWidget(self.sp_vbit, 2, 3)
        form.addWidget(QLabel("Qualità (CRF, +basso = meglio):"), 3, 0)
        form.addWidget(self.sp_crf, 3, 1)

        self.cb_encoder = QComboBox()
        # (label, value) — value stored in settings
        for label, val in (("Auto (GPU NVIDIA se disponibile)", "auto"),
                           ("GPU NVIDIA (NVENC)", "nvenc"),
                           ("CPU (libx264)", "cpu")):
            self.cb_encoder.addItem(label, val)
        form.addWidget(QLabel("Encoder:"), 3, 2)
        form.addWidget(self.cb_encoder, 3, 3)

        self.cb_mode = QComboBox()
        for label, val in (("Auto (copia o converte secondo il codec)", "auto"),
                           ("Copy — non converte mai (solo remux)", "copy")):
            self.cb_mode.addItem(label, val)
        self.cb_mode.currentIndexChanged.connect(self._on_mode_changed)
        form.addWidget(QLabel("Modalità video:"), 4, 0)
        form.addWidget(self.cb_mode, 4, 1, 1, 3)
        self.lbl_mode_hint = QLabel(
            "Copy è più veloce e senza perdita, ma i file non H.264/AAC "
            "finiranno sulla chiavetta e NON si riprodurranno sul device.")
        self.lbl_mode_hint.setWordWrap(True)
        self.lbl_mode_hint.setStyleSheet("color: #a06000;")
        self.lbl_mode_hint.setVisible(False)
        form.addWidget(self.lbl_mode_hint, 5, 0, 1, 4)
        return g

    def _on_mode_changed(self):
        """In copy mode the transcode knobs are ignored → disable them."""
        copy = (self.cb_mode.currentData() == "copy")
        for w in (self.sp_height, self.sp_vbit, self.sp_crf, self.cb_encoder):
            w.setEnabled(not copy)
        self.lbl_mode_hint.setVisible(copy)

    def _ffmpeg_group(self) -> QGroupBox:
        g = QGroupBox("Output ffmpeg")
        v = QVBoxLayout(g)
        mono = "font-family: Consolas, 'DejaVu Sans Mono', monospace;"
        # Live status line (frame=/time=/bitrate=), overwritten in place.
        self.lbl_ffstat = QLabel("")
        self.lbl_ffstat.setStyleSheet(mono + "color:#1a7f37;")
        self.lbl_ffstat.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.lbl_ffstat)
        # Scrollback of ffmpeg's real messages (mapping, encoder, warnings).
        self.ffview = QPlainTextEdit()
        self.ffview.setReadOnly(True)
        self.ffview.setMaximumBlockCount(600)
        self.ffview.setMinimumHeight(90)
        self.ffview.setStyleSheet(mono)
        v.addWidget(self.ffview)
        return g

    def _sources_group(self) -> QGroupBox:
        g = QGroupBox("Sorgenti")
        h = QHBoxLayout(g)
        self.lst_movies = QListWidget()
        self.lst_series = QListWidget()
        h.addLayout(self._folder_col("Cartelle Film", self.lst_movies))
        h.addLayout(self._folder_col("Cartelle Serie TV", self.lst_series))
        return g

    def _folder_col(self, title: str, lst: QListWidget) -> QVBoxLayout:
        col = QVBoxLayout()
        col.addWidget(QLabel(title))
        col.addWidget(lst)
        row = QHBoxLayout()
        add = QPushButton("Aggiungi…")
        add.clicked.connect(lambda: self._add_folder(lst))
        rem = QPushButton("Rimuovi")
        rem.clicked.connect(lambda: self._remove_selected(lst))
        row.addWidget(add); row.addWidget(rem); row.addStretch(1)
        col.addLayout(row)
        return col

    def _dest_group(self) -> QGroupBox:
        g = QGroupBox("Destinazione (chiavetta USB)")
        h = QHBoxLayout(g)
        self.ed_dest = QLineEdit()
        self.ed_dest.setPlaceholderText("Radice della chiavetta, es. E:\\  oppure  /media/MEDIA")
        browse = QPushButton("Sfoglia…")
        browse.clicked.connect(self.on_pick_dest)
        self.btn_write = QPushButton("3 · Scrivi su chiavetta")
        self.btn_write.clicked.connect(self.on_write)
        self.btn_rebuild = QPushButton("Ricostruisci catalogo")
        self.btn_rebuild.setToolTip("Rilegge i file già presenti sulla chiavetta e aggiunge al "
                                    "catalogo quelli mancanti (il catalogo esistente non viene toccato).")
        self.btn_rebuild.clicked.connect(self.on_rebuild)
        self.btn_cancel = QPushButton("Annulla")
        self.btn_cancel.clicked.connect(self.on_cancel)
        self.btn_cancel.setEnabled(False)
        h.addWidget(self.ed_dest, 1)
        h.addWidget(browse)
        h.addWidget(self.btn_rebuild)
        h.addWidget(self.btn_write)
        h.addWidget(self.btn_cancel)
        return g

    # ------------------------------------------------------------ settings
    def _load_settings_into_ui(self):
        s = self.settings
        self.ed_key.setText(s.tmdb_api_key)
        self.cb_lang.setCurrentText(s.language)
        self.sp_height.setValue(s.height)
        self.sp_vbit.setValue(s.video_bitrate_k)
        self.sp_crf.setValue(s.crf)
        i = self.cb_encoder.findData(s.encoder)
        self.cb_encoder.setCurrentIndex(i if i >= 0 else 0)
        i = self.cb_mode.findData(s.mode)
        self.cb_mode.setCurrentIndex(i if i >= 0 else 0)
        self._on_mode_changed()
        self.ed_dest.setText(s.dest_drive)
        for f in s.movie_folders:
            self.lst_movies.addItem(f)
        for f in s.series_folders:
            self.lst_series.addItem(f)

    def _collect_settings(self) -> Settings:
        s = self.settings
        s.tmdb_api_key = self.ed_key.text().strip()
        s.language = self.cb_lang.currentText()
        s.height = self.sp_height.value()
        s.video_bitrate_k = self.sp_vbit.value()
        s.crf = self.sp_crf.value()
        s.encoder = self.cb_encoder.currentData() or "auto"
        s.mode = self.cb_mode.currentData() or "auto"
        s.dest_drive = self.ed_dest.text().strip()
        s.movie_folders = [self.lst_movies.item(i).text() for i in range(self.lst_movies.count())]
        s.series_folders = [self.lst_series.item(i).text() for i in range(self.lst_series.count())]
        s.save()
        return s

    def _tmdb(self) -> TMDB:
        return TMDB(self.ed_key.text().strip(), self.cb_lang.currentText())

    def _refresh_tools_label(self):
        if self.tools.ok:
            self.lbl_ffmpeg.setText("ffmpeg: OK")
            self.lbl_ffmpeg.setStyleSheet("color: #1a7f37;")
        else:
            self.lbl_ffmpeg.setText("ffmpeg: NON trovato")
            self.lbl_ffmpeg.setStyleSheet("color: #c0362c;")

    # --------------------------------------------------------------- slots
    def _add_folder(self, lst: QListWidget):
        d = QFileDialog.getExistingDirectory(self, "Scegli cartella")
        if d:
            lst.addItem(d)

    def _remove_selected(self, lst: QListWidget):
        for it in lst.selectedItems():
            lst.takeItem(lst.row(it))

    def on_pick_ffmpeg(self):
        d = QFileDialog.getExistingDirectory(self, "Cartella con ffmpeg/ffprobe")
        if d:
            self.settings.ffmpeg_dir = d
            self.tools = locate_tools(d)
            self._refresh_tools_label()

    def on_pick_dest(self):
        d = QFileDialog.getExistingDirectory(self, "Radice della chiavetta USB")
        if d:
            self.ed_dest.setText(d)

    def log(self, msg: str):
        self.logview.appendPlainText(msg)

    def ff_line(self, line: str):
        # The repeating progress status line (frame=.. time=.. bitrate=..) is
        # overwritten in place; everything else scrolls in the box.
        if ("frame=" in line) or ("time=" in line and "bitrate=" in line) \
                or line.startswith("frame"):
            self.lbl_ffstat.setText(line)
        else:
            self.ffview.appendPlainText(line)

    def _busy(self, busy: bool):
        for b in (self.btn_scan, self.btn_resolve, self.btn_write, self.btn_rebuild):
            b.setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)

    # ----- scan
    def on_scan(self):
        self._collect_settings()
        mf = self.settings.movie_folders
        sf = self.settings.series_folders
        if not mf and not sf:
            QMessageBox.warning(self, "Sorgenti", "Aggiungi almeno una cartella.")
            return
        self.log("Scansione in corso…")
        self._busy(True)
        w = workers.ScanWorker(mf, sf)
        w.log.connect(self.log)
        w.done.connect(self._on_scan_done)
        w.failed.connect(self._on_worker_failed)
        self._run(w)

    def _on_scan_done(self, movies, series):
        self.movies, self.series = movies, series
        self._populate_tree()
        self.log(f"Scansione completata: {len(movies)} film, {len(series)} serie.")
        self._busy(False)

    def _populate_tree(self):
        self.tree.clear()
        self._item_map = {}        # QTreeWidgetItem -> ("movie"|"series", obj)
        root_m = QTreeWidgetItem(["Film"]); self.tree.addTopLevelItem(root_m)
        for m in self.movies:
            it = QTreeWidgetItem([m.title, str(m.year or ""), str(m.tmdb_id or ""),
                                  os.path.basename(m.src.path) if m.src else ""])
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            root_m.addChild(it)
            self._item_map[id(it)] = ("movie", m, it)
        root_s = QTreeWidgetItem(["Serie TV"]); self.tree.addTopLevelItem(root_s)
        for s in self.series:
            it = QTreeWidgetItem([s.title, str(s.year or ""), str(s.tmdb_id or ""),
                                  f"{len(s.episodes)} episodi"])
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            root_s.addChild(it)
            self._item_map[id(it)] = ("series", s, it)
            for ep in s.episodes:
                ch = QTreeWidgetItem([f"  S{ep.season:02d}E{ep.episode:02d}  {ep.title}",
                                      "", "", os.path.basename(ep.src.path) if ep.src else ""])
                it.addChild(ch)
        self.tree.expandAll()

    def _sync_tree_into_model(self):
        """Read user edits (title/year/tmdb) back into the match objects."""
        for _key, (kind, obj, it) in getattr(self, "_item_map", {}).items():
            obj.title = it.text(COL_TITLE).strip() or obj.title
            y = it.text(COL_YEAR).strip()
            obj.year = int(y) if y.isdigit() else obj.year
            t = it.text(COL_TMDB).strip()
            if t.isdigit():
                obj.tmdb_id = int(t)

    # ----- resolve
    def on_resolve(self):
        if not self.movies and not self.series:
            QMessageBox.information(self, "Metadati", "Prima esegui la scansione.")
            return
        tmdb = self._tmdb()
        if not tmdb.enabled:
            QMessageBox.warning(self, "TMDB",
                                "Inserisci una TMDB API key (o installa 'requests').")
            return
        self._sync_tree_into_model()
        self._collect_settings()
        self.log("Ricerca metadati su TMDB…")
        self._busy(True)
        w = workers.ResolveWorker(tmdb, self.movies, self.series)
        w.progress.connect(lambda n, t: self.overall.setRange(0, t) or self.overall.setValue(n))
        w.log.connect(self.log)
        w.done.connect(self._on_resolve_done)
        w.failed.connect(self._on_worker_failed)
        self._run(w)

    def _on_resolve_done(self, movies, series):
        self.movies, self.series = movies, series
        self._populate_tree()
        self.log("Metadati aggiornati.")
        self._busy(False)

    # ----- write
    def on_write(self):
        if not self.tools.ok:
            QMessageBox.critical(self, "ffmpeg",
                                 "ffmpeg/ffprobe non trovati. Usa 'Trova ffmpeg…'.")
            return
        if not self.movies and not self.series:
            QMessageBox.information(self, "Scrittura", "Niente da scrivere: esegui la scansione.")
            return
        dest = self.ed_dest.text().strip()
        if not dest or not os.path.isdir(dest):
            QMessageBox.warning(self, "Destinazione", "Scegli una cartella di destinazione valida.")
            return
        self._sync_tree_into_model()
        s = self._collect_settings()
        self.log(f"Scrittura su {dest} …")
        self._busy(True)
        self.overall.setValue(0)
        self.ffview.clear()
        self.lbl_ffstat.setText("")
        w = workers.IngestWorker(self.movies, self.series, dest, self.tools,
                                 s.profile(), self._tmdb())
        self._ingest_worker = w
        w.overall.connect(lambda d, t: (self.overall.setRange(0, max(t, 1)), self.overall.setValue(d)))
        w.file_progress.connect(lambda f: self.filebar.setValue(int(f * 100)))
        w.log.connect(self.log)
        w.ff_output.connect(self.ff_line)
        w.finished.connect(self._on_write_done)
        w.failed.connect(self._on_worker_failed)
        self._run(w)

    # ----- rebuild catalog from files already on the stick
    def on_rebuild(self):
        if not self.tools.ok:
            QMessageBox.critical(self, "ffmpeg",
                                 "ffmpeg/ffprobe non trovati. Usa 'Trova ffmpeg…'.")
            return
        dest = self.ed_dest.text().strip()
        if not dest or not os.path.isdir(os.path.join(dest, "media")):
            QMessageBox.warning(self, "Destinazione",
                                "Scegli la radice della chiavetta (deve contenere la cartella 'media').")
            return
        self._collect_settings()
        self.log(f"Ricostruzione catalogo da {dest} …")
        self._busy(True)
        self.overall.setValue(0)
        w = workers.RebuildWorker(dest, self.tools, self._tmdb())
        self._ingest_worker = w
        w.overall.connect(lambda d, t: (self.overall.setRange(0, max(t, 1)), self.overall.setValue(d)))
        w.log.connect(self.log)
        w.finished.connect(self._on_write_done)
        w.failed.connect(self._on_worker_failed)
        self._run(w)

    def on_cancel(self):
        if self._ingest_worker:
            self._ingest_worker.cancel.set()
            self.log("Annullamento richiesto…")

    def _on_write_done(self, summary):
        self.filebar.setValue(100)
        msg = (f"Fatto.\n\nFilm: {summary.movies_added}\nEpisodi: {summary.episodes_added}\n"
               f"Transcodificati: {summary.transcoded}  Copiati: {summary.copied}  "
               f"Saltati: {summary.skipped}\nErrori: {len(summary.errors)}")
        self.log(msg.replace("\n\n", "\n"))
        if summary.errors:
            self.log("Errori:\n- " + "\n- ".join(summary.errors[:20]))
        QMessageBox.information(self, "Completato", msg)
        self._busy(False)
        self._ingest_worker = None

    # ----- worker plumbing
    def _run(self, worker):
        thread = workers.start(worker)
        self._threads.append((thread, worker))
        # clean up finished threads
        worker_done = getattr(worker, "done", None)
        for sig in ("done", "finished", "failed"):
            s = getattr(worker, sig, None)
            if s is not None:
                s.connect(lambda *_: thread.quit())
        thread.finished.connect(lambda: self._threads.remove((thread, worker))
                                if (thread, worker) in self._threads else None)

    def _on_worker_failed(self, msg):
        self.log("ERRORE: " + msg)
        QMessageBox.critical(self, "Errore", msg)
        self._busy(False)
        self._ingest_worker = None

    def closeEvent(self, e):
        try:
            self._collect_settings()
        except Exception:
            pass
        super().closeEvent(e)


def run_gui(argv=None) -> int:
    import sys
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("PocketCinema Ingest")
    win = MainWindow()
    win.show()
    return app.exec()
