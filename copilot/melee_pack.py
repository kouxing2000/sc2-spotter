"""`copilot maps get-melee`: Blizzard's Melee map pack (Simple64 and the other test maps) into
<StarCraft II>/Maps/Melee, once the player accepts Blizzard's AI and Machine Learning License.

The pack is a zip with a password (copilot/preflight.py's MAP_PACK_URL, MAP_PACK_PASSWORD), and
entering the password means accepting the license (LICENSE_URL). So the command shows that and
asks for `yes` first, in English or Chinese (`--lang`, else Windows' display language; the answer
is `yes` in both). `--accept-license`: the player accepted it already (install.ps1 asks before it
runs this). Then it:

  1. takes the Maps folder from preflight (maps_folder: where burnysc2 will look); a StarCraft II
     folder that is not there, or has no Versions folder: nothing is done (exit 3);
  2. stops when Simple64 is already where burnysc2 finds maps (find_map): nothing to do (exit 0);
  3. downloads the zip: one https GET, TIMEOUT_S for each wait, DEADLINE_S in all, at most
     MAX_BYTES, the progress on the console;
  4. finds the folder in the zip that holds Simple64.SC2Map (the pack's own is `Melee/`; a zip
     with another folder level, or none, works the same), reads each file directly in it with the
     password (zipfile checks every file's CRC, and each map must start like an MPQ archive), and
     writes them into Maps/.Melee.part;
  5. renames that to Maps/Melee; when a Maps/Melee without Simple64 is already there, moves in
     only the maps it lacks, replacing none of its files.

On any failure the part folder is removed, so no partial Melee folder is left behind; a part folder
left by a process that was killed is removed at the next start, before step 2 looks. Nothing else
in the StarCraft II folder changes (CLAUDE.md rule 5).

The download blocks: it runs on the command line only, never in a game (the rule against blocking
is about on_step). `fetch_pack` is the one way out to the network; tests pass their own `fetch`.

The words are here, in both languages, not in config/ui.*.yaml: the command prints them before
anything else of the project is needed.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import io
import os
import shutil
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from copilot import preflight
from copilot.preflight import MAP_PACK_PASSWORD, MAP_PACK_URL

LICENSE_URL = "https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html"
PACK_FOLDER = "Melee"  # Maps/Melee, as docs/setup.md has it
PROBE = "Simple64"  # the map preflight checks; its folder in the zip is the pack's
PART = ".Melee.part"  # the maps being written, renamed to Maps/Melee when all are there
MAP_SUFFIX = ".SC2Map"
MPQ_MAGIC = (b"MPQ\x1a", b"MPQ\x1b")  # an .SC2Map is an MPQ archive (with a user header: 1b)
TIMEOUT_S = 30.0  # each network wait: connecting, and each read
DEADLINE_S = 300.0  # the whole download
# the most read (measured 2026-12-21: Melee.zip is 235,477 bytes, 9 maps, unchanged since 2017)
MAX_BYTES = 32 * 1024 * 1024
CHUNK = 64 * 1024
USER_AGENT = "sc2-spotter (copilot maps get-melee)"
YES = "yes"
EXIT_NOT_DONE = 1  # not accepted, or the download or the extraction failed
# what a request that did not come back raises (refused, timed out, an HTTP error, cut halfway)
NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError)

Progress = Callable[[int, int | None], None]  # (bytes so far, the whole size if known)
Fetch = Callable[[str, Progress], bytes]  # (url, progress) -> the body

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "license": (
            "SC2 Spotter plays on Blizzard's Melee map pack (Simple64 and other test maps).\n"
            "The pack's zip has a password, and using it means you accept Blizzard's\n"
            "AI and Machine Learning License:\n"
            "  {license}\n"
            "The maps go into {target}"
        ),
        "ask": "Type {yes} to accept the license and download the maps: ",
        "declined": "Not downloaded: only {yes} accepts the license. Nothing was changed.",
        "already": "Simple64 is already installed ({path}): nothing to do.",
        "no_sc2": (
            "No StarCraft II at {root}. Install StarCraft II with the Battle.net app first, "
            "start it once, then run this again (installed elsewhere: set SC2PATH to its folder)."
        ),
        "downloading": "Downloading {url}",
        "progress": "  {done} of {total} KB",
        "progress_unknown": "  {done} KB",
        "installed": "Installed {count} maps in {target}: {names}",
        "added": "Added {count} maps to {target}: {names}",
        "failed": "Could not install the maps: {error}",
        "manual": (
            "By hand: download {url}, unzip it with the password {password}, and put the Melee "
            "folder (the one with Simple64.SC2Map) into {maps}"
        ),
    },
    "zh": {
        "license": (
            "星际陪练用暴雪的 Melee 地图包（Simple64 等测试地图）。\n"
            "地图包的 zip 有密码，使用这个密码就表示你接受暴雪的\n"
            "《AI and Machine Learning License》（人工智能与机器学习许可）：\n"
            "  {license}\n"
            "地图会放进 {target}"
        ),
        "ask": "接受许可并下载地图，请输入 {yes}：",
        "declined": "没有下载：只有输入 {yes} 才表示接受许可。什么都没有改动。",
        "already": "Simple64 已经装好了（{path}），不用再下载。",
        "no_sc2": (
            "{root} 没有星际争霸 II。请先用 Battle.net 安装星际争霸 II，启动一次，"
            "再运行这条命令（装在别处：把环境变量 SC2PATH 设成它的文件夹）。"
        ),
        "downloading": "正在下载 {url}",
        "progress": "  {done} / {total} KB",
        "progress_unknown": "  {done} KB",
        "installed": "已把 {count} 张地图装进 {target}：{names}",
        "added": "已向 {target} 补充 {count} 张地图：{names}",
        "failed": "地图没有装好：{error}",
        "manual": (
            "手动安装：下载 {url}，用密码 {password} 解压，把含有 Simple64.SC2Map 的 Melee "
            "文件夹放进 {maps}"
        ),
    },
}


class PackError(Exception):
    """Why the maps were not installed, in a few plain words."""


@dataclass
class Installed:
    """What install() did: the maps written (`added`: into a Melee folder that was there), or the
    Simple64 found (`already`)."""

    target: Path
    written: list[Path] = field(default_factory=list)
    added: bool = False
    already: Path | None = None


def words(language: str) -> Callable[..., str]:
    """`say(key, **fields)` in `language` (zh or en; anything else: en)."""
    table = TEXT.get(language, TEXT["en"])

    def say(key: str, /, **fields: Any) -> str:
        return table[key].format(**fields)

    return say


def fetch_pack(
    url: str,
    progress: Progress | None = None,
    *,
    timeout: float = TIMEOUT_S,
    deadline: float = DEADLINE_S,
    opener: Callable[..., Any] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> bytes:
    """The body of an https GET, read in chunks (each reported to `progress`), at most
    MAX_BYTES and `deadline` seconds in all; PackError when it does not come whole. `opener`:
    urllib's own unless a test passes one."""
    if urlsplit(url).scheme != "https":
        raise PackError(f"not an https address: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    send = opener or urllib.request.urlopen
    start = clock()
    try:
        with send(request, timeout=timeout) as response:
            length = response.headers.get("Content-Length")
            total = int(length) if length and length.isdigit() else None
            if total is not None and total > MAX_BYTES:
                raise PackError(f"the file is {total} bytes, more than {MAX_BYTES}")
            body = bytearray()
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise PackError(f"more than {MAX_BYTES} bytes")
                if clock() - start > deadline:
                    raise PackError(f"the download took more than {deadline:.0f} s")
                if progress is not None:
                    progress(len(body), total)
    except PackError:
        raise
    except NETWORK_ERRORS as e:
        raise PackError(f"could not download {url}: {reason(e)}") from e
    if total is not None and len(body) != total:
        raise PackError(f"the download stopped at {len(body)} of {total} bytes")
    return bytes(body)


def reason(error: BaseException) -> str:
    """A failed request in a few words: its HTTP status, or why it did not connect."""
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code} {error.reason}"
    if isinstance(error, urllib.error.URLError):
        return str(error.reason)
    return str(error) or type(error).__name__


