"""The 2v2 teammate (copilot/teammate/, T1): its books, its decisions, its map, its lineup and
its commands, without SC2."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import config
from fakes_bot import SinkBot as FakeBot
from fakes_bot import fake_bot
from pydantic import ValidationError
from s2clientprotocol import raw_pb2
from sc2.game_state import ActionError, ActionRawUnitCommand
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2
from sc2.unit import Unit

from copilot import main as cli
from copilot import mpq, teams
from copilot.config import TeammateConfig, TeammateStep
from copilot.lease.ledger import BurnySink, CommandLedger
from copilot.lease.models import Command
from copilot.snapshot import ObservedError, OpenTerrain, SnapshotBuilder
from copilot.team_maps import (
    BANK_INIT,
    BANK_LIFE,
    DESELECT_INIT,
    GAS_OFF,
    GATE_LOOPS,
    GATE_OPEN,
    GATE_SEEN,
    LEND_ABOVE,
    NO_SPEND,
    TEAMMATE_MARKER,
    bank_marker,
    make_team_map,
    team_map_name,
    team_script,
)
from copilot.teammate import plan as P
from copilot.teammate.bank import Bank, allowance
from copilot.teammate.teammate import Charge, Teammate, split_bank

MELEE_SCRIPT = "\r\n".join(
    [
        'include "TriggerLibs/NativeLib"',
        "void InitLibs () {",
        "    libNtve_InitLib();",
        "}",
        "bool gt_MeleeInitialization_Func (bool testConds, bool runActions) {",
        "    MeleeInitResources();",
        "    MeleeInitUnits();",
        "    MeleeInitAI();",
        "    MeleeInitOptions();",
        "    return true;",
        "}",
        "bool gt_Other_Func (bool testConds, bool runActions) {",
        "    return true;",
        "}",
    ]
)
TEAMS = ((1, 2), (3, 4))
MOVE = AbilityId.MOVE_MOVE.value


# ---------------------------------------------------------------- the bank (spike S10d)


def test_the_bank_counts_what_the_fields_lost() -> None:
    bank = Bank()
    assert bank.minerals() == 50  # the start
    bank.see_fields({1: 1800, 2: 900})  # first sight: counts from now on
    bank.see_fields({1: 1790, 2: 895, 3: 1800})
    assert bank.minerals() == 65
    # two probes holding a trip each: taken from the fields, not in the bank yet
    assert bank.minerals(carrying=2) == 55
    assert bank.minerals(carrying_rich=1) == 58
    bank.spend(50, 0)
    assert bank.minerals() == 15
    bank.refund(50, 0)  # the game refused the order
    assert bank.minerals() == 65


def test_the_bank_counts_gas_and_reservations() -> None:
    bank = Bank()
    bank.see_geysers({7: 2250})
    bank.see_geysers({7: 2242})
    assert bank.gas() == 8 and bank.gas(carrying=1) == 4
    bank.reserve(100, 0)
    assert bank.reserved_minerals == 100 and bank.minerals() == 50  # still in the game's bank
    bank.release(150, 0)
    assert bank.reserved_minerals == 0


def test_a_refusal_pulls_the_estimate_under_the_price() -> None:
    bank = Bank()
    bank.see_fields({1: 1800})
    bank.see_fields({1: 1440})  # 50 + 360 = 410
    bank.too_high("minerals", 400, bank.minerals())
    assert bank.minerals() == 395  # a trip under the price
    bank.too_high("minerals", 400, 300)  # an estimate already under it: nothing to pull
    assert bank.minerals() == 395


def test_the_bank_markers_show_the_bank() -> None:
    """S10m: the map sets two markers' life to player 2's minerals + 1 and gas + 1; then the
    bank is what they show, and a refusal means someone else (Steven) spent it."""
    bank = Bank()
    bank.see_fields({1: 1800})
    bank.see_fields({1: 1440})
    assert not bank.exact and bank.minerals() == 410  # the estimate
    bank.see_bank(55, 12)
    assert bank.exact and bank.minerals(carrying=3) == 55 and bank.gas(carrying=1) == 12
    bank.too_high("minerals", 400, 410)
    assert bank.fix_minerals == 0
    bank.see_bank(None, None)  # a map without them: the estimate again
    assert bank.minerals() == 410
    assert bank_marker(BANK_LIFE + 1.0) == "minerals" and bank_marker(BANK_LIFE + 2) == "gas"
    assert bank_marker(1500.0) is None and bank_marker(BANK_LIFE + 4) is None
    assert bank_marker(BANK_LIFE + 3) == "gate"  # S10p


def test_it_may_spend_stevens_money_over_borrow_above() -> None:
    """Steven 2026-12-14: "超过 400 就允许他花"; only with the markers (an estimate too high
    would take his money unseen)."""
    assert allowance(650, 400, exact=True) == 250
    assert allowance(300, 400, exact=True) == 0
    assert allowance(650, 0, exact=True) == 0  # 0: never
    assert allowance(650, 400, exact=False) == 0
    assert TeammateConfig().borrow_above == 400


# ---------------------------------------------------------------- what it builds


def economy(**kw: Any) -> P.Economy:
    base: dict[str, Any] = dict(
        t=60.0,
        supply_used=16,
        supply_cap=23,
        minerals=0,
        gas=0,
        workers=16,
        bases_ready=1,
        bases=1,
        pylons_coming=0,
        gateways=1,
        cores=0,
        cores_ready=0,
        assimilators=0,
        assimilators_ready=0,
        free_geysers=2,
        producers=2,
        mineral_workers=16,
        mineral_room=16,
    )
    return P.Economy(**{**base, **kw})


def test_the_worker_target_counts_a_whole_base() -> None:
    """A target of 16 + the assimilators it had stopped the opening at 16 supply (first game,
    2026-12-13): the 17 assimilator waited for probes that waited for it."""
    cfg = TeammateConfig()
    e = economy()
    assert P.worker_target(e, cfg) == 22  # 16 on minerals, 2 x 3 on gas
    assert P.wants_probe(e, cfg)
    assert P.worker_target(replace(e, bases_started=3), cfg) == cfg.max_workers
    assert not P.wants_probe(replace(e, supply_used=23), cfg)  # supply blocked


def test_a_nexus_only_ordered_makes_no_probes_for_it() -> None:
    """Steven's first game (2026-12-14): its nexus was refused four times, and each time the
    target counted a second base and it trained probes for it."""
    cfg = TeammateConfig()
    ordered = economy(bases=2, bases_started=1)
    assert P.worker_target(ordered, cfg) == 22
    assert P.worker_target(replace(ordered, bases_started=2), cfg) == 44


def test_the_opening_waits_for_its_supply_and_skips_what_cannot_be() -> None:
    steps = [
        TeammateStep(supply=14, item="PYLON"),
        TeammateStep(supply=17, item="ASSIMILATOR"),
        TeammateStep(supply=18, item="GATEWAY"),
    ]
    assert P.opening_step(steps, 0, economy(supply_used=13)) == (0, None)
    assert P.opening_step(steps, 0, economy(supply_used=14)) == (0, "PYLON")
    assert P.opening_step(steps, 1, economy(supply_used=17)) == (1, "ASSIMILATOR")
    # no free geyser: that step is passed over
    assert P.opening_step(steps, 1, economy(supply_used=18, free_geysers=0)) == (2, "GATEWAY")
    assert P.opening_step(steps, 3, economy()) == (3, None)
    # no base it could take: the nexus too
    nexus = [TeammateStep(supply=30, item="NEXUS"), TeammateStep(supply=30, item="PYLON")]
    assert P.opening_step(nexus, 0, economy(supply_used=30)) == (0, "NEXUS")
    assert P.opening_step(nexus, 0, economy(supply_used=30, free_bases=0)) == (1, "PYLON")


def test_after_the_opening() -> None:
    cfg = TeammateConfig()
    calm = economy(supply_used=30, supply_cap=47, producers=3, workers=24, mineral_workers=10)
    assert P.after_opening(calm, cfg) == ["CYBERNETICSCORE", "ASSIMILATOR"]
    # free supply under supply_ahead + 2 a producer: a pylon first
    tight = replace(calm, supply_used=40)
    assert P.after_opening(tight, cfg)[0] == "PYLON"
    assert not P.supply_needed(replace(tight, pylons_coming=2), cfg)
    assert not P.supply_needed(replace(tight, supply_cap=200, supply_used=199), cfg)
    # its base full: a nexus, when none is on the way
    full = replace(calm, cores=1, mineral_workers=16, assimilators=2)
    assert P.after_opening(full, cfg) == ["NEXUS"]
    assert "NEXUS" not in P.after_opening(replace(full, bases=2), cfg)
    assert "NEXUS" not in P.after_opening(replace(full, free_bases=0), cfg)
    # money left over: another gateway, up to gateways_per_base a finished base
    rich = replace(full, mineral_workers=10, minerals=300)
    assert P.after_opening(rich, cfg) == ["GATEWAY"]
    assert P.after_opening(replace(rich, gateways=3), cfg) == []
    # gas banked: no more assimilators
    assert "ASSIMILATOR" not in P.after_opening(replace(calm, gas=P.GAS_ENOUGH), cfg)


def test_one_probe_a_gas_from_200_until_under_100() -> None:
    """One rule at 400 switched back and forth as the bank went 360-430 (Steven's first game,
    2026-12-14)."""
    saving = False
    seen = []
    for gas in (150, 199, 200, 150, 101, 100, 99, 150):
        saving = P.gas_saving(gas, saving)
        seen.append(P.gas_workers(3, saving))
    assert seen == [3, 3, 1, 1, 1, 1, 3, 3]


def test_it_waits_for_the_unit_the_mix_wants() -> None:
    """Taking a cheaper one instead made zealot after zealot while the gas piled up (first
    games: 11 zealots, 1 stalker, 1000 gas)."""
    mix = {"ZEALOT": 1.0, "STALKER": 2.0}
    have = {"ZEALOT": 1.0, "STALKER": 0.0}
    yes = {"ZEALOT": True, "STALKER": True}
    assert P.unit_choice(mix, have, yes, yes) == "STALKER"
    assert P.unit_choice(mix, have, yes, {"ZEALOT": True, "STALKER": False}) is None
    # no core yet: the stalker is not allowed, so the zealot
    assert P.unit_choice(mix, have, {"ZEALOT": True}, yes) == "ZEALOT"


# ---------------------------------------------------------------- its map


def test_the_teammate_script() -> None:
    script = team_script(MELEE_SCRIPT, TEAMS, "2v2", teammate=True)
    lines = script.split("\r\n")
    assert (
        "    libNtve_gf_SetAllianceOneWay(2, 1, "
        "libNtve_ge_AllianceSetting_AllyWithSharedVisionControlAndSpending);" in lines
    )
    assert (
        "    libNtve_gf_SetAllianceOneWay(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
        in lines
    )
    assert not any("libNtve_gf_SetAlliance(1, 2," in line for line in lines)
    assert (
        "libNtve_gf_SetAlliance(3, 4, libNtve_ge_AllianceSetting_AllyWithSharedVision);" in script
    )
    ai = lines.index("    MeleeInitAI();")
    assert lines[ai - 1] == "    AIStart(2, true, 0);"  # before the melee AI: S10b's pre2
    # after it: its leftover AI sends no probe to gas (S10k), the deselect trigger, the bank
    # markers (S10m)
    after = ["    " + line for line in (*GAS_OFF, DESELECT_INIT, BANK_INIT)]
    assert lines[ai + 1 : ai + 1 + len(after)] == after
    assert "AISetGasPeonCountOverride(2, -1, 0);" in GAS_OFF
    # Steven's money for the teammate: only while he has over 400 minerals, set by the bank
    # trigger each loop it changes (S10n); never at init (the second alliance block clears it)
    assert LEND_ABOVE == 400
    assert "    lend = PlayerGetPropertyInt(1, c_playerPropMinerals) > 400;" in lines
    assert "        PlayerSetAlliance(1, c_allianceIdSpend, 2, lend);" in lines
    # and Steven's orders may not use the teammate's money (S10p): closed after the second
    # alliance block (which gives it, S10j), opened by the gate marker for GATE_LOOPS loops
    no_spend = lines.index("    " + NO_SPEND)
    second = max(i for i, line in enumerate(lines) if "SetAllianceOneWay(2, 1," in line)
    assert no_spend > second and lines[no_spend + 1] == "    return true;"
    gate = lines.index(
        "    gate = UnitGetPropertyFixed(gv_copilotGate, c_unitPropLife, c_unitPropCurrent);"
    )
    assert lines[gate + 1 : gate + 4] == [
        "    if (gate > 500.0) {",
        "        gv_copilotOpen = 4;",
        "        PlayerSetAlliance(2, c_allianceIdSpend, 1, true);",
    ]
    assert "            PlayerSetAlliance(2, c_allianceIdSpend, 1, false);" in lines
    assert "    gv_copilotGate = gf_CopilotBankMarker(3);" in lines
    assert script.count("PlayerSetAlliance(") == 4
    assert GATE_SEEN < GATE_OPEN and GATE_LOOPS >= 3
    assert 'UnitCreate(1, "InvisibleTargetDummy"' in script  # not a larva: S10m
    assert "PlayerGetPropertyInt(2, c_playerPropMinerals) + 1" in script
    assert lines.index("void gt_CopilotBank_Init () {") < lines.index(
        "bool gt_MeleeInitialization_Func (bool testConds, bool runActions) {"
    )
    assert lines.index(TEAMMATE_MARKER) < lines.index(
        "bool gt_MeleeInitialization_Func (bool testConds, bool runActions) {"
    )
    assert "TriggerAddEventUnitSelected(t, null, 1, true);" in script  # S10h's desel_event
    assert "UnitSelect(EventUnit(), 1, false);" in script
    plain = team_script(MELEE_SCRIPT, TEAMS, "2v2")
    assert TEAMMATE_MARKER not in plain and "AIStart" not in plain
    assert "PlayerSetAlliance" not in plain and "AISetGasPeonCountOverride" not in plain
    assert BANK_INIT not in plain
    with pytest.raises(ValueError, match="MeleeInitAI"):
        team_script(MELEE_SCRIPT.replace("MeleeInitAI();", ""), TEAMS, "2v2", teammate=True)


def test_make_a_teammate_map(tmp_path: Path) -> None:
    source = tmp_path / "Melee" / "Four.SC2Map"
    objects = "".join(
        f'<ObjectPoint Id="{i}" Position="{10 + i},{20 + i},0" Type="StartLoc"/>' for i in range(4)
    )
    mpq.write(
        source,
        {
            "MapScript.galaxy": MELEE_SCRIPT.encode(),
            "Objects": f"<PlacedObjects>{objects}</PlacedObjects>".encode(),
        },
    )
    made = make_team_map(source, "2v2", tmp_path, teammate=True)
    assert made == tmp_path / "Teams" / "Four_2v2_teammate.SC2Map"
    assert team_map_name("Four", "2v2") == "Four_2v2"
    kind, _, mate = teams.read_team_map_full(made)
    assert kind == "2v2" and mate
    assert teams.map_problem("2v2", made.stem, made, teammate=True) is None
    # a Computer ally on it would not play (its AI is off there)
    assert "turns player 2's AI off" in str(teams.map_problem("2v2", made.stem, made))
    plain = make_team_map(source, "2v2", tmp_path)
    assert "needs a teammate map" in str(teams.map_problem("2v2", plain.stem, plain, teammate=True))
    with pytest.raises(ValueError, match="a 2v2 map"):
        make_team_map(source, "3v3", tmp_path, teammate=True)
    assert teams.teammate_map("Flat64_2v2") == "Flat64_2v2_teammate"
    assert teams.teammate_map("Flat64_2v2_teammate") == "Flat64_2v2_teammate"


# ---------------------------------------------------------------- its lineup


def test_the_teammate_in_the_config() -> None:
    cfg = config(
        {"game": {"mode": "2v2", "allies": [{"race": "protoss", "controller": "teammate"}]}}
    )
    assert cfg.game.has_teammate and cfg.teammate.mode == "coach"  # 陪练: Steven's default
    assert not config({"game": {"mode": "2v2"}}).game.has_teammate
    with pytest.raises(ValidationError, match="protoss for now"):
        config({"game": {"mode": "2v2", "allies": [{"race": "zerg", "controller": "teammate"}]}})
    with pytest.raises(ValidationError, match="Computers only"):
        config({"game": {"opponent": {"race": "zerg", "controller": "teammate"}}})


def namespace(**kw: Any) -> argparse.Namespace:
    base = dict(
        command="simtest",
        race="terran",
        vs=None,
        mode=None,
        ally=None,
        teammate=False,
        difficulty=None,
        ai_build=None,
        map=None,
        config=None,
        build=None,
        assist=None,
    )
    return argparse.Namespace(**{**base, **kw})


def test_the_command_line_teammate() -> None:
    game = cli._load_unchecked(namespace(teammate=True, vs="zerg", difficulty="Easy")).game
    assert game.mode == "2v2" and game.has_teammate
    assert game.allies[0].race == "protoss" and game.map == "Flat64_2v2_teammate"
    assert [o.difficulty for o in game.opponents] == ["Easy", "Easy"]
    chosen = cli._load_unchecked(namespace(teammate=True, map="Yellowjacket_2v2")).game
    assert chosen.map == "Yellowjacket_2v2_teammate"
    computer = cli._load_unchecked(namespace(mode="2v2", ally="terran")).game
    assert not computer.has_teammate and computer.map == "Flat64_2v2"
    with pytest.raises(teams.TeamError, match="only in 2v2"):
        cli._lineup_changes(namespace(teammate=True, mode="1v1"), config())


# ---------------------------------------------------------------- its commands


def add(bot: FakeBot, tag: int, alliance: int) -> None:
    proto = raw_pb2.Unit(tag=tag, unit_type=UnitTypeId.ZEALOT.value, alliance=alliance)
    bot.all_units.append(Unit(proto, bot))  # type: ignore[arg-type]


def test_the_teammate_sink_sends_to_player_2_only() -> None:
    bot = FakeBot()
    add(bot, 1, raw_pb2.Self)
    add(bot, 2, raw_pb2.Ally)
    add(bot, 3, raw_pb2.Enemy)
    mate = BurnySink(bot, ally=True)  # type: ignore[arg-type]
    move = Command(MOVE, (10.0, 10.0))
    assert mate.send(2, move) and not mate.send(1, move) and not mate.send(3, move)
    copilot = BurnySink(bot)  # type: ignore[arg-type]  # the copilot's own: still only ours
    assert copilot.send(1, move) and not copilot.send(2, move)
    assert [c.unit.tag for c in bot.done] == [2, 1]


def test_the_teammate_ledger_commands_only_its_units() -> None:
    """Its lease domain: player 2's units this step (rule 4: no lease, no command)."""
    bot = FakeBot()
    add(bot, 1, raw_pb2.Self)
    add(bot, 2, raw_pb2.Ally)
    mate = Teammate(config(), BurnySink(bot, ally=True))  # type: ignore[arg-type]
    mate.tags = frozenset({2})
    assert mate.owns(2) and not mate.owns(1)
    assert isinstance(mate.ledger, CommandLedger)
    assert mate._issue(2, Command(MOVE, (5.0, 5.0)), "test")
    assert not mate._issue(1, Command(MOVE, (5.0, 5.0)), "test")  # Steven's: refused
    assert mate.ledger.stats.refused == 1 and mate.stats["orders"] == 1
    assert mate.status_text().startswith("MATE: ")  # ASCII (S4)


