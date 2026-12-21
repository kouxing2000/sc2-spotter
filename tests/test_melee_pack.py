"""`copilot maps get-melee` (copilot/melee_pack.py): Blizzard's Melee map pack into
<StarCraft II>/Maps/Melee after the license is accepted. No network: every test brings its own
fetch, and the real one fails the test (`no_network`). The zips are made here; one is encrypted
the way Blizzard's is (traditional PKWARE encryption, which zipfile reads but cannot write), so
the password is really checked. The StarCraft II folders are the test's own."""

from __future__ import annotations

import io
import struct
import sys
import urllib.error
import zipfile
import zlib
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pytest

from copilot import main as cli
from copilot import melee_pack, preflight
from copilot.melee_pack import PART, Installed, PackError, fetch_pack, install, read_maps

PASSWORD = preflight.MAP_PACK_PASSWORD.encode("ascii")
NAMES = ("Simple64", "Flat32", "Empty128")


def a_map(name: str) -> bytes:
    """A stand-in .SC2Map: an MPQ header and the name."""
    return b"MPQ\x1a" + name.encode("ascii") * 20


def plain_zip(entries: Iterable[tuple[str, bytes]]) -> bytes:
    """A zip without a password (zipfile ignores `pwd` for such files)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in entries:
            z.writestr(name, body)
    return out.getvalue()


def pack(folder: str = "Melee/", names: Iterable[str] = NAMES) -> bytes:
    """A pack laid out like Blizzard's: a folder entry, then each map in it."""
    entries = [(folder, b"")] if folder else []
    entries += [(f"{folder}{n}.SC2Map", a_map(n)) for n in names]
    return plain_zip(entries)


class ZipCrypto:
    """The traditional PKWARE cipher (APPNOTE.TXT 6.1), to encrypt as Blizzard's zip is."""

    def __init__(self, password: bytes) -> None:
        self.keys = [0x12345678, 0x23456789, 0x34567890]
        for byte in password:
            self.update(byte)

    @staticmethod
    def crc(value: int, byte: int) -> int:
        return zlib.crc32(bytes([byte]), value ^ 0xFFFFFFFF) ^ 0xFFFFFFFF

    def update(self, byte: int) -> None:
        k = self.keys
        k[0] = self.crc(k[0], byte)
        k[1] = ((k[1] + (k[0] & 0xFF)) * 134775813 + 1) & 0xFFFFFFFF
        k[2] = self.crc(k[2], k[1] >> 24)

    def encrypt(self, data: bytes) -> bytes:
        out = bytearray()
        for byte in data:
            temp = (self.keys[2] | 2) & 0xFFFF
            out.append(byte ^ (((temp * (temp ^ 1)) >> 8) & 0xFF))
            self.update(byte)
        return bytes(out)


def encrypted_zip(entries: Iterable[tuple[str, bytes]], password: bytes = PASSWORD) -> bytes:
    """A zip of stored files, each encrypted with `password` (flag bit 0)."""
    body, central = bytearray(), bytearray()
    count = 0
    for name, data in entries:
        raw_name = name.encode("ascii")
        crc = zlib.crc32(data)
        header = bytes(range(11)) + bytes([crc >> 24])  # the last byte: the check byte
        secret = ZipCrypto(password).encrypt(header + data)
        fields = (20, 1, 0, 0, 0x21, crc, len(secret), len(data), len(raw_name), 0)
        offset = len(body)
        body += struct.pack("<IHHHHHIIIHH", 0x04034B50, *fields) + raw_name + secret
        central += struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, *fields, 0, 0, 0, 0, offset)
        central += raw_name
        count += 1
    end = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, count, count, len(central), len(body), 0)
    return bytes(body + central + end)


class Server:
    """A fetch that answers one zip (or raises), and counts the calls."""

    def __init__(self, answer: bytes | Exception) -> None:
        self.answer = answer
        self.asked: list[str] = []

    def __call__(self, url: str, progress: Callable[[int, int | None], None]) -> bytes:
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        progress(len(self.answer), len(self.answer))
        return self.answer


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real download fails the test: a test that forgot its own would reach Blizzard."""

    def refuse(url: str, progress: Any = None, **kw: Any) -> bytes:
        pytest.fail(f"a test must not use the network: {url}")

    monkeypatch.setattr(melee_pack, "fetch_pack", refuse)


@pytest.fixture
def sc2(tmp_path: Path) -> Path:
    """A StarCraft II folder of the test's own (Versions, no Maps yet); returns its Maps."""
    root = tmp_path / "StarCraft II"
    (root / "Versions").mkdir(parents=True)
    return root / "Maps"


