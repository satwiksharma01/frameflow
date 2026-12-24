"""The test set: ten fixed prompts, run the way the app makes a video, and a summary set beside the last run's.

    python -m project.testset run [--only ID ...]     the prompts in testset.json, with the thinker the
                                                      environment names, into output/testset/<run>/
    python -m project.testset summary [RUN]           write a run's summary.md again, keeping its ratings

A run spends the thinker's usage and, with an agent, probably takes an hour or more, so it runs only when Satwik
starts it or OKs it. Each prompt's material is public domain or CC0, fetched on first use into
output/testset/material/ and checked against its sha256; none of it is committed.
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Mapping, Sequence

from project import app_think, first_cut, produce, run_record
from project.media import _find_tool
from project.thinkers import Thinker, _line, label, redact, thinker_from_env
from project.transcribe import REPO_ROOT, _download
from project.validate import load_schema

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
            excerpt = file.get("excerpt", [0, 1])
            if not (isinstance(excerpt, list) and len(excerpt) == 2
                    and all(isinstance(t, (int, float)) for t in excerpt) and 0 <= excerpt[0] < excerpt[1]):
                problems.append(f"{where}: its excerpt is not [start, end] in seconds, the start first")
    problems += [f"no prompt's mode is {mode}" for mode in MODES if all(p.get("mode") != mode for p in prompts)]
    problems += [f"no prompt's format is {fmt}" for fmt in FORMATS if all(p.get("format") != fmt for p in prompts)]
    return problems


def fetch(entry: dict) -> Path:
    """A material file: downloaded on first use, kept only if its sha256 matches, then used as it is, or cut once
    to its excerpt where the entry names one (a stream copy, so it starts at the key frame before its start)."""
    dest = MATERIAL / entry["sha256"][:12] / _file_name(entry["url"])
    if not dest.is_file():
        _download(entry["url"], dest, entry["sha256"])
    if "excerpt" not in entry:
        return dest
    start, end = entry["excerpt"]
    cut = dest.with_name(f"{dest.stem}-{start:g}-{end:g}s{dest.suffix}")
    if not cut.is_file():
        part = cut.with_name("part-" + cut.name)        # keeps the suffix FFmpeg reads the container from
        subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{start:g}", "-i", str(dest),
                        "-t", f"{end - start:g}", "-c", "copy", str(part)], check=True, timeout=600)
        part.replace(cut)
    return cut


def _seconds(start: dict, end: dict) -> float:
    return (datetime.fromisoformat(end["at"]) - datetime.fromisoformat(start["at"])).total_seconds()


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


_CROSSED = ("styled", "simple", "moves", "fallbacks")       # the checks event's `transitions`, 0 from before them


def counts(folder: Path) -> dict:
    """One test video, counted from its run record and the plan and look beside it."""
    lines = run_record.read(folder)
    answers = [line for line in lines if line.get("event") == "answer"]
    checks = next((line for line in reversed(lines) if line.get("event") == "checks"), None)
    removed = next((line["removed"] for line in reversed(lines) if line.get("event") == "questions"), [])
    picture, joins = (checks or {}).get("picture") or {}, (checks or {}).get("joins")
    if checks is None or (joins is not None and "suspect" not in joins):
        suspect = None                                  # not checked: no build yet, or the check was skipped
    else:
        suspect = len(joins["suspect"]) if joins else 0     # null: nothing was recorded, so no join can clip a word
    last = lines[-1] if lines else {}
    if last.get("event") != "end":
        stopped = "it stopped before its job ended"
    else:
        stopped = None if last.get("ok") else last.get("error")
    building, job = 0.0, None
    for line in lines:
        if line.get("event") == "begin":
            job = line if line.get("job") in ("testset build", "testset render") else None
        elif line.get("event") == "end" and job:
            building, job = building + _seconds(job, line), None
    steps: dict[str, list[float]] = {}
    for line, after in zip(lines, lines[1:]):
        if line.get("event") == "step" and after.get("event") != "begin":     # a begin after it: killed, time unknown
            steps.setdefault(line["name"], []).append(_seconds(line, after))
    return {"requests": len(answers),
            "fix_rounds": sum(max(len(a.get("attempts", [])) - 1, 0) for a in answers),
            "out_of_rounds": sum(not a.get("ok") for a in answers),
            "questions": len(removed),
            "picture_problems": len(picture["problems"]) if "problems" in picture else None,
            "suspect_joins": suspect,
            "seconds": (checks or {}).get("seconds"), "target_seconds": (checks or {}).get("target_seconds"),
            "verdict": _json(folder / produce.LOOK_DIR / "look.json").get("verdict"),
            "mode": _json(folder / produce.BRIEF_FILE).get("mode"),
            "stopped": stopped,
            "thinking": sum(t["seconds"] for a in answers for t in a.get("attempts", [])),
            "building": building,
            "total": _seconds(lines[0], lines[-1]) if lines else 0.0,
            "steps": steps,
            **{key: (checks or {}).get("transitions", {}).get(key, 0) for key in _CROSSED}}


def totals(each: dict[str, dict], rated: dict[str, int]) -> dict:
    """The set added up, for comparing one run with another."""
    videos = list(each.values())
    built = [c for c in videos if c["seconds"] is not None]     # one that stopped early would make the set look short
    scores = [rated[id] for id in each if id in rated]
    times: dict[str, list[float]] = {}
    for c in videos:
        for name, seconds in c["steps"].items():
            times.setdefault(name, []).extend(seconds)
    return {**{key: sum(c[key] or 0 for c in videos) for key in
               ("requests", "fix_rounds", "out_of_rounds", "questions", "picture_problems", "suspect_joins",
                *_CROSSED)},
            "seconds": sum(c["seconds"] for c in built), "target_seconds": sum(c["target_seconds"] for c in built),
            "stopped": sum(bool(c["stopped"]) for c in videos),
            "good": sum(c["verdict"] == "good" for c in videos), "fix": sum(c["verdict"] == "fix" for c in videos),
            "median_total": statistics.median(c["total"] for c in videos) if videos else None,
            "rating": sum(scores) / len(scores) if scores else None,
            "steps": {name: {"median": statistics.median(s), "longest": max(s)} for name, s in times.items()}}


def _ratings_part(text: str) -> str:
    return text.rsplit("\n## Ratings\n", 1)[-1]


def ratings(text: str) -> dict[str, int]:
    """The ratings typed into a summary: each `- <id>: <1 to 5>` line of its Ratings section."""
    return {m[1]: int(m[2]) for m in re.finditer(r"(?m)^- ([a-z0-9-]+): ([1-5])[ \t]*$", _ratings_part(text))}


def _counted(run_dir: Path) -> dict[str, dict]:
    return {f.name: counts(f) for f in sorted(run_dir.iterdir()) if (f / run_record.RECORD_FILE).is_file()}


def _begins(run_dir: Path) -> list[dict]:
    """Every job's begin line in a run, the earliest first."""
    return sorted((line for f in run_dir.iterdir() for line in run_record.read(f) if line.get("event") == "begin"),
                  key=lambda line: line["at"])


