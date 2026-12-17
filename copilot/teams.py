"""Team games (Steven, 2026-11-25: "can we support 2 V2 OR 3 V3 , OR 4V 4", "start 2 v2 is
fine"): the lineup, the map it needs, and where the enemies start.

  game.mode            1v1 (default), 2v2, 1v2, 1v3 (Steven, 2026-12-14: one of us against
                       two or three Computers; deviation 302); 3v3 and 4v4 are accepted and
                       refused when a game starts (no map has 6 or 8 start locations yet)
  game.allies          the Computers on our side (2v2: one; 1v2, 1v3: none); game.opponents:
                       on theirs (two, two, three: config.TEAM_SIDES)
  CLI                  --mode 2v2 --ally RACE[:DIFFICULTY[:AIBUILD]]
                       --vs RACE[:DIFFICULTY[:AIBUILD]],RACE[...]  (`parse_specs`; a missing
                       part: --difficulty / --ai-build, else the config's)

The API has no team setting (spike S8): the teams come from the map's script, a team map made
by `copilot maps make-team MAP 2v2` (copilot/team_maps.py) in Maps/Teams/. It makes players 1
and 2 allies with shared vision, 3 and 4 allies, the two pairs enemies; burnysc2 numbers the
players in list order and we come first, so the list is [us, ally, enemy, enemy]
(`player_list`). 1v2 and 1v3 (`make-team MAP 1v3`): players 2 and 3 (and 4) allies, all
enemies of player 1; the list is [us, enemy, enemy(, enemy)]; on a map with four start
locations a 1v2 leaves one empty. `map_problem` refuses a team mode on a melee map, and a
team map in 1v1 (its script would make the opponent, player 2, our ally). Our result is the
team's: SC2 ends the game when a side is gone, and Victory or Defeat is the same for both of a
pair (S8).

Start locations are random. `enemy_starts` is the other start locations without the allies'
(their town halls are seen from the start: shared vision); `nearest_enemy_start` the closest
of those to a point. 1v1: the one enemy start, as before.

Allies (every race; Zerg's Z33 first, copilot/races/zerg_team.py until 2026-11-26): burnysc2
keeps no list of allies. An ally's units are in `bot.all_units` with alliance 2 (Ally), and in
neither the copilot's own units nor its enemies (the snapshot takes all_own_units and
enemy_units: never threats; Snapshot.allies has them). `ally_halls` / `ally_buildings` read
them from the bot; auto_creep (its fronts, an ally's base and buildings kept off) and Zerg's
coach (a free base for a hatchery) use them in their bot_query.
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from copilot.config import TEAMMATE_MODES, GameConfig, players_in

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.player import Bot, Computer, Human
    from sc2.position import Point2

    from copilot.snapshot import Snapshot

Point = tuple[float, float]
TEAM_FOLDER = "Teams"
MARKER = re.compile(r"// Teams (\d+v\d+) \(copilot\.team_maps\)")
NEAR_START = 12.0  # an allied town hall this close to a start location started there


class TeamError(ValueError):
    """A lineup or map that cannot be played (before SC2 starts)."""


# ---------------------------------------------------------------- the lineup


def parse_spec(text: str, difficulty: str | None, ai_build: str | None) -> dict[str, str]:
    """RACE[:DIFFICULTY[:AIBUILD]] -> an OpponentConfig's fields (a missing part: the
    defaults given, else left to the config's)."""
    parts = [p.strip() for p in text.split(":")]
    if not parts[0] or len(parts) > 3:
        raise TeamError(f"{text!r}: RACE[:DIFFICULTY[:AIBUILD]], e.g. zerg:Hard:Rush")
    out = {"race": parts[0].lower()}
    diff = parts[1] if len(parts) > 1 and parts[1] else difficulty
    build = parts[2] if len(parts) > 2 and parts[2] else ai_build
    if diff:
        out["difficulty"] = diff
    if build:
        out["ai_build"] = build
    return out


def parse_specs(
    text: str | None, difficulty: str | None = None, ai_build: str | None = None
) -> list[dict[str, str]]:
    """A comma list of specs (`parse_spec`); None or empty: none."""
    return [parse_spec(t, difficulty, ai_build) for t in (text or "").split(",") if t.strip()]


