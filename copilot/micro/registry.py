"""Which behaviors exist, built from the config in priority order: the micro behaviors (every
race), then the race's auto-macro behaviors (its RaceProfile.macro, copilot/races/<race>.py),
plus the shared auto_gas for every race with gas buildings."""

from __future__ import annotations

from copilot.config import Config
from copilot.control.switches import BEHAVIOR_IDS, MACRO_IDS
from copilot.macro.auto_cancel import AutoCancel
from copilot.macro.auto_gas import AutoGas
from copilot.macro.auto_step import AutoStep
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.base import Budget, MacroBase
from copilot.macro.bases import BaseMinerals
from copilot.micro.base import Behavior, ModedBehavior
from copilot.micro.behaviors.air_focus import AirFocus
from copilot.micro.behaviors.armed_first import ArmedFirst
from copilot.micro.behaviors.auto_deploy import AutoDeploy
from copilot.micro.behaviors.auto_join import AutoJoin
from copilot.micro.behaviors.baneling_split import BanelingSplit
from copilot.micro.behaviors.blink_back import BlinkBack
from copilot.micro.behaviors.effect_dodge import EffectDodge
from copilot.micro.behaviors.kite import Kite
from copilot.micro.behaviors.low_hp_retreat import LowHpRetreat
from copilot.micro.behaviors.march import Marcher
from copilot.micro.behaviors.scout_run import ScoutRun
from copilot.micro.behaviors.support_safety import SupportSafety
from copilot.micro.behaviors.unseen_fire import UnseenFire
from copilot.races.base import RaceProfile

__all__ = ["BEHAVIOR_IDS", "MACRO_IDS", "build_behaviors"]


def build_behaviors(cfg: Config, race: RaceProfile | None) -> dict[str, Behavior]:
    """Implemented behaviors by id, highest priority first. A behavior whose config says
    `enabled: false` is still built: the switch decides, so it can be turned on mid-game.
    `race` None (micro_only): no macro behaviors but auto_deploy (_deploy_alone)."""
    kite = Kite(cfg.behaviors.kite, cfg.threats)  # low_hp_retreat fires back with its helpers
    behaviors: list[Behavior] = [
        EffectDodge(cfg.behaviors.effect_dodge, cfg.threats),
        BanelingSplit(cfg.behaviors.baneling_split, cfg.threats, cfg.game.race),
        LowHpRetreat(cfg.behaviors.low_hp_retreat, cfg.threats, kite),
        BlinkBack(cfg.behaviors.blink_back),
        AutoJoin(cfg.behaviors.auto_join, cfg.threats),
        kite,
        AirFocus(cfg.behaviors.air_focus, cfg.threats),  # kite's flyers shoot as it does
        ArmedFirst(cfg.behaviors.armed_first, cfg.threats),  # kite shoots the armed first too
        UnseenFire(cfg.behaviors.unseen_fire),
        Marcher(cfg.behaviors.march, cfg.threats),  # a void ray, a carrier: armed
        SupportSafety(cfg.behaviors.support_safety),
        ScoutRun(cfg.behaviors.scout_run),
    ]
    if race is not None:
        macro = race.macro(cfg, race)
        # auto_gas is shared: every race with gas buildings, unless its own list has one
        if race.gas_buildings and not any(b.id == AutoGas.id for b in macro):
            macro.append(AutoGas(cfg.macro.auto_gas, race))
        # auto_cancel is shared: every race (deviation 150)
        if not any(b.id == AutoCancel.id for b in macro):
            macro.append(AutoCancel(cfg.macro.auto_cancel, race))
        # auto_deploy is shared: every race (deviation 185)
        if not any(b.id == AutoDeploy.id for b in macro):
            macro.append(AutoDeploy(cfg.macro.auto_deploy, race))
        if not any(b.id == AutoStep.id for b in macro):  # every race, off by default
            macro.append(AutoStep(cfg.macro.auto_step, race))
        not_moded = [b.id for b in macro if not isinstance(b, ModedBehavior)]
        if not_moded:
            raise TypeError(
                f"{race.name}: RaceProfile.macro must return ModedBehavior (MacroBase, a cast), "
                f"{not_moded}"
            )
        budget = Budget()  # one per game: no two of them spend the same minerals in a step
        # one per game: every macro behavior counts a drying base the same (deviation 98)
        work = cfg.macro.idle_worker
        bases = BaseMinerals(
            race.townhalls,
            work.minerals_per_worker,
            work.lookahead_s,
            work.field_rate_s,
            work.lookahead_moves,
        )
        gas = next((b for b in macro if isinstance(b, AutoGas)), None)
        for behavior in macro:
            if not isinstance(behavior, MacroBase):  # a cast: no money, bases or gas of its own
                continue
            behavior.budget = budget
            behavior.bases = bases
            if gas is not None:  # gas places counted as auto_gas plans them (deviation 163)
                behavior.gas_slots = gas.slots
            if isinstance(behavior, AutoSupply):  # its holds are for the supply building
                budget.describe(behavior.id, race.supply_item, behavior.supply.min_minerals)
        behaviors += macro
    else:
        behaviors += _deploy_alone(cfg)
    ids = [b.id for b in behaviors]
    if len(set(ids)) != len(ids):
        raise ValueError(f"two behaviors share an id: {sorted(ids)}")
    behaviors.sort(key=lambda b: -b.priority)
    return {b.id: b for b in behaviors}


def _deploy_alone(cfg: Config) -> list[Behavior]:
    """micro_only: auto_deploy runs too (it is micro, with a mode: deviation 185), for the race
    played when it has a RaceProfile (random has none until SC2 picks)."""
    from copilot.races import RaceNotSupported, get_race

    try:
        race = get_race(cfg.game.race)
    except RaceNotSupported:
        return []
    return [AutoDeploy(cfg.macro.auto_deploy, race)]
