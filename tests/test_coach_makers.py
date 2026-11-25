"""Research and units made at a building (Steven, 2026-11-24: "关于某些战术, 比如闪烁追猎要升闪烁,
我们现在的提示里会不会包含'先造哪个建筑, 造完之后再升级闪烁技能'的内容? 同时, 会不会也有快捷键
提示?"; deviation 164): while the building is still being built the coach says to do it once
the building is done, not "next" and not "behind"; when it is done, once, "...好了, 升闪烁";
the keys on screen and in chat name the building. No SC2: snapshots by hand."""

from __future__ import annotations

from pathlib import Path

from fakes import unit
from sc2.ids.ability_id import AbilityId
from test_coach_steps import building, coach_for, run_for, write_build

from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach, Reminder
from copilot.coach.voice import full_text
from copilot.snapshot import OrderView

BEHIND_S = 15.0


def said(out: list[Reminder]) -> list[str]:
    return [r.said for r in out]


def made_at(
    race: str, maker: str, item: str, keys: str, ready: bool = False, unit: bool = False
) -> str:
    """build_after / build_ready as said (words and keys), from the message files."""
    words = load_messages(race=race)
    verb = words.reminder("verb_unit" if unit else "verb_upgrade")
    template = words.reminder("build_ready" if ready else "build_after")
    return full_text(template.format(maker=words.unit_name(maker), verb=verb, item=item), keys)


def step(race: str, say: str, keys: str, key: str = "build_next") -> str:
    """build_next / build_behind as said."""
    return full_text(load_messages(race=race).build_line(key, say), keys)


def research(tmp_path: Path, race: str, item: str, say: str, label: str) -> Coach:
    build = write_build(
        tmp_path, race, f"  - {{ time: '0:10', item: {item}, say: {say}, label: {label} }}\n"
    )
    return coach_for(race, build)


def test_blink_while_the_council_is_being_built_then_when_it_is_done(tmp_path: Path) -> None:
    coach = research(tmp_path, "protoss", "BLINKTECH", "闪烁", "Blink")
    council = building(10, "TWILIGHTCOUNCIL", progress=0.1)
    out = run_for(coach, [council], 40.0)  # due at 0:10, the council not done
    assert said(out) == [
        made_at("protoss", "TWILIGHTCOUNCIL", "闪烁", "B")
    ]  # not build_next, not build_behind
    assert [r.shown_keys for r in out] == ["Twilight Council: B"]
    assert coach.next_line is not None and "[Twilight Council: B]" in coach.next_line
    assert "AFTER Twilight Council" in coach.next_line and "BEHIND" not in coach.next_line
    done = building(10, "TWILIGHTCOUNCIL")
    out = run_for(coach, [done], 10.0, start=40.0)
    assert said(out) == [made_at("protoss", "TWILIGHTCOUNCIL", "闪烁", "B", ready=True)]  # once
    assert [r.shown_keys for r in out] == ["Twilight Council: B"]
    assert out[0].shown_keys == "Twilight Council: B"
    # not researched: behind counts from when it could be done (40 s), said once
    out = run_for(coach, [done], 30.0, start=50.0)
    assert said(out) == [step("protoss", "闪烁", "B", "build_behind")]
    assert out[0].shown_keys == "Twilight Council: B"


def test_with_the_council_done_it_is_plain_next_with_the_building_in_the_keys(
    tmp_path: Path,
) -> None:
    coach = research(tmp_path, "protoss", "BLINKTECH", "闪烁", "Blink")
    out = run_for(coach, [building(10, "TWILIGHTCOUNCIL")], 5.0)
    assert said(out) == [step("protoss", "闪烁", "B")]
    assert [r.shown_keys for r in out] == ["Twilight Council: B"]


def test_terran_stim_at_the_barracks_tech_lab(tmp_path: Path) -> None:
    coach = research(tmp_path, "terran", "STIMPACK", "兴奋剂", "Stimpack")
    lab = building(20, "BARRACKSTECHLAB", progress=0.3)
    out = run_for(coach, [building(19, "BARRACKS"), lab], 30.0)
    assert said(out) == [made_at("terran", "BARRACKSTECHLAB", "兴奋剂", "T")]
    out = run_for(
        coach, [building(19, "BARRACKS"), building(20, "BARRACKSTECHLAB")], 5.0, start=30.0
    )
    assert said(out) == [made_at("terran", "BARRACKSTECHLAB", "兴奋剂", "T", ready=True)]
    assert [r.shown_keys for r in out] == ["Barracks Tech Lab: T"]