def describe(game: GameConfig) -> str:
    """'with protoss Medium vs zerg Hard (Rush), terran Hard (Rush)' for a team mode."""

    def one(o: Any) -> str:
        build = "" if o.ai_build == "RandomBuild" else f" ({o.ai_build})"
        return f"{o.race} {o.difficulty}{build}"

    allies, opponents = game.lineup()
    mates = f"with {', '.join(one(a) for a in allies)} " if allies else ""
    return f"{game.mode} {mates}vs {', '.join(one(o) for o in opponents)}"


def lineup_record(game: GameConfig) -> dict[str, Any]:
    """For the summary and runs/index.jsonl."""
    allies, opponents = game.lineup()
    return {
        "mode": game.mode,
        "allies": [a.model_dump() for a in allies],
        "opponents": [o.model_dump() for o in opponents],
    }


def seed_kind(races: Sequence[str]) -> Literal["random", "set"] | None:
    """Which of a map's team_seeds lists fits these Computers: "random" (every one random),
    "set" (none random); None: a mix, which no list fits (SC2's random races and set ones
    start in other places: spike S10u)."""
    randoms = [r == "random" for r in races]
    return "random" if all(randoms) else None if any(randoms) else "set"


def checked_seeds(
    mode: str, map_name: str, races: Sequence[str], team_seeds: Mapping[str, Any]
) -> list[int]:
    """2v3, 2v4: the map's seeds that start every one of these Computers across the map
    (deviations 334, 349); [] for another mode, a mix of random and set races, or a map and
    races with none checked."""
    kind = seed_kind(races)
    if mode not in TEAMMATE_MODES or kind is None:
        return []
    return list(team_seeds.get(map_name, {}).get(kind) or [])


def team_seed(game: GameConfig, k: int | None = None) -> int | None:
    """SC2's random seed for a 2v3 or 2v4 game: one of game.team_seeds for its map and the
    Computers' races (`seed_kind`), the k-th (a simtest's seed) or one at random; else None
    (SC2's own starts; deviation 334)."""
    races = [o.race for o in game.lineup()[1]]
    seeds = checked_seeds(game.mode, game.map, races, game.team_seeds)
    if not seeds:
        return None
    return seeds[k % len(seeds)] if k is not None else random.choice(seeds)


def starts_risk(
    mode: str, map_name: str, races: Sequence[str], team_seeds: Mapping[str, Any]
) -> Literal["mixed", "unchecked"] | None:
    """2v3, 2v4 (deviation 349): why a Computer may start on our side: "mixed" (random and set
    races together: no seed list fits), "unchecked" (no seeds checked for the map and these
    races); None: a checked seed starts them all across, or not a 2v3 or 2v4."""
    if mode not in TEAMMATE_MODES:
        return None
    if seed_kind(races) is None:
        return "mixed"
    return None if checked_seeds(mode, map_name, races, team_seeds) else "unchecked"


def game_starts_risk(game: GameConfig) -> Literal["mixed", "unchecked"] | None:
    races = [o.race for o in game.lineup()[1]]
    return starts_risk(game.mode, game.map, races, game.team_seeds)


def starts_warning(risk: str, mode: str, language: str) -> str:
    """The start window's and `copilot play`'s words for a starts_risk (config/ui.*.yaml)."""
    from copilot.ui_text import ui_words

    key = {"mixed": "starts_mixed", "unchecked": "starts_unchecked"}[risk]
    return ui_words(language)(key, mode=mode)


def player_list(game: GameConfig, bot: Any) -> list[Human | Bot | Computer]:
    """[us, allies..., opponents...]: SC2 numbers them in this order (we are player 1), and a
    team map's script pairs them (1 and 2 against 3 and 4)."""
    from sc2.data import AIBuild, Difficulty, Race
    from sc2.player import Bot, Computer

    def computer(o: Any) -> Computer:
        return Computer(
            Race[o.race.capitalize()], Difficulty[o.difficulty], ai_build=AIBuild[o.ai_build]
        )

    allies, opponents = game.lineup()
    us: list[Human | Bot | Computer] = [Bot(Race[game.race.capitalize()], bot)]
    return us + [computer(a) for a in allies] + [computer(o) for o in opponents]


