"""Spike S10ac (2026-12-17): does a start location fixed per player in MapInfo put that player
there, in a game the API makes?

Steven asked why start locations are so hard to control in our team games. The API has no start
location or team (S10z); a Computer moved by the map script keeps building at its
PlayerStartLocation (S10s) or stops building once its town is declared again (S10y); so the team
maps take our side's starts out and move players 1 and 2 back (S10z, deviation 349). The
Editor's Player Properties have a per-player "Start Location": MapInfo's player rows, start_loc
(0 = random; 0 on every installed map). Whether it is the start's ObjectPoint Id or its place
in MapInfo's start list, and whether SC2 honors it in an API game, nobody knew.

A player row of a version-39 MapInfo with no AI name and no decal is 23 bytes: player id (u8),
control (i32), team (i32; -1 in a user slot), the AI name's 0, color (i32), start_loc (i32),
resource flags (u32), the decal's 0.

The variants (Maps/Spikes/Slowdive_s10ac_<variant>.SC2Map, removed after): the ladder Slowdive
(Maps/Ladder2026-4v4) with the 2v4 alliances (copilot.team_maps.team_script: 1 and 2 against 3 to
6), and in MapInfo's rows for players 1 to 6:
  none    as installed (start_loc 0): where SC2 puts the players at random
  id      start_loc = the pinned start's ObjectPoint Id
  idx1    start_loc = its place in MapInfo's start list, from 1
  idx0    the same from 0 (player 5's start is the first: 0, random)
  name    start_loc = the number in its Name ("Start Location 004": 4)
  team01  team = 0 for players 1 and 2, 1 for 3 to 6 (start_loc 0)
  team12  team = 1 and 2
The pins (PINS): players 1 and 2 on our side's (184.5, 37.5) and (202.5, 52.5); players 3 to 6 on
the far side's four mains. Lineup: us (player 1, Protoss, watching, the map revealed), players 2
to 6 Computers (random race, Medium, Macro). One SC2 process, the games one after another
(VARIANT:SEED[:SECONDS], 3 game seconds unless given). Per game: every player's first town hall
at 2 s; our start and SC2's start list as the API gives them; the replay's players and teams
(replay.details) and every structure it began (tracker events: where, when, how far from its
own hall). A game of 60 s or more: each player's workers and the structures within 20 cells of
its own hall at 60 s and 90 s.

Unattended, windowed, one SC2 process of at most WALL_S. Before the process and before each
game: a person's game in a game slot (Steven), an SC2 without a slot, or a run folder of the
main checkout written in the last FRESH_S (his `copilot play`): stop. Another session's tests in
both slots: wait (up to WAIT_S).

Run from the worktree:
  <main>\\.venv\\Scripts\\python.exe docs\\2v2-spikes\\s10ac_start_loc.py [VARIANT:SEED[:S] ...]
  (default: none, id and idx1, seeds 1, 12 and 2, 3 game seconds each)
  ... s10ac_start_loc.py --annotate RUN_DIR   (the replays read again into its result.json)
Evidence: runs/spikes/s10ac-start-loc-<time>/result.json and a replay per game.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import mpyq
from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Difficulty, Race
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process

WT = Path(__file__).resolve().parents[2]
MAIN = WT.parents[2] if WT.parent.name == "worktrees" else WT
sys.path.insert(0, str(WT))

from copilot import mpq, team_maps  # noqa: E402
from copilot.game_lock import (  # noqa: E402
    PERSON_WORDS,
    GameLockHeld,
    game_lock,
    owner_gone,
    read_lock,
    slot_paths,
)

SOURCE = Path("Ladder2026-4v4") / "Slowdive.SC2Map"
TEAMS = ((1, 2), (3, 4, 5, 6))
# player: (the start's ObjectPoint Id, where it is); checked against the map's Objects
PINS: dict[int, tuple[int, tuple[float, float]]] = {
    1: (1892268691, (184.5, 37.5)),
    2: (956521652, (202.5, 52.5)),
    3: (1861873176, (45.5, 195.5)),
    4: (1407610606, (63.5, 210.5)),
    5: (414617346, (46.5, 173.5)),
    6: (1361603107, (84.5, 210.5)),
}
OUR_SIDE = [(163.5, 37.5), (184.5, 37.5), (201.5, 74.5), (202.5, 52.5)]
VARIANTS = ("none", "id", "idx1", "idx0", "name", "team01", "team12")
DEFAULT = [f"{v}:{s}" for v in ("none", "id", "idx1") for s in (1, 12, 2)]
ROW = 23
START_LOC = re.compile(
    rb'<ObjectPoint Id="(\d+)" Position="([-\d.]+),([-\d.]+)[^>]*Type="StartLoc"'
    rb'[^>]*Name="Start Location (\d+)"'
)
HALLS = {"NEXUS", "COMMANDCENTER", "HATCHERY"}
WORKERS = {"PROBE", "SCV", "DRONE"}
NEAR = 20.0  # a Computer's buildings "by its hall"
ON_SPOT = 1.0
WALL_S = 225.0  # no new game after this; the 4-minute rule
GAME_GUESS_S = {3: 15.0, 60: 40.0, 90: 55.0}
WAIT_S = 1800.0
FRESH_S = 600.0


# --- the map ---------------------------------------------------------------------------------


def player_table(mi: bytes) -> tuple[int, int]:
    """(where row 0 starts, how many rows): the table begins with the neutral row (0, control 3)
    and ends with the hostile one (15, control 4)."""
    for at in range(8, len(mi) - 4):
        (count,) = struct.unpack_from("<I", mi, at)
        last = at + 4 + (count - 1) * ROW
        if (
            2 <= count <= 16
            and last + ROW <= len(mi)
            and mi[at + 4 : at + 6] == bytes([0, 3])
            and mi[last : last + 2] == bytes([15, 4])
        ):
            return at + 4, count
    raise ValueError("no player table in MapInfo")


def rows(mi: bytes) -> dict[int, dict[str, int]]:
    base, count = player_table(mi)
    out = {}
    for i in range(count):
        r = mi[base + i * ROW : base + (i + 1) * ROW]
        assert r[9] == 0 and r[22] == 0, f"row {r[0]}: an AI name or a decal (not 23 bytes)"
        control, team = struct.unpack_from("<ii", r, 1)
        color, start_loc = struct.unpack_from("<ii", r, 10)
        out[r[0]] = {"control": control, "team": team, "color": color, "start_loc": start_loc}
    return out


def start_list(mi: bytes) -> list[int]:
    base, count = player_table(mi)
    pos = base + count * ROW
    (n,) = struct.unpack_from("<I", mi, pos)
    return list(struct.unpack_from(f"<{n}I", mi, pos + 4))


def set_rows(mi: bytes, values: dict[int, dict[str, int]]) -> bytes:
    """MapInfo with these players' start_loc (bytes 14-17) and team (bytes 5-8) set."""
    out = bytearray(mi)
    base, count = player_table(mi)
    for i in range(count):
        at = base + i * ROW
        for field, offset in (("team", 5), ("start_loc", 14)):
            if field in values.get(out[at], {}):
                struct.pack_into("<i", out, at + offset, values[out[at]][field])
    return bytes(out)


