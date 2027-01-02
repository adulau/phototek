# SPDX-License-Identifier: AGPL-3.0-only
"""List or run optional, standalone Phototek extensions."""

import argparse
import os
import sys
from pathlib import Path


def main():
    # Discover commands beside this launcher, never inside the archive.
    commands = {p.stem: p for p in Path(__file__).resolve().parent.glob("*.py")
                if p.is_file() and not p.stem.startswith("_")}
    parser = argparse.ArgumentParser(description=__doc__, usage="%(prog)s [extension [arguments ...]]",
                                     epilog="Use python3 extensions NAME --help for a command's options.")
    parser.add_argument("extension", nargs="?", choices=sorted(commands), help="available commands")
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.extension:
        parser.print_help()
        return
    os.execv(sys.executable, [sys.executable, str(commands[args.extension]), *args.arguments])


if __name__ == "__main__":
    main()
