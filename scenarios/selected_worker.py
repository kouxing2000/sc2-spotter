"""selected_worker: a worker you have selected is yours (lease.leave_selected_workers). Seen in a
played 2v4 game: the player placed a building with a probe, and with the probe still selected,
choosing the next building, idle_worker sent it back to mining; a command to a unit the player
has selected resets its command card, so the build menu (B, V) closed.

Plays Protoss on Simple64 against a VeryEasy Zerg, unattended, not realtime; auto_supply,
auto_worker and auto_gas off (no other worker is taken), auto_group off (its feature layer
stays: the synthetic human's F1, F2). No OS input: the synthetic human selects with UI actions
and orders with a raw command outside the ledger, as a player's own.

  setup   a probe (P1) and a zealot by our nexus (debug)
  select  the human selects it (F1) as it shows up idle; idle_worker may send it to mine
          then (a new worker), before it shows selected: counted from that step on
  build   at 100 minerals, the human orders P1 to build a pylon; a second probe (P2) is spawned,
          idle, not selected
  hold    P1 places the pylon and goes idle, still selected (Protoss: idle_worker would send it
          back at once, quick_return_after). For HOLD_S the copilot sends it nothing and takes
          no lease on it, while idle_worker sends P2 to mine (after its idle_s)
  free    the human selects the army (F2: the zealot); P1 is no longer selected: idle_worker
          sends it to mine within FREE_S
Checks: those, and the lease manager counted idle_worker leaving P1 (the summary's row).
About 25 s of game, 25 s of wall. With lease.leave_selected_workers false (`--config` an
override) it fails "untouched": the old way.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import LOOPS_PER_SECOND, Config, with_overrides
from scenarios.common import find_pathable, player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

GAME_LIMIT_S = 90
END_S = 75.0  # game seconds: every stage by then
HOLD_S = 10.0  # P1 idle and selected this long, untouched (past min_human_quiet_ms: 5 s)
FREE_S = 3.0  # deselected: mining within this
SELECT_TRIES = 8
OFF = {"mode": "off"}
OVERRIDES: dict[str, Any] = {
    "game": {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
    "macro": {"auto_supply": OFF, "auto_worker": OFF, "auto_gas": OFF},
}


class SelectedWorkerScenario:
    def __init__(self) -> None:
        self.human: SyntheticHuman | None = None
        self.stage, self.stage_at, self.tries = "setup", 0.0, 0
        self.finished = False
        self.start_tags: set[int] = set()
        self.p1: int | None = None
        self.p2: int | None = None
        self.others_selected = 0  # other workers selected with P1 (F1 takes every idle one)
        self.selected_loop = -1  # the loop P1 first showed selected
        self.order_at: float | None = None
        self.placed_at: float | None = None
        self.selected_through = True  # P1 selected every step of the hold
        self.leased: list[dict[str, Any]] = []  # a lease on P1 before it was let go
        self.commands: list[dict[str, Any]] = []  # copilot commands to P1 (the ledger's)
        self._seen: set[tuple[int, int]] = set()
        self.p2_mining_at: float | None = None
        self.p2_by: str = ""
        self.deselected_at: float | None = None
        self.p1_mining_at: float | None = None
        self.p1_by: str = ""
        self.left: dict[str, Any] = {}
        self.notes: list[str] = []
        self.timeline: list[dict[str, Any]] = []
        self.checks: dict[str, bool] = {}

    # ------------------------------------------------------------ helpers

    def note(self, bot: CopilotBot, what: str, **fields: Any) -> None:
        self.timeline.append({"t": round(bot.time, 1), "what": what, **fields})
        print(f"[selected_worker] {bot.time:6.1f}s {what} {fields if fields else ''}", flush=True)

    def go(self, bot: CopilotBot, stage: str) -> None:
        self.stage, self.stage_at, self.tries = stage, bot.time, 0
        self.note(bot, stage)

    def own(self, bot: CopilotBot, tag: int | None) -> Unit | None:
        return bot.workers.find_by_tag(tag) if tag is not None else None

    @staticmethod
    def mining(unit: Unit) -> bool:
        orders = unit._proto.orders
        return bool(orders) and orders[0].ability_id == AbilityId.HARVEST_GATHER_PROBE.value

    def watch_commands(self, bot: CopilotBot) -> None:
        """The copilot's commands to P1 since it showed selected (the ledger's recent ones),
        each once."""
        for record in bot.copilot.ledger.recent:
            key = (record.tag, record.loop)
            if record.tag != self.p1 or record.loop < self.selected_loop or key in self._seen:
                continue
            self._seen.add(key)
            self.commands.append(
                {
                    "t": round(record.loop / LOOPS_PER_SECOND, 1),
                    "behavior": record.behavior,
                    "ability": record.command.ability_id,
                }
            )

    def by(self, bot: CopilotBot, tag: int | None) -> str:
        """The behavior of the newest ledger command to this unit ("" none)."""
        records = [r for r in bot.copilot.ledger.recent if r.tag == tag]
        return records[-1].behavior if records else ""

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="selected_worker")
        self.human = SyntheticHuman(bot)
        bot.copilot.auto_group.enabled = False  # its feature layer stays: the human's F1, F2
        self.start_tags = {w.tag for w in bot.workers}

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if bot.time >= END_S:
            self.notes.append(f"ended at stage {self.stage}")
            await self.end(bot)
            return
        if self.p1 is not None and self.stage in ("build", "placed", "hold"):
            self.watch_commands(bot)
            lease = bot.copilot.manager.leases.get(self.p1)
            if lease is not None and not self.leased:
                self.leased.append({"t": round(bot.time, 1), "behavior": lease.behavior})
        stages = {
            "setup": self._setup,
            "select": self._select,
            "build": self._build,
            "placed": self._placed,
            "hold": self._hold,
            "free": self._free,
        }
        await stages[self.stage](bot)

    async def end(self, bot: CopilotBot) -> None:
        manager = bot.copilot.manager
        self.left = {
            "times": dict(manager.left_times),
            "steps": {f"{b}/{w}": n for (b, w), n in sorted(manager.left_alone.items())},
        }
        self.finished = True
        await bot.client.leave()

    # ------------------------------------------------------------ the stages

    async def _setup(self, bot: CopilotBot) -> None:
        if bot.time < 1.0:
            return
        start, middle = bot.start_location, bot.game_info.map_center
        me = player(bot.player_id)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.PROBE, 1, find_pathable(bot, start.towards(middle, 5)), me),
                (UnitTypeId.ZEALOT, 1, find_pathable(bot, start.towards(middle, 9)), me),
            ]
        )
        self.go(bot, "select")

    async def _select(self, bot: CopilotBot) -> None:
        assert self.human is not None
        if self.p1 is None:
            new = [w for w in bot.workers if w.tag not in self.start_tags]
            if not new:
                return
            self.p1 = new[0].tag
            self.note(bot, "P1", tag=self.p1)
        p1 = self.own(bot, self.p1)
        if p1 is None:
            return
        if p1.is_selected:
            self.others_selected = sum(1 for w in bot.workers if w.is_selected) - 1
            self.selected_loop = bot.state.game_loop
            self.go(bot, "build")
            return
        self.tries += 1
        if self.tries > SELECT_TRIES:
            self.notes.append("P1 never showed as selected")
            await self.end(bot)
            return
        await self.human.select_idle_worker()  # F1

    async def _build(self, bot: CopilotBot) -> None:
        assert self.human is not None
        if bot.minerals < 100:
            return
        start, middle = bot.start_location, bot.game_info.map_center
        spot = await bot.find_placement(UnitTypeId.PYLON, near=start.towards(middle, 8))
        if spot is None:
            self.notes.append("no pylon spot")
            await self.end(bot)
            return
        assert self.p1 is not None
        await self.human.order([self.p1], AbilityId.PROTOSSBUILD_PYLON, spot)
        self.order_at = bot.time
        self.start_tags |= {w.tag for w in bot.workers}
        me = player(bot.player_id)
        p2_at = find_pathable(bot, start.towards(middle, -4))
        await bot.client.debug_create_unit([(UnitTypeId.PROBE, 1, p2_at, me)])
        self.go(bot, "placed")

    async def _placed(self, bot: CopilotBot) -> None:
        self._find_p2(bot)
        p1 = self.own(bot, self.p1)
        if p1 is None:
            self.notes.append("P1 is gone")
            await self.end(bot)
            return
        if bot.structures(UnitTypeId.PYLON) and p1.is_idle:
            self.placed_at = bot.time
            self.go(bot, "hold")

    async def _hold(self, bot: CopilotBot) -> None:
        assert self.human is not None
        self._find_p2(bot)
        p1, p2 = self.own(bot, self.p1), self.own(bot, self.p2)
        if p1 is None:
            self.notes.append("P1 is gone")
            await self.end(bot)
            return
        self.selected_through &= p1.is_selected
        if p2 is not None and self.p2_mining_at is None and self.mining(p2):
            self.p2_mining_at, self.p2_by = bot.time, self.by(bot, self.p2)
            self.note(bot, "P2 mining", by=self.p2_by)
        if bot.time - self.stage_at < HOLD_S or self.p2_mining_at is None:
            return
        self.note(bot, "P1 held", idle=p1.is_idle, selected=p1.is_selected)
        await self.human.select_army()  # F2: the zealot
        self.go(bot, "free")

    async def _free(self, bot: CopilotBot) -> None:
        assert self.human is not None
        p1 = self.own(bot, self.p1)
        if p1 is None:
            self.notes.append("P1 is gone")
            await self.end(bot)
            return
        if p1.is_selected:
            self.tries += 1
            if self.tries > SELECT_TRIES:
                self.notes.append("P1 stayed selected")
                await self.end(bot)
            elif self.tries % 2 == 0:
                await self.human.select_army()
            return
        if self.deselected_at is None:
            self.deselected_at = bot.time
            self.note(bot, "P1 deselected")
        if self.mining(p1):
            self.p1_mining_at, self.p1_by = bot.time, self.by(bot, self.p1)
            self.note(bot, "P1 mining", by=self.p1_by)
            await self.end(bot)
        elif bot.time - self.deselected_at > FREE_S + 2.0:
            self.notes.append("P1 not sent after the player let it go")
            await self.end(bot)

    def _find_p2(self, bot: CopilotBot) -> None:
        if self.p2 is None:
            new = [w for w in bot.workers if w.tag not in self.start_tags]
            if new:
                self.p2 = new[0].tag
                self.note(bot, "P2", tag=self.p2, selected=new[0].is_selected)

    # ------------------------------------------------------------ the results

    def report(self, error: str | None) -> dict[str, Any]:
        freed = (
            self.p1_mining_at is not None
            and self.deselected_at is not None
            and self.p1_mining_at - self.deselected_at <= FREE_S
        )
        self.checks = {
            "selected": self.order_at is not None,  # P1 showed selected before the human's order
            "placed": self.placed_at is not None,
            "untouched": self.deselected_at is not None and not self.commands and not self.leased,
            "still_selected": self.deselected_at is not None and self.selected_through,
            "other_sent": self.p2_mining_at is not None and self.p2_by == "idle_worker",
            "counted": self.left.get("times", {}).get("idle_worker", 0) >= 1,
            "freed": freed and self.p1_by == "idle_worker",
        }
        return {
            "scenario": "selected_worker",
            "verdict": "PASS" if all(self.checks.values()) else "FAIL",
            "checks": self.checks,
            "p1": self.p1,
            "p2": self.p2,
            "others_selected": self.others_selected,
            "order_at": self.order_at,
            "placed_at": self.placed_at,
            "p2_mining_at": self.p2_mining_at,
            "deselected_at": self.deselected_at,
            "p1_mining_at": self.p1_mining_at,
            "commands_to_p1": self.commands,
            "leased_p1": self.leased,
            "left_alone": self.left,
            "notes": self.notes,
            "timeline": self.timeline,
        }


def run(cfg: Config, **_: object) -> int:
    cfg = with_overrides(cfg, OVERRIDES)
    return run_scenario(cfg, "selected_worker", SelectedWorkerScenario(), GAME_LIMIT_S, show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields."""
    return [
        f"checks: {results.get('checks')}",
        f"P1 {results.get('p1')}: ordered {results.get('order_at')}, placed "
        f"{results.get('placed_at')}, let go {results.get('deselected_at')}, mining "
        f"{results.get('p1_mining_at')}; commands to it while held: "
        f"{results.get('commands_to_p1')}",
        f"P2 {results.get('p2')}: mining {results.get('p2_mining_at')}",
        f"left alone: {results.get('left_alone')}",
        f"notes: {results.get('notes')}",
    ]