def _commit(begins: list[dict]) -> str | None:
    return ((begins[0].get("frameflow") if begins else None) or {}).get("commit")


def _changed(last: str | None, this: str | None) -> list[str] | None:
    """The files in project/ and creative/ that changed between two commits; None when that can't be known."""
    if not (last and this):
        return None
    try:
        return subprocess.run(["git", "diff", "--name-only", last, this, "--", "project", "creative"], cwd=REPO_ROOT,
                              capture_output=True, encoding="utf-8", errors="replace", check=True,
                              timeout=30).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return None


MEASURES = ("Thinker requests", "Fix rounds", "Answers out of fix rounds", "Prompts that stopped", "Open questions",
            "Picture problems", "Suspect joins", "Looks judged good", "Looks that asked for a fix",
            "Styled transitions", "Simple transitions", "Scenes with a move", "Transitions drawn simply",
            "Built against asked", "Median time for a prompt", "Average rating")


def _measured(t: dict) -> list[str]:
    """A run's column in the comparison, in the order of MEASURES."""
    return [str(t[key]) for key in ("requests", "fix_rounds", "out_of_rounds", "stopped", "questions",
                                    "picture_problems", "suspect_joins", "good", "fix", *_CROSSED)] + [
        f"{t['seconds']:.1f} of {t['target_seconds']:g} s",
        "–" if t["median_total"] is None else f"{t['median_total'] / 60:.1f} min",
        "–" if t["rating"] is None else f"{t['rating']:.1f}"]


def _checked(n: int | None) -> str:
    return "not checked" if n is None else str(n)


