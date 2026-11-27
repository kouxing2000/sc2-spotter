"""Zerg's own settings (config/races/zerg.yaml), beyond the shared RaceConfig: what only Zerg has.

  larva        the rules for larva, which drones, overlords and the army all come from:
               how much of it auto_worker may turn into drones (`share`, `opening_share`),
               how long it waits after you morph larva yourself (`human_pause_s`), and when
               the coach calls larva "piling up" (`full` at one hatchery)
  auto_inject  the race-only macro behavior (Steven, 2026-11-22: "Yes, both"): its mode,
               priority, label and color like the shared ones, plus its own numbers
  auto_queens  queens from the hatcheries: one inject queen per hatchery plus `creep_queens`
               (Steven, 2026-11-23: inject queens and creep queens)
  auto_creep   creep queens put creep tumors toward the next bases and the front, and each
               tumor spreads once; inject queens' spare energy; creep queens walk back home
  supply_warn  the coach's "补领主" while auto_supply is on auto, when it could not
  early_overlords  auto_supply's overlords earlier when your units take the larva
  larva_short  the coach's "build a hatchery" when larva runs short

The shared behaviors' numbers for Zerg (an overlord's lead time, the labels) are zerg.yaml's
`macro:` overrides; those keys are the shared ones (copilot.config.MacroConfig).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from copilot.config import MacroBehaviorConfig, RaceConfig, RestoreMode


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LarvaConfig(_Strict):
    """Larva is shared: a drone, an overlord and a zergling all take one. auto_worker keeps a
    share of it for you (docs/races/zerg.md, Z2)."""

    # auto_worker morphs a drone only while the drone eggs, the new one included, are at most
    # this share of all larva and eggs: the rest of your larva production stays yours
    share: float = Field(default=0.5, ge=0.0, le=1.0)
    # before a spawning pool is finished, larva can only be drones or overlords: this share
    opening_share: float = Field(default=1.0, ge=0.0, le=1.0)
    # you morphed larva yourself (zerglings, a drone...): auto_worker leaves larva alone this long
    human_pause_s: float = Field(default=3.0, ge=0.0)
    # Z36 (the value report, 2026-11-25: worker production idle 166 s / 10 min on vs 48 off; 70%
    # of it the share): you have not morphed a larva for this long and drones are short: your
    # share is used too (share 1.0) until you morph one again. 0: always keep it (Z2 as before)
    share_release_s: float = Field(default=8.0, ge=0.0)
    # Z37 (value 2026-11-26: 1:50-2:15 the drones stayed at 19 with 155-525 minerals banked while
    # the natural was being built): a hatchery being built counts in auto_worker's target, 2 a
    # mineral field it will have, once it is done within idle_worker.lookahead_s (Steven's 120 s
    # look-ahead; the build time from the game data). false: finished hatcheries only
    count_building: bool = True
    # Z38 (seed 1: the 2nd overlord at 16/22, 0:35, put the natural 8 s behind): before a pool
    # is finished, larva can only be drones or overlords, so auto_supply's overlord waits while
    # the supply left is more than the larva could fill before it is out. false: Z3's rule only
    overlord_bound: bool = True
    # a hatchery's natural larva: one this often while it has fewer than 3 (unverified)
    spawn_s: float = Field(default=11.0, gt=0.0)
    # Z39 (value seed 1: drones at 1:20 and 1:28 took the 200 the player saved for the 17 pool,
    # 1:33 vs 1:13 off): auto_worker drones freely up to the supply of the build's next step,
    # then leaves that step's minerals to you for this long after it is due (a drone only from
    # the minerals above them). 0: never
    build_yield_s: float = Field(default=20.0, ge=0.0)
    # ...and once its minerals are there, you have this long to start it (the simulated player
    # reacts in 0.8-4 s); then the drones go on (value 2026-11-26: without it the drones waited
    # 75 s a game, mostly for steps the player was not at yet)
    build_react_s: float = Field(default=6.0, ge=0.0)
    # the coach (idle production): a finished hatchery with this many larva (each larva counts
    # for its nearest hatchery) has stopped making larva: 3 is SC2's natural cap (unverified)
    full: int = Field(default=3, ge=1)


class AutoInjectConfig(MacroBehaviorConfig):
    """auto_inject: an idle queen with the energy injects the nearest hatchery that has no inject
    running (EFFECT_INJECTLARVA; the hatchery's QUEENSPAWNLARVATIMER buff). Every key has a
    default, so zerg.yaml or an override file may give only the ones it changes."""

    priority: int = 35
    max_duration_s: float = Field(default=8.0, gt=0.0)  # walk to the hatchery (on creep) + cast
    min_human_quiet_ms: int = Field(default=3000, ge=0)  # a queen you ordered is left alone
    color: tuple[int, int, int] = (200, 255, 80)
    label: str = "AI-inject"
    min_energy: float = Field(default=25.0, ge=0.0)  # an inject's cost (unverified)
    max_distance: float = Field(default=10.0, gt=0.0)  # a queen injects a hatchery this close
    # the coach's energy_ready says "注卵" when a hatchery near a queen with the energy has gone
    # this long without an inject and none on the way (auto: only when the copilot could not)
    late_s: float = Field(default=4.0, ge=0.0)


class AutoQueensConfig(MacroBehaviorConfig):
    """auto_queens: an idle finished hatchery (lair, hive) trains a queen (TRAINQUEEN_QUEEN)
    while queens (alive, training, just ordered) are below `per_hatchery` per finished hatchery
    plus `creep_queens`, at most `max_queens`; only once a spawning pool is finished. One at a
    time per hatchery, nothing queued."""

    priority: int = 28  # after auto_supply (30), before auto_worker's drones (25)
    max_duration_s: float = Field(default=0.5, gt=0.0)  # one train command
    min_human_quiet_ms: int = Field(default=3000, ge=0)
    color: tuple[int, int, int] = (255, 140, 210)
    label: str = "AI-queen"
    # "补女王": remind mode's line, and auto mode's tell-first line (tell_first_s)
    remind_cooldown_s: float = Field(default=30.0, ge=0.0)
    per_hatchery: int = Field(default=1, ge=0)  # inject queens: one per finished hatchery
    creep_queens: int = Field(default=2, ge=0)  # and these for creep (auto_creep)
    max_queens: int = Field(default=8, ge=0)
    # a queen's minerals and supply when the game data has none (read at the start: 175 and 2
    # in 5.0.17; the old 150 had SC2 refuse orders, Z22)
    cost: int = Field(default=175, ge=1)
    supply: float = Field(default=2.0, ge=0.0)
    # auto: when it cannot pay for a queen (or SC2 refused one for money), "补女王" first; you
    # then have this long with the money there before it trains one (Steven, 2026-11-24; Z22).
    # 0: off, it trains one as soon as it can pay
    tell_first_s: float = Field(default=5.0, ge=0.0)
    # a missing inject queen is saved for, as an overlord is (Z3): drones wait for its minerals;
    # a creep queen only comes from minerals nobody else holds this step
    save_for_inject: bool = True
    # a hatchery you gave a command (cancel, rally, a lair) trains no queen for this long
    human_hold_s: float = Field(default=20.0, ge=0.0)


class AutoCreepConfig(MacroBehaviorConfig):
    """auto_creep: creep queens (the queens beyond one per hatchery, see auto_queens) put creep
    tumors (BUILD_CREEPTUMOR_QUEEN) on creep toward the next bases and the front; a burrowed
    tumor spreads once (BUILD_CREEPTUMOR_TUMOR) when the game says it can. Never on a base's
    spot, a mineral line, a ramp or next to a building; never with an enemy near."""

    priority: int = 20
    max_duration_s: float = Field(default=12.0, gt=0.0)  # walk to the spot, then cast
    min_human_quiet_ms: int = Field(default=3000, ge=0)
    color: tuple[int, int, int] = (190, 90, 255)
    label: str = "AI-creep"
    remind_cooldown_s: float = Field(default=30.0, ge=0.0)  # remind mode: "可以铺军毯"
    min_energy: float = Field(default=25.0, ge=0.0)  # a queen's creep tumor (unverified)
    queen_reach: float = Field(default=12.0, gt=0.0)  # a queen looks this far for a spot
    # a tumor spreads this far (SC2: 10, unverified; 9 leaves a margin)
    tumor_reach: float = Field(default=9.0, gt=0.0)
    tumors: bool = True  # also spread from the tumors (false: queens only)
    min_gap: float = Field(default=5.0, ge=0.0)  # a new tumor at least this far from another
    next_bases: int = Field(default=3, ge=0)  # toward the nearest bases you have not taken
    # ...and toward the enemy, but no further than this share of the way from your start
    front: float = Field(default=0.45, ge=0.0, le=1.0)
    keep_off_base: float = Field(default=6.5, ge=0.0)  # a base's spot: a hatchery's 5x5
    keep_off_minerals: float = Field(default=2.5, ge=0.0)
    keep_off_ramp: float = Field(default=3.0, ge=0.0)
    keep_off_structure: float = Field(default=1.5, ge=0.0)  # beyond a building's radius
    safe_distance: float = Field(default=10.0, ge=0.0)  # no enemy this close to queen or spot
    # a queen you ordered (anything but a tumor or an inject) is yours this long
    human_hold_s: float = Field(default=20.0, ge=0.0)
    plan_every_s: float = Field(default=0.5, gt=0.0)  # look for spots at most this often
    check_every_s: float = Field(default=1.0, gt=0.0)  # ask which tumors can spread (one query)
    # a tumor that could not spread for this long since it was first seen has spread already
    # (yours, or one the copilot did not see): it is not asked about again
    spent_after_s: float = Field(default=60.0, gt=0.0)
    sample_every_s: float = Field(default=30.0, gt=0.0)  # the summary's creep samples
    # Steven, 2026-11-24 ("Yes, those three"): an inject queen with spare energy puts a tumor
    # on her own hatchery's creep: only from inject_min_energy (50: 25 stays for the next
    # inject), within inject_reach of her hatchery, and only while her hatchery's inject has
    # at least inject_margin_s left (an inject lasts inject_s, unverified)
    inject_queens: bool = True
    inject_min_energy: float = Field(default=50.0, ge=0.0)
    inject_reach: float = Field(default=8.5, gt=0.0)  # she stays in auto_inject's 10 of it
    inject_s: float = Field(default=29.0, gt=0.0)
    inject_margin_s: float = Field(default=8.0, ge=0.0)
    # ...and a creep queen waiting for energy (or with no spot) walks back to home_distance
    # from the nearest hatchery when she is further than home_distance + home_slack (so she
    # is not left at the creep edge); an inject queen after her spare tumor, to her own
    home: bool = True
    home_distance: float = Field(default=4.0, ge=0.0)
    home_slack: float = Field(default=4.0, ge=0.0)


class SupplyWarnConfig(_Strict):
    """Steven, 2026-11-24: "补领主" while auto_supply is on auto, when your money or larva went
    to your own units and the copilot could not make the overlord (the coach,
    copilot/races/zerg_coach.py). Never while an overlord is on the way. The lines, cooldowns
    and priorities are the coach's supply_blocked and supply_soon."""

    enabled: bool = True
    starved_s: float = Field(default=3.0, ge=0.0)  # short, nothing coming, this long
    # supply_soon: from this cap on (the 13 overlord is left alone), at this supply left or less,
    # while supply rose in the last rising_s (something is being made)
    from_cap: int = Field(default=15, ge=0)
    supply_left: int = Field(default=2, ge=0)
    rising_s: float = Field(default=15.0, gt=0.0)


class EarlyOverlordsConfig(_Strict):
    """Steven, 2026-11-24 ("让虫族会话也提前补领主"): auto_supply on auto, after the opening, when
    at most `scarce_larva` larva are idle (your units take the rest), an overlord the lead rule
    would want within `extra_lead_s` more is morphed now, and its minerals are held until a
    larva is there, so your next unit does not take the last larva first (Z19)."""

    enabled: bool = True
    scarce_larva: int = Field(default=1, ge=0)
    # about a hatchery's next natural larva (11 s, unverified)
    extra_lead_s: float = Field(default=12.0, ge=0.0)


class LarvaShortConfig(_Strict):
    """Steven, 2026-11-24 ("虫卵不够是不是会提醒补基地"): the coach's idle_production also says to
    build a hatchery when, over the last `short_s`, on average at most `max_idle_per_hatchery`
    larva were idle per finished hatchery (your units take it as fast as it hatches), with at
    least `min_minerals` banked, every inject on time (a late inject is said instead), not
    supply blocked (overlords first), under 200 supply, and no hatchery on the way. A free base
    within `expand_within` of a hatchery of yours, nearer to you than to the enemy, with no
    enemy within `safe_distance` of it, is named; else a hatchery at home (Z20)."""

    enabled: bool = True
    short_s: float = Field(default=20.0, gt=0.0)
    max_idle_per_hatchery: float = Field(default=0.5, ge=0.0)
    min_minerals: int = Field(default=300, ge=0)  # a hatchery's cost (unverified)
    expand_within: float = Field(default=40.0, ge=0.0)
    safe_distance: float = Field(default=15.0, ge=0.0)


class AutoTransfuseConfig(MacroBehaviorConfig):
    """auto_transfuse (Z40): a queen transfuses an own unit or building that is hurt in a fight
    and worth it. Measured (scenario zerg_casts): 50 energy, 75 life at once (and more over the
    TRANSFUSION buff's 7.14 s), cast range 7 (the game data's; read in the game)."""

    priority: int = 47  # above kite (45), auto_join and auto_inject; below low_hp_retreat (50)
    max_duration_s: float = Field(default=2.0, gt=0.0)  # a short walk into range, the cast
    min_human_quiet_ms: int = Field(default=500, ge=0)  # a queen you just ordered is yours
    restore: RestoreMode = "prior"  # she goes back to what she was doing
    color: tuple[int, int, int] = (255, 120, 170)
    label: str = "AI-transfuse"
    remind_cooldown_s: float = Field(default=8.0, ge=0.0)
    energy: float = Field(default=50.0, gt=0.0)  # measured: 49.9 (with regeneration)
    heal: float = Field(default=75.0, gt=0.0)  # at once (measured: 30.7 -> 106.2)
    range: float = Field(default=7.0, gt=0.0)  # the game data's cast range when it is read
    walk: float = Field(default=1.5, ge=0.0)  # a target this far beyond the range: she walks
    below: float = Field(default=0.5, gt=0.0, le=1.0)  # life at most this share of its max
    min_missing: float = Field(default=75.0, ge=0.0)  # missing at least this much (the heal)
    min_value: int = Field(default=100, ge=0)  # minerals + gas: no zerglings, banelings, drones
    hit_s: float = Field(default=2.0, gt=0.0)  # it lost life this recently: in a fight
    target_cooldown_s: float = Field(default=7.0, ge=0.0)  # the same target again (buff: 7.14 s)
    inject_keep: float = Field(default=25.0, ge=0.0)  # an inject queen keeps her next inject
    creep_keep: float = Field(default=25.0, ge=0.0)  # a creep queen keeps her next tumor


class AutoBileConfig(MacroBehaviorConfig):
    """auto_bile (Z41): a ravager throws Corrosive Bile only at a target that cannot move away
    (a sieged tank, a landed liberator, a burrowed widow mine or lurker, a force field, an enemy
    building that shoots ground or a bunker), and only as many as it takes. Measured (scenario
    zerg_casts): cast range 9 (game data), 60 damage (armor does not lower it), lands 2.23 s
    after the order."""

    priority: int = 47  # as auto_transfuse (other units); above kite (45)
    max_duration_s: float = Field(default=1.0, gt=0.0)  # one throw, done the next step
    min_human_quiet_ms: int = Field(default=500, ge=0)
    restore: RestoreMode = "prior"  # the ravager goes back to what it was doing
    color: tuple[int, int, int] = (190, 255, 60)
    label: str = "AI-bile"
    remind_cooldown_s: float = Field(default=8.0, ge=0.0)
    range: float = Field(default=9.0, gt=0.0)  # the game data's cast range when it is read
    damage: float = Field(default=60.0, gt=0.0)  # measured against armor 1: 60
    land_s: float = Field(default=2.3, gt=0.0)  # measured: 2.23 s; a bile in flight counts
    # a ravager's next bile: one 7.05 s after the last order was refused (Cooldown; lean
    # 2026-11-26), so about 7.14 s (10 at normal speed) from the cast itself (unverified)
    cooldown_s: float = Field(default=7.5, ge=0.0)


class ZergSettings(RaceConfig):
    """`SETTINGS` of copilot/races/zerg.py: config/races/zerg.yaml is validated with this."""

    larva: LarvaConfig = LarvaConfig()
    auto_inject: AutoInjectConfig = AutoInjectConfig()
    auto_queens: AutoQueensConfig = AutoQueensConfig()
    auto_creep: AutoCreepConfig = AutoCreepConfig()
    supply_warn: SupplyWarnConfig = SupplyWarnConfig()
    early_overlords: EarlyOverlordsConfig = EarlyOverlordsConfig()
    larva_short: LarvaShortConfig = LarvaShortConfig()
    auto_transfuse: AutoTransfuseConfig = AutoTransfuseConfig()
    auto_bile: AutoBileConfig = AutoBileConfig()