def test_zerg_ling_speed_at_the_spawning_pool(tmp_path: Path) -> None:
    coach = research(tmp_path, "zerg", "ZERGLINGMOVEMENTSPEED", "跳虫速度", "Metabolic Boost")
    out = run_for(coach, [building(30, "SPAWNINGPOOL", progress=0.5)], 30.0)
    assert said(out) == [made_at("zerg", "SPAWNINGPOOL", "跳虫速度", "M")]
    out = run_for(coach, [building(30, "SPAWNINGPOOL")], 5.0, start=30.0)
    assert said(out) == [made_at("zerg", "SPAWNINGPOOL", "跳虫速度", "M", ready=True)]
    assert [r.shown_keys for r in out] == ["Spawning Pool: M"]


def test_a_stalker_waits_for_its_gateway_and_core(tmp_path: Path) -> None:
    """A unit made at a building: "造", the building that is being built named."""
    build = write_build(
        tmp_path, "protoss", "  - { time: '0:10', item: STALKER, say: 追猎者, label: Stalker }\n"
    )
    coach = coach_for("protoss", build)
    core = building(41, "CYBERNETICSCORE", progress=0.4)
    out = run_for(coach, [building(40, "GATEWAY"), core], 30.0)
    assert said(out) == [
        made_at("protoss", "CYBERNETICSCORE", "追猎者", "S", unit=True)
    ]  # the gateway is there, the core is not
    out = run_for(
        coach, [building(40, "GATEWAY"), building(41, "CYBERNETICSCORE")], 5.0, start=30.0
    )
    assert said(out) == [
        made_at("protoss", "CYBERNETICSCORE", "追猎者", "S", ready=True, unit=True)
    ]
    assert [r.shown_keys for r in out] == ["Gateway: S"]


def test_a_missing_maker_is_named_first_and_its_done_said_later(tmp_path: Path) -> None:
    """No council at all: "下一步" and build_prereq's "先造暮光议会"; built later: "好了" once."""
    coach = research(tmp_path, "protoss", "BLINKTECH", "闪烁", "Blink")
    core = building(41, "CYBERNETICSCORE")
    out = run_for(coach, [core], 30.0)
    assert "下一步：闪烁，B" in said(out) and "先造暮光议会，闪烁要用，V C" in said(out)
    assert not [r for r in out if r.rule == "build_behind"]  # nothing to research it at
    out = run_for(coach, [core, building(10, "TWILIGHTCOUNCIL", progress=0.2)], 20.0, start=30.0)
    assert [r for r in out if r.rule in ("build_next", "build_behind")] == []
    out = run_for(coach, [core, building(10, "TWILIGHTCOUNCIL")], 5.0, start=50.0)
    assert said(out) == [made_at("protoss", "TWILIGHTCOUNCIL", "闪烁", "B", ready=True)]


def test_a_building_a_worker_makes_keeps_its_keys(tmp_path: Path) -> None:
    build = write_build(
        tmp_path,
        "protoss",
        "  - { time: '0:10', item: TWILIGHTCOUNCIL, say: 暮光议会, label: Twilight Council }\n",
    )
    coach = coach_for("protoss", build)
    out = run_for(coach, [building(41, "CYBERNETICSCORE")], 5.0)
    assert said(out) == [step("protoss", "暮光议会", "V C")] and out[0].shown_keys is None
    assert coach.next_line is not None and "[V C]" in coach.next_line


def test_no_done_line_when_you_started_it_as_the_building_finished(tmp_path: Path) -> None:
    """The scenario's race (try-all, 2026-11-24): you research blink the moment the council
    is done. The step is done, nothing to tell: no "好了" line, and forge's next comes."""
    blink = AbilityId.RESEARCH_BLINK.value
    build = write_build(
        tmp_path,
        "protoss",
        "  - { time: '0:10', item: BLINKTECH, say: 闪烁, label: Blink }\n"
        "  - { time: '0:20', item: FORGE, say: 锻炉, label: Forge }\n",
    )
    coach = coach_for("protoss", build, facts=GameFacts(research={"BLINKTECH": blink}))
    run_for(coach, [building(10, "TWILIGHTCOUNCIL", progress=0.1)], 30.0)
    started = unit(10, "TWILIGHTCOUNCIL", is_structure=True, orders=(OrderView(blink),))
    out = run_for(coach, [started], 5.0, start=30.0)
    assert not [r for r in out if r.text.startswith("暮光议会好了")]
    assert "下一步：锻炉，B F" in said(out)


