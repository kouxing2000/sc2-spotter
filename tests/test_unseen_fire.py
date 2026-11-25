"""unseen_fire (copilot/micro/behaviors/unseen_fire.py; Steven, 2026-11-25: "Yes, add it" to
"Pull units back when unseen high ground shoots them?"). No SC2: units by hand with game-data
numbers (marine range 5 and 45 life, roach range 4). Deviation 106."""

from __future__ import annotations

from typing import Any

from fakes import Game, config, effect, snapshot, unit

from copilot.control.chat import BEHAVIOR_WORDS, parse_chat
from copilot.lease.models import MOVE_MOVE, Lease, OrderSnapshot
from copilot.micro.behaviors.unseen_fire import NOTICE, NOTICE_HIGH, UnseenFire
from copilot.overlay.draw import SHORT_NAMES
from copilot.snapshot import Point, Snapshot, UnitView, distance

CFG = config()


def marine(tag: int, pos: Point, hp: float = 1.0, **kw: Any) -> UnitView:
    return unit(
        tag,
        "MARINE",
        pos=pos,
        radius=0.375,
        ground_range=5.0,
        health_max=45.0,
        health_percentage=hp,
        speed=3.15,
        height=10.0,
        **kw,
    )


def roach(tag: int, pos: Point, height: float = 12.0) -> UnitView:
    return unit(
        tag,
        "ROACH",
        pos=pos,
        radius=0.625,
        ground_range=4.0,
        health_max=145.0,
        speed=3.15,
        height=height,
    )


def fire() -> UnseenFire:
    return UnseenFire(CFG.behaviors.unseen_fire)


def lease_on(tag: int, start: int) -> Lease:
    return Lease(tag, "unseen_fire", 48, start, 67, OrderSnapshot(None), "keep")


def shot(
    f: UnseenFire,
    before: list[UnitView],
    after: list[UnitView],
    enemies: list[UnitView],
    unseen: list[int] = (),  # type: ignore[assignment]
    **kw: Any,
) -> tuple[list[Any], Snapshot]:
    """Two steps: the units whole at loop 100, then as `after` at 102; the requests of the
    second."""
    f.find_triggers(snapshot(before, enemies, loop=100, enemy_unseen=unseen, **kw))
    prev = {e.tag: e.position for e in enemies}
    snap = snapshot(after, enemies, loop=102, enemy_unseen=unseen, enemy_prev=prev, **kw)
    return f.find_triggers(snap), snap


UP = roach(900, (50.0, 54.0))  # 4 north of the marine, on the cliff, out of our vision


def test_the_defaults_and_its_place_among_the_behaviors() -> None:
    c = CFG.behaviors.unseen_fire
    by = CFG.behaviors.by_id()
    assert c.enabled and c.restore == "keep" and c.label == "AI-unseen" and c.label.isascii()
    assert by["kite"].priority < c.priority < by["low_hp_retreat"].priority
    assert c.priority < by["blink_back"].priority < by["baneling_split"].priority
    assert not c.army_share
    assert BEHAVIOR_WORDS["unseen"] == "unseen_fire" and SHORT_NAMES["unseen_fire"] == "unseen"
    action = parse_chat("!unseen off")
    assert action is not None and action.target == "unseen_fire" and action.on is False


def test_a_hit_from_an_enemy_out_of_vision_pulls_the_unit_out_of_its_reach() -> None:
    f = fire()
    me = marine(1, (50.0, 50.0))
    hurt = marine(1, (50.0, 50.0), hp=0.64)  # a roach's 16
    (request,) = shot(f, [me], [hurt], [UP], unseen=[900])[0]
    assert request.tag == 1 and request.priority == 48 and not request.share
    assert "ROACH" in request.reason
    _, snap = shot(fire(), [me], [hurt], [UP], unseen=[900])
    command = f.step(hurt, lease_on(1, 102), snap)
    assert command is not None and command.ability_id == MOVE_MOVE
    goal = command.target_point
    assert goal is not None and goal[1] < 50.0  # away from the cliff
    margin = CFG.behaviors.unseen_fire.clear_margin
    assert distance(goal, UP.position) - 0.375 - 0.625 >= 4.0 + margin - 0.01  # out of reach


