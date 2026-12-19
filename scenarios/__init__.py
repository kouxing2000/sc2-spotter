"""Scenario tests (docs/design.md section 10): `copilot scenario <name>` lays out a fight with
debug commands on Simple64 and runs it unattended, without realtime.

These modules are the test rig, not the copilot: they spawn units and order the opponent's units
(under `debug_control_enemy`) directly. They never order our own units; those only move through
the copilot's CommandLedger. One documented exception: `synthetic_human.py` orders our units
the way the human does, outside the ledger on purpose, so that the copilot sees a human command
(`scenario cocontrol`, `copilot autotest`; deviation 72). copilot/ never imports it.
"""

# What each is for (test audit, 2026-11-25; `copilot scenario` with no name lists them):
#   investigate  measurements, not regressions: when a question needs them or after an SC2
#                patch; each in config/suites.yaml's `investigate` suite and in no regression
#                suite. So are the --compare variants not in the value suite (its m- items
#                measure the micro ones) and banelings --drill
#   you          a person plays (realtime): no suite
# The rest are regressions, in config/suites.yaml's lean or nightly suite
# (tests/test_suite.py: every scenario is in one of the three).
INVESTIGATE = frozenset(
    {
        "mineout",
        "drone_count",
        "zerg_morphs",
        "cancel_refunds",
        "zerg_casts",
        "air_moving",
        "perf_late",
    }
)
YOU = frozenset({"sandbox"})
#   groups       plays other scenarios: a suite's group of them in one game (scenarios/together.py;
#                the suites run it for their groups, whose parts are their items)
GROUPS = frozenset({"together"})

