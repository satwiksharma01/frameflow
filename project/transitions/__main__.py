"""python -m project.transitions sheet|draw"""
import argparse
import math
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

from . import REPO_ROOT, TransitionError, draw, library

OUT_DIR = REPO_ROOT / "output" / "transition-preview"
COUNT, SHOWN = 21, (3, 7, 10, 13, 17)      # of 21 frames, the ones at 0.15, 0.35, 0.5, 0.65 and 0.85
FRAME_HEIGHT, LABEL, GAP, PER_ROW = 270, 44, 12, 2


def _strip(entry: dict, before: Path, after: Path, size: tuple[int, int], tmp: Path) -> np.ndarray:
    """A style's shown frames side by side, small."""
    out = tmp / "drawn.rgba"
    why = draw._child(before, after, entry, size, COUNT, out)
    if why:
        raise TransitionError(why)
    frames = np.memmap(out, np.uint8, "r", shape=(COUNT, size[1], size[0], 4))
    small = (round(size[0] * FRAME_HEIGHT / size[1]), FRAME_HEIGHT)
    return np.hstack([cv2.resize(np.array(frames[k, ..., :3]), small, interpolation=cv2.INTER_AREA) for k in SHOWN])


def sheets(before: Path, after: Path, out: Path) -> list[Path]:
    """A sheet of each group's styles, drawn between two pictures of one size."""
    pictures = [cv2.imread(str(p), cv2.IMREAD_COLOR) for p in (before, after)]
    if any(p is None for p in pictures) or pictures[0].shape != pictures[1].shape:
        raise TransitionError("give two pictures that can be read, of one size")
    height, width = pictures[0].shape[:2]
    groups: dict[str, list[tuple[str, np.ndarray]]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        raw = []
        for name, picture in zip(("before", "after"), pictures):
            raw.append(Path(tmp) / name)
            np.broadcast_to(cv2.cvtColor(picture, cv2.COLOR_BGR2RGBA), (COUNT, height, width, 4)).tofile(raw[-1])
        for name in library.load():
            entry = library.find(name)
            strip = _strip(entry, *raw, (width, height), Path(tmp))
            tile = np.vstack([np.full((LABEL, strip.shape[1], 3), 32, np.uint8), strip])
            for text, y, scale in ((f"{name}  {entry['seconds']} s", 17, 0.55), (entry["description"], 37, 0.45)):
                cv2.putText(tile, text, (6, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (235, 235, 235), 1, cv2.LINE_AA)
            groups.setdefault(entry["group"], []).append(tile)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for group, tiles in groups.items():
        h, w = tiles[0].shape[:2]
        sheet = np.full((math.ceil(len(tiles) / PER_ROW) * (h + GAP), PER_ROW * (w + GAP), 3), 32, np.uint8)
        for i, tile in enumerate(tiles):
            y, x = i // PER_ROW * (h + GAP), i % PER_ROW * (w + GAP)
            sheet[y:y + h, x:x + w] = tile
        written.append(out / f"sheet-{group}.png")
        cv2.imwrite(str(written[-1]), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    return written


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m project.transitions")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sheet", help="draw every checked style between two pictures, a sheet for each group")
    s.add_argument("before", type=Path)
    s.add_argument("after", type=Path)
    s.add_argument("--out", type=Path, default=OUT_DIR)
    d = sub.add_parser("draw", help="draw one transition's frames, as draw.py asks it to")
    d.add_argument("job", type=Path)
    args = ap.parse_args(argv)
    if args.command == "draw":
        draw.child(args.job)
        return
    try:
        for path in sheets(args.before, args.after, args.out):
            print(f"wrote {path}")
    except TransitionError as e:
        sys.exit(f"transitions: {e}")


if __name__ == "__main__":
    main()
