"""The Computer's reinforcements in team games (Steven, 2026-12-18: "为什么我们的 reinforce 不能在
多人对战的时候使用？能不能把它改成也能使用？", the size "Your whole side"; deviation 368): your
side's army (yours plus your allies'), every enemy's army seen, an equal part to each enemy
still in, each its own types and spot; never an ally. No SC2 (`copilot scenario reinforce
--matchup team` plays it)."""  # noqa: RUF002 (his words, full-width)

from __future__ import annotations

import asyncio
import math
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from fakes import Game, config, marine, snapshot, unit
from fakes import marine_line as army
from fakes import reinforcer as make

from copilot.bot import CopilotBot
from copilot.coach.messages import load_messages
from copilot.config import ReinforceConfig
from copilot.reinforce import Reinforce, Spawn
from copilot.snapshot import Point, Snapshot, UnitView, distance

HOME: Point = (30.0, 30.0)  # our army (fakes.marine_line's)
START3: Point = (100.0, 100.0)  # enemy 3's main (zerg)
START4: Point = (100.0, 40.0)  # enemy 4's main (protoss)
ALLY_AT: Point = (40.0, 60.0)
MSG = load_messages(race="terran", language="zh")


def team(changes: dict[str, Any] | None = None) -> Reinforce:
    """A 2v2's: enemies 3 (zerg) and 4 (protoss) at their pins, as the bot gives them."""
    r = make(changes)
    r.set_enemies({3: (START3, "zerg"), 4: (START4, "protoss")})
    return r


class Sees:
    """Our side's sight: within 6 of the points given."""

    def __init__(self, *points: Point) -> None:
        self.points = points

    def visible(self, p: Point) -> bool:
        return any(distance(p, q) <= 6 for q in self.points)


def hall(tag: int, owner: int, at: Point, kind: str = "HATCHERY") -> UnitView:
    return unit(tag, kind, pos=at, is_structure=True, owner=owner)


def roach(tag: int, pos: Point, owner: int = 3) -> UnitView:
    return unit(tag, "ROACH", pos=pos, ground_range=4.0, health_max=145.0, owner=owner)


def allies(n: int, at: Point = ALLY_AT, first: int = 500) -> list[UnitView]:
    """An ally's n marines (50 each), owner 2."""
    return [marine(first + i, (at[0] + 0.5 * (i % 10), at[1]), owner=2) for i in range(n)]


def tsnap(
    t: float,
    own: list[UnitView] | None = None,
    friends: list[UnitView] | None = None,
    enemies: list[UnitView] | None = None,
    buildings: tuple[UnitView, ...] | None = None,
    sight: Any = None,
    killed: float = 0.0,
    lost: float = 0.0,
) -> Snapshot:
    """Both enemies' halls known by default; our army at HOME."""
    if buildings is None:
        buildings = (hall(9001, 3, START3), hall(9002, 4, START4, "NEXUS"))
    s = snapshot(
        army(50) if own is None else own,
        enemies or [],
        allies=friends or [],
        loop=round(t * 22.4),
        time=t,
    )
    return replace(
        s,
        killed_army=killed,
        lost_army=lost,
        enemy_buildings=buildings,
        enemy_halls=tuple(b.position for b in buildings),
        enemy_starts=(START3, START4),
        sight=sight if sight is not None else Sees(),
    )


# ---------------------------------------------------------------- how much


def test_your_whole_side_is_sized() -> None:
    """ours = yours (50 marines, 2500) + your ally's (20 marines, 1000); theirs = every enemy's
    army seen (3 roaches of enemy 3); the target ratio x ours - theirs, an equal part each."""
    r = team()
    seen = [roach(900 + i, (95.0, 95.0)) for i in range(3)]
    r.step(tsnap(50, friends=allies(20), enemies=seen))
    line = r.request(tsnap(55, friends=allies(20)), "chat", percent=100)
    assert line == MSG.reminder("reinforce_sent_team").format(
        value=round(sum(s.value for s in r.sent)), percent=100, count=2
    )
    three, four = r.sent
    assert (three.player, four.player) == (3, 4)
    for s in (three, four):
        assert (s.ours, s.yours, s.allies, s.theirs) == (3500, 2500, 1000, 300)
        assert s.target == 3200 and s.part == 1600 and s.split == 2 and s.request == 1
        assert abs(s.value - 1600) <= 100
    assert abs(sum(s.value for s in r.sent) - 3200) <= 200
    assert r.requests == 1 and r.drain() == [three, four]


