"""The official race emblems from Blizzard's site (copilot/official_emblems.py: one button lets the
user agree to download and use them; nothing of them is in the repository) and
`copilot images download`. No network: every test brings its own fetch, and the real one fails
the test (`no_network`). The page here is made up (no real asset ids or pictures)."""

from __future__ import annotations

import io
import sys
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from copilot import main as cli
from copilot import official_emblems
from copilot.images import Picture, read_png
from copilot.official_emblems import (
    OFFICIAL_PAGE,
    EmblemError,
    download,
    emblem_urls,
    fetch_url,
    official_host,
    png_url,
    write_atomic,
)

HOST = "https://blz-contentstack-images.akamaized.net/v3/assets/bltTEST"
TERRAN = f"{HOST}/blt1/aaa/terran_icon_default.webp"
PROTOSS = f"{HOST}/blt2/bbb/protoss_icon_default.webp"
ZERG = f"{HOST}/blt3/ccc/zerg_icon_default.webp"
# what the page holds around the three: the hover and active pictures first, a foreign host's
# copy of protoss before the real one, plain http, a look-alike host, a user in the address;
# terran with a query of its own, zerg in a JSON string with escaped slashes
PAGE = f"""<html><head><link rel="preload" href="{HOST}/blt9/x/terran_icon_hover.webp"></head>
<body>
<img src="{HOST}/blt8/y/terran_icon_active.webp" alt="">
<img srcset="{TERRAN}?width=64 1x, {HOST}/blt7/z/terran_icon_hover.webp 2x">
<img src="https://cdn.example.com/mirror/protoss_icon_default.webp">
<img src="http://blz-contentstack-images.akamaized.net/v3/plain/protoss_icon_default.webp">
<img src="https://blz-contentstack-images.akamaized.net.example.com/v3/protoss_icon_default.webp">
<img src="https://blz-contentstack-images.akamaized.net@example.com/v3/zerg_icon_default.webp">
<div style="background: url({PROTOSS})"></div>
<img src="{HOST}/blt6/w/zerg_icon_hover.webp">
<script>window.__DATA__ = {{"icon":"{ZERG.replace("/", "\\/")}","n":1}}</script>
</body></html>"""


def png(width: int = 256, color: int = 0) -> bytes:
    return Picture(width, width, bytes([color, 90, 200, 255]) * (width * width)).png()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real fetch fails the test: a test that forgot its own would reach Blizzard's site."""

    def refuse(url: str, timeout: float = 0) -> bytes:
        pytest.fail(f"a test must not use the network: {url}")

    monkeypatch.setattr(official_emblems, "fetch_url", refuse)


class Site:
    """A stub of Blizzard's page and image host: what each address answers, what was asked."""

    def __init__(self, page: str = PAGE, **pictures: bytes | Exception) -> None:
        self.answers: dict[str, bytes | Exception] = {OFFICIAL_PAGE: page.encode("utf-8")}
        for race, url in (("terran", TERRAN), ("protoss", PROTOSS), ("zerg", ZERG)):
            self.answers[png_url(url)] = pictures.get(race, png(color=len(race)))
        self.asked: list[tuple[str, float]] = []

    def __call__(self, url: str, timeout: float) -> bytes:
        self.asked.append((url, timeout))
        answer = self.answers.get(url)
        if answer is None:
            pytest.fail(f"not an address of the page: {url}")
        if isinstance(answer, Exception):
            raise answer
        return answer

    def urls(self) -> list[str]:
        return [url for url, _ in self.asked]


def files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


# ---------------------------------------------------------------- finding the emblems


def test_the_three_emblems_are_found_on_the_page() -> None:
    """Only <race>_icon_default.webp, only on Blizzard's image host: not hover or active, not
    the foreign copy, plain http, the look-alike host or an address with a user in it; a query
    of the page's own dropped when the PNG is asked for; JSON's \\/ read as /."""
    found = emblem_urls(PAGE)
    assert found == {"terran": TERRAN, "protoss": PROTOSS, "zerg": ZERG}
    assert png_url(f"{TERRAN}?width=64") == f"{TERRAN}?format=png&width=256"


def test_only_blizzards_image_host() -> None:
    assert official_host(TERRAN)
    for url in (
        "https://cdn.example.com/protoss_icon_default.webp",
        "http://blz-contentstack-images.akamaized.net/v3/a.webp",
        "https://blz-contentstack-images.akamaized.net.example.com/a.webp",
        "https://blz-contentstack-images.akamaized.net@example.com/a.webp",
        "https://blz-contentstack-images.akamaized.net:8443/a.webp",
        "https://user@blz-contentstack-images.akamaized.net/a.webp",
    ):
        assert not official_host(url), url
    only_foreign = '<img src="https://cdn.example.com/x/terran_icon_default.webp">'
    assert emblem_urls(only_foreign) == {}


