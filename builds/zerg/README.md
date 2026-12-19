# Zerg builds

One `.yaml` per build, `race: zerg`; the step format is explained at the top of `hgp.yaml`. Each
researched file names its sources in its header comment.

To add a build: copy [`builds/TEMPLATE.yaml`](../TEMPLATE.yaml), then check it with
`uv run copilot builds --check KEY` (no game) and `uv run copilot builds --check KEY --game`
(one game, under 4 minutes); see
[CONTRIBUTING.md, "Adding a build"](../../CONTRIBUTING.md#adding-a-build).

Researched builds (2026-11-23, Spawning Tool top-rated 12-worker builds, patches 5.0.11–5.0.15,
cross-checked against a second source; the local game is 5.0.17, which brought 12 workers back):

| key | vs | what |
| --- | --- | --- |
| `zvtroach` | terran (default) | 16 hatch 18 gas 17 pool, third ~2:43, safety roaches, +1/+1 roach ravager |
| `zvtbane` | terran | SortOf: 15 hatch 17 pool 17 gas, 7 queens, Lair ~4:12, ling bane +1/+1 into hydra |
| `zvpmacro` | protoss (default) | third ~2:43, spores, roach warren, Lair ~4:40, 4th base into roach hydra |
| `zvp2base` | protoss | MrGrim: 4 queens, Lair ~3:25, +1/+1 speed roach push on 2 bases |
| `zvzstd` | zerg (default) | SortOf: 15 hatch 17 pool 17 gas, bane nest, roach warren ~3:31, roach ravager |
| `zvzmuta` | zerg | fast Lair ~2:33, roach warren and spire, 6 roaches 5 mutas, third ~5:03 |

For team games (Steven, 2026-11-25: "when 2 v 2, and small map, should avoid create new base"):

| key | vs | what |
| --- | --- | --- |
| `onebase` | any (2v2 on a small map) | 16 pool 17 gas, two queens, roach warren, never a second base: roaches +1 and speed; larva from injects (a HATCHERY step would be an expansion to the coach and the simulated player) |

Examples (the first set, kept):

| key | vs | what |
| --- | --- | --- |
| `hgp` | terran, random (default vs random) | 16 hatch 18 gas 17 pool, third base, ling bane |
| `roach` | protoss, random | 16 hatch 18 gas 17 pool, third base, roach ravager |
| `pool` | zerg, random | 17 pool 17 hatch 17 gas, ling bane into roach |

More strategies and unit practice (2026-12-04; Steven: "我发现我们的战术种类还是有点过于少啊。你能在网上
再查查，能不能多加几种战术在里面？或者突出某一些兵种，或者某些兵种的搭配，有些玩家也许想把某个兵种练得
更好一点"). Spawning Tool; the sources' 5.0.16 is its 8-worker bucket (times behind a 12-worker
game), so those steps go by supply:

| key | vs | what |
| --- | --- | --- |
| `pool12` | zerg, protoss, random | 12 pool, gas right after it: six lings at ~1:05 snipe their natural, 17 hatch, ling speed, then drones behind a roach warren (Fishycrackers, Typhon, Lambo; patch 4.11, 12 workers; the gas: InnI, MaXGrig, patch 4.7.1) |
| `zvtmuta` | terran | Serral's two-base muta: Lair at 44, bane nest, spire and third at 58, six mutas harass while ling bane holds, four more, +1 flyer armor (harthy, Redwood; Railgan for 12-worker times) |
| `ravager` | any | 专练：破坏者 / Practice: Ravagers: two bases, warren at 32, six roaches, four ravagers, roach speed, a third (jeepers, Lambo) |
| `lurker` | any | 专练：潜伏者 / Practice: Lurkers: Lair at 31, hydra den at 45, lurker den at 55, six hydras into four lurkers ~6:00, Grooved Spines, a third (IMBALISK, jeepers, TableSalt) |

A practice build ("兵种专练") gets to one unit fast and keeps it: its army mix is built around
the unit and its plan uses it (the ravagers poke their natural with biles; the lurkers burrow out
of range, leapfrog, two go into their mineral line). The file says what the copilot does for the
unit: auto_bile throws only at what cannot move (`!bile off` to throw every bile yourself),
auto_deploy burrows a lurker that stops near enemies (`!lurker off`). A unit a step made still
counts for that step once it has morphed on (`MORPHED_INTO` in copilot/coach/build_tracker.py: a
roach into a ravager, a hydralisk into a lurker, a zergling into a baneling, a corruptor into a
brood lord). The ravager simtest found it: two roaches became ravagers while the last roach eggs
hatched, and "six roaches" opened again ("落后了：两个蟑螂", then skipped). A plan's `when` still
counts a ravager as no roach (below).

`armies:` for `!army NAME`, added the same day where a combination fits: `hgp` lingbanehydra,
`zvtbane` lingbanemuta, `zvzstd` lurker, `roach` lurker, `zvzmuta` corruptor (each with its
source in a comment); the new builds have their own.

`copilot play --race zerg` picks one by the opponent's race (`default_builds` in
`config/races/zerg.yaml`); `--build KEY` or `!build KEY` in game picks another.
While auto_supply is on auto the copilot makes the overlords, so the overlord steps are skipped.
A step for several units ("Roach x4") is one step: the tracker marks it done at the first one.

## The plan: what the army is for (2026-11-26)

