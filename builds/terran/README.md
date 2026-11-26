# Terran builds

One `.yaml` per build, `race: terran`; the step format is explained at the top of `211.yaml`. Each
researched file names its sources in its header comment.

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

The defaults are in `config/races/terran.yaml` (`default_builds`). In game: `!build list`,
`!build KEY`, `!army list`.

Add-on swaps (e.g. the factory taking the barracks reactor) are steps on the new owner's add-on
type (`FACTORYREACTOR`); how the tracker counts a swapped add-on is still to be seen in a real game.