def pack_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The files directly in the zip's folder that holds Simple64.SC2Map (whatever that folder is
    called, or the zip's top), each a plain file name: nothing from another folder, no path that
    climbs out, no hidden file. PackError when the zip has no Simple64."""
    probe = f"{PROBE}{MAP_SUFFIX}".lower()
    folders = [
        PurePosixPath(i.filename).parent
        for i in archive.infolist()
        if not i.is_dir() and PurePosixPath(i.filename).name.lower() == probe
    ]
    if not folders:
        raise PackError(f"the zip has no {PROBE}{MAP_SUFFIX}")
    folder = min(folders, key=lambda f: len(f.parts))  # the shallowest, should there be two
    members = []
    for info in archive.infolist():
        path = PurePosixPath(info.filename)
        if info.is_dir() or path.parent != folder:
            continue
        name = path.name
        if not name or name.startswith(".") or any(c in name for c in '\\:*?"<>|'):
            continue
        members.append(info)
    return members


def read_maps(data: bytes, password: bytes) -> dict[str, bytes]:
    """{file name: its bytes} for the pack's files (pack_members), each read with `password` and
    its CRC checked by zipfile, each map checked to be an MPQ archive. PackError when the zip
    cannot be read: not a zip, a wrong password, a damaged file."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise PackError(f"the download is not a zip ({e})") from e
    files: dict[str, bytes] = {}
    with archive:
        for info in pack_members(archive):
            name = PurePosixPath(info.filename).name
            try:
                body = archive.read(info, pwd=password)
            except RuntimeError as e:  # zipfile: "Bad password for file ..."
                raise PackError(f"{name}: {e}") from e
            except (zipfile.BadZipFile, zlib.error, OSError, EOFError, ValueError) as e:
                raise PackError(f"{name} is damaged in the zip ({e})") from e
            if name.lower().endswith(MAP_SUFFIX.lower()) and not body.startswith(MPQ_MAGIC):
                raise PackError(f"{name} is not a StarCraft II map")
            files[name] = body
    return files


