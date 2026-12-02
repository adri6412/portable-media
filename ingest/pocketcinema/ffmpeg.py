"""ffprobe analysis + ffmpeg normalize/remux.

The Orange Pi Zero cannot transcode at runtime, so every video on the stick
must be direct-playable: H.264 (High/Main, <= L4.1, yuv420p) + AAC in an MP4
with faststart. This module decides copy-vs-transcode and runs ffmpeg with a
progress callback.

ffmpeg/ffprobe are external binaries. locate_tools() finds them next to the
packaged exe (bundled), on PATH, or via an explicit path from settings.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass
class Probe:
    ok: bool = False
    container: str = ""
    vcodec: str = ""
    acodec: str = ""
    pix_fmt: str = ""
    profile: str = ""
    level: int = 0
    width: int = 0
    height: int = 0
    duration_s: int = 0
    faststart: bool = False
    error: str = ""


@dataclass
class Tools:
    ffmpeg: str = ""
    ffprobe: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.ffmpeg and self.ffprobe)


@dataclass
class Profile:
    """Transcode target. Defaults are tuned for the weak XR819 WiFi."""
    height: int = 720            # scale down to this height (keep AR); never upscale
    video_bitrate_k: int = 2200  # maxrate ceiling, kbit/s
    crf: int = 21                # quality floor; maxrate caps peaks
    audio_bitrate_k: int = 128
    preset: str = "veryfast"


def locate_tools(explicit_dir: str = "") -> Tools:
    """Find ffmpeg/ffprobe: explicit dir, then alongside the exe, then PATH."""
    candidates = []
    if explicit_dir:
        candidates.append(explicit_dir)
    # When frozen by PyInstaller, bundled binaries sit next to the exe / in _MEIPASS.
    if getattr(sys, "frozen", False):
        candidates.append(os.path.dirname(sys.executable))
        candidates.append(os.path.join(getattr(sys, "_MEIPASS", ""), "ffmpeg"))
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ffmpeg"))

    def find(name: str) -> str:
        exe = name + (".exe" if os.name == "nt" else "")
        for d in candidates:
            if not d:
                continue
            p = os.path.join(d, exe)
            if os.path.isfile(p):
                return os.path.abspath(p)
        return shutil.which(name) or ""

    return Tools(ffmpeg=find("ffmpeg"), ffprobe=find("ffprobe"))


_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _run(cmd: list[str], **kw):
    return subprocess.run(cmd, creationflags=_CREATE_NO_WINDOW,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)


def probe(tools: Tools, path: str) -> Probe:
    if not tools.ffprobe:
        return Probe(error="ffprobe non trovato")
    try:
        r = _run([tools.ffprobe, "-v", "quiet", "-print_format", "json",
                  "-show_format", "-show_streams", path])
        if r.returncode != 0:
            return Probe(error=r.stderr.decode("utf-8", "ignore")[:200])
        data = json.loads(r.stdout.decode("utf-8", "ignore"))
    except Exception as e:  # pragma: no cover
        return Probe(error=str(e))

    p = Probe(ok=True)
    fmt = data.get("format", {})
    p.container = fmt.get("format_name", "")
    try:
        p.duration_s = int(float(fmt.get("duration", 0)))
    except (TypeError, ValueError):
        p.duration_s = 0

    for st in data.get("streams", []):
        if st.get("codec_type") == "video" and not p.vcodec:
            p.vcodec = st.get("codec_name", "")
            p.pix_fmt = st.get("pix_fmt", "")
            p.profile = st.get("profile", "")
            try:
                p.level = int(st.get("level", 0))
            except (TypeError, ValueError):
                p.level = 0
            p.width = int(st.get("width", 0) or 0)
            p.height = int(st.get("height", 0) or 0)
        elif st.get("codec_type") == "audio" and not p.acodec:
            p.acodec = st.get("codec_name", "")

    # faststart: moov atom before mdat. Cheap heuristic on the first 256 KiB.
    p.faststart = _has_faststart(path)
    return p


def _has_faststart(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(262144)
    except OSError:
        return False
    mo = head.find(b"moov")
    md = head.find(b"mdat")
    if mo == -1:
        return False
    if md == -1:
        return True
    return mo < md


def can_copy(p: Probe, profile: Profile) -> bool:
    """True if we can remux (stream copy) instead of re-encoding."""
    if not p.ok:
        return False
    if p.vcodec != "h264" or p.acodec != "aac":
        return False
    if p.pix_fmt not in ("", "yuv420p", "yuvj420p"):
        return False
    # level is encoded x10 (e.g. 41 == 4.1); 0 means unknown -> allow
    if p.level and p.level > 41:
        return False
    if p.height and p.height > profile.height + 8:
        # Too big for the target: re-encode to shrink for the weak WiFi.
        return False
    return True


def _scale_filter(profile: Profile) -> str:
    # Never upscale; keep aspect ratio; force even dimensions for yuv420p.
    h = profile.height
    return f"scale=-2:'min({h},ih)':flags=bicubic"


def build_cmd(tools: Tools, src: str, dst: str, profile: Profile, copy: bool) -> list[str]:
    base = [tools.ffmpeg, "-y", "-i", src]
    if copy:
        return base + ["-map", "0:v:0", "-map", "0:a:0?",
                       "-c", "copy", "-movflags", "+faststart", dst]
    vb = profile.video_bitrate_k
    return base + [
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", _scale_filter(profile),
        "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
        "-pix_fmt", "yuv420p", "-preset", profile.preset,
        "-crf", str(profile.crf), "-maxrate", f"{vb}k", "-bufsize", f"{vb * 2}k",
        "-c:a", "aac", "-b:a", f"{profile.audio_bitrate_k}k", "-ac", "2",
        "-movflags", "+faststart", dst,
    ]


_TIME_RE = re.compile(rb"out_time_ms=(\d+)")


def normalize(tools: Tools, src: str, dst: str, profile: Profile,
              copy: bool, on_progress: Optional[Callable[[float], None]] = None,
              total_duration_s: int = 0) -> None:
    """Run ffmpeg to produce dst. on_progress gets 0.0..1.0 (best-effort)."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    cmd = build_cmd(tools, src, dst, profile, copy)
    cmd = cmd[:1] + ["-progress", "pipe:1", "-nostats"] + cmd[1:]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=_CREATE_NO_WINDOW)
    try:
        if on_progress and total_duration_s > 0:
            for raw in proc.stdout:
                m = _TIME_RE.search(raw)
                if m:
                    done = int(m.group(1)) / 1_000_000.0
                    on_progress(max(0.0, min(1.0, done / total_duration_s)))
        err = proc.stderr.read()
        proc.wait()
    finally:
        proc.stdout.close()
        proc.stderr.close()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg fallito ({proc.returncode}): "
                           f"{err.decode('utf-8', 'ignore')[-300:]}")
    if on_progress:
        on_progress(1.0)