def test_the_copilot_does_not_see_the_teammates_commands() -> None:
    """Player 2's commands show up in player 1's observation (shared control): the copilot's
    intent detection and ledger would take them for Steven's."""
    steven = ActionRawUnitCommand(1, 877, [10], False, Point2((59.5, 33.4)))
    mate = ActionRawUnitCommand(1, 877, [20, 21], False, Point2((40.0, 40.0)))
    bot = fake_bot([steven, mate])
    bot.state.action_errors = [ActionError(1, 10, 9), ActionError(1, 20, 9)]
    builder = SnapshotBuilder()
    both = builder.take(bot, 3, OpenTerrain())
    assert len(both.commands) == 2 and len(both.errors) == 2
    builder.foreign_tags = frozenset({20, 21})
    snap = builder.take(bot, 4, OpenTerrain())
    assert [c.unit_tags for c in snap.commands] == [(10,)]
    assert [e.unit_tag for e in snap.errors] == [10]


def marker(bot: FakeBot, tag: int, life_max: float, life: float) -> None:
    proto = raw_pb2.Unit(
        tag=tag,
        unit_type=UnitTypeId.INVISIBLETARGETDUMMY.value,
        alliance=raw_pb2.Ally,
        health_max=life_max,
        health=life,
    )
    bot.all_units.append(Unit(proto, bot))  # type: ignore[arg-type]


