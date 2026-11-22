"""The whole pipeline (copilot/pipeline.py) against a fake game: the three invariants end to end."""

from __future__ import annotations

from fakes import SMART, Game, config, enemy, order, unit

from copilot.config import seconds_to_loops
from copilot.lease.models import ATTACK_ATTACK, Command, EndReason, TagState

HUMAN_COOLDOWN = seconds_to_loops(config().lease.human_cooldown_s)


def fight(n: int = 10, prior: Command | None = None) -> Game:
    """n marines in a column at x=50, a baneling charging from +x, facing them."""
    game = Game()
    orders = [order(prior.ability_id, prior.target_point)] if prior else []
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.4), orders=orders) for i in range(1, n + 1)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    return game


def releases(game: Game, reason: str | None = None) -> list[dict[str, object]]:
    out = [e for e in game.telemetry.of("lease") if e["event"] == "release"]
    return [e for e in out if reason is None or e["reason"] == reason]


def test_split_takes_at_most_max_fraction_and_moves_them() -> None:
    game = fight()
    _, sent = game.tick()
    leased = game.copilot.manager.leases
    assert len(leased) == 4  # 10 marines x 0.4
    assert {tag for tag, _ in sent} == set(leased)
    assert all(cmd.ability_id == Command.move_to((0, 0)).ability_id for _, cmd in sent)


def test_invariant2_no_command_in_the_frame_the_human_takes_over() -> None:
    game = fight()
    game.tick()
    victim = next(iter(game.copilot.manager.leases))
    x = 52.5
    game.move_enemy(900, (x, 50.0))
    game.human_command(SMART, [victim], (30.0, 30.0))
    override_loop = game.loop
    _, sent = game.tick()
    assert victim not in {tag for tag, _ in sent}
    assert victim not in game.copilot.manager.leases
    (release,) = releases(game, "human_override")
    assert release["tag"] == victim and release["signal"] == "A"
    # The baneling keeps coming, other marines are leased again, but not this one.
    others: set[int] = set()
    while game.loop < override_loop + HUMAN_COOLDOWN:
        x -= 0.05
        game.move_enemy(900, (x, 50.0))
        _, sent = game.tick()
        assert victim not in {tag for tag, _ in sent}
        others |= {tag for tag, _ in sent}
    assert others  # the bot kept working on the rest
    manager = game.copilot.manager
    assert manager.state(victim, override_loop + HUMAN_COOLDOWN - 1) is TagState.HUMAN_COOLDOWN
    assert manager.state(victim, override_loop + HUMAN_COOLDOWN) is TagState.FREE


