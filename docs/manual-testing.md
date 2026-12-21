# Manual testing

Most of SC2 Spotter is tested without a person: pytest, scenarios staged with debug commands, autotest, simtest and the suites (see [architecture.md](architecture.md#where-the-tests-live)). The checks below are the ones an unattended game cannot do: real key presses, real mouse clicks, what you hear, and how SC2 looks on your screen.

Run one when your change touches what it checks, and say in the pull request what you saw. If you are a coding agent, make the check start with one command, then stop and ask a person to run it; do not assume the result.

Before each one, run `uv run copilot preflight` (the last line should be `result: READY`). Click inside the SC2 window once it opens so that it has keyboard focus. A check that is "a game" means `uv run copilot play` against a Very Easy or Easy computer on Simple64; leave with F10 when you have seen enough. In the game, type `!bug <note>` in the chat when something looks wrong: the moment and the state are written into the run folder's `events.jsonl`, so it can be found afterwards.

## 1. Taking control back

```
uv run copilot scenario banelings --drill --gap 4
```

Six waves of Banelings run at ten Marines; the top-left text says what to do in each wave. Units the spotter has taken carry an orange circle and the label `AI-split`.

- Waves 1–2, hands off: circled Marines spread and the circles go after about a second.
- Waves 3–4, click one circled Marine and right-click the ground: its circle goes at once, it follows you, and the spotter does not take it again for about 3 seconds even with Banelings next to it.
- Waves 5–6, select all ten and attack-move on the ground (A, then click the ground): circled Marines finish dodging first (at most 1.2 s from the circle appearing), then follow your attack-move. A group right-click instead takes them all back at once.
- In any wave, selecting a circled Marine without giving an order leaves its circle on.

The console prints one line per wave (`human overrides` above 0 in waves 3–4, `group orders kept` above 0 in waves 5–6) and the summary at the end. Your selection and control groups never change by themselves.

## 2. The kill switch, mute and chat commands

```
uv run copilot scenario sandbox --waves 2
```

A mid-game army in front of your base and two waves of Zerg. Check your mouse buttons first with `uv run copilot keytest` if you are not sure which side button is which.

- Front side button (mouse5) while units are circled: every circle goes in that frame, the status line turns red (`Spotter OFF`) and you hear it. Press again to turn it back on. The summary's `kill switch:` line ends in `leases left in that frame: 0`.
- Back side button (mouse4) mutes the voice (`| voice:off` on the status line); press again to unmute.
- Chat (Enter): `!split off` and `!split on`, `!status` (the state of every switch, spoken and in the chat), `!help` (the commands in the chat), `!foo` (heard as not understood).
- Leave with F10 (Surrender; the result is Defeat, which is expected).

## 3. The voice

A game: `uv run copilot play`, and once in English: `uv run copilot play --lang en`.

- The coach's lines are heard, one at a time, and the game does not stutter while one plays. A line starts up to about a second after its cause on Windows (each line starts a PowerShell process).
- With `--lang en` the voice is English (Windows: Microsoft Zira or David). If no voice of that language is installed, the console says so and the coach speaks the other language.
- The build's steps and the battle plan also appear in the team chat; other lines are voice only (`voice.chat`).

On a new machine, `uv run copilot spike s6` checks the side buttons, F13–F16 and the voice in two minutes: press each key two seconds apart and watch whether SC2 itself reacts to any of them.

## 4. The scout key

Without a game first: `uv run copilot keytest`. Ctrl+E shows `ctrl+e: bound to scout`, holding it shows one press only, and E alone shows `e: not bound`.

Then a Terran game. Select a mining SCV and press Ctrl+E:

- You hear that it goes scouting; it heads for the enemy natural, circles their main, runs from anything shooting it, reports what it sees, and goes back to mining at the end.
- SC2 must do nothing with Ctrl+E itself. Try it with an SCV after pressing B (no Engineering Bay placement starts), with an Orbital Command selected (no MULE cursor) and with a Hellion when an Armory is up (it does not transform).
- Holding Ctrl+E sends one scout only; E alone does nothing for the spotter; any order you give the scout takes it back; Ctrl+E again with it selected calls it back.
- With a keyboard that has F13–F16, choose one as the scout key on the start window's Assists tab and repeat.

## 5. The menus stay open

A game (Terran or Protoss: `uv run copilot play --race protoss`) with production running.

- Select a worker, press B or V and wait on the menu for ten seconds: the spotter sends that worker nothing and the menu stays open. Place a building and keep the worker selected: it is not sent back to mining until you select something else.
- Box a mixed group (Marines and Marauders), press Tab to the second subgroup and wait: the panel stays on that subgroup while new units arrive (they join control group 2 once you select something else, `auto_group`).
- Press A on your army and wait a second before clicking: the attack cursor is still there.

## 6. The score screen and the end of a game

After a game you win or lose:

- Click **Score screen**: SC2 closes by itself within about 3 seconds; the console's last line is `[copilot] you left the game: closing SC2`, and the run folder has `replay.SC2Replay`.
- In another game, click **Return to game**: SC2 stays open and you can look at the map until 60 seconds are up (`60 s are up: SC2 closes`).
- Surrender with F10: SC2 closes at once.
- Not checked yet: **Rewind**. Report what happens.

## 7. Restarting a game

In a game, type `!restart` in the chat. The replay and summary of the game are kept, SC2 loads for a few seconds without closing, and a new game starts with the spotter's status line back in the top-left corner. Do it twice in one game, and once in a 1v3 (`uv run copilot play --mode 1v3`). Choosing Restart in SC2's own F10 menu instead prints one line (`SC2's menu Restart can't be followed; type !restart in the game chat next time`) and closes SC2.

## 8. How SC2 opens

Open the start window (`uv run copilot gui`) and start one short game for each **Display** choice, or use `uv run copilot play --display windowed|fullscreen|borderless|sc2`.

- Windowed has a title bar; fullscreen takes the screen and goes black for a moment on Alt+Tab; borderless takes the screen and stays visible on Alt+Tab. `sc2` opens as SC2's own setting does. The console's `[copilot] display:` line says which mode and number was sent. Which of SC2's numbers 1 and 2 is fullscreen and which is borderless is not documented by Blizzard: if they come out swapped, `NUMBERS` in `copilot/display.py` is the one line to change.
- With two monitors, choose each **Screen**: SC2 ends up on the chosen monitor within a few seconds (the console's `[copilot] screen:` line says whether it was moved). In fullscreen it may not move; report it.
- Mouse clicks land where you click, and the voice and side buttons work in every mode.
- `Documents\StarCraft II\Variables.txt` is never written by the spotter.

Unattended games (autotest, scenario, simtest, suite, spike) always open windowed, whatever is chosen here.

## 9. The start window

`uv run copilot gui`, in Chinese and in English (the switch beside the tabs). Nothing needs to start.

- Everything fits on your screen without scrolling, and the window does not resize or flicker after you change a choice.
- `+` in a card adds a player; `×` removes it; a greyed button says why on hover. Our side's `+` offers our teammate or a Computer ally.
- Choosing 2v2 with our teammate, or 2v3, lists only the maps with a teammate version.
- Every choice shows up in the command under **Command >**, and the window remembers the last choices when reopened.
- `uv run copilot gui --shortcut` makes a desktop shortcut that opens the window with no console.

## 10. The teammate

```
uv run copilot play --teammate --vs zerg --difficulty Easy
```

This needs the teammate map first: `uv run copilot maps make-team Flat64 2v2 --teammate` (see [usage.md](usage.md#2v2)).

- The teammate (player 2) mines, builds and fights by itself; its `MATE: ...` line at the left of the screen says what it is doing.
- You cannot select its units: a box selection, F2 and control groups pick only yours, and your right-click never moves its units.
- It spends your money only above `teammate.borrow_above`.

## 11. The console does not freeze

Start a game from a console window (`uv run copilot play`) and click or drag inside that console: the title does not change to "Select", the output keeps going and the game does not stop. After the command ends, you can select text in the console again.

## After an SC2 patch or on a new machine

First `uv run copilot preflight --verbose`: its `ids` line compares burnysc2's ids with the game's list. On a new build there is no repo copy yet (`[warn]`, and `dev:` says what to save): after a game on a Legacy of the Void map such as Simple64, copy `Documents\StarCraft II\stableid.json` to `data/stableid-<build>.json` and run it again ([CONTRIBUTING.md](../CONTRIBUTING.md#setup)).

Then run the spikes again: `uv run copilot spike` lists them.

- Unattended: `uv run copilot spike s1` (the environment) and `uv run copilot spike s7` (step time).
- With a person: `s2` (you and the bot control the same side), `s3` (your commands are visible to the bot; follow the steps on screen for about three minutes), `s5` (type `!test` in the chat), `s6` (side buttons, keys and the voice, check 3 above).
- `s4`: look at the window once; circles and ASCII labels on the workers, two status lines in the top-left corner.

Each spike writes its evidence under `runs/spikes/` and prints what to look at.
