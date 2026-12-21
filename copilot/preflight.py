"""Fail-fast checks that StarCraft II and a map are where burnysc2 will look for them.

burnysc2 resolves the install lazily and, when something is missing, either calls
``sys.exit(1)`` after a one-line log or raises a bare ``ValueError``/``KeyError``. These
checks run first and say what is missing and how to fix it, in words a player can act on (the
details for developers: ``copilot preflight --verbose``).

Where StarCraft II is (``resolve_root``, the one place every caller asks: the checks, the start
window's map list, ``copilot maps``, the game's icon), in this order:

  1. the SC2PATH environment variable, when set;
  2. the OS's default folder (Windows: C:\\Program Files (x86)\\StarCraft II), when it is there;
  3. the folder Battle.net recorded in ExecuteInfo.txt after the game's first start, when it is
     there: on Windows under the user's real Documents folder (moved, or on OneDrive, it is
     still found: copilot/display.py documents_folder), else ~/Documents;
  4. not found: the default folder, and the first check says how to point to an install.

The checks mirror ``sc2/paths.py`` and ``sc2/maps.py`` (burnysc2 7.3.0); ``require`` exports
``SC2PATH`` so burnysc2 uses the same folder instead of resolving it again by itself.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Layout:
    """Where one OS keeps what burnysc2 needs (``BASEDIR``/``BINPATH``/``USERPATH``/``CWD``)."""

    name: str
    default_root: Path
    binary: Path  # relative to Versions/Base<build>/
    execute_info: Path  # Battle.net's record of the install, relative to the home folder
    cwd: str | None  # folder under the root that burnysc2 starts SC2 in
    mount_check: bool  # whether a /Volumes/<drive>/... root needs its drive mounted
    # Battle.net's record relative to the user's Documents folder, where that folder can be
    # elsewhere than under the home folder (Windows: moved, or on OneDrive); None: only
    # execute_info
    documents_info: Path | None = None


# macOS: an install on an external drive (override with SC2PATH).
MAC = Layout(
    name="macOS",
    default_root=Path("/Volumes/Backup/Games/StarCraft II"),
    binary=Path("SC2.app/Contents/MacOS/SC2"),
    execute_info=Path("Library/Application Support/Blizzard/StarCraft II/ExecuteInfo.txt"),
    cwd=None,
    mount_check=True,
)

# Windows (Boot Camp on an Intel Mac): Battle.net's and burnysc2's default location.
WINDOWS = Layout(
    name="Windows",
    default_root=Path("C:/Program Files (x86)/StarCraft II"),
    binary=Path("SC2_x64.exe"),
    execute_info=Path("Documents/StarCraft II/ExecuteInfo.txt"),
    cwd="Support64",
    mount_check=False,
    documents_info=Path("StarCraft II/ExecuteInfo.txt"),
)

LAYOUTS = {"darwin": MAC, "win32": WINDOWS}

MAP_STAGING_DIR = Path.home() / "Downloads" / "sc2-map-packs" / "Melee"
MAP_PACK_URL = "https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip"
MAP_PACK_PASSWORD = "iagreetotheeula"

EXIT_PREFLIGHT_FAILED = 3

# where StarCraft II came from (Report.source; resolve_root)
FROM_SC2PATH = "the SC2PATH environment variable"
FROM_BATTLE_NET = "Battle.net's record of the install (ExecuteInfo.txt)"
NOT_FOUND = "not found"
# what a player does when the spotter needs a newer version of itself (the ids check)
ISSUES_URL = "https://github.com/kouxing2000/sc2-spotter/issues"
UPDATE = (
    "update the spotter (run the install line from the README again; "
    "a Git clone: git pull, then uv sync)"
)
EXAMPLE_ROOT = {"Windows": r"D:\Games\StarCraft II", "macOS": "/Applications/StarCraft II"}


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    fix: str = ""  # what to do: a FAIL's fix, or a warn / skip line's advice
    level: str = ""  # an ok check shown as "warn" or "skip" instead of "ok"
    dev: str = ""  # details for developers: shown with --verbose only


@dataclass
class Report:
    root: Path
    source: str
    checks: list[Check] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    binary: Path | None = None
    map_path: Path | None = None

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)


def current_layout() -> Layout | None:
    """The layout for this OS, or None where the project does not run (e.g. Linux)."""
    return LAYOUTS.get(sys.platform)


def real_documents() -> Path | None:
    """The user's Documents folder as Windows has it (copilot/display.py), None elsewhere."""
    from copilot.display import documents_folder

    return documents_folder()


