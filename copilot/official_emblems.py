"""The official race emblems, downloaded from Blizzard's site when the user asks (Steven,
2026-12-04: "I like this icon can we make it as default? if not, or one button to let user agree
to download and use it, we don't hardcode").

They cannot ship with the repo: they are Blizzard's art and trademarks (removed for the
open-source release, 2026-11-30). So the repo holds no picture and no picture address, only the
official page's (OFFICIAL_PAGE). At the user's request (`copilot images download`, or the start
window's offer under the race cards, copilot/gui.py) this:

  1. reads the page (one GET, no cookies, nothing about the user in it),
  2. finds each race's `<race>_icon_default.webp` on it (not the _hover / _active ones), only on
     Blizzard's image host (ASSET_HOST): the asset ids change when Blizzard updates the site, so
     they are found at that moment, never kept,
  3. asks the image host for each as a PNG 256 wide (PNG_QUERY: the window reads PNG only),
  4. checks each is a PNG copilot/images.py reads, all of them before writing any,
  5. writes images/<race>.png beside it first and then moves it over (no half-written file).

A picture that is already there is kept unless `overwrite`. Random has no official emblem: its
card keeps the drawn "?". Nothing runs unless asked, and nothing is sent anywhere else.

The network call blocks: it runs on the command line or on the window's worker thread, never in
a game (rule 5 is about on_step). `fetch_url` is the one way out to the network; tests pass
their own `fetch` (or replace fetch_url).
"""

from __future__ import annotations

import contextlib
import http.client
import os
import re
import struct
import sys
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from copilot.config import RACE_NAMES
from copilot.images import IMAGES_DIR, PNG_SIGNATURE, race_file, read_png

OFFICIAL_PAGE = "https://starcraft2.blizzard.com/en-us/"
ASSET_HOST = "blz-contentstack-images.akamaized.net"  # where the page's pictures are
PNG_QUERY = "format=png&width=256"  # the image host converts: a PNG 256 pixels wide
TIMEOUT_S = 15.0
# the most read of the page or one picture (2026-12-04: the page 63 KB, the pictures 16-32 KB)
MAX_BYTES = 8 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; sc2-copilot)"
OFFICIAL_RACES = RACE_NAMES  # terran, protoss, zerg: random has none
PART_SUFFIX = ".part"  # a picture being written, moved over images/<race>.png when complete
YES = "yes"

# a picture's address ending in <race>_icon_default.webp (any host: the host is checked after)
EMBLEM_URL = re.compile(
    r"https?://[^\s\"'<>()\\]+?/(?P<race>terran|protoss|zerg)_icon_default\.webp", re.IGNORECASE
)
# what a request that did not come back raises (a refused connection, a timeout, an HTTP error,
# a connection cut halfway)
NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError)

Fetch = Callable[[str, float], bytes]  # (url, timeout in seconds) -> the body