def test_what_we_can_see_explains_the_hit() -> None:
    me, hurt = marine(1, (50.0, 50.0)), marine(1, (50.0, 50.0), hp=0.64)
    seen = roach(901, (50.0, 54.0))
    assert shot(fire(), [me], [hurt], [seen])[0] == []  # a roach in vision, in range
    fx = [effect("PSISTORMPERSISTENT", (50.5, 50.0))]
    assert shot(fire(), [me], [hurt], [UP], unseen=[900], effects=fx)[0] == []  # effect_dodge's
    f = fire()
    bane = unit(902, "BANELING", pos=(51.0, 50.0), ground_range=0.25)
    f.find_triggers(snapshot([me], [bane, UP], loop=100, enemy_unseen=[900]))
    gone = {902: (51.0, 50.0), 900: UP.position}  # it blew up
    snap = snapshot([hurt], [UP], loop=102, enemy_unseen=[900], enemy_prev=gone)
    assert f.find_triggers(snap) == []
    small = marine(1, (50.0, 50.0), hp=0.97)  # 1.35 lost: below min_damage
    assert shot(fire(), [me], [small], [UP], unseen=[900])[0] == []
    # a stalker's shot lands after the stalker died (kite scenario 2026-11-25): it was seen
    # in vision a moment ago, in range; 1.5 s later the same hit is unexplained
    g = fire()
    stalker = unit(903, "STALKER", pos=(57.0, 50.0), radius=0.625, ground_range=6.0)
    g.find_triggers(snapshot([me], [stalker], loop=100))
    for loop in (102, 104, 106):  # it died: gone from the observation (enemy_prev too)
        g.find_triggers(snapshot([me], [], loop=loop))
    assert g.find_triggers(snapshot([hurt], [], loop=108)) == []
    later = marine(1, (50.0, 50.0), hp=0.3)
    calm = marine(5, (40.0, 50.0))
    g.find_triggers(snapshot([later, calm], [], loop=150))
    assert (
        len(g.find_triggers(snapshot([marine(1, (50.0, 50.0), hp=0.1), calm], [], loop=152))) == 1
    )


def test_the_group_in_its_reach_comes_too_the_rest_stays() -> None:
    near_ok = marine(2, (51.0, 50.0))  # 3.1 from the roach, edge to edge: in reach
    far = marine(3, (50.0, 42.0))  # 8 from the hurt one
    me, hurt = marine(1, (50.0, 50.0)), marine(1, (50.0, 50.0), hp=0.64)
    requests, _ = shot(fire(), [me, near_ok, far], [hurt, near_ok, far], [UP], unseen=[900])
    assert [r.tag for r in requests] == [1, 2]


def test_no_enemy_to_see_it_comes_from_the_high_ground() -> None:
    class Cliff:
        def is_pathable(self, p: Point) -> bool:
            return True

        def height(self, p: Point) -> float:
            return 12.0 if p[1] > 53.0 else 10.0  # the plateau to the north

    f = fire()
    me, hurt = marine(1, (50.0, 50.0)), marine(1, (50.0, 50.0), hp=0.64)
    (request,), snap = shot(f, [me], [hurt], [], terrain=Cliff())
    assert "high ground" in request.reason
    command = f.step(hurt, lease_on(1, 102), snap)
    assert command is not None and command.target_point is not None
    assert command.target_point[1] < 50.0
    assert f.notice(snap) == NOTICE_HIGH


def test_nothing_known_it_goes_toward_the_army() -> None:
    f = fire()
    calm = marine(5, (40.0, 50.0))
    me, hurt = marine(1, (50.0, 50.0)), marine(1, (50.0, 50.0), hp=0.64)
    (request,), snap = shot(f, [me, calm], [hurt, calm], [])
    assert "unknown" in request.reason
    command = f.step(hurt, lease_on(1, 102), snap)
    assert command is not None and command.target_point is not None
    assert command.target_point[0] < 50.0  # west, to the army
    assert f.notice(snap) == NOTICE
    assert shot(fire(), [me], [hurt], [])[0] == []  # no army, no home: nowhere to go


