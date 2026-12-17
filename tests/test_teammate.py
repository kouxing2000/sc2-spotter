"""The 2v2 teammate (copilot/teammate/, T1): its books, its decisions, its map, its lineup and
its commands, without SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import MELEE_SCRIPT, config, economy, namespace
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
    ARMY_SCRIPT,
    BANK_INIT,
    BANK_LIFE,
    DESELECT_INIT,
    GAS_OFF,
    GATE_LOOPS,
    GATE_SIGNAL,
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
    assert bank_marker(1500.0) is None and bank_marker(BANK_LIFE + 5) is None
    assert bank_marker(BANK_LIFE + 3) == "gate"  # S10p
    assert bank_marker(BANK_LIFE + 4) == "signal"  # S10w


def test_it_may_spend_stevens_money_over_borrow_above() -> None:
    """Steven 2026-12-14: "超过 400 就允许他花"; only with the markers (an estimate too high
    would take his money unseen)."""
    assert allowance(650, 400, exact=True) == 250
    assert allowance(300, 400, exact=True) == 0
    assert allowance(650, 0, exact=True) == 0  # 0: never
    assert allowance(650, 400, exact=False) == 0
    assert TeammateConfig().borrow_above == 400


# ---------------------------------------------------------------- what it builds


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
    # alliance block (which gives it, S10j), opened for GATE_LOOPS loops by a STOP to the
    # signal unit (S10w; a debug request before, which printed a CHEAT line in the chat)
    no_spend = lines.index("    " + NO_SPEND)
    second = max(i for i, line in enumerate(lines) if "SetAllianceOneWay(2, 1," in line)
    assert no_spend > second and lines[no_spend + 1] == "    return true;"
    opens = lines.index("bool gt_CopilotGate_Func (bool testConds, bool runActions) {")
    assert lines[opens + 1 : opens + 3] == [
        f"    gv_copilotOpen = {GATE_LOOPS};",
        "    PlayerSetAlliance(2, c_allianceIdSpend, 1, true);",
    ]
    assert (
        "    TriggerAddEventUnitOrder(g, UnitRefFromUnit(gv_copilotSignal), "
        'AbilityCommand("stop", 0));'
    ) in lines
    assert '    UnitCreate(1, "Scantipede", c_unitCreateIgnorePlacement, 2, ' in script
    assert (
        "    UnitSetPropertyFixed(gv_copilotSignal, c_unitPropLifeMax, IntToFixed(100000 + 4));"
        in lines
    )
    # selectable (raw orders need it, S10h), the rest off; still and not drawn
    signal = [line for line in lines if "gv_copilotSignal" in line]
    assert not any("c_unitStateSelectable" in line for line in signal)
    assert "    UnitSetState(gv_copilotSignal, c_unitStateCursorable, false);" in signal
    assert "    UnitSetState(gv_copilotSignal, c_unitStateMoveSuppressed, true);" in signal
    assert any("SetOpacity 0.000000" in line for line in signal)
    assert GATE_SIGNAL in lines
    # the campaign AI leaves its army alone, not its workers (S10x, S10e)
    assert ARMY_SCRIPT in lines
    assert '    trigger a = TriggerCreate("gt_CopilotArmy_Func");' in lines
    assert "    TriggerAddEventTimePeriodic(a, 0.5, c_timeGame);" in lines
    assert "            AISetUnitScriptControlled(u, true);" in lines
    assert 'kind != "SCV" && kind != "Probe" && kind != "Drone"' in script
    assert lines.index(
        "bool gt_CopilotArmy_Func (bool testConds, bool runActions) {"
    ) < lines.index("void gt_CopilotBank_Init () {")
    # the bank trigger only counts the open loops down (no debug signal to look for)
    assert "    if (gv_copilotOpen > 0) {" in lines and "fixed gate;" not in script
    assert "            PlayerSetAlliance(2, c_allianceIdSpend, 1, false);" in lines
    assert "    gv_copilotGate = gf_CopilotBankMarker(3);" in lines
    assert script.count("PlayerSetAlliance(") == 4
    assert GATE_LOOPS >= 4  # 2 or 3 loops to the copilot's next look, then GATE_MIN_LOOPS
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
    assert made == tmp_path / "Teams" / "Pinned" / "Four_2v2_teammate.SC2Map"
    assert team_map_name("Four", "2v2") == "Four_2v2"
    kind, _, mate, current = teams.read_team_map_full(made)
    assert kind == "2v2" and mate and current
    assert teams.map_problem("2v2", made.stem, made, teammate=True) is None
    # one made before the silent gate (its gate printed CHEAT lines, S10w) or before the AI
    # left its army alone (S10x): made again
    for marker in (GATE_SIGNAL, ARMY_SCRIPT):
        files = mpq.read_all(made)
        old = files["MapScript.galaxy"].decode("utf-8").replace(marker, "")
        files["MapScript.galaxy"] = old.encode("utf-8")
        stale = tmp_path / "Teams" / "Pinned" / "Old_2v2_teammate.SC2Map"
        mpq.write(stale, files)
        problem = str(teams.map_problem("2v2", stale.stem, stale, teammate=True))
        assert "copilot maps make-team Old 2v2 --teammate" in problem
    # a Computer ally on it would not play (its AI is off there)
    assert "turns player 2's AI off" in str(teams.map_problem("2v2", made.stem, made))
    plain = make_team_map(source, "2v2", tmp_path)
    assert "needs a teammate map" in str(teams.map_problem("2v2", plain.stem, plain, teammate=True))
    with pytest.raises(ValueError, match="one of 2v2, 2v3, 2v4, 3v3"):
        make_team_map(source, "1v3", tmp_path, teammate=True)
    assert teams.teammate_map("Flat64_2v2") == "Flat64_2v2_teammate"
    assert teams.teammate_map("Flat64_2v2_teammate") == "Flat64_2v2_teammate"


# ---------------------------------------------------------------- its lineup


def test_the_teammate_in_the_config() -> None:
    cfg = config(
        {"game": {"mode": "2v2", "allies": [{"race": "protoss", "controller": "teammate"}]}}
    )
    assert cfg.game.has_teammate and cfg.teammate.mode == "coach"  # 陪练: Steven's default
    assert not config({"game": {"mode": "2v2"}}).game.has_teammate
    with pytest.raises(ValidationError, match="protoss or terran"):
        config({"game": {"mode": "2v2", "allies": [{"race": "zerg", "controller": "teammate"}]}})
    with pytest.raises(ValidationError, match="Computers only"):
        config({"game": {"opponent": {"race": "zerg", "controller": "teammate"}}})


def test_the_command_line_teammate() -> None:
    game = cli._load_unchecked(namespace(teammate=True, vs="zerg", difficulty="Easy")).game
    assert game.mode == "2v2" and game.has_teammate
    assert game.allies[0].race == "protoss" and game.map == "Flat64_2v2_teammate"
    assert [o.difficulty for o in game.opponents] == ["Easy", "Easy"]
    chosen = cli._load_unchecked(namespace(teammate=True, map="Yellowjacket_2v2")).game
    assert chosen.map == "Yellowjacket_2v2_teammate"
    computer = cli._load_unchecked(namespace(mode="2v2", ally="terran")).game
    assert not computer.has_teammate and computer.map == "Flat64_2v2"
    with pytest.raises(teams.TeamError, match="only in 2v2, 2v3, 2v4"):
        cli._lineup_changes(namespace(teammate=True, mode="1v1"), config())


# ---------------------------------------------------------------- its commands


def add(bot: FakeBot, tag: int, alliance: int, owner: int | None = None) -> None:
    """A zealot; an ally's is player 2's (the teammate's) unless `owner` says."""
    owner = owner if owner is not None else 2 if alliance == raw_pb2.Ally else 0
    proto = raw_pb2.Unit(tag=tag, unit_type=UnitTypeId.ZEALOT.value, alliance=alliance, owner=owner)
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
        owner=2,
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
    marker(bot, 6, BANK_LIFE + 4, 9)  # the signal unit (S10w)
    mine, bank, tags = split_bank(bot.all_units)
    assert [u.tag for u in mine] == [2]
    assert bank == {"minerals": 55, "gas": 12, "gate": 30, "signal": 8}
    assert tags == {"minerals": 3, "gas": 4, "gate": 5, "signal": 6}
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
    mate._loop, mate.gate, mate.signal_tag = 100, 0, 99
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


def test_it_signals_the_gate_with_a_stop() -> None:
    """Spending orders wait: a STOP to the signal unit through its ledger (S10w), not the debug
    request that printed "CHEAT us: SetUnitValueByTag Life ..." in Steven's chat."""
    import asyncio

    sent: list[Any] = []

    class Client:
        async def debug_set_unit_value(self, *args: Any) -> None:
            sent.append(args)

    bot = FakeBot()
    bot.client = Client()  # type: ignore[attr-defined]
    bot.time = 60.0  # type: ignore[attr-defined]
    mate = Teammate(config(), BurnySink(bot, ally=True))  # type: ignore[arg-type]
    marker(bot, 6, BANK_LIFE + 4, 1)
    mate._loop, mate.gate, mate.signal_tag, mate.tags = 100, 0, 6, frozenset({6})
    mate._signal_gate()
    assert bot.done == []  # nothing waits
    mate.want_open = True
    mate._signal_gate()
    assert [(c.unit.tag, c.ability) for c in bot.done] == [(6, AbilityId.STOP_STOP)]
    assert mate.stats["gate_signals"] == 1 and mate.ledger.stats.issued == 1
    mate._signal_gate()
    assert len(bot.done) == 1  # not again until GATE_RESIGNAL_LOOPS
    asyncio.run(mate.answer(bot))
    assert sent == []  # no debug request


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


def test_a_tank_on_its_way_gets_its_move_once() -> None:
    """S10x: the game drops a move a unit already has, with no echo, and the orders of the
    teammate's units are not in the observation. In Steven's 2v3 game (2026-12-16) its
    tanks' moves were sent again every TANK_REORDER_S while they drove to their spots, and
    each went missing. A tank gets the same move again only once it stops coming nearer."""
    from s2clientprotocol import common_pb2

    from copilot.teammate.army import Plan
    from copilot.teammate.teammate import TANK_REORDER_S, tank_spots

    bot = FakeBot()
    sink = BurnySink(bot, ally=True)  # type: ignore[arg-type]
    mate = Teammate(config(), sink)
    plan = Plan("", None, "gather", "", False)
    mate.tags = frozenset({5})  # its units (the ledger's lease domain)
    front = (40.0, 10.0)
    spot = tank_spots(front, front, 1)[0]  # no town hall: around the front

    def tank(x: float) -> Any:
        proto = raw_pb2.Unit(
            tag=5,
            unit_type=UnitTypeId.SIEGETANK.value,
            alliance=raw_pb2.Ally,
            pos=common_pb2.Point(x=x, y=10.0),
        )
        bot.all_units[:] = [Unit(proto, bot)]  # type: ignore[arg-type]
        sink.begin_frame()
        return bot.all_units[0]

    def step(t: float, x: float) -> int:
        before = len(bot.done)
        mate._loop = round(t * 22.4)
        mate._tanks(t, [], [tank(x)], plan, front)
        return len(bot.done) - before

    assert step(0.0, 12.0) == 1  # its move
    assert bot.done[0].ability == AbilityId.MOVE_MOVE
    assert (bot.done[0].target.x, bot.done[0].target.y) == pytest.approx(spot)
    assert step(TANK_REORDER_S, 30.0) == 0  # on its way: not again
    assert step(2 * TANK_REORDER_S - 0.1, 30.5) == 0  # not nearer by a cell, not for long
    assert step(2 * TANK_REORDER_S + 0.1, 30.5) == 1  # stuck TANK_REORDER_S: again
    assert step(2 * TANK_REORDER_S + 1.0, 30.5) == 0


# ---------------------------------------------------------------- its workers (deviation 350)


def terran_data() -> Any:
    """burnysc2 game data for a command center, a refinery, an SCV and a mineral field."""
    from s2clientprotocol import data_pb2
    from sc2.game_data import UnitTypeData

    data = SimpleNamespace(units={}, abilities={})
    for unit_id, name, attributes in (
        (UnitTypeId.COMMANDCENTER.value, "CommandCenter", [data_pb2.Structure]),
        (UnitTypeId.REFINERY.value, "Refinery", [data_pb2.Structure]),
        (UnitTypeId.SCV.value, "SCV", [data_pb2.Mechanical]),
        (UnitTypeId.MINERALFIELD.value, "MineralField", [data_pb2.Structure]),
        (UnitTypeId.SIEGETANK.value, "SiegeTank", [data_pb2.Armored]),
        (UnitTypeId.SIEGETANKSIEGED.value, "SiegeTankSieged", [data_pb2.Armored]),
        (UnitTypeId.MARINE.value, "Marine", [data_pb2.Biological]),
        (UnitTypeId.ZERGLING.value, "Zergling", [data_pb2.Biological]),
        (UnitTypeId.HATCHERY.value, "Hatchery", [data_pb2.Structure]),
    ):
        proto = data_pb2.UnitTypeData(unit_id=unit_id, name=name, attributes=attributes)
        data.units[unit_id] = UnitTypeData(data, proto)  # type: ignore[arg-type]
    return data


class Base:
    """A Terran teammate (2v4) with its units in a fake bot: town halls, SCVs, fields."""

    def __init__(self) -> None:
        self.bot = FakeBot()
        self.bot.game_data = terran_data()  # type: ignore[assignment]
        self.bot.mineral_field = []  # type: ignore[attr-defined]
        self.sink = BurnySink(self.bot, ally=True)  # type: ignore[arg-type]
        allies = [{"race": "terran", "controller": "teammate"}]
        cfg = config({"game": {"mode": "2v2", "allies": allies}})
        self.mate = Teammate(cfg, self.sink)
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.mate._sink_emit = lambda kind, **f: self.events.append((kind, f))
        self.next_tag = 100

    def add(self, kind: UnitTypeId, x: float, y: float, **fields: Any) -> Unit:
        from s2clientprotocol import common_pb2

        self.next_tag += 1
        field = kind == UnitTypeId.MINERALFIELD
        alliance = fields.pop("alliance", raw_pb2.Neutral if field else raw_pb2.Ally)
        owner = fields.pop("owner", 2 if alliance == raw_pb2.Ally else 1)  # 2: the teammate
        proto = raw_pb2.Unit(
            tag=self.next_tag,
            unit_type=kind.value,
            alliance=alliance,
            owner=owner,
            pos=common_pb2.Point(x=x, y=y),
            build_progress=1.0,
            mineral_contents=900 if field else 0,
            **fields,
        )
        unit = Unit(proto, self.bot)  # type: ignore[arg-type]
        self.bot.all_units.append(unit)  # a field too: an order's target (the sink looks there)
        if field:
            self.bot.mineral_field.append(unit)  # type: ignore[attr-defined]
        if alliance == raw_pb2.Ally and owner == 2:
            self.mate.tags = self.mate.tags | {unit.tag}
        return unit

    def gone(self, field: Unit) -> None:
        """A field mined out."""
        self.bot.mineral_field.remove(field)  # type: ignore[attr-defined]
        self.bot.all_units.remove(field)

    def mine(self) -> list[Any]:
        return [u for u in self.bot.all_units if u.alliance == raw_pb2.Ally and u.owner_id == 2]

    def sent(self) -> list[tuple[int, AbilityId, int | None]]:
        """(unit, ability, target tag) of what went to the game."""
        return [(c.unit.tag, c.ability, getattr(c.target, "tag", None)) for c in self.bot.done]

    def step(self, t: float) -> None:
        self.sink.begin_frame()
        self.mate._loop = round(t * 22.4)
        self.mate._step += 1


def test_a_dry_base_sends_its_workers_on_to_the_next_one() -> None:
    """Steven's 2v4 of 2026-12-16: the teammate's main ran dry at 18:20 and its SCVs stood idle
    there (the field it chose was at the nearest town hall, which had none); then player 2's
    campaign AI walked them across the map. The field is now at the nearest town hall that has
    one: the natural, not the dry main."""
    b = Base()
    main = b.add(UnitTypeId.COMMANDCENTER, 202.5, 52.5)
    b.add(UnitTypeId.COMMANDCENTER, 201.5, 74.5)
    near = b.add(UnitTypeId.MINERALFIELD, 201.0, 80.5)
    b.add(UnitTypeId.MINERALFIELD, 195.0, 81.5)
    scv = b.add(UnitTypeId.SCV, 207.7, 53.9)
    assert b.mate._field_near(b.bot, scv) == near.tag
    assert not b.mate._has_fields(b.bot, main)
    for field in list(b.bot.mineral_field):  # type: ignore[attr-defined]
        b.gone(field)
    assert b.mate._field_near(b.bot, scv) is None  # every base dry: nowhere to go


def test_a_computer_allys_units_are_not_its_own() -> None:
    """3v3 (deviation 357): player 3 is a Computer ally, an ally to us as player 2 is. Its units
    are not the teammate's to command, its town halls not the teammate's to mine at; the
    copilot still counts them among the allies (enemy starts, creep)."""
    bot = FakeBot()
    add(bot, 1, raw_pb2.Self)
    add(bot, 2, raw_pb2.Ally)  # the teammate's
    add(bot, 3, raw_pb2.Ally, owner=3)  # the Computer ally's
    marker(bot, 4, BANK_LIFE + 1, 56)
    mine, bank, _ = split_bank(bot.all_units)
    assert [u.tag for u in mine] == [2] and bank == {"minerals": 55}
    assert [u.tag for u in teams.ally_units(bot)] == [2, 3]
    b = Base()
    b.add(UnitTypeId.COMMANDCENTER, 100.0, 100.0, owner=3)  # the Computer ally's main
    b.add(UnitTypeId.MINERALFIELD, 100.0, 106.0)
    b.add(UnitTypeId.COMMANDCENTER, 140.0, 100.0)  # the teammate's, farther off
    far = b.add(UnitTypeId.MINERALFIELD, 140.0, 106.0)
    scv = b.add(UnitTypeId.SCV, 101.0, 100.0)
    assert b.mate._field_near(b.bot, scv) == far.tag
    assert {u.owner_id for u in b.mine()} == {2} and len(b.mine()) == 2
    assert not b.mate.owns(b.bot.all_units[0].tag)  # its town hall: no lease, no command


def test_an_idle_worker_by_its_refinery_is_idle() -> None:
    """Its SCVs by the dry main stood still next to its refinery (S10aa's replay of Steven's
    game): a worker still IDLE_PROBE_S by a town hall or a gas building is idle, and goes to the
    nearest base with minerals."""
    from copilot.teammate.teammate import IDLE_PROBE_S

    b = Base()
    b.add(UnitTypeId.COMMANDCENTER, 202.5, 52.5)
    b.add(UnitTypeId.REFINERY, 209.5, 55.5)
    b.add(UnitTypeId.COMMANDCENTER, 201.5, 74.5)
    field = b.add(UnitTypeId.MINERALFIELD, 201.0, 80.5)
    scv = b.add(UnitTypeId.SCV, 207.7, 53.9)  # 2.4 from the refinery, 5.4 from the hall

    def look(t: float) -> None:
        b.step(t)
        mine = b.mine()
        halls = [u for u in mine if u.type_id == UnitTypeId.COMMANDCENTER]
        scvs = [u for u in mine if u.type_id == UnitTypeId.SCV]
        b.mate._workers(b.bot, t, mine, scvs, halls, economy())

    look(0.0)
    assert b.sent() == []
    look(IDLE_PROBE_S + 0.5)
    assert b.sent() == [(scv.tag, AbilityId.SMART, field.tag)]
    assert b.mate.stats["idle_probes"] == 1


def test_workers_move_to_a_base_with_minerals_not_a_dry_one() -> None:
    """Balancing the bases: the base with fewest workers that still has minerals gets them (a
    dry one has fewest, and before nothing moved: no field there)."""
    b = Base()
    full = b.add(UnitTypeId.COMMANDCENTER, 160.0, 40.0)
    b.add(UnitTypeId.MINERALFIELD, 160.0, 33.0)
    b.add(UnitTypeId.COMMANDCENTER, 202.5, 52.5)  # dry, no workers
    b.add(UnitTypeId.COMMANDCENTER, 180.5, 92.5)
    third = b.add(UnitTypeId.MINERALFIELD, 180.0, 86.5)
    for i in range(22):
        b.add(UnitTypeId.SCV, full.position.x - 3 + i % 6, 36.0 + i // 6)
    for i in range(5):
        b.add(UnitTypeId.SCV, 178.0 + i, 89.0)
    b.step(0.0)
    mine = b.mine()
    halls = [u for u in mine if u.type_id == UnitTypeId.COMMANDCENTER]
    scvs = [u for u in mine if u.type_id == UnitTypeId.SCV]
    b.mate._workers(b.bot, 0.0, mine, scvs, halls, economy())
    moved = b.sent()
    assert len(moved) == 4 and {target for _, _, target in moved} == {third.tag}
    assert b.mate.stats["transferred"] == 4


def test_a_worker_far_from_its_bases_is_sent_back() -> None:
    """Spike S10aa: player 2's campaign AI takes an SCV idle the moment it appears and sends it
    to mine at its start across the map. A worker more than FAR_WORKER from every town hall of
    its own goes to the base nearest it with minerals, once per FAR_RESEND_S (its orders are not
    seen); one walking between two bases is left alone."""
    from copilot.teammate.teammate import FAR_RESEND_S, FAR_WORKER

    b = Base()
    b.add(UnitTypeId.COMMANDCENTER, 202.5, 52.5)  # dry
    b.add(UnitTypeId.COMMANDCENTER, 180.5, 92.5)
    field = b.add(UnitTypeId.MINERALFIELD, 180.0, 86.5)
    far = b.add(UnitTypeId.SCV, 64.0, 210.0)
    walking = b.add(UnitTypeId.SCV, 191.5, 72.5)  # between the two: 22 from each
    assert FAR_WORKER >= 30.0
    b.step(100.0)
    b.mate._far_workers(b.bot, 100.0, b.mine(), [far, walking])
    assert b.sent() == [(far.tag, AbilityId.SMART, field.tag)]
    assert b.mate.stats["far_workers"] == 1
    assert b.events[-1][0] == "teammate_far_worker" and b.events[-1][1]["at"] == [64.0, 210.0]
    b.step(100.0 + FAR_RESEND_S - 1.0)
    b.mate._far_workers(b.bot, 100.0 + FAR_RESEND_S - 1.0, b.mine(), [far, walking])
    assert len(b.sent()) == 1  # on its way: not again
    b.step(100.0 + FAR_RESEND_S)
    b.mate._far_workers(b.bot, 100.0 + FAR_RESEND_S, b.mine(), [far, walking])
    assert len(b.sent()) == 2


def test_a_rally_on_a_field_mined_out_is_set_again() -> None:
    """A town hall's worker rally names a field; once that field is mined out the new SCVs went
    idle where it was. The rally moves to another field of the base, then (the base dry) to the
    nearest base with minerals."""
    b = Base()
    main = b.add(UnitTypeId.COMMANDCENTER, 202.5, 52.5)
    first = b.add(UnitTypeId.MINERALFIELD, 202.0, 46.5)
    second = b.add(UnitTypeId.MINERALFIELD, 209.0, 52.5)
    b.add(UnitTypeId.COMMANDCENTER, 201.5, 74.5)
    natural = b.add(UnitTypeId.MINERALFIELD, 201.0, 80.5)
    rally = AbilityId.RALLY_WORKERS
    b.step(1.0)
    b.mate._rally(b.bot, [main])
    assert b.sent() == [(main.tag, rally, first.tag)]
    b.step(2.0)
    b.mate._rally(b.bot, [main])
    assert len(b.sent()) == 1  # its field is there: nothing new
    b.gone(first)
    b.step(3.0)
    b.mate._rally(b.bot, [main])
    assert b.sent()[-1] == (main.tag, rally, second.tag)
    b.gone(second)
    b.step(4.0)
    b.mate._rally(b.bot, [main])
    assert b.sent()[-1] == (main.tag, rally, natural.tag)


# ---------------------------------------------------------------- its attacks (deviation 351)


class Front(Base):
    """A Terran teammate at (30, 30) with tanks and marines, Steven's army at an enemy base."""

    def __init__(self, tanks: int = 6) -> None:
        super().__init__()
        bot: Any = self.bot
        bot.game_info = SimpleNamespace(map_center=Point2((64.0, 64.0)))
        bot.enemy_start_locations = [Point2((110.0, 110.0))]
        supply = {UnitTypeId.SIEGETANK: 3, UnitTypeId.SIEGETANKSIEGED: 3}
        bot.calculate_supply_cost = lambda kind: supply.get(kind, 1)
        bot.calculate_unit_value = lambda kind: SimpleNamespace(minerals=100, vespene=0)
        self.hall = self.add(UnitTypeId.COMMANDCENTER, 30.0, 30.0)
        self.tanks = [self.add(UnitTypeId.SIEGETANK, 36.0 + i, 40.0) for i in range(tanks)]
        # 12 marines and 2 tanks out: 18 supply, attack_min_supply 16 (a join attacks)
        self.marines = [self.add(UnitTypeId.MARINE, 40.0, 36.0 + i * 0.5) for i in range(12)]
        self.steven: list[Unit] = []
        self.enemy: list[Unit] = []

    def steven_at_their_base(self) -> None:
        """His 10 marines at an enemy hatchery with 2 zerglings: out and winning (a join)."""
        self.steven = [
            self.add(UnitTypeId.MARINE, 100.0 + i * 0.5, 100.0, alliance=raw_pb2.Self)
            for i in range(10)
        ]
        self.enemy = [
            self.add(UnitTypeId.HATCHERY, 104.0, 100.0, alliance=raw_pb2.Enemy),
            self.add(UnitTypeId.ZERGLING, 103.0, 101.0, alliance=raw_pb2.Enemy),
            self.add(UnitTypeId.ZERGLING, 103.0, 99.0, alliance=raw_pb2.Enemy),
        ]

    def look(self, t: float) -> list[tuple[int, AbilityId, Any]]:
        """One army look: (unit, ability, target point) of what went out."""
        bot: Any = self.bot
        mine = self.mine()
        theirs = [u for u in bot.all_units if u.alliance == raw_pb2.Enemy]
        bot.enemy_units = [u for u in theirs if not u.is_structure]
        bot.enemy_structures = [u for u in theirs if u.is_structure]
        ours = [u for u in bot.all_units if u.alliance == raw_pb2.Self]
        bot.units = [u for u in ours if not u.is_structure]
        bot.townhalls = [u for u in ours if u.type_id == UnitTypeId.COMMANDCENTER]
        before = len(bot.done)
        self.step(t)
        self.mate._army(bot, t, mine)
        return [
            (c.unit.tag, c.ability, (c.target.x, c.target.y) if hasattr(c.target, "x") else None)
            for c in bot.done[before:]
        ]


def test_with_a_join_its_tanks_go_out_but_the_home_ones() -> None:
    """Steven's 2v4 of 2026-12-16 (runs/20261216-194747): 47 tanks trained, every one sieged at
    home; only marines joined his attacks. Now while it joins, all tanks but terran.home_tanks
    (the oldest) go out with the army, attack-moving to the target; when the join ends they come
    back to their spots at the front. The home tanks are the ones nearest the front, and stay
    the same ones (the game reuses tags: new tanks may have lower ones)."""
    f = Front(tanks=6)
    assert f.mate.cfg.terran.home_tanks == 4
    f.look(0.0)  # at home: every tank to its spot at the front, no attack
    assert not f.mate.out
    f.steven_at_their_base()
    sent = f.look(2.0)
    assert f.mate.joined and f.mate.out and f.mate.plan is not None
    target = f.mate.plan.target
    assert f.mate.plan.phase == "attack" and target is not None
    field = {u.tag for u in f.tanks[4:]}
    assert f.mate.home_tank_tags == {u.tag for u in f.tanks[:4]}
    attacks = {
        tag for tag, ability, at in sent if ability == AbilityId.ATTACK_ATTACK and at == target
    }
    assert field <= attacks and not attacks & f.mate.home_tank_tags
    assert {u.tag for u in f.marines} <= attacks
    assert f.mate.stats["tanks_out"] == 1 and f.mate.stats["tank_moves_out"] == 2
    for u in f.steven:  # his army went home: the join ends, the tanks come back
        f.bot.all_units.remove(u)
    sent = f.look(4.0)
    assert not f.mate.joined and not f.mate.out and f.mate.stats["tanks_home"] == 1
    assert not any(tag in field and ability == AbilityId.ATTACK_ATTACK for tag, ability, _ in sent)
    assert any(tag in field and ability == AbilityId.MOVE_MOVE for tag, ability, _ in sent)
    home = f.mate.home_tank_tags
    f.next_tag = 0  # a new tank with a lower tag than all: not a home tank
    f.add(UnitTypeId.SIEGETANK, 80.0, 80.0)
    f.look(6.0)
    assert f.mate.home_tank_tags == home
    f.bot.all_units.remove(f.tanks[0])  # a home tank lost: the nearest of the rest instead
    f.look(8.0)
    assert f.mate.home_tank_tags == (home - {f.tanks[0].tag}) | {f.tanks[4].tag}


def test_tanks_out_siege_where_enemies_are_in_range() -> None:
    """Out with the army a tank sieges where an enemy on the ground (a unit or a building) is
    within SIEGE_RANGE; sieged, it leaves siege mode once none is within terran.unsiege_at;
    otherwise it attack-moves with the army, sent again only once it stops coming nearer."""
    from copilot.teammate.teammate import TANK_REORDER_S

    f = Front(tanks=0)
    target = (100.0, 100.0)
    rolling = f.add(UnitTypeId.SIEGETANK, 50.0, 50.0)
    in_range = f.add(UnitTypeId.SIEGETANK, 88.0, 100.0)
    sieged_busy = f.add(UnitTypeId.SIEGETANKSIEGED, 90.0, 96.0)
    sieged_clear = f.add(UnitTypeId.SIEGETANKSIEGED, 60.0, 60.0)
    ground = [(100.0, 100.0)]  # 12 from in_range, 10.8 from sieged_busy
    f.step(10.0)
    f.mate._field_tanks(10.0, [rolling, in_range, sieged_busy, sieged_clear], target, ground)
    got = {c.unit.tag: c.ability for c in f.bot.done}
    assert got == {
        rolling.tag: AbilityId.ATTACK_ATTACK,
        in_range.tag: AbilityId.SIEGEMODE_SIEGEMODE,
        sieged_clear.tag: AbilityId.UNSIEGE_UNSIEGE,
    }
    assert f.mate.stats["tank_sieges_out"] == 1 and f.mate.stats["tank_unsieges_out"] == 1
    f.step(10.0 + TANK_REORDER_S)  # rolling on, coming nearer: its attack-move not again
    f.bot.all_units.remove(rolling)
    rolling = f.add(UnitTypeId.SIEGETANK, 56.0, 56.0)
    f.mate._field_tanks(10.0 + TANK_REORDER_S, [rolling], target, ground)
    assert len(f.bot.done) == 4  # a new tag: a new tank, its first order
    f.step(11.0 + 2 * TANK_REORDER_S)
    f.mate._field_tanks(11.0 + 2 * TANK_REORDER_S, [rolling], target, ground)
    assert len(f.bot.done) == 5  # stuck there TANK_REORDER_S: again


def test_near_max_it_pushes_with_everything_but_the_home_tanks() -> None:
    """From army.push_supply of supply used it attacks on its own (no join), tanks out but the
    home ones; once its army out is below army.push_until it comes home to rebuild."""
    f = Front(tanks=6)
    a = f.mate.cfg.army
    assert (a.push_supply, a.push_until) == (190.0, 60.0)
    f.mate.economy = economy(supply_used=150)
    f.look(0.0)
    assert not f.mate.pushing and not f.mate.out
    for i in range(20):  # 32 marines and 2 tanks out: 38 supply, below push_until
        f.marines.append(f.add(UnitTypeId.MARINE, 42.0, 36.0 + i * 0.5))
    f.mate.economy = economy(supply_used=191)
    f.look(2.0)
    assert not f.mate.pushing  # near max but its army out is below push_until
    for i in range(30):
        f.marines.append(f.add(UnitTypeId.MARINE, 44.0, 36.0 + i * 0.5))
    sent = f.look(4.0)
    assert f.mate.pushing and f.mate.out and not f.mate.joined
    assert f.mate.plan is not None and "push near max" in f.mate.plan.reason
    out = {tag for tag, ability, _ in sent if ability == AbilityId.ATTACK_ATTACK}
    assert {u.tag for u in f.tanks[4:]} <= out and not out & f.mate.home_tank_tags
    assert f.mate.stats["pushes"] == 1
    assert f.mate.status_text().startswith("MATE: attack (push) |")
    assert f.events[-1][0] == "teammate_tanks_out"
    assert any(kind == "teammate_push" and e["pushing"] for kind, e in f.events)
    for u in f.marines[:40]:  # most of its army lost: below push_until, home
        f.bot.all_units.remove(u)
    f.look(6.0)
    assert not f.mate.pushing and not f.mate.out and f.mate.stats["push_ends"] == 1
    assert f.mate.status_text().startswith("MATE: gather")
