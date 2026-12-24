"""python -m project.transitions draw"""
import argparse
from pathlib import Path

from . import draw


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m project.transitions")
    sub = ap.add_subparsers(dest="command", required=True)
    d = sub.add_parser("draw", help="draw one transition's frames, as draw.py asks it to")
    d.add_argument("job", type=Path)
    args = ap.parse_args(argv)
    draw.child(args.job)


if __name__ == "__main__":
    main()