def test_the_bank_markers_are_no_unit_of_its_own() -> None:
    """S10m: read off, then left out of its units, the copilot's allies and their towns."""
    bot = FakeBot()
    add(bot, 1, raw_pb2.Self)
    add(bot, 2, raw_pb2.Ally)
    marker(bot, 3, BANK_LIFE + 1, 56)
    marker(bot, 4, BANK_LIFE + 2, 13)
    marker(bot, 5, BANK_LIFE + 3, 31)  # the gate: 3 loops open (S10p)
    mine, bank, tags = split_bank(bot.all_units)
    assert [u.tag for u in mine] == [2] and bank == {"minerals": 55, "gas": 12, "gate": 30}
    assert tags == {"minerals": 3, "gas": 4, "gate": 5}
    assert [u.tag for u in teams.ally_units(bot)] == [2]
    assert split_bank(bot.all_units[:2]) == ([bot.all_units[1]], {}, {})


def test_its_spending_orders_wait_for_the_gate() -> None:
    """S10p: the map lets the copilot spend the teammate's money only a few loops after a
    signal (Steven's orders may not use it); the orders go only while it is open."""
    bot = FakeBot()
    mate = Teammate(config(), BurnySink(bot, ally=True))  # type: ignore[arg-type]
    tag = 7
    mate.tags = frozenset({tag})
    add(bot, tag, raw_pb2.Ally)
    maker = bot.all_units[-1]
    e = economy()
    assert mate.can_spend  # no gate on the map (older maps): spend as before
    mate._loop, mate.gate, mate.gate_tag = 100, 0, 99
    assert not mate.can_spend
    assert not mate._train(maker, "PROBE", AbilityId.NEXUSTRAIN_PROBE, 50, 0, 1, e)
    assert mate.want_open and mate.stats["orders"] == 0 and not mate.charges
    assert mate.gate_signal() == 99 and mate.stats["gate_signals"] == 1
    assert mate.gate_signal() is None  # one signal, then wait for it
    mate._loop = 106
    assert mate.gate_signal() == 99  # not seen open: again
    mate.gate = 1
    assert not mate.can_spend  # too little left: its order would arrive closed
    mate.gate = GATE_LOOPS
    assert mate._train(maker, "PROBE", AbilityId.NEXUSTRAIN_PROBE, 50, 0, 1, e)
    assert mate.stats["orders"] == 1
    # refused because the gate closed first: open it again, no refused_wait_s
    mate.want_open = False
    mate._refused(ObservedError(tag, AbilityId.NEXUSTRAIN_PROBE.value, "CantSpend"))
    assert mate.want_open and not mate._waiting("PROBE", 100 / 22.4)


