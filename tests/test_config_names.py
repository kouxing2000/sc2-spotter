"""Names in the config are checked as they load (rule 3), now by type (code audit, 2026-11-26:
UnitName, AbilityName, UpgradeName, EffectName, ItemName, RaceName, AsciiText in
copilot/config.py instead of a field validator each). Every field that was checked still
refuses a bad name, and names it."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import write_yaml
from pydantic import ValidationError

from copilot.config import load_config

DEPLOY = "macro:\n  auto_deploy:\n    units:\n      SIEGETANK: {{ {} }}\n"
TANK = "deployed: SIEGETANKSIEGED, deploy: SIEGEMODE_SIEGEMODE, undeploy: UNSIEGE_UNSIEGE"

BAD = [
    ("game:\n  race: orc\n", "unknown race 'orc'"),
    ("game:\n  opponent: { race: orc }\n", "unknown race 'orc'"),
    ("behaviors:\n  kite: { label: AI-カイト }\n", "must be ASCII"),
    # the race behaviors' classes redeclare label (copilot/races/): still checked
    ("races:\n  terran: { auto_mule: { label: 矿骡 } }\n", "must be ASCII"),
    ("races:\n  protoss: { auto_chrono: { label: 星空 } }\n", "must be ASCII"),
    ("races:\n  zerg: { auto_inject: { label: 注卵 } }\n", "must be ASCII"),
    ("behaviors:\n  blink_back: { units: [STALKR] }\n", "STALKR"),
    ("behaviors:\n  blink_back: { upgrade: BLINK }\n", "not an UpgradeId name"),
    (DEPLOY.format("deployed: SIEGETANKSIEGE, deploy: SIEGEMODE_SIEGEMODE, undeploy: X"), "SIEGE"),
    (DEPLOY.format(TANK.replace("SIEGEMODE_SIEGEMODE", "SIEGEMODE")), "not an AbilityId"),
    (DEPLOY.format(TANK.replace("UNSIEGE_UNSIEGE", "UNSIEGE")), "not an AbilityId"),
    (DEPLOY.format(TANK + ", also: [NOPE]"), "not an AbilityId"),
    ("macro:\n  auto_deploy:\n    units:\n      TANKK: { " + TANK + " }\n", "TANKK"),
    ("behaviors:\n  auto_join: { skip_types: [TANKK] }\n", "TANKK"),
    ("behaviors:\n  auto_join: { support_types: [MEDIVACC] }\n", "MEDIVACC"),
    ("behaviors:\n  auto_join: { uncounted_types: [INTERCEPTORR] }\n", "INTERCEPTORR"),
    ("behaviors:\n  unseen_fire: { skip_types: [TANKK] }\n", "TANKK"),
    ("behaviors:\n  march: { support_types: [MEDIVACC] }\n", "MEDIVACC"),
    ("behaviors:\n  march: { deployed_types: [TANKK] }\n", "TANKK"),
    ("behaviors:\n  support_safety: { support_types: [MEDIVACC] }\n", "MEDIVACC"),
    ("behaviors:\n  support_safety: { hidden_types: [BANSHEEE] }\n", "BANSHEEE"),
    ("threats:\n  effects: { STORMM: 1.5 }\n", "not an EffectId name"),
    ("threats:\n  banelings: [BANE]\n", "BANE"),
    # the warp-gate cooldowns moved to the Protoss settings (Protoss session, refactor batch 2)
    ("races:\n  protoss: { warpgate_cooldowns: { ZEALOTT: 20.0 } }\n", "ZEALOTT"),
    ("coach:\n  scout: { rush_weights: { BARRAX: 1 } }\n", "BARRAX"),
    ("coach:\n  scout: { lookers: { terran: [ { unit: ORBITAL } ] } }\n", "ORBITAL"),
    ("coach:\n  army: { MARINEE: 1 }\n", "MARINEE"),
    ("autotest:\n  spawn: { MARINEE: 1 }\n", "MARINEE"),
    ("races:\n  terran: { suggest: { BARRAX: [MARINE] } }\n", "BARRAX"),
    ("races:\n  terran: { suggest: { BARRACKS: [MARINEE] } }\n", "MARINEE"),
    ("races:\n  zerg: { casters: { QUEENN: 25 } }\n", "QUEENN"),
    ("races:\n  terran: { hotkeys: { DEPOT: B S } }\n", "not a UnitTypeId or UpgradeId name"),
    ("races:\n  terran: { hotkeys: { SUPPLYDEPOT: B补 } }\n", "must be ASCII"),
    ("races:\n  terran: { labels: { DEPOT: Depot } }\n", "DEPOT"),
    ("races:\n  terran: { labels: { SUPPLYDEPOT: 补给站 } }\n", "must be ASCII"),
]


@pytest.mark.parametrize(("text", "says"), BAD, ids=[t.split("\n")[1].strip()[:40] for t, _ in BAD])
def test_a_bad_name_is_refused_and_named(text: str, says: str, tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as caught:
        load_config(write_yaml(tmp_path, text))
    assert says in str(caught.value)


def test_good_names_pass_as_before(tmp_path: Path) -> None:
    cfg = load_config(write_yaml(tmp_path, "game:\n  race: Zerg\n  opponent: { race: PROTOSS }\n"))
    assert (cfg.game.race, cfg.game.opponent.race) == ("zerg", "protoss")  # lower case, as before
    assert cfg.races["terran"].hotkeys["SUPPLYDEPOT"] == "B S"
    assert cfg.macro.auto_deploy.units["SIEGETANK"].deploy == "SIEGEMODE_SIEGEMODE"
