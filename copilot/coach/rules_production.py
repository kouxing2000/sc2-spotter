"""The coach's production and money rules: idle production (and every one busy), idle workers,
energy, banked minerals, another gas, a base running dry (section 8; deviation 187).

Each function is the body of a Coach method of the same rule (Coach keeps a one-line forward, so
a race coach can override it).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from copilot.coach import spend, upgrades
from copilot.macro.bases import base_fields, minerals_left
from copilot.snapshot import Snapshot, UnitView, distance
from copilot.teams import free_bases_in

if TYPE_CHECKING:
    from copilot.coach.rules import Coach


Line = tuple[str, str | None]  # words, hotkeys


def watched(coach: Coach, type_name: str) -> bool:
    """A production building idle_production watches: one of the race's `suggest`; with army
    shares (the build's `army:`, `!army`, coach.army) and `mix_only`, only a kind that trains a
    unit of the mix (burnysc2's TRAIN_INFO: an archon counts by its templar, which the builds
    list with it). The others are tech: a bio build's factory, there for the starport.
    2026-12-06 (runs/20261206-210858, 3rax; deviation 205): that factory sat idle from 7:30 to
    the end, "工厂空闲: 造恶火" eight times, and the line kept bank_minerals and production_more
    ("补到五个兵营") quiet while 800-2700 minerals were banked."""
    if type_name not in coach.settings.suggest:
        return False
    if not coach.cfg.idle_production.mix_only or not coach.army:
        return True
    table = coach.trains.get(type_name, {})
    return any(unit in table for unit in coach.army)


def idle_production(coach: Coach, snap: Snapshot) -> Line | None:
    c = coach.cfg.idle_production
    coach._more = None
    if snap.supply_left < 1:
        return None  # blocked: supply_blocked says it
    choices = []
    for u in snap.own.values():
        if not coach.watched(u.type_name) or not coach._is_idle(u):
            continue
        if coach._idle_for(u, snap.time) < c.idle_s:
            continue
        unit = coach.suggest(u, snap)
        if unit is not None:
            choices.append((coach._idle_for(u, snap.time), -u.tag, u.type_name, unit))
    if not choices:
        return coach._production_more(snap)
    _, _, building, unit = max(choices)
    coach._suggested = (unit, building)
    text = coach.messages.reminder("idle_production").format(
        name=coach.messages.unit_name(building), unit=coach.messages.unit_name(unit)
    )
    return text, coach.hotkeys.get(unit)


def suggest(coach: Coach, building: UnitView, snap: Snapshot) -> str | None:
    """The unit this idle building should make now, or None.

    With army shares (the build's `army:`, `!army`), of the mix's units this building makes
    (tech lab, required building): the one furthest below its share, the money aside, so the
    line stays the same while the money comes and goes; not one already at or past its share
    that is not the mix's main unit here (the biggest share), so no void ray while the carrier
    build waits for its fleet beacon. Said once it is affordable; until then a cheaper unit of
    the mix only when it needs none of what the first is short of (a marine while a marauder
    waits for gas), else nothing. Deviation 344: runs/20261216-105245 (teamcarrier) said
    "星门空闲: 造虚空辉光舰" 10 times, "造航母" 7 and "造先知" once in turns, as the minerals went
    above or below a carrier's (the units it could afford picked from). Without army shares:
    the first of the race's `suggest` it can make and afford, as before."""
    table = coach.trains.get(building.type_name, {})
    memo = coach.snap_memo(snap)  # the same for each idle building (deviation 281)
    have = memo.get("finished_types")
    if have is None:
        have = memo["finished_types"] = {
            u.type_name for u in snap.own.values() if u.build_progress >= 1.0
        }

    def possible(unit: str) -> bool:  # the money aside
        t = table.get(unit)
        return (
            t is not None
            and (not t.techlab or building.addon == "TECHLAB")
            and (t.requires is None or t.requires in have)
        )

    mix = [u for u in coach.army if u in table]
    if not mix:
        fallback = coach.settings.suggest.get(building.type_name, [])
        return next((u for u in fallback if possible(u) and coach._affordable(u, snap)), None)
    counts = {u: coach.army_count(u, snap) for u in coach.army}
    total, weight = sum(counts.values()), sum(coach.army.values())

    def below(unit: str) -> float:  # how far below its share
        return coach.army[unit] / weight * (total + 1) - counts[unit]

    def short(unit: str) -> tuple[float, int]:
        cost = coach.facts.costs.get(unit, (0, 0))
        return below(unit), -(cost[0] + cost[1])

    main = max(coach.army[u] for u in mix)
    ranked = sorted(
        (u for u in mix if possible(u) and (below(u) > 0 or coach.army[u] == main)),
        key=short,
        reverse=True,
    )
    if not ranked:
        return None
    first = ranked[0]
    if coach._affordable(first, snap):
        return first
    cost = coach.facts.costs.get(first, (0, 0))
    lacking = [i for i, have_now in enumerate((snap.minerals, snap.vespene)) if have_now < cost[i]]
    for unit in ranked[1:]:
        other = coach.facts.costs.get(unit)
        if (
            other is not None
            and coach._affordable(unit, snap)
            and all(other[i] == 0 for i in lacking)
        ):
            return unit
    return None


def army_count(coach: Coach, unit: str, snap: Snapshot) -> int:
    """Own units of this type (sieged tanks, burrowed mines count) plus those in production:
    an order with its train ability (burnysc2's table) or its creation ability (the game
    data: a morph, e.g. the baneling cocoon carrying 4124, deviation 167). Once a snapshot
    (Coach.snap_memo: suggest asks it for each idle building; deviation 281)."""
    memo = coach.snap_memo(snap)
    key = ("army_count", unit)
    if key in memo:
        return int(memo[key])
    names = {unit, *coach.aliases.get(unit, [])}
    abilities = {coach._train_ability.get(unit), coach.facts.creation.get(unit)} - {None}
    count = 0
    for u in snap.own.values():
        if u.type_name in names:
            count += 1
        if abilities:
            count += sum(1 for o in u.orders if o.ability_id in abilities)
    memo[key] = count
    return count


def production(coach: Coach, snap: Snapshot) -> list[UnitView]:
    """Our finished production buildings idle_production watches (`watched`: not a tech one),
    but larva (Zerg's is its own: larva_short)."""
    kinds = {k for k in coach.settings.suggest if k != "LARVA" and coach.watched(k)}
    return [
        u
        for u in snap.own.values()
        if u.type_name in kinds and u.build_progress >= 1.0 and not u.is_flying
    ]


def busy(coach: Coach, u: UnitView, now: float) -> bool:
    """Making something (ProtossCoach: a warp gate on its cooldown)."""
    return bool(u.orders)


def track_busy(coach: Coach, snap: Snapshot) -> None:
    """Since when every production building is busy with min_minerals free, and the kind to add
    with how many to have (spend.production_target) while there are fewer. A building idle for
    less than idle_production.idle_s between units counts as busy (2026-11-27: a warp gate is
    ready a moment between warp-ins, so the Protoss game never had them all busy 20 s on end); a
    new one that never made anything does not."""
    c = coach.cfg.idle_production.more
    made = coach._production(snap)
    minerals = coach.money_free[0] if coach.money_free is not None else snap.minerals
    grace = coach.cfg.idle_production.idle_s
    coach._ever_busy |= {u.tag for u in made if coach._busy(u, snap.time)}

    def busy_now(u: UnitView) -> bool:
        if coach._busy(u, snap.time):
            return True  # a new one that never made anything is not "between units"
        return (
            u.tag in coach._ever_busy
            and coach._is_idle(u)
            and coach._idle_for(u, snap.time) < grace
        )

    busy = bool(made) and all(busy_now(u) for u in made)
    coach._more_kind = None
    if busy and minerals >= c.min_minerals:
        if coach._busy_since is None:
            coach._busy_since = snap.time
        counts: dict[str, int] = {}
        for u in made:
            name = coach.canonical(u.type_name)
            counts[name] = counts.get(name, 0) + 1
        kind, target = spend.production_target(coach, snap, counts)
        if counts[kind] < target:
            coach._more_kind = (kind, target, counts[kind])
    else:
        coach._busy_since = None


def production_more(coach: Coach, snap: Snapshot) -> Line | None:
    """Every production building busy for short_s with money banked, fewer than their number
    (spend.production_target): "兵营都在忙, 钱也攒着: 补到六个兵营", or one more without a number
    ("再造一个兵营"). Not supply blocked, under 200, not while one is being built or the build's
    step is one. The number said stays until there are that many (Coach._more_said)."""
    c = coach.cfg.idle_production.more
    since = coach._busy_since
    if not c.enabled or since is None or snap.time - since < c.short_s:
        return None
    if coach._more_kind is None:
        return None  # as many as the income keeps busy: bank_minerals says what else
    if snap.supply_left < 2 or snap.supply_used >= 200:
        return None
    kinds = {k for k in coach.settings.suggest if k != "LARVA"}  # a tech one too (`watched`)
    kinds |= {coach.canonical(k) for k in kinds}  # a warp gate's: a gateway
    if any(u.type_name in kinds and u.build_progress < 1.0 for u in snap.own.values()):
        return None
    status = coach.status
    step = status.current if status is not None else None
    if step is not None and step.item in kinds:
        return None  # the build's own line
    building, target, have = coach._more_kind
    said = coach._more_said
    if said is not None and said[0] == building and have < said[1]:
        # the number said last for this kind until there are that many (deviation 344: "补到六个
        # 星门" and "补到五个星门" in turns, runs/20261216-105245, as the income went up and down)
        target = said[1]
    coach._more = building
    coach._more_target = target
    coach._more_to = target if target > have + 1 else None
    m = coach.messages
    name = m.unit_name(building)
    if coach._more_to is None:
        return m.reminder("production_more").format(name=name), coach.hotkeys.get(building)
    text = m.reminder("production_more_to").format(name=name, target=m.many(target, name))
    return text, coach.hotkeys.get(building)


def track_gas(coach: Coach, snap: Snapshot) -> None:
    c = coach.cfg.gas_more
    coach._gas_window.append((snap.time, coach.gas_wait(snap)[1] is not None))
    while coach._gas_window and snap.time - coach._gas_window[0][0] > c.window_s:
        coach._gas_window.popleft()


def gas_more(coach: Coach, snap: Snapshot) -> Line | None:
    """Gas short with every gas building full: one more (GasMoreConfig)."""
    c, race, window = coach.cfg.gas_more, coach.race, coach._gas_window
    if race is None or len(window) < 2 or snap.time - window[0][0] < c.window_s - 1.0:
        return None
    if sum(1 for _, waiting in window if waiting) < c.waiting_share * len(window):
        return None
    minerals = coach.money_free[0] if coach.money_free is not None else snap.minerals
    if minerals < c.min_minerals:
        return None
    gas = [u for u in snap.own.values() if u.type_name in race.gas_buildings]
    if not gas or any(u.build_progress < 1.0 for u in gas):
        return None  # none yet: the build's; one coming: it helps soon
    if any(u.assigned_harvesters < u.ideal_harvesters for u in gas):
        return None  # workers first: auto_gas ("派农民去采气")
    status = coach.status
    step = status.current if status is not None else None
    if step is not None and step.item in race.gas_buildings:
        return None
    halls = [
        u.position
        for u in snap.own.values()
        if u.type_name in race.townhalls and u.build_progress >= 1.0
    ]
    taken = [u.position for u in gas]
    free = [
        p
        for p in snap.geysers.values()
        if any(distance(p, h) <= c.base_radius for h in halls)
        and all(distance(p, g) > 1.0 for g in taken)
    ]
    if not free:
        return None
    item = min(g for g in race.gas_buildings if not g.endswith("RICH"))
    keys = coach.hotkeys.get(item)
    coach.show(
        f"Make: {coach.label(item)}" + (f" [{keys}]" if keys else "") + " (gas short, all full)",
        snap.time,
    )
    return coach.messages.reminder("gas_more"), keys


def show_make(coach: Coach, snap: Snapshot) -> None:
    if coach._more is not None:
        keys = coach.hotkeys.get(coach._more)
        to = f", to {coach._more_to}" if coach._more_to is not None else ""
        coach.make_line = (
            f"Make: {coach.label(coach._more)}"
            + (f" [{keys}]" if keys else "")
            + f" (all busy{to})"
        )
        coach._make_until = snap.time + coach.cfg.make_line_s
        return
    if coach._suggested is None:
        return
    unit, building = coach._suggested
    keys = coach.hotkeys.get(unit)
    coach.make_line = (
        f"Make: {coach.label(unit)}"
        + (f" [{keys}]" if keys else "")
        + f" at {coach.label(building)}"
    )
    coach._make_until = snap.time + coach.cfg.make_line_s


def worker_idle(coach: Coach, snap: Snapshot) -> Line | None:
    c, race = coach.cfg.worker_idle, coach.race
    if race is None:
        return None
    bases = [
        u
        for u in snap.own.values()
        if u.type_name in race.worker_trainers and u.build_progress >= 1.0
    ]
    idle = [u for u in bases if coach._is_idle(u) and coach._idle_for(u, snap.time) >= c.idle_s]
    if not idle:
        return None
    worker = race.worker
    workers = sum(1 for u in snap.own.values() if u.type_name == worker and snap.alive(u.tag))
    if not coach.workers_short(snap, len(bases), workers):  # auto_worker's target (dev. 200)
        return None
    if worker in coach.facts.costs and not coach._affordable(worker, snap):
        return None
    return coach.messages.reminder("worker_idle"), coach.hotkeys.get(worker)


def bank_minerals(coach: Coach, snap: Snapshot) -> Line | None:
    """Minerals piling up: what to spend them on (copilot/coach/spend.py; Steven, 2026-11-27:
    "我的钱花不光, 他也不知道怎么让我去花掉它"). First, while the build is behind on a step that
    can be done now: "晶矿多了, 先造血池" with its keys (the coordinator's call, deviation 171:
    build_behind stays at Steven's "两次就够了"; a Zerg game sat 6 minutes on a skipped pool
    with only "晶矿多了, 花钱" said); a step left behind long enough is skipped (rules_skip.py),
    so this names the real next one. Then nothing while idle_production has a line; then tech,
    an upgrade building, expand; nothing while upgrade_next has a level; else "晶矿多了, 花钱".
    Each at most 1 + spend.max_repeats times (SpendConfig)."""
    coach._spend = None
    since = coach._bank_since
    if since is None or snap.time - since < coach.cfg.bank_minerals.for_s:
        return None
    if coach._busy_since is not None and coach._more_kind is not None:
        return None  # every production building busy, fewer than their number: "补到六个"
    if snap.time - coach._more_at < coach.cfg.idle_production.max_cooldown_s:
        return None  # "build more" was said (Zerg: its hatchery line): not "花钱" on top
    status = coach.status
    step = status.current if status is not None else None
    if (
        step is not None
        and status is not None
        and coach.behind_for_s(status, snap) > coach.cfg.build_behind.behind_s
        and coach.waiting_for(step, snap) is None
    ):
        run = coach.same_run(step)
        verb = coach.messages.reminder("verb_upgrade" if step.kind == "upgrade" else "verb_unit")
        text = coach.messages.reminder("bank_minerals_step").format(
            verb=verb, name=coach.words(run)
        )
        coach._shown["bank_minerals"] = coach._other_keys(step, snap)
        coach._about["bank_minerals"] = tuple(st.index for st in run)
        coach._spend = spend.Advice(f"step:{step.index}", text)  # not limited: the build's
        return text, coach.hotkeys.get(step.item)
    if coach.cfg.idle_production.enabled and coach._idle_production(snap) is not None:
        return None  # a production building idle (or all busy): idle_production says it
    found = spend.advice(coach, snap)
    if found is None:
        if coach.cfg.upgrade_next.enabled and upgrades.tip(coach, snap, sayable=False):
            return None  # an upgrade to research: upgrade_next says it
        if not spend.may_say(coach, "generic", snap.time):
            return None
        found = spend.Advice("generic", coach.messages.reminder("bank_minerals"))
    coach._spend = found
    return found.text, found.keys


def energy_ready(coach: Coach, snap: Snapshot) -> Line | None:
    casters = coach.settings.casters
    ready = sorted(
        u.type_name
        for u in snap.own.values()
        if u.type_name in casters and u.build_progress >= 1.0 and u.energy >= casters[u.type_name]
    )
    return (coach.messages.energy_line(ready[0]), None) if ready else None


def expand_soon(coach: Coach, snap: Snapshot) -> Line | None:
    """A base running low on minerals (Steven, 2026-11-24, "主矿矿快干了"): expand now,
    once per base. Side effects only on what was seen (idempotent: the loop also calls it
    while the rule waits); _fired marks the base told. Quiet while we hold every base the map
    gives us (Coach.no_base_left, deviation 313: "主矿快挖完了, 该开分矿了" with the natural
    taken on Simple64, runs/20261215-204223 at 7:49)."""
    coach._low_now = None
    race = coach.race
    if race is None:
        return None
    c = coach.cfg.expand_soon
    fields = base_fields(snap, race.townhalls)
    finished = sorted(
        (snap.own[tag] for tag in fields if snap.own[tag].build_progress >= 1.0),
        key=lambda u: u.tag,
    )
    expanding = any(
        fields[tag] and snap.own[tag].build_progress < 1.0 for tag in fields
    )  # a new townhall with its own fields is on the way
    # every base this map gives us is ours (deviation 313): nowhere to expand, no nagging
    no_base = coach.no_base_left(snap)
    for hall in finished:
        coach._base_number.setdefault(hall.tag, len(coach._base_number) + 1)
        left = minerals_left(snap, fields[hall.tag])
        if left is None:
            continue
        most = max(coach._base_most.get(hall.tag, 0), left)
        coach._base_most[hall.tag] = most
        if coach.said_log.has("low", hall.tag) or most <= 0:
            continue
        low = left <= c.low_share * most or (c.low_minerals > 0 and left <= c.low_minerals)
        if not low:
            continue
        if expanding:
            coach.said_log.said("low", hall.tag, snap.time)  # already on it: nothing to say
            continue
        if no_base:
            continue  # not marked: said if a base of ours is lost while this one is low
        if snap.allies and free_bases_in(snap) == []:
            # a team game with every base taken (yours, the allies', the enemies' seen, or
            # nearer an enemy start): nowhere to expand, so no nagging; said once one is
            # free. 1v1 (no allies): as before (2026-11-26)
            return None
        coach._low_now = (hall.tag, left)
        main = coach._base_number[hall.tag] == 1
        base = coach.messages.reminder("expand_main" if main else "expand_other")
        text = coach.messages.reminder("expand_soon").format(base=base)
        return text, coach.hotkeys.get(coach.expansion) if coach.expansion else None
    return None