def test_it_waits_after_a_refusal_and_counts_what_it_borrows() -> None:
    bot = FakeBot()
    events: list[tuple[str, dict[str, Any]]] = []
    mate = Teammate(
        config(),
        BurnySink(bot, ally=True),  # type: ignore[arg-type]
        emit=lambda kind, **f: events.append((kind, f)),
    )
    # refused: not ordered again for refused_wait_s (a pylon refused 5 times in a second)
    ability = AbilityId.NEXUSTRAIN_PROBE.value
    mate._loop = 224  # 10 s
    mate.charges[(7, ability)] = Charge("PROBE", 50, 0, 224, 60, 0)
    mate._refused(ObservedError(7, ability, "NotEnoughMinerals"))
    assert mate._waiting("PROBE", 13.9) and not mate._waiting("PROBE", 14.1)
    assert not mate._waiting("PYLON", 10.0)
    # its own money covers 30 of a 50 order: 20 come from Steven's bank (S10k)
    mate.own = (30, 0)
    mate._pay("PROBE", 50, 0)
    assert mate.stats["borrowed_minerals"] == 20 and mate.own == (-20, 0)
    mate._pay("ZEALOT", 100, 0)
    assert mate.stats["borrowed_minerals"] == 120
    assert [f["minerals"] for k, f in events if k == "teammate_borrowed"] == [20, 100]
    # what it may take of Steven's: over borrow_above, with the markers only
    bot.minerals, bot.vespene = 650, 100  # type: ignore[attr-defined]
    assert mate.lent(bot) == (0, 0)
    mate.bank.see_bank(10, 0)
    assert mate.lent(bot) == (250, 0)
    bot.minerals, bot.vespene = 400, 900  # type: ignore[attr-defined]
    assert mate.lent(bot) == (0, 0)  # the map lets it only over 400 minerals, gas too
    bot.minerals = 450  # type: ignore[attr-defined]
    assert mate.lent(bot) == (50, 500)
    mate.cfg = mate.cfg.model_copy(update={"borrow_above": 100})
    assert mate.lent(bot) == (50, 500)  # under 400 counts as 400
    mate.cfg = mate.cfg.model_copy(update={"borrow_above": 0})
    assert mate.lent(bot) == (0, 0)


