"""Each video's run record: `run.jsonl` in its folder, one JSON line per event, appended as it happens.

A job (one `app_think` or `produce` command, or one step of the test set) opens the record of its folder, and
while it is open the `==>` printers, the thinkers and the build add their lines to it. With no job open, every
function here does nothing, so library calls, tests and the app's long-running api write nothing. Nothing
reads the record during a build: a build is made from the storyboard and the brief alone.
"""
import json
import subprocess
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

RECORD_FILE = "run.jsonl"
REPO_ROOT = Path(__file__).resolve().parent.parent


class _Record:
    def __init__(self, folder: Path):
        self.folder = folder
        self.waiting: list[str] = []    # kept until the folder exists: a job may be the one that makes it

    def write(self, kind: str, **fields) -> None:
        stamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
        self.waiting.append(json.dumps({"at": stamp, "event": kind, **fields}, ensure_ascii=False))
        if self.folder.is_dir():
            with open(self.folder / RECORD_FILE, "a", encoding="utf-8", newline="\n") as f:
                f.write("".join(line + "\n" for line in self.waiting))
            self.waiting.clear()


_open: _Record | None = None


@contextmanager
def job(folder: Path, name: str, thinker: str | None = None, secret: str | None = None):
    """One job in `folder`'s record: its begin, every line written while it runs, and its end, however it ends.
    A failing job's end holds its error as one line, without `secret`, and the error is raised again."""
    global _open
    before, _open = _open, _Record(Path(folder))
    try:
        _open.write("begin", job=name, frameflow=frameflow(), **({"thinker": thinker} if thinker else {}))
        try:
            yield
        except Exception as e:
            from project.thinkers import _line, redact    # here, not at the top: thinkers imports this module
            _open.write("end", ok=False, error=_line(redact(str(e) or type(e).__name__, secret)))
            raise
        _open.write("end", ok=True)
    finally:
        _open = before


def mark(name: str) -> None:
    """A `==>` line's words, as a step in the open record."""
    event("step", name=name)


def event(kind: str, **fields) -> None:
    """A line in the open record; nothing when no job is open."""
    if _open is not None:
        _open.write(kind, **fields)


def read(folder: Path) -> list[dict]:
    """The record's lines. A line that is not a JSON object, such as the last one a crash cut off, is skipped."""
    path = Path(folder) / RECORD_FILE
    if not path.is_file():
        return []
    lines = []
    for text in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            line = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(line, dict):
            lines.append(line)
    return lines


def frameflow() -> dict | None:
    """Which Frameflow is running: its commit, and whether project/ or creative/ holds work not committed.
    None without git, or outside a repository."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, encoding="utf-8",
                              errors="replace", check=True, timeout=30).stdout
    try:
        return {"commit": git("rev-parse", "--short", "HEAD").strip(),
                "changed": bool(git("status", "--porcelain", "--", "project", "creative").strip())}
    except (OSError, subprocess.SubprocessError):
        return None
