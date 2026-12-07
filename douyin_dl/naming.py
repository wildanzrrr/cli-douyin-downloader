"""Turn a post's title and date into a filename every filesystem accepts."""

from __future__ import annotations

import datetime
import re
from typing import Optional

_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_WHITESPACE = re.compile(r"\s+")
_TITLE_BYTES = 150   # CJK text is 3 bytes per character, and names are capped at 255 bytes


def _cut(text: str, max_bytes: int) -> str:
    return text.encode()[:max_bytes].decode("utf-8", "ignore").rstrip(" ._-")


def title_of(description: Optional[str]) -> str:
    """The part of a post's description worth naming a file after."""
    text = _UNSAFE.sub(" ", description or "")
    text = _WHITESPACE.sub(" ", text).strip()
    # What the author wrote usually comes before a run of hashtags
    # ("#topic#topic"), which would otherwise make the name unreadable.
    before_tags = text.split("#", 1)[0].strip()
    if not before_tags:
        before_tags = _WHITESPACE.sub(" ", text.replace("#", " ")).strip()
    return _cut(before_tags, _TITLE_BYTES) or "douyin"


def file_stem(detail: dict, title: str) -> str:
    created = detail.get("create_time")
    try:
        day = datetime.datetime.fromtimestamp(int(created)).strftime("%Y%m%d")
    except (TypeError, ValueError, OSError, OverflowError):
        day = "00000000"
    return f"{day}_{title}_{detail.get('aweme_id', '')}".rstrip("_")