def test_it_signals_the_gate_in_its_answer() -> None:
    """answer sets the gate marker's life to GATE_OPEN when spending orders wait (S10p)."""
    import asyncio

    sent: list[tuple[list[int], int, float]] = []

    class Client:
        async def debug_set_unit_value(self, tags: list[int], kind: int, value: float) -> None:
            sent.append((tags, kind, value))

    bot = FakeBot()
    bot.client = Client()  # type: ignore[attr-defined]
    bot.time = 60.0  # type: ignore[attr-defined]
    mate = Teammate(config(), BurnySink(bot, ally=True))  # type: ignore[arg-type]
    mate._loop, mate.gate, mate.gate_tag = 100, 0, 99
    asyncio.run(mate.answer(bot))
    assert sent == []  # nothing waits
    mate.want_open = True
    asyncio.run(mate.answer(bot))
    assert sent == [([99], 2, float(GATE_OPEN))]  # life: the gate's signal


def test_a_base_whose_spot_keeps_failing_is_left_out() -> None:
    """Its nexus spot failed CantBuildTooCloseToResources all game and the money saved for it
    held every building after it (autotest 2026-12-14): after BASE_FAILS it is left out."""
    from types import SimpleNamespace

    from copilot.teammate.teammate import BASE_FAILS

    bot = SimpleNamespace(
        expansion_locations_list=[Point2((20.0, 20.0)), Point2((30.0, 20.0))],
        all_units=[],
        start_location=Point2((90.0, 90.0)),
        enemy_start_locations=[Point2((90.0, 10.0))],
    )
    mate = Teammate(config(), BurnySink(FakeBot(), ally=True))  # type: ignore[arg-type]
    mate.main = (10.0, 20.0)
    assert mate._expansions(bot, []) == [Point2((20.0, 20.0)), Point2((30.0, 20.0))]
    mate.base_fails[(20.0, 20.0)] = BASE_FAILS - 1
    assert mate._expansions(bot, [])[0] == Point2((20.0, 20.0))
    mate.base_fails[(20.0, 20.0)] += 1
    assert mate._expansions(bot, []) == [Point2((30.0, 20.0))]


