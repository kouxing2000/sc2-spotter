"""sandbox: a realtime game the human plays, with an army from the start and enemy waves.

For the manual G2 check without playing whole games (Steven, 2026-11-22: "can we avoid start
from beginning maybe just a saved game with army already?"; SC2's API cannot load saved games).

At the start: ARMY appears in front of the main base (marines, marauders, tanks, a medivac, and
spare SCVs to take along with the tanks), plus 5000 minerals and gas (debug). From FIRST_WAVE_S
on, every WAVE_INTERVAL_S an enemy wave spawns WAVE_GAP away toward the map center and
attack-moves at the army (the opponent's units, under debug_control_enemy). Ravagers in a wave
cast corrosive bile at the army every BILE_EVERY_S. The waves cycle through WAVES, so each
behavior gets something to do: split (banelings), dodge (bile), retreat, join, repair (tanks).

The opponent is the VeryEasy Computer, so its own army stays small and the waves are the
fight. The debug army is far over the starting supply, so SUPPLY_DEPOTS depots are placed at
the start too. Wave 1 has 8 banelings: with 4, the marines and tanks killed them all outside
baneling_split's trigger_range (unattended run 2026-11-22, no split at all).

The human plays as usual; voice and hotkeys are on. The game ends when he quits (F10, Surrender)
or after TIME_LIMIT_S; the post-game summary prints either way.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.macro.auto_supply import AutoSupply
from copilot.runner import run_copilot_game, write_json
from scenarios.common import find_pathable, player

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

ARMY: list[tuple[UnitTypeId, int]] = [
    (UnitTypeId.MARINE, 16),
    (UnitTypeId.MARAUDER, 4),
    (UnitTypeId.SIEGETANK, 2),
    (UnitTypeId.MEDIVAC, 1),
    (UnitTypeId.SCV, 3),
]
WAVES: list[list[tuple[UnitTypeId, int]]] = [
    [(UnitTypeId.ZERGLING, 10), (UnitTypeId.BANELING, 8)],
    [(UnitTypeId.ROACH, 4), (UnitTypeId.RAVAGER, 2)],
    [(UnitTypeId.HYDRALISK, 4), (UnitTypeId.ZERGLING, 8)],
]
SUPPLY_DEPOTS = 5  # +40 supply for the ~47 supply of ARMY
ARMY_OFFSET = 14.0  # army spot: this far from the start location toward the map center
WAVE_GAP = 18.0
FIRST_WAVE_S = 30.0
WAVE_INTERVAL_S = 40.0
BILE_EVERY_S = 4.0
RETARGET_S = 1.0
TIME_LIMIT_S = 20 * 60
BANNER_POS = (0.01, 0.12)  # below the coach's Next: / Make: lines


class SandboxScenario:
    def __init__(self, max_waves: int | None = None) -> None:
        self.max_waves = max_waves
        self.waves_sent = 0
        self.army_spot = Point2((0, 0))
        self.wave_spot = Point2((0, 0))
        self.wave_tags: set[int] = set()
        self._next_wave = FIRST_WAVE_S
        self._last_retarget = -RETARGET_S
        self._last_bile = -BILE_EVERY_S
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        await bot.client.debug_all_resources()
        center = bot.game_info.map_center
        self.army_spot = find_pathable(bot, bot.start_location.towards(center, ARMY_OFFSET))
        self.wave_spot = find_pathable(bot, self.army_spot.towards(center, WAVE_GAP))
        me = player(bot.player_id)
        await bot.client.debug_create_unit([(t, n, self.army_spot, me) for t, n in ARMY])
        await self._place_depots(bot)
        await bot.client.move_camera(self.army_spot)
        bot.telemetry.emit(
            "scenario_start",
            scenario="sandbox",
            army_spot=tuple(self.army_spot),
            wave_spot=tuple(self.wave_spot),
        )
        print(
            "[sandbox] army placed; first wave in 30 s. Quit any time: F10 -> Surrender.",
            flush=True,
        )

    async def _place_depots(self, bot: CopilotBot) -> None:
        supply = bot.copilot.behaviors.get("auto_supply")
        near = (
            Point2(bot.depot_search_point(supply))
            if isinstance(supply, AutoSupply)
            else bot.start_location
        )
        for _ in range(SUPPLY_DEPOTS):
            spot = await bot.find_placement(
                UnitTypeId.SUPPLYDEPOT, near=near, max_distance=15, random_alternative=False
            )
            if spot is None:
                break
            await bot.client.debug_create_unit(
                [(UnitTypeId.SUPPLYDEPOT, 1, spot, player(bot.player_id))]
            )

    def _army_center(self, bot: CopilotBot) -> Point2:
        army = bot.units.exclude_type({UnitTypeId.SCV, UnitTypeId.MULE})
        return army.center if army else self.army_spot

    def _banner(self, bot: CopilotBot) -> None:
        left = max(0.0, self._next_wave - bot.time)
        waiting = self.max_waves is not None and self.waves_sent >= self.max_waves
        line = (
            "SANDBOX: waves done - quit with F10 when ready"
            if waiting
            else f"SANDBOX wave {self.waves_sent + 1} in {left:.0f}s - quit: F10, Surrender"
        )
        shadow = (BANNER_POS[0] + 0.0012, BANNER_POS[1] + 0.0016)
        bot.client.debug_text_screen(line, shadow, color=(0, 0, 0), size=16)
        bot.client.debug_text_screen(line, BANNER_POS, color=(255, 255, 0), size=16)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self._banner(bot)
        t = bot.time
        more = self.max_waves is None or self.waves_sent < self.max_waves
        if more and t >= self._next_wave:
            wave = WAVES[self.waves_sent % len(WAVES)]
            enemy = player(3 - bot.player_id)
            await bot.client.debug_create_unit([(u, n, self.wave_spot, enemy) for u, n in wave])
            self.waves_sent += 1
            self._next_wave = t + WAVE_INTERVAL_S
            names = ", ".join(f"{n} {u.name.lower()}" for u, n in wave)
            print(f"[sandbox] wave {self.waves_sent}: {names}", flush=True)
            bot.telemetry.emit("wave", n=self.waves_sent, units=names, time=round(t, 1))
        enemies = [
            e for e in bot.enemy_units if e.type_id in {u for wave in WAVES for u, _ in wave}
        ]
        target = self._army_center(bot)
        if enemies and t - self._last_retarget >= RETARGET_S:
            for e in enemies:
                e.attack(target)  # the opponent's units, under debug_control_enemy
            self._last_retarget = t
        if t - self._last_bile >= BILE_EVERY_S:
            for e in enemies:
                if e.type_id == UnitTypeId.RAVAGER and e.distance_to(target) < 9:
                    e(AbilityId.EFFECT_CORROSIVEBILE, target=target)
            self._last_bile = t
        last_wave_over = t - self._next_wave + WAVE_INTERVAL_S > 15
        if not more and not enemies and last_wave_over:
            self.finished = True
            await bot.client.leave()

    def results(self) -> dict[str, Any]:
        return {"scenario": "sandbox", "waves_sent": self.waves_sent}


def run(cfg: Config, *, trials: int = 1, waves: int | None = None, **_: object) -> int:
    """Realtime with a human. `waves` limits the waves (the unattended smoke test); none: until
    the human quits."""
    cfg = with_overrides(
        cfg,
        {
            "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            # 5000 minerals from debug: "spend your minerals" would repeat every 15 s
            "coach": {"bank_minerals": {"enabled": False}},
        },
    )
    scenario = SandboxScenario(max_waves=waves)
    outcome = run_copilot_game(
        cfg,
        realtime=True,
        interactive=True,
        run_prefix="sandbox",
        scenario=scenario,
        game_time_limit=TIME_LIMIT_S,
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    return 1 if outcome.error else 0