def test_a_build_line_knows_its_steps_and_is_no_longer_true_once_started(
    tmp_path: Path,
) -> None:
    """simtest 2026-11-24 (deviation 166): the voice asks Coach.still_true before a waiting
    build line starts. Started (or done) since: dropped; the "好了" line too."""
    blink = AbilityId.RESEARCH_BLINK.value
    build = write_build(
        tmp_path,
        "protoss",
        "  - { time: '0:10', item: BLINKTECH, say: 闪烁, label: Blink }\n"
        "  - { time: '0:20', item: FORGE, say: 锻炉, label: Forge }\n",
    )
    coach = coach_for("protoss", build, facts=GameFacts(research={"BLINKTECH": blink}))
    out = run_for(coach, [building(10, "TWILIGHTCOUNCIL", progress=0.1)], 30.0)
    after = [r for r in out if r.rule == "build_next"]
    assert after and after[0].steps == (0,) and coach.still_true(after[0])
    out = run_for(coach, [building(10, "TWILIGHTCOUNCIL")], 1.0, start=30.0)
    ready = [r for r in out if r.text.startswith("暮光议会好了")]
    assert ready and coach.still_true(ready[0])
    started = unit(10, "TWILIGHTCOUNCIL", is_structure=True, orders=(OrderView(blink),))
    out = run_for(coach, [started], 1.0, start=31.0)
    assert not coach.still_true(ready[0])  # you started blink: the waiting "好了" is dropped
    forge = [r for r in out if r.rule == "build_next"]
    assert forge and forge[0].steps == (1,) and coach.still_true(forge[0])
    assert coach.still_true(Reminder("bank_minerals", "晶矿多了，花钱", 10))  # not a build line


def test_a_line_for_a_run_of_one_item_records_exactly_its_steps(tmp_path: Path) -> None:
    """Round 1 (2026-11-24, deviation 169): "next: two gateways" is the build's third and fourth
    gateway. The rig matched its words and found the first gateway (done long before), so it
    called the line stale. The coach now records which steps each build line is about."""
    build = write_build(
        tmp_path,
        "protoss",
        "  - { time: '0:05', item: GATEWAY, say: 传送门, label: Gateway }\n"
        "  - { time: '0:20', item: GATEWAY, say: 第二个传送门, label: Gateway }\n"
        "  - { time: '0:20', item: GATEWAY, say: 第三个传送门, label: Gateway }\n",
    )
    coach = coach_for("protoss", build)
    run_for(coach, [], 8.0)  # the first gateway's line
    out = run_for(coach, [building(10, "GATEWAY")], 30.0, start=8.0)  # built: on to the run
    runs = [r for r in out if r.rule == "build_next" and r.steps == (1, 2)]
    assert runs, said(out)
    assert coach.line_steps[runs[0].said] == (1, 2)  # not the first gateway's step 0
    assert coach.still_true(runs[0])


def test_minerals_piling_up_while_behind_say_what_to_spend_on(tmp_path: Path) -> None:
    """Round 2 (2026-11-25, deviation 171): a Zerg game sat 6 minutes on a pool it never
    built; build_behind said it once (Steven: "两次就够了"), then only "晶矿多了, 花钱". The
    bank line now names the behind step and its keys, while it can be done."""
    from dataclasses import replace

    from test_coach_steps import snap

    build = write_build(
        tmp_path, "zerg", "  - { time: '0:10', item: SPAWNINGPOOL, say: 血池, label: Pool }\n"
    )
    coach = coach_for("zerg", build)
    hatch = building(10, "HATCHERY")
    out = []
    t = 0.0
    while t < 60.0:
        out += coach.step(replace(snap([hatch], t), minerals=800))
        t += 0.5
    bank = [r for r in out if r.rule == "bank_minerals"]
    words = load_messages(race="zerg")
    plain = words.reminder("bank_minerals")
    assert bank[0].text == plain  # not behind yet (due 0:10, behind from 0:25)
    spend = words.reminder("bank_minerals_step").format(
        verb=words.reminder("verb_unit"), name=words.unit_name("SPAWNINGPOOL")
    )
    assert bank[-1].text == spend  # behind: what to spend on
    assert bank[-1].keys == coach.hotkeys.get("SPAWNINGPOOL") and bank[-1].steps == (0,)
    calm = coach_for("zerg", build)  # not behind yet: the plain line
    out = []
    t = 0.0
    while t < 16.0:
        out += calm.step(replace(snap([hatch], t), minerals=800))
        t += 0.5
    assert [r.text for r in out if r.rule == "bank_minerals"] == [plain]
