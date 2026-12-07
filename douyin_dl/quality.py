"""Choose what to download.

Douyin offers two kinds of file for a video. The transcodes listed in
`video.bit_rate` are what its own player uses. Alongside them, the
`/aweme/v1/play/` endpoint with `ratio=default` serves a file that Douyin
describes only as "the video": the uploader's own file for some posts, and an
ordinary 720p copy for others. Both carry the same label, so the file's header
is read instead (see `mp4.py`) and the choice is made on what it says.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Sequence

from . import mp4

PLAY = "https://www.douyin.com/aweme/v1/play/"
SOURCE = "source"          # the file behind `ratio=default`
TRANSCODE = "transcode"    # one of Douyin's re-encodings
BEST = "best"
QUALITIES = (BEST, "h264", "hevc", "2160p", "1440p", "1080p", "720p", "540p", "lowest")
_CLASSES = (360, 480, 540, 720, 1080, 1440, 2160)
_CLASS_IN_NAME = re.compile(r"_(\d{3,4})_")
_CODECS = {"h264": "H.264", "hevc": "HEVC", "av01": "AV1", "vp9": "VP9"}
# An unreadable source file is still taken when it holds this many times the
# bytes of the best transcode: no re-encoding of a small file comes out that big.
_UNREADABLE_MARGIN = 1.25


@dataclass
class Option:
    """One downloadable file for a video."""

    kind: str                      # SOURCE or TRANSCODE
    urls: List[str]                # mirrors; the first is preferred
    width: Optional[int] = None
    height: Optional[int] = None
    codec: Optional[str] = None    # "h264", "hevc", ...
    bitrate: Optional[int] = None  # bits per second, whole file
    size: Optional[int] = None     # bytes
    duration: Optional[float] = None
    gear: str = ""                 # Douyin's name for a transcode

    @property
    def long_side(self) -> int:
        return max(self.width or 0, self.height or 0)

    @property
    def short_side(self) -> int:
        return min(self.width or 0, self.height or 0)

    @property
    def resolution_class(self) -> int:
        """Douyin's name for the size, such as 1080 for 1570x1080 and 540 for 1024x576."""
        match = _CLASS_IN_NAME.search(self.gear)
        if match:
            return int(match.group(1))
        return next((c for c in reversed(_CLASSES) if c <= self.short_side), 0)

    @property
    def label(self) -> str:
        if self.kind == SOURCE and not (self.width and self.height):
            return "source upload (header could not be read)"
        codec = _CODECS.get(self.codec or "", self.codec or "?")
        text = (f"source upload, {codec}" if self.kind == SOURCE
                else f"{self.resolution_class}p {codec}")
        if self.width and self.height:
            text += f" {self.width}x{self.height}"
        if self.bitrate:
            text += f", {self.bitrate / 1e6:.2f} Mbps"
        return text


def _video_id(video: dict) -> Optional[str]:
    for key in ("play_addr", "play_addr_h264", "play_addr_265", "download_addr"):
        uri = (video.get(key) or {}).get("uri")
        if uri:
            return uri
    return None


def options(detail: dict) -> List[Option]:
    """Everything downloadable for a video post: the source file, if there is
    an address for one, then each transcode."""
    video = detail.get("video") or {}
    found: List[Option] = []

    video_id = _video_id(video)
    if video_id:
        found.append(Option(SOURCE, [f"{PLAY}?video_id={video_id}&ratio=default&line=0"]))

    seen = set()
    for gear in video.get("bit_rate") or []:
        if gear.get("format") == "dash":
            continue      # video and audio in separate streams
        address = gear.get("play_addr") or {}
        urls = [url for url in address.get("url_list") or [] if url]
        if not urls or urls[0] in seen:
            continue
        seen.add(urls[0])
        found.append(Option(
            TRANSCODE, urls, address.get("width") or gear.get("width"),
            address.get("height") or gear.get("height"),
            "hevc" if gear.get("is_h265") else "h264",
            gear.get("bit_rate"), address.get("data_size"), gear.get("duration"), gear.get("gear_name") or ""))

    if not any(option.kind == TRANSCODE for option in found):
        # No ladder was offered; fall back to whatever single address exists.
        for key, codec in (("play_addr_h264", "h264"), ("play_addr", "h264"), ("play_addr_265", "hevc")):
            address = video.get(key) or {}
            urls = [url for url in address.get("url_list") or [] if url]
            if urls:
                found.append(Option(TRANSCODE, urls, address.get("width"), address.get("height"),
                                    codec, address.get("bit_rate"), address.get("data_size"),
                                    address.get("duration"), key))
                break
    return found


def inspect(source: Option) -> None:
    """Fill in what the source file says about itself."""
    size, facts = mp4.measure(source.urls[0])
    if size:
        source.size = size
    if facts:
        source.width, source.height, source.codec = facts.width, facts.height, facts.codec
        source.duration = facts.duration or None
        if size and facts.duration:
            source.bitrate = round(size * 8 / facts.duration)


def _sharpest(pool: Sequence[Option]) -> Option:
    return max(pool, key=lambda option: (option.long_side, option.short_side, option.bitrate or 0))


def best(found: Sequence[Option]) -> Option:
    """The sharpest file on offer.

    Every transcode is made from the source upload and cannot show more than it
    did, so a source upload that is at least as large in pixels wins.
    """
    transcodes = [option for option in found if option.kind == TRANSCODE]
    top = _sharpest(transcodes) if transcodes else None
    for source in (option for option in found if option.kind == SOURCE):
        if top is None:
            return source
        if source.width and source.height:
            if (source.long_side, source.short_side) >= (top.long_side, top.short_side):
                return source
        elif source.size and top.size and source.size > _UNREADABLE_MARGIN * top.size:
            return source
    if top is None:
        raise ValueError("this post has no downloadable video")
    return top


def select(found: Sequence[Option], quality: str) -> Option:
    """The option that matches `quality`.

    Raises ValueError when the post does not offer it, so that the caller can
    decide what to do instead of getting a quiet substitute.
    """
    if quality == BEST:
        return best(found)

    transcodes = [option for option in found if option.kind == TRANSCODE]
    if quality == "lowest":
        if not transcodes:
            raise ValueError("this post has no transcodes to choose from")
        return min(transcodes, key=lambda option: (option.bitrate or 0, option.long_side))

    if quality in ("h264", "hevc"):
        # A source upload counts when it is itself in that format.
        pool = [option for option in found if option.codec == quality]
    else:
        wanted = int(quality[:-1])
        pool = [option for option in transcodes if option.resolution_class == wanted]
    if not pool:
        raise ValueError(f"no {quality} file is offered")
    return best(pool)


def is_image_post(detail: dict) -> bool:
    return bool(detail.get("images"))
