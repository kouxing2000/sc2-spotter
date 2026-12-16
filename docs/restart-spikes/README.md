# Spike R1: restart a game without closing SC2 (2026-12-16)

Steven chose Restart in SC2's own menu during `copilot play` (`runs/20261216-104423` in the
main checkout): SC2 closed the API connection, burnysc2 raised `ClientConnectionResetError`
and its kill switch closed SC2. Leave instead (`runs/20261216-092116`): status
`in_game -> launched`, then `ProtocolError: ['A game has not been started yet']`. He asked
for a spike first. Chinese summary: `docs/spike-results.md`, "R1".

- `r1_restart.py METHOD`: one windowed SC2, games in a row on it; the bot raises
  `RestartRequested` from `on_step` after `--play` game seconds and the script makes the next
  game by METHOD: `api` (RequestRestartGame), `new` (leave, create, join on the same SC2),
  `reconnect` (our websocket closed, a new one opened, then RequestRestartGame), `kill` (SC2
  killed: what burnysc2 sees), `menu` (attended, see below). `--copilot -- PLAY_ARGS` runs
  the real CopilotBot (non-interactive) with `copilot play PLAY_ARGS`'s config, a folder
  `game-N/` per game; otherwise a Watcher records town halls, the teammate's, bank markers,
  worker rally and a new worker's order (S10v's check). Each run 25-110 s of wall time.
- `r1_table.py runs\spikes\r1-restart-*`: one line per game.
- Evidence: `runs/spikes/r1-restart-<method>-<time>/result.json` in this worktree.

## Results

Times are wall seconds. "first step" is the new bot's first `on_step`: the copilot running in
the new game. Game 0 counts from starting SC2 (a fresh launch, for comparison).

| run | map, mode | method | request -> response | request -> first step | fresh launch -> first step |
|---|---|---|---|---|---|
| `api-112436` | Simple64, not realtime, Watcher | api | 5.04, 4.38 | 5.18, 4.52 | 15.40 |
| `api-112553` | Simple64, realtime, Watcher | api | 5.35, 4.89 | 5.66, 5.22 | 15.76 |
| `api-113826` | Simple64, not realtime, replays saved | api | 4.95, 4.67 | 5.10, 4.83 | 15.46 |
| `api-114534` | Simple64, realtime, CopilotBot terran 1v1 | api | 5.07, 4.91 | 5.41, 5.27 | 15.93 |
| `api-112752` | Slowdive_2v3 seed 9, realtime, CopilotBot protoss 2v3 | api | 8.47, 7.56 | 12.83, 11.93 | 23.41 |
| `api-113031` | Slowdive_2v3 seed 9, not realtime, Watcher | api | 7.05, 6.81 | 7.51, 7.24 | 20.01 |
| `api-113135` | Slowdive_2v3 seed 1, not realtime, Watcher | api | 7.12, 6.95 | 7.50, 7.35 | 19.46 |
| `new-113946` | Simple64, realtime, Watcher | new | left 1.1, joined 5.3 | 5.56, 5.65 | 17.32 |
| `new-113251` | Slowdive_2v3 seed 9, realtime, Watcher | new | left 1.1, joined 7.6, 8.2 | 12.09, 12.62 | 23.44 |
| `reconnect-113548` | Simple64, realtime, Watcher | reconnect + api | reconnected 1.0, restart 6.1, 6.0 | 6.42, 6.31 | 15.94 |

1. **RequestRestartGame works** for our games (one API client plus Computers counts as single
   player, also with four Computers on Slowdive_2v3): status `in_game` in the response,
   `need_hard_reset` false, no error, all 18 times (14 `api`, 2 after `reconnect`, 2 by chat in
   `menu --self-test`). SC2's pid and window handle
   stay the same; the window rect never changed and was never minimized (the window watcher
   saw one event per run, at launch). Realtime stays realtime (22.0-22.3 game loops a wall
   second after the restart).
   - About 5 s on Simple64, 7-8.5 s on Slowdive_2v3, against 15-17 s and 19.5-23.4 s for a
     fresh launch. Steven's own 2v3 launches: 18.5 s and 22.7 s from the run folder to
     `in_game` (`runs/20261216-092116`, `-104423`).
   - On Slowdive_2v3 in realtime SC2 holds the game clock about 3.6-4.0 s after the first
     observation (launch and restart alike, Watcher and CopilotBot; not on Simple64), so the
     game runs about 12 s after the request.
   - The seed given at creation is kept: seed 9 and seed 1 started every restarted game at
     the same spots. Simple64 without a seed moved our start between restarts.
