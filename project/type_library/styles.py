"""Named type styles: the library's, a project's own, and the creator's brand kit applied over one."""
import copy
import json
from pathlib import Path

from .. import projects
from ..validate import ValidationError, validate
from . import LIBRARY_DIR, TypeLibraryError, catalog

DEFAULT = "frameflow"
KINDS = ("title", "caption", "card", "words")


def _read(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        validate(found, "type_styles")
    except (OSError, json.JSONDecodeError, ValidationError) as e:
        raise TypeLibraryError(f"the type styles in {path} need fixing: {e}") from e
    return found


def load(slug: str | None) -> dict[str, dict]:
    """The library's styles, plus the project's own from projects/<slug>/type.json when it has them."""
    found = _read(LIBRARY_DIR / "styles.json")
    own = projects.PROJECTS_DIR / slug / "type.json" if slug else None
    if own is not None and own.is_file():
        mine = _read(own)
        for name in mine:
            if name in found:
                raise TypeLibraryError(f"the style {name!r} in {own} reuses the library's name; give it another")
        found.update(mine)
    return found


def video_slug(folder: Path) -> str | None:
    """The project a video folder belongs to, from its inputs.json (produce.INPUTS_FILE; importing it would be circular)."""
    path = Path(folder) / "inputs.json"
    return json.loads(path.read_text(encoding="utf-8")).get("project") if path.is_file() else None


def _face(setting: dict, font) -> dict:
    if isinstance(font, Path):
        return {"file": font}
    family = next((f for f in catalog.load()["families"] if f.lower() == font.lower()), None)
    if family:
        return {"family": family, "weight": setting["face"]["weight"], "italic": setting["face"].get("italic", False)}
    return {"installed": font}


def resolve(name: str, slug: str | None, kit: dict) -> dict:
    """The style with the kit applied over it; a new dict, the loaded styles untouched."""
    known = load(slug)
    if name not in known:
        raise TypeLibraryError(f"there is no type style {name!r}; the known ones are {', '.join(sorted(known))}")
    style = copy.deepcopy(known[name])
    kit = {k: v for k, v in kit.items() if v is not None}
    for kind in KINDS:
        setting = style[kind]
        if "font" in kit:
            setting["face"] = _face(setting, kit["font"])
        if "text" in kit:
            setting["colour"] = kit["text"]
        if "accent" in kit:
            setting["accent"] = kit["accent"]
        if "background" in kit:
            setting["plate"]["colour"] = kit["background"]
    if "uppercase_captions" in kit:
        style["words"]["case"] = "upper" if kit["uppercase_captions"] else "as_written"
    style["title"]["screen"] = kit.get("background")
    style["title"]["logo"] = kit.get("logo")
    return style
