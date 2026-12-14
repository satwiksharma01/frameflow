"""The catalog of every OFL and Apache family in google/fonts at one pinned commit."""
import csv
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote

from . import LIBRARY_DIR

CATALOG_PATH = LIBRARY_DIR / "catalog.json"
KINDS = {"SANS_SERIF": "sans", "SERIF": "serif", "DISPLAY": "display",
         "HANDWRITING": "handwriting", "MONOSPACE": "mono"}
LICENCES = {"ofl": "OFL-1.1", "apache": "Apache-2.0"}
LICENCE_FILES = ("OFL.txt", "LICENSE.txt")
_TOKEN = re.compile(r'\s*(?:(\})|([A-Za-z_]\w*)\s*(:|\{)\s*|)')
_VALUE = re.compile(r'"((?:[^"\\]|\\.)*)"|([^\s}]+)')
_cache: dict | None = None


def _number(text: str):
    try:
        return int(text)
    except ValueError:
        return float(text)


def read_metadata(text: str) -> dict[str, list]:
    """Parse a protobuf text file: every key maps to the list of its values."""
    stack: list[dict] = [{}]
    pos = 0
    while True:
        m = _TOKEN.match(text, pos)
        if not (m.group(1) or m.group(2)):
            break
        pos = m.end()
        if m.group(1):
            stack.pop()
        elif m.group(3) == "{":
            block: dict = {}
            stack[-1].setdefault(m.group(2), []).append(block)
            stack.append(block)
        else:
            v = _VALUE.match(text, pos)
            pos = v.end()
            if v.group(1) is not None:
                value = re.sub(r'\\(.)', r'\1', v.group(1))
            else:
                try:
                    value = _number(v.group(2))
                except ValueError:
                    value = v.group(2)
            stack[-1].setdefault(m.group(2), []).append(value)
    return stack[0]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tags(checkout: Path) -> dict[str, dict[str, float]]:
    tags: dict[str, dict[str, float]] = {}
    with open(checkout / "tags" / "all" / "families.csv", newline="", encoding="utf-8") as f:
        for row in csv.reader(f):
            tag = next((c for c in row[1:] if c.startswith("/")), None)
            if tag:
                found = tags.setdefault(row[0], {})
                found[tag] = max(found.get(tag, 0), float(row[-1]))
    return tags


def _num(x):
    return int(x) if float(x).is_integer() else x


def build(checkout: Path, commit: str) -> dict:
    checkout = Path(checkout)
    tags = _tags(checkout)
    base = f"https://raw.githubusercontent.com/google/fonts/{commit}"
    families = {}
    for top, licence in LICENCES.items():
        for meta in sorted((checkout / top).glob("*/METADATA.pb")):
            folder, data = meta.parent, read_metadata(meta.read_text(encoding="utf-8"))
            name = data["name"][0]
            path = f"{top}/{folder.name}"

            def entry(file_name: str) -> dict:
                return {"name": file_name, "url": f"{base}/{path}/{quote(file_name)}",
                        "sha256": _digest(folder / file_name)}

            licence_name = next((n for n in LICENCE_FILES if (folder / n).is_file()), None)
            if licence_name is None:  # a face never travels without its licence file
                continue
            families[name] = {
                "path": path,
                "kind": KINDS[data["category"][0]],
                "licence": licence,
                "tags": tags.get(name, {}),
                "scripts": sorted(set(data.get("subsets", [])) - {"menu"}),
                "axes": {a["tag"][0]: [_num(a["min_value"][0]), _num(a["max_value"][0])]
                         for a in data.get("axes", [])},
                "files": [{"name": f["filename"][0], "style": f["style"][0], "weight": f["weight"][0],
                           **{k: v for k, v in entry(f["filename"][0]).items() if k != "name"}}
                          for f in data["fonts"]],
                "licence_file": entry(licence_name),
            }
    return {"commit": commit, "families": families}


def write(cat: dict, dest: Path = CATALOG_PATH) -> None:
    lines = [f'  {json.dumps(n)}: {json.dumps(f, ensure_ascii=False)}' for n, f in cat["families"].items()]
    text = '{"commit": %s, "families": {\n%s\n}}\n' % (json.dumps(cat["commit"]), ",\n".join(lines))
    Path(dest).write_bytes(text.encode("utf-8"))


def load() -> dict:
    global _cache
    if _cache is None:
        _cache = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return _cache


def find(cat: dict, tags: list[str] = (), kind: str | None = None, script: str | None = None) -> list[str]:
    """Family names, best first: the sum of the weights of tags containing any asked tag."""
    wanted = [t.lower() for t in tags]
    scored = []
    for name, fam in cat["families"].items():
        if (kind and fam["kind"] != kind) or (script and script not in fam["scripts"]):
            continue
        score = sum(w for t, w in fam["tags"].items() if any(q in t.lower() for q in wanted))
        scored.append((-score, name))
    return [n for _, n in sorted(scored)]
