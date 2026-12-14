#!/usr/bin/env python3
"""Graphics made by HyperFrames, as clips the creator can still move and trim.

A clip with `"generator": "hyperframes"` and no source is rendered here to a
transparent ProRes 4444 .mov (HyperFrames' `--format mov`), which then sits on
its own track like any other media. The project stays editable: the creator
moves, trims or deletes the graphic in their editor like footage.

What is rendered: `generator_params.composition`, a HyperFrames project folder
the AI wrote (its index.html), as it is, at the project's frame rate. Text -
titles, cards and captions - is drawn by Frameflow's type library instead.

The creator's brand kit, brand/brand.json (its schema is
project/schema/brand.schema.json), is read here: its font, colours, logo and
caption style, which the type library draws text in. What it leaves out keeps
Frameflow's own look.

Renders are cached by content in the project's graphics/ folder, so building
the same project again does not render again.
"""
import contextlib
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from project.compile_mlt import fps_to_fraction
from project.transcribe import REPO_ROOT
from project.validate import ValidationError, validate

VERSION = "0.8.199"
GRAPHICS_DIR = "graphics"
BRAND_FILE = REPO_ROOT / "brand" / "brand.json"
BRAND = {"font": None, "text": "#FFFFFF", "accent": "#FFE14D", "background": None, "logo": None,
         "uppercase_captions": True}
_FONT_SUFFIXES = {".ttf", ".otf", ".woff", ".woff2"}


def _rate(fps: float) -> str:
    """HyperFrames refuses "30.0": a whole rate, or an exact fraction like 30000/1001."""
    num, den = fps_to_fraction(fps)
    return str(num) if den == 1 else f"{num}/{den}"


class HyperFramesError(Exception):
    pass


def brand_set() -> dict:
    """Only what the creator's brand kit sets, its font file and logo as absolute Paths."""
    if not BRAND_FILE.exists():
        return {}
    try:
        kit = json.loads(BRAND_FILE.read_text(encoding="utf-8"))
        validate(kit, "brand")
    except (json.JSONDecodeError, ValidationError) as e:
        raise HyperFramesError(f"the brand kit {BRAND_FILE} needs fixing: {e}") from e
    for key in ("font", "logo"):
        if key in kit and (key == "logo" or Path(kit[key]).suffix.lower() in _FONT_SUFFIXES):
            kit[key] = (BRAND_FILE.parent / kit[key]).resolve()
            if not kit[key].is_file():
                raise HyperFramesError(f"the brand kit's {key}, {kit[key]}, is not there")
    return kit


def brand() -> dict:
    """The creator's brand kit over Frameflow's own look, its font file and logo as absolute Paths."""
    return {**BRAND, **brand_set()}


@contextlib.contextmanager
def kit_file(path: Path | None):
    """Use this brand kit, a project's own, instead of brand/ for the block; with None, brand/ as always."""
    global BRAND_FILE
    if path is None:
        yield
        return
    before, BRAND_FILE = BRAND_FILE, path
    try:
        yield
    finally:
        BRAND_FILE = before


def _npx() -> str:
    found = shutil.which("npx")
    if not found:
        raise HyperFramesError("HyperFrames needs Node.js (npx); install Node.js 22 or newer")
    return found


def render(composition: Path, out: Path, fps: float) -> Path:
    """Render a HyperFrames project folder to a transparent .mov."""
    out.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [_npx(), "-y", f"hyperframes@{VERSION}", "render", str(composition), "--format", "mov",
         "--fps", _rate(fps), "--output", str(out.resolve()), "--quiet"],
        capture_output=True, text=True, errors="replace", timeout=3600,
    )
    if result.returncode != 0 or not out.exists():
        raise HyperFramesError(f"HyperFrames could not render {composition}: "
                               f"{(result.stderr or result.stdout)[-2000:]}")
    return out


def _digest(folder: Path, extra: str) -> str:
    h = hashlib.sha256(extra.encode())
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(f.relative_to(folder).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def render_clip(clip: dict, project: dict, folder: Path) -> Path:
    """The rendered file for one composition clip, rendering it if not cached."""
    composition = (clip.get("generator_params") or {}).get("composition")
    if not composition:
        raise HyperFramesError(f"clip {clip['id']!r} has no composition; HyperFrames renders only compositions, "
                               f"and text is a `type` clip, drawn by the type library")
    source = Path(composition)
    if not (source / "index.html").exists():
        raise HyperFramesError(f"clip {clip['id']!r}: {source} has no index.html")
    return render_cached(source, folder, project["fps"])


def render_cached(composition: Path, folder: Path, fps: float) -> Path:
    """A composition rendered into the project's graphics/ folder, unless it already is."""
    out = folder / GRAPHICS_DIR / f"{_digest(composition, f'{VERSION}|{fps}')}.mov"
    return out if out.exists() else render(composition, out, fps)


def overlay(composition: Path, folder: Path, duration: float, data: dict) -> Path:
    """A copy of a composition drawn over a whole video, in the project's graphics/ folder: every
    data-duration in its index.html set to the video's length (HyperFrames reads the length from the
    page, not from its script), and window.FRAMEFLOW, its length and `data`, in frameflow.js beside it."""
    length = round(duration, 6)
    page = re.sub(r'data-duration="[^"]*"', f'data-duration="{length}"',
                  (composition / "index.html").read_text(encoding="utf-8"))
    script = f"window.FRAMEFLOW = {json.dumps({'duration': length, **data})};\n"
    copy = folder / GRAPHICS_DIR / "overlay" / _digest(composition, page + script)
    if not copy.exists():
        shutil.copytree(composition, copy)
        (copy / "index.html").write_text(page, encoding="utf-8")
        (copy / "frameflow.js").write_text(script, encoding="utf-8")
    return copy


def render_generated(ir: dict, folder: Path) -> dict:
    """Give every HyperFrames clip with no source its rendered file. Changes `ir` in place."""
    for track in ir["tracks"]:
        for clip in track["clips"]:
            if clip.get("generator") == "hyperframes" and "source" not in clip:
                clip["source"] = render_clip(clip, ir["project"], folder).resolve().as_posix()
                clip["source_in"] = 0.0
                clip["source_out"] = clip["timeline_duration"]
    return ir
