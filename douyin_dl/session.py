"""Look a post up through a real browser page.

Douyin's web API only answers requests that its page-side security SDK has
signed; anything else gets ``403 Blocked by ArgusSecurityPlugin``, which is why
cookie-only tools stopped working. Rather than re-implement that signature (it
changes without notice), we open the post in a browser and send the API call
from inside the page, so the SDK signs it for us.

The SDK needs a few seconds after the page loads before its signatures are
accepted (earlier ones are refused with ``Sign Invalid``), so asking is a
matter of patience rather than persistence.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from .urls import Target, id_in

DETAIL_PATH = "/aweme/v1/web/aweme/detail/"

_SETTLE = 2.5           # seconds for the page to finish preparing its request signature
_PAGE_BUDGET = 25.0     # seconds before a page whose requests keep being refused is replaced
_RETRY_EVERY = 3.0      # seconds between requests while the page is not ready

_NO_DATA = ("Douyin returned no data for this post. It may have been deleted, be private, "
            "or require login. To log in, retry with --headed --profile ~/.douyin-dl-profile")
IMAGE_POST = "This is an image post, not a video. This version of douyin-dl downloads videos only."

# Sent to the page with `page.evaluate`. The SDK wraps XMLHttpRequest and
# appends the signature parameters the API demands before the request leaves.
_XHR = """
async ({ path, awemeId }) => {
  const query = new URLSearchParams({
    device_platform: "webapp", aid: "6383", channel: "channel_pc_web",
    pc_client_type: "1", version_code: "290100", version_name: "29.1.0",
    cookie_enabled: "true", aweme_id: awemeId,
    browser_language: navigator.language, browser_platform: navigator.platform,
  });
  try {
    return await new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("GET", path + "?" + query.toString(), true);
      xhr.withCredentials = true;
      xhr.timeout = 20000;
      xhr.onload = () => resolve({ status: xhr.status, text: xhr.responseText });
      xhr.onerror = () => reject(new Error("network error"));
      xhr.ontimeout = () => reject(new Error("timed out"));
      xhr.send();
    });
  } catch (error) {
    return { status: 0, error: String(error) };
  }
}
"""

_VERIFICATION_SHOWN = """
() => {
  const markers = ["拖动滑块", "完成验证", "安全验证", "请完成下方验证"];
  for (const node of document.querySelectorAll('[id*="captcha"], [class*="captcha"], [class*="verify"]')) {
    const box = node.getBoundingClientRect();
    if (box.width > 120 && box.height > 60) return true;
  }
  return markers.some((marker) => document.body && document.body.innerText.includes(marker));
}
"""


class FetchError(Exception):
    """Douyin would not hand over the post's data."""


@dataclass
class _Answer:
    """What one request came back with."""

    status: int
    payload: Optional[dict]    # the parsed JSON, when the answer was JSON
    reason: str = ""           # the start of the body, or the error


def _brave_path() -> Optional[str]:
    if sys.platform == "darwin":
        return "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"
    if sys.platform == "win32":
        program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        return os.path.join(program_files, "BraveSoftware", "Brave-Browser", "Application", "brave.exe")
    for candidate in ("/usr/bin/brave-browser", "/usr/bin/brave", "/usr/bin/brave-browser-stable"):
        if os.path.exists(candidate):
            return candidate
    return None


def _why_not(error: Exception) -> str:
    text = str(error)
    first = text.splitlines()[0] if text else error.__class__.__name__
    if "Executable doesn't exist" in text:
        return f"{first} (download one with: {sys.executable} -m playwright install chromium)"
    return first[:160]


class _Browser:
    """A running browser, and whether its session is ours to replace."""

    def __init__(self, playwright, headed: bool, profile: Optional[str]):
        headless = not headed
        brave = _brave_path()
        attempts = [
            ("Chrome", {"channel": "chrome"}),
            ("Edge", {"channel": "msedge"}),
        ]
        if brave:
            attempts.append(("Brave", {"executable_path": brave}))
        attempts.append(("Chromium", {}))

        self._browser = None
        self._context = None
        reasons = []
        for name, options in attempts:
            try:
                if profile:
                    self._context = playwright.chromium.launch_persistent_context(
                        profile, headless=headless, locale="zh-CN", **options)
                else:
                    self._browser = playwright.chromium.launch(headless=headless, **options)
                self.name = name
                return
            except PlaywrightError as error:
                reasons.append(f"  {name}: {_why_not(error)}")
        raise FetchError("No Chromium-based browser could be started.\n" + "\n".join(reasons))

    def new_session(self):
        """A session with no memory of earlier ones (the same one, when the
        caller asked to keep the profile)."""
        if self._browser is None:
            return self._context
        return self._browser.new_context(locale="zh-CN")

    def close(self) -> None:
        if self._browser is None:
            self._context.close()
        else:
            self._browser.close()