def test_a_1v1_is_as_before() -> None:
    """One enemy (the default, or the bot's for a 1v1): one spawn, all of the target, no allies."""
    r = make()
    r.request(replace(snapshot(army(50), [], time=60.0), enemy_starts=(START3,)), "chat")
    (spawn,) = r.sent
    record = spawn.record()
    assert (record["player"], record["request"], record["split"]) == (2, 1, 1)
    assert record["part"] == record["target"] == 1750 and record["allies"] == 0
    assert record["yours"] == record["ours"] == 2500
    assert not r.team and r.notice_line(60.0) == f"AI-reinforce: {round(spawn.value)} (70%) at main"


# ---------------------------------------------------------------- who gets them


def test_an_enemy_with_nothing_left_gets_nothing() -> None:
    """Enemy 4: no building known and its start in our sight: out; its part goes to the others
    (the target is the same). A building of its seen again: in again."""
    r = team()
    only3 = (hall(9001, 3, START3),)
    r.step(tsnap(50, buildings=only3, sight=Sees(START4)))
    assert r.still_in() == [3] and r.enemies[4].out
    line = r.request(tsnap(51, buildings=only3, sight=Sees(START4)), "chat", percent=100)
    assert line.startswith("给1个电脑补了")
    (spawn,) = r.sent
    assert spawn.player == 3 and spawn.part == spawn.target == 2500 and spawn.split == 1
    r.step(tsnap(52, sight=Sees(START4)))  # its hall seen again: in again
    assert r.still_in() == [3, 4]
    assert r.request(tsnap(53), "chat").startswith("给2个电脑")
    assert {s.player for s in r.sent if s.request == 2} == {3, 4}


def test_out_when_its_last_building_falls_away_from_its_start() -> None:
    """Enemy 4's main seen gone while its natural stands: in; the natural gone later, its start
    out of sight by then: out (its start was seen empty)."""
    r = team()
    natural: Point = (80.0, 40.0)
    three = hall(9001, 3, START3)
    r.step(tsnap(50, buildings=(three, hall(9004, 4, natural, "NEXUS")), sight=Sees(START4)))
    assert r.still_in() == [3, 4] and r.enemies[4].start_clear
    r.step(tsnap(51, buildings=(three,), sight=Sees(natural)))
    assert r.still_in() == [3]
    r2 = team()  # its main remembered (fog), the natural gone: in
    r2.step(tsnap(50, buildings=(three, hall(9002, 4, START4, "NEXUS")), sight=Sees(natural)))
    r2.step(tsnap(51, buildings=(three, hall(9002, 4, START4, "NEXUS")), sight=Sees(natural)))
    assert r2.still_in() == [3, 4]


def test_an_enemy_not_seen_yet_is_in() -> None:
    """Nothing of enemy 4 known but its start never in sight (fog): still in."""
    r = team()
    r.step(tsnap(50, buildings=(hall(9001, 3, START3),), sight=Sees(HOME)))
    assert r.still_in() == [3, 4]


def test_a_1v1_enemy_is_never_out() -> None:
    r = make()
    r.set_enemies({2: (START3, "zerg")})
    r.step(replace(snapshot(army(50), [], time=50.0), sight=Sees(START3)))
    assert r.still_in() == [2]


