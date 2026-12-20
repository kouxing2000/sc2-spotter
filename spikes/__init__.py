"""Spikes: one-off checks of what the API can do.

Each module is one script, run with `uv run copilot spike sN`.
"""

# id -> (module, one-line description). Modules are imported only when run.
SPIKES: dict[str, tuple[str, str]] = {
    "s1": ("spikes.s1_env", "environment: Terran bot vs Computer(Easy), realtime, 60 s"),
    "s2": ("spikes.s2_cocontrol", "co-control [needs human]: human plays, then bot moves one SCV"),
    "s3": ("spikes.s3_actions", "human-action visibility [needs human]: actions / is_selected log"),
    "s4": ("spikes.s4_overlay", "overlay: debug spheres, world text, screen text in realtime"),
    "s5": ("spikes.s5_chat", "chat [needs human]: type !test, bot reads self.state.chat"),
    "s6": (
        "spikes.s6_input_voice",
        "input and voice [needs human]: F13-F16, mouse4/5, Mandarin voice (say / SAPI)",
    ),
    "s7": ("spikes.s7_perf", "performance: empty on_step cadence and cost at game_step 4/2/1"),
    "s8": (
        "spikes.s8_teams",
        "teams: our bot, a Computer ally, two Computer enemies on Flat64, fast: who is allied",
    ),
    "s9": (
        "spikes.s9_select",
        "select: put a barracks in group 4 with raw_affects_selection, give the selection back",
    ),
}