def _detail_path(aweme_id: str) -> dict:
    return {"path": DETAIL_PATH, "awemeId": aweme_id}


def _as_json(text: str) -> Optional[dict]:
    if not text.lstrip().startswith("{"):
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _settle(page, own: Dict[str, str], aweme_id: str, until: float) -> None:
    """Wait until `until`, or until the page has fetched the post by itself."""
    while time.monotonic() < until and aweme_id not in own:
        page.wait_for_timeout(250)


def _verdict(payload: Optional[dict], aweme_id: str) -> Tuple[str, Optional[dict]]:
    """What one answer from Douyin amounts to.

    "detail" carries the post's data. "images" means Douyin filed the post away
    as an image post (`filter_reason: images_base`) and answered with an empty
    `aweme_detail`. "empty" is a post that is gone, private, or wants a login.
    "pending" is anything that is not such an answer: a refusal, or no answer.
    """
    if not isinstance(payload, dict) or "aweme_detail" not in payload:
        return "pending", None
    detail = payload["aweme_detail"]
    if isinstance(detail, dict):
        # Data for some other post is no answer to this question.
        if str(detail.get("aweme_id")) == aweme_id:
            return "detail", detail
        return "pending", None
    reason = (payload.get("filter_detail") or {}).get("filter_reason")
    return ("images" if reason == "images_base" else "empty"), None


def _outcome(own_text: Optional[str], last_payload: Optional[dict],
             aweme_id: str) -> Tuple[str, Optional[dict]]:
    """The firmest verdict between the page's own answer and ours."""
    verdicts = [_verdict(payload, aweme_id) for payload in (_as_json(own_text or ""), last_payload)]
    for verdict, detail in verdicts:
        if verdict in ("detail", "images"):
            return verdict, detail
    return ("empty" if any(verdict == "empty" for verdict, _ in verdicts) else "pending"), None


def _refused(answer: _Answer) -> str:
    if answer.status == 403:
        # The server names what was missing; "Sign Invalid" means the page's
        # security SDK had not finished getting ready.
        detail = ""
        if "Sign Invalid" in answer.reason:
            detail = " Its page never finished preparing the request signature."
        elif "ArgusSecurityPlugin" in answer.reason:
            detail = " Its page did not sign the request."
        return ("Douyin refused every request (HTTP 403)." + detail +
                " Its security check probably could not complete in the background;"
                " retry with --headed and finish anything it shows you.")
    if answer.status == 200:
        return "Douyin kept answering with something other than the post's data."
    return (f"Douyin did not answer in time (last HTTP status {answer.status}). "
            "Check your connection and retry.")