def test_never_an_ally() -> None:
    """The bot gives the enemies only (players past our side's, from the pins), and sends
    only to them: a spawn for an ally (never planned) is dropped."""
    pins = SimpleNamespace(
        ours=2, players={1: (10.0, 10.0), 2: (12.0, 30.0), 3: START3, 4: START4, 5: (90.0, 70.0)}
    )
    races = {1: 3, 2: 1, 3: 2, 4: 4, 5: 3}  # protoss, terran ally, zerg, random, protoss
    fake: Any = SimpleNamespace(start_pins=pins, game_info=SimpleNamespace(player_races=races))
    got = CopilotBot.enemy_players(fake)
    assert got == {3: (START3, "zerg"), 4: (START4, "random"), 5: ((90.0, 70.0), "protoss")}
    one: Any = SimpleNamespace(
        start_pins=None,
        game_info=SimpleNamespace(player_races={1: 1, 2: 2}),
        cfg=config(),
        player_id=1,
        enemy_start_locations=[SimpleNamespace(x=100.0, y=100.0)],
    )
    assert CopilotBot.enemy_players(one) == {2: (START3, "zerg")}

    sent: list[Any] = []

    async def create(orders: Any) -> None:
        sent.append(orders)

    base = Spawn((("ROACH", 2),), START3, "main", 200, 200, 1, 0, 1, "chat", 1, 1, "seen", 30)
    queued = [replace(base, player=3), replace(base, player=2)]
    bot: Any = SimpleNamespace(
        copilot=SimpleNamespace(reinforce=SimpleNamespace(drain=lambda: queued)),
        _reinforce_enemies=got,
        client=SimpleNamespace(debug_create_unit=create),
    )
    asyncio.run(CopilotBot._send_reinforcements(bot))
    assert [[order[3] for order in orders] for orders in sent] == [[3]]  # not player 2


# ---------------------------------------------------------------- what and where


def test_each_enemy_its_own_types() -> None:
    """Enemy 3 showed roaches (its own, by owner): those; enemy 4 showed nothing: its race's
    mix (protoss); an enemy of unknown race: the default's."""
    r = team()
    r.step(tsnap(50, enemies=[roach(900 + i, (95.0, 95.0)) for i in range(8)]))
    assert r.mix(3) == ({"ROACH": 800.0}, "seen")
    assert r.mix(4) == (dict(ReinforceConfig().mixes["protoss"]), "race")
    r.request(tsnap(55), "chat", percent=100)
    three, four = r.sent
    assert {k for k, _ in three.units} == {"ROACH"} and three.mix == "seen"
    assert {k for k, _ in four.units} <= set(ReinforceConfig().mixes["protoss"])
    assert r.unknown_races() == []
    r.set_enemies({3: (START3, "random")})
    assert r.unknown_races() == [3]
    r.set_race(3, "terran")
    assert r.unknown_races() == [] and r.mix(3)[0] == dict(ReinforceConfig().mixes["terran"])


def test_each_enemy_behind_its_own_hall() -> None:
    """Each spawn behind its own enemy's town hall (by owner), away from your side's army."""
    r = team()
    r.request(tsnap(55, friends=allies(20)), "chat", percent=100)
    three, four = r.sent
    assert three.hall == START3 and four.hall == START4
    assert three.where == four.where == "main"
    for s, start in ((three, START3), (four, START4)):
        assert distance(s.at, start) <= 25 + 5 + 1
        assert s.nearest >= 25
    third: Point = (60.0, 100.0)  # enemy 3's other base, farther from our army than its main?
    r2 = team()
    buildings = (hall(9001, 3, START3), hall(9003, 3, third), hall(9002, 4, START4, "NEXUS"))
    near_main = army(20, at=(95.0, 80.0))
    r2.request(tsnap(55, own=[*near_main, *army(40, first=100)], buildings=buildings), "chat")
    assert r2.sent[0].hall == third and r2.sent[0].where == "base"
    assert r2.sent[1].hall == START4  # never another enemy's hall


def test_an_enemy_with_nothing_known_uses_any_enemy_hall() -> None:
    """No start given and no hall of its seen: every enemy's, as before team games."""
    r = make()
    r.set_enemies({3: (None, "zerg"), 4: (None, "zerg")})
    r.request(tsnap(55, buildings=(hall(9001, 3, START3),)), "chat")
    assert [s.hall for s in r.sent] == [START3, START3]


# ---------------------------------------------------------------- limits, lines, records