# ---------------------------------------------------------------- the map


def team_map_kind(script: str) -> str | None:
    """The team mode a map script was made for (copilot/team_maps.py's marker), else None."""
    found = MARKER.search(script)
    return found.group(1) if found else None


def read_kind(path: Path) -> str | None:
    """The team mode of the map file (its MapScript.galaxy), else None."""
    return read_team_map(path)[0]


def read_team_map(path: Path) -> tuple[str | None, bytes]:
    """The map file's team mode (else None) and its MapInfo (the player slots)."""
    kind, info, _, _ = read_team_map_full(path)
    return kind, info


def read_team_map_full(path: Path) -> tuple[str | None, bytes, bool, bool]:
    """The map file's team mode (else None), its MapInfo, whether it is a teammate map
    (copilot/team_maps.py: player 2 commanded by the copilot) and whether it is current: its
    gate opens on the signal unit's STOP (S10w; before 2026-12-16 on a debug request) and the
    campaign AI leaves the teammate's army alone (S10x)."""
    from copilot import mpq
    from copilot.team_maps import ARMY_SCRIPT, GATE_SIGNAL, TEAMMATE_MARKER

    files = mpq.read_all(path)
    script = files.get("MapScript.galaxy", b"").decode("utf-8", "replace")
    kind, info = team_map_kind(script), files.get("MapInfo", b"")
    current = GATE_SIGNAL in script and ARMY_SCRIPT in script
    return kind, info, TEAMMATE_MARKER in script, current


def map_problem(
    mode: str, map_name: str, map_path: Path | None, teammate: bool = False
) -> str | None:
    """Why this mode cannot be played on this map (None: it can). Only maps in Maps/Teams/
    are read: a melee map is never a team map. `teammate`: the ally is the copilot's
    teammate (game.allies[0].controller), which needs a teammate map; a Computer ally
    needs one that is not (its AI is off there)."""
    players = players_in(mode)
    in_teams = map_path is not None and map_path.parent.name == TEAM_FOLDER
    kind, map_info, is_teammate, current = (
        read_team_map_full(map_path)
        if in_teams and map_path is not None
        else (None, b"", False, False)
    )
    if mode == "1v1":
        if kind is not None:
            return (
                f"{map_name} is a {kind} team map: its script makes player 2, the opponent, "
                "our ally; play 1v1 on a melee map (Simple64...)"
            )
        return None
    if players > 4 and mode not in TEAMMATE_MODES:  # 2v3, 2v4: the 4v4 maps (deviation 330)
        return (
            f"{mode} needs a map with {players} start locations whose script sets the teams "
            f"(Maps/{TEAM_FOLDER}/*_{mode}); there is none yet (the installed maps have at most 4)"
        )
    if kind != mode:
        what = f"a {kind} team map" if kind else "a melee map: SC2 would play it free-for-all"
        return (
            f"{mode} needs a team map whose script sets the teams (Maps/{TEAM_FOLDER}/*_{mode}, "
            f"made by `copilot maps make-team Flat64 {mode}`); {map_name} is {what}"
        )
    from copilot.team_maps import slots_problem

    problem = slots_problem(map_name, map_info, mode)  # a team map made before make-team checked
    if problem:
        return f"{problem}: make it from a map made for {players} players"
    if teammate and not is_teammate:
        return (
            f"the teammate needs a teammate map (Maps/{TEAM_FOLDER}/*_{mode}_teammate, made by "
            f"`copilot maps make-team Flat64 {mode} --teammate`); {map_name} is not one"
        )
    if teammate and not current:  # S10w, S10x
        source = map_name.removesuffix("_teammate").rsplit("_", 1)[0]
        flag = " --teammate" if mode == "2v2" else ""
        return (
            f"{map_name} was made before 2026-12-16: its gate prints a CHEAT line in the chat "
            "for each of the teammate's purchases, and the computer's AI commands the "
            "teammate's army too; make it again with "
            f"`copilot maps make-team {source} {mode}{flag}`"
        )
    if is_teammate and not teammate:
        return (
            f"{map_name} is a teammate map: its script turns player 2's AI off, so a Computer "
            f"ally would not play; use {map_name.removesuffix('_teammate')} or --teammate"
        )
    return None