class Session:
    """A browser that posts are looked up in. Use it as a context manager.
    Without `profile`, a lookup that runs into trouble starts over with a
    fresh anonymous session; nothing is written to disk and nothing is logged in."""

    def __init__(self, *, headed: bool = False, profile: Optional[str] = None):
        self._headed = headed
        self._profile = profile

    def __enter__(self) -> "Session":
        self._playwright = sync_playwright().start()
        self._browser = _Browser(self._playwright, self._headed, self._profile)
        self._use(self._browser.new_session())
        return self

    def __exit__(self, *exc_info) -> None:
        self._browser.close()
        self._playwright.stop()

    @property
    def browser_name(self) -> str:
        return self._browser.name

    def _use(self, context) -> None:
        self._context = context
        self._user_agent_set = False
        # Images, fonts and the preview video are of no use here and are most
        # of the page's weight.
        self._context.route("**/*", self._lighten)

    def _fresh_session(self) -> None:
        """A new session for the next attempt when the current one is stuck."""
        try:
            self._context.close()
        except PlaywrightError:
            pass
        self._use(self._browser.new_session())

    @staticmethod
    def _lighten(route) -> None:
        if route.request.resource_type in {"image", "media", "font"}:
            route.abort()
        else:
            route.continue_()

    def _new_page(self):
        if not self._user_agent_set:
            # A headless browser says "HeadlessChrome" in its User-Agent.
            # Present the same browser's ordinary name, on the wire and to scripts.
            probe = self._context.new_page()
            user_agent = probe.evaluate("navigator.userAgent")
            probe.close()
            if "HeadlessChrome" in user_agent:
                user_agent = user_agent.replace("HeadlessChrome", "Chrome")
                self._context.set_extra_http_headers({"User-Agent": user_agent})
                self._context.add_init_script(
                    'Object.defineProperty(navigator, "userAgent", {get: () => %s});' % json.dumps(user_agent))
            self._user_agent_set = True
        return self._context.new_page()

    def detail(self, target: Target, *, timeout: float = 60.0,
               log: Callable[[str], None] = lambda message: None) -> dict:
        """The post's `aweme_detail` object."""
        deadline = time.monotonic() + timeout
        while True:
            page = self._new_page()
            try:
                aweme_id, own = self._open(page, target, deadline)
                # A page that cannot get its requests accepted is replaced, unless
                # the window is visible and the user may be solving something in it.
                until = deadline if self._headed else min(time.monotonic() + _PAGE_BUDGET, deadline)
                detail, last = self._ask(page, aweme_id, own, until, log)
            finally:
                try:
                    page.close()
                except PlaywrightError:
                    pass
            if detail is not None:
                return detail
            if time.monotonic() >= deadline:
                raise FetchError(_refused(last))
            log("  Douyin is taking longer than usual; starting over with a fresh page.")
            if not self._profile:
                self._fresh_session()

    def _open(self, page, target: Target, deadline: float) -> Tuple[str, Dict[str, str]]:
        """Load the post's page. Returns its id and a box the page's own
        answer to our question will land in."""
        own: Dict[str, str] = {}
        page.on("response", lambda response: self._keep_own(response, own))
        try:
            page.goto(target.page_url, wait_until="domcontentloaded",
                      timeout=max((deadline - time.monotonic()) * 1000, 1000))
        except PlaywrightTimeoutError:
            if not (target.aweme_id or id_in(page.url)):
                raise FetchError(f"Douyin's page did not finish loading: {target.page_url}") from None

        aweme_id = target.aweme_id or id_in(page.url)
        if not aweme_id:
            where = f" (it ended at {page.url})" if page.url != target.page_url else ""
            raise FetchError(f"{target.source} does not lead to a Douyin post{where}")
        return aweme_id, own

    def _ask(self, page, aweme_id: str, own: Dict[str, str], until: float,
             log: Callable[[str], None]) -> Tuple[Optional[dict], _Answer]:
        """Ask the page for the post until it answers or `until` passes:
        (the detail, or None, and the last answer we got)."""
        last = _Answer(0, None)
        delay = 0.0            # the first request follows the settle at once
        hinted = False
        _settle(page, own, aweme_id, min(time.monotonic() + _SETTLE, until))
        while True:
            outcome, detail = _outcome(own.get(aweme_id), last.payload, aweme_id)
            if outcome == "detail":
                return detail, last
            if outcome == "images":
                raise FetchError(IMAGE_POST)
            if outcome == "empty" and not self._headed:
                # A real answer saying there is no such post: gone, private, or
                # it wants a login this session does not have.
                raise FetchError(_NO_DATA)
            now = time.monotonic()
            if now >= until:
                if outcome == "empty":
                    raise FetchError(_NO_DATA)
                return None, last
            if not hinted and self._headed and self._shown(page):
                log("  Douyin is asking you to complete a verification in the browser window.")
                hinted = True
            _settle(page, own, aweme_id, min(now + delay, until))
            last = self._request(page, aweme_id)
            delay = _RETRY_EVERY

    def _request(self, page, aweme_id: str) -> _Answer:
        try:
            result = page.evaluate(_XHR, _detail_path(aweme_id))
            text = result.get("text", "")
            return _Answer(result.get("status", 0), _as_json(text), text.strip()[:80])
        except PlaywrightError as error:
            return _Answer(0, None, str(error).splitlines()[0][:80])

    @staticmethod
    def _shown(page) -> bool:
        try:
            return bool(page.evaluate(_VERIFICATION_SHOWN))
        except PlaywrightError:
            return False

    @staticmethod
    def _keep_own(response, own: Dict[str, str]) -> None:
        if DETAIL_PATH not in response.url or response.status != 200:
            return
        aweme_id = parse_qs(urlparse(response.url).query).get("aweme_id", [None])[0]
        if not aweme_id or aweme_id in own:
            return
        try:
            own[aweme_id] = response.text()
        except PlaywrightError:
            pass
