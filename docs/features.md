# How the features behave

**English** | [中文](features.zh.md)

The details behind the feature tables in the [README](../README.md#features): what each assist does and when. The switches and their chat commands are in those tables; how to set them: [usage.md](usage.md).

## You and the copilot

You and the copilot control the same side at the same time. The copilot takes over a single unit for a moment, only when it has to, and hands it back the moment you give that unit an order. After you take a unit back, the copilot leaves it alone for 3 seconds; take it back again soon and the pause doubles (3, 6, 12 seconds). When two micro assists want the same unit, the order is: dodge spells, split against banelings, blink back, retreat.

**On the screen**: units the copilot has taken over get a colored circle and a label (for example `AI-dodge`, `AI-split`); a line at the top left shows the copilot's state, with the build's next step below it. The build's next step is also sent to the team chat, in the coach's language. The text drawn on the game screen is always English (StarCraft II does not draw Chinese there).

![Marines taken over by the copilot, each with a circle and an AI-dodge label](media/dodge-storm.png)

Every unit the copilot has taken over gets a circle and a label, here `AI-dodge` under a Psionic Storm.

## Micro

The README's animation shows micro in real time: a High Templar storms marines held in place and the copilot pulls each one out (`AI-dodge`), then banelings run in and it spreads the marines (`AI-split`). These are staged test scenes (`copilot scenario storm`, `copilot scenario banelings`) whose enemy units the test spawns.

- **Dodge spells** (`!dodge`, label `AI-dodge`): a unit inside an enemy Psionic Storm, Corrosive Bile (before it lands), nuke target or Lurker spines steps out to the nearest point clear of all of them, then gets its order back.
  - **Flying units** (Steven, 2026-12-14; `behaviors.effect_dodge.air`): Battlecruisers, Vikings, Medivacs, Liberators and other flyers dodge the effects that hit air: storms, biles and nukes, not Lurker spines (`threats.air_effects`). They fly straight out (no pathing), never into the range of enemy anti-air they are not already in, unless every way out does. A Battlecruiser in the middle of a Tactical Jump or of a Yamato is left alone (an order during a Yamato only waits behind it; the jump is your own way out). A sieged Liberator cannot move and is left alone.
  - **All at once** (Steven, 2026-12-15; `behaviors.effect_dodge.capped`): every unit in the effect steps out in the same moment. The other assists take at most 40% of your army (and 12 units) at a time; a dodge is not held back by that and does not count in it. Each ground unit heads for a spot no unit of yours is standing on, so the first ones out do not block the last (`free_spot`).
- **Join fights** (`!join`, label `AI-join`): an idle army unit near a fight joins it (an attack-move to the nearest enemy). It weighs the fight first (minerals + gas of each side's units near it, times their health): even or winning, units join from farther; losing, nobody joins and the coach says "Too many enemies: don't feed units in" (at most every 20 seconds). Units you moved away stay out.
  - **At your own base** (Steven, 2026-12-08): when the enemy is within 16 cells (`home_radius`) of one of your finished town halls, the fight is defended even when it looks lost, without that line. Idle Queens standing on creep near that town hall (`home_types`, within 20 cells of it, `home_types_radius`) join there too, and only against an enemy that is on creep and within 20 cells of it (`home_types_creep`, Steven 2026-12-09): a Queen is never sent off creep, nor along a creep highway far from your bases; once nothing is left to fight they walk back to where they stood (if the creep there is gone, to beside the town hall), so the inject queen is back at her Hatchery. Your static defenses that can shoot the attackers (Spine Crawlers, Spore Crawlers against air, Photon Cannons, Bunkers with units inside, Planetary Fortresses) count on your side of the weighing (`count_defenses`). The battle plan weighs a fight at your base the same way (below).
  - **Flying units** (Steven, 2026-12-10; `behaviors.auto_join.air`): an idle flyer with a weapon joins a fight it can shoot into: Vikings an air fight, Banshees a ground one; enemy flyers that shoot only air (Vikings at your Battlecruiser) are a fight for your flyers too. It counts in the weighing when it can shoot the other side. It is never sent where enemy anti-air out-ranges it (a Missile Turret against a Banshee) unless the fight weighs even or winning. Medivacs, Overlords, Overseers, Observers, Oracles, transports and other flyers without a weapon never join.
- **Kite** (`!kite`, label `AI-kite`): ranged units with the longer range, no slower than the enemy, shoot and step back, and chase when it retreats. Enemies they have no vision of (for example ones shooting down from high ground) are left alone.
  - **Flying units** (Steven, 2026-12-10; `behaviors.kite.air`): Vikings, Phoenixes, Battlecruisers, Banshees, Corruptors, Tempests and the like kite too, when their range against the enemy (air or ground, whichever it is) beats its range against air and it is no faster. Battlecruisers and Phoenixes shoot while they move (measured: `copilot scenario air_moving`), so they keep backing off and fire on the way; the others stop to shoot, as ground units do. The step back flies straight, never into the range of enemy anti-air it is not already in (turrets, spores and cannons too) and never off the map. Void Rays, Carriers, Oracles, Brood Lords and sieged Liberators are left alone.
- **Retreat** (`!retreat`, label `AI-retreat`): a badly hurt ranged unit under fire goes back behind the army (or to a Medivac). A hurt flyer with a weapon (Steven, 2026-12-10; `behaviors.low_hp_retreat.air`) flies back in a straight line, behind the army or else to the nearest town hall, on a line that crosses no enemy anti-air's range; with no such line it flies straight away from the anti-air, 4 cells at a time. A Battlecruiser keeps firing as it goes. A hurt ground unit fires on the way back (Steven, 2026-12-14; `behaviors.low_hp_retreat.fire_back`): when its weapon is ready and an enemy is already in its range, it shoots once at the weakest one, never stepping toward it, then goes on back, at any life (`run_below`, 0 since 2026-12-14: below it, it would only run).
- **Dodge unseen fire** (`!unseen`, label `AI-unseen`): a unit hit by an enemy it cannot see (usually on high ground without vision) is pulled out of its range, together with the units next to it that would be hit. Units you have ordered since it was hit are left alone. The coach says "Unseen enemies on the high ground: pull back or get vision".
- **Keep formation** (`!march`, label `AI-march`): when you attack-move far (6 units or more, a mixed army), the fast units stay at most 3 cells ahead of the slow core, and support units follow 2 cells behind. On contact everything is let go, and in the end it gives back your own attack-move.
  - **Front line first** (`behaviors.march.front_first`, on by default): Marauders, Hellbats, Thors, Zealots, Immortals, Archons, Roaches and Ultralisks (`front_types`, editable) walk in front; the other ground units (Marines, Siege Tanks, Stalkers, Colossi, Hydralisks...) stay 2 cells (`front_gap`) behind the farthest of them. So a Marine and Marauder attack-move is kept in formation too, though both walk at the same speed. Marines that rallied first and stand ahead stop where they are, and the Marauders walk through them (stopped units are pushed aside); once passed they follow. The Marauders still keep within 3 cells of the slowest units. Set `front_first: false` to turn just this part off.
- **Support safety** (`!safety`, label `AI-safe`): a Medivac, Warp Prism, Observer and the like with nothing to do that is hit or in range falls back behind the army and then follows it. Units healing, warping in or detecting do not move unless low on health or targeted by many; loaded ones (drops) are left alone.
- **One-key scout** (`!scoutrun`, label `AI-scout`): select units and press the scout key (`Ctrl+E`, or `!scout` alone in the chat); they go scouting while you play on, and the copilot says what they see.
  - **Who goes**: any of your selected units that can move (an SCV, a Reaper, Zerglings, an Overlord, an Observer...), never a building; at most 4 (`max_units`), the fastest first. Several share the route: each takes the part nearest it.
  - **The route**: their natural, then round their main (the mineral line, then three points 9 cells out, where their tech stands), then their two likely next bases. When their start is not known (a map with three or four starts), it checks the possible starts nearest first until it finds their base. Flyers fly straight.
  - **Safety**: move commands only, never an attack. Shot, it first runs straight away from the shooter for 1.5 seconds, then goes on without its targets near the shooter. Below half its life and shields it goes home, whatever comes after its route.
  - **Taking it back**: any order of yours to the unit takes it back (a group order too). The key again with the scouting unit selected calls it back: it stops where it is.
  - **What it says** (voice and chat): "Scouting: 1 SCV" when it leaves; then what it saw, only what is new and at most every 4 seconds ("Scout: 2 bases, 2 gas, 1 Barracks, 1 Factory"); "Scouting done: ..." with all of it once the route is done (also in the summary after the game); "The scouting SCV is hurt, heading home" or "... is lost". The coach's own report ("Newly seen: ...") stays quiet while a scout is out.
  - **After the route** (`after`, on the start window's Assists tab): `home` (the default; a worker goes back to mining, anything else to your army, or to your ramp), `watch` (it stands 12 cells outside their natural, toward you, and says "Their army is moving out: 4 Marines"; shot there, it goes home), or `loop` (it goes round again, skipping where it was shot, until it dies or you take it back).
  - **The key** (`hotkeys.scout`, on the Assists tab): `Ctrl+E` by default, or `F13`-`F16`, or none (then `!scout` still works). Use a key StarCraft II does not use itself: the copilot hears the key, the game hears it too. `F9` alone opens StarCraft II's achievements panel, and so does `Ctrl+F9`, so the default is `Ctrl+E`; a combo fires only with exactly its modifiers held, once per press.

## Macro

`off` does nothing, `remind` has the coach say it (you do it), `auto` has the copilot do it.

- **Auto gas** (`!gas`): sends 3 workers to a gas building as soon as it is done, for all three races. Then it watches how gas was used over the last 30 seconds:
  - When something keeps waiting for gas (the build's current step, or gas units in the army composition, with enough minerals but not enough gas), it sends one more worker to gas (at most 3 per gas building; ones you pull off come back after 5 seconds).
  - When gas keeps piling up over 200 unspent and minerals are short, it moves one worker to minerals (not when the build is about to need a lot of gas).
  - At most one change every 15 seconds. When there is enough gas, workers you pull off are not replaced. With no build and no gas units in the army composition, it keeps 3 per gas building.
  - With `!gas remind` it says "Not enough gas: send workers to gas" / "Too much gas: move a few workers to minerals", with numbers on the screen.
- **Idle workers and moving workers between bases** (`!work`):
  - When a base's minerals are down to 40% of what it started with, it says once "The main is mining out: time to expand" (later bases are named as such), and the Make line on the screen says `Expand: main 4300 minerals left [B C]`; not when you are already making a new base.
  - When a new base is nearly done (at most `macro.idle_worker.pre_transfer_s`, 30 seconds, early), the workers other bases have to spare (more than they can use) walk over ahead of time and start mining when it is done.
  - A base that is nearly mined out counts one worker per 250 minerals left (`minerals_per_worker`), so the copilot stops training workers for it and sends the extra ones to bases with room.
  - The post-game summary has the minerals left at each base and how many workers the copilot moved.
- **Money held for supply** (`!supply`): when the copilot saves or pays for a supply building, the screen shows a yellow `Save 100: Pylon` (only while it holds the money; it starts saving at most `macro.auto_supply.max_hold_s`, 4 seconds, early). If you spend the money it was holding and supply is about to block, it says "The money was spent: Pylon first" (Terran: Supply Depot; the Zerg Overlord is not hooked up yet), at most twice each time, in auto mode too. The post-game summary has `money held for PYLON: ...`.
- **Safe spots for buildings** (all three races, for what the copilot places: supply buildings, a pylon for unpowered buildings, a build step it makes for you, a new base): no new building within `macro.placement.avoid_radius` (6) of one of ours that was destroyed, or cancelled because it was dying, in the last `macro.placement.avoid_lost_s` (60) seconds, nor where a visible enemy that hits ground could reach it (its range from the game data, a Ravager's Corrosive Bile 9, plus its size, the building's and `threat_margin` 2). If no spot near the base is safe, the supply building goes farther out in the main; if none is safe there either, it waits and looks again every 2 seconds, holding the money. A gas building, a warp-in and what you build yourself are not checked. Off: `macro.placement.safe: false`.
- **Half-built Supply Depots are finished** (Terran, `!supply`): when the SCV building a Supply Depot dies or is pulled away, and the depot has not gone on for `macro.auto_supply.abandoned_after_s` (3) seconds, the nearest mining SCV is sent to finish it, unless the spot is unsafe (the checks above, also with `macro.placement.safe: false`, or the depot was hit in the last 5 seconds). An unsafe one is left as it is and no longer counts as supply on the way, so a new depot goes to a safe spot. SCVs you ordered in the last 3 seconds are not taken. Off: `macro.auto_supply.finish_abandoned: false` (the old way: the half-built depot counts as on the way and sits).
- **Half-built buildings of a build step the copilot made are finished** (Terran, `!step`): the same for a building that auto build step placed itself (a Barracks, a Factory, a Refinery, a Command Center): when its SCV dies or is pulled away and it has not gone on for `macro.auto_step.abandoned_after_s` (3) seconds, the nearest mining SCV is sent to finish it where it is safe (the same checks). Where it is not safe it is left as it is, and no other one is placed: it is finished once it is safe. A building you placed yourself is never touched (Steven: "Only the copilot's"). Sending the SCV is no new try of the step, and the coach does not say "Made Barracks for you" again. Off: `macro.auto_step.finish_abandoned: false`.
- **Auto cancel** (`!cancel`, all three races): cancels what is about to die before it is done: buildings in progress and Zerg cocoons. A building gives back 75% and a Zerg drone comes back; a cocoon gives back its unit. Research, units in training and upgrades such as Lair or Orbital Command are refunded by the game when the building dies, so they are not cancelled. On remind it says "Cancel it now!".
- **Auto deploy** (`!deploy`, all three races): Siege Tanks, Widow Mines, Lurkers and the like set up when they stop and pack up before they move, each kind at its own place. Liberators are left to you (Steven, 2026-12-14: where the circle goes is a tactical call; `macro.auto_deploy.units.LIBERATOR.auto`).
- **Auto queens** (`!queens`): one Queen injecting per Hatchery, plus two for creep. **Auto creep** (`!creep`): the creep Queens place tumors, and the tumors spread. While a fight is at your base (as for join fights), no Queen is sent to place a tumor, and a Queen walking home attack-moves instead.
- **Auto scan** (`!scan`): scans for cloaked units and for unseen enemies on high ground.
- **Auto oracle beam off** (`!beam`): turns the Oracle's beam off when it has no target; turning it on stays yours.
- **Safe shades** (`!shade`): cancels an Adept's shade when it would lose the fight.

## Coach

The coach speaks Mandarin or English and sends each line to the chat as well.

![The coach's lines on the screen and in the chat](media/coach-en.png)

The coach on the screen (`Next:`, `Make:`, `PLAN:`, `SCOUT:`) and in the chat; the StarCraft II client on this machine runs in Chinese, which is why the game's own labels, such as the chat's sender, are Chinese. The README's animation shows the coach during a Terran opening at twice real time: the build's next step with its hotkeys, what to make, the battle plan and scouting, while a simulated player builds and the copilot trains SCVs and supply.

**Build reminders**:

- Each step is said once when it is nearly due, "Next: ...". If it is missed, 15 seconds later "Behind: ..." once, and after that only `BEHIND` on the screen.
- Several of the same thing at once are said as one, "Next: 2 Gateways" (on the screen `Gateway x2`).
- When the step needs a building you do not have yet (Blink needs a Twilight Council), it says "Build a Twilight Council first, Blink needs it" (on the screen `NEED Twilight Council`), at most twice for the same step.
- For things researched or made in a building (Blink in the Twilight Council, Stimpack in the Tech Lab, Stalkers in a Gateway), while that building is still being made it says "Research Blink when the Twilight Council is done" (on the screen `AFTER Twilight Council`), which does not count as behind; once it is done, "Twilight Council is done: research Blink".
- The hotkeys on the screen and in the chat include the building: `[Twilight Council: B]`; buildings made by workers stay `[V C]`.

**The coach's switches**:

- **Battle plan** (`!plan`): when the build's defend / harass / attack phases begin and how the army splits. Off also turns off the `PLAN:` line on the screen and the targets on the map. Whether to attack is weighed with the army that would go out (no Queens, no buildings). When your base is attacked while your army is away, it says to bring the army back only if what is at home (units there, Queens, the static defenses that can shoot the attackers) is less than 1.5 times the attackers (`coach.plan.home_holds_at`). While your base is attacked, the `PLAN:` line shows `HOME ours vs theirs` (2026-12-09).
- **Scouting** (`!scout`): when to send what to look, that you have not looked at the enemy for a long time, what was seen (the `SCOUT:` line on the screen). Of what was seen it says only what is new, once: "They expanded again: one base", "Newly seen: Infestation Pit"; never gas, supply, static defense or how many (`coach.scout.report_new_only`; `false`: the whole list each time).
- **Money ready reminder** (`!afford`): when a step is said before you can pay for it, it is said again once the money is there, "Money's ready: Barracks".
- **More production** (`!more`, Terran and Protoss): every Barracks busy and money banking, it says "build another Barracks". Zerg gets a not-enough-larvae reminder instead.
- **More gas** (`!gasmore`): gas short and every gas building full, it says "build another gas".
- **Skip steps left behind** (`!skip`): when a build step is far behind and you have moved past it, it says once "Skip Stargate for now" and goes on to the next step. When off, the build waits on that step (`BEHIND` on the screen).
- **Upgrade reminders** (`!upgrade`): an upgrade building is idle, so it says "The Forge is idle: research Ground Weapons Level 2" or "The Twilight Council is idle: research Blink", and names the building to make first when there is none.
- `!coach off` silences the coach's reminders; the voice itself stays on (`!voice off` mutes it).

## Control groups

Auto grouping (`!group`) puts newly made army units into a control group, 2 by default. The group you make yourself, 1 by default, is left alone, and its units are taken out of the army's group. With "Group production buildings" (`auto_group_buildings`, off by default), finished Barracks, Gateways, Hatcheries and so on join group 4.

- The three numbers are chosen from 0–8, all three different; the start window's drop-downs list only the free ones. 9 belongs to the copilot (it keeps your selection there for a moment), so it cannot be chosen. On the command line: `--assist army_group=3`, `exclude_group=1` (or `none`), `buildings_group=4`.
- The numbers can only be chosen before the game. In the game, `!status` says which groups are in use (for example "Auto grouping on (group 3, not 1)").
- If auto grouping is off at the start, `!group on` cannot turn it on in that game (what it needs is not set up at the start).
- "Group production buildings" can only be set before the game too, and has no chat command.
- To group, the copilot selects the army for a moment and gives your selection back, and that closes an open build menu or targeting cursor. So it does not group while you have a worker (SCV, Probe, Drone) selected: it waits until you select something else. Otherwise it waits for a pause: right after one of your commands lands, or once you have given no command and changed no selection for 3 seconds. New units join at the next grouping. Settings: `auto_group.wait_while_selected`, `quiet_s` (0: group at any moment, as before), `after_command_s`.
- Giving your selection back also puts the Tab subgroup back to the first one (the game does not tell the copilot which subgroup you are on, nor lets it choose one). So it does not group while you have more than one unit type selected, for example marines and marauders; with one type there is only one subgroup. Setting: `auto_group.wait_while_mixed` (`false`: as before). The end-of-game summary's "auto group" line counts the groupings that waited for it ("mixed selection").
- "Group production buildings" waits the same way (a worker, more than one unit type, a pause). With it on, the copilot's other commands still give your selection back at any moment (they cannot wait), which is why it is off by default.

## Other chat words

Some switches take more than one word, for example `!chrono off` or `!probe remind`. Each race's own:

- Terran: `!mule`, `!scan`, `!stim`, `!yamato`; `!siege` and `!tank` for `!deploy`.
- Protoss: `!chrono`, `!shield` (also `!guardian`), `!feedback`, `!beam` (also `!oracle`), `!shade` (also `!adept`), `!prismatic` (also `!align`, `!voidray`); `!probe` for `!scv`, `!pylon` for `!supply`.
- Zerg: `!inject`, `!queens` (also `!queen`), `!creep`, `!transfuse` (also `!transfusion`), `!bile`; `!drone` for `!scv`, `!overlord` for `!supply`; `!lurker`, `!burrow`, `!crawler`, `!spine` and `!spore` for `!deploy`.

## 2v2: your ally

In 2v2 ([usage.md](usage.md#2v2)) the copilot does not touch your ally's units, and treats them neither as threats nor as targets. You see what your ally sees.
