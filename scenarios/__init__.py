"""Scenario tests (docs/design.md section 10): `copilot scenario <name>` lays out a fight with
debug commands on Simple64 and runs it unattended, without realtime.

These modules are the test rig, not the copilot: they spawn units and order the opponent's units
(under `debug_control_enemy`) directly. They never order our own units; those only move through
the copilot's CommandLedger.
"""

# name -> (module, one-line description). Each module has run(cfg, compare=..., trials=...).
SCENARIOS: dict[str, tuple[str, str]] = {
    "banelings": (
        "scenarios.banelings",
        "10 marines vs 4 banelings; --compare: baneling_split on/off, 5 trials each",
    ),
}
