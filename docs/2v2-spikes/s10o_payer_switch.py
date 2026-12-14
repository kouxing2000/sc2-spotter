"""Spike S10o (2v2 teammate, 2026-12-14): can a map trigger keep Steven off the teammate's
money while we still command the teammate's units with it?

S10n: with `PlayerSetAlliance(2, c_allianceIdSpend, 1, false)` our own orders short of money
were refused, but so was every order we gave the teammate's units (CantSpend, even with its own
money): the one permission is both. This variant of Maps/Teams/Flat64_2v2_teammate (written to
Maps/Spikes/, removed after) leaves out that line and sets the permission at each order and
each ability stage by who owns the unit: on for player 2's units, off for player 1's
(`TriggerAddEventUnitOrder`, `TriggerAddEventUnitAbility` with c_unitAbilStageAll). It works if
the events fire before the game takes the money.

One fast game, about 30 s wall. Our SCVs patrol away (our bank stays 0 after D1); its probes
mine:
  D1  0 s: our command center trains an SCV (our 50)            -> Success
  D2  next: one more, our bank 0, its 50                        -> NotEnoughMinerals, its 50
  A1  its 50: its nexus trains a probe                          -> Success, its bank -50
  E   its 150: one batch [our SCV, its probe, our SCV]           -> refused, Success, refused
  F   its 100: its probe builds a pylon 7 away; we order one of
      our SCVs every step (permission off) while it walks       -> pylon placed, its bank -100
  G0  our SCVs mine until our 100; G1 an SCV builds a depot 9 away (our 100), our command
      center trains an SCV (our bank under 100), our SCVs and its probes patrol (its bank
      flat), we order one of its probes every step (permission on) -> no depot, its bank flat
Result (runs/spikes/s10o-payer-switch-20261214-093921): no. The trigger runs after the game
has charged the order, so each order sees the permission the one before it left:
- D2 NotEnoughMinerals (the last order was ours), but A1 CantSpend with its own 50 (also ours);
- E [our SCV, its probe, our SCV] at our 0 and its 150: all three Success, all 150 from its bank
  (the trigger runs after the whole batch, not between its commands);
- F pylon placed from its bank; G the depot and the SCV took our 100 when ordered, not when the
  SCV arrived (SC2 charges a building at the order), its bank flat.
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10o_payer_switch.py
Evidence: runs/spikes/s10o-payer-switch-<time>/result.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import ActionResult, AIBuild, Alliance, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.unit_command import UnitCommand

SOURCE = "Flat64_2v2_teammate"
VARIANT = "S10o_payer"
NO_SPEND = "    PlayerSetAlliance(2, c_allianceIdSpend, 1, false);"
FUNC_ANCHOR = "bool gt_MeleeInitialization_Func"
BANK_INIT = "    gt_CopilotBank_Init();"
PAYER_FUNCS = """// player 1 may spend player 2's money only for player 2's units (spike S10o)
bool gt_CopilotPayer_Func (bool testConds, bool runActions) {
    int owner = UnitGetOwner(EventUnit());
    if (owner == 1 || owner == 2) {
        PlayerSetAlliance(2, c_allianceIdSpend, 1, owner == 2);
    }
    return true;
}

void gt_CopilotPayer_Init () {
    trigger t = TriggerCreate("gt_CopilotPayer_Func");
    TriggerAddEventUnitOrder(t, null, null);
    TriggerAddEventUnitAbility(t, null, null, c_unitAbilStageAll, false);
}

