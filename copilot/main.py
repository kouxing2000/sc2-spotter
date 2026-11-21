"""`copilot` command line.

Phase 0 provides `preflight` and `spike`; `play` and `scenario` arrive in Phase 1.
"""

from __future__ import annotations

import argparse
import importlib
import sys

from copilot import preflight
from spikes import SPIKES


def _cmd_spike(name: str | None) -> int:
    if name is None:
        for spike_id, (_, description) in SPIKES.items():
            print(f"  {spike_id}  {description}")
        return 0
    module = importlib.import_module(SPIKES[name][0])
    return int(module.main())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="copilot", description="SC2 Copilot")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("preflight", help="check that StarCraft II and the Simple64 map are in place")
    spike = sub.add_parser("spike", help="run one Phase 0 spike (no id: list them)")
    spike.add_argument(
        "id",
        nargs="?",
        choices=sorted(SPIKES),
        metavar="ID",
        help="one of: " + ", ".join(sorted(SPIKES)),
    )
    args = parser.parse_args(argv)

    if args.command == "preflight":
        return preflight.main()
    return _cmd_spike(args.id)


if __name__ == "__main__":
    sys.exit(main())