def test_a_building_given_up_does_its_opening_step_again() -> None:
    """S10r: its first pylon's order failed with no refusal seen; given up after
    build_timeout_s, the opening (past that step) waited at 15/15 supply all game."""
    from copilot.teammate.teammate import Pending

    mate = Teammate(config(), BurnySink(FakeBot(), ally=True))  # type: ignore[arg-type]
    mate.opening = 1
    mate.pending.append(Pending("PYLON", (28.0, 55.0), 7, 25.9, 100, 0, 0))
    mate.pending.append(Pending("GATEWAY", (30.0, 55.0), 8, 40.0, 150, 0, None))
    mate._give_up_late(25.9 + mate.cfg.build_timeout_s)  # not yet
    assert mate.opening == 1 and len(mate.pending) == 2
    mate._give_up_late(26.0 + mate.cfg.build_timeout_s)
    assert mate.opening == 0  # the pylon again
    assert [p.item for p in mate.pending] == ["GATEWAY"]
    assert mate.stats["build_given_up"] == 1


def test_at_its_supply_cap_with_no_pylon_coming_it_is_blocked() -> None:
    assert P.supply_blocked(economy(supply_used=15, supply_cap=15, pylons_coming=0))
    assert not P.supply_blocked(economy(supply_used=15, supply_cap=15, pylons_coming=1))
    assert not P.supply_blocked(economy(supply_used=14, supply_cap=15, pylons_coming=0))
    assert not P.supply_blocked(economy(supply_used=200, supply_cap=200, pylons_coming=0))
