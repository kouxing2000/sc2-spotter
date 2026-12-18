"""Every behavior and assist is covered by the lean suite (docs/agent-harness.md #4; Steven,
2026-11-25: "Do 1, 2, 4, 6"). A scenario nobody runs breaks quietly: the test audit found 15
not run since 11-22/23 while copilot/ had 33 commits. So each id the code has (the assists
catalog, the micro registry, every race's behaviors, the coach and auto_group) must be named in
some lean item's `covers:` in config/suites.yaml, and every name there must be real."""

from __future__ import annotations

from copilot.assists import catalog
from copilot.config import load_config
from copilot.control.switches import COACH_SWITCHES
from copilot.micro.registry import BEHAVIOR_IDS, build_behaviors
from copilot.races import get_race
from scenarios.suite import load_suites

RACES = ("terran", "protoss", "zerg")

# Sub-features with a switch of their own, named <id>.<feature> in `covers`. Add one here when a
# feature gets its own config switch, and name the item that exercises it in suites.yaml.
FEATURES = {
    "auto_gas.plan": "macro.auto_gas.plan: workers on gas by how the gas is used (deviation 163)",
    "auto_group.group2": "auto_group.group 2: new army there, group 1 kept out (2026-11-25)",
    "auto_group.when": "auto_group.wait_while_selected, quiet_s: when to update (deviation 204)",
    "auto_group.tab": "auto_group.wait_while_mixed: not while his Tab subgroup counts (236)",
    "auto_supply.money_hold": "macro.auto_supply.max_hold_s: money held for the supply building",
    "auto_supply.urgent_hold": "macro.auto_supply.urgent_hold: hold longer near a block (170)",
    "auto_supply.pylon_placement": "races.protoss.pylon_placement: spread pylons (deviation 100)",
    "auto_chrono.key_path": "races.protoss.auto_chrono.key_path: what the build and its plan "
    "wait for is boosted first (deviation 340; protoss_build's chrono_key_path check)",
    "auto_supply.repower": "races.protoss.repower: a pylon for unpowered buildings (deviation 103)",
    "auto_supply.safe_placement": "macro.placement.safe: no building near one lost lately or in "
    "a visible enemy's reach, for auto_supply and auto_step (deviation 295)",
    "auto_supply.finish_abandoned": "macro.auto_supply.finish_abandoned: a Terran depot being "
    "built with no SCV is finished where safe, else not counted as on the way (deviation 299)",
    "auto_step.finish_abandoned": "macro.auto_step.finish_abandoned: a Terran building auto_step "
    "placed itself, being built with no SCV, is finished where safe; the human's never (303)",
    "idle_worker.balance": "a drying base's workers to another base (deviations 98, 99)",
    "coach.plan": "coach.plan: the build's game plan, when to defend or attack (deviation 178)",
    "coach.build_afford": "coach.build_afford: a step said again once affordable (deviation 179)",
    "coach.scout": "coach.scout: scouting timings, not seen for a while, reads (deviation 186)",
    "coach.production_more": "idle_production.more: all production busy, money banked (187)",
    "coach.gas_more": "coach.gas_more: gas short, every gas building full (deviation 187)",
    "coach.build_skip": "coach.build_skip: a step left behind is skipped (!skip, 2026-11-30)",
    "coach.upgrade_next": "coach.upgrade_next: an idle upgrade building (!upgrade, 2026-11-30)",
    "coach.build_pause": "coach.build_pause: you clearly went another way, the build's prompts "
    "paused, said once with !build of the closest build (Steven 2026-12-18; deviation 366)",
    "coach.building_lost": "coach.building_lost: a key building lost, none left or coming: "
    '"兵营没了，补一个", again per repeat_s (Steven 2026-12-15; deviation 304)',
    "coach.map_bases": "coach.map_bases: the bases the map gives us; the build's expansions "
    "past them skipped, said once (Steven 2026-12-15; deviation 313)",
    "march.front_first": "behaviors.march.front_first: front-liners walk in front (2026-12-04)",
    "march.hurt_back": "behaviors.march.hurt_back: hurt units keep behind the healthy on the "
    "walk (2026-12-17; deviation 356; march_hurt)",
    "scout_run.watch": "behaviors.scout_run.after watch: stands outside their natural, says "
    "their army coming out (2026-12-07; home is the default the same item plays first)",
    "kite.air": "behaviors.kite.air: flyers kite too, on the move if they fire on it (240)",
    "kite.carrier": "behaviors.kite.carrier: a carrier with its interceptors out backs off "
    "slower anti-air, within the leash (deviation 301; carrier_kite)",
    "air_focus.kite_too": "behaviors.air_focus.kite_too: a flyer kite takes shoots anti-air "
    "first too (deviation 306)",
    "armed_first.kite_too": "behaviors.armed_first.kite_too: kite's (and retreat's) shot takes "
    "an armed enemy before a harmless one (deviation 312)",
    "low_hp_retreat.air": "behaviors.low_hp_retreat.air: hurt flyers pull back off anti-air (241)",
    "low_hp_retreat.fire_back": "behaviors.low_hp_retreat.fire_back: a hurt ground unit fires "
    "one shot on the way back when ready and an enemy is in range, only runs below run_below "
    "(deviation 290)",
    "auto_join.air": "behaviors.auto_join.air: idle flyers join a fight they can shoot (242)",
    "effect_dodge.air": "behaviors.effect_dodge.air: flyers dodge the effects that hit air "
    "(threats.air_effects), not mid-Yamato or mid-jump (deviation 296; air_dodge)",
    "auto_repair.crew": "macro.auto_repair.repairers_max, repair_target_s: SCVs by the health "
    "missing (deviation 250; terran_repair: a BC from 25% gets 4, repaired in about 15 s)",
    "lease.keep_channels": "lease.keep_channels: a unit casting a Yamato is taken by no other "
    "behavior (deviation 247; terran_yamato: each Yamato hits within 1.5 s of its order going)",
    "lease.leave_selected_workers": "lease.leave_selected_workers: a worker he has selected is "
    "his, no command to it (deviation 348; selected_worker: the probe that placed his pylon "
    "stays idle and selected, another is sent to mine)",
}

