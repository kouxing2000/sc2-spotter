# Protoss builds

One `.yaml` per build, `race: protoss`; the format is explained at the top of `stargate.yaml` (and
`builds/terran/211.yaml`). Each researched file names its sources in its header comment.

To add a build: copy [`builds/TEMPLATE.yaml`](../TEMPLATE.yaml), then check it with
`uv run copilot builds --check KEY` (no game) and `uv run copilot builds --check KEY --game`
(one game, under 4 minutes); see
[CONTRIBUTING.md, "Adding a build"](../../CONTRIBUTING.md#adding-a-build).

Researched builds (2026-11-23, Spawning Tool top-rated 12-worker builds, patches 5.0.11–5.0.15,
cross-checked against a second source; the local game is 5.0.17, which brought 12 workers back):

| key | matchup | what |
| --- | --- | --- |
| `chargearchon` | PvZ (default vs zerg) | Joaco: stargate opener, third ~4:00, +1 charge, 6 gates, templar archives |
| `oracleblink` | PvZ | MaxPax: 3 adepts 2 oracles, third ~3:50, blink +1, 6 gates, stalker push ~6:10 |
| `blinkcolossus` | PvT (default vs terran) | MaxPax: early blink, robo and observers, third ~4:30, charge, robotics bay |
| `3gateblink` | PvT | Harstem: 3-gate blink with a warp prism, blink into the main ~5:15 |
| `sentryblink` | PvP (default vs protoss) | SpeCial: 2-gate expand, stalker + sentry, battery, blink, robo, third ~4:35 |
| `3gatestalker` | PvP | 3-gate stalker pressure, natural ~3:25, blink, third ~6:40 |
| `voidray` | PvZ | Harstem (2026-11-27, Steven: "辉光舰的"): two stargates of void rays, oracle, third ~4:05, +1 charge, storm, fleet beacon and a third stargate ~7:35 |

More styles (2026-12-04, Steven: "我发现我们的战术种类还是有点过于少啊"):

| key | matchup | what |
| --- | --- | --- |
| `carrier` | PvZ, PvP | skytoss (Spawning Tool, Ayzen): adept and stalker at home, void ray ~3:10, 2nd stargate ~3:40, fleet beacon ~4:00, two carriers ~4:45, third ~5:10 behind cannons |
| `dtprism` | PvT, PvP | 6-gate DTs (Spawning Tool, daveod06): twilight ~2:15, robo, dark shrine ~3:00, warp prism to their main ~3:15, six gates, DTs warped at the prism ~4:30, charge |

A late-game carrier style (2026-12-14, Steven: "我想玩一个航母的战术，可能一个可以 1V 好几个的",
then "航母打大部队"):

| key | matchup | what |
| --- | --- | --- |
| `masscarrier` | PvX | turtle skytoss (Spawning Tool 179316, Probe's beginner skytoss): `carrier`'s opening, then the third ~5:10 behind cannons and batteries, +1 air ~5:56, a third stargate ~7:02, +2 and the fourth nexus ~8:00, five stargates ~10:50; carriers nonstop; attack with eight carriers and +1 |
| `pvtcarrier` | PvT | (2026-12-15, Steven: "三个 build……可以加") zuka's carrier and zealot macro (Spawning Tool 121421, patch 4.11): oracle and phoenix, fleet beacon and a second stargate ~4:10, carriers from ~4:57, third ~5:26, charge and +1 air ~7:10, eight gates, archons; attack with eight carriers and +1 |
| `tempest` | PvZ | (same day) Harstem's tempest opening (Spawning Tool 150068, patch 4.11): two tempests harass ~4:44, void rays and flux vanes; ours from ~6:30: a mothership, more tempests, +2 air (no sourced build has a mothership) |

For you alone against two or three computers (2026-12-15, Steven: "航母 1 打 3 到底是一个什么样的防守策略呀？……包括是不是要堵路口什么的？"):

| key | matchup | what |
| --- | --- | --- |
| `carrierturtle` | 1v2, 1v3 | ours (no sourced build turtles against several; cannons before a stargate as in Spawning Tool 84641): a forge at ~1:25, two cannons and two batteries at the natural and a cannon in the main by ~2:30, two void rays hold, fleet beacon ~4:00, two then three stargates of carriers on two bases, the third after six carriers, out with twelve carriers and +2. A wall only where the natural has a choke (`config/map_terrain.yaml`: FearandFaithLE, RustBucketLE; Flat128 has none) |

Practice builds (兵种专练, same day: "突出某一些兵种……有些玩家也许想把某个兵种练得更好一点"): one unit early and all game, its `army` built around it, a `plan` that uses it:

| key | matchup | what |
| --- | --- | --- |
| `adept` | PvZ | 专练：使徒骚扰 / Practice: Adept harass (HuShang): two adepts shade into the drones, void ray at home, glaives ~3:50, third ~4:05, ten adepts attack ~5:05 |
| `phoenix` | PvT | 专练：凤凰 / Practice: Phoenix (Harstem): stargate ~2:30, phoenixes nonstop from ~3:15 (six by ~6:05) to lift SCVs and catch medivacs, third ~4:00, charge, 8 gates, robo and bay |

Army mixes to switch to in game (`!army NAME`), besides each build's own: `chargearchon` `cia`
(chargelot immortal archon) and `carrier`; `voidray` `carrier`; `blinkcolossus` and
`sentryblink` `disruptor` (blink stalker disruptor).

Examples (the first set, kept):

| key | matchup | what |
| --- | --- | --- |
| `stargate` | PvZ | gate expand, stargate oracle, then charge and upgrades |
| `robo` | PvT (default vs random) | 1-gate expand, robotics facility, blink, colossus |
| `blink` | PvP | 2-gate blink stalkers, then expand and robo |

For team games (2026-11-25, Steven: "when 2 v 2, and small map, should avoid create new base"):

| key | matchup | what |
| --- | --- | --- |
| `onebase` | 2v2 (default in 2v2) | our own: 3gatestalker's opener, never expands, 4 gates, batteries, blink |

The defaults are in `config/races/protoss.yaml` (`default_builds`; `2v2:` is used first in a 2v2
game, whatever the opponents' races). In game: `!build list`, `!build KEY`.

## The plan: what the army is for (any race)

Steven, 2026-11-26: "我发现我们的 Copilot 不会根据我们的战术告诉我们什么时候该去进攻，以及进攻部队大概怎么分" and "是龟缩防守还是主动骚扰？". A build may add `plan:`, a list of phases in order (`copilot/coach/plan.py`, deviation 178). The coach does the rest:
- it says a phase when it begins, with its squads ("主力打对面分矿，两个先知骚扰对面矿区");
- 30 s before the next one it counts down, when it can time it (a game time, an upgrade being researched): "再30秒进攻，等闪烁";
- `PLAN: DEFEND (Hold the natural) -> ATTACK at Blink (0:35)` stays on screen;
- each squad's target is marked on the map.

It only advises: no command is sent for it.

```yaml
plan:
  - posture: defend              # defend | harass | attack: what Steven asks, every phase
    label: Hold the natural      # ASCII, on screen (S4)
    say: 先守分矿                 # spoken when the phase begins, then each squad
    squads:
      - { name: main, units: rest, target: our_natural }
  - posture: harass
    when: { ORACLE: 1 }          # every condition must hold (the first phase needs none)
    label: Oracle on the drones
    say: 先知好了，去杀工蜂
    squads:
      - { name: oracle, units: { ORACLE: 1 }, target: enemy_mineral_line }
      - { name: main, units: rest, target: our_natural }
  - posture: attack
    when: { CHARGE: done, ARCHON: 2, time: "6:30" }
    label: Chargelot archon push
    say: 冲锋和两个白球好了，进攻
    squads:
      - { name: main, units: rest, target: enemy_third }
      - { name: home, units: { STALKER: 3 }, target: our_natural, say: 三个追猎者留在家 }
```

- `when`, all of these must hold:
  - `time: "m:ss"`;
  - `supply: N`;
  - `army_supply: N` (SC2's army supply);
  - a unit and how many are finished (`COLOSSUS: 2`);
  - an upgrade researched (`BLINKTECH: done`).
  The names are checked against burnysc2 when the file loads (rule 3).
- `squads`:
  - `name`: one ASCII word.
  - `units`: `rest` (the army not in another squad; at most one a phase), or a unit name and how many.
  - `target`: one of `our_main`, `our_ramp`, `our_natural`, `our_third`, `enemy_main`, `enemy_natural`, `enemy_third`, `enemy_mineral_line`, `map_center`, `ally_main`. They are worked out from the map and the start locations; in 2v2 the enemy is the nearest enemy start.
  - `say`: optional; without it the words are composed: units, target ("两个先知骚扰对面矿区").
- Unit and upgrade names in the composed words (a squad's "两个先知", the countdown's "等闪烁") come from `unit_names` and `upgrade_names` in `config/races/<race>.zh.yaml` / `<race>.en.yaml` (buildings every race names: `config/messages.zh.yaml` / `messages.en.yaml`), not from the steps. So a step's `say` may say more than the unit ("凤凰，之后星门一直出凤凰"; until 2026-12-04 the plan took the item's first step's `say` and said "一个凤凰，之后星门一直出凤凰骚扰对面矿区"). Only an item those files lack is called by its first step's `say`. A plan or an `army:` / `armies:` that names a unit or an upgrade new to the files: add its words there in both languages; `tests/test_plan_names.py` checks it.
  - No control group: auto_group keeps the army's groups and the player picks their numbers (`army_group`, `exclude_group`, `buildings_group`), so a plan that named one would contradict it. Steven, 2026-11-30: "我同意尽量避免说定死的编号". An old file's `group:` is refused as an unknown key.
- Timings come from the build's source (Spawning Tool, a pro's guide), named in the file's header. What the source does not say (where a squad stands, a harass it leaves out) is marked "ours" in the plan's comment.
- The coach also weighs the armies, as auto_join weighs a fight. Our army is counted against the enemy units seen in the last 45 s:
  - an attack waits while ours are short: "兵力不够，先守";
  - before an attack, when clearly ahead: "兵力占优，可以提前打";
  - in an attack, when losing or half the army is gone: "打不过了，撤回来";
  - home attacked while the army is out: "家里被打了，主力回防";
  - 2v2: "盟友家被打了，去帮盟友", "盟友在进攻，跟盟友一起打".
  Settings: `coach.plan` in `config/default.yaml`.

## Scouting: when, with what, what to look at (any race)

Optional `scout:` (Steven, 2026-11-26: "我觉得我们的Copilot也可以提醒一下去做侦查之类的"). The coach says each timing once when it is due ("侦查：派探机去看气矿数、分矿"); advice only.

```yaml
scout:
  - { who: worker, when: { supply: 16 }, look: [gas, proxy], source: "ours: a probe after the gateway" }
  - { who: hallucination, when: { SENTRY: 1 }, look: [tech, natural], source: "SpeCial (the source): the sentry's hallucinated phoenix" }
```

- `who`: `worker`, `reaper`, `overlord`, `zergling`, `hallucination`, `scan`, `changeling`, `observer`, `adept` (its shade), `oracle`, `unit` (any army unit).
- `when`: as the plan's (a time, a supply, a unit or building finished, an upgrade). A cast also waits for its caster's energy (the race's `coach.scout.lookers`): `hallucination` a sentry with 75, `scan` an orbital command with 50, `changeling` an overseer with 50. So `when: { SENTRY: 1 }` is said once the sentry can cast, not when it comes out with 50.
- `look`: some of `gas` (how many), `natural`, `proxy` (buildings near us), `tech`, `army`, `third`.
- `source`: where the timing comes from: the build's source by name, or `ours: ...` and why.
- `say` (optional): the words instead of the composed ones; `label` (optional, ASCII).

Besides the timings, for every build (none needed):
- No enemy building in sight for 2:30 (`coach.scout.stale_s`): "很久没看对面了，用观察者去看一眼", with the first thing you have to look with (a scan with 50 energy, an observer, a sentry with 75, an overseer with 50, a zergling, an overlord...; `coach.scout.lookers`). Again 2:30 later while they stay unseen.
- What a look saw, read only where it is reliable:
  - an enemy building nearer our main than theirs before 5:00: "发现对面的野兵营：可能要早攻，先守";
  - their natural seen taken by 2:30: "对面1:40就开了分矿，不像要早攻，可以按计划压制";
  - their natural seen empty after 2:30 with three barracks or gateways, or a spawning pool: "对面没开分矿，三个兵营：可能早期进攻，先守".
  A rush or a proxy holds the plan's harass and attack for 90 s, unless the army is clearly ahead.
- Otherwise only what is new since the last report, at most every 60 s (`coach.scout.report_new_only`; Steven, 2026-12-14: "前面那个发现敌方建筑的播报太烦人了"): "又开了一个分矿" when more of their town halls stand off their start locations than were said, "新发现：感染深渊" for a building type seen the first time (by its form: a lair is a hatchery, a warp gate a gateway), both in one line when both are new. Never gas, supply, static defense (crawlers, cannons, turrets, bunkers, batteries) or a count; nothing new, nothing said. On screen: `SCOUT: seen 0:12 ago | nat 1:40 | new 9:39: Infestationpit`. `report_new_only: false` gives the old whole list each time ("看到了：两个气矿，已开分矿，一个兵营").

## Chrono Boost on the key path: `chrono: true`

Steven, 2026-12-15: "对开关分清楚是提醒还是自动帮忙加速，这种关键路径上的东西都可以用来加速" (deviation 340). auto_chrono (`!chrono off|remind|auto`) boosts first what the build and its plan wait for: what the plan's next phase needs (`when: { CARRIER: 8, PROTOSSAIRWEAPONSLEVEL1: done }`) and the steps marked `chrono: true`, then the build's other unit and upgrade steps not finished yet, then its fixed order (`config/races/protoss.yaml`, `auto_chrono.targets`). Details: `docs/features.md`, Macro.

```yaml
  - { supply: 54, item: CARRIER, say: 航母, label: Carrier, chrono: true }
```

- `chrono: true` (optional, Protoss only): the build's source chrono boosts this step. Only on a unit or an upgrade that a building Chrono Boost speeds makes (a Nexus, Gateway, Warp Gate, Robotics Facility, Stargate, Forge, Cybernetics Core, Twilight Council, Robotics Bay, Fleet Beacon, Templar Archives, Dark Shrine); checked when the file loads.
- It counts until as many of the item are finished as the steps up to it ask for (the fourth carrier step: four carriers out), an upgrade until it is researched.
- Filled in from each build's source (2026-12-15, Spawning Tool): a step is marked where the source's line says "Item (Chrono Boost)" and the item is one of our steps at the same supply. Left out: probes (no step: auto_worker), "Chrono Boost" lines that name no unit or upgrade (`carrier`'s "Action" and "Pylon", `phoenix`'s 4:20 "Twilight Council, Forge"), and the builds without a source or whose source has none (`3gatestalker`, `stargate`, `robo`, `blink`, `onebase`).

## Two languages (Steven, 2026-11-27)

The coach speaks Chinese or English (game.language, `--lang en`, the window's 中文 / English).
A build gives both:

- `name` and `description`: `{ zh: ..., en: ... }`; the start window lists the one of their
  language. `description.en` is ASCII: it is the one shown on the game screen (`!build KEY`).
  A build of your own may give one string: it is used for both.
- `say` is Chinese; `say_en` the English (ASCII). A step without `say_en` says its `label`, with
  "second", "third"... where its `say` counts (第二个补给站: "second Supply Depot"); give
  `say_en` when the Chinese says more than the label (四只蟑螂: "four Roaches"). A plan phase
  without one says its `label`; a squad or scout step without one, the composed English words
  (the units named from `config/races/<race>.en.yaml`, as above).
- tests/test_languages.py checks that every build here has both.
