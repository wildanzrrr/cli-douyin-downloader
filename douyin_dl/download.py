"""Fetch a media file over plain HTTP: resumable, with mirrors and retries.

Once a file's address is known it needs no browser and no cookies, so this is
plain `urllib`.
"""

from __future__ import annotations

import http.client
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
_HEADERS = {"User-Agent": UA, "Referer": "https://www.douyin.com/", "Accept": "*/*"}
_CHUNK = 256 * 1024

# Called as progress(bytes_so_far, total_bytes_or_None) while a file downloads.
Progress = Callable[[int, Optional[int]], None]


class DownloadError(Exception):
    """The file could not be retrieved intact."""


def _number(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if int(value) >= 0 else None
    except (TypeError, ValueError):
        return None


def _total_of(content_range: Optional[str]) -> Optional[int]:
    """The full size in a `Content-Range` header such as `bytes 100-999/7750167`."""
    if content_range and "/" in content_range:
        return _number(content_range.rsplit("/", 1)[1])
    return None


def _open(url: str, timeout: float, headers: dict):
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout)
    except urllib.error.HTTPError as error:
        error.close()     # it holds the connection open until someone does
        raise


def size_of(url: str, *, timeout: float = 15.0) -> Optional[int]:
    """Length in bytes as the server reports it, following redirects."""
    headers = {**_HEADERS, "Range": "bytes=0-0"}
    with _open(url, timeout, headers) as response:
        return _total_of(response.headers.get("Content-Range")) or _number(
            response.headers.get("Content-Length"))


def range_get(url: str, first: int, last: int, timeout: float) -> Tuple[bytes, Optional[int], str]:
    """Bytes `first` through `last` of the media at `url`, its full size, and
    the address it was finally read from (useful when `url` redirects)."""
    headers = {**_HEADERS, "Range": f"bytes={first}-{last}"}
    with _open(url, timeout, headers) as response:
        if response.status != 206:
            raise DownloadError(f"the server would not send part of the file (HTTP {response.status})")
        return response.read(), _total_of(response.headers.get("Content-Range")), response.geturl()


def download(urls: Sequence[str], dest: Path, *, timeout: float = 30.0, retries: int = 3,
             progress: Optional[Progress] = None,
             log: Callable[[str], None] = lambda message: None) -> int:
    """Fetch the first of `urls` that answers to `dest`, through a `.part` file
    so that an interrupted run resumes rather than starts over. Returns bytes."""
    part = dest.with_name(dest.name + ".part")
    failure: Exception = DownloadError("no address given")
    for attempt in range(retries):
        try:
            return _fetch(urls[attempt % len(urls)], part, dest, timeout, progress, log)
        except (DownloadError, urllib.error.URLError, OSError, ValueError,
                http.client.HTTPException) as caught:
            failure = caught
            if attempt + 1 < retries:
                log(f"  Download interrupted ({caught}); resuming")
                time.sleep(1.5 * (attempt + 1))
    raise DownloadError(str(failure)) from failure


def _fetch(url: str, part: Path, dest: Path, timeout: float, progress: Optional[Progress],
           log: Callable[[str], None]) -> int:
    done = part.stat().st_size if part.exists() else 0
    headers = dict(_HEADERS)
    if done:
        headers["Range"] = f"bytes={done}-"
        log(f"  Resuming from {done / 1e6:.1f} MB")
    try:
        response = _open(url, timeout, headers)
    except urllib.error.HTTPError as error:
        if error.code == 416 and done:
            part.replace(dest)          # the `.part` file was already complete
            return done
        raise DownloadError(f"HTTP {error.code} from the file server") from error

    with response:
        if response.status == 206:
            mode, total = "ab", _total_of(response.headers.get("Content-Range"))
        elif response.status == 200:
            if done:
                log("  The server would not let the download resume; starting over.")
            done = 0
            mode, total = "wb", _number(response.headers.get("Content-Length"))
        else:
            raise DownloadError(f"unexpected HTTP {response.status} from the file server")
        if response.headers.get_content_type().startswith("text/"):
            raise DownloadError(f"the server sent {response.headers.get('Content-Type')} instead of media")

        with open(part, mode) as handle:
            while True:
                chunk = response.read(_CHUNK)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
            handle.flush()
            os.fsync(handle.fileno())

    if total is not None and done != total:
        raise DownloadError(f"the connection closed early ({done} of {total} bytes)")
    part.replace(dest)
    return done
