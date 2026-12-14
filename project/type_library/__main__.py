"""python -m project.type_library catalog|find"""
import argparse
import math
import subprocess
from pathlib import Path

import cv2
import numpy as np

from . import REPO_ROOT, TypeLibraryError, catalog, draw, styles

OUT_DIR = REPO_ROOT / "output" / "type-preview"
SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}
GROUND = 128    # a card is transparent, so each is drawn over plain mid-grey
TILE, LABEL, PER_ROW = (480, 270), 30, 4
SAMPLE = {"title": "Frameflow", "caption": "Make it move", "card": "Satwik Sharma", "words": "MEET THE EDITOR"}


def _png(path: Path, rgba: np.ndarray) -> None:
    """RGBA over the grey ground, written as an opaque PNG."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), cv2.cvtColor(_ground(rgba), cv2.COLOR_RGB2BGR))


def _kinds(style: dict, width: int, height: int, text: dict) -> dict[str, np.ndarray]:
    """The four kinds of text of a style, each as an RGBA frame."""
    return {
        "title": draw.card_image(text["title"], style["title"], "title", width, height),
        "caption": draw.card_image(text["caption"], style["caption"], "lower", width, height),
        "card": draw.card_image(text["card"], style["card"], "lower_third", width, height, subtitle="Editor"),
        "words": draw.words_image(text["words"], style["words"], width, height, 1),
    }


def _ground(rgba: np.ndarray) -> np.ndarray:
    a = rgba[..., 3:] / 255
    return (rgba[..., :3] * a + GROUND * (1 - a)).astype(np.uint8)


def _tile(style: dict) -> np.ndarray:
    """A 16:9 tile: title, caption, lower third and word line in its four quarters, each drawn full size first."""
    quarters = [cv2.resize(_ground(k), (960, 540), interpolation=cv2.INTER_AREA)
                for k in _kinds(style, 1920, 1080, SAMPLE).values()]
    tile = np.vstack([np.hstack(quarters[:2]), np.hstack(quarters[2:])])
    return cv2.resize(tile, TILE, interpolation=cv2.INTER_AREA)


def _sheet(all_styles: dict[str, dict]) -> np.ndarray:
    rows = math.ceil(len(all_styles) / PER_ROW)
    sheet = np.full((rows * (TILE[1] + LABEL), PER_ROW * TILE[0], 3), 32, np.uint8)
    for i, (name, style) in enumerate(all_styles.items()):
        y, x = i // PER_ROW * (TILE[1] + LABEL), i % PER_ROW * TILE[0]
        sheet[y:y + TILE[1], x:x + TILE[0]] = _tile(style)
        cv2.putText(sheet, name, (x + 8, y + TILE[1] + 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (235, 235, 235), 1,
                    cv2.LINE_AA)
    return sheet


def _preview(ap, args) -> None:
    known = styles.load(None)
    if args.all:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(OUT_DIR / "contact-sheet.png"), cv2.cvtColor(_sheet(known), cv2.COLOR_RGB2BGR))
        print(f"wrote {OUT_DIR / 'contact-sheet.png'}")
        return
    if not args.name:
        ap.error("preview needs a style or a family name, or --all")
    if args.name in known:
        style = styles.resolve(args.name, None, {})
    elif args.name in catalog.load()["families"]:    # frameflow's look in this face, in every setting
        style = styles.resolve(styles.DEFAULT, None, {"font": args.name})
    else:
        raise TypeLibraryError(f"there is no style or font family {args.name!r}; styles: {', '.join(sorted(known))}")
    width, height = SIZES[args.size]
    text = {kind: args.text or sample for kind, sample in SAMPLE.items()}
    for kind, image in _kinds(style, width, height, text).items():
        _png(OUT_DIR / f"{args.name}-{kind}.png", image)
        print(f"wrote {OUT_DIR / f'{args.name}-{kind}.png'}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m project.type_library")
    sub = ap.add_subparsers(dest="command", required=True)
    c = sub.add_parser("catalog", help="write library/type/catalog.json from a google/fonts checkout")
    c.add_argument("checkout", type=Path)
    c.add_argument("--commit")
    f = sub.add_parser("find", help="list families by tag, kind and script")
    f.add_argument("--tag", action="append", default=[])
    f.add_argument("--kind")
    f.add_argument("--script")
    f.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("preview", help="draw a PNG of each kind of text for a style or a font family")
    p.add_argument("name", nargs="?", help="a style or a catalog family")
    p.add_argument("--all", action="store_true", help="draw a contact sheet of every style")
    p.add_argument("--text", help="the words to draw, in place of the samples")
    p.add_argument("--size", choices=SIZES, default="16:9")
    args = ap.parse_args(argv)

    if args.command == "catalog":
        eol = subprocess.run(["git", "-C", str(args.checkout), "ls-files", "--eol"],
                             capture_output=True, text=True, check=True).stdout
        if any("i/lf" in line and "w/crlf" in line for line in eol.splitlines()):
            raise TypeLibraryError("the checkout's line endings differ from its index, which would change "
                                   "the licence checksums: check it out with core.autocrlf=false")
        commit = args.commit or subprocess.run(
            ["git", "-C", str(args.checkout), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True).stdout.strip()
        cat = catalog.build(args.checkout, commit)
        catalog.write(cat)
        print(f"{len(cat['families'])} families at {commit}")
    elif args.command == "preview":
        _preview(ap, args)
    else:
        cat = catalog.load()
        for name in catalog.find(cat, args.tag, args.kind, args.script)[:args.limit]:
            fam = cat["families"][name]
            top = ", ".join(t for t, _ in sorted(fam["tags"].items(), key=lambda kv: -kv[1])[:3])
            print(f"{name}  {fam['kind']}  {top}  {len(fam['scripts'])} scripts")


if __name__ == "__main__":
    main()