def remove_part(maps_dir: Path) -> None:
    """Maps/.Melee.part gone (a file of that name too)."""
    part = maps_dir / PART
    if part.is_dir():
        shutil.rmtree(part)
    elif part.exists():
        part.unlink()


def sc2_root_problem(maps_dir: Path) -> str | None:
    """Why `maps_dir`'s StarCraft II folder is not one to put maps in, or None."""
    root = maps_dir.parent
    if not root.is_dir() or not (root / "Versions").is_dir():
        return str(root)
    return None


def install(
    maps_dir: Path,
    fetch: Fetch | None = None,
    progress: Progress | None = None,
    password: bytes = MAP_PACK_PASSWORD.encode("ascii"),
    url: str = MAP_PACK_URL,
) -> Installed:
    """The pack into maps_dir/Melee (see the module's doc). Nothing is fetched when Simple64 is
    already found. PackError says why not; nothing partial stays behind."""
    target = maps_dir / PACK_FOLDER
    if maps_dir.is_dir():
        remove_part(maps_dir)  # a killed run's, before find_map could take its Simple64
        found = preflight.find_map(maps_dir, PROBE)
        if found is not None:
            return Installed(target, already=found)
    get = fetch or (lambda u, p: fetch_pack(u, p))
    files = read_maps(get(url, progress or (lambda done, total: None)), password)
    part = maps_dir / PART
    written: list[Path] = []
    try:
        part.mkdir(parents=True)
        for name, body in files.items():
            with open(part / name, "xb") as f:
                f.write(body)
        if not target.exists():
            os.replace(part, target)
            return Installed(target, sorted(target / n for n in files))
        if not target.is_dir():
            raise PackError(f"{target} is a file, not a folder")
        for name in sorted(files):
            if (target / name).exists():
                continue  # theirs: kept
            os.replace(part / name, target / name)
            written.append(target / name)
        return Installed(target, written, added=True)
    except OSError as e:
        raise PackError(f"could not write the maps in {maps_dir}: {e}") from e
    finally:
        with contextlib.suppress(OSError):
            remove_part(maps_dir)


# ---------------------------------------------------------------- copilot maps get-melee


def console_progress(out: Callable[[str], None], say: Callable[..., str]) -> Progress:
    """Progress lines: one each tenth of the file (or each 256 KB when its size is not known),
    the last one always."""
    shown = [-1]

    def show(done: int, total: int | None) -> None:
        step = done * 10 // total if total else done // (256 * 1024)
        if step == shown[0] and not (total and done >= total):
            return
        shown[0] = step
        kb = (done + 1023) // 1024
        if total:
            out(say("progress", done=kb, total=(total + 1023) // 1024))
        else:
            out(say("progress_unknown", done=kb))

    return show


def command(
    *,
    accept_license: bool = False,
    language: str | None = None,
    maps_dir: Path | None = None,
    ask: Callable[[str], str] = input,
    fetch: Fetch | None = None,
    out: Callable[[str], None] | None = None,
) -> int:
    """`copilot maps get-melee [--accept-license] [--lang zh|en]`. 0: installed, or Simple64 was
    there already; 1 (EXIT_NOT_DONE): not accepted, or it failed; 3: no StarCraft II folder."""
    from copilot.ui_text import system_language

    def write(line: str) -> None:
        print(line, flush=True)

    emit = out or write
    say = words(language or system_language() or "en")
    folder = preflight.maps_folder() if maps_dir is None else maps_dir
    if folder is None:  # an OS the project does not run on
        emit(say("no_sc2", root="this computer"))
        return preflight.EXIT_PREFLIGHT_FAILED
    root = sc2_root_problem(folder)
    if root is not None:
        emit(say("no_sc2", root=root))
        return preflight.EXIT_PREFLIGHT_FAILED
    target = folder / PACK_FOLDER
    if folder.is_dir():
        with contextlib.suppress(OSError):
            remove_part(folder)
        found = preflight.find_map(folder, PROBE)
        if found is not None:
            emit(say("already", path=found))
            return 0
    if not accept_license:
        emit(say("license", license=LICENSE_URL, target=target))
        try:
            answer = ask(say("ask", yes=YES))
        except EOFError:
            answer = ""
        if answer.strip().lower() != YES:
            emit(say("declined", yes=YES))
            return EXIT_NOT_DONE
    emit(say("downloading", url=MAP_PACK_URL))
    try:
        done = install(folder, fetch=fetch, progress=console_progress(emit, say))
    except PackError as e:
        emit(say("failed", error=e))
        emit(say("manual", url=MAP_PACK_URL, password=MAP_PACK_PASSWORD, maps=folder))
        return EXIT_NOT_DONE
    if done.already is not None:  # appeared while asking
        emit(say("already", path=done.already))
        return 0
    names = ", ".join(p.stem for p in done.written) or "-"
    key = "added" if done.added else "installed"
    emit(say(key, count=len(done.written), target=done.target, names=names))
    return 0


def cli(args: argparse.Namespace) -> int:
    """copilot/main.py's `maps get-melee`."""
    return command(accept_license=args.accept_license, language=args.lang)
