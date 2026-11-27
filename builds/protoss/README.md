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

## The plan: what the army is for (any race)

Steven, 2026-11-26: "我发现我们的 Copilot 不会根据我们的战术告诉我们什么时候该去进攻，以及进攻部队大概怎么分" and "是龟缩防守还是主动骚扰？". A build may add `plan:`, a list of phases in order (`copilot/coach/plan.py`, deviation 178). The coach does the rest:
- it says a phase when it begins, with its squads ("1队主力打对面分矿，3队两个先知骚扰对面矿区");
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
      - { name: main, units: rest, group: 1, target: our_natural }
  - posture: harass
    when: { ORACLE: 1 }          # every condition must hold (the first phase needs none)
    label: Oracle on the drones
    say: 先知好了，去杀工蜂
    squads:
      - { name: oracle, units: { ORACLE: 1 }, group: 3, target: enemy_mineral_line }
      - { name: main, units: rest, group: 1, target: our_natural }
  - posture: attack
    when: { CHARGE: done, ARCHON: 2, time: "6:30" }
    label: Chargelot archon push
    say: 冲锋和两个白球好了，进攻
    squads:
      - { name: main, units: rest, group: 1, target: enemy_third }
      - { name: home, units: { STALKER: 3 }, group: 2, target: our_natural, say: 2队三个追猎者留在家 }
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
  - `group`: the control group suggested, 0-9. Ours: 1 the main army, 2 home, 3 and 4 the harass.
  - `target`: one of `our_main`, `our_ramp`, `our_natural`, `our_third`, `enemy_main`, `enemy_natural`, `enemy_third`, `enemy_mineral_line`, `map_center`, `ally_main`. They are worked out from the map and the start locations; in 2v2 the enemy is the nearest enemy start.
  - `say`: optional; without it the words are composed: group, units, target ("3队两个先知骚扰对面矿区").
- Timings come from the build's source (Spawning Tool, a pro's guide), named in the file's header. What the source does not say (where a squad stands, a harass it leaves out) is marked "ours" in the plan's comment.
- The coach also weighs the armies, as auto_join weighs a fight. Our army is counted against the enemy units seen in the last 45 s:
  - an attack waits while ours are short: "兵力不够，先守";
  - before an attack, when clearly ahead: "兵力占优，可以提前打";
  - in an attack, when losing or half the army is gone: "打不过了，撤回来";
  - home attacked while the army is out: "家里被打了，主力回防";
  - 2v2: "盟友家被打了，去帮盟友", "盟友在进攻，跟盟友一起打".
  Settings: `coach.plan` in `config/default.yaml`.