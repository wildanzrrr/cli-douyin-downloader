"""Command line interface."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Callable, List, Optional

from . import __version__, naming, quality, urls
from .download import DownloadError, download
from .media import describe
from .session import IMAGE_POST, FetchError, Session

Say = Callable[[str], None]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="douyin-dl",
        description="Download Douyin videos in the best quality they come in.",
        epilog="The best file is usually the uploader's own, which is often HEVC. "
               "Pass --quality h264 for one that every player handles.")
    parser.add_argument("links", nargs="+", metavar="URL",
                        help="a Douyin link, or share text copied straight from the app")
    parser.add_argument("-o", "--output", type=Path, default=Path("downloads"),
                        help="where files are saved (default: ./downloads)")
    parser.add_argument("-q", "--quality", choices=quality.QUALITIES, default=quality.BEST,
                        help="which file to fetch (default: %(default)s)")
    parser.add_argument("--info", action="store_true",
                        help="show what is available for each link and download nothing")
    parser.add_argument("--headed", action="store_true",
                        help="show the browser window, to finish a verification or to log in")
    parser.add_argument("--profile", type=Path, metavar="DIR",
                        help="keep the browser session in DIR instead of using a throwaway one")
    parser.add_argument("--force", action="store_true",
                        help="download again even if the file already exists")
    parser.add_argument("--timeout", type=float, metavar="SECONDS",
                        help="how long to wait for Douyin to hand over a post's data "
                             "(default: 60, or 180 with --headed)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _mb(size: Optional[int]) -> str:
    return f"{size / 1e6:.1f} MB" if size else "size unknown"


def _duration(milliseconds: object) -> str:
    try:
        seconds = float(milliseconds) / 1000   # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if seconds >= 60:
        return f"{int(seconds // 60)} m {int(seconds % 60):02d} s"
    return f"{seconds:.1f} s"


class _ProgressBar:
    """Rewrites a single line while a file downloads; silent when piped."""

    def __init__(self) -> None:
        self._started = time.monotonic()
        self._width = 0
        self._active = sys.stdout.isatty()

    def __call__(self, done: int, total: Optional[int]) -> None:
        if not self._active:
            return
        elapsed = max(time.monotonic() - self._started, 0.001)
        text = f"    {done / 1e6:.1f} MB"
        if total:
            text += f" of {total / 1e6:.1f} MB"
        text += f"  {done / elapsed / 1e6:.1f} MB/s"
        sys.stdout.write("\r" + text.ljust(self._width))
        self._width = max(self._width, len(text))
        sys.stdout.flush()

    def finish(self) -> None:
        if self._active and self._width:
            sys.stdout.write("\n")


def _save_video(detail: dict, found: List[quality.Option], args: argparse.Namespace, say: Say) -> None:
    if args.info:
        say("  Available:")
        for option in found:
            say(f"    {option.label:<52} {_mb(option.size)}")
        return

    fell_back = False
    try:
        chosen = quality.select(found, args.quality)
    except ValueError:
        chosen, fell_back = quality.best(found), True
        say(f"  This post has no {args.quality} file; taking the best available instead.")
    say(f"  Getting the {chosen.label} ({_mb(chosen.size)})")

    # The best file is simply "the video"; anything narrower says which file it is.
    narrower = "" if args.quality == quality.BEST else ("_best" if fell_back else f"_{args.quality}")
    stem = naming.file_stem(detail, naming.title_of(detail.get("desc")))
    dest = args.output / f"{stem}{narrower}.mp4"
    if dest.exists() and dest.stat().st_size and not args.force:
        say(f"  Already saved as {dest}")
        return
    bar = _ProgressBar()
    download(chosen.urls, dest, progress=bar, log=say)
    bar.finish()
    say(f"  Saved {dest} ({_mb(dest.stat().st_size)})")
    facts = describe(dest)
    if facts:
        say(f"  {facts}")


def _one(session: Session, link: str, args: argparse.Namespace, timeout: float, say: Say) -> None:
    say(link)
    target = urls.resolve(link)
    session_kind = "throwaway " if not args.profile else ""
    post = f"Post {target.aweme_id}: " if target.aweme_id else ""
    say(f"  {post}looking it up in a {session_kind}{session.browser_name} session")

    detail = session.detail(target, timeout=timeout, log=say)
    video = detail.get("video") or {}
    author = (detail.get("author") or {}).get("nickname") or "unknown author"
    say(f"  {naming.title_of(detail.get('desc'))}")
    say(f"  by {author}, {_duration(video.get('duration'))}".rstrip(", "))

    if quality.is_image_post(detail):
        raise FetchError(IMAGE_POST)
    found = quality.options(detail)
    for option in found:
        if option.kind == quality.SOURCE:
            quality.inspect(option)
    _save_video(detail, found, args, say)


def run(args: argparse.Namespace, say: Say) -> int:
    links: List[str] = []
    for argument in args.links:
        links.extend(urls.extract_links(argument))
    if not links:
        say("No Douyin link was found in what you gave me.")
        return 2

    args.output.mkdir(parents=True, exist_ok=True)
    timeout = args.timeout if args.timeout is not None else (180.0 if args.headed else 60.0)
    failures = 0
    with Session(headed=args.headed, profile=str(args.profile) if args.profile else None) as session:
        for index, link in enumerate(links):
            if index:
                say("")
            try:
                _one(session, link, args, timeout, say)
            except (FetchError, DownloadError, ValueError) as error:
                failures += 1
                say(f"  Failed: {error}")
    return 1 if failures else 0


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    say: Say = lambda message: print(message, flush=True)   # noqa: E731
    try:
        return run(args, say)
    except KeyboardInterrupt:
        print()
        return 130


if __name__ == "__main__":
    sys.exit(main())