Steven: "我发现我们的 Copilot 不会根据我们的战术告诉我们什么时候该去进攻，以及进攻部队大概怎么分", "是龟缩防守还是主动骚扰？". Every Zerg build has a `plan:` (format: `builds/protoss/README.md`; the coach says each phase, counts down to the next, and weighs the armies). The timings come from the build's source where it gives them; the rest is ours and says so in the plan's comment. Squads: the main army, a few units left home, the harass (speedlings, mutas, a run-by); no control group numbers (auto_group keeps the groups, Steven 2026-11-30). Queens and spores are no squad: they stay home. The units and upgrades in the plan's composed words ("等远程攻击一级、蟑螂速度") are named from `config/races/zerg.zh.yaml` / `zerg.en.yaml` (`unit_names`, `upgrade_names`), not from the steps' `say` (2026-12-04; `builds/protoss/README.md`).

| key | phases (posture: when) | from the source / ours |
| --- | --- | --- |
| `zvtroach` | defend natural; defend: 4 roaches, the third; attack: +1/+1 and roach speed, the enemy third, 2 roaches home | safety roaches 3:50, the +1/+1 roach speed all-in ~7:00, "get ready to defend" from 6:00: verthimax; targets and the 2 roaches home ours |
| `zvpmacro` | defend natural (spores); harass: ling speed, 2 lings on their third; defend: 5:00, the third; attack: hydra speed, +1 missile, 8:00, army 70, the enemy third, 8 lings into their main | 66 drones at 5:00, the 8:00 push with +1 and the hydra upgrade: verthimax; the ling harass, the army floor and the run-by ours |
| `zvzstd` | defend natural; harass: ling speed, 4 lings on their third; defend: roach warren, the third; attack: roach speed and 6 roaches, the enemy third, 4 lings home | roach warren 3:31, 10 roaches 5:13-5:36, ravagers to 6:22: SortOf; the harass and the attack ours (the source has neither) |
| `hgp` | defend natural; harass: ling speed, 4 lings on their third; defend: bane nest and 4:30, the third; attack: bane speed, +1 melee, army 30, 8 lings into their main | ours (an example) |
| `onebase` | defend the ramp; attack: +1 missile, roach speed, 8 roaches, the nearest enemy natural (with the ally), 2 roaches home | ours (no source), like the Protoss onebase; no ling harass (no ling speed) |
| `zvtbane` | defend natural (queens, creep); defend: bane nest, the third; attack: bane speed, +1 melee, army 45, 8 lings into their main | banes or roaches by 5:30 for the 3-CC push: SortOf; the attack ours |
| `zvzmuta` | defend natural (no bane nest); harass: 5 mutas on the drones, the army escorts the third; attack: +1 missile, roach speed, 7:10, mutas keep harassing | 5 mutas only, the third escorted at 5:03, maxed ~7:09: verthimax; the push ours |
| `zvp2base` | defend natural; harass: ling speed, 2 lings on their third; defend: roach warren; attack: +1/+1, roach speed, 16 roaches, the enemy third | warren 3:46, +1/+1 4:16, roach speed 4:27 "saturate and make roaches": MrGrim; the harass and the push size ours |
| `roach`, `pool` | defend natural; harass: ling speed, lings on their third / natural; (pool: defend at the roach warren); attack: roach speed, +1, 10 roaches / 8 roaches and 5:30 | ours (examples) |
| `pool12` | defend the main (drones to 14); attack: 6 lings, their natural; harass: ling speed, 8 lings in their mineral line; attack: +1 missile, army 30, their natural, 8 lings into their main | six lings to their natural: Fishycrackers, Lambo; no trading lings, then a +1 roach push: Fishycrackers; the speedling harass and the run-by ours |
| `zvtmuta` | defend natural; defend: bane nest; harass: 6 mutas in their main, the army at the third; attack: bane speed, 10 mutas, army 60, the enemy third, mutas on the mineral line | banes for the first push: Serral; mutas harass all along while ling bane defends: Railgan; the attack ours |
| `ravager` | defend natural; harass: 2 ravagers and 4 roaches at their natural; attack: 4 ravagers and roach speed, their natural | ravagers for bile once roaches hold: jeepers; the ravager push ~5:30: Lambo; the poke ours |
| `lurker` | defend natural; defend: hydra den, hydras at the natural; attack: 4 lurkers, their natural (burrow out of range, leapfrog), 2 lurkers into their mineral line | lurkers ~6:00 and the push: IMBALISK; how to push ours |

A `when` counts one unit type, finished: a Lair is no HATCHERY there and a ravager no ROACH, so the plans count roaches low (`ROACH: 6` where the source has 10 and some become ravagers), use `army_supply` for ling-bane (banelings are morphed by hand), and never count a hatchery.

## Scouting (2026-11-26)

Steven: "我觉得我们的Copilot也可以提醒一下去做侦查之类的". Every Zerg build has `scout:` (format: `builds/protoss/README.md`); the coach says each when it is due, once. The Zerg pattern:
- `overlord` at 0:01: the first overlord to their natural (zvpmacro: first over our own natural against a probe's hatch block, the source's; zvzmuta: their natural entrance, for a third). Where the source names a second overlord (zvpmacro: our natural entrance for a cannon rush; zvzstd: their third; zvzmuta: their other way out) it is a step at `OVERLORD: 2`.
- `worker`: a drone after the gas or the pool (supply 17-18) for their gas and a proxy. Not in `pool` and `pool12` (pool first: the lings look) or `zvzmuta` (the source sends none).
- `zergling`: the first two lings (`ZERGLING: 2`) or speedlings (ling speed done, a time): their natural, third, tech, army. Sources: zvzstd (2:03, their third, natural and main), zvtbane (3:40, two depots at their natural: 2 CCs), zvpmacro (3:30, a stargate decides the roach warren timing), zvzmuta (their third, drone counts).
- `changeling` at `LAIR: 1` (zvzmuta: 5:20, the source's overseer): "变一只眼虫，用变形虫去看对面的科技和兵力" before the attack.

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
