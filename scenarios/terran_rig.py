"""Shared parts of the Terran skill scenarios (terran_mule, terran_scan, terran_stim,
terran_siege, terran_deploy; 2026-11-26): an orbital at the natural, the arena (no bases, no
workers), the game's own list of a unit's abilities (rule 3: query_available_abilities), numbers
from the game data, the on/off plan of --compare, and the run / report wrapper. Test rig only:
it orders the opponent's units (under debug_control_enemy), never ours (the synthetic human
does, as the human would).

The arena (Steven, 2026-11-26: fights straight away, units made and two armies set up, not
from mining at the base each time: "these have nothing to do with the buildings"): scan, stim,
siege and deploy start without mining. scan, stim and siege are not `micro_only`: those skills
are Terran's macro behaviors (its RaceProfile), and micro_only builds none. So the race plays,
with every other macro behavior, the coach and auto_group off (SILENT), and `Arena` clears both
bases. terran_deploy is micro_only (auto_deploy runs there too: deviation 183). Until the
shared scenarios/arena.py (the Protoss session) is in try-all.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.protoss_rig import Rig

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

ENERGY, LIFE = 1, 2  # debug_set_unit_value
# Everything but the skill under test is off, so on and off trials differ in that alone
QUIET = {"auto_supply", "auto_worker", "auto_gas", "auto_repair"}
SKILLS = ("auto_mule", "auto_scan", "auto_stim")
# the shared auto_deploy (macro.auto_deploy): tanks and mines (deviation 183)
DEPLOY = "auto_deploy"
# off for every scenario: no one hears the coach, nothing is grouped (only the skill acts)
SILENT: dict[str, Any] = {"coach": {"enabled": False}, "auto_group": {"enabled": False}}
WORKER_TYPES = frozenset({UnitTypeId.SCV, UnitTypeId.MULE, UnitTypeId.DRONE, UnitTypeId.PROBE})
GONE_TYPES = WORKER_TYPES | {
    UnitTypeId.COMMANDCENTER,
    UnitTypeId.HATCHERY,
    UnitTypeId.LARVA,
    UnitTypeId.EGG,
    UnitTypeId.OVERLORD,
    UnitTypeId.QUEEN,
    UnitTypeId.EXTRACTOR,
    UnitTypeId.SPAWNINGPOOL,
}
ARENA_READY_S = 5.0  # the enemy base never showed: go on anyway (noted)


class Arena:
    """Both bases cleared before the fights: one building of each side stays far from the
    arena (SC2 ends a game when a side has none: an own supply depot behind our main, an enemy
    evolution chamber behind theirs), every worker, command center, hatchery, larva, egg,
    overlord and queen dies. The map is shown for that step only (the enemy's base is in the
    fog), then the camera goes to the arena."""

    def __init__(self, keep_map: bool = False) -> None:
        self.keep_map = keep_map  # the map stays shown (terran_siege: the army's vision)
        self.ready = False
        self.started: float | None = None
        self.killed = 0
        self.note = ""

    async def start(self, bot: CopilotBot) -> None:
        from scenarios.common import player

        own = player(bot.player_id)
        enemy = player(3 - bot.player_id)
        center = bot.game_info.map_center
        ours = bot.start_location.towards(center, -7)
        theirs = bot.enemy_start_locations[0].towards(center, -7)
        keep = [
            (UnitTypeId.SUPPLYDEPOT, 1, ours, own),
            (UnitTypeId.EVOLUTIONCHAMBER, 1, theirs, enemy),
        ]
        await bot.client.debug_create_unit(keep)
        await bot.client.debug_show_map()

    async def step(self, bot: CopilotBot, camera: Point2) -> bool:
        """True once the arena is clear (the scenario starts its trials then)."""
        if self.ready:
            return True
        t = bot.time
        if self.started is None:
            self.started = t
        enemy_base = bot.enemy_structures(UnitTypeId.HATCHERY)
        if not enemy_base and t - self.started < ARENA_READY_S:
            return False  # the shown map comes in the next observation
        if not enemy_base:
            self.note = "the enemy base never showed: only ours cleared"
        tags = [u.tag for u in bot.all_units if u.type_id in GONE_TYPES and not u.is_mine]
        tags += [u.tag for u in bot.all_own_units if u.type_id in GONE_TYPES]
        if tags:
            await bot.client.debug_kill_unit(list(set(tags)))
        self.killed = len(set(tags))
        if not self.keep_map:
            await bot.client.debug_show_map()  # off again
        await bot.client.move_camera(camera)
        self.ready = True
        return True


def plan(trials: int, compare: bool, most: int) -> list[bool]:
    """The trials, True = the skill on: on, off, on, off... with --compare. At most `most` a
    side, so one scenario stays within 3 minutes (Steven, 2026-11-23)."""
    n = max(1, min(trials, most))
    return [True, False] * n if compare else [True] * n


def set_mode(bot: CopilotBot, skill: str, on: bool) -> None:
    """The rig flips the mode (as `!stim off` would; scenarios/auto_cancel.py does the same)."""
    bot.copilot.switches.set_mode(skill, "auto" if on else "off")


async def available(bot: CopilotBot, tags: Iterable[int]) -> dict[int, list[int]]:
    """The abilities the game says each unit can use now (raw ids: burnysc2's AbilityId fails
    on ids newer than it)."""
    from s2clientprotocol import query_pb2 as query_pb

    wanted = list(tags)
    if not wanted:
        return {}
    result = await bot.client._execute(
        query=query_pb.RequestQuery(
            abilities=[query_pb.RequestQueryAvailableAbilities(unit_tag=t) for t in wanted],
            ignore_resource_requirements=False,
        )
    )
    return {b.unit_tag: sorted(a.ability_id for a in b.abilities) for b in result.query.abilities}


def weapon_range(bot: CopilotBot, type_id: UnitTypeId) -> float | None:
    """The unit type's longest weapon range in the game data."""
    data = bot.game_data.units.get(type_id.value)
    weapons = list(data._proto.weapons) if data is not None else []
    return max((float(w.range) for w in weapons), default=None)


