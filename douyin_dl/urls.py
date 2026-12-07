"""Reduce the ways people share a Douyin post to an id and a page to open."""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import List, Optional
from urllib.parse import urljoin

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# /video/<id>, /note/<id> (which also covers the legacy /share/video/<id>),
# and the ?modal_id=<id> form used by the Discover and Featured pages.
_ID_IN_PATH = re.compile(r"/(?:video|note)/(\d{10,25})")
_ID_IN_QUERY = re.compile(r"[?&](?:modal_id|item_ids)=(\d{10,25})")
# A share short link, or any douyin.com URL, with the scheme omitted or not.
_LINK = re.compile(
    r"(?:https?://)?(?:"
    r"v\.douyin\.com/[A-Za-z0-9_-]+/?"
    r"|(?:www\.)?(?:ies)?douyin\.com/[^\s\"'<>()\[\]{}，。；！？、）】「」]+"
    r")",
    re.IGNORECASE,
)
# Punctuation that belongs to the sentence around a pasted link, not the link.
_NOT_LINK = ".,;:!?)'\""
_REDIRECTS = (301, 302, 303, 307, 308)


@dataclass
class Target:
    """Where a link leads. `aweme_id` is only unknown when a short link could
    not be followed over plain HTTP; the browser resolves it in that case."""

    source: str
    aweme_id: Optional[str]
    page_url: str


def id_in(url: str) -> Optional[str]:
    match = _ID_IN_PATH.search(url) or _ID_IN_QUERY.search(url)
    return match.group(1) if match else None


def post_url(aweme_id: str, kind: str = "video") -> str:
    return f"https://www.douyin.com/{kind}/{aweme_id}"


def extract_links(text: str) -> List[str]:
    """Every Douyin link in *text*, so pasted share text works as-is."""
    links: List[str] = []
    for match in _LINK.finditer(text):
        link = match.group(0).rstrip(_NOT_LINK)
        if not re.match(r"https?://", link, re.IGNORECASE):
            link = "https://" + link
        if link not in links:
            links.append(link)
    return links


def is_short_link(url: str) -> bool:
    return bool(re.match(r"https?://v\.douyin\.com/", url, re.IGNORECASE))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _location(url: str, timeout: float):
    """One HTTP hop, without following redirects: (status, Location header)."""
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.headers.get("Location")
    except urllib.error.HTTPError as error:
        if error.code in _REDIRECTS:
            return error.code, error.headers.get("Location")
        raise


def _landing(source: str, url: str, aweme_id: str) -> Target:
    kind = "note" if "/note/" in url else "video"
    return Target(source, aweme_id, post_url(aweme_id, kind))


def resolve(link: str, *, timeout: float = 15.0) -> Target:
    """Follow a share link's redirects. If that fails, let the browser do it."""
    aweme_id = id_in(link)
    if aweme_id:
        return _landing(link, link, aweme_id)
    if not is_short_link(link):
        return Target(link, None, link)

    url = link
    try:
        for _ in range(6):
            _, location = _location(url, timeout)
            if not location:
                break
            url = urljoin(url, location)
            aweme_id = id_in(url)
            if aweme_id:
                return _landing(link, url, aweme_id)
    except (urllib.error.URLError, OSError, ValueError):
        pass
    return Target(link, None, link)