def test_a_unit_you_sent_since_the_fire_began_is_yours() -> None:
    me, hurt = marine(1, (50.0, 50.0)), marine(1, (50.0, 50.0), hp=0.64)
    before = fire()
    before.note_human_command(1, None, 90)  # your a-move before the fire: still helped
    assert len(shot(before, [me], [hurt], [UP], unseen=[900])[0]) == 1
    after = fire()
    assert len(shot(after, [me], [hurt], [UP], unseen=[900])[0]) == 1
    after.note_human_command(1, None, 104)  # you send it up the ramp
    worse = marine(1, (50.0, 51.0), hp=0.3)
    prev = {900: UP.position}
    snap = snapshot([worse], [UP], loop=106, enemy_unseen=[900], enemy_prev=prev)
    assert after.find_triggers(snap) == []
    assert after.report()["yours"] == 1


def test_done_when_out_of_reach_quiet_on_the_leash_or_yours() -> None:
    f = fire()
    me, hurt = marine(1, (50.0, 50.0)), marine(1, (50.0, 50.0), hp=0.64)
    _, snap = shot(f, [me], [hurt], [UP], unseen=[900])
    lease = lease_on(1, 102)
    command = f.step(hurt, lease, snap)
    assert command is not None and command.target_point is not None
    assert not f.done(hurt, lease, snap)
    there = marine(1, command.target_point, hp=0.64)
    assert f.done(there, lease, snapshot([there], [UP], loop=104, enemy_unseen=[900]))
    far = marine(1, (50.0, 41.0), hp=0.64)  # 9 from where it stood: past the leash
    assert f.done(far, lease, snapshot([far], [UP], loop=104, enemy_unseen=[900]))
    g = fire()
    _, snap = shot(g, [me], [hurt], [UP], unseen=[900])
    g.step(hurt, lease, snap)
    g.note_human_command(1, None, 104)  # your group order during the lease
    assert g.done(hurt, lease, snapshot([hurt], [UP], loop=104, enemy_unseen=[900]))


def test_a_running_pull_is_not_asked_for_again() -> None:
    f = fire()
    me, hurt = marine(1, (50.0, 50.0)), marine(1, (50.0, 50.0), hp=0.64)
    _, snap = shot(f, [me], [hurt], [UP], unseen=[900])
    f.step(hurt, lease_on(1, 102), snap)
    again = marine(1, (50.0, 49.0), hp=0.3)
    prev = {900: UP.position}
    snap = snapshot([again], [UP], loop=104, enemy_unseen=[900], enemy_prev=prev)
    assert f.find_triggers(snap) == []


def test_one_line_per_cooldown_and_the_count_in_the_summary() -> None:
    f = fire()
    me, hurt = marine(1, (50.0, 50.0)), marine(1, (50.0, 50.0), hp=0.64)
    _, snap = shot(f, [me], [hurt], [UP], unseen=[900])
    assert f.notice(snap) == NOTICE_HIGH and f.screen is not None and f.screen.isascii()
    assert f.notice(snap) is None
    other = marine(2, (60.0, 50.0))
    f.find_triggers(snapshot([other], [], loop=200))
    hit = marine(2, (60.0, 50.0), hp=0.5)
    f.find_triggers(snapshot([hit], [], loop=202))
    assert f.notice(snap) is None  # a second fire within 20 s: no new line
    f.step(hurt, lease_on(1, 102), snap)
    assert f.report()["line"].startswith("unseen fire: 2 fires, 1 units pulled back")


def test_the_pipeline_pulls_it_back_and_the_coach_says_so() -> None:
    game = Game(config({"behaviors": {"auto_join": {"enabled": False}}}))
    game.add(marine(1, (50.0, 50.0)))
    game.add_enemy(UP)
    game.enemy_unseen = {900}
    game.tick()
    game.own[1] = marine(1, (50.0, 50.0), hp=0.64)
    _, sent = game.tick()
    assert [(tag, c.ability_id) for tag, c in sent] == [(1, MOVE_MOVE)]
    leases = [e for e in game.telemetry.of("lease") if e["event"] == "acquire"]
    assert [e["behavior"] for e in leases] == ["unseen_fire"]
    said = [text for text, _ in game.speaker.lines]
    assert said == [game.copilot.messages.reminder(NOTICE_HIGH)]
    assert "高地" in said[0]