def listing(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


# ---------------------------------------------------------------- the zip


def test_blizzards_layout_goes_into_maps_melee(sc2: Path) -> None:
    server = Server(encrypted_zip([(f"Melee/{n}.SC2Map", a_map(n)) for n in NAMES]))
    done = install(sc2, fetch=server)
    target = sc2 / "Melee"
    assert done == Installed(target, sorted(target / f"{n}.SC2Map" for n in NAMES))
    assert listing(sc2) == ["Melee"]  # no part folder left
    assert listing(target) == sorted(f"{n}.SC2Map" for n in NAMES)
    assert (target / "Simple64.SC2Map").read_bytes() == a_map("Simple64")
    assert server.asked == [preflight.MAP_PACK_URL]
    assert preflight.find_map(sc2, "Simple64") == target / "Simple64.SC2Map"


def test_a_wrong_password_writes_nothing(sc2: Path) -> None:
    data = encrypted_zip([("Melee/Simple64.SC2Map", a_map("Simple64"))], b"not-the-password")
    with pytest.raises(PackError, match="Bad password"):
        install(sc2, fetch=Server(data))
    assert listing(sc2) == []  # every file is read before any is written


@pytest.mark.parametrize(
    "folder", ["Melee/", "Melee/Melee/", "", "maps/pack/"], ids=["blizzard", "twice", "top", "deep"]
)
def test_the_folder_with_simple64_is_the_pack_whatever_its_name(sc2: Path, folder: str) -> None:
    install(sc2, fetch=Server(pack(folder)))
    assert listing(sc2 / "Melee") == sorted(f"{n}.SC2Map" for n in NAMES)


def test_only_plain_files_beside_simple64_are_taken() -> None:
    """Nothing from another folder, nothing that climbs out, no hidden file."""
    data = plain_zip(
        [
            ("Melee/Simple64.SC2Map", a_map("Simple64")),
            ("Melee/Sub/Deep.SC2Map", a_map("Deep")),
            ("Melee/../Evil.SC2Map", a_map("Evil")),
            ("Other/Flat32.SC2Map", a_map("Flat32")),
            ("Melee/.hidden", b"x"),
            ("Melee/notes.txt", b"hello"),
        ]
    )
    assert sorted(read_maps(data, PASSWORD)) == ["Simple64.SC2Map", "notes.txt"]


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"<html>not a zip</html>", "not a zip"),
        (plain_zip([("Melee/Flat32.SC2Map", a_map("Flat32"))]), "no Simple64.SC2Map"),
        (plain_zip([("Melee/Simple64.SC2Map", b"<html>")]), "not a StarCraft II map"),
    ],
    ids=["html", "no-simple64", "not-a-map"],
)
def test_a_bad_download_writes_nothing(sc2: Path, data: bytes, why: str) -> None:
    with pytest.raises(PackError, match=why):
        install(sc2, fetch=Server(data))
    assert listing(sc2) == []


def test_a_damaged_file_writes_nothing(sc2: Path) -> None:
    data = bytearray(pack("Melee/", ["Flat32", "Simple64"]))
    i = data.index(b"Simple64.SC2Map") + len(b"Simple64.SC2Map") + 10  # inside its data
    data[i] ^= 0xFF
    sc2.mkdir()
    with pytest.raises(PackError, match="damaged"):
        install(sc2, fetch=Server(bytes(data)))
    assert listing(sc2) == []  # Flat32 was read but never written: all are read first


def test_simple64_already_there_downloads_nothing(sc2: Path) -> None:
    """Anywhere burnysc2 finds it (here Maps/Mine/), not only Maps/Melee."""
    (sc2 / "Mine").mkdir(parents=True)
    (sc2 / "Mine" / "Simple64.SC2Map").write_bytes(a_map("Simple64"))
    server = Server(pack())
    done = install(sc2, fetch=server)
    assert done.already == sc2 / "Mine" / "Simple64.SC2Map" and done.written == []
    assert server.asked == [] and listing(sc2) == ["Mine"]


