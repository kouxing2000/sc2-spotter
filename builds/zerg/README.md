# Zerg builds

One `.yaml` per build, `race: zerg`; the step format is explained at the top of `hgp.yaml`. Each
researched file names its sources in its header comment.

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

`copilot play --race zerg` picks one by the opponent's race (`default_builds` in
`config/races/zerg.yaml`); `--build KEY` or `!build KEY` in game picks another.
While auto_supply is on auto the copilot makes the overlords, so the overlord steps are skipped.
A step for several units ("Roach x4") is one step: the tracker marks it done at the first one.
