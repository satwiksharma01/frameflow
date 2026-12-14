"""Faces: a style's face as a font file (shipped, cached or downloaded), and the chain a text needs."""
import functools
import hashlib
import re
import unicodedata
from pathlib import Path

import fontTools.unicodedata as ftu
import skia

from . import LIBRARY_DIR, TypeLibraryError, catalog
from ..transcribe import TranscriptionError, _download

CACHE_DIR = Path.home() / ".cache" / "frameflow" / "fonts"
SCRIPT_FACES = {"Hani": "Noto Sans SC", "Hira": "Noto Sans JP", "Kana": "Noto Sans JP", "Hang": "Noto Sans KR"}
SYMBOL_FACES = ("Noto Sans Symbols", "Noto Sans Symbols 2", "Noto Sans Math", "Noto Color Emoji")
EMOJI_BLOCKS = {"Emoticons", "Miscellaneous Symbols and Pictographs", "Supplemental Symbols and Pictographs",
                "Transport and Map Symbols", "Symbols and Pictographs Extended-A"}
# Default-ignorable code points that are not format characters, the variation selectors among them: they draw
# as nothing, so they need no face of their own.
IGNORABLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u3164\ufe00-\ufe0f\uffa0"
                       "\ufff0-\ufff8\U000e0000-\U000e0fff]")


def _pick(family: dict, weight: int, italic: bool) -> dict:
    files = [f for f in family["files"] if f["style"] == ("italic" if italic else "normal")] or family["files"]
    lo, hi = family["axes"].get("wght", (None, None))
    if lo is not None and lo <= weight <= hi:
        return files[0]
    return min(files, key=lambda f: abs(f["weight"] - weight))


def _fetch(entry: dict, dest: Path, face: str) -> None:
    try:
        _download(entry["url"], dest, entry["sha256"])
    except (TranscriptionError, OSError) as e:
        dest.with_name(dest.name + ".part").unlink(missing_ok=True)
        raise TypeLibraryError(f"face {face!r} is not downloaded and could not be fetched: {e}") from e


def face_file(family: str, weight: int = 400, italic: bool = False) -> Path:
    found = catalog.load()["families"].get(family)
    if found is None:
        raise TypeLibraryError(f"face {family!r} is not in the catalog; only catalog families are drawn")
    entry = _pick(found, weight, italic)
    folder = found["path"].rsplit("/", 1)[-1]
    for root in (LIBRARY_DIR / "fonts", CACHE_DIR):
        if (root / folder / entry["name"]).is_file():
            return root / folder / entry["name"]
    dest = CACHE_DIR / folder
    # The licence goes first, so a font in the cache always has its licence beside it.
    if not (dest / found["licence_file"]["name"]).is_file():
        _fetch(found["licence_file"], dest / found["licence_file"]["name"], family)
    _fetch(entry, dest / entry["name"], family)
    return dest / entry["name"]


@functools.lru_cache(maxsize=None)
def _digest(path: Path, mtime_ns: int) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def file_digest(path: Path) -> str:
    return _digest(Path(path), Path(path).stat().st_mtime_ns)


def _installed(name: str):
    found = skia.FontMgr().matchFamilyStyle(name, skia.FontStyle())
    if found is None or found.getFamilyName().lower() != name.lower():
        raise TypeLibraryError(f"face {name!r} is not a file, not a catalog family and not installed")
    return found


def _kit_file(path: Path) -> Path:
    if skia.Typeface.MakeFromFile(str(path)) is not None:
        return path
    if path.suffix.lower() in (".woff", ".woff2"):
        out = CACHE_DIR / "kit" / f"{file_digest(path)}.ttf"
        if not out.is_file():
            try:
                from fontTools.ttLib import TTFont
                font = TTFont(path)
                font.flavor = None
                out.parent.mkdir(parents=True, exist_ok=True)
                font.save(out)
            except Exception as e:
                out.unlink(missing_ok=True)
                raise TypeLibraryError(f"font {path.name!r} could not be converted ({e}); use a .ttf or .otf") from e
        return out
    raise TypeLibraryError(f"font {path.name!r} could not be loaded; use a .ttf or .otf")


def resolve_face(face: dict) -> Path | str:
    if "file" in face:
        path = Path(face["file"])
        if not path.is_file():
            raise TypeLibraryError(f"font file {path} does not exist")
        return _kit_file(path)
    if "family" in face:
        return face_file(face["family"], face.get("weight", 400), face.get("italic", False))
    _installed(face["installed"])
    return face["installed"]


@functools.lru_cache(maxsize=None)
def _typeface_of(face: Path | str, mtime_ns: int):
    return _installed(face) if isinstance(face, str) else skia.Typeface.MakeFromFile(str(face))


def _typeface(face: Path | str):
    return _typeface_of(face, 0 if isinstance(face, str) else Path(face).stat().st_mtime_ns)


def _covers(face: Path | str, ch: str) -> bool:
    return _typeface(face).unicharsToGlyphs([ord(ch)])[0] != 0


def _candidates(ch: str, emoji: bool = False) -> list[str]:
    script = ftu.script(ch)
    names = [SCRIPT_FACES.get(script) or f"Noto Sans {ftu.script_name(script)}", "Noto Sans"]
    symbols = list(SYMBOL_FACES)
    if emoji or ftu.block(ch) in EMOJI_BLOCKS:
        symbols.insert(0, symbols.pop())
    return names + symbols


def chain(text: str, face: Path | str) -> list[Path | str]:
    faces = [face]
    known = catalog.load()["families"]
    emoji = {ch for ch, after in zip(text, text[1:]) if after == "\ufe0f"}     # asked to be drawn as emoji
    for ch in dict.fromkeys(text):
        if (ch.isspace() or unicodedata.category(ch) == "Cf" or IGNORABLE.match(ch)
                or any(_covers(f, ch) for f in faces)):
            continue
        tried = []
        for name in _candidates(ch, ch in emoji):
            if name not in known:
                continue
            tried.append(name)
            try:
                path = face_file(name)
            except TypeLibraryError as e:
                raise TypeLibraryError(f"{e} (needed for U+{ord(ch):04X} in {text!r})") from e
            if _covers(path, ch):
                faces.append(path)
                break
        else:
            raise TypeLibraryError(f"no face covers U+{ord(ch):04X} in {text!r}; tried {', '.join(tried) or 'none'}")
    return faces


def drawable(text: str, faces: list[Path | str]) -> str:
    """The text without the default-ignorable code points none of `faces` maps. They draw as nothing, and PicTex,
    finding no face with every code point of a cluster, such as a heart and its emoji selector, would take one
    from the machine."""
    return "".join(ch for ch in text if not IGNORABLE.match(ch) or any(_covers(f, ch) for f in faces))