def effect_radius(bot: CopilotBot, name_part: str) -> dict[str, float]:
    """Effects in the game data whose name has `name_part`: name -> radius."""
    proto = getattr(bot.game_data, "_proto", None)
    effects = list(getattr(proto, "effects", [])) if proto is not None else []
    return {
        e.name: round(float(e.radius), 2) for e in effects if name_part.lower() in e.name.lower()
    }


def natural(bot: CopilotBot) -> Point2:
    """The expansion nearest our start that is not the main."""
    start = bot.start_location
    spots: list[Point2] = sorted(bot.expansion_locations_list, key=lambda p: p.distance_to(start))
    return spots[1]


def refusals(bot: CopilotBot, behavior: str) -> dict[str, int]:
    """The game's refusals of this behavior's commands, by result."""
    out = {}
    for key, n in bot.copilot.ledger.stats.refused_by_game.items():
        who, _, result = key.partition("/")
        if who == behavior:
            out[result] = n
    return out


def acquired(bot: CopilotBot, behavior: str) -> int:
    return int(bot.copilot.stats.acquires.get(behavior, 0))


def run_scenario(
    cfg: Config,
    name: str,
    rig: Rig,
    skill: str,
    game_limit_s: int,
    overrides: dict[str, Any] | None = None,
    arena: bool = True,
) -> int:
    """One game, Terran vs a VeryEasy Zerg on Simple64 without realtime; prints the report.
    The other Terran skills, auto_deploy (unless it is `skill`), QUIET, the coach and
    auto_group are off; `skill` starts on auto (the rig flips it). `arena`: idle_worker off too
    (no workers: the rig's Arena)."""
    races = {s: {"mode": "auto" if s == skill else "off"} for s in SKILLS}
    off = QUIET | {"idle_worker"} if arena else QUIET
    macro = {m: {"mode": "off"} for m in off}
    macro[DEPLOY] = {"mode": "auto" if skill == DEPLOY else "off"}
    changes: dict[str, Any] = {
        "game": {"race": "terran", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "macro": macro,
        "races": {"terran": races},
        **SILENT,
    }
    if overrides:
        changes.update(overrides)
    played = with_overrides(cfg, changes)
    outcome = run_copilot_game(
        played,
        realtime=False,
        run_prefix=f"scenario-{name}",
        scenario=rig,
        game_time_limit=game_limit_s,
        random_seed=1,
    )
    results = rig.report(outcome.error)
    results["wall_s"] = outcome.wall_seconds
    results["details"] = str(outcome.run_dir / "scenario.json")
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[{name}] result")
    for key, value in results.items():
        if key not in ("scenario", "trials"):
            print(f"  {key}: {value}")
    for trial in results.get("trials", []):
        print(f"  trial: {trial}")
    print(flush=True)
    if outcome.error:
        return 1
    return 0 if results.get("verdict") == "PASS" else 1