# ---------------------------------------------------------------- downloading


def test_a_download_writes_the_three_pngs(tmp_path: Path) -> None:
    """The page, then each emblem as a PNG 256 wide; each written as images/<race>.png, read
    back by copilot/images.py; no part file left."""
    site = Site()
    folder = tmp_path / "images"
    done = download(folder, fetch=site)
    assert site.urls() == [
        OFFICIAL_PAGE,
        f"{TERRAN}?format=png&width=256",
        f"{PROTOSS}?format=png&width=256",
        f"{ZERG}?format=png&width=256",
    ]
    assert all(timeout == official_emblems.TIMEOUT_S for _, timeout in site.asked)
    assert done.written == [folder / f"{r}.png" for r in ("terran", "protoss", "zerg")]
    assert done.kept == []
    assert files(folder) == ["protoss.png", "terran.png", "zerg.png"]
    for path in done.written:
        assert read_png(path.read_bytes()).width == 256


def test_a_page_without_an_emblem_means_the_site_changed(tmp_path: Path) -> None:
    """No zerg default on Blizzard's host (only its hover, and a foreign copy): the site
    changed; no picture is asked for and nothing is written."""
    page = PAGE.replace(ZERG.replace("/", "\\/"), "https://cdn.example.com/zerg_icon_default.webp")
    site = Site(page)
    folder = tmp_path / "images"
    with pytest.raises(EmblemError) as error:
        download(folder, fetch=site)
    assert error.value.kind == "site_changed" and error.value.detail == "zerg"
    assert "Blizzard's site has changed" in str(error.value)
    assert site.urls() == [OFFICIAL_PAGE]
    assert files(folder) == []


@pytest.mark.parametrize(
    ("raised", "detail"),
    [
        (urllib.error.URLError("timed out"), "timed out"),
        (
            urllib.error.HTTPError(OFFICIAL_PAGE, 403, "Forbidden", {}, None),  # type: ignore[arg-type]
            "HTTP 403 Forbidden",
        ),
        (TimeoutError("The read operation timed out"), "The read operation timed out"),
    ],
)
def test_a_page_that_does_not_come(raised: Exception, detail: str, tmp_path: Path) -> None:
    site = Site()
    site.answers[OFFICIAL_PAGE] = raised
    with pytest.raises(EmblemError) as error:
        download(tmp_path / "images", fetch=site)
    assert (error.value.kind, error.value.detail) == ("unreachable", detail)
    assert not (tmp_path / "images").exists()


@pytest.mark.parametrize(
    "answer",
    [
        b"RIFF\x00\x00\x00\x00WEBPVP8 ",  # the image host ignored format=png
        b"<html>Access denied</html>",
        b"",
        png()[:60],  # a PNG cut short
    ],
    ids=["webp", "html", "empty", "cut"],
)
def test_a_picture_that_is_not_a_readable_png_writes_nothing(answer: bytes, tmp_path: Path) -> None:
    """zerg's answer is bad: not even terran and protoss (good, fetched before it) are
    written."""
    site = Site(zerg=answer)
    folder = tmp_path / "images"
    with pytest.raises(EmblemError) as error:
        download(folder, fetch=site)
    assert error.value.kind == "bad_image" and "zerg" in str(error.value)
    assert len(site.asked) == 4
    assert files(folder) == []


def test_pictures_already_there_are_kept_unless_overwrite(tmp_path: Path) -> None:
    folder = tmp_path / "images"
    folder.mkdir()
    own = png(64, color=7)
    (folder / "terran.png").write_bytes(own)
    site = Site()
    done = download(folder, fetch=site)
    assert (folder / "terran.png").read_bytes() == own  # kept
    assert done.kept == [folder / "terran.png"]
    assert done.written == [folder / "protoss.png", folder / "zerg.png"]
    assert TERRAN not in " ".join(site.urls())  # not even asked for
    again = Site()
    nothing = download(folder, fetch=again)  # all three there: nothing fetched at all
    assert again.asked == [] and nothing.written == [] and len(nothing.kept) == 3
    replaced = download(folder, overwrite=True, fetch=Site())
    assert len(replaced.written) == 3 and replaced.kept == []
    assert (folder / "terran.png").read_bytes() != own
    assert read_png((folder / "terran.png").read_bytes()).width == 256