def test_a_melee_folder_without_simple64_gets_only_what_it_lacks(sc2: Path) -> None:
    mine = sc2 / "Melee"
    mine.mkdir(parents=True)
    (mine / "Flat32.SC2Map").write_bytes(b"MPQ\x1amine")
    (mine / "readme.txt").write_text("mine", encoding="utf-8")
    done = install(sc2, fetch=Server(pack()))
    assert done.added and done.written == [mine / "Empty128.SC2Map", mine / "Simple64.SC2Map"]
    assert (mine / "Flat32.SC2Map").read_bytes() == b"MPQ\x1amine"  # theirs, kept
    assert listing(sc2) == ["Melee"]
    assert listing(mine) == ["Empty128.SC2Map", "Flat32.SC2Map", "Simple64.SC2Map", "readme.txt"]


def test_a_killed_runs_part_folder_is_removed_first(sc2: Path) -> None:
    """Its Simple64 would otherwise count as installed (find_map looks in every folder)."""
    (sc2 / PART).mkdir(parents=True)
    (sc2 / PART / "Simple64.SC2Map").write_bytes(b"MPQ\x1ahalf")
    done = install(sc2, fetch=Server(pack()))
    assert done.already is None and listing(sc2) == ["Melee"]
    assert (sc2 / "Melee" / "Simple64.SC2Map").read_bytes() == a_map("Simple64")


def test_a_write_that_fails_leaves_no_part_folder(
    sc2: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(src: Any, dst: Any) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(melee_pack.os, "replace", refuse)
    with pytest.raises(PackError, match="denied"):
        install(sc2, fetch=Server(pack()))
    assert listing(sc2) == []


# ---------------------------------------------------------------- the download


class FakeResponse:
    def __init__(self, body: bytes, length: str | None = "auto") -> None:
        self.stream = io.BytesIO(body)
        size = str(len(body)) if length == "auto" else length
        self.headers = {} if size is None else {"Content-Length": size}

    def read(self, n: int = -1) -> bytes:
        return self.stream.read(n)

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc: Any) -> None:
        pass


def opener(response: FakeResponse | Exception, sent: list[Any] | None = None) -> Any:
    def send(request: Any, timeout: float) -> FakeResponse:
        if sent is not None:
            sent.append((request, timeout))
        if isinstance(response, Exception):
            raise response
        return response

    return send


def test_the_download_is_a_plain_https_get_with_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(melee_pack, "CHUNK", 4)
    sent: list[Any] = []
    seen: list[tuple[int, int | None]] = []
    body = b"0123456789"
    got = fetch_pack(
        "https://example.test/Melee.zip",
        lambda d, t: seen.append((d, t)),
        opener=opener(FakeResponse(body), sent),
    )
    assert got == body and seen == [(4, 10), (8, 10), (10, 10)]
    ((request, timeout),) = sent
    assert request.get_method() == "GET" and request.data is None
    assert timeout == melee_pack.TIMEOUT_S
    assert {k.lower() for k, _ in request.header_items()} == {"user-agent", "accept"}


@pytest.mark.parametrize(
    ("response", "why"),
    [
        (urllib.error.URLError("getaddrinfo failed"), "getaddrinfo failed"),
        (
            urllib.error.HTTPError("https://example.test/", 404, "Not Found", {}, None),  # type: ignore[arg-type]
            "HTTP 404 Not Found",
        ),
        (TimeoutError("timed out"), "timed out"),
        (FakeResponse(b"12345", length="10"), "stopped at 5 of 10 bytes"),
    ],
    ids=["offline", "404", "timeout", "cut"],
)
def test_a_download_that_does_not_come_says_why(response: Any, why: str) -> None:
    with pytest.raises(PackError, match=why):
        fetch_pack("https://example.test/Melee.zip", None, opener=opener(response))


def test_the_download_has_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(PackError, match="not an https address"):
        fetch_pack("http://example.test/Melee.zip", None, opener=opener(FakeResponse(b"")))
    monkeypatch.setattr(melee_pack, "MAX_BYTES", 4)
    with pytest.raises(PackError, match="more than 4"):
        fetch_pack("https://example.test/a", None, opener=opener(FakeResponse(b"12345")))
    with pytest.raises(PackError, match="more than 4"):
        fetch_pack("https://example.test/a", None, opener=opener(FakeResponse(b"12345", None)))
    monkeypatch.setattr(melee_pack, "MAX_BYTES", 100)
    monkeypatch.setattr(melee_pack, "CHUNK", 1)
    ticks = iter(range(0, 1000, 100))
    with pytest.raises(PackError, match="more than 250 s"):
        fetch_pack(
            "https://example.test/a",
            None,
            deadline=250,
            opener=opener(FakeResponse(b"12345")),
            clock=lambda: next(ticks),
        )


