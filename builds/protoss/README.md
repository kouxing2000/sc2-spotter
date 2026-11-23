# Protoss builds

Example builds (Steven chose examples first), one `.yaml` per build, `race: protoss`; the format is
explained at the top of `stargate.yaml` (and `builds/terran/211.yaml`).

| key | matchup | what |
| --- | --- | --- |
| `stargate` | PvZ (default vs zerg) | gate expand, stargate oracle, then charge and upgrades |
| `robo` | PvT (default vs terran and random) | 1-gate expand, robotics facility, blink, colossus |
| `blink` | PvP (default vs protoss) | 2-gate blink stalkers, then expand and robo |

The defaults are in `config/races/protoss.yaml` (`default_builds`). In game: `!build list`, `!build KEY`.
