"""CLI entrypoint for magic-xbox-controller."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .engine import ControllerEngine, load_config
from .inspect_controller import run_inspect

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "profiles.yaml"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xbox-ctrl",
        description="Use an Xbox controller as a macOS browser & presentation controller.",
    )
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="Start the controller daemon (default)")
    run_parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to profiles YAML (default: {DEFAULT_CONFIG_PATH.name})",
    )
    run_parser.add_argument(
        "-p",
        "--profile",
        type=str,
        default=None,
        help="Initial profile name (defaults to the first profile in config)",
    )
    run_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print every triggered shortcut",
    )
    run_parser.add_argument(
        "--no-rumble",
        action="store_true",
        help="Disable all controller haptic feedback",
    )

    subparsers.add_parser("inspect", help="Print live button and axis events from the controller")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inspect":
        return run_inspect()

    config_path = getattr(args, "config", DEFAULT_CONFIG_PATH)
    profile = getattr(args, "profile", None)
    verbose = getattr(args, "verbose", False)
    disable_rumble = getattr(args, "no_rumble", False)

    config = load_config(config_path)
    engine = ControllerEngine(
        config=config,
        initial_profile=profile,
        verbose=verbose,
        disable_rumble=disable_rumble,
    )
    return engine.run()


if __name__ == "__main__":
    sys.exit(main())
