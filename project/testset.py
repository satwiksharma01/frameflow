"""The test set: ten fixed prompts, run the way the app makes a video, and a summary set beside the last run's.

    python -m project.testset run [--only ID ...]     the prompts in testset.json, with the thinker the
                                                      environment names, into output/testset/<run>/
    python -m project.testset summary [RUN]           write a run's summary.md again, keeping its ratings

A run spends the thinker's usage and, with an agent, probably takes an hour or more, so it runs only when Satwik
starts it or OKs it. Each prompt's material is public domain or CC0, fetched on first use into
output/testset/material/ and checked against its sha256; none of it is committed.
"""
import json
import re
import urllib.parse
from pathlib import Path

from project.transcribe import REPO_ROOT, _download

SET_FILE = Path(__file__).with_name("testset.json")
RUNS = REPO_ROOT / "output" / "testset"
MATERIAL = RUNS / "material"

MODES = ("stop", "show", "persuade", "teach", "tell")
FORMATS = ("reel", "youtube", "pitch", "product-ad")
ROLES = ("footage", "asset", "music")
SHAPES = ("9:16", "16:9", "1:1")


class TestsetError(Exception):
    """One plain line for Satwik to read."""


def load() -> list[dict]:
    """The prompts of testset.json."""
    return json.loads(SET_FILE.read_text(encoding="utf-8"))["prompts"]


def _file_name(url: str) -> str:
    return urllib.parse.unquote(urllib.parse.urlparse(url).path.rsplit("/", 1)[-1])


def check_set(prompts: list[dict]) -> list[str]:
    """What is wrong with the set, one plain line each; none when it is sound."""
    problems, seen = [], set()
    for prompt in prompts:
        id = prompt.get("id", "")
        if not re.fullmatch(r"[a-z0-9-]+", id):
            problems.append(f"{id!r}: an id is lowercase letters, digits and dashes")
        elif id in seen:
            problems.append(f"{id} is used twice")
        seen.add(id)
        for field, allowed in (("shape", SHAPES), ("mode", MODES), ("format", FORMATS)):
            if prompt.get(field) not in allowed:
                problems.append(f"{id}: its {field}, {prompt.get(field)!r}, is not one of {', '.join(allowed)}")
        for n, file in enumerate(prompt.get("material", []), start=1):
            where = f"{id}, file {n}"
            if file.get("role") not in ROLES:
                problems.append(f"{where}: its role, {file.get('role')!r}, is not one of {', '.join(ROLES)}")
            for field in ("url", "licence"):
                if not str(file.get(field, "")).startswith("https://"):
                    problems.append(f"{where}: its {field} is not an https:// address")
            if not re.fullmatch(r"[0-9a-f]{64}", str(file.get("sha256", ""))):
                problems.append(f"{where}: its sha256 is not 64 lowercase hex characters")
            if not _file_name(str(file.get("url", ""))):
                problems.append(f"{where}: its url does not end in a file name")
            if not str(file.get("credit", "")).strip():
                problems.append(f"{where}: it has no credit")
    problems += [f"no prompt's mode is {mode}" for mode in MODES if all(p.get("mode") != mode for p in prompts)]
    problems += [f"no prompt's format is {fmt}" for fmt in FORMATS if all(p.get("format") != fmt for p in prompts)]
    return problems


def fetch(entry: dict) -> Path:
    """A material file: downloaded on first use, kept only if its sha256 matches, then used as it is."""
    dest = MATERIAL / entry["sha256"][:12] / _file_name(entry["url"])
    return dest if dest.is_file() else _download(entry["url"], dest, entry["sha256"])
