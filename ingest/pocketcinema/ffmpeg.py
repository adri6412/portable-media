"""ffprobe analysis + ffmpeg normalize/remux.

The Orange Pi Zero cannot transcode at runtime, so every video on the stick
must be direct-playable: H.264 (High/Main, <= L4.1, yuv420p) + AAC in an MP4
with faststart. This module decides copy-vs-transcode and runs ffmpeg with a
progress callback.

ffmpeg/ffprobe are external binaries. locate_tools() finds them next to the
packaged exe (bundled), on PATH, or via an explicit path from settings.
"""
from __future__ import annotations

import collections
import json
import os
import re
import shutil
import subprocess
import sys
import threading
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
    encoder: str = "auto"        # "auto" | "nvenc" (NVIDIA GPU) | "cpu" (libx264)
    # Video mode:
    #   "auto" — stream-copy when already device-compatible, else transcode.
    #   "copy" — ALWAYS stream-copy (remux, no re-encoding), whatever the codec.
    #            Faster and lossless, but a file the Orange Pi Zero cannot decode
    #            (HEVC/H.265, AV1, VP9, non-AAC audio…) will land on the stick and
    #            simply NOT play. Use only when you know the sources are already
    #            H.264/AAC. The transcode params above are ignored in this mode.
    mode: str = "auto"           # "auto" | "copy"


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


_nvenc_cache: Optional[bool] = None


def nvenc_available(tools: Tools) -> bool:
    """True if ffmpeg can actually encode with the NVIDIA GPU right now.

    Compiled-in support != a usable GPU (driver/hardware), so we run a tiny
    throwaway encode of a synthetic source and check it succeeds. Cached.
    """
    global _nvenc_cache
    if _nvenc_cache is not None:
        return _nvenc_cache
    ok = False
    if tools.ffmpeg:
        try:
            r = _run([tools.ffmpeg, "-hide_banner", "-loglevel", "error",
                      "-f", "lavfi", "-i", "color=c=black:s=256x144:d=0.1",
                      "-c:v", "h264_nvenc", "-f", "null", "-"], timeout=25)
            ok = (r.returncode == 0)
        except Exception:
            ok = False
    _nvenc_cache = ok
    return ok


def reset_nvenc_cache() -> None:
    global _nvenc_cache
    _nvenc_cache = None


def resolve_encoder(tools: Tools, profile: Profile) -> str:
    """Decide the real encoder ('nvenc' or 'cpu') from the profile choice.

    'auto' uses the GPU when available; an explicit 'nvenc' still falls back
    to CPU if the GPU test fails, so a run never aborts for a missing GPU.
    """
    choice = (profile.encoder or "auto").lower()
    if choice == "cpu":
        return "cpu"
    return "nvenc" if nvenc_available(tools) else "cpu"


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
    audio = ["-c:a", "aac", "-b:a", f"{profile.audio_bitrate_k}k", "-ac", "2"]
    if resolve_encoder(tools, profile) == "nvenc":
        # NVIDIA GPU (NVENC). -cq is the quality target (like crf); -b:v 0 lets
        # it float, capped by -maxrate for the weak WiFi. p5 ~ balanced preset.
        return base + [
            "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", _scale_filter(profile),
            "-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
            "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-rc", "vbr", "-cq", str(profile.crf), "-b:v", "0",
            "-maxrate", f"{vb}k", "-bufsize", f"{vb * 2}k",
            *audio, "-movflags", "+faststart", dst,
        ]
    return base + [
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", _scale_filter(profile),
        "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
        "-pix_fmt", "yuv420p", "-preset", profile.preset,
        "-crf", str(profile.crf), "-maxrate", f"{vb}k", "-bufsize", f"{vb * 2}k",
        *audio, "-movflags", "+faststart", dst,
    ]


_TIME_RE = re.compile(rb"out_time_ms=(\d+)")


_SPLIT_RE = re.compile(rb"[\r\n]")


def normalize(tools: Tools, src: str, dst: str, profile: Profile,
              copy: bool, on_progress: Optional[Callable[[float], None]] = None,
              total_duration_s: int = 0,
              on_line: Optional[Callable[[str], None]] = None) -> None:
    """Run ffmpeg to produce dst.

    on_progress gets 0.0..1.0 (best-effort, from the machine-readable progress
    stream on stdout). on_line gets each ffmpeg stderr line as it is emitted
    (stream mapping, encoder banner, the live frame=/time= status, warnings),
    so the GUI can show ffmpeg's own output.
    """
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    cmd = build_cmd(tools, src, dst, profile, copy)
    # -progress pipe:1 → parsable progress on stdout; stderr keeps the usual
    # human stats (-stats) that we surface via on_line.
    cmd = cmd[:1] + ["-hide_banner", "-progress", "pipe:1"] + cmd[1:]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=_CREATE_NO_WINDOW)

    tail: "collections.deque[str]" = collections.deque(maxlen=60)

    def pump_stderr():
        buf = b""
        try:
            while True:
                chunk = proc.stderr.read(2048)
                if not chunk:
                    break
                buf += chunk
                parts = _SPLIT_RE.split(buf)
                buf = parts.pop()            # keep the incomplete trailing piece
                for raw in parts:
                    line = raw.decode("utf-8", "ignore").strip()
                    if not line:
                        continue
                    tail.append(line)
                    if on_line:
                        on_line(line)
            rest = buf.decode("utf-8", "ignore").strip()
            if rest:
                tail.append(rest)
                if on_line:
                    on_line(rest)
        except Exception:
            pass

    t = threading.Thread(target=pump_stderr, daemon=True)
    t.start()
    try:
        if on_progress and total_duration_s > 0:
            for raw in proc.stdout:
                m = _TIME_RE.search(raw)
                if m:
                    done = int(m.group(1)) / 1_000_000.0
                    on_progress(max(0.0, min(1.0, done / total_duration_s)))
        else:
            proc.stdout.read()
        proc.wait()
    finally:
        t.join(timeout=5)
        proc.stdout.close()
        proc.stderr.close()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg fallito ({proc.returncode}): "
                           + " | ".join(list(tail)[-6:])[-300:])
    if on_progress:
        on_progress(1.0)