def variant_values(
    variant: str, ids: list[int], names: dict[int, int]
) -> dict[int, dict[str, int]]:
    if variant == "none":
        return {}
    if variant.startswith("team"):
        ours, theirs = int(variant[4]), int(variant[5])
        return {p: {"team": ours if p in TEAMS[0] else theirs} for p in PINS}
    pick = {
        "id": lambda i: i,
        "idx1": lambda i: ids.index(i) + 1,
        "idx0": lambda i: ids.index(i),
        "name": lambda i: names[i],
    }[variant]
    return {p: {"start_loc": pick(i)} for p, (i, _) in PINS.items()}


def make_maps(maps_dir: Path, variants: list[str]) -> dict[str, Any]:
    """Maps/Spikes/Slowdive_s10ac_<variant>.SC2Map for each variant, read back; what was set."""
    files = mpq.read_all(maps_dir / SOURCE)
    objects = files["Objects"]
    points = {
        int(m.group(1)): ((float(m.group(2)), float(m.group(3))), int(m.group(4)))
        for m in START_LOC.finditer(objects)
    }
    for p, (i, spot) in PINS.items():
        assert points[i][0] == spot, f"player {p}: {i} is at {points[i][0]}, not {spot}"
    ids = start_list(files["MapInfo"])
    assert sorted(ids) == sorted(points), (ids, points)
    names = {i: n for i, (_, n) in points.items()}
    script = team_maps.team_script(files["MapScript.galaxy"].decode("utf-8"), TEAMS, "2v4")
    made: dict[str, Any] = {"start_list": ids, "names": names}
    (maps_dir / "Spikes").mkdir(exist_ok=True)
    for variant in variants:
        values = variant_values(variant, ids, names)
        out = dict(files)
        out["MapInfo"] = set_rows(files["MapInfo"], values)
        out["MapScript.galaxy"] = script.encode("utf-8")
        target = maps_dir / "Spikes" / f"Slowdive_s10ac_{variant}.SC2Map"
        mpq.write(target, out)
        back = mpq.read_all(target)
        assert back == out, f"{target.name} does not read back the same"
        got = rows(back["MapInfo"])
        made[variant] = {str(p): got[p] for p in PINS}
        for p, v in values.items():
            assert all(got[p][k] == x for k, x in v.items()), (variant, p, got[p], v)
    return made