def teammate_map(map_name: str) -> str:
    """The teammate version of a 2v2 team map's name (Flat64_2v2 -> Flat64_2v2_teammate); a
    name that already is one, or no 2v2 map, stays."""
    if map_name.endswith("_2v2"):
        return f"{map_name}_teammate"
    return map_name


# ---------------------------------------------------------------- where the enemies start


def enemy_start_points(
    starts: Sequence[Point], allied_halls: Iterable[Point], near: float = NEAR_START
) -> list[Point]:
    """The start locations (not ours) where no allied town hall stands."""
    halls = list(allied_halls)

    def taken(p: Point) -> bool:
        return any((p[0] - h[0]) ** 2 + (p[1] - h[1]) ** 2 <= near * near for h in halls)

    return [p for p in starts if not taken(p)]


def enemy_starts(bot: BotAI) -> list[Point2]:
    """Where the enemies may have started: burnysc2's enemy_start_locations without the
    allies' (1v1: the one). Before an ally's town hall is seen, all of the others."""
    from sc2.position import Point2

    starts = [point(p) for p in bot.enemy_start_locations]
    return [Point2(p) for p in enemy_start_points(starts, ally_halls(bot))]


def far_side(ours: Point, starts: Sequence[Point]) -> list[Point]:
    """The starts across the map from `ours`: those nearer the start farthest from ours than
    to ours (a 4v4 map's two sides; Slowdive: one side's mains 21-53 apart, the sides 150 or
    more)."""
    if not starts:
        return []
    far = max(starts, key=lambda p: math.dist(p, ours))
    return [p for p in starts if math.dist(p, far) < math.dist(p, ours)]


def forget_own_start(bot: BotAI, whole_side: bool = False) -> bool:
    """2v3, 2v4: the map may move our starting units to another start location (deviation
    330, copilot/team_maps.py). burnysc2 takes our start from our town hall, but its enemy
    starts are SC2's, which leave out only where SC2 put us: our new spot is dropped from them
    (the old one is free or the teammate's). `whole_side` (a checked seed started every
    Computer across the map, deviation 349): every start on our side too, so the enemy main,
    the plan's targets and scouting never aim at an empty start next door. True if any was
    dropped."""
    ours = bot.start_location
    if ours is None:
        return False
    starts = list(bot.game_info.start_locations)
    kept = [p for p in starts if p.distance_to(ours) > 3.0]
    if whole_side:
        across = far_side(point(ours), [point(p) for p in kept])
        kept = [p for p in kept if point(p) in across]
    if len(kept) == len(starts):
        return False
    bot.game_info.start_locations = kept
    return True


# ---------------------------------------------------------------- allies


def point(p: Any) -> Point:
    return (float(p.x), float(p.y))


def ally_units(bot: Any) -> list[Any]:
    """The allies' units and buildings (none in a 1v1, nor from a bot stub without units),
    without a teammate map's bank markers (copilot/team_maps.py, S10m)."""
    from copilot.team_maps import bank_marker

    return [
        u
        for u in getattr(bot, "all_units", ())
        if u.alliance == ALLY and bank_marker(getattr(u, "health_max", 0.0)) is None
    ]


def ally_halls(bot: Any) -> list[Point]:
    """Where the allies' townhalls stand."""
    return [
        point(u.position) for u in ally_units(bot) if u.is_structure and u.type_id.name in TOWNHALLS
    ]


def ally_buildings(bot: Any) -> list[tuple[Point, float]]:
    """The allies' buildings: (center, radius), kept off as your own (auto_creep)."""
    return [(point(u.position), float(u.radius)) for u in ally_units(bot) if u.is_structure]


# ---------------------------------------------------------------- free bases

TAKEN_WITHIN = 6.0  # a base with a townhall this close is taken (Zerg's coach first)