def test_a_failed_write_leaves_no_part_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The picture is written beside it and moved over it: when the move fails the part file
    goes and the picture that was there stays as it was."""
    folder = tmp_path / "images"
    folder.mkdir()
    own = png(64, color=7)
    (folder / "terran.png").write_bytes(own)

    def no_replace(src: Any, dst: Any) -> None:
        raise PermissionError(13, "in use", str(dst))

    real_replace = official_emblems.os.replace
    monkeypatch.setattr(official_emblems.os, "replace", no_replace)
    with pytest.raises(EmblemError) as error:
        download(folder, overwrite=True, fetch=Site())
    assert error.value.kind == "write"
    assert files(folder) == ["terran.png"] and (folder / "terran.png").read_bytes() == own
    with pytest.raises(PermissionError):
        write_atomic(folder / "zerg.png", png())
    assert files(folder) == ["terran.png"]
    monkeypatch.setattr(official_emblems.os, "replace", real_replace)
    write_atomic(folder / "zerg.png", png())
    assert files(folder) == ["terran.png", "zerg.png"]


# ---------------------------------------------------------------- the request itself


class FakeResponse(io.BytesIO):
    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def test_the_request_is_a_plain_https_get(monkeypatch: pytest.MonkeyPatch) -> None:
    """A user agent and nothing about the user (no cookie, no referrer); https only; a body
    bigger than MAX_BYTES is refused. The real fetch_url (imported before no_network replaced
    the module's), with a fake opener: still no network."""
    sent: list[tuple[Any, float]] = []

    def opener(body: bytes) -> Callable[..., FakeResponse]:
        def send(request: Any, timeout: float) -> FakeResponse:
            sent.append((request, timeout))
            return FakeResponse(body)

        return send

    assert fetch_url(OFFICIAL_PAGE, 15.0, opener=opener(b"<html>")) == b"<html>"
    ((request, timeout),) = sent
    assert request.full_url == OFFICIAL_PAGE and request.get_method() == "GET"
    assert timeout == 15.0 and request.data is None
    headers = {k.lower(): v for k, v in request.header_items()}
    assert set(headers) == {"user-agent", "accept"}
    assert headers["user-agent"] == official_emblems.USER_AGENT
    with pytest.raises(urllib.error.URLError, match="not https"):
        fetch_url("http://starcraft2.blizzard.com/", 15.0, opener=opener(b""))
    monkeypatch.setattr(official_emblems, "MAX_BYTES", 4)
    with pytest.raises(urllib.error.URLError, match="more than 4 bytes"):
        fetch_url(OFFICIAL_PAGE, 15.0, opener=opener(b"12345"))


# ---------------------------------------------------------------- copilot images download


@pytest.fixture
def images_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The command's images/: the test's own, never the repo's."""
    folder = tmp_path / "images"
    monkeypatch.setattr(official_emblems, "IMAGES_DIR", folder)
    return folder


def typed(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))


@pytest.mark.parametrize("answer", ["no\n", "y\n", "\n", ""], ids=["no", "y", "enter", "eof"])
def test_the_command_downloads_nothing_without_yes(
    answer: str, images_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """The notice, then "Type yes"; anything but yes (end of input too): exit 1, nothing asked
    of the network (no_network), nothing written."""
    typed(monkeypatch, answer)
    assert cli.main(["images", "download"]) == 1
    out = capsys.readouterr().out
    assert "Blizzard Entertainment's art and trademarks" in out
    assert OFFICIAL_PAGE in out and str(images_dir) in out
    assert "to download: terran.png, protoss.png, zerg.png" in out
    assert "Type yes to download them:" in out
    assert "not downloaded" in out
    assert not images_dir.exists()


def test_the_command_downloads_after_yes(
    images_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    site = Site()
    monkeypatch.setattr(official_emblems, "fetch_url", site)
    typed(monkeypatch, " YES \n")
    assert cli.main(["images", "download"]) == 0
    out = capsys.readouterr().out
    assert files(images_dir) == ["protoss.png", "terran.png", "zerg.png"]
    assert f"saved {images_dir / 'terran.png'} (256 px wide," in out
    assert len(site.asked) == 4


def test_the_command_with_yes_and_overwrite(
    images_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """--yes: no question (stdin is not read); all three there: nothing to do (exit 0, no
    request) unless --overwrite, which says what it replaces."""
    images_dir.mkdir()
    for race in ("terran", "protoss", "zerg"):
        (images_dir / f"{race}.png").write_bytes(png(64, color=7))
    monkeypatch.setattr(sys, "stdin", None)  # reading it would fail
    assert cli.main(["images", "download"]) == 0
    assert "--overwrite downloads them again" in capsys.readouterr().out
    site = Site()
    monkeypatch.setattr(official_emblems, "fetch_url", site)
    assert cli.main(["images", "download", "--overwrite", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "(replacing terran.png, protoss.png, zerg.png)" in out
    assert "Type yes" not in out
    assert read_png((images_dir / "zerg.png").read_bytes()).width == 256


def test_the_command_says_why_it_failed(
    images_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    site = Site(page="<html>a new site</html>")
    monkeypatch.setattr(official_emblems, "fetch_url", site)
    assert cli.main(["images", "download", "--yes"]) == 1
    captured = capsys.readouterr()
    assert "not downloaded: Blizzard's site has changed" in captured.err
    assert f"save the pictures yourself as PNG in {images_dir}" in captured.out
    assert not images_dir.exists()