def remove_maps(maps_dir: Path, variants: list[str]) -> None:
    for variant in variants:
        (maps_dir / "Spikes" / f"Slowdive_s10ac_{variant}.SC2Map").unlink(missing_ok=True)
    spikes = maps_dir / "Spikes"
    if spikes.is_dir() and not any(spikes.iterdir()):
        spikes.rmdir()


# --- Steven and the game slots -----------------------------------------------------------------


def sc2_count() -> int:
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq SC2_x64.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return sum(1 for line in out.splitlines() if line.startswith('"SC2_x64.exe"'))


def holders() -> list[dict[str, Any]]:
    """The other runs' slot records (ours left out)."""
    held = []
    for path in slot_paths():
        record = read_lock(path)
        if record is not None and not owner_gone(record) and record.get("pid") != os.getpid():
            held.append(record)
    return held


def a_person(record: dict[str, Any]) -> bool:
    owner = f" {record.get('owner', '')}"
    return any(w in owner for w in PERSON_WORDS) or (
        bool(record.get("exclusive")) and not owner.strip()
    )


def fresh_play_run() -> str | None:
    """A run folder of the main checkout's `copilot play` (runs/2026...) written lately."""
    now = time.time()
    for folder in (MAIN / "runs").glob("2026*"):
        if not folder.is_dir():
            continue
        newest = max((f.stat().st_mtime for f in folder.iterdir()), default=folder.stat().st_mtime)
        if now - newest < FRESH_S:
            return f"{folder} written {now - newest:.0f} s ago"
    return None


def steven(ours: int = 0) -> str | None:
    """Why not to play now because Steven may be (None: go on). `ours`: SC2s of this run."""
    held = holders()
    if any(a_person(r) for r in held):
        return f"a person's game holds a game slot: {held}"
    fresh = fresh_play_run()
    if fresh:
        return f"a play run is fresh: {fresh}"
    if sc2_count() - ours > len(held):
        time.sleep(15.0)  # a test's SC2 closing right after its slot was freed
        held = holders()
        if sc2_count() - ours > len(held):
            return f"an SC2 runs without a game slot ({sc2_count()} SC2, other slots {held})"
    return None


# --- the games ---------------------------------------------------------------------------------


class Watcher(BotAI):
    def __init__(self, marks: tuple[float, ...]) -> None:
        super().__init__()
        self.marks = marks
        self.looks: dict[str, Any] = {}
        self.halls: dict[int, tuple[float, float]] = {}

    async def on_start(self) -> None:
        await self.client.debug_show_map()
        self.looks["our_start"] = [self.start_location.x, self.start_location.y]
        self.looks["sc2_starts"] = [[p.x, p.y] for p in self.game_info.start_locations]

    def _units(self) -> list[tuple[int, str, Any]]:
        out = []
        for u in self.all_units:
            if not 1 <= u.owner_id <= 8:
                continue
            try:
                out.append((u.owner_id, u.type_id.name, u))
            except ValueError:  # a type burnysc2 does not know (2009 on Slowdive)
                continue
        return out

    def _first_look(self) -> None:
        for owner, name, u in self._units():
            if name in HALLS and owner not in self.halls:
                self.halls[owner] = (round(u.position.x, 1), round(u.position.y, 1))
        self.looks["halls"] = {str(p): list(h) for p, h in sorted(self.halls.items())}

    def _look(self) -> dict[str, Any]:
        per: dict[int, dict[str, Any]] = {}
        for owner, name, u in self._units():
            row = per.setdefault(
                owner, {"workers": 0, "structures": 0, "near": 0, "near_buildings": [], "far": 0}
            )
            row["workers"] += name in WORKERS
            if not u.is_structure:
                continue
            row["structures"] += 1
            hall = self.halls.get(owner)
            if hall and math.dist(hall, (u.position.x, u.position.y)) <= NEAR:
                row["near"] += 1
                if (round(u.position.x, 1), round(u.position.y, 1)) != hall:
                    row["near_buildings"].append(name)
            else:
                row["far"] += 1
        return {str(p): r for p, r in sorted(per.items())}

    async def on_step(self, iteration: int) -> None:
        if "halls" not in self.looks and self.time >= 2.0:
            self._first_look()
        for mark in self.marks:
            key = f"t{mark:.0f}"
            if key not in self.looks and self.time >= mark:
                self.looks[key] = self._look()