def test_invariant2_free_unit_commanded_by_the_human_is_not_taken_the_same_frame() -> None:
    game = Game()
    game.add(unit(1, pos=(50.0, 50.0)), *[unit(i, pos=(20.0, 20.0 + i)) for i in range(2, 6)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    game.human_command(SMART, [1], (60.0, 50.0))
    _, sent = game.tick()
    assert sent == [] and not game.copilot.manager.leases
    # The baneling keeps closing in; min_human_quiet_ms (400 ms = 9 loops) holds the bot off.
    for x in (52.8, 52.6, 52.4, 52.2):
        game.move_enemy(900, (x, 50.0))
        _, sent = game.tick()
        assert sent == []
    game.move_enemy(900, (52.0, 50.0))
    _, sent = game.tick()  # loop 110: 10 loops after the human's command
    assert [tag for tag, _ in sent] == [1]


def test_bot_echoes_never_read_as_human_overrides() -> None:
    game = fight()
    for i in range(30):
        game.move_enemy(900, (53.0 - 0.1 * i, 50.0))
        game.tick()
    assert releases(game, "human_override") == []
    assert game.copilot.ledger.stats.echoes == game.copilot.ledger.stats.issued - len(
        game._echoes  # the last step's commands have not echoed yet
    )


def test_invariant1_restore_is_the_last_command() -> None:
    attack = Command(ATTACK_ATTACK, target_point=(80.0, 50.0))
    game = fight(prior=attack)
    game.tick()
    leased = set(game.copilot.manager.leases)
    game.enemies.clear()  # the baneling is gone: done
    _, sent = game.tick()
    assert {tag: cmd for tag, cmd in sent} == {tag: attack for tag in leased}
    assert {e["reason"] for e in releases(game)} == {"done"}
    for _ in range(5):
        _, sent = game.tick()
        assert sent == []
    assert game.copilot.ledger.stats.refused == 0


def test_timeout_then_cooldown() -> None:
    game = fight()
    game.tick()
    start = game.loop - game.step_loops
    leased = set(game.copilot.manager.leases)
    x = 53.0
    while game.copilot.manager.leases.keys() & leased:
        x -= 0.05  # keeps approaching, so the behavior is never done
        game.move_enemy(900, (x, 50.0))
        game.tick()
    timeouts = releases(game, "timeout")
    assert {e["tag"] for e in timeouts} == leased
    assert all(int(e["duration_loops"]) <= 27 for e in timeouts)
    assert game.loop - start <= 27 + 2 * game.step_loops
    # The freed slots went to other marines in the same step; the timed-out ones cool down.
    now = set(game.copilot.manager.leases)
    assert now and not (now & leased)
    for _ in range(5):
        x -= 0.05
        game.move_enemy(900, (x, 50.0))
        game.tick()
        assert not (set(game.copilot.manager.leases) & leased)


def test_master_switch_off_ends_everything_and_takes_nothing() -> None:
    game = fight()
    game.tick()
    assert game.copilot.manager.leases
    game.copilot.queue_switch(None, False)
    _, sent = game.tick()
    assert not game.copilot.manager.leases
    assert {e["reason"] for e in releases(game)} == {EndReason.DISABLED.value}
    assert sent == []  # prior was idle: nothing to restore
    for _ in range(5):
        _, sent = game.tick()
        assert sent == [] and not game.copilot.manager.leases
    assert game.telemetry.of("switch")[0]["behavior"] == "master"


def test_behavior_switch_off_then_on() -> None:
    game = fight()
    game.copilot.queue_switch("baneling_split", False)
    _, sent = game.tick()
    assert sent == [] and not game.copilot.manager.leases
    game.copilot.queue_switch("baneling_split", True)
    game.move_enemy(900, (52.8, 50.0))
    _, sent = game.tick()
    assert len(game.copilot.manager.leases) == 4


def test_dead_unit_lease_ends_without_a_command() -> None:
    game = fight()
    game.tick()
    victim = next(iter(game.copilot.manager.leases))
    game.kill(victim)
    _, sent = game.tick()
    assert victim not in {tag for tag, _ in sent}
    assert [e["tag"] for e in releases(game, "unit_died")] == [victim]


def test_summary_counts() -> None:
    game = fight()
    game.tick()
    victim = next(iter(game.copilot.manager.leases))
    game.human_command(SMART, [victim], (30.0, 30.0))
    game.tick()
    game.enemies.clear()
    game.tick()
    summary = game.copilot.summary()
    split = summary["behaviors"]["baneling_split"]
    assert split["acquires"] == 4
    assert split["releases"] == {"human_override": 1, "done": 3}
    assert split["human_override_rate"] == 0.25
    assert summary["override_signals"] == {"A": 1}
    assert summary["ledger"]["refused"] == 0


def test_stalled_leased_unit_gets_its_command_again_not_a_take_back() -> None:
    """A leased marine that stops short (bumped) is not the human's: the bot re-sends its move."""
    from dataclasses import replace

    game = fight()
    game.tick()
    tag = min(game.copilot.manager.leases)
    for _ in range(3):  # past the grace steps; the move target stays the same
        game.tick()
    game.own[tag] = replace(game.own[tag], orders=())  # stopped short, no human command
    _, sent = game.tick()
    assert tag in game.copilot.manager.leases
    assert tag in {t for t, _ in sent}
    assert releases(game, "human_override") == []