def _user_places(home: Path | None, documents: Path | None) -> tuple[Path, Path | None]:
    """(home, Documents): this user's, unless the caller (a test) gives its own home; then only
    the Documents it gives too, never this machine's."""
    if home is None:
        return Path.home(), documents if documents is not None else real_documents()
    return home, documents


def resolve_root(
    env: Mapping[str, str],
    layout: Layout,
    home: Path | None = None,
    documents: Path | None = None,
) -> tuple[Path, str]:
    """The StarCraft II folder and where it came from: SC2PATH; else the default folder when it
    is there; else the one Battle.net recorded (battle_net_reported_root) when that is there;
    else the default folder with NOT_FOUND. `home` and `documents`: this user's when not given
    (a test gives its own home: _user_places)."""
    value = env.get("SC2PATH", "").strip()
    if value:
        return Path(value).expanduser(), FROM_SC2PATH
    if layout.default_root.is_dir():
        return layout.default_root, f"the default folder for {layout.name}"
    home, documents = _user_places(home, documents)
    reported = battle_net_reported_root(home, layout, documents)
    if reported is not None and reported.is_dir():
        return reported, FROM_BATTLE_NET
    return layout.default_root, NOT_FOUND


def execute_info_files(home: Path, layout: Layout, documents: Path | None = None) -> list[Path]:
    """Where Battle.net's ExecuteInfo.txt may be, in the order read: under `documents` (the
    real Documents folder) first, then under the home folder."""
    files = []
    if documents is not None and layout.documents_info is not None:
        files.append(documents / layout.documents_info)
    under_home = home / layout.execute_info
    if under_home not in files:
        files.append(under_home)
    return files


def battle_net_reported_root(
    home: Path, layout: Layout, documents: Path | None = None
) -> Path | None:
    """The install root Battle.net recorded after the game's first launch, if any (the first
    of execute_info_files that names one)."""
    for info in execute_info_files(home, layout, documents):
        if not info.is_file():
            continue
        text = info.read_text(encoding="utf-8", errors="replace")
        match = re.search(r" = (.*)Versions", text)
        if match:
            return Path(match.group(1))
    return None


def set_root_command(layout: Layout, folder: Path | str, example: bool = False) -> str:
    """How a player points the spotter at `folder` for good, in their shell (`example`: a
    folder to put theirs in place of)."""
    yours = " (your folder)" if example else ""
    if layout.name == WINDOWS.name:
        return f'in PowerShell, setx SC2PATH "{folder}"{yours}, then open a new PowerShell window'
    return f'add export SC2PATH="{folder}"{yours} to your shell profile, then open a new terminal'


def _not_found_fix(layout: Layout) -> str:
    example = EXAMPLE_ROOT[layout.name]
    return (
        "if StarCraft II is installed, start it once from the Battle.net app (it then records "
        "where it is, and the spotter finds it), or point the spotter to the folder it is "
        f"installed in: {set_root_command(layout, example, True)}, and run this again. Not "
        "installed yet: install StarCraft II with the Battle.net app (the free "
        "Starter Edition is enough) and start it once"
    )