class Versioned:
    """A replay file in SC2's self-describing ("versioned") encoding, read without its
    protocol's type table: lists, blobs, choices, optionals, structs (field tag: value), ints."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.at = 0

    def done(self) -> bool:
        return self.at >= len(self.data)

    def byte(self) -> int:
        self.at += 1
        return self.data[self.at - 1]

    def vint(self) -> int:
        b = self.byte()
        neg, value, bits = b & 1, (b >> 1) & 0x3F, 6
        while b & 0x80:
            b = self.byte()
            value |= (b & 0x7F) << bits
            bits += 7
        return -value if neg else value

    def skip(self, n: int) -> bytes:
        self.at += n
        return self.data[self.at - n : self.at]

    def val(self) -> Any:
        kind = self.byte()
        if kind == 0:
            return [self.val() for _ in range(self.vint())]
        if kind == 1:
            self.skip((self.vint() + 7) // 8)
            return None
        if kind == 2:
            return self.skip(self.vint()).decode("utf-8", "replace")
        if kind == 3:
            self.vint()
            return self.val()
        if kind == 4:
            return self.val() if self.byte() else None
        if kind == 5:
            return {self.vint(): self.val() for _ in range(self.vint())}
        if kind == 6:
            return self.byte()
        if kind in (7, 8):
            return int.from_bytes(self.skip(4 if kind == 7 else 8), "little")
        if kind == 9:
            return self.vint()
        raise ValueError(f"type {kind} at {self.at}")


def details(replay: Path) -> list[dict[str, Any]]:
    """replay.details' players: name, race, control, teamId."""
    players = Versioned(mpyq.MPQArchive(str(replay)).read_file("replay.details")).val()[0]
    return [
        {"name": p.get(0), "race": p.get(2), "control": p.get(4), "team": p.get(5)} for p in players
    ]


UNIT_BORN, UNIT_INIT = 1, 6  # tracker events: type name 2, player 3, cell x 5, y 6


def built(replay: Path, halls: dict[str, list[float]]) -> dict[str, list[Any]]:
    """Each player's structures begun in the game (tracker UnitInit): [type, cell x, cell y,
    game second, cells from its first town hall]."""
    reader = Versioned(mpyq.MPQArchive(str(replay)).read_file("replay.tracker.events"))
    loop = 0
    out: dict[str, list[Any]] = {}
    while not reader.done():
        loop += reader.val()
        kind = reader.val()
        event = reader.val()
        if kind != UNIT_INIT:
            continue
        owner = str(event[3])
        x, y = event[5], event[6]
        hall = halls.get(owner)
        away = round(math.dist(hall, (x, y)), 1) if hall else None
        out.setdefault(owner, []).append([event[2], x, y, round(loop / 22.4), away])
    return dict(sorted(out.items()))


def annotate(game: dict[str, Any], replay: Path) -> None:
    try:
        game["details"] = details(replay)
        game["built"] = built(replay, game.get("halls", {}))
    except Exception as e:
        game["replay_error"] = f"{type(e).__name__}: {e}"[:200]


def judge(game: dict[str, Any]) -> None:
    halls = {int(p): tuple(h) for p, h in game.get("halls", {}).items()}
    game["on_pin"] = {
        str(p): p in halls and math.dist(halls[p], spot) <= ON_SPOT for p, (_, spot) in PINS.items()
    }
    game["all_pinned"] = all(game["on_pin"].values())
    game["computers_our_side"] = [
        p for p, h in halls.items() if p >= 3 and any(math.dist(h, s) <= ON_SPOT for s in OUR_SIDE)
    ]