# ---------------------------------------------------------------- copilot maps get-melee


def run(
    sc2: Path,
    monkeypatch: pytest.MonkeyPatch,
    *args: str,
    typed: str = "",
    server: Server | None = None,
) -> int:
    """`copilot maps get-melee ARGS` with this StarCraft II folder, `typed` on stdin."""
    monkeypatch.setattr(preflight, "maps_folder", lambda *a, **k: sc2)
    monkeypatch.setattr(sys, "stdin", io.StringIO(typed))
    if server is not None:
        monkeypatch.setattr(melee_pack, "fetch_pack", server)
    return cli.main(["maps", "get-melee", *args])


@pytest.mark.parametrize("answer", ["no\n", "y\n", "\n", ""], ids=["no", "y", "enter", "eof"])
def test_nothing_is_downloaded_without_yes(
    sc2: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, answer: str
) -> None:
    server = Server(pack())
    assert run(sc2, monkeypatch, "--lang", "en", typed=answer, server=server) == 1
    out = capsys.readouterr().out
    assert melee_pack.LICENSE_URL in out and "AI and Machine Learning License" in out
    assert str(sc2 / "Melee") in out and "Type yes to accept" in out
    assert "Not downloaded" in out
    assert server.asked == [] and not sc2.exists()


def test_yes_accepts_in_either_language(
    sc2: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    server = Server(pack())
    assert run(sc2, monkeypatch, "--lang", "zh", typed=" YES \n", server=server) == 0
    out = capsys.readouterr().out
    assert "《AI and Machine Learning License》" in out and "请输入 yes" in out
    assert "已把 3 张地图装进" in out and "Empty128, Flat32, Simple64" in out
    assert listing(sc2 / "Melee") == ["Empty128.SC2Map", "Flat32.SC2Map", "Simple64.SC2Map"]
    assert run(sc2, monkeypatch, "--lang", "zh", server=server) == 0  # again: there already
    assert "Simple64 已经装好了" in capsys.readouterr().out
    assert len(server.asked) == 1


def test_accept_license_does_not_ask(
    sc2: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    server = Server(pack())
    assert run(sc2, monkeypatch, "--accept-license", "--lang", "en", server=server) == 0
    out = capsys.readouterr().out
    assert "Type yes" not in out
    assert f"Downloading {preflight.MAP_PACK_URL}" in out
    assert "Installed 3 maps in" in out


def test_a_failure_says_why_and_how_by_hand(
    sc2: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    server = Server(PackError("could not download it: getaddrinfo failed"))
    assert run(sc2, monkeypatch, "--accept-license", "--lang", "en", server=server) == 1
    out = capsys.readouterr().out
    assert "Could not install the maps: could not download it: getaddrinfo failed" in out
    assert f"password {preflight.MAP_PACK_PASSWORD}" in out and str(sc2) in out
    assert listing(sc2) == []


def test_no_starcraft_folder_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """No folder, or one with no Versions in it: exit 3, as preflight's."""
    for root in (tmp_path / "nowhere", tmp_path):
        assert run(root / "Maps", monkeypatch, "--accept-license", "--lang", "en") == 3
        assert f"No StarCraft II at {root}." in capsys.readouterr().out
    assert listing(tmp_path) == []


def test_the_language_is_windows_unless_chosen(
    sc2: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    from copilot import ui_text

    (sc2 / "Melee").mkdir(parents=True)
    (sc2 / "Melee" / "Simple64.SC2Map").write_bytes(a_map("Simple64"))
    monkeypatch.setattr(ui_text, "system_language", lambda: "zh")
    assert run(sc2, monkeypatch) == 0
    assert "已经装好了" in capsys.readouterr().out
    monkeypatch.setattr(ui_text, "system_language", lambda: None)
    assert run(sc2, monkeypatch) == 0
    assert "is already installed" in capsys.readouterr().out


def test_progress_lines_each_tenth() -> None:
    lines: list[str] = []
    show = melee_pack.console_progress(lines.append, melee_pack.words("en"))
    for done in range(0, 230_001, 10_000):
        show(done, 230_000)
    assert lines[0] == "  0 of 225 KB" and lines[-1] == "  225 of 225 KB"
    assert len(lines) == 11
    lines.clear()
    for done in (100_000, 300_000, 600_000):
        show(done, None)
    assert lines == ["  98 KB", "  293 KB", "  586 KB"]