def base_build_dirs(versions: Path) -> tuple[list[tuple[int, Path]], list[Path]]:
    """(numeric Base<build> folders, other Base* folders); burnysc2 crashes on the latter."""
    builds, odd = [], []
    for p in sorted(versions.iterdir()):
        if p.is_dir() and p.name.startswith("Base"):
            if p.name[4:].isdigit():
                builds.append((int(p.name[4:]), p))
            else:
                odd.append(p)
    return builds, odd


def _maps_dir(root: Path) -> Path:
    # burnysc2 takes "maps" when it exists, else "Maps". Compare real entry names so a
    # case-insensitive volume reports the folder as it is spelled on disk.
    names = set(os.listdir(root)) if root.is_dir() else set()
    return root / "maps" if "maps" in names else root / "Maps"


# The team maps: Maps/Teams/Pinned/<name>.SC2Map. A team game is made from a copy of one with
# every start location pinned, in the run folder (copilot/start_pins.py), so burnysc2's
# maps.get need not find it there; and older copilot versions do not look there. The team maps
# right in Maps/Teams are those older versions' (their scripts move players), left as they are
# for them and not read here.
TEAM_MAPS = "Teams/Pinned"
OLD_TEAM_MAPS = "Teams"


def is_team_map_file(path: Path) -> bool:
    """A file in Maps/Teams/Pinned/."""
    return path.parent.parts[-2:] == tuple(TEAM_MAPS.split("/"))


def map_files(maps_dir: Path) -> Iterator[Path]:
    """Every .SC2Map at the two folder depths burnysc2's ``maps.get`` searches (``Maps/X`` and
    ``Maps/<folder>/X``) but the old team maps in Maps/Teams, then the team maps in
    Maps/Teams/Pinned (TEAM_MAPS), in the order find_map takes them; other files deeper
    cannot be loaded."""
    for entry in sorted(maps_dir.iterdir()):
        if entry.is_dir():
            if entry.name == OLD_TEAM_MAPS:
                continue
            for f in sorted(entry.iterdir()):
                if f.is_file() and f.suffix == ".SC2Map":
                    yield f
        elif entry.is_file() and entry.suffix == ".SC2Map":
            yield entry
    team_maps = maps_dir / TEAM_MAPS
    if team_maps.is_dir():
        for f in sorted(team_maps.iterdir()):
            if f.is_file() and f.suffix == ".SC2Map":
                yield f


def team_map_file(name: str, maps_dir: Path | None = None) -> Path:
    """Maps/Teams/Pinned/<name>.SC2Map, the team map a team game pins."""
    folder = maps_folder() if maps_dir is None else maps_dir
    path = None if folder is None else folder / TEAM_MAPS / f"{name}.SC2Map"
    if path is None or not path.is_file():
        raise FileNotFoundError(f"no team map {name} in Maps/{TEAM_MAPS}")
    return path


def find_map(maps_dir: Path, name: str) -> Path | None:
    """The map ``maps.get(name)`` loads: the file whose name without .SC2Map is `name`."""
    return next((f for f in map_files(maps_dir) if f.stem == name), None)


def maps_folder(
    env: Mapping[str, str] | None = None,
    layout: Layout | None = None,
    home: Path | None = None,
    documents: Path | None = None,
) -> Path | None:
    """The Maps folder burnysc2 will use (the same root as run_checks), or None on an OS the
    project does not run on."""
    layout = current_layout() if layout is None else layout
    if layout is None:
        return None
    root, _ = resolve_root(os.environ if env is None else env, layout, home, documents)
    return _maps_dir(root)


def installed_at(root: Path) -> bool:
    """Does `root` look like a StarCraft II install (its Versions folder is there)? The start
    window tells "StarCraft II not found" from "no maps" by it."""
    return (root / "Versions").is_dir()


