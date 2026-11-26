# Protoss builds

One `.yaml` per build, `race: protoss`; the format is explained at the top of `stargate.yaml` (and
`builds/terran/211.yaml`). Each researched file names its sources in its header comment.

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
