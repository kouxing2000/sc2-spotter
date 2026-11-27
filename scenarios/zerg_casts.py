"""zerg_casts: what the three Zerg casts the copilot uses are in this SC2 (rule 3): Transfusion
(1664), Corrosive Bile (2338) and the lurker's burrow (2108 / 2110). An investigation, not a
regression test (docs/test-audit.md). Simple64, unattended, not realtime, the copilot's assists
off; about 30 s.

  setup   by debug: a queen (energy set to 200), a roach (life set to 30), a ravager, a lurker
          and overlords; for the opponent an empty bunker 8.5 from the ravager (out of reach)
  look    the game data: each ability's cast range, the lurker's (burrowed) and the ravager's
          weapons, the queen's energy; the available-abilities query for the queen, the
          ravager and the lurker (raw ids with their game-data names)
  try     one raw command each (SC2's answer kept), watched by tag every step:
          transfuse   the queen on the roach: the roach's life at once and 8 s later, the
                      queen's energy spent, the buff on the roach and how long
          bile        the ravager at the bunker's spot: when the effect (RAVAGERCORROSIVEBILECP)
                      shows and goes, when and how much the bunker loses
          burrow      the lurker down: when it is LURKERMPBURROWED, its abilities and ground
                      range then; a move order to it burrowed (SC2's answer, does it move or
                      come up); then up: when it is LURKERMP again
PASS when SC2 lists and accepts each of the four, and each has its effect. The numbers go into
docs/races/zerg.md (Z40) and the three behaviors' configs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.data import ActionResult
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.trials import quiet
from scenarios.zerg_common import MICRO_OFF, PLAIN

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

TRANSFUSE, BILE, BURROW_DOWN, BURROW_UP, MOVE = 1664, 2338, 2108, 2110, 16
BILE_EFFECT = "RAVAGERCORROSIVEBILECP"
SETUP_S, LOOK_S, TRANSFUSE_S, BILE_S, BURROW_S = 1.0, 3.0, 4.0, 6.0, 8.0
AGAIN_S = 20.0  # the creep test (after the first transfusion's buff)
MOVE_AFTER_S = 3.0  # after the lurker is burrowed: the move order
UP_AFTER_S = 3.0  # after the move order: burrow up
END_S = 35.0
LOOPS = 22.4
ENERGY, LIFE = 1, 2  # debug_set_unit_value


@dataclass
class Results:
    game_data: dict[str, Any] = field(default_factory=dict)
    listed: dict[str, list[str]] = field(default_factory=dict)
    answers: dict[str, list[str]] = field(default_factory=dict)
    transfuse: dict[str, Any] = field(default_factory=dict)
    bile: dict[str, Any] = field(default_factory=dict)
    burrow: dict[str, Any] = field(default_factory=dict)
    ok: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def link(bot: CopilotBot, raw: int) -> str:
    a = bot.game_data.abilities.get(raw)
    return a._proto.link_name if a is not None else "?"


class ZergCastsScenario:
    def __init__(self) -> None:
        self.results = Results()
        self.finished = False
        self.tags: dict[str, int] = {}
        self.done: set[str] = set()
        self._bile_loop = 0
        self._burrowed_at = 0.0
        self._moved_at = 0.0
        self._again_at = 0.0
        self._known: set[int] = set()

    async def on_start(self, bot: CopilotBot) -> None:
        # the copilot stays out of it: its macro would spend the bank, its micro move the units
        quiet(bot, micro_off=MICRO_OFF)
        bot.telemetry.emit("scenario_start", scenario="zerg_casts")

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if "setup" not in self.done and t >= SETUP_S:
            await self._setup(bot)
        elif "values" not in self.done and t >= SETUP_S + 1:
            await self._values(bot)
        elif "look" not in self.done and t >= LOOK_S and self._found(bot):
            await self._look(bot)
        elif "look" in self.done:
            await self._try(bot, t)
            self._watch(bot, t)
        if t >= END_S:
            self._finish()
            await bot.client.leave()

    async def _setup(self, bot: CopilotBot) -> None:
        me, foe = player(bot.player_id), player(3 - bot.player_id)
        start, center = bot.start_location, bot.game_info.map_center
        here = start.towards(center, 8)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.QUEEN, 1, here, me),
                (UnitTypeId.ROACH, 1, here.offset(Point2((1.5, 0))), me),
                (UnitTypeId.RAVAGER, 1, here.offset(Point2((0, 3))), me),
                (UnitTypeId.LURKERMP, 1, here.offset(Point2((-3, 0))), me),
                (UnitTypeId.OVERLORD, 3, start, me),
                (UnitTypeId.BUNKER, 1, here.offset(Point2((0, 11.5))), foe),
            ]
        )
        self.done.add("setup")

    def _found(self, bot: CopilotBot) -> bool:
        for name, kind in (
            ("queen", UnitTypeId.QUEEN),
            ("roach", UnitTypeId.ROACH),
            ("ravager", UnitTypeId.RAVAGER),
            ("lurker", UnitTypeId.LURKERMP),
        ):
            units = bot.units(kind)
            if units and name not in self.tags:
                self.tags[name] = units.first.tag
        bunkers = bot.enemy_structures(UnitTypeId.BUNKER)
        if bunkers:
            self.tags["tank"] = bunkers.first.tag
        return {"queen", "roach", "ravager", "lurker", "tank"} <= set(self.tags)

    async def _values(self, bot: CopilotBot) -> None:
        if not self._found(bot):
            return
        await bot.client.debug_set_unit_value([self.tags["queen"]], ENERGY, 200)
        await bot.client.debug_set_unit_value([self.tags["roach"]], LIFE, 30)
        self.done.add("values")

    async def _look(self, bot: CopilotBot) -> None:
        from s2clientprotocol import query_pb2 as query_pb

        r = self.results
        for raw in (TRANSFUSE, BILE, BURROW_DOWN, BURROW_UP):
            a = bot.game_data.abilities.get(raw)
            if a is not None:
                p = a._proto
                r.game_data[f"{raw} {p.link_name}"] = {
                    "cast_range": round(p.cast_range, 2),
                    "available": p.available,
                    "button": p.button_name,
                }
        for kind in (
            UnitTypeId.LURKERMPBURROWED,
            UnitTypeId.LURKERMP,
            UnitTypeId.RAVAGER,
            UnitTypeId.QUEEN,
        ):
            data = bot.game_data.units.get(kind.value)
            if data is not None:
                weapons = [
                    {"range": round(w.range, 2), "damage": w.damage, "speed": round(w.speed, 2)}
                    for w in data._proto.weapons
                ]
                r.game_data[kind.name] = {"weapons": weapons, "armor": data._proto.armor}
        queen = bot.units.find_by_tag(self.tags["queen"])
        if queen is not None:
            r.game_data["queen energy"] = [queen.energy, queen.energy_max]
        tags = [self.tags[n] for n in ("queen", "ravager", "lurker")]
        res = await bot.client._execute(
            query=query_pb.RequestQuery(
                abilities=[query_pb.RequestQueryAvailableAbilities(unit_tag=t) for t in tags],
                ignore_resource_requirements=False,
            )
        )
        by_tag = {b.unit_tag: [a.ability_id for a in b.abilities] for b in res.query.abilities}
        for name in ("queen", "ravager", "lurker"):
            ids = [i for i in by_tag.get(self.tags[name], []) if i not in PLAIN]
            r.listed[name] = [f"{i} {link(bot, i)}" for i in ids]
        self.done.add("look")

    async def _raw(
        self, bot: CopilotBot, name: str, raw: int, tag: int, **target: Any
    ) -> list[str]:
        from s2clientprotocol import raw_pb2 as raw_pb
        from s2clientprotocol import sc2api_pb2 as sc_pb

        cmd = raw_pb.ActionRawUnitCommand(ability_id=raw, unit_tags=[tag])
        if "unit" in target:
            cmd.target_unit_tag = target["unit"]
        if "point" in target:
            cmd.target_world_space_pos.x, cmd.target_world_space_pos.y = target["point"]
        action = sc_pb.Action(action_raw=raw_pb.ActionRaw(unit_command=cmd))
        res = await bot.client._execute(action=sc_pb.RequestAction(actions=[action]))
        answer = [ActionResult(x).name for x in res.action.result]
        self.results.answers[name] = answer
        return answer

    async def _try(self, bot: CopilotBot, t: float) -> None:
        r = self.results
        if "again" not in self.done and t >= AGAIN_S:
            await self._again(bot, t)
        if "transfuse" not in self.done and t >= TRANSFUSE_S:
            roach = bot.units.find_by_tag(self.tags["roach"])
            queen = bot.units.find_by_tag(self.tags["queen"])
            if roach is not None and queen is not None:
                r.transfuse.update(life_before=roach.health, energy_before=queen.energy, sent=t)
                await self._raw(bot, "transfuse", TRANSFUSE, queen.tag, unit=roach.tag)
            self.done.add("transfuse")
        if "bile" not in self.done and t >= BILE_S:
            tank = bot.enemy_structures.find_by_tag(self.tags["tank"])
            ravager = bot.units.find_by_tag(self.tags["ravager"])
            if tank is not None and ravager is not None:
                r.bile.update(
                    tank_before=tank.health,
                    distance=round(ravager.distance_to(tank), 2),
                    sent=t,
                )
                self._bile_loop = bot.state.game_loop
                at = (tank.position.x, tank.position.y)
                await self._raw(bot, "bile", BILE, ravager.tag, point=at)
            self.done.add("bile")
        lurker = bot.units.find_by_tag(self.tags["lurker"])
        if "down" not in self.done and t >= BURROW_S and lurker is not None:
            r.burrow["down_sent"] = t
            await self._raw(bot, "burrow down", BURROW_DOWN, lurker.tag)
            self.done.add("down")
        if "move" not in self.done and self._burrowed_at and t >= self._burrowed_at + MOVE_AFTER_S:
            if lurker is not None:
                to = (lurker.position.x + 5.0, lurker.position.y)
                r.burrow["position_before_move"] = [
                    round(lurker.position.x, 1),
                    round(lurker.position.y, 1),
                ]
                await self._raw(bot, "move burrowed", MOVE, lurker.tag, point=to)
                self._moved_at = t
            self.done.add("move")
        if "up" not in self.done and self._moved_at and t >= self._moved_at + UP_AFTER_S:
            if lurker is not None:
                r.burrow["after_move"] = {
                    "type": lurker.type_id.name,
                    "position": [round(lurker.position.x, 1), round(lurker.position.y, 1)],
                    "orders": [o.ability_id for o in lurker._proto.orders]
                    if lurker.type_id == UnitTypeId.LURKERMPBURROWED
                    else [],
                }
                r.burrow["up_sent"] = t
                await self._raw(bot, "burrow up", BURROW_UP, lurker.tag)
            self.done.add("up")

    async def _again(self, bot: CopilotBot, t: float) -> None:
        """Creep (the fight scenario's transfusions off creep were all NotSupported, on creep
        none): a queen on creep at a roach off it, and a queen off creep at a roach on it, each
        a raw command, the creep read from the game at all four spots."""
        r = self.results
        start, center = bot.start_location, bot.game_info.map_center
        spots = {
            "queen_on": start.towards(center, 7.0),
            "roach_off": start.towards(center, 12.5),
            "queen_off": start.towards(center, 16.0),
            "roach_on": start.towards(center, 10.0),
        }
        if "again_setup" not in self.done:
            me = player(bot.player_id)
            await bot.client.debug_create_unit(
                [
                    (UnitTypeId.QUEEN, 1, spots["queen_on"], me),
                    (UnitTypeId.ROACH, 1, spots["roach_off"], me),
                    (UnitTypeId.QUEEN, 1, spots["queen_off"], me),
                    (UnitTypeId.ROACH, 1, spots["roach_on"], me),
                ]
            )
            self.done.add("again_setup")
            self._again_at = t
            self._known = {u.tag for u in bot.units}
            return
        new = [u for u in bot.units if u.tag not in self._known]
        if len(new) < 4 or t < self._again_at + 1.0:
            return

        def at(kind: UnitTypeId, name: str) -> Any:
            units = [u for u in new if u.type_id == kind]
            return min(units, key=lambda u: u.distance_to(spots[name]))

        pairs = {
            "on_at_off": (at(UnitTypeId.QUEEN, "queen_on"), at(UnitTypeId.ROACH, "roach_off")),
            "off_at_on": (at(UnitTypeId.QUEEN, "queen_off"), at(UnitTypeId.ROACH, "roach_on")),
        }
        if "again_hurt" not in self.done:
            for queen, roach in pairs.values():
                await bot.client.debug_set_unit_value([queen.tag], ENERGY, 200)
                await bot.client.debug_set_unit_value([roach.tag], LIFE, 60)
            self.done.add("again_hurt")
            return
        creep: dict[str, Any] = {}
        for case, (queen, roach) in pairs.items():
            answer = await self._raw(bot, f"transfuse {case}", TRANSFUSE, queen.tag, unit=roach.tag)
            creep[case] = {
                "queen_on_creep": bot.has_creep(queen.position),
                "roach_on_creep": bot.has_creep(roach.position),
                "apart": round(queen.distance_to(roach), 1),
                "answer": answer,
            }
        r.transfuse["creep"] = creep
        self.done.add("again")

    def _watch(self, bot: CopilotBot, t: float) -> None:
        r = self.results
        for e in bot.state.action_errors:
            r.notes.append(f"{t:.2f} action error: ability {e.ability_id} {e.result}")
        roach = bot.units.find_by_tag(self.tags["roach"])
        queen = bot.units.find_by_tag(self.tags["queen"])
        if "sent" in r.transfuse and roach is not None and queen is not None:
            buffed = any(b.name == "TRANSFUSION" for b in roach.buffs)
            if buffed and "buff_from" not in r.transfuse:  # the cast landed: what it gave at once
                r.transfuse.update(
                    buff_from=round(t, 2),
                    life_at_once=round(roach.health, 1),
                    at_once_s=round(t - r.transfuse["sent"], 2),
                    energy_spent=round(r.transfuse["energy_before"] - queen.energy, 1),
                )
            if not buffed and "buff_from" in r.transfuse and "buff_s" not in r.transfuse:
                r.transfuse["buff_s"] = round(t - r.transfuse["buff_from"], 2)
                r.transfuse["life_after_buff"] = roach.health
        if "sent" in r.bile:
            seen = any(e.id.name == BILE_EFFECT for e in bot.state.effects if hasattr(e.id, "name"))
            if seen and "effect_from" not in r.bile:
                r.bile["effect_from"] = round(t - r.bile["sent"], 2)
            if not seen and "effect_from" in r.bile and "effect_until" not in r.bile:
                r.bile["effect_until"] = round(t - r.bile["sent"], 2)
            tank = bot.enemy_structures.find_by_tag(self.tags["tank"])
            if tank is not None and "hit_s" not in r.bile and tank.health < r.bile["tank_before"]:
                r.bile.update(
                    hit_s=round(t - r.bile["sent"], 2),
                    damage=round(r.bile["tank_before"] - tank.health, 1),
                    tank_armor=tank.armor,
                )
        lurker = bot.units.find_by_tag(self.tags["lurker"])
        if lurker is None:
            return
        down = lurker.type_id == UnitTypeId.LURKERMPBURROWED
        if "down_sent" in r.burrow and down and not self._burrowed_at:
            self._burrowed_at = t
            r.burrow["down_s"] = round(t - r.burrow["down_sent"], 2)
            r.burrow["ground_range_burrowed"] = round(lurker.ground_range, 2)
        if "up_sent" in r.burrow and not down and "up_s" not in r.burrow:
            r.burrow["up_s"] = round(t - r.burrow["up_sent"], 2)

    def _finish(self) -> None:
        r = self.results
        listed = {k: " ".join(v) for k, v in r.listed.items()}
        r.ok = {
            "transfuse": str(TRANSFUSE) in listed.get("queen", "")
            and r.answers.get("transfuse") == ["Success"]
            and "life_at_once" in r.transfuse,
            "bile": str(BILE) in listed.get("ravager", "")
            and r.answers.get("bile") == ["Success"]
            and "hit_s" in r.bile,
            "burrow": str(BURROW_DOWN) in listed.get("lurker", "")
            and "down_s" in r.burrow
            and "up_s" in r.burrow,
        }
        self.finished = True

    def report(self) -> dict[str, Any]:
        ok = bool(self.results.ok) and all(self.results.ok.values())
        return {
            "scenario": "zerg_casts",
            "verdict": "PASS" if ok else "FAIL",
            **asdict(self.results),
        }


def run(cfg: Config, **_: object) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
    }
    scenario = ZergCastsScenario()
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-zerg_casts",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[zerg_casts] result")
    for key in ("game_data", "listed", "answers", "transfuse", "bile", "burrow", "ok", "notes"):
        print(f"  {key}: {results[key]}")
    print(f"  verdict: {results['verdict']}  game_error: {results['game_error']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
