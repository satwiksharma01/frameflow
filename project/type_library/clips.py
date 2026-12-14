"""Titles, scene captions, cards and labels: every `type` clip without a file, drawn into one."""
from pathlib import Path

from .. import hyperframes
from . import TypeLibraryError, draw, styles

SETTINGS = {"title": "title", "lower": "caption", "lower_third": "card", "product": "card"}   # a layout's setting


def render_generated(ir: dict, folder: Path) -> dict:
    """Give every `type` clip with no source its drawn file, in its style (frameflow without one) with the creator's
    brand kit over it. Changes `ir` in place, as hyperframes.render_generated does."""
    project = ir["project"]
    slug, kit = styles.video_slug(folder), hyperframes.brand_set()
    for track in ir["tracks"]:
        for clip in track["clips"]:
            if clip.get("generator") != "type" or "source" in clip:
                continue
            params = clip.get("generator_params") or {}
            layout = params.get("layout", "lower")
            if not clip.get("text"):
                raise TypeLibraryError(f"clip {clip['id']!r} has no text to draw")
            if layout not in SETTINGS:
                raise TypeLibraryError(f"clip {clip['id']!r} has the layout {layout!r}; "
                                       f"a layout is one of {', '.join(SETTINGS)}")
            name = clip.get("style", styles.DEFAULT)
            setting = styles.resolve(name, slug, kit)[SETTINGS[layout]]
            try:
                movie = draw.card_movie(clip["text"], setting, layout, project["width"], project["height"],
                                        project["fps"], clip["timeline_duration"], folder,
                                        **{k: params[k] for k in ("place", "size", "subtitle", "price") if k in params})
            except TypeLibraryError as e:
                raise TypeLibraryError(f"style {name!r}, {clip['text']!r}: {e}") from e
            clip["source"] = movie.resolve().as_posix()
            clip["source_in"] = 0.0
            clip["source_out"] = clip["timeline_duration"]
    return ir