def _gap(p: Point, q: Point) -> float:
    return float(((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5)


def free_bases(
    expansions: Sequence[Point],
    taken: Sequence[Point],
    start: Point,
    enemies: Sequence[Point],
    *,
    near: Sequence[Point] = (),
    within: float | None = None,
    threats: Sequence[Point] = (),
    safe_distance: float = 0.0,
) -> list[Point]:
    """The map's bases nobody holds, for every race (Zerg's coach first, Z33): no townhall of
    `taken` (yours, an ally's, a seen enemy's) within TAKEN_WITHIN; nearer to `start` than to
    every enemy start; no threat within `safe_distance`. Nearest first: to the nearest of
    `near` (your townhalls) when given, else to `start`; with `within`, only that close."""

    def gap(e: Point) -> float:
        return min(_gap(e, p) for p in near) if near else _gap(e, start)

    out: list[Point] = []
    for e in sorted(expansions, key=gap):
        if within is not None and gap(e) > within:
            break
        if any(_gap(e, p) < TAKEN_WITHIN for p in taken):
            continue
        if any(_gap(e, x) <= _gap(e, start) for x in enemies):
            continue
        if any(_gap(e, t) < safe_distance for t in threats):
            continue
        out.append(e)
    return out


def free_bases_in(
    snap: Snapshot,
    *,
    near: Sequence[Point] = (),
    within: float | None = None,
    threats: Sequence[Point] = (),
    safe_distance: float = 0.0,
) -> list[Point] | None:
    """`free_bases` from what the snapshot has: its bases, every townhall of ours, the
    allies' and the enemy's seen ones, our start and the enemy starts; `near`, `within`,
    `threats` and `safe_distance` as free_bases' (Zerg's coach: its hatcheries, the enemies in
    sight). None when it does not know the map's bases or our start (tests, a map burnysc2
    finds no bases on)."""
    if not snap.expansions or snap.base is None:
        return None
    taken = [u.position for u in snap.own.values() if u.type_name in TOWNHALLS]
    taken += [a.position for a in snap.allies if a.is_structure and a.type_name in TOWNHALLS]
    taken += list(snap.enemy_halls)
    return free_bases(
        snap.expansions,
        taken,
        snap.base.start,
        snap.enemy_starts,
        near=near,
        within=within,
        threats=threats,
        safe_distance=safe_distance,
    )


def nearest(p: Point, points: Sequence[Point]) -> Point | None:
    """The point of `points` closest to `p` (None: none)."""
    return min(points, key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2) if points else None


def nearest_enemy_start(bot: BotAI, point: Point2 | Point) -> Point2 | None:
    """The enemy start closest to `point` (None: none known)."""
    starts = enemy_starts(bot)
    if not starts:
        return None
    x, y = (point[0], point[1])
    return min(starts, key=lambda p: (p.x - x) ** 2 + (p.y - y) ** 2)


def enemy_main_start(bot: Any) -> Point2 | None:
    """The plan's enemy main: the enemy start nearest our main. 2v3, 2v4 (deviation 349): the
    nearest across the map. Our side has room for at most two Computers besides our pair, so
    the far side always has the rest; one on our side (a lineup with no checked seed) is
    still in the enemy starts the scout looks at, but the next start on our side is as likely
    empty (Steven's 2v4, runs/20261216-134841: (202.5, 52.5), the teammate's old start)."""
    ours = bot.start_location
    if ours is None:
        return None
    cfg = getattr(bot, "cfg", None)
    if cfg is None or cfg.game.mode not in TEAMMATE_MODES:
        return nearest_enemy_start(bot, ours)
    starts = enemy_starts(bot)
    across = far_side(point(ours), [point(p) for p in starts])
    starts = [p for p in starts if point(p) in across] or starts
    if not starts:
        return None
    return min(starts, key=lambda p: (p.x - ours.x) ** 2 + (p.y - ours.y) ** 2)


ALLY = 2  # Unit.alliance (s2clientprotocol Alliance.Ally)
TOWNHALLS = frozenset(
    {
        "COMMANDCENTER",
        "COMMANDCENTERFLYING",
        "ORBITALCOMMAND",
        "ORBITALCOMMANDFLYING",
        "PLANETARYFORTRESS",
        "NEXUS",
        "HATCHERY",
        "LAIR",
        "HIVE",
    }
)
