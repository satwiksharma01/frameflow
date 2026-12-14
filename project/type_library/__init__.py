"""Frameflow's type library: styles, faces and the renderer that draws text."""
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LIBRARY_DIR = REPO_ROOT / "library" / "type"


class TypeLibraryError(Exception):
    """A refusal from the type library, naming the style, the face and the text where they apply."""