"""


def make_map(maps_dir: Path) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{SOURCE}.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"
    assert script.count(NO_SPEND + nl) == 1 and script.count(BANK_INIT + nl) == 1
    script = script.replace(NO_SPEND + nl, "")
    script = script.replace(BANK_INIT + nl, BANK_INIT + nl + "    gt_CopilotPayer_Init();" + nl)
    head, sep, tail = script.partition(FUNC_ANCHOR)
    assert sep
    script = head + PAYER_FUNCS.replace("\n", nl) + sep + tail
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"{VARIANT}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"steps": [], "errors": []}
        self.stage = "start"
        self.wait = 0
        self.mark: dict[str, Any] = {}

    async def on_start(self) -> None:
        self.client.game_step = 2

    def ally(self, kind: UnitTypeId) -> list[Any]:
        return [
            u for u in self.all_units if u.alliance == Alliance.Ally.value and u.type_id == kind
        ]

    def ally_bank(self) -> int:
        for u in self.all_units:
            if u.alliance == Alliance.Ally.value and round(u.health_max) == 100001:
                return round(u.health) - 1
        return -1

    def note(self, what: str, **extra: Any) -> None:
        self.log["steps"].append(
            {
                "t": round(self.time, 2),
                "what": what,
                "ours": self.minerals,
                "ally": self.ally_bank(),
                **extra,
            }
        )

    async def send(self, what: str, commands: list[UnitCommand]) -> None:
        before = (self.minerals, self.ally_bank())
        r = await self.client.actions(commands, return_successes=True)
        self.log["steps"].append(
            {
                "t": round(self.time, 2),
                "what": what,
                "result": [ActionResult(x).name for x in r],
                "ours_before": before[0],
                "ally_before": before[1],
            }
        )

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        nexus = self.ally(UnitTypeId.NEXUS)
        if not nexus or not self.townhalls:
            return
        nx, cc = nexus[0], self.townhalls.first
        probes = self.ally(UnitTypeId.PROBE)
        away = self.game_info.map_center.towards(cc.position, -25)
        s, ally = self.stage, self.ally_bank()
        if s == "start":
            await self.send(
                "our SCVs patrol away",
                [UnitCommand(AbilityId.PATROL_PATROL, w, away) for w in self.workers],
            )
            await self.send(
                "D1 our command center trains an SCV",
                [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc)],
            )
            self.stage = "D2"
        elif s == "D2":
            await self.send(
                "D2 one more SCV (our bank short, its 50)",
                [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)],
            )
            self.stage = "after D2"
        elif s == "after D2":
            self.note("after D2", our_orders=len(cc.orders))
            self.stage = "A1"
        elif s == "A1" and ally >= 50:
            await self.send(
                "A1 its nexus trains a probe", [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx)]
            )
            self.stage = "after A1"
        elif s == "after A1":
            self.note("after A1", nexus_orders=len(nx.orders))
            self.stage = "E"
        elif s == "E" and ally >= 150 and not nx.orders:
            await self.send(
                "E [our SCV, its probe, our SCV]",
                [
                    UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True),
                    UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx, queue=True),
                    UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True),
                ],
            )
            self.stage = "after E"
        elif s == "after E":
            self.note("after E", nexus_orders=len(nx.orders), our_orders=len(cc.orders))
            self.stage = "F"
        elif s == "F" and ally >= 110:
            spot = await self.find_placement(
                UnitTypeId.PYLON, nx.position.towards(self.game_info.map_center, 7)
            )
            builder = min(probes, key=lambda p: p.distance_to(nx))
            self.mark = {"pylons": len(self.ally(UnitTypeId.PYLON)), "ally": ally}
            await self.send(
                "F its probe builds a pylon",
                [UnitCommand(AbilityId.PROTOSSBUILD_PYLON, builder, spot)],
            )
            self.stage, self.wait = "F walk", 0
        elif s == "F walk":
            self.wait += 1
            w = self.workers.first
            await self.client.actions(
                [UnitCommand(AbilityId.MOVE_MOVE, w, w.position.towards(away, 1))]
            )
            pylons = len(self.ally(UnitTypeId.PYLON))
            if pylons > self.mark["pylons"] or self.wait > 150:
                self.note("F done", pylons=pylons, before=self.mark, steps=self.wait)
                self.stage = "G0"
        elif s == "G0":
            fields = self.mineral_field.closer_than(10, cc)
            await self.send(
                "G0 our SCVs mine",
                [
                    UnitCommand(AbilityId.HARVEST_GATHER_SCV, w, fields.closest_to(w))
                    for w in self.workers
                ],
            )
            self.stage = "G1"
        elif s == "G1" and self.minerals >= 100:
            spot = await self.find_placement(
                UnitTypeId.SUPPLYDEPOT, cc.position.towards(self.game_info.map_center, 9)
            )
            builder = self.workers.closest_to(cc)
            self.mark = {
                "depots": len(self.structures(UnitTypeId.SUPPLYDEPOT)),
                "builder": builder.tag,
            }
            await self.send(
                "G1 our SCV builds a depot",
                [UnitCommand(AbilityId.TERRANBUILD_SUPPLYDEPOT, builder, spot)],
            )
            await self.send(
                "G1 our command center trains an SCV (our bank under 100)",
                [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)],
            )
            others = [w for w in self.workers if w.tag != builder.tag]
            await self.client.actions(
                [UnitCommand(AbilityId.PATROL_PATROL, w, away) for w in others]
                + [
                    UnitCommand(AbilityId.PATROL_PATROL, p, away.towards(nx.position, -5))
                    for p in probes
                ]
            )
            self.note("G1 sent")
            self.mark["ally"] = self.ally_bank()
            self.stage, self.wait = "G walk", 0
        elif s == "G walk":
            self.wait += 1
            p = self.ally(UnitTypeId.PROBE)[0]
            await self.client.actions([UnitCommand(AbilityId.PATROL_PATROL, p, away)])
            builder = self.workers.find_by_tag(self.mark["builder"])
            if self.wait % 20 == 1:
                self.note(
                    "G walk",
                    builder_orders=[o.ability.id.name for o in builder.orders] if builder else None,
                )
            if self.wait > 120:
                self.note(
                    "G done",
                    depots=len(self.structures(UnitTypeId.SUPPLYDEPOT)),
                    depots_building=self.already_pending(UnitTypeId.SUPPLYDEPOT),
                    before=self.mark,
                )
                self.stage = "done"


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10o-payer-switch-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    made = make_map(maps_dir)
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10o payer switch (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(
                asyncio.run(
                    _host_game(maps.get(VARIANT), players, realtime=False, game_time_limit=90)
                )
            )
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    finally:
        made.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    bot.log["stage_reached"] = bot.stage
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log))
    print(f"[s10o] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
