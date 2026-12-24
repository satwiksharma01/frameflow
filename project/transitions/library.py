"""The transitions there are: a set checked by eye, the rest of the gl-transitions collection, and a creator's own.

Each is a GLSL file as https://gl-transitions.com has them: a function `transition(uv)` that gives a pixel from
`getFromColor`, `getToColor` and `progress`. `convert` puts one in the language Skia draws.
"""
import json
import re
from pathlib import Path

from project import projects

from . import LIBRARY_DIR, TransitionError

SHADERS = LIBRARY_DIR / "shaders"
_BEFORE = """uniform shader _from; uniform shader _to; uniform float progress; uniform float ratio; uniform float2 _size;
vec4 getFromColor(vec2 u){ return _from.eval(float2(clamp(u.x,0.,1.),1.-clamp(u.y,0.,1.))*_size); }
vec4 getToColor(vec2 u){ return _to.eval(float2(clamp(u.x,0.,1.),1.-clamp(u.y,0.,1.))*_size); }
"""
_AFTER = "\nhalf4 main(float2 p){ float2 u=p/_size; u.y=1.-u.y; return half4(half3(transition(u).rgb),1); }\n"
# A uniform with its default beside it, in the three ways the collection writes one.
_UNIFORM = re.compile(r"uniform\s+(\w+)\s+(\w+)\s*(?:;\s*//\s*=\s*([^;\n]+);?[^\n]*|/\*\s*=\s*([^*]+)\*/\s*;"
                      r"|;\s*/\*\s*=\s*([^*]+)\*/)")


def load(slug: str | None = None) -> dict[str, dict]:
    """The checked set, plus the creator's own files in projects/<slug>/transitions/."""
    found = json.loads((LIBRARY_DIR / "catalog.json").read_text(encoding="utf-8"))["styles"]
    for path in sorted((projects.PROJECTS_DIR / slug / "transitions").glob("*.glsl")) if slug else []:
        if path.stem in found:
            raise TransitionError(f"the transition {path.stem!r} in {path.parent} reuses the library's name; "
                                  f"give it another")
        found[path.stem] = {"file": path.as_posix(), "group": "own", "seconds": 0.5, "fallback": "fade",
                            "description": "The creator's own", "tags": []}
    return found


def find(name: str, slug: str | None = None) -> dict | None:
    """The transition of that name with its GLSL: one from `load`, or any file of the collection by its own name."""
    entry = load(slug).get(name)
    if entry is None and name in {path.stem for path in SHADERS.glob("*.glsl")}:
        entry = {"shader": name, "group": "collection", "seconds": 0.5, "fallback": "fade",
                 "description": "From the collection, not checked by eye", "tags": []}
    if entry is None:
        return None
    path = Path(entry["file"]) if "file" in entry else SHADERS / f"{entry['shader']}.glsl"
    return {**entry, "glsl": path.read_text(encoding="utf-8", errors="replace")}


def styled(entry: dict) -> bool:
    """Whether it draws the eye, unlike a crossfade, a dip or a blur."""
    return entry["group"] != "simple"


def convert(glsl: str, params: dict[str, str] | None = None) -> str:
    """The GLSL in Skia's language, each setting fixed at its default, or at `params`' value for it."""
    params = params or {}
    text = re.sub(r"^\s*#(if|ifdef|ifndef|else|endif|extension|version|undef)\b.*$", "", glsl, flags=re.M)
    text = re.sub(r"^\s*precision\s+\w+\s+\w+\s*;", "", text, flags=re.M)
    for name, value in re.findall(r"^\s*#define\s+(\w+)\s+([^\n/]+)", text, re.M):
        text = re.sub(rf"^\s*#define\s+{name}\s+[^\n]*", "", text, flags=re.M)
        text = re.sub(rf"\b{name}\b", lambda _, value=value: f"({value.strip()})", text)
    text = _UNIFORM.sub(lambda m: f"const {m[1]} {m[2]} = "
                                  f"{m[1]}({params.get(m[2], (m[3] or m[4] or m[5]).strip())});", text)
    return _BEFORE + text + _AFTER
