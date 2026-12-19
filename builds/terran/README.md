# Terran builds

One `.yaml` per build, `race: terran`; the step format is explained at the top of `211.yaml`. Each
researched file names its sources in its header comment.

To add a build: copy [`builds/TEMPLATE.yaml`](../TEMPLATE.yaml), then check it with
`uv run copilot builds --check KEY` (no game) and `uv run copilot builds --check KEY --game`
(one game, under 4 minutes); see
[CONTRIBUTING.md, "Adding a build"](../../CONTRIBUTING.md#adding-a-build).

Researched builds (2026-11-23, Spawning Tool top-rated 12-worker builds, patches 5.0.11–5.0.15,
cross-checked against a second source and Liquipedia's Reaper FE opening; the local game is
5.0.17, which brought 12 workers back):

| key | vs | what |
| --- | --- | --- |
| `hellbanshee` | zerg (default) | reaper expand, reactor hellions, 3rd CC in the main, cloak banshees, bio-tank |
| `tvz211` | zerg | Clem's 3-CC 2-1-1: 2 hellions, fast stim, 16-marine 2-medivac drop |
| `tvpstd` | protoss (default) | reaper expand, bunker, raven and 2 tanks, 3 rax stim +1, 3rd CC ~5:30 |
| `minedrop` | protoss | Clem: widow mine drop ~4:00, tank and raven, stim +1, 3rd CC, bio push |
| `tvtstd` | terran (default) | 1-1-1 expand: double gas reaper, factory first, raven, tanks, 3rd CC ~4:30 |
| `tvt211` | terran | 2-1-1: fast stim, 2 medivacs ~4:00, tanks, 3rd CC ~5:00 |

Examples (the first set, kept):

| key | vs | what |
| --- | --- | --- |
| `211` | any (default vs random) | 2-1-1 standard opener |
| `3rax` | zerg | reaper expand, 3 barracks bio, then medivacs |
| `111` | protoss | 1-1-1 expand, bio with tanks and vikings |

For team games (2026-11-25):

| key | vs | what |
| --- | --- | --- |
| `2v2rax` | any (2v2) | one base, no expansion (Steven: no second base in 2v2 on a small map): 3 barracks bio behind a bunker, stim, combat shield, +1, medivacs |

More strategies and unit practice (2026-12-04, Steven: "我发现我们的战术种类还是有点过于少啊……
或者突出某一些兵种，或者某些兵种的搭配，有些玩家也许想把某个兵种练得更好一点"). None is a
matchup's default:

| key | vs | what |
| --- | --- | --- |
| `tvtmech` | terran | uThermal's mech: 2 gas 2 reapers, a tank sieged at the natural, ravens, 3rd CC in the main, turrets, vikings, 3 factories 2 armories by ~6:45 |
| `fastbc` | any | Berry's fast battlecruisers: CC first, reactor hellions, starport and fusion core, first BC ~4:17, Yamato, 3rd CC, a second starport |
| `tvzmech` | zerg | (2026-12-15, Steven: "三个 build……可以加") JimPanzee's 3-CC mech into BCs (Spawning Tool 194356): reactor hellions in pairs, fusion core and first BC ~4:40, 3 factories 2 armories ~5:30, tanks, +1/+1 ~6:46, cyclones and mines ~7:50, blue flame, +2; attack with three BCs and +1 vehicle weapons |
| `reaperpractice` | terran, zerg | practice (专练): uThermal's 2-rax reapers (proxied in the source), 4 reapers harass, then the natural, tanks and vikings; reapers stay in the army mix |
| `libpractice` | zerg | practice (专练): Wasa's hellion-liberator opener, the liberator sieged over the drones ~4:25, +1 stim bio, 2 more liberators ~7:00 |

A practice build names the unit in its name ("专练：死神骚扰" / "Practice: Reaper harass"), gives
it a big share of `army` (an idle barracks or starport is asked for it first) and has plan
phases that use it, with the micro to practice in the words. Each has `armies:` to leave the
practice (`!army macro`, `!army bio`).

`armies:` added to the older builds the same day (`!army NAME`; steps and defaults unchanged):
`ghosts` (bio with ghosts) in `tvpstd`, `minedrop`, `111`; `libs` (marines, tanks, liberators) in
`hellbanshee`, `tvz211`, `tvt211`; `mech` in `tvtstd`; `marine_tank` in `3rax` (`211` keeps
its two: tests/test_build_selection.py uses it as the example of `armies`).

The defaults are in `config/races/terran.yaml` (`default_builds`). In game: `!build list`,
`!build KEY`, `!army list`.

Add-on swaps (e.g. the factory taking the barracks reactor) are steps on the new owner's add-on
type (`FACTORYREACTOR`); how the tracker counts a swapped add-on is still to be seen in a real game.

## The plan: what the army is for (2026-11-26)

Steven: "我发现我们的 Copilot 不会根据我们的战术告诉我们什么时候该去进攻，以及进攻部队大概怎么分", "是龟缩防守还是主动骚扰？". Every Terran build has a `plan:` (format: `builds/protoss/README.md`; the coach says each phase, counts down to the next, and weighs the armies). The timings come from the build's source where it gives them. The rest is ours and says so in the plan's comment. The units and upgrades in its composed words ("两个寡妇雷、一个医疗运输机骚扰对面矿区", "等兴奋剂") are named from `config/races/terran.zh.yaml` / `terran.en.yaml` (`unit_names`, `upgrade_names`), not from the steps' `say` (2026-12-04; `builds/protoss/README.md`).

| key | phases (posture: when) | from the source / ours |
| --- | --- | --- |
| `hellbanshee` | defend natural; harass: 2 hellions + reaper out to the enemy third; harass: 2 cloaked banshees on the drones, hellions home; attack: stim, +1, army 50, the enemy third | hellions and reaper out ~3:10, banshee harass, hellions home vs run-bys: HeroMarine's notes; the attack: ours |
| `tvpstd` | defend natural (bunker); harass: the raven on probes; defend: stim done, take and hold the third, 2 tanks at the natural; attack: +1, combat shield, army 50, the enemy third | raven harass "when safe", tanks defensive vs blink, third with stim: HeroMarine's notes; the attack: ours |
| `tvtstd` | defend natural; harass: 2 reapers; defend: 4:30 the third; attack: stim, 2 vikings, army 60, the enemy third | ours (the source has no notes), from its timings |
| `211` | defend natural; harass: stim and 2 medivacs, an 8-marine drop; attack: +1 and combat shield, the enemy natural | ours (an example) |
| `2v2rax` | defend the ramp (bunker); attack: stim, combat shield, army 30, the nearest enemy natural with the ally, 4 marines home | ours |
| `minedrop` | defend natural; harass: 4:00 and a medivac, the mine drop; attack: 7:00 and stim, the enemy third | the 4:00 drop and the 7:00 push: Clem (the header); the rest ours |
| `tvz211` | defend natural; harass: 2 hellions; harass: stim and 2 medivacs, a 16-marine drop; attack: +1, combat shield, army 50 | the drop ~5:00: Clem (the header); hellion targets and the attack ours |
| `tvt211` | defend natural; harass: stim and 2 medivacs, the stim drop; defend: 5:00 the third; attack: 7:00 and army 60 | the 4:30 drop and the 5:00 third: the header; the attack ours |
| `3rax`, `111` | defend natural; attack: stim + combat shield + 2 medivacs / stim + concussive + army 40 | ours (examples) |
| `tvtmech` | defend natural; harass: 2 reapers; defend: the first raven, tanks sieged at the natural; attack: 2 armories and army 90, leapfrog to the enemy third | reapers for proxies, mech defends until big, a sieged tank at each base: uThermal's notes; the harass and the push ours |
| `fastbc` | defend natural; harass: 2 hellions; harass: the first BC jumps into the mineral line; attack: 3 BCs and Yamato, the enemy natural | ours (the source gives timings only) |
| `reaperpractice` | defend ramp; harass: 2 reapers; harass: 4 reapers with KD8; attack: 6:00 and army 30, the reapers around into the mineral line | ours (the source: "spam reapers") |
| `libpractice` | defend natural; harass: 2 hellions; harass: 4:25 and supply 40, the liberator over the drones; attack: stim, +1, army 50, libs on another mineral line | the liberator ~4:25 from the source's 3:42; the rest ours |

A tank, a widow mine or a liberator is never counted in `when`: the plan counts one unit type, and auto_deploy keeps them sieged / burrowed / in ground mode (another type). `tests/test_race_terran.py` checks it. Scouting steps come once that part of the plan is in try-all.

## Scouting (2026-11-26)

Steven: "我觉得我们的Copilot也可以提醒一下去做侦查之类的". Every Terran build has `scout:` (the format: `builds/protoss/README.md`, "Scouting"; the coach says each step once when it is due, advice only). Who: an SCV (`worker`), the `reaper`, a `scan`, or a unit (a hellion, a banshee, a marine, the drop's medivac).

| key | steps | from the source / ours |
| --- | --- | --- |
| `hellbanshee` | SCV once the barracks is done (gas, natural); the reaper (natural, third); the first banshee (tech, army); a scan at 5:30 (tech, army) | the SCV, the reaper "back around 3:20" and the banshees: HeroMarine's notes 2, 4, 8; the scan ours |
| `tvpstd` | the reaper (proxies, gas, natural); a unit at 3:00 (natural, tech); a scan at 4:30 (tech, army); single marines at 6:00 (army, third) | the reaper for proxies, reaper + hellion, single marines: HeroMarine's notes 1, 2, 6; the scan ours |
| `tvtstd`, `tvt211` | SCV (gas, proxy); the reaper(s) (natural, factory); a scan at 4:00 | ours |
| `minedrop` | the reaper (proxies, natural); the drop's medivac at 4:20 (tech, army); a scan at 6:30 | ours (the drop at 4:00 is Clem's) |
| `tvz211`, `3rax` | SCV (gas, natural); the reaper (natural, third); `tvz211`: a scan at 5:45 (tech, army) before the drop | ours |
| `211`, `111`, `2v2rax` | SCV (gas, proxy); a scan at 4:30 / 4:00, or in 2v2 a marine at 3:30 (army, natural) | ours |
| `tvtmech` | SCV (proxy, gas); the reaper (proxy, natural); a scan at 5:30 (tech, army) | the SCV and the reaper look for proxies: uThermal's notes; the scan ours |
| `fastbc` | SCV (gas, proxy, natural); a scan at 4:00 (tech, army) | ours |
| `reaperpractice` | the (proxy) barracks' SCV (gas, natural); a scan at 4:30 | ours (no reaper step: two barracks make the first two at once, and the plan's line at 2 reapers would bury it) |
| `libpractice` | SCV (gas, natural); the reaper (natural, third); a scan at 5:30 | ours |

No step comes due with a plan phase (the same unit count, or the same time): the plan's line is long ("两个恶火好了，去对面三矿烧工蜂：..." about 6 s), a step said with it waits behind it past the voice's `max_queue_age_s` (5 s) and is lost, since each step is said once (tvz211's hellion step, simtest 2026-11-26).

A scan step before 5:30 spends energy that auto_mule would make a MULE with; from 5:30 (or once cloak was seen) auto_mule keeps one scan's energy anyway (deviation 180).

## Two languages (Steven, 2026-11-27)

The coach speaks Chinese or English (game.language, `--lang en`, the window's 中文 / English).
A build gives both:

- `name` and `description`: `{ zh: ..., en: ... }`; the start window lists the one of their
  language. `description.en` is ASCII: it is the one shown on the game screen (`!build KEY`).
  A build of your own may give one string: it is used for both.
- `say` is Chinese; `say_en` the English (ASCII). A step without `say_en` says its `label`, with
  "second", "third"... where its `say` counts (第二个补给站: "second Supply Depot"); give
  `say_en` when the Chinese says more than the label (四只蟑螂: "four Roaches"). A plan phase
  without one says its `label`; a squad or scout step without one, the composed English words.
- tests/test_languages.py checks that every build here has both.