def _install_maps_fix(root: Path, layout: Layout) -> str:
    target = _maps_dir(root)
    if MAP_STAGING_DIR.is_dir():
        if layout is WINDOWS:
            return (
                f'PowerShell: New-Item -ItemType Directory -Force "{target}"; '
                f'Copy-Item -Recurse "{MAP_STAGING_DIR}" "{target}"'
            )
        return f'mkdir -p "{target}" && cp -R "{MAP_STAGING_DIR}" "{target}/"'
    return (
        "in the spotter's folder run: uv run copilot maps get-melee (it shows Blizzard's "
        f"license and installs the map pack); or by hand: download {MAP_PACK_URL} "
        f"(zip password: {MAP_PACK_PASSWORD}), unzip it, "
        f'then copy the Melee folder that holds Simple64.SC2Map into "{target}"'
    )


def run_checks(
    map_name: str = "Simple64",
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    layout: Layout | None = None,
    documents: Path | None = None,
) -> Report:
    """Run the checks in dependency order, stopping at the first failure. `home` and
    `documents`: this user's when not given (a test gives its own home: _user_places)."""
    env = os.environ if env is None else env
    home, documents = _user_places(home, documents)
    layout = current_layout() if layout is None else layout
    if layout is None:
        report = Report(root=Path(env.get("SC2PATH", "")), source="unsupported OS")
        report.checks.append(
            Check(
                "operating system",
                False,
                f"sys.platform is {sys.platform!r}; the project runs on macOS or Windows",
                "run on macOS or Windows",
            )
        )
        return report

    root, source = resolve_root(env, layout, home, documents)
    checks: list[Check] = []
    hints: list[str] = []
    report = Report(root=root, source=source, checks=checks, hints=hints)

    reported = battle_net_reported_root(home, layout, documents)
    if reported is not None and reported.is_dir() and reported.resolve() != root.resolve():
        hints.append(
            f"Battle.net's ExecuteInfo.txt says StarCraft II is at {reported}; if that is the "
            f"install to use: {set_root_command(layout, reported)}"
        )

    def fail(name: str, detail: str, fix: str) -> Report:
        checks.append(Check(name, False, detail, fix))
        return report

    parts = root.parts
    if layout.mount_check and len(parts) >= 3 and parts[1] == "Volumes":
        volume = Path("/Volumes", parts[2])
        if not volume.is_dir():
            return fail(
                "drive mounted",
                f"external drive '{parts[2]}' is not mounted ({volume} does not exist)",
                f"connect and mount the '{parts[2]}' drive, then rerun; "
                "or set SC2PATH to the install's real location",
            )
        checks.append(Check("drive mounted", True, str(volume)))

    if not root.is_dir():
        if source == FROM_SC2PATH:
            return fail(
                "StarCraft II folder",
                f"{root} does not exist (the SC2PATH environment variable names it)",
                "SC2PATH must name the folder StarCraft II is installed in (the one with "
                f"Versions in it): {set_root_command(layout, EXAMPLE_ROOT[layout.name], True)}; "
                "or remove SC2PATH to let the spotter look for StarCraft II itself",
            )
        return fail(
            "StarCraft II folder",
            f"StarCraft II was not found: SC2PATH is not set, {root} does not exist, and "
            "Battle.net has no record of another folder",
            _not_found_fix(layout),
        )
    checks.append(Check("StarCraft II folder", True, str(root)))

    repair = "repair the install in the Battle.net app (gear icon -> Scan and Repair)"
    versions = root / "Versions"
    builds, odd = base_build_dirs(versions) if versions.is_dir() else ([], [])
    if odd:
        # sc2/paths.py:latest_executeble runs int() on every Base* suffix.
        return fail(
            "game binary",
            f"{odd[0]} is not a Base<number> folder; burnysc2 would crash on it",
            "let Battle.net finish updating; if the folder stays, move it out of Versions/",
        )
    if not builds:
        return fail(
            "game binary",
            f"no {versions}/Base<build> folder, so the install is incomplete",
            "let Battle.net finish installing or updating StarCraft II, then rerun",
        )
    build, base_dir = max(builds)
    binary = base_dir / layout.binary
    if not (binary.is_file() and os.access(binary, os.X_OK)):
        return fail("game binary", f"{binary} is missing or not executable", repair)
    if layout.cwd is not None and not (root / layout.cwd).is_dir():
        # burnysc2 starts SC2 with this working directory; its DLLs live there.
        return fail("game binary", f"{root / layout.cwd} does not exist", repair)
    checks.append(Check("game binary", True, f"Base{build}: {binary}"))
    report.binary = binary

    maps_dir = _maps_dir(root)
    if not maps_dir.is_dir():
        return fail("maps folder", f"{maps_dir} does not exist", _install_maps_fix(root, layout))
    checks.append(Check("maps folder", True, str(maps_dir)))

    found = find_map(maps_dir, map_name)
    if found is None:
        return fail(
            f"map {map_name}",
            f"no {map_name}.SC2Map in {maps_dir} or its direct subfolders (team maps: "
            f"{TEAM_MAPS}, made by `copilot maps make-team`)",
            _install_maps_fix(root, layout),
        )
    checks.append(Check(f"map {map_name}", True, str(found)))
    report.map_path = found
    checks.append(ids_check(stableid_file(home, layout), build))
    return report


