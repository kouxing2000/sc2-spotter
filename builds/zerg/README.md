# Zerg builds

Example builds (Steven chose examples; replace them with your own). One `.yaml` per build,
`race: zerg`; the step format is explained at the top of `hgp.yaml`.

| key | vs | what |
| --- | --- | --- |
| `hgp` | terran, random | 16 hatch 18 gas 17 pool, third base, ling bane |
| `roach` | protoss, random | 16 hatch 18 gas 17 pool, third base, roach ravager |
| `pool` | zerg, random | 17 pool 17 hatch 17 gas, ling bane into roach |

`copilot play --race zerg` picks one by the opponent's race (`default_builds` in
`config/races/zerg.yaml`); `--build KEY` or `!build KEY` in game picks another.
While auto_supply is on auto the copilot makes the overlords, so the overlord steps are skipped.