def test_limits_count_requests_not_spawns() -> None:
    r = team({"max_per_game": 2, "cooldown_s": 30})
    assert r.request(tsnap(100), "chat").startswith("给2个电脑")
    assert len(r.sent) == 2 and r.requests == 1
    assert r.request(tsnap(110), "chat") == MSG.reminder("reinforce_wait").format(seconds=20)
    r.request(tsnap(140), "chat")
    assert len(r.sent) == 4 and r.requests == 2
    assert r.request(tsnap(200), "chat") == MSG.reminder("reinforce_limit").format(count=2)


def test_the_won_fight_asks_in_a_team_game() -> None:
    """Remind asks in a team game too (1v1 only until deviation 368): your kills against your
    army; what the enemies have left against your side's."""
    r = team()
    r.step(tsnap(70))
    assert r.step(tsnap(100, killed=1600, lost=400)) == MSG.reminder("reinforce_ask")
    assert (r.fight.yours, r.fight.ours) == (2500, 2500)
    big = [roach(900 + i, (95.0, 95.0)) for i in range(9)]  # 900 > 0.3 x 2500
    r2 = team()
    r2.step(tsnap(70, enemies=big))
    assert r2.step(tsnap(100, enemies=big, killed=1600, lost=400)) is None
    r3 = team()  # an ally's 1000 more: 900 <= 0.3 x 3500
    r3.step(tsnap(70, enemies=big, friends=allies(20)))
    line = r3.step(tsnap(100, enemies=big, friends=allies(20), killed=1600, lost=400))
    assert line == MSG.reminder("reinforce_ask") and r3.fight.ours == 3500


def test_the_lines_and_the_report() -> None:
    r = team()
    r.step(tsnap(50, enemies=[roach(900 + i, (95.0, 95.0)) for i in range(8)]))
    r.request(tsnap(52), "chat", percent=100)
    value = round(sum(s.value for s in r.sent))
    assert r.notice_line(52) == f"AI-reinforce: {value} (100%) to 2 AIs" and r.notice_line(52)
    assert str(r.notice_line(52)).isascii()
    chat = r.chat_line(*r.sent)
    assert chat.startswith(f"补兵 {value}（我方的100%，分给2个电脑）：") and "蟑螂" in chat
    report = r.report()
    assert report["count"] == 1 and report["value"] == value
    assert set(report["players"]) == {"3", "4"}
    assert all(p["count"] == 1 for p in report["players"].values())
    assert [i["player"] for i in report["items"]] == [3, 4]
    line = report["line"]
    assert line.startswith("1 sent to the Computers (remind)") and "% of your side, chat; " in line
    assert "player 3 " in line and "player 4 " in line


def test_the_pipeline_logs_each_spawn_and_one_chat_line() -> None:
    g = Game(config())
    g.copilot.reinforce.allowed = True
    g.copilot.reinforce.set_enemies({3: (START3, "zerg"), 4: (START4, "protoss")})
    g.add(*army(50))
    g.extra = {
        "enemy_starts": (START3, START4),
        "allies": tuple(allies(20)),
        "enemy_buildings": (hall(9001, 3, START3), hall(9002, 4, START4, "NEXUS")),
    }
    g.tick()
    g.chat = ["!reinforce 100"]
    g.tick()
    events = g.telemetry.of("reinforce")
    assert [e["player"] for e in events] == [3, 4] and {e["request"] for e in events} == {1}
    assert all(e["ours"] == 3500 and e["allies"] == 1000 for e in events)
    chat = [line for line in g.copilot.drain_chat() if line.startswith("补兵")]
    assert len(chat) == 1 and "分给2个电脑" in chat[0]
    said = [text for text, _ in g.speaker.lines if text.startswith("给2个电脑")]
    assert len(said) == 1
    assert len(g.copilot.reinforce.drain()) == 2


def test_not_here_says_nothing_of_1v1() -> None:
    for language in ("zh", "en"):
        from copilot.coach.messages import load_messages

        line = load_messages(race="terran", language=language).reminder("reinforce_not_here")
        assert "1v1" not in line and "一对一" not in line
    shut = team()
    shut.allowed = False
    assert shut.request(tsnap(50), "chat") == MSG.reminder("reinforce_not_here")
    assert math.isclose(team().ours(tsnap(1, friends=allies(20))), 3500)