def stableid_file(home: Path, layout: Layout) -> Path:
    from copilot.ids import stableid_path

    return stableid_path(home, layout.execute_info)


def ids_check(path: Path, build: int | None = None) -> Check:
    """burnysc2's ids against the game's list (copilot/ids.py): ok when every id the spotter
    uses is the game's (others that differ are named in `dev` only: nothing for a player to do);
    FAIL when one it uses moved or has another name; warn on a game version newer than the
    repo knows, skip when that version's list cannot be read. A player's lines say what to do
    (update the spotter, or open an issue with the output); how a developer fixes it is in
    `dev` (copilot preflight --verbose).

    The list: the repo's copy for this build (data/stableid-<build>.json, from a Legacy of the
    Void game) when there is one, else the game's stableid.json. The game rewrites that file
    from the last game's data, so it can be another data set (Blizzard's 2010 maps: Wings of
    Liberty's, which burnysc2's parser fails on); then `dev` says so, and with no repo copy the
    check is skipped."""
    from copilot import ids

    version = f"Base{build}" if build else "the installed version"
    reference = ids.reference_path(build) if build else None
    if reference is not None and not reference.is_file():
        reference = None
    note = _live_note(path, reference)
    newer = f"this StarCraft II version ({version}) is newer than this copy of the spotter knows"
    if_wrong = (
        f"nothing to do now; if a game goes wrong, {UPDATE}, or open an issue at {ISSUES_URL} "
        "with the game's copilot.log"
    )
    if reference is not None:
        stable = ids.load(reference)
        game = f"the repo's stableid-{build}.json"
    else:
        if note:
            detail = (
                "not checked now: StarCraft II's own list of ids is not there or cannot be read"
            )
            return Check(
                "ids",
                True,
                f"{detail} (StarCraft II writes it again when a game starts)"
                + (f"; {newer}" if build else ""),
                if_wrong,
                "skip",
                f"skipped: {note}",
            )
        stable = ids.load(path)
        game = f"the game's stableid.json (Base{build})" if build else "the game's stableid.json"
        if build:
            copy = ids.reference_path(build)
            note = f"no repo copy for Base{build}: after a LotV game, save {path} as {copy}"
    head = f"burnysc2 {ids.burnysc2_version()} vs {game}" + (f" ({note})" if note else "")
    diffs = ids.diff(stable)
    bad = ids.problems(stable, ids.used_names())
    if bad:
        shown = "; ".join(bad[:4]) + (f"; {len(bad) - 4} more" if len(bad) > 4 else "")
        return Check(
            "ids",
            False,
            f"{len(bad)} ids the spotter uses are different in this StarCraft II version "
            f"({version}): {shown}",
            f"{UPDATE}, then run uv run copilot preflight again; if it still fails, open an issue "
            f"at {ISSUES_URL} and attach this output",
            dev=f"{head}: {len(bad)} the spotter uses changed; use the game's id for these (an "
            "overlay in copilot/ids.py), not burnysc2's enum",
        )
    changes = [
        f"{ids.summary(diffs, what)} {what}"
        for what in ("moved", "renamed", "gone")
        if ids.summary(diffs, what)
    ]
    dev = f"{head}: {'; '.join(changes)}; none the spotter uses" if changes else f"{head}: the same"
    if reference is None and build:
        return Check(
            "ids",
            True,
            f"{newer}; the ids it uses are the ones the game has",
            if_wrong,
            "warn",
            dev,
        )
    unused = sum(len(getattr(d, w)) for d in diffs.values() for w in ("moved", "renamed", "gone"))
    others = f"; {unused} others differ, none of them used" if unused else ""
    return Check(
        "ids", True, f"the ids the spotter uses are the game's ({version}{others})", dev=dev
    )