def summary(run_dir: Path) -> Path:
    """Write the run's summary.md, set beside the last run that has one, and return its path. Ratings already
    typed into it are kept as they were typed."""
    path = run_dir / "summary.md"
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    each, rated, begins = _counted(run_dir), ratings(before), _begins(run_dir)
    last = max((p for p in run_dir.parent.iterdir() if p.name < run_dir.name and (p / "summary.md").is_file()),
               default=None)
    made = (begins[0].get("frameflow") if begins else None) or {}
    frameflow = made.get("commit") or "unknown, without git"
    if made.get("changed"):
        frameflow += ", with uncommitted changes in project/ or creative/"
    out = [f"# Test set run {run_dir.name}", "", "## The run", "",
           "- Date: " + (begins[0]["at"][:16].replace("T", " ") if begins else "unknown"),
           f"- Frameflow: {frameflow}",
           "- Thinker: " + next((line["thinker"] for line in begins if line.get("thinker")), "none recorded"),
           "- Compared with: " + (last.name if last else "no earlier run has a summary")]
    changed = _changed(_commit(_begins(last)), _commit(begins)) if last else None
    if changed is not None:
        out.append("- Changed in project/ and creative/ since then: "
                   + (", ".join(f"`{name}`" for name in changed) or "nothing"))

    out += ["", "## This run against the last", ""]
    columns = [("this run", each, rated)]
    if last:
        last_each = _counted(last)
        both, left_out = sorted(set(each) & set(last_each)), sorted(set(each) ^ set(last_each))
        if left_out:
            out += [f"Left out of this comparison, not in both runs: {len(left_out)} ({', '.join(left_out)}).", ""]
        columns = [(last.name, {id: last_each[id] for id in both},
                    ratings((last / "summary.md").read_text(encoding="utf-8"))),
                   ("this run", {id: each[id] for id in both}, rated)]
    values = [_measured(totals(videos, scores)) for _, videos, scores in columns]
    out += ["| | " + " | ".join(name for name, _, _ in columns) + " |", "|---" * (len(columns) + 1) + "|"]
    out += [f"| {measure} | " + " | ".join(v[n] for v in values) + " |" for n, measure in enumerate(MEASURES)]

    meant = {p["id"]: p for p in load()}
    out += ["", "## Each video"]
    for id, c in each.items():
        folder, brief, prompt = run_dir / id, _json(run_dir / id / produce.BRIEF_FILE), meant.get(id, {})
        video = produce.project_path(folder, brief).with_suffix(".mp4") if brief else None
        length = ("not built" if c["seconds"] is None
                  else f"{c['seconds']:.1f} s built, {c['target_seconds']:g} s asked")
        out += ["", f"### {id}", "",
                f"- Mode: {c['mode'] or 'no plan'} (meant: {prompt.get('mode', 'unknown')}); "
                f"format meant: {prompt.get('format', 'unknown')}",
                f"- Length: {length}",
                f"- Open questions {c['questions']}, thinker requests {c['requests']}, fix rounds {c['fix_rounds']}, "
                f"picture problems {_checked(c['picture_problems'])}, suspect joins {_checked(c['suspect_joins'])}",
                f"- Look: {c['verdict'] or 'not judged'}",
                f"- Minutes thinking {c['thinking'] / 60:.1f}, building {c['building'] / 60:.1f}",
                "- Video: " + (f"`{video}`" if video and video.is_file() else "not made"),
                f"- Folder: `{folder}`"]

    steps = totals(each, rated)["steps"]
    out += ["", "## Time per step", ""] + (["| Step | Median | Longest |", "|---|---|---|"] + [
        f"| {name} | {s['median']:.1f} s | {s['longest']:.1f} s |" for name, s in steps.items()]
        if steps else ["No steps were recorded."])
    out += ["", "## What stopped", ""] + (
        [f"- {id}: {c['stopped']}" for id, c in each.items() if c["stopped"]] or ["Nothing stopped."])
    kept = {m[1]: m[0] for m in re.finditer(r"(?m)^- ([a-z0-9-]+):.*$", _ratings_part(before))} if before else {}
    out += ["", "## Ratings", "", "Type 1 to 5 in place of each _ after watching the video.", ""] + [
        kept.get(id, f"- {id}: _") for id in each]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


