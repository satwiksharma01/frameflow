"""One transition drawn: every frame between two runs of frames, as a short silent clip.

The styles are drawn on the graphics card, by a process of their own: a driver that crashes or a creator's file that
never finishes ends that process, not the build. Without a card, or when that goes wrong, FFmpeg's own `xfade` makes
the style's simple stand-in.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from project import render
from project.compile_mlt import fps_to_fraction

from . import REPO_ROOT, library

NO_CARD = "no graphics card"
SECONDS_ALLOWED = 60
_NO_CARD_EXIT = 3
_no_card = False        # once a child has found none, no other is started to look again
_slow: dict[str, str] = {}      # each shader that ran out of time in this build, and what was said of it


def movie(before: Path, after: Path, entry: dict, size: tuple[int, int], fps: float, count: int, out: Path) -> str | None:
    """Write the clip `out` from two raw RGBA files of `count` frames each, the scene before and the scene after. Its
    first frame is the first of `before`, its last the last of `after`. None when the style was drawn, or why
    its stand-in was made instead."""
    global _no_card
    num, den = fps_to_fraction(fps)
    raw = ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{size[0]}x{size[1]}", "-r", f"{num}/{den}", "-i"]
    part = out.with_suffix(".part.mp4")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            drawn = Path(tmp) / "drawn.rgba"
            why = NO_CARD if _no_card else _slow.get(entry["glsl"]) or _child(before, after, entry, size, count, drawn)
            _no_card = why == NO_CARD
            made = ([*raw, str(drawn)] if why is None else
                    [*raw, str(before), *raw, str(after), "-filter_complex",
                     f"xfade=transition={entry['fallback']}:duration={(count - 1) * den / num:.6f}:offset=0"])
            render._run([*made, "-frames:v", str(count), "-c:v", "libx264", "-preset", "medium", "-crf", "12",
                         "-pix_fmt", "yuv420p", str(part)])
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    return why


def _child(before: Path, after: Path, entry: dict, size: tuple[int, int], count: int, out: Path) -> str | None:
    """Have a process of its own draw the frames to `out`; None when it did, or why not in one line."""
    job = out.with_suffix(".json")
    job.write_text(json.dumps({"before": str(before), "after": str(after), "size": size, "count": count, "out": str(out),
                               "shader": library.convert(entry["glsl"], entry.get("params"))}), encoding="utf-8")
    try:
        done = subprocess.run([sys.executable, "-m", "project.transitions", "draw", str(job)], cwd=REPO_ROOT,
                              capture_output=True, encoding="utf-8", errors="replace", timeout=SECONDS_ALLOWED)
    except subprocess.TimeoutExpired:
        _slow[entry["glsl"]] = f"it took longer than {SECONDS_ALLOWED} s to draw"
        return _slow[entry["glsl"]]
    except OSError as e:
        return str(e)
    if done.returncode == _NO_CARD_EXIT:
        return NO_CARD
    if done.returncode:
        return (done.stderr.strip().splitlines() or [f"the drawing stopped with {done.returncode}"])[-1]
    return None


def child(job: Path) -> None:
    """The process that draws: every frame of the job, or an exit saying why not."""
    try:
        import glfw
        ready = glfw.init()
    except ImportError:
        ready = False
    if not ready:
        sys.exit(_NO_CARD_EXIT)
    import skia
    glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
    window = glfw.create_window(16, 16, "Frameflow", None, None)
    if not window:
        sys.exit(_NO_CARD_EXIT)
    glfw.make_context_current(window)
    card = skia.GrDirectContext.MakeGL()
    if card is None:
        sys.exit(_NO_CARD_EXIT)
    doc = json.loads(job.read_text(encoding="utf-8"))
    (width, height), count = doc["size"], doc["count"]
    try:
        effect = skia.RuntimeEffect.MakeForShader(doc["shader"])
    except RuntimeError as e:
        sys.exit("its shader does not work: " + " ".join(str(e).split())[:200])
    # makeShader with its children passed in crashed Python (skia-python 138); the builder does not.
    builder = skia.RuntimeEffectBuilder(effect)
    builder.setUniform("ratio", width / height)
    builder.setUniform("_size", [float(width), float(height)])
    surface = skia.Surface.MakeRenderTarget(card, skia.Budgeted.kNo, skia.ImageInfo.Make(
        width, height, skia.kRGBA_8888_ColorType, skia.kPremul_AlphaType))
    sides = {name: np.memmap(doc[key], np.uint8, "r", shape=(count, height, width, 4))
             for name, key in (("_from", "before"), ("_to", "after"))}
    clamp, smooth = skia.TileMode.kClamp, skia.SamplingOptions(skia.FilterMode.kLinear)
    with open(doc["out"], "wb") as out:
        for k in range(count):
            builder.setUniform("progress", k / (count - 1))
            for name, frames in sides.items():
                picture = skia.Image.fromarray(np.array(frames[k]), colorType=skia.kRGBA_8888_ColorType)
                builder.setChild(name, picture.makeShader(clamp, clamp, smooth))
            surface.getCanvas().drawPaint(skia.Paint(Shader=builder.makeShader()))
            out.write(surface.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType).tobytes())