# What kind of test an item is: not an id, allowed in `covers`.
TAGS = {
    "simtest": "a simulated player plays a build (scenarios/simtest.py)",
    "autotest": "an unattended game whose summary is checked (copilot/autotest.py)",
    "realtime": "at game speed: step times",
    "load": "a build played with real load (protoss_build, zerg_build)",
    "logging": "the run's logs, marks and error isolation (logcheck)",
    "takeback": "the human takes a lease back (the cocontrol drills)",
    "remind": "macro behaviors on remind: the voice instead of acting",
    "rule3": "ids and numbers checked against this SC2 (an investigation)",
    "unknown_ids": "unit types burnysc2 lacks do not stop the game (copilot/compat.py; xelnaga)",
    "restart": "!restart: the game again on the same SC2, a new copilot each game (deviation 347)",
    "teammate": "the copilot plays player 2, the teammate (copilot/teammate/; deviation 350)",
    "team_maps": "a team map's start locations and whom its script moves (copilot/team_maps.py; "
    "deviations 330, 349, 358)",
}

# Deliberately in no lean item, and why (each must be a real id or feature, and not covered).
NOT_IN_LEAN = {
    # kite picks the target as air_focus does: unit tests (tests/test_air_micro.py,
    # test_a_kited_flyer_shoots_anti_air_first_while_air_focus_is_on); scenario air_focus
    # switches kite off to weigh air_focus alone
    "air_focus.kite_too": "unit tests only",
    # kite's shot: an armed enemy before a harmless one (larvae, eggs); unit tests
    # (tests/test_armed_first.py); scenario armed_first switches kite off to weigh it alone
    "armed_first.kite_too": "unit tests only",
    # hold events do not say whether a hold was urgent, so no lean game is known to show it;
    # unit tests in tests/test_urgent_hold.py, and Phase 1's simtests when it came (f9aa72a:
    # hellbanshee seed 2, the 85-cap block 14.5 -> 5.5 s)
    "auto_supply.urgent_hold": "unit tests only",
    # auto_group's numbers from the start window (2026-11-29): config values, not behaviors.
    # Unit tests (tests/test_assists.py, test_gui_assists_layout.py, test_launcher.py); the
    # lean `group` item plays the config's (2, 1); `scenario group --assist army_group=3` was
    # run by hand. The brief kept them out of config/suites.yaml
    # ("scenario group 已经在 lean 里就行")
    "army_group": "unit tests; lean group runs the default",
    "exclude_group": "unit tests; lean group runs the default",
    "buildings_group": "unit tests; lean building_group runs the default",
}


def code_ids() -> set[str]:
    cfg = load_config()
    # micro, macro (each race's too), coach, group; the coach's rules with a switch of their own
    # (deviation 190) are its features: the assist `plan` is coach.plan
    ids = {f"coach.{a.id}" if a.id in COACH_SWITCHES else a.id for a in catalog(cfg).assists}
    ids |= set(BEHAVIOR_IDS)
    for race in RACES:
        ids |= set(build_behaviors(cfg, get_race(race)))
    return ids


def covered(suite: str) -> dict[str, list[str]]:
    """name -> the items of `suite` that name it."""
    out: dict[str, list[str]] = {}
    for stream in load_suites()[suite].streams:
        for item in stream:
            for name in item.covers:
                out.setdefault(name, []).append(item.name)
    return out


def test_every_id_in_the_code_is_covered_by_a_lean_item() -> None:
    ids = code_ids()
    assert {"unseen_fire", "auto_group", "coach", "auto_shield", "auto_creep"} <= ids
    lean = covered("lean")
    missing = sorted((ids | set(FEATURES)) - set(lean) - set(NOT_IN_LEAN))
    assert not missing, (
        f"in no lean item's covers (config/suites.yaml): {missing}. Add the item that exercises "
        "it, or a scenario for it; or, deliberately, NOT_IN_LEAN here with the reason"
    )


def test_every_item_says_what_it_covers_with_real_names() -> None:
    known = code_ids() | set(FEATURES) | set(TAGS)
    problems = []
    for suite in load_suites().values():
        for stream in suite.streams:
            for item in stream:
                if not item.covers:
                    problems.append(f"{suite.name}/{item.name}: no covers")
                problems += [
                    f"{suite.name}/{item.name}: {name!r} is no id, feature or tag"
                    for name in item.covers
                    if name not in known
                ]
    assert not problems, problems


def test_the_exceptions_are_real_and_still_needed() -> None:
    real = code_ids() | set(FEATURES)
    assert set(NOT_IN_LEAN) <= real, set(NOT_IN_LEAN) - real
    lean = covered("lean")
    stale = {name: lean[name] for name in NOT_IN_LEAN if name in lean}
    assert not stale, f"covered now, take them out of NOT_IN_LEAN: {stale}"


def test_the_loader_reads_covers_and_keeps_the_command() -> None:
    lean = load_suites()["lean"]
    items = {i.name: i for s in lean.streams for i in s}
    kite = items["kite_amove"]
    assert kite.args == ("scenario", "kite_amove") and "unseen_fire" in kite.covers
    sim = items["sim-t-tvz211"]
    assert sim.args[0] == "simtest" and sim.args[-1] == "--strict" and "simtest" in sim.covers