# name -> (module, one-line description). Each module has run(cfg, trials=..., **options) and
# ignores the CLI options it does not use.
SCENARIOS: dict[str, tuple[str, str]] = {
    "afford": (
        "scenarios.afford",
        "a build step said while unaffordable is said again when the money is there (build_afford)",
    ),
    "hints": (
        "scenarios.hints",
        "two coach hints (any race, --race): production all busy, gas short with every gas full",
    ),
    "building_lost": (
        "scenarios.building_lost",
        "a key building lost (any race, --race): said once, again per repeat_s, quiet once a new "
        "one is on its way; a supply building or one of two lost: nothing (deviation 304)",
    ),
    "map_bases": (
        "scenarios.map_bases",
        "the bases the map gives us (any race, --race): Simple64, no third or fourth base said "
        "or made, the map's line once; Simple96, the third said and made (deviation 313)",
    ),
    "auto_step": (
        "scenarios.auto_step",
        "auto_step on, then off (any race, --race): the build's left-behind step made for you",
    ),
    "spend": (
        "scenarios.spend",
        "the coach after the opening (any race, --race): a step left behind skipped, the next "
        "upgrade, what banked money is for",
    ),
    "build_pause": (
        "scenarios.build_pause",
        "plays Protoss, fast: carrierturtle stuck at its stargate, twilight and blink instead; "
        "the build's prompts pause, said once with !build of a blink build, which resumes them "
        "(deviation 366)",
    ),
    "spend_expand": (
        "scenarios.spend_expand",
        "banked minerals, every base full by auto_worker's count (any race, --race): expand",
    ),
    "scout": (
        "scenarios.scout",
        "the coach's scouting (any race, --race): a timing, not seen for a while, a proxy read",
    ),
    "plan": (
        "scenarios.plan",
        "the coach's game plan (plays Protoss): an attack held while the army is short, then said",
    ),
    "banelings": (
        "scenarios.banelings",
        "10 marines vs 4 banelings (--race: zerglings, Protoss light units); --compare: "
        "baneling_split on/off, 5 trials each",
    ),
    "storm": (
        "scenarios.storm",
        "enemy storm (or --effect bile) on idle marines; effect_dodge within 4 frames; --compare",
    ),
    "air_dodge": (
        "scenarios.air_dodge",
        "a battlecruiser and a viking under biles and a storm, effect_dodge on and off; a BC "
        "mid-jump and mid-Yamato under a bile is left alone (deviation 296)",
    ),
    "lowhp": (
        "scenarios.lowhp",
        "a hurt marine under attack: low_hp_retreat backs it off; --compare: on/off, lived?",
    ),
    "fire_back": (
        "scenarios.fire_back",
        "hurt marines vs roaches: low_hp_retreat fires on the way back (a shot when ready and in "
        "range), only runs below run_below; on/off, a close fight, a win, a drop into the run",
    ),
    "blink": (
        "scenarios.blink",
        "a hurt, shieldless stalker under attack (plays Protoss): blink_back blinks it away",
    ),
    "macro": (
        "scenarios.macro",
        "idle SCVs get jobs, a supply depot is built in time, a damaged CC is repaired",
    ),
    "join": (
        "scenarios.join",
        "auto_join, any race: an even fight is joined (from farther), a hopeless one not, "
        "units far away or pulled back stay",
    ),
    "coach": (
        "scenarios.coach",
        "a staged opening: every coach rule speaks, the supply block is warned >= 5 s ahead",
    ),
    "group": (
        "scenarios.group",
        "auto_group: new army in group 2, group 1's units kept out, the selection comes back",
    ),
    "building_group": (
        "scenarios.building_group",
        "auto_group buildings: new production buildings in group 4, the selection never changes",
    ),
    "sandbox": (
        "scenarios.sandbox",
        "realtime, you play: an army from the start and enemy waves every 40 s (G2 check)",
    ),
    "cocontrol": (
        "scenarios.cocontrol",
        "a synthetic human takes back a lease: single, group move (takes back), group a-move "
        "(kept), selection, unleased unit",
    ),
    "expand": (
        "scenarios.expand",
        "a new base gets the main's surplus workers (idle_worker balancing; Steven: 27/16)",
    ),
    "kite": (
        "scenarios.kite",
        "stutter-step: --compare kite on/off; --matchup stalkers_lings|marines_zealots|... (all)",
    ),
    "carrier_kite": (
        "scenarios.carrier_kite",
        "carriers: the interceptors' launch range and leash (a measurement), kite's carrier "
        "rule by a turret (on, off), faster hydralisks left alone (301); --matchup leash,turrets",
    ),
    "air_focus": (
        "scenarios.air_focus",
        "an all-air army shoots anti-air first (306): carriers a-moved past zealots at "
        "marines, on and off; with an immortal of ours, left alone; void rays: a group a-move "
        "keeps the help, a group right-click takes them back (355); --matchup "
        "carriers,mixed,group",
    ),
    "armed_first": (
        "scenarios.armed_first",
        "a unit on a harmless enemy switches to an armed one (312): carriers, stalkers a-moved "
        "onto an evolution chamber, a spine crawler beside it, on and off; --matchup "
        "carriers,ground",
    ),
    "air_micro": (
        "scenarios.air_micro",
        "flyers: phoenixes/vikings kite on and off, a hurt BC retreats firing, a hurt viking "
        "pulls back, idle vikings join (deviations 240-242); --matchup phoenix_muta,...",
    ),
    "opening_supply": (
        "scenarios.opening_supply",
        "each race: the opening's supply building gets its minerals first (P10); --compare",
    ),
    "march": (
        "scenarios.march",
        "an attack-move across the map: hellions and medivacs kept with the thors; --compare",
    ),
    "march_front": (
        "scenarios.march_front",
        "march's front line, front_first on then off: marines ahead of marauders let them pass "
        "(--race protoss: stalkers, zealots); who is ahead at contact, the walk's time",
    ),
    "march_hurt": (
        "scenarios.march_hurt",
        "march's hurt rule, hurt_back on then off: 3 hurt stalkers ahead of 5 healthy keep "
        "behind them on the walk; where the hurt are mid-walk and at contact, the walk's time",
    ),
    "support_safety": (
        "scenarios.support_safety",
        "medivacs in the enemy's reach with nothing to do get out of fire; --compare",
    ),
    "scout_run": (
        "scenarios.scout_run",
        "the scout key: an SCV scouts, reports, turns away when shot and mines after; a reaper "
        "watches their natural, says their army coming out, and is taken back",
    ),
    "selected_worker": (
        "scenarios.selected_worker",
        "a probe you have selected is yours: it places your pylon and stays idle, untouched, "
        "while another is sent to mine; let go, it is sent too (deviation 348)",
    ),
    "kite_amove": (
        "scenarios.kite_amove",
        "kite under your attack-move: each kite command's echo, the raw order (idle|amove)",
    ),
    "xelnaga": (
        "scenarios.xelnaga",
        "a Xel'Naga tower on a ladder map: unit types burnysc2 lacks (--matchup MAP)",
    ),
    "coach_steps": (
        "scenarios.coach_steps",
        "Protoss, staged: two gateways said as two, blink's missing buildings, a missed step twice",
    ),
    "gas": (
        "scenarios.gas",
        "each race: a new gas building gets 3 workers; your take-off is held; 5/3 goes back to 3",
    ),
    "money": (
        "scenarios.money",
        "Protoss: you spend the pylon money it saves: said 1-2x, built; Terran: not held, silent",
    ),
    "drain": (
        "scenarios.drain",
        "each race: a drained main says expand once, its extra walk to the new base as it ends",
    ),
    "gas_plan": (
        "scenarios.gas_plan",
        "auto_gas by the build's gas: zerg ling speed then off, back, your take-off; terran bank",
    ),
    "perf_late": (
        "scenarios.perf_late",
        "where on_step's time goes in a late game (Terran, debug): per part mean/p95 a step, "
        "the commands' digest; --matchup profile: cProfile (deviation 280)",
    ),
    "mineout": (
        "scenarios.mineout",
        "Terran, long: 3 fields mined out at 1/2/3 SCVs each: mining rates, SC2's ideal per field",
    ),
    "mineout_moves": (
        "scenarios.mineout_moves",
        "Terran, long: a drying main's need falls, its extra move on, none trained for it",
    ),
    "logcheck": (
        "scenarios.logcheck",
        "the logs, end to end: a !bug typed in chat, an injected error; copilot.log, the index",
    ),
    "reinforce": (
        "scenarios.reinforce",
        "the Computer's reinforcements: a won fight, the ask, !reinforce at its main, the summary; "
        "--matchup team: a 2v2, your side's army, a part for each enemy at its own main, none "
        "for an enemy with nothing left (deviation 368)",
    ),
    "restart": (
        "scenarios.restart",
        "!restart typed twice (API, then the fallback), a third game: folders, replays, the "
        "copilot running after each, restart times (--matchup 1v2|1v3|2v3; deviation 347)",
    ),
    #
    # ---- Protoss scenarios: the Protoss session adds its entries below this line ----
    "protoss_macro": (
        "scenarios.protoss_macro",
        "Protoss: idle probes, a pylon and its probe back, probes, chrono, warp gate line",
    ),
    "protoss_cocontrol": (
        "scenarios.protoss_cocontrol",
        "Protoss: a synthetic human takes back a pylon probe: single, group, select, unleased",
    ),
    "protoss_build": (
        "scenarios.protoss_build",
        "Protoss load test: a synthetic human plays the PvZ build, the copilot does the macro",
    ),
    "protoss_pylons": (
        "scenarios.protoss_pylons",
        "Protoss: 8 auto pylons spread out, each with room for a gateway; --compare: shared",
    ),
    "protoss_shield": (
        "scenarios.protoss_shield",
        "Protoss: Guardian Shield against marines, not zerglings, one sentry per spot; --compare",
    ),
    "protoss_feedback": (
        "scenarios.protoss_feedback",
        "Protoss: high templar Feedback enemy casters with energy (auto_feedback); --compare",
    ),
    "protoss_beam": (
        "scenarios.protoss_beam",
        "Protoss: an oracle's beam goes off with nothing near (auto_beam); --compare",
    ),
    "protoss_shade": (
        "scenarios.protoss_shade",
        "Protoss: a shade into a lost fight is cancelled, a safe one not (auto_shade); --compare",
    ),
    "protoss_prismatic": (
        "scenarios.protoss_prismatic",
        "Protoss: void rays align on roaches, not zerglings (auto_prismatic); --compare",
    ),
    "protoss_repower": (
        "scenarios.protoss_repower",
        "Protoss: a pylon dies under 2 gateways; the coach says so, one pylon repowers them",
    ),
    #
    #
    #
    # ---- Zerg scenarios: the Zerg session adds its entries below this line ----
    #
    "zerg_macro": (
        "scenarios.zerg_macro",
        "plays Zerg: 13 overlord, idle drones, injects, the larva share, overlords under load",
    ),
    "zerg_lowhp": (
        "scenarios.zerg_lowhp",
        "plays Zerg: a hurt roach under attack backs off (low_hp_retreat)",
    ),
    "zerg_cocontrol": (
        "scenarios.zerg_cocontrol",
        "plays Zerg: a synthetic human takes back a queen's inject lease; your larva morph",
    ),
    "zerg_group": (
        "scenarios.zerg_group",
        "plays Zerg: auto_group, and whether SC2's select army takes queens and overseers",
    ),
    "zerg_build": (
        "scenarios.zerg_build",
        "plays Zerg, fast: a synthetic human plays the hgp build while the copilot macros",
    ),
    "zerg_queens": (
        "scenarios.zerg_queens",
        "plays Zerg, fast: queens to the target, injects, creep tumors spread, a queen you move",
    ),
    "zerg_larva": (
        "scenarios.zerg_larva",
        "plays Zerg, fast: a greedy human takes the larva; overlords early, the hatchery line",
    ),
    "zerg_money": (
        "scenarios.zerg_money",
        "plays Zerg, fast: you spend the money held for the 13 overlord; one warning, once",
    ),
    "zerg_tell": (
        "scenarios.zerg_tell",
        "plays Zerg, fast: 补女王 first, your turn, then the copilot; a refusal; your own queen",
    ),
    "zerg_morphs": (
        "scenarios.zerg_morphs",
        "plays Zerg, fast: the raw command of each Zerg morph (ravager, lurker, overseer...)",
    ),
    "drone_count": (
        "scenarios.drone_count",
        "plays Zerg, fast: what SC2's worker supply counts (eggs, a building drone, gas)",
    ),
    "auto_cancel": (
        "scenarios.auto_cancel",
        "plays Zerg, fast: enemies at a building, a cocoon and research; auto_cancel on vs off",
    ),
    "safe_placement": (
        "scenarios.safe_placement",
        "plays Terran, fast: a held enemy roach covers the usual depot spots; macro.placement.safe "
        "on builds out of its range, off rebuilds in range and auto_cancel cancels (deviation 295)",
    ),
    "teammate_attack": (
        "scenarios.teammate_attack",
        "the Terran teammate joins Steven's attack with its tanks (but the home ones), comes "
        "home after, and pushes on its own near max supply (deviation 351)",
    ),
    "pinned_starts": (
        "scenarios.pinned_starts",
        "every team lineup on start locations pinned at launch, one short game each, --matchup "
        "alone (1v2, 1v3), teams (2v2, 2v3, 2v4) or 3v3: everyone on their pin, our side "
        "together, the enemies across (deviation 359)",
    ),
    "teammate_dry": (
        "scenarios.teammate_dry",
        "2v4: the teammate's main mined out, idle SCVs made there: none walks across the map, "
        "they mine at its natural (deviation 350, spike S10aa)",
    ),
    "abandoned_depot": (
        "scenarios.abandoned_depot",
        "plays Terran, fast: a depot's SCV killed mid-build; finish_abandoned off it sits, on an "
        "SCV finishes it; near an enemy it is left and a new depot goes elsewhere (deviation 299); "
        "auto_step's barracks the same, one the human placed is left alone (deviation 303)",
    ),
    "zerg_home": (
        "scenarios.zerg_home",
        "plays Zerg, fast: enemies at our hatchery; idle queens join (also a losing fight, no "
        "notice), auto_creep sends no tumor trip meanwhile; a quiet control; queens by creep: "
        "an enemy just off it not chased, one on a tumor's creep 19 out joined from 13",
    ),
    "zerg_transfuse": (
        "scenarios.zerg_transfuse",
        "plays Zerg, fast: 4 roaches and 2 queens vs 4 zealots; auto_transfuse; --compare",
    ),
    "zerg_bile": (
        "scenarios.zerg_bile",
        "plays Zerg, fast: 4 ravagers vs 2 sieged tanks and a cannon; auto_bile; --compare",
    ),
    "zerg_lurker": (
        "scenarios.zerg_lurker",
        "plays Zerg, fast: 2 lurkers, 8 marines charge; auto_deploy burrows them; --compare",
    ),
    "zerg_deploy": (
        "scenarios.zerg_deploy",
        "plays Zerg, micro only: auto_deploy's lurkers (at the front, on the way) and crawlers "
        "(uproot, walk, root on creep); the game's echo of a rooted crawler's move; --compare",
    ),
    "zerg_casts": (
        "scenarios.zerg_casts",
        "plays Zerg, fast: transfusion, corrosive bile, the lurker's burrow in this SC2 (rule 3)",
    ),
    "air_moving": (
        "scenarios.air_moving",
        "fast: which flying units fire on a MOVE (round a target, and backing off), with the "
        "game data's weapons (rule 3; deviation 240)",
    ),
    "cancel_refunds": (
        "scenarios.cancel_refunds",
        "fast, --race: what SC2 gives back for each cancel, and what a destroyed building loses",
    ),
    #
    # ---- Terran skills (2026-11-26): auto_mule, auto_scan, auto_stim; tanks and mines: the
    # shared auto_deploy (terran_siege, terran_deploy) ----
    "terran_mule": (
        "scenarios.terran_mule",
        "auto_mule: a MULE at 50 energy on a good field, a scan kept once cloak shows; --compare",
    ),
    "terran_scan": (
        "scenarios.terran_scan",
        "auto_scan: a dark templar hits held marines, the orbital scans it; --compare",
    ),
    "terran_stim": (
        "scenarios.terran_stim",
        "auto_stim: marines stim together against roaches, not in a losing fight; --compare",
    ),
    "terran_yamato": (
        "scenarios.terran_yamato",
        "auto_yamato: Yamato's facts in this SC2; one Yamato a target that it does not kill "
        "alone, none on small ones (a ravager), a corruptor's kill counted as a hit; remind "
        "mode only speaks",
    ),
    "terran_repair": (
        "scenarios.terran_repair",
        "auto_repair on a Battlecruiser: one SCV's rate, SCVs by the health missing, none while "
        "it jumps and soon after it lands (deviations 250-252)",
    ),
    "terran_siege": (
        "scenarios.terran_siege",
        "auto_deploy: idle tanks are sieged before roaches reach them; --compare",
    ),
    "march_deploy": (
        "scenarios.march_deploy",
        "march and auto_deploy in one A-move: sieged tanks, marines, hellions, a medivac; "
        "march never holds what deploy has; micro only",
    ),
    "deploy_observer": (
        "scenarios.deploy_observer",
        "auto_deploy: the observer's surveillance (--race zerg: the overseer's oversight) on "
        "once stopped, off for your order, on again there; out of fire first; micro only",
    ),
    "terran_deploy": (
        "scenarios.terran_deploy",
        "auto_deploy: tanks and mines A-moved 20 away unsiege, go, siege again (mines ahead); "
        "on the way an enemy sieges them there; micro only; --compare",
    ),
    "banelings_workers": (
        "scenarios.banelings_workers",
        "fast, --race: banelings down the main's mineral line; baneling_split for workers; "
        "--compare",
    ),
    #
    # ---- several in one game (test 8 of the code audit, 2026-11-27) ----
    "together": (
        "scenarios.together",
        "--matchup GROUP: a group of config/suites.yaml (trial scenarios) played in one game, "
        "each part with its own verdict; no --matchup: the groups",
    ),
}