2. **The copilot resets cleanly with a fresh CopilotBot per game** on the same burnysc2
   `Client` and player id, driven by burnysc2's `_play_game_ai` in a loop (the script's
   `run`). Each restarted copilot game looked like the first: 223 steps in 20 game seconds,
   ledger 5 issued / 5 echoed, no behavior errors, the same event kinds; the teammate used its
   bank markers; 1v1 Terran 13 / 13. The join's interface options survive a restart (no
   re-join): `feature_layer_data` and `ui_data` came with every observation (auto_group needs
   them, deviation 66). What a restart needs besides a new bot: the Client's `_game_result`
   and debug-draw state reset (`reset_client`), `on_end` called by hand (it closes voice and
   hotkeys and unfreezes gc; burnysc2 does not call it when on_step raises), a new run
   folder, telemetry and summary. The replay is saved before the restart
   (RequestSaveReplay: 0.06 s, about 8 KB; each file holds only its own game, gamemetadata
   Duration 28 for 20 game seconds).
3. **New game on the same process** (`new`) works too and takes the same time (leave 1.0-1.2
   s; create is instant; join 4-7 s). It can change the seed or the lineup; the API restart
   cannot.
4. **Team maps**: after every API restart and every `new` game on Slowdive_2v3 (seeds 9 and
   1) the map script ran again: our Nexus at the moved spot (184.5, 37.5 or 84.5, 210.5) as
   in game 0, the teammate's command center next to it, the three bank markers there and the
   minerals one going 51 -> 171-176 (the bank trigger runs), the teammate's town hall idle at 1 s
   (its campaign AI, AIStart), our worker rally 6.0 from the Nexus and the new probe
   harvesting 7.4 from it: at home.
5. **The menu's Restart vs Leave** cannot be triggered in an unattended game (the copilot does
   not click or press keys), so the only evidence is Steven's two logs plus these
   reproductions:
   - Leave: our connection stays open and answers with status `launched`. The API's
     RequestLeaveGame gives the same (`menu-113447`).
   - Restart: SC2 closes the connection: `Cannot receive: Connection already closed.`, then
     `ClientConnectionResetError`. Killing SC2 (`kill-113717`) gives exactly the same two
     errors (websocket close code 1006), so the errors alone cannot tell a Restart from SC2
     quitting or crashing. The difference is whether SC2 is still running: after the kill
     burnysc2's kill switch logs `KILLED` (the process was already gone); Steven's Restart
     log has no `KILLED` (SC2 was still running when it was killed). One sample.
   - Reconnecting works mid-game: after our own websocket was closed, SC2 took a new
     connection at once, reported `in_game`, the game had kept running (observation at loop
     383), a chat action went through, a fresh bot attached and RequestRestartGame worked on
     the new connection (`reconnect-113548`, `menu-114138`).
   - Not verified: whether SC2 takes a new connection after the menu's Restart and reports the
     restarted game `in_game`. `menu` mode answers it with Steven at the keyboard (below).

## The attended check (Steven, about 3 minutes)

```powershell
.venv\Scripts\python.exe docs\restart-spikes\r1_restart.py menu --games 5
```

A realtime Simple64 game with a bot that commands nothing. Type `!restart` in the chat once
(the API restart), choose Restart in SC2's menu (F10) twice, Leave once (the script then makes
a new game on the same SC2), Restart once more. Each choice prints a `[r1 menu]` line; after a
menu Restart the probe's `status_final` says whether the restarted game could be attached to.
If a menu Restart cannot be attached to, the script ends there; closing SC2 ends it too. `--self-test` runs the chat, leave and drop paths unattended
(`menu-113447`).

## Recommendation

- **`!restart` through RequestRestartGame** (fallback: leave, create, join on the same SC2
  when the response has an error or `need_hard_reset`). About 5 s on a 1v1 map and 8 s (12 s
  until the clock runs) on Slowdive_2v3, the window stays, a fresh copilot with its own run
  folder. Needs our own host loop in `copilot/runner.py` in place of burnysc2's `run_game`
  (its `_host_game` plays one game), and a chat word that makes CopilotBot end its loop. An
  exception class derived from `BaseException` would pass burnysc2's
  `except Exception` in `run_bot_iteration` without its error traceback (an idea, not tried).
- **The menu's Restart**: run the attended check first. If the restarted game is `in_game` on
  a new connection, the copilot reattaches when its connection closes and SC2 is still
  running 2 s later: as quick as `!restart` and no relaunch. If not, relaunching (SC2 closed
  and started again: 16-17 s on Simple64, 19.5-24 s on Slowdive_2v3, the window closes and
  opens again) only when SC2 is still running after the drop; a dead SC2 or Leave (status
  `launched`) ends the game as now.
- **Doing nothing**: the menu's Restart ends the session with an error and SC2 closes; Steven
  starts again by hand (about 20-24 s of loading for 2v3, plus his own time).
