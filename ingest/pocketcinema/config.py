"""Persisted user settings (TMDB key, transcode profile, last folders/drive).

Stored as JSON in the per-user config dir so the key survives restarts.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict, field

from .ffmpeg import Profile


def _config_dir() -> str:
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
            os.path.expanduser("~"), ".config")
    d = os.path.join(base, "PocketCinema")
    os.makedirs(d, exist_ok=True)
    return d


CONFIG_PATH = os.path.join(_config_dir(), "settings.json")


@dataclass
class Settings:
    tmdb_api_key: str = ""
    language: str = "it-IT"
    ffmpeg_dir: str = ""           # explicit folder holding ffmpeg/ffprobe (optional)
    dest_drive: str = ""           # last used USB root
    movie_folders: list[str] = field(default_factory=list)
    series_folders: list[str] = field(default_factory=list)
    # transcode profile
    height: int = 720
    video_bitrate_k: int = 2200
    crf: int = 21
    audio_bitrate_k: int = 128
    preset: str = "veryfast"
    encoder: str = "auto"          # "auto" | "nvenc" | "cpu"
    mode: str = "auto"             # "auto" (copy-or-transcode) | "copy" (remux only)

    def profile(self) -> Profile:
        return Profile(height=self.height, video_bitrate_k=self.video_bitrate_k,
                       crf=self.crf, audio_bitrate_k=self.audio_bitrate_k,
                       preset=self.preset, encoder=self.encoder, mode=self.mode)

    def save(self, path: str = CONFIG_PATH) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str = CONFIG_PATH) -> "Settings":
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return cls()
        known = {k: data[k] for k in asdict(cls()).keys() if k in data}
        return cls(**known)
