"""Transitions: an open-source collection of them, and each one made as a short clip laid over its cut."""
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LIBRARY_DIR = REPO_ROOT / "library" / "transitions"


class TransitionError(Exception):
    """A refusal from the transition library, or a transition that could not be made."""
