"""Describe a finished download with ffprobe, when it is installed.

Douyin labels a file "1080p" without saying how it was encoded, and the
original upload is often HEVC, which not every player handles. Reading the
file back tells the user what they actually got.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Optional

_CODECS = {"h264": "H.264", "hevc": "HEVC", "av01": "AV1", "vp9": "VP9", "vp8": "VP8"}


def _fps(rate: str) -> Optional[float]:
    numerator, _, denominator = rate.partition("/")
    try:
        value = float(numerator) / float(denominator or 1)
    except ValueError:
        return None
    return value if value > 0 else None


def _duration(seconds: float) -> str:
    if seconds >= 60:
        return f"{int(seconds // 60)} m {int(seconds % 60):02d} s"
    return f"{seconds:.1f} s"


def describe(path: Path) -> Optional[str]:
    """For example `HEVC 1920x1080, 30 fps, 4.32 Mbps, 13.9 s`, or None when
    ffprobe is missing or the file is not a video."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        output = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height,r_frame_rate,bit_rate",
             "-show_entries", "format=duration,bit_rate", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30).stdout
        info = json.loads(output)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None

    video = next((s for s in info.get("streams") or [] if s.get("codec_type") == "video"), None)
    if not video:
        return None
    codec = video.get("codec_name") or "?"
    parts = [f"{_CODECS.get(codec, codec).upper()} {video.get('width')}x{video.get('height')}"]
    fps = _fps(video.get("r_frame_rate") or "")
    if fps:
        parts.append(f"{fps:g} fps")
    bitrate = int(video.get("bit_rate") or (info.get("format") or {}).get("bit_rate") or 0)
    if bitrate:
        parts.append(f"{bitrate / 1e6:.2f} Mbps")
    try:
        parts.append(_duration(float((info.get("format") or {}).get("duration"))))
    except (TypeError, ValueError):
        pass
    return ", ".join(parts)
