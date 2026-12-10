"""A small video of a build, picture and sound, for the app to play.

Frameflow's own renderer (render.py) draws it from the build's IR, so what
plays in the app is what the checks looked at and listened to, at 540 px on its
shorter side.
"""
from pathlib import Path

from project.render import RenderError, video

SHORT_SIDE = 540


class PreviewError(Exception):
    pass


def size(width: int, height: int) -> tuple[int, int]:
    """The preview's width and height: SHORT_SIDE on the shorter side, the other in proportion, both even."""
    scale = SHORT_SIDE / min(width, height)
    return round(width * scale / 2) * 2, round(height * scale / 2) * 2


def render(ir: dict, out: Path | str, width: int, height: int) -> Path:
    """Render `ir` to `out` at width x height, whole or not at all."""
    try:
        return video(ir, Path(out).resolve(), (width, height))
    except (RenderError, OSError) as e:     # OSError: Windows will not replace a file the app is playing
        raise PreviewError(f"Frameflow could not render the preview: {e}") from e