async def play(server: Any, run_dir: Path, variant: str, seed: int, seconds: int) -> dict[str, Any]:
    marks = tuple(m for m in (60.0, 90.0) if m <= seconds)
    bot = Watcher(marks)
    players = [
        Bot(Race.Protoss, bot, name="us"),
        *[Computer(Race.Random, Difficulty.Medium, AIBuild.Macro) for _ in range(5)],
    ]
    name = f"Slowdive_s10ac_{variant}"
    game: dict[str, Any] = {"variant": variant, "seed": seed, "seconds": seconds}
    t0 = time.monotonic()
    replay = run_dir / f"{variant}-s{seed}-{seconds}.SC2Replay"
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.get(name), players, False, seed)
        game["result"] = str(await _play_game(players[0], client, False, None, seconds))
        await client.save_replay(str(replay))
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"[:400]
    game.update(bot.looks)
    judge(game)
    if replay.exists():
        annotate(game, replay)
    game["wall_s"] = round(time.monotonic() - t0, 1)
    print(
        json.dumps({k: game.get(k) for k in ("variant", "seed", "halls", "all_pinned", "error")}),
        flush=True,
    )
    return game


async def run(run_dir: Path, games: list[tuple[str, int, int]], log: dict[str, Any]) -> None:
    start = time.monotonic()
    async with SC2Process(fullscreen=False) as server:
        for variant, seed, seconds in games:
            need = GAME_GUESS_S.get(seconds, 15.0 + seconds * 0.5)
            if time.monotonic() - start + need > WALL_S:
                log.setdefault("cut", []).append(f"{variant}:{seed}:{seconds} (wall)")
                continue
            why = steven(ours=1)
            if why:
                log["stopped"] = why
                break
            log["games"].append(await play(server, run_dir, variant, seed, seconds))
            (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    log["wall_s"] = round(time.monotonic() - start, 1)


def parse(tokens: list[str]) -> list[tuple[str, int, int]]:
    games = []
    for token in tokens or DEFAULT:
        variant, seed, *rest = token.split(":")
        if variant not in VARIANTS:
            raise SystemExit(f"variant: one of {', '.join(VARIANTS)}, not {variant!r}")
        games.append((variant, int(seed), int(rest[0]) if rest else 3))
    return games


def annotate_run(run_dir: Path) -> int:
    """--annotate RUN_DIR: the replays' players and structures into an earlier result.json."""
    path = run_dir / "result.json"
    log = json.loads(path.read_text(encoding="utf-8"))
    for game in log["games"]:
        replay = run_dir / f"{game['variant']}-s{game['seed']}-{game['seconds']}.SC2Replay"
        if replay.exists():
            annotate(game, replay)
    path.write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10ac] annotated {len(log['games'])} games: {path}")
    return 0


def main() -> int:
    from copilot.preflight import require

    if sys.argv[1:2] == ["--annotate"]:
        return annotate_run(Path(sys.argv[2]))
    games = parse(sys.argv[1:])
    variants = sorted({v for v, _, _ in games})
    maps_dir = Path(require("Simple64").map_path).parents[1]
    run_dir = WT / "runs" / "spikes" / time.strftime("s10ac-start-loc-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    log: dict[str, Any] = {"games": [], "pins": {str(p): v for p, v in PINS.items()}}
    waited = 0.0
    while True:
        why = steven()
        if why:
            log["stopped"] = why
            break
        if waited > WAIT_S:
            log["stopped"] = f"other tests held the game slots for {WAIT_S:.0f} s"
            break
        try:
            with game_lock(exclusive=False, label="s10ac-startloc spike"):
                log["maps"] = make_maps(maps_dir, variants)
                try:
                    asyncio.run(asyncio.wait_for(run(run_dir, games, log), WALL_S + 15.0))
                except Exception as e:
                    log["error"] = f"{type(e).__name__}: {e}"[:400]
                finally:
                    remove_maps(maps_dir, variants)
            break
        except GameLockHeld:
            time.sleep(20.0)
            waited += 20.0
    log["waited_s"] = waited
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    pinned = {f"{g['variant']}:{g['seed']}": g.get("all_pinned") for g in log["games"]}
    print(f"[s10ac] pinned={pinned} stopped={log.get('stopped')} wall={log.get('wall_s')}s")
    print(f"[s10ac] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
