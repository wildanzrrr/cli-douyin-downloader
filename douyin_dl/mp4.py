"""Read an MP4's resolution, codec and duration from its header without
downloading it.

Douyin's `ratio=default` address serves the uploader's own file for some posts
and an ordinary 720p copy for others, and describes both the same way. The
file's header says which it is, so the best file can be chosen on facts.
The header (the `moov` box) sits at the front of anything Douyin has re-encoded
and at the end of an untouched upload, so both places are looked at.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterator, Optional, Tuple

from .download import DownloadError, range_get

_HEAD = 32 * 1024           # enough to list a file's top-level boxes
_TAIL = 4 * 1024 * 1024     # the most that will be read to find a header at the end
_Box = Tuple[str, int, int, int]     # (type, offset, size, header length)
_CODECS = {"avc1": "h264", "avc3": "h264", "hvc1": "hevc", "hev1": "hevc",
           "av01": "av01", "vp09": "vp9", "mp4v": "mpeg4"}


@dataclass
class Facts:
    width: int
    height: int
    codec: str
    duration: float          # seconds


def _u32(data: bytes, at: int) -> int:
    return struct.unpack_from(">I", data, at)[0]


def _boxes(data: bytes, *, partial: bool = False) -> Iterator[_Box]:
    """Each box in `data`, as (type, offset, size, header length). With
    `partial`, the last box may start in `data` and continue beyond it."""
    at = 0
    while at + 8 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        header = 8
        if size == 1:
            if at + 16 > len(data):
                return
            size = struct.unpack_from(">Q", data, at + 8)[0]
            header = 16
        elif size == 0:
            size = len(data) - at
        if size < header:
            return
        box = (kind.decode("latin1"), at, size, header)
        if at + size > len(data):
            if partial:
                yield box
            return
        yield box
        at += size


def _inside(data: bytes, box: _Box) -> bytes:
    _, at, size, header = box
    return data[at + header:at + size]


def _is_header(data: bytes) -> bool:
    """Whether `data` holds the contents of a `moov` box (at least one track)."""
    return any(kind == "trak" for kind, _, _, _ in _boxes(data))


def _track_facts(moov: bytes) -> Tuple[Optional[int], Optional[int], Optional[str], float]:
    """(width, height, codec, duration) of the video track in a `moov` box's contents."""
    width = height = codec = None
    duration = 0.0
    for trak_box in _boxes(moov):
        if trak_box[0] != "trak":
            continue
        trak = _inside(moov, trak_box)
        dimensions = timing = handler = form = None
        for part in _boxes(trak):
            kind, body = part[0], _inside(trak, part)
            if kind == "tkhd":
                dimensions = body
            elif kind == "mdia":
                for medium in _boxes(body):
                    piece = _inside(body, medium)
                    if medium[0] == "mdhd":
                        timing = piece
                    elif medium[0] == "hdlr":
                        handler = piece[8:12]
                    elif medium[0] == "minf":
                        for information in _boxes(piece):
                            if information[0] != "stbl":
                                continue
                            table = _inside(piece, information)
                            for description in _boxes(table):
                                if description[0] == "stsd":
                                    # version, flags and entry count precede the first entry
                                    form = _inside(table, description)[12:16]
        if timing is not None and len(timing) >= 20:
            scale = _u32(timing, 20 if timing[0] else 12)
            length = struct.unpack_from(">Q", timing, 24)[0] if timing[0] else _u32(timing, 16)
            if scale:
                duration = max(duration, length / scale)
        if handler == b"vide":
            codec = _CODECS.get((form or b"").decode("latin1"), (form or b"").decode("latin1").lower() or None)
            if dimensions is not None and len(dimensions) >= 8:
                # `tkhd` ends with width and height as 16.16 fixed-point numbers.
                width, height = _u32(dimensions, len(dimensions) - 8) >> 16, _u32(dimensions, len(dimensions) - 4) >> 16
    return width, height, codec, duration


def _facts(moov: bytes) -> Optional[Facts]:
    width, height, codec, duration = _track_facts(moov)
    if not width or not height:
        return None
    return Facts(width, height, codec or "unknown", duration)


def _moov_at_front(head: bytes) -> Optional[_Box]:
    return next((box for box in _boxes(head, partial=True) if box[0] == "moov"), None)


def _moov_at_end(tail: bytes) -> Optional[_Box]:
    """The `moov` box in the file's last bytes, which may begin mid-way through another box."""
    at = tail.rfind(b"moov")
    while at >= 4:
        start, size = at - 4, _u32(tail, at - 4)
        box = ("moov", start, size, 8)
        if size >= 8 and start + size <= len(tail) and _is_header(_inside(tail, box)):
            return box
        at = tail.rfind(b"moov", 0, at)
    return None


def measure(url: str, *, timeout: float = 20.0) -> Tuple[Optional[int], Optional[Facts]]:
    """(size in bytes, facts) of the media that `url` leads to, after reading
    little of it. Either is None when the file does not say."""
    try:
        return _measure(url, timeout)
    except (DownloadError, OSError, ValueError):
        return None, None


def _measure(url: str, timeout: float) -> Tuple[Optional[int], Optional[Facts]]:
    chunk, total, final_url = range_get(url, 0, _HEAD - 1, timeout)
    if b"ftyp" not in chunk[4:16]:
        return total, None
    box = _moov_at_front(chunk)
    if box is None and total:
        chunk, _, _ = range_get(final_url, max(total - _TAIL, 0), total - 1, timeout)
        box = _moov_at_end(chunk)
    if box is None or box[2] > _TAIL:
        return total, None
    if box[1] + box[2] <= len(chunk):
        return total, _facts(_inside(chunk, box))
    body, _, _ = range_get(final_url, box[1] + box[3], box[1] + box[2] - 1, timeout)
    return total, _facts(body)