def _live_note(path: Path, reference: Path | None) -> str:
    """What is wrong with the game's stableid.json, in plain words ("": nothing, or there is
    no repo copy to compare it with and it parses)."""
    from copilot import ids

    if not path.is_file():
        return f"no {path} (the game writes it when it starts)" if reference is None else ""
    try:
        raw = ids.read_raw(path)
    except (OSError, ValueError) as exc:  # locked, or cut off while the game writes it
        return f"{path} could not be read ({type(exc).__name__}: {exc})"
    live = ids.counts(raw)
    rewritten = "the game writes it from the last game's data (a Wings of Liberty map?)"
    try:
        ids.parse(path, raw)
    except (KeyError, SystemExit, TypeError, ValueError) as exc:  # parse_data may sys.exit
        return (
            f"the game's {ids.FILE_NAME} is another data set ({ids.counts_text(live)}): "
            f"burnysc2's parser fails on it ({type(exc).__name__} {exc}); {rewritten}; "
            "a normal game rewrites it"
        )
    if reference is not None:
        want = ids.counts(ids.read_raw(reference))
        if live != want:
            return (
                f"the game's {ids.FILE_NAME} is another data set ({ids.counts_text(live)}; "
                f"the LotV list has {ids.counts_text(want)}): {rewritten}"
            )
    return ""


def format_report(report: Report, verbose: bool = False) -> str:
    """The report a player reads: each check, a FAIL's fix (a warn or skip line's advice as
    "tip"), the notes, the result. `verbose`: each check's developer details too ("dev")."""
    if report.source == NOT_FOUND:
        head = "StarCraft II preflight: StarCraft II not found"
    else:
        head = f"StarCraft II preflight: SC2PATH={report.root}  (from {report.source})"
    lines = [head]
    for c in report.checks:
        lines.append(f"  [{(c.level or 'ok') if c.ok else 'FAIL'}] {c.name}: {c.detail}")
        if c.fix:
            lines.append(f"         {'tip' if c.ok else 'fix'}: {c.fix}")
        if verbose and c.dev:
            lines.append(f"         dev: {c.dev}")
    lines.extend(f"  note: {h}" for h in report.hints)
    lines.append("  result: READY" if report.ok else "  result: NOT READY")
    return "\n".join(lines)


def require(map_name: str = "Simple64") -> Report:
    """Print the report; exit with EXIT_PREFLIGHT_FAILED unless everything is in place."""
    report = run_checks(map_name)
    print(format_report(report), flush=True)
    if not report.ok:
        raise SystemExit(EXIT_PREFLIGHT_FAILED)
    os.environ["SC2PATH"] = str(report.root)
    return report


def main(verbose: bool = False) -> int:
    report = run_checks("Simple64")
    print(format_report(report, verbose))
    return 0 if report.ok else EXIT_PREFLIGHT_FAILED


if __name__ == "__main__":
    sys.exit(main())