class EmblemError(Exception):
    """Why the emblems were not downloaded. `kind`: "unreachable" (the page or a picture did not
    come), "site_changed" (the page has no emblem on Blizzard's image host), "bad_image" (not a
    PNG the window reads), "write" (images/ could not be written). `detail`: a few words for
    the window's message (the error, the races not found)."""

    def __init__(self, kind: str, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.kind, self.detail = kind, detail


@dataclass
class Downloaded:
    """What a download did: the pictures written, and those kept (already there)."""

    written: list[Path] = field(default_factory=list)
    kept: list[Path] = field(default_factory=list)


def fetch_url(
    url: str, timeout: float = TIMEOUT_S, opener: Callable[..., Any] | None = None
) -> bytes:
    """The body of an https GET, at most MAX_BYTES; one of NETWORK_ERRORS when it does not come.
    A plain request: a user agent, no cookies, no referrer. `opener`: urllib's own unless a test
    passes one."""
    if urlsplit(url).scheme != "https":
        raise urllib.error.URLError(f"not https: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    send = opener or urllib.request.urlopen
    with send(request, timeout=timeout) as response:
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise urllib.error.URLError(f"more than {MAX_BYTES} bytes")
    return bytes(body)


def official_host(url: str) -> bool:
    """An https address on Blizzard's image host, no user or port in it."""
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc.lower() == ASSET_HOST


def emblem_urls(page: str) -> dict[str, str]:
    """{race: its <race>_icon_default.webp address} for the races found on the page, the first
    one on Blizzard's image host (an address elsewhere is never taken). JSON's escaped slashes
    are read as slashes."""
    text = page.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/")
    found: dict[str, str] = {}
    for match in EMBLEM_URL.finditer(text):
        race, url = match.group("race").lower(), match.group(0)
        if race not in found and official_host(url):
            found[race] = url
    return found


def png_url(url: str) -> str:
    """The picture's address asking the image host for a PNG (PNG_QUERY), any query dropped."""
    return f"{url.split('?', 1)[0]}?{PNG_QUERY}"


def check_png(data: bytes, race: str) -> int:
    """The picture's width; EmblemError("bad_image") unless it is a PNG copilot/images.py reads."""
    if not data.startswith(PNG_SIGNATURE):
        what = "an empty answer" if not data else f"it starts with {data[:8]!r}"
        raise EmblemError("bad_image", f"the {race} emblem is not a PNG ({what})", "not a PNG")
    try:
        picture = read_png(data)
    except (ValueError, zlib.error, IndexError, struct.error) as e:
        raise EmblemError("bad_image", f"the {race} emblem cannot be read: {e}", str(e)) from e
    return picture.width


def write_atomic(path: Path, data: bytes) -> None:
    """`data` in `path`, written beside it first and moved over it: never half a picture, and
    no part file left when it fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + PART_SUFFIX)
    try:
        part.write_bytes(data)
        os.replace(part, path)
    except OSError:
        with contextlib.suppress(OSError):
            part.unlink()
        raise


def missing(folder: Path, races: Iterable[str] = OFFICIAL_RACES) -> list[str]:
    """The races with no folder/<race>.png yet."""
    return [race for race in races if not race_file(race, folder).exists()]


def download(
    folder: Path | None = None,
    *,
    overwrite: bool = False,
    races: Sequence[str] = OFFICIAL_RACES,
    fetch: Fetch | None = None,
    page: str = OFFICIAL_PAGE,
) -> Downloaded:
    """The official emblems of `races` into folder/<race>.png (default: images/; see the
    module's doc). A picture already there is kept unless `overwrite`; with nothing to download
    nothing is fetched. Every picture is fetched and checked before any is written.
    EmblemError says why not."""
    folder = IMAGES_DIR if folder is None else folder
    get = fetch or fetch_url
    done = Downloaded()
    wanted = [r for r in races if overwrite or not race_file(r, folder).exists()]
    done.kept = [race_file(r, folder) for r in races if r not in wanted]
    if not wanted:
        return done
    try:
        html = get(page, TIMEOUT_S).decode("utf-8", errors="replace")
    except NETWORK_ERRORS as e:
        why = _reason(e)
        raise EmblemError("unreachable", f"could not read {page}: {why}", why) from e
    urls = emblem_urls(html)
    lost = [r for r in wanted if r not in urls]
    if lost:
        names = ", ".join(lost)
        raise EmblemError(
            "site_changed",
            f"Blizzard's site has changed: no {names} emblem on {page} (looked for "
            f"<race>_icon_default.webp on {ASSET_HOST})",
            names,
        )
    pictures: dict[str, bytes] = {}
    for race in wanted:
        try:
            data = get(png_url(urls[race]), TIMEOUT_S)
        except NETWORK_ERRORS as e:
            why = _reason(e)
            raise EmblemError(
                "unreachable", f"could not download the {race} emblem: {why}", why
            ) from e
        check_png(data, race)
        pictures[race] = data
    for race, data in pictures.items():
        path = race_file(race, folder)
        try:
            write_atomic(path, data)
        except OSError as e:
            raise EmblemError("write", f"could not write {path}: {e}", str(e)) from e
        done.written.append(path)
    return done


def _reason(error: BaseException) -> str:
    """A failed request in a few words: its HTTP status, or why it did not connect."""
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code} {error.reason}"
    if isinstance(error, urllib.error.URLError):
        return str(error.reason)
    return str(error) or type(error).__name__


# ---------------------------------------------------------------- copilot images download


def command(
    *,
    overwrite: bool = False,
    yes: bool = False,
    folder: Path | None = None,
    ask: Callable[[str], str] = input,
    fetch: Fetch | None = None,
) -> int:
    """`copilot images download [--overwrite] [--yes]`: the notice (config/ui.en.yaml's
    official_notice, the window's too), then the download once the user types yes (`--yes`:
    without asking, for scripts). 0: downloaded, or nothing to do; 1: not agreed, or it failed
    (docs/usage.md, Exit codes)."""
    from copilot.ui_text import ui_words

    folder = IMAGES_DIR if folder is None else folder
    names = ", ".join(f"{r}.png" for r in OFFICIAL_RACES)
    need = list(OFFICIAL_RACES) if overwrite else missing(folder)
    if not need:
        print(f"{folder} already has {names}; --overwrite downloads them again")
        return 0
    print(ui_words("en")("official_notice", site=OFFICIAL_PAGE, folder=folder))
    replaced = [r for r in need if race_file(r, folder).exists()]
    print(
        f"\nto download: {', '.join(f'{r}.png' for r in need)}"
        + (f" (replacing {', '.join(f'{r}.png' for r in replaced)})" if replaced else "")
    )
    if not yes:
        try:
            answer = ask(f"Type {YES} to download them: ")
        except EOFError:
            answer = ""
        if answer.strip().lower() != YES:
            print(f"not downloaded (only {YES} agrees; nothing was sent)")
            return 1
    try:
        done = download(folder, overwrite=overwrite, fetch=fetch)
    except EmblemError as e:
        print(f"not downloaded: {e}", file=sys.stderr)
        print(f"you can save the pictures yourself as PNG in {folder}: {OFFICIAL_PAGE}")
        return 1
    for path in done.written:
        width = read_png(path.read_bytes()).width
        print(f"saved {path} ({width} px wide, {path.stat().st_size} bytes)")
    for path in done.kept:
        print(f"kept {path} (already there)")
    print("the start window shows them on the race cards (EMBLEMS: pictures); reopen it if open")
    return 0