LOOK_LAST_STEP = ("\n## Answer with the look\n\nFrameflow keeps it with the video itself. Open the sheet as asked, "
                  "but skip the steps above that write a file or run a command, and answer with the look.\n")


def look(folder: Path, thinker: Thinker) -> dict:
    """The look judge: the thinker opens the built video's sheet and answers with the look, which is checked as
    an agent's look.json is, then kept as one."""
    request = produce.look_at(folder)[1]
    report = json.loads((folder / produce.REPORT_FILE).read_text(encoding="utf-8"))
    answer = thinker.answer(app_think.SYSTEM, request.read_text(encoding="utf-8") + LOOK_LAST_STEP, load_schema("look"),
                            lambda doc: produce.check_look(doc, report["seconds"], len(report["scenes"])),
                            material=[folder / produce.LOOK_DIR])
    first_cut._write_json(folder / produce.LOOK_DIR / "look.json", answer)
    return answer


def run_one(folder: Path, prompt: dict, thinker: Thinker, label: str, secret: str | None = None) -> None:
    """One prompt, made the way the app makes a video, each step its own job in the video's run record. The
    plan's open questions are counted, then removed, so the plan goes ahead on Frameflow's guesses."""
    folder.mkdir(parents=True, exist_ok=True)       # the fetch job's lines need somewhere to go
    with run_record.job(folder, "testset fetch"):
        files = {role: [fetch(f) for f in prompt["material"] if f["role"] == role] for role in ROLES}
    with run_record.job(folder, "testset start", thinker=label, secret=secret):
        app_think.start(folder, prompt["prompt"], thinker, footage=files["footage"], assets=files["asset"],
                        music=files["music"], shape=prompt["shape"], step=app_think._step)
        run_record.event("questions", removed=app_think._draft(folder).get("open_questions", []))
        app_think.edit_plan(folder, {"open_questions": []})
    with run_record.job(folder, "testset approve", thinker=label, secret=secret):
        app_think.approve(folder, thinker, app_think._step)
    with run_record.job(folder, "testset build"):
        produce.build(folder)
    with run_record.job(folder, "testset render"):
        produce.render_video(folder)
    if thinker.can_see:
        with run_record.job(folder, "testset look", thinker=label, secret=secret):
            look(folder, thinker)


def run(only: Sequence[str] = (), env: Mapping[str, str] = os.environ) -> Path:
    """Run the set, or the prompts named, into a new run folder, then write its summary. Returns the run folder."""
    prompts = load()
    problems = check_set(prompts)
    if problems:
        raise TestsetError(f"{SET_FILE.name} needs fixing: " + "; ".join(problems))
    unknown = sorted(set(only) - {p["id"] for p in prompts})
    if unknown:
        raise TestsetError("not in the test set: " + ", ".join(unknown))
    thinker = thinker_from_env(env)
    used, secret = label(thinker), env.get("FRAMEFLOW_KEY")
    print(f"Using {used}")
    commit = (run_record.frameflow() or {}).get("commit")
    run_dir = RUNS / f"{datetime.now():%Y-%m-%d-%H%M%S}-{commit or 'no-git'}"
    chosen = [p for p in prompts if not only or p["id"] in only]
    for n, prompt in enumerate(chosen, start=1):
        print(f"==> {prompt['id']} ({n} of {len(chosen)})")
        try:
            run_one(run_dir / prompt["id"], prompt, thinker, used, secret)
        except Exception as e:      # the set goes on; the video's record says where it stopped
            print(f"    {_line(redact(str(e) or type(e).__name__, secret))}")
    print(f"Summary: {summary(run_dir)}")
    return run_dir


def main(argv: list[str], env: Mapping[str, str] = os.environ) -> int:
    parser = argparse.ArgumentParser(prog="python -m project.testset")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run").add_argument("--only", nargs="+", default=[], metavar="ID")
    commands.add_parser("summary").add_argument("run", nargs="?", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            run(args.only, env)
        else:
            runs = sorted(p for p in RUNS.iterdir() if p.is_dir() and p.name != "material") if RUNS.is_dir() else []
            if not (args.run or runs):
                raise TestsetError(f"there is no run in {RUNS} yet")
            print(f"Summary: {summary(args.run or runs[-1])}")
    except Exception as e:      # one plain line, as the app's own commands print theirs
        print(_line(redact(str(e) or type(e).__name__, env.get("FRAMEFLOW_KEY")), 1000), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main(sys.argv[1:]))
